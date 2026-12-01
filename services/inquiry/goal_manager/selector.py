"""Deterministic Tier 0-4 next-goal selector (zero weighted scoring formula) (M1)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from services.inquiry.schemas import CallPhase, FieldPriority, FieldScope, GoalInstance, GoalStatus

from .ledger import GoalLedger


class NextDirective(BaseModel):
    tier: int
    phase: CallPhase
    action: Literal["hard_hangup", "wrapup_close", "confirm_summary", "ask_goal"]
    focus_goal: GoalInstance | None = None
    reason: str


def _dynamic_first(goals: list[GoalInstance]) -> list[GoalInstance]:
    """M7: within one offer, in-call spawned (is_dynamic) follow-ups jump the queue."""
    return sorted(goals, key=lambda g: (not g.is_dynamic, g.order, g.key))


def select_next(ledger: GoalLedger, remaining_seconds: float | None = None) -> NextDirective:
    """Strictly ordered Tier 0 -> Tier 4 deterministic priority selector."""
    # Tier 0: Hard interrupts (rejected / wrong number / not matched / time buffer)
    if ledger.rejected:
        return NextDirective(
            tier=0,
            phase=CallPhase.CLOSE,
            action="hard_hangup",
            reason="supplier_rejected_or_wrong_number",
        )
    if ledger.business_match == "not_matched":
        return NextDirective(
            tier=0,
            phase=CallPhase.CLOSE,
            action="wrapup_close",
            reason="supplier_not_matched",
        )
    if remaining_seconds is not None and remaining_seconds <= ledger.closing_buffer_seconds:
        return NextDirective(
            tier=0,
            phase=CallPhase.CLOSE,
            action="wrapup_close",
            reason="time_limit_buffer_reached",
        )

    # Tier 1: Supplier qualification blocker must be resolved before asking prices
    supplier_blockers = ledger.unresolved_goals(
        scope=FieldScope.SUPPLIER, priority=FieldPriority.REQUIRED
    )
    if supplier_blockers:
        return NextDirective(
            tier=1,
            phase=CallPhase.QUALIFY,
            action="ask_goal",
            focus_goal=supplier_blockers[0],
            reason="qualify_supplier_first",
        )

    # Tier 2: Stay on active offer to complete partial or remaining required fields naturally
    # (M7: dynamically spawned follow-ups take priority over static goals in this tier)
    if ledger.active_offer_id and ledger.active_offer_id != "supplier":
        active_partials = _dynamic_first(
            ledger.goals_for_offer(ledger.active_offer_id, statuses=[GoalStatus.PARTIAL])
        )
        if active_partials:
            return NextDirective(
                tier=2,
                phase=CallPhase.EXPLORE,
                action="ask_goal",
                focus_goal=active_partials[0],
                reason="complete_partial_in_active_offer",
            )
        active_required = _dynamic_first(
            ledger.goals_for_offer(
                ledger.active_offer_id,
                statuses=[GoalStatus.PENDING],
                priority=FieldPriority.REQUIRED,
            )
        )
        if active_required:
            return NextDirective(
                tier=2,
                phase=CallPhase.EXPLORE,
                action="ask_goal",
                focus_goal=active_required[0],
                reason="stay_on_active_offer_required",
            )

    # Tier 3: Next unresolved primary goal in schema order (REQUIRED before PREFERRED)
    next_req = ledger.next_unresolved(priority=FieldPriority.REQUIRED, include_alternatives=False)
    if next_req:
        return NextDirective(
            tier=3,
            phase=CallPhase.EXPLORE,
            action="ask_goal",
            focus_goal=next_req,
            reason="next_required_goal_in_order",
        )

    next_pref = ledger.next_unresolved(priority=FieldPriority.PREFERRED, include_alternatives=False)
    if next_pref and (
        remaining_seconds is None or remaining_seconds > ledger.closing_buffer_seconds + 45
    ):
        return NextDirective(
            tier=3,
            phase=CallPhase.EXPLORE,
            action="ask_goal",
            focus_goal=next_pref,
            reason="next_preferred_goal",
        )

    # Tier 4: All core required goals resolved -> confirm summary, then close
    if not ledger.summary_confirmed:
        return NextDirective(
            tier=4,
            phase=CallPhase.CONFIRM,
            action="confirm_summary",
            reason="all_core_goals_resolved_confirm_numbers",
        )
    return NextDirective(
        tier=4,
        phase=CallPhase.CLOSE,
        action="wrapup_close",
        reason="summary_confirmed_ready_to_close",
    )
