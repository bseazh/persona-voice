"""Deterministic state reducer consuming GoalEvents (M1)."""
from __future__ import annotations

import re

from typing import Iterable

from services.inquiry.schemas import (
    EvidenceEntry,
    FieldScope,
    GoalEvent,
    GoalEventType,
    GoalStatus,
    HangupReason,
)

from .ledger import GoalLedger



def _extract_callback_time(evidence: str) -> str | None:
    """M9-B: pull a short callback-time phrase out of the supplier quote."""
    m = re.search(r"(今天|明天|后天|下午|上午|中午|[一二三四五六两几]个?小时|\d+\s*分钟|\d+\s*[点时]半?)[^，。；]{0,12}", evidence or "")
    return m.group(0).strip() if m else None


def _extract_contact(evidence: str) -> str | None:
    """M9-B: pull phone / wechat-ish contact out of the supplier quote."""
    m = re.search(r"1[3-9]\d{9}|400[-\s]?\d{3}[-\s]?\d{4}", evidence or "")
    return m.group(0) if m else None

class StateReducer:
    """Pure deterministic reducer: validates events, updates ledger, cascades dependencies."""

    @staticmethod
    def _cascade_not_applicable(ledger: GoalLedger, blocker_field_id: str) -> int:
        changed = 0
        for goal in ledger.goals.values():
            if blocker_field_id in goal.depends_on and goal.status == GoalStatus.PENDING:
                goal.status = GoalStatus.NOT_APPLICABLE
                changed += 1
        return changed

    @classmethod
    def apply(cls, ledger: GoalLedger, event: GoalEvent) -> bool:
        """Apply a single GoalEvent to ledger. Returns True if ledger changed."""
        if event.event_type == GoalEventType.CALL_REJECTED:
            ledger.rejected = True
            # Wrong-number verdict from the instant guardrail must not be downgraded by a
            # later generic CALL_REJECTED event (LLM defaults is_wrong_number to False).
            already_wrong_number = ledger.hangup_reason == HangupReason.WRONG_NUMBER
            if not (already_wrong_number and not event.is_wrong_number):
                ledger.hangup_reason = (
                    HangupReason.WRONG_NUMBER
                    if event.is_wrong_number
                    else HangupReason.SUPPLIER_REJECTED
                )
            return True

        if event.event_type == GoalEventType.NOT_MATCHED:
            ledger.business_match = "not_matched"
            ledger.hangup_reason = HangupReason.SUPPLIER_NOT_MATCHED
            # Mark any root supplier qualification goal as answered=False and cascade.
            blocker_ids: list[str] = []
            for goal in ledger.goals.values():
                if goal.scope == FieldScope.SUPPLIER and not goal.depends_on:
                    goal.status = GoalStatus.ANSWERED
                    goal.value = False
                    goal.evidence_history.append(
                        EvidenceEntry(
                            turn_id=event.turn_id,
                            value=False,
                            status=GoalStatus.ANSWERED,
                            evidence=event.evidence,
                        )
                    )
                    blocker_ids.append(goal.field_id)
            for bid in blocker_ids:
                cls._cascade_not_applicable(ledger, bid)
            return True

        if event.event_type == GoalEventType.OFFER_ADDED:
            if not event.alt_label:
                return False
            preferred_id = event.offer_id if event.offer_id != "supplier" else None
            new_offer_id = ledger.add_alternative_offer(event.alt_label, offer_id=preferred_id)
            if not new_offer_id:
                return False
            ledger.active_offer_id = new_offer_id
            return True

        if event.event_type == GoalEventType.SUB_GOAL_SPAWNED:
            # M7: unplanned hidden fee / constraint surfaced mid-call -> dynamic goal.
            # The goal does not exist yet, so this must run before the field-level
            # lookup below (which drops events whose goal instance is missing).
            if not event.field_id:
                return False
            label = event.spawn_label or event.alt_label or event.field_id
            spawned = ledger.add_dynamic_goal(
                offer_id=event.offer_id,
                field_id=event.field_id,
                label=label,
                question_hint=event.spawn_question_hint or "",
                evidence=event.evidence,
                turn_id=event.turn_id,
                dimension_key=event.dimension_key,
            )
            if spawned is None:
                # Cap (3 per offer) reached or duplicate key: reject/ignore and keep
                # existing behaviour (anti-divergence is a designed no-op).
                return False
            if spawned.offer_id != "supplier":
                # Stay near the offer the hidden clause belongs to, mirroring
                # FIELD_OBSERVED, so Tier 2 picks the spawned question up next turn.
                ledger.active_offer_id = spawned.offer_id
            return True

        # M9-B: real-call contingencies — outcome bookkeeping on the ledger,
        # never goal creation. Payload rides in evidence (verbatim quote);
        # value optionally carries the parsed callback time / contact.
        if event.event_type == GoalEventType.CALLBACK_PROMISED:
            ledger.callback_promised = True
            parsed = str(event.value) if event.value else _extract_callback_time(event.evidence)
            ledger.callback_time = parsed or ledger.callback_time
            return True
        if event.event_type == GoalEventType.CONTACT_PROVIDED:
            contact = str(event.value) if event.value else _extract_contact(event.evidence)
            text = f"{event.evidence} {contact or ''}"
            if "微信" in text:
                ledger.written_quote_offered = True
                ledger.sales_contact = ledger.sales_contact or contact or "微信"
            elif re.search(r"1[3-9]\d{9}|400[-\s]?\d{3}[-\s]?\d{4}", text):
                ledger.referral = ledger.referral or contact or event.evidence
            else:
                ledger.sales_contact = ledger.sales_contact or contact or event.evidence
            ledger.contact_provided = True
            return True

        # M9-D: impatience / already-answered signal — skip the current focus
        # goal(s) immediately instead of nagging ("刚才不是说了吗 / 行行行 / 别问了").
        if event.event_type == GoalEventType.IMPATIENCE_SIGNAL:
            strong_close = any(k in event.evidence for k in ("先这样", "别问了", "就这样吧"))
            skipped = 0
            for g in ledger.goals.values():
                if g.is_alternative or g.status in (
                    GoalStatus.ANSWERED,
                    GoalStatus.NOT_APPLICABLE,
                    GoalStatus.DEFERRED,
                    GoalStatus.DECLINED,
                ):
                    continue
                if strong_close or g.ask_count > 0:
                    g.status = GoalStatus.DEFERRED
                    g.missing_detail = g.missing_detail or "对方表示已回答/不耐烦，跳过不再追问"
                    skipped += 1
            return skipped > 0

        # Field-level events require field_id and an existing goal instance.
        if not event.field_id:
            return False
        goal = ledger.get_goal(event.offer_id, event.field_id, event.dimension_key)
        if goal is None:
            return False

        if event.event_type == GoalEventType.FIELD_OBSERVED:
            goal.status = GoalStatus.ANSWERED
            goal.value = event.value
            if event.unit is not None:
                goal.unit = event.unit
            goal.missing_detail = None
            goal.evidence_history.append(
                EvidenceEntry(
                    turn_id=event.turn_id,
                    value=event.value,
                    unit=event.unit,
                    status=GoalStatus.ANSWERED,
                    evidence=event.evidence,
                )
            )
            if goal.offer_id != "supplier":
                ledger.active_offer_id = goal.offer_id
                # M9-D: implicit supplier-capability inference — a supplier who
                # quotes prices / stock / delivery IS willing to rent. Breaks the
                # Tier-1 deadlock where rental_available stayed PENDING forever
                # (反问型剧本复盘：报价后仍卡在能力阻断项，永远进不了收尾).
                if goal.status == GoalStatus.ANSWERED and not goal.is_alternative:
                    cls._infer_supplier_capability(ledger)
            elif not goal.depends_on:
                # Root supplier qualification field (e.g. rental_available / supply_available)
                if event.value is True:
                    ledger.business_match = "matched"
                elif event.value is False:
                    ledger.business_match = "not_matched"
                    ledger.hangup_reason = HangupReason.SUPPLIER_NOT_MATCHED
                    cls._cascade_not_applicable(ledger, goal.field_id)
            return True

        if event.event_type == GoalEventType.FIELD_PARTIAL:
            if goal.status == GoalStatus.ANSWERED:
                return False
            goal.status = GoalStatus.PARTIAL
            if event.value is not None:
                goal.value = event.value
            if event.unit is not None:
                goal.unit = event.unit
            if event.missing_detail:
                goal.missing_detail = event.missing_detail
            goal.evidence_history.append(
                EvidenceEntry(
                    turn_id=event.turn_id,
                    value=event.value,
                    unit=event.unit,
                    status=goal.status,
                    evidence=event.evidence,
                    missing_detail=event.missing_detail,
                )
            )
            if goal.offer_id != "supplier":
                ledger.active_offer_id = goal.offer_id
            return True

        if event.event_type == GoalEventType.FIELD_DEFERRED:
            # Never downgrade an already ANSWERED goal to DEFERRED.
            if goal.status == GoalStatus.ANSWERED:
                return False
            goal.status = GoalStatus.DEFERRED
            goal.missing_detail = event.missing_detail or event.evidence
            goal.evidence_history.append(
                EvidenceEntry(
                    turn_id=event.turn_id,
                    value=event.value,
                    unit=event.unit,
                    status=GoalStatus.DEFERRED,
                    evidence=event.evidence,
                    missing_detail=goal.missing_detail,
                )
            )
            return True

        return False

    @classmethod
    def _infer_supplier_capability(cls, ledger: GoalLedger) -> None:
        """M9-D: boolean supplier blockers pending + concrete offer facts answered
        ⇒ infer capability=True (隐式确认可承接), so the call can reach wrapup."""
        for g in ledger.goals.values():
            if (
                g.offer_id == "supplier"
                and g.status == GoalStatus.PENDING
                and g.field_id in ("rental_available", "supplier_capability", "supply_available")
            ):
                spec = ledger.field_specs.get(g.field_id)
                if spec is None or spec.value_type != "boolean":
                    continue
                g.status = GoalStatus.ANSWERED
                g.value = True
                g.evidence_history.append(
                    EvidenceEntry(
                        turn_id=0,
                        value=True,
                        status=GoalStatus.ANSWERED,
                        evidence="已直接报价/确认现货，隐式确认可承接",
                    )
                )

    @classmethod
    def apply_batch(cls, ledger: GoalLedger, events: Iterable[GoalEvent]) -> int:
        """Apply multiple GoalEvents in order; returns number of applied changes."""
        applied = 0
        for event in events:
            if cls.apply(ledger, event):
                applied += 1
        return applied
