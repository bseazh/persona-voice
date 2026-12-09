"""0-Token unit tests for M7/T7.2 structured option-card clarifications & edited_fields."""
from __future__ import annotations

import json
import unittest

from services.inquiry.goal_manager import GoalLedger
from services.inquiry.main_agent import (
    ClarificationQuestion,
    apply_clarification_answers,
    apply_edited_fields,
    compile_call_tasks,
    load_profile,
    parse_requirement,
    parse_requirement_llm,
    parse_requirement_universal,
)
from services.inquiry.schemas import CallTaskSpec, FieldPriority, FieldScope, FieldSpec, SupplierRef


def _assert_valid_option_cards(tc: unittest.TestCase, questions: list[ClarificationQuestion]) -> None:
    tc.assertTrue(len(questions) >= 1, "Expected at least 1 clarification card")
    tc.assertLessEqual(len(questions), 3)
    for q in questions:
        tc.assertIn(q.selection_mode, ("single", "multi"))
        tc.assertTrue(3 <= len(q.options) <= 4, f"Expected 3~4 options for {q.field}, got {q.options}")
        tc.assertTrue(q.allow_custom)
        tc.assertEqual(len(q.options), len(set(q.options)))


class StructuredOptionCardTests(unittest.TestCase):
    def test_workstation_rental_offline_cards_have_options_and_modes(self) -> None:
        intake = parse_requirement("帮我租两台4090工作站")
        _assert_valid_option_cards(self, intake.clarification_questions)
        by_field = {q.field: q for q in intake.clarification_questions}
        self.assertEqual(by_field["delivery_city"].selection_mode, "single")
        self.assertEqual(by_field["rental_terms"].selection_mode, "multi")
        self.assertEqual(by_field["stock_policy"].selection_mode, "single")
        self.assertIn("深圳", by_field["delivery_city"].options)

    def test_unknown_industries_all_emit_option_cards(self) -> None:
        prompts = [
            "深圳办公室每日保洁月度报价",
            "铝合金CNC精密零件加工打样",
            "公司50人户外团建活动策划",
            "采购一批办公室人体工学椅",
            "广州租两台大巴车接送员工",
            "找一家做企业展厅设计的供应商",
        ]
        for text in prompts:
            with self.subTest(text=text):
                intake = parse_requirement_universal(text, mode="offline")
                self.assertIsNone(intake.matched_profile)
                _assert_valid_option_cards(self, intake.clarification_questions)

    def test_unknown_industry_multi_round_clarification_narrows_cards(self) -> None:
        first = parse_requirement_universal("铝合金CNC精密零件加工打样", mode="offline")
        _assert_valid_option_cards(self, first.clarification_questions)
        first_field = first.clarification_questions[0].field

        second = apply_clarification_answers(
            first,
            {first_field: first.clarification_questions[0].options[0]},
        )
        self.assertEqual(second.spec.profile_id, "universal")
        self.assertEqual(second.captured_constraints[first_field], first.clarification_questions[0].options[0])
        self.assertNotIn(first_field, [q.field for q in second.clarification_questions])
        self.assertEqual(len(second.rounds), 2)

    def test_llm_clarification_normalizes_sparse_options_and_preserves_multi_mode(self) -> None:
        payload = {
            "constraints": {"delivery_city": "东莞"},
            "internal_budget": None,
            "clarifications": [
                {
                    "field": "service_inclusions",
                    "question": "需要包含哪些附加服务？（可多选）",
                    "selection_mode": "multi",
                    "options": ["含耗材", "含专票"],
                    "default_value": "含耗材",
                    "allow_custom": True,
                }
            ],
        }
        intake = parse_requirement_llm(
            "深圳工作站租赁",
            profile_id="workstation_rental",
            llm_complete=lambda _p: json.dumps(payload, ensure_ascii=False),
        )
        _assert_valid_option_cards(self, intake.clarification_questions)
        q = intake.clarification_questions[0]
        self.assertEqual(q.selection_mode, "multi")
        self.assertIn("含耗材", q.options)
        self.assertIn("含专票", q.options)
        self.assertGreaterEqual(len(q.options), 3)

    def test_universal_live_empty_clarifications_backfills_option_cards(self) -> None:
        live_payload = {
            "task_objective": "企业年会场地与餐饮外包报价",
            "transaction_type": "service",
            "subjects": [{"id": "annual_party", "label": "年会场地与餐饮", "requirements": {}}],
            "fields": [
                {
                    "id": "venue_available",
                    "label": "能否承接年会活动",
                    "scope": "supplier",
                    "priority": "required",
                    "depends_on": [],
                    "order": 10,
                },
                {
                    "id": "package_price",
                    "label": "人均或整包报价",
                    "scope": "offer",
                    "priority": "required",
                    "depends_on": ["venue_available"],
                    "order": 20,
                },
                {
                    "id": "capacity",
                    "label": "可容纳人数",
                    "scope": "offer",
                    "priority": "required",
                    "depends_on": ["venue_available"],
                    "order": 30,
                },
                {
                    "id": "av_equipment",
                    "label": "灯光音响配套",
                    "scope": "offer",
                    "priority": "preferred",
                    "depends_on": ["venue_available"],
                    "order": 40,
                },
            ],
            "constraints": {"delivery_city": "深圳"},
            "clarifications": [],
        }
        intake = parse_requirement_universal(
            "深圳企业年会场地外包",
            mode="live",
            llm_complete=lambda _p: json.dumps(live_payload, ensure_ascii=False),
        )
        self.assertEqual(intake.parser_source, "llm")
        _assert_valid_option_cards(self, intake.clarification_questions)


