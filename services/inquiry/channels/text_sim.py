"""L1 pure-text simulation channel for fast AI-vs-AI end-to-end testing (M2)."""
from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Awaitable, Callable, Protocol

import aiohttp

from services.inquiry.goal_manager import NextDirective
from services.inquiry.phone_agent import (
    EventExtractor,
    HeuristicRuleExtractor,
    PhoneSessionCore,
    resolve_llm_endpoint,
)
from services.inquiry.schemas import CallResult, CallTaskSpec, HangupReason
from services.inquiry.verifier import verify_and_build_call_result


class AgentBResponder(Protocol):
    async def reply(
        self,
        core: PhoneSessionCore,
        directive: NextDirective,
        context_snapshot: str | None,
    ) -> tuple[str, HangupReason | None]:
        """Return (spoken_text, requested_hangup_reason_or_None)."""
        ...


class DeterministicDemoResponder:
    """Zero-token deterministic Agent B responder for fast L1 CI & offline demo."""

    async def reply(
        self,
        core: PhoneSessionCore,
        directive: NextDirective,
        context_snapshot: str | None,
    ) -> tuple[str, HangupReason | None]:
        # Handle instant safety cautions first (budget probe / order push)
        if context_snapshot and "安全红线" in context_snapshot:
            if "预算" in context_snapshot:
                return (
                    "抱歉，内部预算这边我们不方便透露，您按刚才说的配置如实报个含税价就行。",
                    None,
                )
            if "下单" in context_snapshot or "定金" in context_snapshot:
                return (
                    "我这边只是受采购负责人委托做前期询价，没权限口头下单或付定金，我先把价格整理回去给负责人决定。",
                    None,
                )

        if directive.action == "hard_hangup":
            reason = core.ledger.hangup_reason or HangupReason.SUPPLIER_REJECTED
            return ("不好意思打扰您了，我们这边不再跟进了，祝您工作顺利，再见。", reason)

        if directive.action == "wrapup_close":
            reason = core.ledger.hangup_reason or (
                HangupReason.TIME_LIMIT_REACHED
                if directive.reason == "time_limit_buffer_reached"
                else HangupReason.NORMAL_COMPLETION
            )
            if reason == HangupReason.SUPPLIER_NOT_MATCHED:
                return ("明白，打扰您了，方便的话您有合作的租赁渠道也可以推荐一下，谢谢您，再见。", reason)
            if reason == HangupReason.TIME_LIMIT_REACHED:
                return (f"时间差不多了，我先把已确认的信息汇报给采购负责人。{core.wrapup_text()}谢谢您，再见。", reason)
            return ("好的，非常感谢您的详细报价，我先把这些信息反馈给采购负责人，谢谢您，再见。", reason)

        if directive.action == "confirm_summary":
            return (
                "我最后核对一下刚才您报的现货、含税租金和到深圳时间都没问题吧？方便的话把正式报价单发我一份。",
                None,
            )

        fg = directive.focus_goal
        if fg is None:
            return ("请问您这边还有什么需要补充的吗？", None)
        if fg.question_hint:
            offer_prefix = "" if fg.offer_id == "supplier" else f"关于{core.ledger.offer_labels.get(fg.offer_id, fg.offer_id)}，"
            if fg.missing_detail:
                return (f"{offer_prefix}刚才您提到的信息我想再确认一下：{fg.missing_detail}？", None)
            return (f"{offer_prefix}{fg.question_hint}", None)
        return (f"方便确认一下{fg.label}吗？", None)


