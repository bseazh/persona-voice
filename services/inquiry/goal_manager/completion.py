"""Deterministic call completion and hangup permission checker (M1)."""
from __future__ import annotations

from services.inquiry.schemas import CallPhase, HangupReason

from .ledger import GoalLedger
from .selector import select_next


def can_end_call(
    ledger: GoalLedger,
    requested_reason: HangupReason,
    remaining_seconds: float | None = None,
) -> tuple[bool, str]:
    """Verify whether Agent B is permitted to terminate the call with requested_reason."""
    # Safety & hard-stop reasons are always permitted.
    if requested_reason in (
        HangupReason.SUPPLIER_REJECTED,
        HangupReason.WRONG_NUMBER,
        HangupReason.SUPPLIER_NOT_MATCHED,
        HangupReason.TIME_LIMIT_REACHED,
        HangupReason.USER_STOPPED,
        HangupReason.VOICEMAIL,
        HangupReason.NO_ANSWER,
        HangupReason.TECHNICAL_ERROR,
    ):
        return True, "hard_stop_permitted"

    directive = select_next(ledger, remaining_seconds=remaining_seconds)
    if directive.phase == CallPhase.CLOSE:
        return True, "close_phase_reached"
    if directive.phase == CallPhase.CONFIRM and ledger.summary_confirmed:
        return True, "summary_confirmed"
    if directive.focus_goal is not None:
        return False, f"unresolved_required_goal:{directive.focus_goal.key}"
    return False, f"phase_not_ready:{directive.phase.value}"