class EditedFieldsTests(unittest.TestCase):
    def test_dict_patch_add_remove_update_fields(self) -> None:
        base = load_profile("workstation_rental")
        edited = apply_edited_fields(
            base,
            {
                "remove": ["written_quote_contact"],
                "update": [{"id": "after_sales", "label": "原厂保修与4小时上门条款"}],
                "add": [{"id": "moving_fee", "label": "搬运及上楼费"}],
            },
        )
        # Original spec must not be mutated.
        self.assertTrue(any(f.id == "written_quote_contact" for f in base.target_fields))
        ids = [f.id for f in edited.target_fields]
        self.assertNotIn("written_quote_contact", ids)
        self.assertIn("moving_fee", ids)
        after_sales = next(f for f in edited.target_fields if f.id == "after_sales")
        self.assertEqual(after_sales.label, "原厂保修与4小时上门条款")
        moving = next(f for f in edited.target_fields if f.id == "moving_fee")
        self.assertEqual(moving.depends_on, ["rental_available"])

    def test_chip_toggle_delta_list_via_parse_requirement_universal(self) -> None:
        intake = parse_requirement_universal(
            "深圳办公室每日保洁月度报价",
            mode="offline",
            edited_fields=[
                {"id": "payment_and_warranty", "enabled": False},
                {"id": "consumables_included", "label": "是否含清洁耗材与垃圾袋", "enabled": True},
            ],
        )
        ids = [f.id for f in intake.spec.target_fields]
        self.assertNotIn("payment_and_warranty", ids)
        self.assertIn("consumables_included", ids)
        # Verify GoalLedger still compiles cleanly.
        call_task = CallTaskSpec.from_inquiry_task(
            intake.spec,
            SupplierRef(supplier_id="sup_1", name="深圳某保洁公司", phone="0755-88886666"),
            call_task_id="ct_clean_01",
        )
        ledger = GoalLedger.from_call_task(call_task)
        self.assertTrue(any(g.field_id == "consumables_included" for g in ledger.goals.values()))

    def test_full_list_replacement_preserves_root_and_rewires_dangling_deps(self) -> None:
        intake = parse_requirement_universal("深圳办公室保洁", mode="offline")
        # Omit root field `supply_available` and remove `unit_price_tax_included` which `delivery_or_start` depended on.
        edited = apply_edited_fields(
            intake.spec,
            [
                {"id": "offer_specification"},
                {"id": "delivery_or_start"},
                {"label": "垃圾清运是否另收费"},
            ],
        )
        ids = [f.id for f in edited.target_fields]
        self.assertIn("supply_available", ids)
        self.assertNotIn("unit_price_tax_included", ids)
        delivery = next(f for f in edited.target_fields if f.id == "delivery_or_start")
        self.assertEqual(delivery.depends_on, ["supply_available"])
        self.assertEqual(len(edited.target_fields), 4)

    def test_apply_clarification_answers_with_edited_fields_and_compile(self) -> None:
        first = parse_requirement("租两台4090工作站")
        second = apply_clarification_answers(
            first,
            {"delivery_city": "深圳", "rental_terms": [6, 12], "stock_policy": "preferred"},
            edited_fields=[
                {"action": "remove", "id": "written_quote_contact"},
                {
                    "action": "add",
                    "id": "noise_level",
                    "label": "满载运行噪音分贝",
                    "priority": FieldPriority.PREFERRED.value,
                    "scope": FieldScope.OFFER.value,
                },
            ],
        )
        self.assertEqual(second.clarification_questions, [])
        ids = [f.id for f in second.spec.target_fields]
        self.assertNotIn("written_quote_contact", ids)
        self.assertIn("noise_level", ids)
        tasks = compile_call_tasks(second.spec)
        self.assertTrue(len(tasks) >= 1)
        self.assertTrue(any(f.id == "noise_level" for f in tasks[0].target_fields))

    def test_field_spec_instance_accepted_in_edited_fields(self) -> None:
        # 阶段 6.6：equipment_purchase 已删除，FieldSpec 实例直传改用 workstation_rental。
        base = load_profile("workstation_rental")
        custom = FieldSpec(
            id="energy_rating",
            label="国家能效等级",
            scope=FieldScope.OFFER,
            priority=FieldPriority.REQUIRED,
            depends_on=["supply_available"],
            order=50,
        )
        edited = apply_edited_fields(base, {"add": [custom]})
        self.assertTrue(any(f.id == "energy_rating" for f in edited.target_fields))


if __name__ == "__main__":
    unittest.main()
