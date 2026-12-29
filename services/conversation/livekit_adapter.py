"""L2/L3 zero-overhead LiveKit adapter replacing ProcurementOrchestrator (M2)."""
from __future__ import annotations

import asyncio
import inspect
import logging
import os
import time
from dataclasses import asdict, is_dataclass
from typing import Any, Callable, Literal, Mapping

import requests

from services.conversation.scoring import evaluate_call_qa, score_call
from services.ledger.phone_agent import (
    EventExtractor,
    OpenAICompatibleExtractor,
    PhoneSessionCore,
)
from services.task.schemas import CallResult, CallTaskSpec
from services.delivery.verifier import verify_and_build_call_result

logger = logging.getLogger("inquiry-livekit-adapter")

_QA_LLM_PROVIDERS: tuple[tuple[str, str, str, str, bool], ...] = (
    (
        "DASHSCOPE_API_KEY",
        "DASHSCOPE_BASE_URL",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "qwen-flash",
        True,
    ),
    (
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_BASE_URL",
        "https://api.deepseek.com/v1",
        "deepseek-chat",
        False,
    ),
    (
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "https://api.openai.com/v1",
        "gpt-4o-mini",
        False,
    ),
)


def resolve_post_call_qa_llm_fn(
    env: Mapping[str, str] | None = None,
) -> Callable[[str], str] | None:
    """按环境变量解析通后质检用的快速非思考 LLM 调用器；未配置密钥返回 None（平滑回退规则质检）。"""
    source = os.environ if env is None else env
    for key_env, url_env, default_url, default_model, disable_thinking in _QA_LLM_PROVIDERS:
        api_key = str(source.get(key_env, "") or "").strip()
        if not api_key:
            continue
        base_url = str(source.get(url_env, "") or "").strip() or default_url
        model = str(source.get("POST_CALL_QA_MODEL", "") or "").strip() or default_model
        timeout_s = float(source.get("POST_CALL_QA_HTTP_TIMEOUT_S", "6.0") or "6.0")

        def _call(
            prompt: str,
            _api_key: str = api_key,
            _base_url: str = base_url,
            _model: str = model,
            _disable_thinking: bool = disable_thinking,
            _timeout_s: float = timeout_s,
        ) -> str:
            body: dict[str, Any] = {
                "model": _model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.1,
                "max_tokens": 300,
            }
            if _disable_thinking or "dashscope" in _base_url.lower():
                body["enable_thinking"] = False
            resp = requests.post(
                f"{_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {_api_key}"},
                json=body,
                timeout=_timeout_s,
            )
            resp.raise_for_status()
            data = resp.json()
            return str(data["choices"][0]["message"]["content"] or "")

        return _call
    return None


