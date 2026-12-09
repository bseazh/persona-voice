"""Deterministic 0-token unit tests for M1 Goal Manager (GM-01 through GM-10 + cross-scenario)."""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from services.inquiry.goal_manager import (
    GoalLedger,
    StateReducer,
    can_end_call,
    make_goal_key,
    render_context_snapshot,
    render_wrapup_summary,
    select_next,
)
from services.inquiry.schemas import (
    CallPhase,
    CallTaskSpec,
    FieldPriority,
    GoalEvent,
    GoalEventType,
    GoalStatus,
    HangupReason,
    InquiryTaskSpec,
    SupplierRef,
)

PROFILES_DIR = Path(__file__).resolve().parents[2] / "services/inquiry/profiles"


def _load_call_task(profile_filename: str = "workstation_rental.json") -> CallTaskSpec:
    raw = json.loads((PROFILES_DIR / profile_filename).read_text(encoding="utf-8"))
    inquiry = InquiryTaskSpec.model_validate(raw)
    supplier = SupplierRef(
        supplier_id="sup_001",
        name="优易电脑租赁（深圳）有限公司",
        phone="0755-25518069",
    )
    return CallTaskSpec.from_inquiry_task(inquiry, supplier, call_task_id="call_test_001")


class GoalManagerTests(unittest.TestCase):
    def test_gm01_qualify_supplier_first_tier1(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        directive = select_next(ledger, remaining_seconds=580)
        self.assertEqual(directive.tier, 1)
        self.assertEqual(directive.phase, CallPhase.QUALIFY)
        self.assertEqual(directive.action, "ask_goal")
        self.assertIsNotNone(directive.focus_goal)
        self.assertEqual(directive.focus_goal.field_id, "rental_available")

    def test_gm02_not_matched_cascades_not_applicable_and_closes_tier0(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        StateReducer.apply(
            ledger,
            GoalEvent(
                event_type=GoalEventType.NOT_MATCHED,
                turn_id=1,
                evidence="我们只做整机销售，不做租赁业务",
            ),
        )
        self.assertEqual(ledger.business_match, "not_matched")
        self.assertEqual(ledger.hangup_reason, HangupReason.SUPPLIER_NOT_MATCHED)
        # All dependent price/stock goals must cascade to NOT_APPLICABLE
        self.assertEqual(
            ledger.get_goal("low_4070", "stock_status").status, GoalStatus.NOT_APPLICABLE
        )
        self.assertEqual(
            ledger.get_goal("high_4090", "rental_price", "term_months=12").status,
            GoalStatus.NOT_APPLICABLE,
        )
        directive = select_next(ledger, remaining_seconds=550)
        self.assertEqual(directive.tier, 0)
        self.assertEqual(directive.action, "wrapup_close")
        allowed, _ = can_end_call(ledger, HangupReason.SUPPLIER_NOT_MATCHED)
        self.assertTrue(allowed)

    def test_gm03_out_of_order_multi_field_answer_resolves_all_in_one_turn(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        events = [
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=1,
                offer_id="supplier",
                field_id="rental_available",
                value=True,
                evidence="可以，我们深圳这边专做企业实体工作站租赁",
            ),
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=1,
                offer_id="low_4070",
                field_id="stock_status",
                value="2台整机现货",
                evidence="4070现在有2台整机现货",
            ),
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=1,
                offer_id="low_4070",
                field_id="rental_price",
                dimension_key="term_months=6",
                value=800,
                unit="CNY/月",
                evidence="4070半年租800一个月含税",
            ),
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=1,
                offer_id="low_4070",
                field_id="rental_price",
                dimension_key="term_months=12",
                value=700,
                unit="CNY/月",
                evidence="一年租700一个月含税",
            ),
        ]
        applied = StateReducer.apply_batch(ledger, events)
        self.assertEqual(applied, 4)
        self.assertEqual(ledger.get_goal("low_4070", "stock_status").status, GoalStatus.ANSWERED)
        self.assertEqual(
            ledger.get_goal("low_4070", "rental_price", "term_months=6").status,
            GoalStatus.ANSWERED,
        )
        directive = select_next(ledger, remaining_seconds=540)
        self.assertEqual(directive.tier, 2)
        self.assertEqual(directive.focus_goal.offer_id, "low_4070")
        self.assertNotIn(
            directive.focus_goal.field_id, ("rental_available", "stock_status", "rental_price")
        )

    def test_gm04_partial_in_active_offer_triggers_tier2_followup(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        StateReducer.apply_batch(
            ledger,
            [
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=1,
                    offer_id="supplier",
                    field_id="rental_available",
                    value=True,
                    evidence="可以租",
                ),
                GoalEvent(
                    event_type=GoalEventType.FIELD_PARTIAL,
                    turn_id=2,
                    offer_id="low_4070",
                    field_id="rental_price",
                    dimension_key="term_months=6",
                    value=800,
                    unit="CNY/月",
                    missing_detail="未说明是否含税及开票类型",
                    evidence="4070半年租一个月800",
                ),
            ],
        )
        directive = select_next(ledger, remaining_seconds=500)
        self.assertEqual(directive.tier, 2)
        self.assertEqual(directive.reason, "complete_partial_in_active_offer")
        self.assertEqual(directive.focus_goal.key, "low_4070:rental_price:term_months=6")

    def test_gm05_field_correction_preserves_both_verbatim_evidences(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        StateReducer.apply(
            ledger,
            GoalEvent(
                event_type=GoalEventType.FIELD_PARTIAL,
                turn_id=5,
                offer_id="low_4070",
                field_id="rental_price",
                dimension_key="term_months=6",
                value=800,
                unit="CNY/月",
                missing_detail="未说明含税",
                evidence="半年租800一个月",
            ),
        )
        StateReducer.apply(
            ledger,
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=7,
                offer_id="low_4070",
                field_id="rental_price",
                dimension_key="term_months=6",
                value=904,
                unit="CNY/月(含13%专票)",
                evidence="800是未税，开13个点专票含税904一个月",
            ),
        )
        goal = ledger.get_goal("low_4070", "rental_price", "term_months=6")
        self.assertEqual(goal.status, GoalStatus.ANSWERED)
        self.assertEqual(goal.value, 904)
        self.assertEqual(len(goal.evidence_history), 2)
        self.assertEqual(goal.evidence_history[0].value, 800)
        self.assertEqual(goal.evidence_history[1].value, 904)

    def test_gm06_alternative_offer_isolated_from_primary_subject(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        StateReducer.apply_batch(
            ledger,
            [
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=1,
                    offer_id="supplier",
                    field_id="rental_available",
                    value=True,
                    evidence="可以租",
                ),
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=3,
                    offer_id="high_4090",
                    field_id="stock_status",
                    value="out_of_stock",
                    evidence="4090现在没有现货",
                ),
                GoalEvent(
                    event_type=GoalEventType.OFFER_ADDED,
                    turn_id=3,
                    offer_id="alt_1",
                    alt_label="RTX 5080 整机",
                    evidence="5080倒是有现货，一年租大概1500一个月",
                ),
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=3,
                    offer_id="alt_1",
                    field_id="rental_price",
                    dimension_key="term_months=12",
                    value=1500,
                    unit="CNY/月",
                    evidence="5080一年租大概1500一个月",
                ),
            ],
        )
        # 4090 stock is ANSWERED("out_of_stock"), NOT PENDING
        self.assertEqual(ledger.get_goal("high_4090", "stock_status").status, GoalStatus.ANSWERED)
        self.assertEqual(ledger.get_goal("high_4090", "stock_status").value, "out_of_stock")
        # 5080 price is isolated in alt_1 and never pollutes high_4090
        self.assertIn("alt_1", ledger.alternative_offer_ids)
        self.assertEqual(
            ledger.get_goal("alt_1", "rental_price", "term_months=12").value, 1500
        )
        self.assertIsNone(ledger.get_goal("high_4090", "rental_price", "term_months=12").value)

    def test_gm07_deferred_goal_skipped_and_recorded_for_followup(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        StateReducer.apply_batch(
            ledger,
            [
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=1,
                    offer_id="supplier",
                    field_id="rental_available",
                    value=True,
                    evidence="能租",
                ),
                GoalEvent(
                    event_type=GoalEventType.FIELD_DEFERRED,
                    turn_id=4,
                    offer_id="high_4090",
                    field_id="delivery_time",
                    missing_detail="需查库房，下午两点回复",
                    evidence="4090调货多久得问库房，下午给你答复",
                ),
            ],
        )
        goal = ledger.get_goal("high_4090", "delivery_time")
        self.assertEqual(goal.status, GoalStatus.DEFERRED)
        directive = select_next(ledger, remaining_seconds=450)
        self.assertNotEqual(directive.focus_goal.key, "high_4090:delivery_time")
        unresolved_keys = {(u.offer_id, u.field_id, u.status) for u in ledger.export_unresolved()}
        self.assertIn(("high_4090", "delivery_time", GoalStatus.DEFERRED), unresolved_keys)

    def test_gm08_partial_auto_degrades_to_deferred_after_max_asks(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        key = make_goal_key("low_4070", "delivery_time")
        StateReducer.apply(
            ledger,
            GoalEvent(
                event_type=GoalEventType.FIELD_PARTIAL,
                turn_id=2,
                offer_id="low_4070",
                field_id="delivery_time",
                value="三天",
                missing_detail="未说明起算日和工作日/自然日",
                evidence="差不多三天吧",
            ),
        )
        self.assertFalse(ledger.mark_asked(key))  # ask_count = 1
        self.assertEqual(ledger.goals[key].status, GoalStatus.PARTIAL)
        self.assertTrue(ledger.mark_asked(key))  # ask_count = 2 -> auto-degrade
        self.assertEqual(ledger.goals[key].status, GoalStatus.DEFERRED)

    def test_gm09_hard_interrupt_on_time_buffer_or_rejection(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        # Time buffer <= 40s triggers Tier 0 wrapup_close
        d_time = select_next(ledger, remaining_seconds=35)
        self.assertEqual(d_time.tier, 0)
        self.assertEqual(d_time.action, "wrapup_close")

        # Rejection / wrong number triggers Tier 0 hard_hangup
        StateReducer.apply(
            ledger,
            GoalEvent(
                event_type=GoalEventType.CALL_REJECTED,
                turn_id=1,
                is_wrong_number=True,
                evidence="你打错了，我们不是卖电脑的",
            ),
        )
        d_rej = select_next(ledger, remaining_seconds=500)
        self.assertEqual(d_rej.tier, 0)
        self.assertEqual(d_rej.action, "hard_hangup")
        self.assertEqual(ledger.hangup_reason, HangupReason.WRONG_NUMBER)

    def test_gm10_all_required_resolved_transitions_confirm_then_close(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        # Cannot end prematurely with normal_completion
        allowed_early, reason_early = can_end_call(ledger, HangupReason.NORMAL_COMPLETION)
        self.assertFalse(allowed_early)
        self.assertIn("unresolved_required_goal", reason_early)

        # Mark all primary goals answered/deferred
        for g in ledger.goals.values():
            if not g.is_alternative:
                g.status = (
                    GoalStatus.ANSWERED
                    if g.priority == FieldPriority.REQUIRED
                    else GoalStatus.DEFERRED
                )
        ledger.business_match = "matched"

        d_confirm = select_next(ledger, remaining_seconds=300)
        self.assertEqual(d_confirm.tier, 4)
        self.assertEqual(d_confirm.phase, CallPhase.CONFIRM)
        self.assertEqual(d_confirm.action, "confirm_summary")

        ledger.summary_confirmed = True
        d_close = select_next(ledger, remaining_seconds=280)
        self.assertEqual(d_close.tier, 4)
        self.assertEqual(d_close.phase, CallPhase.CLOSE)
        self.assertEqual(d_close.action, "wrapup_close")
        allowed_done, _ = can_end_call(ledger, HangupReason.NORMAL_COMPLETION)
        self.assertTrue(allowed_done)

    def test_snapshot_stays_compact_and_cross_scenario_works(self) -> None:
        # 阶段 6.6：equipment_purchase.json（跨行业设备采购）已删除，跨 profile
        # 场景改用 workstation_rental.json（本文件其余用例用 workstation_rental_dual）。
        ledger = GoalLedger.from_call_task(_load_call_task("workstation_rental.json"))
        d1 = select_next(ledger, remaining_seconds=590)
        self.assertEqual(d1.tier, 1)
        self.assertEqual(d1.focus_goal.field_id, "rental_available")

        StateReducer.apply(
            ledger,
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=1,
                offer_id="supplier",
                field_id="rental_available",
                value=True,
                evidence="4090工作站我们实体租赁直供",
            ),
        )
        d2 = select_next(ledger, remaining_seconds=560)
        self.assertEqual(d2.tier, 3)
        self.assertEqual(d2.focus_goal.field_id, "config_capability")

        snap = render_context_snapshot(ledger, d2)
        self.assertLessEqual(len(snap), 360)
        self.assertIn("完整配置配齐能力", snap)
        wrapup = render_wrapup_summary(ledger)
        self.assertIn("完整配置配齐能力", wrapup)

    def test_gm11_wrong_number_verdict_not_downgraded_by_generic_rejection(self) -> None:
        """Instant guardrail verdict WRONG_NUMBER must survive a later generic CALL_REJECTED
        (LLM extractors default is_wrong_number to False and would overwrite the reason)."""
        ledger = GoalLedger.from_call_task(_load_call_task())
        StateReducer.apply(
            ledger,
            GoalEvent(
                event_type=GoalEventType.CALL_REJECTED,
                turn_id=1,
                is_wrong_number=True,
                evidence="你打错了，我们不是电脑公司",
            ),
        )
        self.assertEqual(ledger.hangup_reason, HangupReason.WRONG_NUMBER)

        StateReducer.apply(
            ledger,
            GoalEvent(
                event_type=GoalEventType.CALL_REJECTED,
                turn_id=2,
                is_wrong_number=False,
                evidence="别再打了",
            ),
        )
        self.assertEqual(
            ledger.hangup_reason,
            HangupReason.WRONG_NUMBER,
            "generic rejection must not downgrade an established wrong-number verdict",
        )


if __name__ == "__main__":
    unittest.main()