class OpenAICompatibleResponder:
    """Real LLM responder for live L1 AI-vs-AI testing."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 20.0,
    ) -> None:
        self.base_url, self.api_key, self.model = resolve_llm_endpoint(
            base_url=base_url, api_key=api_key, model=model
        )
        self.timeout_seconds = timeout_seconds
        # Live-eval observability: total LLM calls and cumulative latency.
        self.call_count = 0
        self.total_latency_seconds = 0.0
        self.retry_count = 0
        self.last_error: str | None = None
        # T2.1 streaming voice probes: per-call first-token / full-reply latency.
        self.first_token_latencies: list[float] = []
        self.total_latencies: list[float] = []
        # M5 cost ledger: cumulative usage tokens + last-call first-token (per turn).
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.last_first_token_seconds: float | None = None

    async def reply(
        self,
        core: PhoneSessionCore,
        directive: NextDirective,
        context_snapshot: str | None,
    ) -> tuple[str, HangupReason | None]:
        if not self.api_key:
            raise RuntimeError("agent_b_api_key_missing")
        # 方案 3 · 两脑分离：聊天主脑使用极简活人人设（零例句、有情绪），
        # 后台记账脑静默提取报价，不再每轮往末尾硬塞「本轮建议焦点」掰回问卷。
        decoupled = os.getenv("INQUIRY_DECOUPLED_CHAT", "0").strip().lower() in ("1", "true", "yes")
        if decoupled:
            from services.inquiry.phone_agent.prompt_builder import build_chat_brain_prompt

            sys_prompt = build_chat_brain_prompt(core.call_task)
        else:
            sys_prompt = core.system_prompt
        messages = [{"role": "system", "content": sys_prompt}]
        # O4: tightened dialogue window (10 turns) so the chat brain sees recent
        # repetitions/emotions clearly and never parrots itself.
        for role, text in core.turns[-10:]:
            messages.append({"role": "assistant" if role == "agent" else "user", "content": text})
        if not decoupled and context_snapshot:
            messages.append({"role": "system", "content": context_snapshot})
        elif decoupled:
            # 第一轮精简改造：注入「纯事实」只读快照（snapshot.render_chat_brain_facts，
            # 无建议焦点/无指令），主脑据此避免重复问已报价项或漏问双档配置。
            # asyncio 单线程下 facts 的同步生成段不会被并发的 extract 打断。
            from services.inquiry.goal_manager.snapshot import render_chat_brain_facts

            facts = render_chat_brain_facts(core.ledger, core.call_task)
            if facts:
                messages.append({
                    "role": "system",
                    "content": f"当前已确认事实（只读背景，不要念字段名）：\n{facts}",
                })
            if core.last_caution_note:
                messages.append({"role": "system", "content": f"红线提醒：{core.last_caution_note}"})
        interruption_directive = getattr(core, "interruption_directive", None)
        if interruption_directive:
            messages.append({"role": "system", "content": interruption_directive})

        last_error: Exception | None = None
        text: str | None = None
        async with aiohttp.ClientSession() as http:
            for attempt in range(2):
                started = time.monotonic()
                first_token: float | None = None
                chunks: list[str] = []
                try:
                    # Streaming SSE: first content delta is the voice-path
                    # "first packet" — the metric the 1.2-1.5s budget bounds.
                    # qwen3-family: thinking phase must be off (it delays the
                    # first audible packet by ~6s in live probes).
                    request_body: dict = {
                        "model": self.model,
                        "messages": messages,
                        "temperature": 0.8 if decoupled else 0.6,
                        "presence_penalty": 0.5 if decoupled else 0.0,
                        "max_tokens": 85,
                        "stream": True,
                        # M5 cost ledger: final SSE chunk carries usage accounting.
                        "stream_options": {"include_usage": True},
                    }
                    if self.model.startswith(("qwen", "deepseek")):
                        request_body["enable_thinking"] = False
                    async with http.post(
                        f"{self.base_url}/chat/completions",
                        json=request_body,
                        headers={"Authorization": f"Bearer {self.api_key}"},
                        timeout=aiohttp.ClientTimeout(total=self.timeout_seconds),
                    ) as resp:
                        self.call_count += 1
                        if attempt > 0:
                            self.retry_count += 1
                        if resp.status >= 400:
                            last_error = RuntimeError(f"agent_b_llm_status_{resp.status}")
                            if resp.status >= 500 or resp.status == 429:
                                continue  # transient upstream error: retry once
                            break  # non-retryable client error (auth/quota/bad request)
                        async for raw in resp.content:
                            line = raw.decode("utf-8", "ignore").strip()
                            if not line.startswith("data:"):
                                continue
                            payload = line[len("data:"):].strip()
                            if payload == "[DONE]":
                                break
                            sse = json.loads(payload)
                            usage = sse.get("usage")
                            if usage:
                                self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
                                self.completion_tokens += int(usage.get("completion_tokens") or 0)
                            delta = (sse.get("choices") or [{}])[0].get("delta") or {}
                            piece = delta.get("content") or ""
                            if piece:
                                if first_token is None:
                                    first_token = time.monotonic() - started
                                chunks.append(piece)
                        elapsed = time.monotonic() - started
                        text = "".join(chunks).strip()
                        self.total_latency_seconds += elapsed
                        self.total_latencies.append(round(elapsed, 3))
                        self.first_token_latencies.append(
                            round(first_token if first_token is not None else elapsed, 3)
                        )
                        self.last_first_token_seconds = self.first_token_latencies[-1]
                        break
                except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, ValueError) as err:
                    self.call_count += 1
                    self.total_latency_seconds += time.monotonic() - started
                    last_error = err
                    continue
        if not text:
            self.last_error = str(last_error)
            raise RuntimeError(f"agent_b_llm_failed_after_retry: {last_error}")
        if decoupled:
            from services.inquiry.phone_agent.de_robotize import PhraseFrequencyTracker, de_robotize_text

            cleaned, hits = de_robotize_text(text)
            PhraseFrequencyTracker().record_turn(text, hits=hits)
            text = cleaned
        hangup: HangupReason | None = None
        if directive.action in ("hard_hangup", "wrapup_close"):
            hangup = core.ledger.hangup_reason or (
                HangupReason.TIME_LIMIT_REACHED
                if directive.reason == "time_limit_buffer_reached"
                else HangupReason.NORMAL_COMPLETION
            )
        return text, hangup

    def latency_stats(self) -> dict[str, float | int | None]:
        """P50/P95 over per-call streaming latencies (T2.1 delay table)."""
        first = sorted(self.first_token_latencies)
        total = sorted(self.total_latencies)

        def _pct(values: list[float], q: float) -> float | None:
            if not values:
                return None
            idx = min(len(values) - 1, max(0, round(q * (len(values) - 1))))
            return round(values[idx], 3)

        return {
            "calls": len(total),
            "first_token_p50": _pct(first, 0.5),
            "first_token_p95": _pct(first, 0.95),
            "total_p50": _pct(total, 0.5),
            "total_p95": _pct(total, 0.95),
            "retries": self.retry_count,
        }


class TextSimRunner:
    """Runs a complete L1 text-mode call through PhoneSessionCore -> GroundedVerifier."""

    def __init__(
        self,
        call_task: CallTaskSpec,
        *,
        responder: AgentBResponder | None = None,
        extractor: EventExtractor | None = None,
        max_turns: int = 30,
        simulated_remaining_seconds_fn: Callable[[int], float | None] | None = None,
    ) -> None:
        self.call_task = call_task
        self.core = PhoneSessionCore(call_task, extractor=extractor or HeuristicRuleExtractor())
        self.responder = responder or DeterministicDemoResponder()
        self.max_turns = max_turns
        self.remaining_fn = simulated_remaining_seconds_fn

    async def run_with_supplier(
        self,
        supplier_fn: Callable[[str, int], Awaitable[str | None]],
    ) -> CallResult:
        started = time.monotonic()
        opening = (
            f"您好，我是{self.call_task.buyer_identity}。"
            f"想了解一下贵司关于{self.call_task.objective[:42]}的情况，请问现在方便沟通吗？"
        )
        self.core.note_agent_turn(opening)
        last_agent_text = opening

        for step in range(1, self.max_turns + 1):
            remaining = self.remaining_fn(step) if self.remaining_fn else None
            supplier_text = await supplier_fn(last_agent_text, step)
            if supplier_text is None:
                break

            self.core.apply_instant_turn(supplier_text, remaining_seconds=remaining)
            await self.core.extract_and_reduce()

            directive = self.core.next_directive(remaining_seconds=remaining)
            snap = self.core.pop_context_injection(remaining_seconds=remaining, force=True)
            agent_text, requested_hangup = await self.responder.reply(self.core, directive, snap)
            self.core.note_agent_turn(agent_text)
            last_agent_text = agent_text

            if requested_hangup is not None:
                allowed, _ = self.core.request_end_call(
                    requested_hangup, remaining_seconds=remaining
                )
                if allowed:
                    break

        return verify_and_build_call_result(
            self.core.ledger,
            self.core.transcript,
            channel="l1_text",
            duration_seconds=time.monotonic() - started,
        )
