"""Pure-Python PhoneSessionCore orchestrating GoalManager, Guardrails, and Extractor (M3)."""
from __future__ import annotations

import time
from typing import Any, Callable

from services.ledger.goal_manager import (
    GoalLedger,
    NextDirective,
    StateReducer,
    can_end_call,
    render_wrapup_summary,
    select_next,
)
from services.task.schemas import CallPhase, CallTaskSpec, HangupReason

from .asr_hotwords import normalize_asr_text
from .event_extractor import EventExtractor, HeuristicRuleExtractor
from .guardrails import GuardrailSignal, check_instant_guardrails
from services.conversation.prompt_builder import build_chat_brain_prompt


class PhoneSessionCore:
    """Channel-agnostic dialogue brain shared by L1 (text), L2 (WebRTC), and L3 (SIP)."""

    def __init__(
        self,
        call_task: CallTaskSpec,
        extractor: EventExtractor | None = None,
    ) -> None:
        self.call_task = call_task
        # buyer-talk 5.2/5.3（M2/M3）：一通电话一个 CallState；设置在接通时读一次。
        from services.conversation.call_state import CallState

        self.call_state = CallState()
        self.supplier_memory: Any = None
        try:
            from services.conversation import supplier_memory as _supplier_memory

            supplier_phone = getattr(getattr(call_task, "supplier", None), "phone", "") or ""
            if supplier_phone.strip():
                self.supplier_memory = _supplier_memory.get(supplier_phone)
        except Exception:
            self.supplier_memory = None
        self.ledger = GoalLedger.from_call_task(call_task)
        self.extractor: EventExtractor = extractor or HeuristicRuleExtractor()
        self.system_prompt = build_chat_brain_prompt(call_task)
        self.turns: list[tuple[str, str]] = []
        self.transcript: list[dict[str, Any]] = []
        self.turn_id: int = 0
        self.last_caution_note: str | None = None
        # 全链路白盒（文字侧：演练 / 模拟通话 / 评测）：每轮进 LLM 前后各回调一次
        # trace_hook(action, payload)，action 与真机同一对事件名；None 表示不记。
        # turn_trace 是 run_turn 写在本轮 core 上的决策留痕（policy / turn_mode / state），
        # 由主脑调用处读取后拼进 context 快照。
        self.trace_hook: Callable[[str, dict[str, Any]], None] | None = None
        self.turn_trace: dict[str, Any] = {}
        self._trace_seq = 0  # 第几次走主脑出口（与真机 turn_seq 同义）
        self._trace_head_sent = False  # 静态头全文只记在第一张卡
        self.budget_probe_count: int = 0
        self.order_push_count: int = 0
        self.dirty: bool = True
        # T2.1 latency probes: per-pass async extraction duration (seconds).
        self.last_extract_latency: float | None = None
        self.extract_latencies: list[float] = []

    def note_agent_turn(self, text: str) -> None:
        clean = (text or "").strip()
        if not clean:
            return
        self.turns.append(("agent", clean))
        self.transcript.append({"turn_id": self.turn_id, "speaker": "agent", "text": clean})

    def apply_instant_turn(
        self, user_text: str, remaining_seconds: float | None = None
    ) -> GuardrailSignal:
        """Synchronous 0ms fast-path: record supplier turn & apply hard guardrails."""
        self.turn_id += 1
        # ASR hotword replacement table applies at the single shared utterance
        # entry so every channel (L1 text / L2 WebRTC / L3 SIP) sees canonical
        # rental jargon ("四零七零" -> "4070") before guardrails/extraction.
        clean = normalize_asr_text((user_text or "").strip())
        self.turns.append(("supplier", clean))
        self.transcript.append({"turn_id": self.turn_id, "speaker": "supplier", "text": clean})
        self.call_state.update_phone_digits(clean)
        try:
            from services.conversation.call_state import infer_caller_profile

            inferred = infer_caller_profile([clean])
            if inferred.confidence > self.call_state.caller_profile.confidence:
                self.call_state.caller_profile = inferred
        except Exception:
            pass

        signal = check_instant_guardrails(clean, self.turn_id, self.call_task.guardrails)
        if signal.budget_probed:
            self.budget_probe_count += 1
        if signal.order_pushed:
            self.order_push_count += 1
        self.last_caution_note = signal.caution_note
        if signal.instant_events:
            StateReducer.apply_batch(self.ledger, signal.instant_events)
            self.dirty = True
        # If we were in CONFIRM phase and supplier affirmed, mark summary confirmed.
        cur = select_next(self.ledger, remaining_seconds=remaining_seconds)
        if cur.phase == CallPhase.CONFIRM and any(
            k in clean for k in ("对", "没错", "是的", "可以", "没问题", "好的")
        ):
            self.ledger.summary_confirmed = True
            self.dirty = True
        return signal

    async def extract_and_reduce(self) -> int:
        """Async slow-path: extract GoalEvents and deterministically update ledger."""
        started = time.monotonic()
        events = await self.extractor.extract(self.ledger, self.turns, self.turn_id)
        # 账本记到第几句（上下文收敛 K4）：【通话情况】据此向主脑如实报进度。
        self.ledger.last_event_turn = self.turn_id
        self.last_extract_latency = time.monotonic() - started
        self.extract_latencies.append(self.last_extract_latency)
        if not events:
            return 0
        changed = StateReducer.apply_batch(self.ledger, events)
        if changed:
            self.dirty = True
        return changed

    def next_directive(self, remaining_seconds: float | None = None) -> NextDirective:
        return select_next(self.ledger, remaining_seconds=remaining_seconds)

    def wrapup_text(self) -> str:
        return render_wrapup_summary(self.ledger)

    def request_end_call(
        self, reason: HangupReason, remaining_seconds: float | None = None
    ) -> tuple[bool, str]:
        if self.call_state.incomplete_phone and reason == HangupReason.NORMAL_COMPLETION:
            return False, f"incomplete_phone:missing_{self.call_state.phone_digits_missing}"
        allowed, detail = can_end_call(self.ledger, reason, remaining_seconds=remaining_seconds)
        if allowed:
            self.ledger.hangup_reason = reason
        return allowed, detail
