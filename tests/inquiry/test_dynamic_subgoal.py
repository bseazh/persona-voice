"""M7 T7.1 0-token unit tests: in-call dynamically spawned sub-goals.

Covers (all offline / deterministic / zero token):
1. GoalLedger.add_dynamic_goal creation + is_dynamic / REQUIRED / evidence chain;
2. Anti-divergence cap: max 3 dynamic goals per offer_id (4th spawn rejected);
3. StateReducer SUB_GOAL_SPAWNED handling + Tier 2 dynamic-first asking + 核销;
4. HeuristicRuleExtractor emitting SUB_GOAL_SPAWNED for 4 hidden-clause families
   (management fee / deposit 押三付一 / SF-collect-only / minimum lease term),
   with verbatim non-empty evidence, and zero regression when a static goal
   already covers the topic.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from services.inquiry.goal_manager import (
    GoalLedger,
    StateReducer,
    make_goal_key,
    render_wrapup_summary,
    select_next,
)
from services.inquiry.phone_agent.event_extractor import HeuristicRuleExtractor
from services.inquiry.schemas import (
    CallTaskSpec,
    FieldPriority,
    FieldScope,
    GoalEvent,
    GoalEventType,
    GoalStatus,
    InquiryTaskSpec,
    SupplierRef,
)

PROFILES_DIR = REPO_ROOT / "services/inquiry/profiles"


def _load_call_task(profile_filename: str = "workstation_rental.json") -> CallTaskSpec:
    raw = json.loads((PROFILES_DIR / profile_filename).read_text(encoding="utf-8"))
    inquiry = InquiryTaskSpec.model_validate(raw)
    supplier = SupplierRef(
        supplier_id="sup_dyn_001",
        name="优易电脑租赁（深圳）有限公司",
        phone="0755-25518069",
    )
    return CallTaskSpec.from_inquiry_task(inquiry, supplier, call_task_id="call_dyn_001")


def _empty_ledger() -> GoalLedger:
    """Minimal ledger without any planned offer/field goals (unplanned-clause cases)."""
    return GoalLedger(
        call_task_id="call_dyn_empty",
        parent_task_id="task_dyn",
        supplier_id="sup_dyn_empty",
        supplier_name="测试供应商",
    )


def _spawn_event(
    offer_id: str = "low_4070",
    field_id: str = "hidden_management_fee",
    turn_id: int = 5,
    evidence: str = "除了租金每个月还要另收200元管理费",
) -> GoalEvent:
    return GoalEvent(
        event_type=GoalEventType.SUB_GOAL_SPAWNED,
        turn_id=turn_id,
        offer_id=offer_id,
        field_id=field_id,
        spawn_label="管理费",
        spawn_question_hint="每月管理费金额与是否可免",
        evidence=evidence,
    )


def _qualify_supplier(ledger: GoalLedger) -> None:
    StateReducer.apply(
        ledger,
        GoalEvent(
            event_type=GoalEventType.FIELD_OBSERVED,
            turn_id=1,
            offer_id="supplier",
            field_id="rental_available",
            value=True,
            evidence="可以，我们专做企业实体工作站租赁",
        ),
    )


class DynamicGoalCreationTests(unittest.TestCase):
    """① Dynamic spawn creation & is_dynamic marking."""

    def test_add_dynamic_goal_creates_required_dynamic_goal_with_evidence(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        goal = ledger.add_dynamic_goal(
            "low_4070",
            "hidden_management_fee",
            "管理费",
            "每月管理费金额与是否可免",
            "除了租金每个月还要另收200元管理费",
            turn_id=6,
        )
        self.assertIsNotNone(goal)
        self.assertTrue(goal.is_dynamic)
        self.assertEqual(goal.priority, FieldPriority.REQUIRED)
        self.assertEqual(goal.scope, FieldScope.OFFER)
        self.assertEqual(goal.key, "low_4070:hidden_management_fee")
        self.assertEqual(goal.status, GoalStatus.PENDING)
        self.assertEqual(goal.question_hint, "每月管理费金额与是否可免")
        self.assertEqual(len(goal.evidence_history), 1)
        self.assertEqual(
            goal.evidence_history[0].evidence, "除了租金每个月还要另收200元管理费"
        )
        self.assertEqual(goal.evidence_history[0].turn_id, 6)
        # Planned goals are never marked dynamic (Wave 0 default contract).
        self.assertFalse(ledger.get_goal("low_4070", "stock_status").is_dynamic)

    def test_add_dynamic_goal_rejects_blank_inputs_and_duplicate_keys(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        self.assertIsNone(
            ledger.add_dynamic_goal("low_4070", "  ", "管理费", "提示", "证据")
        )
        self.assertIsNone(ledger.add_dynamic_goal("low_4070", "hidden_management_fee", "", "提示", "证据"))
        self.assertIsNone(ledger.add_dynamic_goal("low_4070", "hidden_management_fee", "管理费", "提示", "   "))
        first = ledger.add_dynamic_goal("low_4070", "hidden_management_fee", "管理费", "提示", "第一次原话")
        self.assertIsNotNone(first)
        # Duplicate key (static or dynamic) is never overwritten.
        self.assertIsNone(
            ledger.add_dynamic_goal("low_4070", "hidden_management_fee", "管理费2", "提示2", "第二次原话")
        )
        self.assertEqual(ledger.get_goal("low_4070", "hidden_management_fee").label, "管理费")
        # A same-field static goal also blocks the spawn (dedup by key).
        self.assertIsNone(
            ledger.add_dynamic_goal("low_4070", "stock_status", "库存", "提示", "原话")
        )

    def test_supplier_scoped_dynamic_goal_lands_on_supplier_offer(self) -> None:
        ledger = _empty_ledger()
        goal = ledger.add_dynamic_goal("supplier", "hidden_deposit_terms", "押金与押付方式", "押金金额与退还条件", "押金押三付一")
        self.assertIsNotNone(goal)
        self.assertEqual(goal.offer_id, "supplier")
        self.assertIn(make_goal_key("supplier", "hidden_deposit_terms"), ledger.goals)


class DynamicGoalCapTests(unittest.TestCase):
    """② Anti-divergence: max 3 dynamic goals per offer_id."""

    def test_fourth_dynamic_goal_under_same_offer_is_rejected(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        field_ids = ["hidden_management_fee", "hidden_installation_fee", "hidden_deposit_terms"]
        for fid in field_ids:
            goal = ledger.add_dynamic_goal(
                "low_4070", fid, f"标签-{fid}", "追问提示", "供应商原话证据"
            )
            self.assertIsNotNone(goal, fid)
        dynamic = [g for g in ledger.goals.values() if g.is_dynamic and g.offer_id == "low_4070"]
        self.assertEqual(len(dynamic), 3)

        # 4th spawn on the SAME offer: rejected/ignored, existing behaviour untouched.
        rejected = ledger.add_dynamic_goal(
            "low_4070", "hidden_min_lease_term", "最低租期", "追问提示", "需签最低两年"
        )
        self.assertIsNone(rejected)
        dynamic_after = [g for g in ledger.goals.values() if g.is_dynamic and g.offer_id == "low_4070"]
        self.assertEqual(len(dynamic_after), 3)
        self.assertNotIn("low_4070:hidden_min_lease_term", ledger.goals)

    def test_cap_is_per_offer_other_offer_still_accepts_and_reducer_enforces_cap(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        for fid in ("hidden_management_fee", "hidden_installation_fee", "hidden_deposit_terms"):
            self.assertIsNotNone(
                ledger.add_dynamic_goal("low_4070", fid, fid, "提示", "原话")
            )
        # A different offer_id still has its own budget of 3.
        self.assertIsNotNone(
            ledger.add_dynamic_goal("high_4090", "hidden_management_fee", "管理费", "提示", "原话")
        )

        # Reducer-level on a fresh ledger: 3 spawns under low_4070 succeed,
        # the 4th SUB_GOAL_SPAWNED under the same offer is a designed no-op.
        reducer_ledger = GoalLedger.from_call_task(_load_call_task())
        for fid in ("hidden_management_fee", "hidden_installation_fee", "hidden_deposit_terms"):
            self.assertTrue(StateReducer.apply(reducer_ledger, _spawn_event(field_id=fid)))
        applied = StateReducer.apply(
            reducer_ledger, _spawn_event(field_id="hidden_min_lease_term")
        )
        self.assertFalse(applied)
        self.assertNotIn("low_4070:hidden_min_lease_term", reducer_ledger.goals)
        # Duplicate re-emission of an already spawned clause is also ignored.
        self.assertFalse(
            StateReducer.apply(reducer_ledger, _spawn_event(field_id="hidden_management_fee"))
        )


class Tier2DynamicPriorityTests(unittest.TestCase):
    """③ Tier 2 (active-offer completion) asks dynamic goals before static ones; 核销 works."""

    def test_spawned_goal_is_asked_first_in_tier2_then_settled(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        _qualify_supplier(ledger)

        # No active offer yet: planned flow would go to Tier 3 static required goals.
        d_before = select_next(ledger, remaining_seconds=540)
        self.assertEqual(d_before.tier, 3)

        # Supplier blurts a hidden fee mid-call -> dynamic spawn under low_4070.
        self.assertTrue(StateReducer.apply(ledger, _spawn_event()))
        spawned = ledger.get_goal("low_4070", "hidden_management_fee")
        self.assertTrue(spawned.is_dynamic)
        self.assertEqual(spawned.status, GoalStatus.PENDING)
        # The spawn anchors the conversation onto that offer (就近追问).
        self.assertEqual(ledger.active_offer_id, "low_4070")

        # Tier 2 now prioritises the dynamic goal over every static REQUIRED goal.
        d_dynamic = select_next(ledger, remaining_seconds=530)
        self.assertEqual(d_dynamic.tier, 2)
        self.assertEqual(d_dynamic.reason, "stay_on_active_offer_required")
        self.assertEqual(d_dynamic.focus_goal.key, "low_4070:hidden_management_fee")
        self.assertTrue(d_dynamic.focus_goal.is_dynamic)

        # Supplier answers the fee -> FIELD_OBSERVED settles (核销) the dynamic goal.
        StateReducer.apply(
            ledger,
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=6,
                offer_id="low_4070",
                field_id="hidden_management_fee",
                value=200,
                unit="CNY/月",
                evidence="管理费一个月200，物料费另算",
            ),
        )
        settled = ledger.get_goal("low_4070", "hidden_management_fee")
        self.assertEqual(settled.status, GoalStatus.ANSWERED)
        self.assertEqual(settled.value, 200)
        # Evidence chain keeps both the spawn quote and the answer quote.
        self.assertEqual(len(settled.evidence_history), 2)

        # Flow returns to the planned static goals (no longer stuck on the dynamic one).
        d_after = select_next(ledger, remaining_seconds=520)
        self.assertNotEqual(d_after.focus_goal.key, "low_4070:hidden_management_fee")
        self.assertFalse(d_after.focus_goal.is_dynamic)

    def test_dynamic_pending_goal_blocks_premature_normal_completion_and_wrapup_lists_it(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        _qualify_supplier(ledger)
        StateReducer.apply(ledger, _spawn_event())

        # Mark every planned goal resolved except the dynamic one.
        for g in ledger.goals.values():
            if not g.is_dynamic and not g.is_alternative and g.scope != FieldScope.SUPPLIER:
                g.status = GoalStatus.ANSWERED
        wrapup = render_wrapup_summary(ledger)
        self.assertIn("管理费", wrapup)

    def test_supplier_scoped_spawn_does_not_steal_active_offer(self) -> None:
        ledger = GoalLedger.from_call_task(_load_call_task())
        _qualify_supplier(ledger)
        StateReducer.apply(
            ledger,
            GoalEvent(
                event_type=GoalEventType.FIELD_PARTIAL,
                turn_id=2,
                offer_id="high_4090",
                field_id="rental_price",
                dimension_key="term_months=12",
                value=1850,
                missing_detail="未说明是否含税",
                evidence="高配4090一年租1850",
            ),
        )
        self.assertEqual(ledger.active_offer_id, "high_4090")
        StateReducer.apply(
            ledger,
            GoalEvent(
                event_type=GoalEventType.SUB_GOAL_SPAWNED,
                turn_id=3,
                offer_id="supplier",
                field_id="hidden_shipping_restriction",
                spawn_label="物流/到付方式",
                spawn_question_hint="发货物流方式与运费承担方",
                evidence="发货只能顺丰到付",
            ),
        )
        # Generic (supplier-scoped) spawn keeps the current active offer untouched.
        self.assertEqual(ledger.active_offer_id, "high_4090")
        # Tier 2 stays on the partial first; the supplier-scoped dynamic goal is
        # still reachable later via Tier 3 (REQUIRED + unresolved).
        d = select_next(ledger, remaining_seconds=500)
        self.assertEqual(d.tier, 2)
        self.assertEqual(d.focus_goal.key, "high_4090:rental_price:term_months=12")
        StateReducer.apply(
            ledger,
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=4,
                offer_id="high_4090",
                field_id="rental_price",
                dimension_key="term_months=12",
                value=1850,
                unit="CNY/月(含税)",
                evidence="1850含税",
            ),
        )
        d3 = select_next(ledger, remaining_seconds=490)
        # high_4090 still has pending static REQUIRED goals -> Tier 2 keeps asking them
        self.assertEqual(d3.tier, 2)
        self.assertFalse(d3.focus_goal.is_dynamic)
        # Once the active offer's planned goals are settled, the supplier-scoped
        # dynamic goal surfaces through Tier 3 (REQUIRED + unresolved).
        for g in ledger.goals.values():
            if g.offer_id == "high_4090" and not g.is_dynamic:
                g.status = GoalStatus.ANSWERED
        d4 = select_next(ledger, remaining_seconds=480)
        self.assertEqual(d4.tier, 3)
        self.assertEqual(d4.focus_goal.field_id, "hidden_shipping_restriction")
        self.assertTrue(d4.focus_goal.is_dynamic)


class HiddenClauseExtractorTests(unittest.TestCase):
    """④ HeuristicRuleExtractor emits SUB_GOAL_SPAWNED for unplanned hidden clauses."""

    def _extract(self, ledger: GoalLedger, text: str, turn_id: int = 3):
        return asyncio.run(
            HeuristicRuleExtractor().extract(ledger, [("supplier", text)], turn_id)
        )

    def _assert_single_spawn(self, events, text: str, field_id: str, label: str):
        spawns = [e for e in events if e.event_type == GoalEventType.SUB_GOAL_SPAWNED]
        self.assertEqual(len(spawns), 1, f"expect exactly 1 spawn for {text!r}, got {spawns}")
        ev = spawns[0]
        self.assertEqual(ev.field_id, field_id)
        self.assertEqual(ev.spawn_label, label)
        self.assertTrue(ev.spawn_question_hint, "spawn_question_hint must be non-empty")
        self.assertTrue(ev.evidence, "evidence must be non-empty")
        # Evidence red line: verbatim continuous fragment of the supplier utterance.
        self.assertIn(ev.evidence, text)
        return ev

    def test_management_fee_spawns_dynamic_goal(self) -> None:
        ledger = _empty_ledger()
        text = "租金没问题，不过除了租金每个月还要另收200元管理费。"
        events = self._extract(ledger, text)
        self._assert_single_spawn(events, text, "hidden_management_fee", "管理费")

    def test_installation_fee_spawns_dynamic_goal(self) -> None:
        ledger = _empty_ledger()
        text = "送货上门，但是装机费另算，一次500。"
        events = self._extract(ledger, text)
        self._assert_single_spawn(events, text, "hidden_installation_fee", "装机/安装费")

    def test_deposit_san_yi_spawns_dynamic_goal_when_no_static_goal(self) -> None:
        ledger = _empty_ledger()
        text = "付款方式是押金押三付一，退租的时候退还。"
        events = self._extract(ledger, text)
        self._assert_single_spawn(events, text, "hidden_deposit_terms", "押金与押付方式")

    def test_sf_collect_only_spawns_dynamic_goal(self) -> None:
        ledger = _empty_ledger()
        text = "机器发出去之后只能顺丰到付，运费到付您那边承担。"
        events = self._extract(ledger, text)
        self._assert_single_spawn(events, text, "hidden_shipping_restriction", "物流/到付方式")

    def test_minimum_lease_term_spawns_dynamic_goal(self) -> None:
        ledger = _empty_ledger()
        text = "这个价可以，不过需签最低两年，最低租期两年起。"
        events = self._extract(ledger, text)
        self._assert_single_spawn(events, text, "hidden_min_lease_term", "最低租期")

    def test_two_clauses_in_one_utterance_spawn_two_goals(self) -> None:
        ledger = _empty_ledger()
        text = "除了租金每月另收200元管理费，押金押三付一。"
        events = self._extract(ledger, text)
        spawns = [e for e in events if e.event_type == GoalEventType.SUB_GOAL_SPAWNED]
        self.assertEqual(
            {(e.field_id) for e in spawns},
            {"hidden_management_fee", "hidden_deposit_terms"},
        )
        for ev in spawns:
            self.assertTrue(ev.evidence)
            self.assertIn(ev.evidence, text)
        # End-to-end through the reducer: both dynamic goals exist with evidence.
        self.assertEqual(StateReducer.apply_batch(ledger, spawns), 2)
        self.assertTrue(ledger.get_goal("supplier", "hidden_management_fee").is_dynamic)
        self.assertTrue(ledger.get_goal("supplier", "hidden_deposit_terms").is_dynamic)

    def test_static_goal_covering_topic_suppresses_spawn_zero_regression(self) -> None:
        """Workstation-rental planned scenarios own 押金 via extra_fees_and_deposit;
        the rule layer must keep its exact M1-M5 behaviour there (no spawn)."""
        ledger = GoalLedger.from_call_task(_load_call_task())
        self.assertIsNotNone(ledger.get_goal("low_4070", "extra_fees_and_deposit"))
        text = "押金低配1000高配2000，深圳市内免费送装免运费。"
        events = self._extract(ledger, text)
        self.assertEqual(
            [e for e in events if e.event_type == GoalEventType.SUB_GOAL_SPAWNED],
            [],
            "押金 must NOT spawn when extra_fees_and_deposit static goal exists",
        )
        observed = [
            e for e in events
            if e.event_type == GoalEventType.FIELD_OBSERVED
            and e.field_id == "extra_fees_and_deposit"
        ]
        self.assertTrue(observed, "static extra_fees_and_deposit routing must keep working")

    def test_spawn_is_idempotent_across_turns_and_rule_channel_can_settle(self) -> None:
        ledger = _empty_ledger()
        text = "除了租金每个月还要另收200元管理费。"
        first = self._extract(ledger, text, turn_id=3)
        self.assertEqual(StateReducer.apply_batch(ledger, first), 1)
        # Same clause mentioned again later: no second spawn (already tracked).
        second = self._extract(ledger, text, turn_id=4)
        self.assertEqual(
            [e for e in second if e.event_type == GoalEventType.SUB_GOAL_SPAWNED],
            [],
        )
        # When the supplier details the fee again, the rule channel settles the goal.
        answer = self._extract(ledger, "对，管理费一个月200，不能再少了。", turn_id=5)
        observed = [
            e for e in answer
            if e.event_type == GoalEventType.FIELD_OBSERVED
            and e.field_id == "hidden_management_fee"
        ]
        self.assertTrue(observed)
        self.assertEqual(StateReducer.apply_batch(ledger, observed), 1)
        self.assertEqual(
            ledger.get_goal("supplier", "hidden_management_fee").status,
            GoalStatus.ANSWERED,
        )

    def test_koufu_false_positive_is_not_matched(self) -> None:
        """「收到付款」 must never read as a 到付 shipping restriction (S07 regression)."""
        ledger = GoalLedger.from_call_task(_load_call_task())
        events = self._extract(ledger, "从收到付款起算，3个工作日送到深圳现场。")
        self.assertEqual(
            [e for e in events if e.event_type == GoalEventType.SUB_GOAL_SPAWNED], []
        )


if __name__ == "__main__":
    unittest.main()