class LiveKitGoalAdapter:
    """Drop-in replacement for services/agent/procurement_orchestrator.ProcurementOrchestrator.

    Preserves the 1.2-1.5s streaming voice latency by running instant 0ms guardrails
    synchronously and deferring LLM GoalEvent extraction to a debounced background task.
    """

    def __init__(
        self,
        call_task: CallTaskSpec,
        *,
        extractor: EventExtractor | None = None,
        audit: Callable[[str, dict[str, Any]], None] | None = None,
        channel: Literal["l2_web_voice", "l3_sip_phone"] = "l2_web_voice",
        debounce_seconds: float = 1.8,
        max_debounce_restarts: int = 3,
        post_call_qa_fn: Callable[..., Any] | None = None,
        post_call_qa_llm_fn: Callable[[str], str] | None = None,
        post_call_qa_timeout_s: float = 8.0,
    ) -> None:
        self.core = PhoneSessionCore(call_task, extractor=extractor or OpenAICompatibleExtractor())
        self.audit = audit
        self.channel = channel
        self.debounce_seconds = debounce_seconds
        self.max_debounce_restarts = max_debounce_restarts
        self.post_call_qa_fn = post_call_qa_fn
        self.post_call_qa_llm_fn = post_call_qa_llm_fn
        self.post_call_qa_timeout_s = float(post_call_qa_timeout_s)
        self.started_at = time.monotonic()
        self.pending: asyncio.Task[None] | None = None
        self.enabled = True
        # Barge-in bookkeeping: how many times the running debounce was
        # cancelled and restarted by a newer utterance.
        self._debounce_restarts = 0
        # T2.1 per-turn latency ledger: received_at -> extract_done timings.
        self.latency_events: list[dict[str, Any]] = []
        self._turn_received_at: float | None = None
        # M8.5: aclose may run twice (before_close hook + job shutdown callback);
        # the v2_call_result audit must fire exactly once.
        self._closed = False

    def _remaining_seconds(self) -> float:
        elapsed = time.monotonic() - self.started_at
        return max(0.0, self.core.call_task.guardrails.max_duration_seconds - elapsed)

    # ---- Compatible interface with ConsultationAssistant.llm_node ----
    def pop_progress(self) -> str | None:
        # 两脑分离：记账脑静默运行，仅当触发硬红线（问预算/催下单）时轻提一句。
        note = self.core.last_caution_note
        if note:
            self.core.last_caution_note = None
            return f"红线提醒：{note}"
        return None

    def wrapup_text(self) -> str:
        return self.core.wrapup_text()

    def on_user_transcript(self, text: str) -> None:
        if not self.enabled or not (text or "").strip():
            return
        received = time.monotonic()
        if self._turn_received_at is None:
            self._turn_received_at = received
        self.core.apply_instant_turn(text, remaining_seconds=self._remaining_seconds())
        if self.pending and not self.pending.done():
            # Barge-in / continuing speech: restart the debounce so the newest
            # utterance defines the extraction window, but only up to a cap —
            # after ``max_debounce_restarts`` restarts let the in-flight
            # extraction finish so the ledger can never stall forever.
            if self._debounce_restarts < self.max_debounce_restarts:
                self.pending.cancel()
                self._debounce_restarts += 1
            else:
                return
        else:
            self._debounce_restarts = 0
        try:
            loop = asyncio.get_running_loop()
            self.pending = loop.create_task(self._extract_async())
        except RuntimeError:
            pass

    def note_assistant(self, text: str) -> None:
        self.core.note_agent_turn(text)

    async def _extract_async(self) -> None:
        received_at = self._turn_received_at
        try:
            if self.debounce_seconds > 0:
                await asyncio.sleep(self.debounce_seconds)
            self._turn_received_at = None
            extract_started = time.monotonic()
            changed = await self.core.extract_and_reduce()
            now = time.monotonic()
            event: dict[str, Any] = {
                "turn_id": self.core.turn_id,
                "debounce_seconds": self.debounce_seconds,
                "debounce_restarts": self._debounce_restarts,
                "extract_latency": self.core.last_extract_latency,
                "turn_to_extract_done": (
                    now - received_at if received_at is not None else None
                ),
                "events_applied": changed,
            }
            self.latency_events.append(event)
            if self.audit:
                self.audit("v2_extract_latency", event)
                if changed:
                    done, total = self.core.ledger.progress_counts()
                    goals_compact = [
                        {
                            "key": g.key,
                            "offer_id": g.offer_id,
                            "label": g.label,
                            "status": g.status.value,
                            "value": g.value,
                            "is_dynamic": g.is_dynamic,
                            "evidence": (
                                g.evidence_history[-1].evidence[:80]
                                if g.evidence_history
                                else None
                            ),
                        }
                        for g in list(self.core.ledger.goals.values())[:30]
                    ]
                    self.audit(
                        "goal_manager_updated",
                        {
                            "done": done,
                            "total": total,
                            "business_match": self.core.ledger.business_match,
                            "alternatives": list(self.core.ledger.alternative_offer_ids),
                            "offer_labels": dict(self.core.ledger.offer_labels),
                            "goals": goals_compact,
                        },
                    )
        except asyncio.CancelledError:
            raise
        except Exception as err:
            logger.warning("v2_goal_extract_skipped: %s", err)

    def export_latency_stats(self) -> dict[str, Any]:
        """P50/P95 summary over per-turn latency events (T2.1 delay table)."""
        events = self.latency_events
        extract = sorted(
            e["extract_latency"] for e in events if e.get("extract_latency") is not None
        )
        turn_to_done = sorted(
            e["turn_to_extract_done"]
            for e in events
            if e.get("turn_to_extract_done") is not None
        )

        def _pct(values: list[float], q: float) -> float | None:
            if not values:
                return None
            idx = min(len(values) - 1, max(0, round(q * (len(values) - 1))))
            return round(values[idx], 3)

        return {
            "turns_extracted": len(events),
            "extract_latency": {"p50": _pct(extract, 0.5), "p95": _pct(extract, 0.95)},
            "turn_to_extract_done": {
                "p50": _pct(turn_to_done, 0.5),
                "p95": _pct(turn_to_done, 0.95),
            },
            "debounce_seconds": self.debounce_seconds,
            "events": events,
        }

    def export_call_result(self) -> CallResult:
        return verify_and_build_call_result(
            self.core.ledger,
            self.core.transcript,
            channel=self.channel,
            duration_seconds=time.monotonic() - self.started_at,
        )

    @staticmethod
    def _default_post_call_qa(
        call_id: str,
        transcript: list[dict[str, Any]],
        res_dict: dict[str, Any],
        *,
        llm_fn: Callable[[str], str] | None = None,
    ) -> dict[str, Any]:
        duration_s = float(res_dict.get("duration_seconds", 0.0) or 0.0)
        hangup_reason = str(res_dict.get("hangup_reason") or "")
        pre_disp = hangup_reason if hangup_reason.upper().startswith(("F_", "E_")) else None
        resolved_llm = llm_fn if llm_fn is not None else resolve_post_call_qa_llm_fn()
        qa_report = evaluate_call_qa(
            call_id,
            transcript,
            duration_s=duration_s,
            pre_disposition=pre_disp,
            llm_fn=resolved_llm,
        )
        score_obj = score_call(
            call_id,
            transcript=transcript,
            result={
                "duration_s": duration_s,
                "qa_grade": qa_report.grade,
                "hangup_reason": hangup_reason,
            },
        )
        return {"qa_report": asdict(qa_report), "score": asdict(score_obj)}

    @staticmethod
    def _to_plain_dict(value: Any) -> dict[str, Any] | None:
        if value is None:
            return None
        if is_dataclass(value) and not isinstance(value, type):
            return asdict(value)
        if isinstance(value, dict):
            return value
        return None

    async def _run_post_call_qa(
        self, res_dict: dict[str, Any]
    ) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None, str | None]:
        transcript = list(res_dict.get("transcript") or [])
        call_id = str(res_dict.get("call_task_id") or "")
        if self.post_call_qa_fn is None and not transcript:
            return ("skipped", None, None, None)

        fn = self.post_call_qa_fn

        async def _invoke() -> Any:
            if fn is None:
                return await asyncio.to_thread(
                    self._default_post_call_qa,
                    call_id,
                    transcript,
                    res_dict,
                    llm_fn=self.post_call_qa_llm_fn,
                )
            if inspect.iscoroutinefunction(fn):
                return await fn(call_id, transcript, res_dict)
            out = await asyncio.to_thread(fn, call_id, transcript, res_dict)
            if inspect.isawaitable(out):
                return await out
            return out

        try:
            raw = await asyncio.wait_for(
                _invoke(),
                timeout=max(0.01, self.post_call_qa_timeout_s),
            )
            if isinstance(raw, tuple) and len(raw) == 2:
                qa_report = self._to_plain_dict(raw[0])
                score = self._to_plain_dict(raw[1])
            elif isinstance(raw, dict):
                qa_report = self._to_plain_dict(raw.get("qa_report"))
                score = self._to_plain_dict(raw.get("score"))
            else:
                qa_report, score = None, None
            return ("completed", qa_report, score, None)
        except Exception as err:
            err_msg = f"{type(err).__name__}: {err}" if str(err) else type(err).__name__
            logger.warning("post_call_qa_failed: %s", err_msg)
            return ("pending_retry", None, None, err_msg)

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.enabled = False
        if self.pending and not self.pending.done():
            self.pending.cancel()
            try:
                await self.pending
            except asyncio.CancelledError:
                pass
        if self.audit:
            try:
                res_dict = self.export_call_result().model_dump(mode="json")
                qa_status, qa_report, score, qa_error = await self._run_post_call_qa(res_dict)
                # FR-009：逐字稿不再清空。整条事件超过 20KB 时由 VoiceJournal.emit
                # 统一把正文落文件、事件里只留引用，所以这里保留完整内容。
                self.audit(
                    "v2_call_result",
                    {
                        "call_result": res_dict,
                        "qa_status": qa_status,
                        "qa_report": qa_report,
                        "score": score,
                        "qa_error": qa_error,
                    },
                )
            except Exception as err:
                logger.warning("v2_call_result_emit_failed: %s", err)
