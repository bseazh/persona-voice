"""L2/L3 zero-overhead LiveKit adapter replacing ProcurementOrchestrator (M2)."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Callable, Literal

from services.inquiry.phone_agent import (
    EventExtractor,
    OpenAICompatibleExtractor,
    PhoneSessionCore,
)
from services.inquiry.schemas import CallResult, CallTaskSpec
from services.inquiry.verifier import verify_and_build_call_result

logger = logging.getLogger("inquiry-livekit-adapter")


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
    ) -> None:
        self.core = PhoneSessionCore(call_task, extractor=extractor or OpenAICompatibleExtractor())
        self.audit = audit
        self.channel = channel
        self.debounce_seconds = debounce_seconds
        self.started_at = time.monotonic()
        self.pending: asyncio.Task[None] | None = None
        self.enabled = True
        self.on_instructions = None  # optional hook for qwen-realtime route

    def _remaining_seconds(self) -> float:
        elapsed = time.monotonic() - self.started_at
        return max(0.0, self.core.call_task.guardrails.max_duration_seconds - elapsed)

    # ---- Compatible interface with ConsultationAssistant.llm_node ----
    def pop_progress(self) -> str | None:
        return self.core.pop_context_injection(remaining_seconds=self._remaining_seconds())

    def wrapup_text(self) -> str:
        return self.core.wrapup_text()

    def on_user_transcript(self, text: str) -> None:
        if not self.enabled or not (text or "").strip():
            return
        self.core.apply_instant_turn(text, remaining_seconds=self._remaining_seconds())
        if self.pending and not self.pending.done():
            return
        try:
            loop = asyncio.get_running_loop()
            self.pending = loop.create_task(self._extract_async())
        except RuntimeError:
            pass

    def note_assistant(self, text: str) -> None:
        self.core.note_agent_turn(text)

    async def _extract_async(self) -> None:
        try:
            if self.debounce_seconds > 0:
                await asyncio.sleep(self.debounce_seconds)
            changed = await self.core.extract_and_reduce()
            if changed and self.audit:
                done, total = self.core.ledger.progress_counts()
                self.audit(
                    "goal_manager_updated",
                    {
                        "done": done,
                        "total": total,
                        "business_match": self.core.ledger.business_match,
                        "alternatives": list(self.core.ledger.alternative_offer_ids),
                    },
                )
        except asyncio.CancelledError:
            raise
        except Exception as err:
            logger.warning("v2_goal_extract_skipped: %s", err)

    def export_call_result(self) -> CallResult:
        return verify_and_build_call_result(
            self.core.ledger,
            self.core.transcript,
            channel=self.channel,
            duration_seconds=time.monotonic() - self.started_at,
        )

    async def aclose(self) -> None:
        self.enabled = False
        if self.pending and not self.pending.done():
            self.pending.cancel()
            try:
                await self.pending
            except asyncio.CancelledError:
                pass
