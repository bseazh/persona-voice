"""Unit tests for M0 universal schemas and cross-scenario profiles."""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from pydantic import ValidationError

from services.inquiry.schemas import (
    CallTaskSpec,
    FieldPriority,
    FieldScope,
    GoalEvent,
    GoalEventType,
    GoalInstance,
    GoalStatus,
    InquiryTaskSpec,
    SupplierRef,
    TransactionType,
)

PROFILES_DIR = Path(__file__).resolve().parents[2] / "services/inquiry/profiles"


class SchemaContractTests(unittest.TestCase):
    def test_workstation_rental_profile_validates(self) -> None:
        raw = json.loads((PROFILES_DIR / "workstation_rental.json").read_text(encoding="utf-8"))
        spec = InquiryTaskSpec.model_validate(raw)
        self.assertEqual(spec.profile_id, "workstation_rental")
        self.assertEqual(spec.transaction_type, TransactionType.RENTAL)
        self.assertEqual([s.id for s in spec.subjects], ["low_4070", "high_4090"])
        self.assertEqual(spec.internal_scoring["price_weight"], 60.0)
        self.assertEqual(spec.internal_scoring["delivery_weight"], 40.0)

    def test_workstation_rental_dual_profile_validates_without_code_change(self) -> None:
        # 阶段 6.6：equipment_purchase（跨行业设备采购）profile 已删除，
        # 通用校验语义改由第二份工作站 profile 覆盖。
        raw = json.loads((PROFILES_DIR / "workstation_rental_dual.json").read_text(encoding="utf-8"))
        spec = InquiryTaskSpec.model_validate(raw)
        self.assertEqual(spec.profile_id, "workstation_rental_dual")
        self.assertEqual(spec.transaction_type, TransactionType.RENTAL)
        self.assertEqual(spec.subjects[0].id, "low_spec")

    def test_goal_event_rejects_empty_or_whitespace_evidence(self) -> None:
        with self.assertRaises(ValidationError):
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=1,
                offer_id="low_4070",
                field_id="stock_status",
                value="in_stock",
                evidence="",
            )
        with self.assertRaises(ValidationError):
            GoalEvent(
                event_type=GoalEventType.FIELD_OBSERVED,
                turn_id=1,
                offer_id="low_4070",
                field_id="stock_status",
                value="in_stock",
                evidence="   ",
            )

    def test_call_task_spec_strips_internal_budget_and_scoring(self) -> None:
        raw = json.loads((PROFILES_DIR / "workstation_rental.json").read_text(encoding="utf-8"))
        raw["internal_budget"] = {"max_monthly_4070": 1000, "max_monthly_4090": 2000}
        inquiry = InquiryTaskSpec.model_validate(raw)
        supplier = SupplierRef(
            supplier_id="sup_youyi",
            name="优易电脑租赁（深圳）有限公司",
            phone="0755-25518069",
        )
        call_task = CallTaskSpec.from_inquiry_task(inquiry, supplier, call_task_id="call_001")
        dumped = call_task.model_dump()
        self.assertNotIn("internal_scoring", dumped)
        self.assertNotIn("internal_budget", dumped)
        self.assertFalse(call_task.guardrails.allow_budget_disclosure)
        self.assertFalse(call_task.guardrails.allow_order_commitment)

    def test_call_task_spec_forbids_injecting_internal_fields(self) -> None:
        raw = json.loads((PROFILES_DIR / "workstation_rental.json").read_text(encoding="utf-8"))
        inquiry = InquiryTaskSpec.model_validate(raw)
        supplier = SupplierRef(supplier_id="s1", name="测试供应商", phone="13800138000")
        call_task = CallTaskSpec.from_inquiry_task(inquiry, supplier, call_task_id="call_002")
        payload = call_task.model_dump()
        payload["internal_budget"] = {"secret": 9999}
        with self.assertRaises(ValidationError):
            CallTaskSpec.model_validate(payload)


class M7DynamicGoalContractTests(unittest.TestCase):
    """M7 Wave 0 frozen contract: SUB_GOAL_SPAWNED / spawn_* / is_dynamic."""

    def test_sub_goal_spawned_event_type_exists(self) -> None:
        self.assertEqual(GoalEventType.SUB_GOAL_SPAWNED.value, "SUB_GOAL_SPAWNED")

    def test_goal_event_spawn_fields_default_optional(self) -> None:
        event = GoalEvent(
            event_type=GoalEventType.FIELD_OBSERVED,
            turn_id=3,
            offer_id="low_4070",
            field_id="monthly_price",
            value=850,
            evidence="850一个月",
        )
        self.assertIsNone(event.spawn_label)
        self.assertIsNone(event.spawn_question_hint)

        spawned = GoalEvent(
            event_type=GoalEventType.SUB_GOAL_SPAWNED,
            turn_id=5,
            offer_id="low_4070",
            field_id="hidden_fee_mgmt",
            spawn_label="管理费",
            spawn_question_hint="除租金外是否另收管理费？",
            evidence="另收800管理费",
        )
        self.assertEqual(spawned.spawn_label, "管理费")
        self.assertEqual(spawned.spawn_question_hint, "除租金外是否另收管理费？")

    def test_goal_event_spawned_still_requires_evidence(self) -> None:
        with self.assertRaises(ValidationError):
            GoalEvent(
                event_type=GoalEventType.SUB_GOAL_SPAWNED,
                turn_id=5,
                offer_id="low_4070",
                spawn_label="管理费",
                evidence=" ",
            )

    def test_goal_instance_is_dynamic_defaults_false_and_settable(self) -> None:
        planned = GoalInstance(
            key="low_4070#monthly_price",
            offer_id="low_4070",
            field_id="monthly_price",
            label="月租金",
            scope=FieldScope.OFFER,
            priority=FieldPriority.REQUIRED,
        )
        self.assertFalse(planned.is_dynamic)
        self.assertEqual(planned.status, GoalStatus.PENDING)

        dynamic = GoalInstance(
            key="low_4070#hidden_fee_mgmt",
            offer_id="low_4070",
            field_id="hidden_fee_mgmt",
            label="管理费",
            scope=FieldScope.OFFER_TERM,
            priority=FieldPriority.REQUIRED,
            is_dynamic=True,
            question_hint="除租金外是否另收管理费？",
        )
        self.assertTrue(dynamic.is_dynamic)


if __name__ == "__main__":
    unittest.main()
