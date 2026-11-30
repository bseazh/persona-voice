"""Deterministic 0-token unit tests for M4/T1.4 Agent A intake.

Covers the offline deterministic parser (unchanged default), the optional LLM
clarification parser over free-text requirements, multi-round clarification
merging, and the workstation-rental + equipment-purchase cross scenarios.
"""
from __future__ import annotations

import json
import unittest

from services.inquiry.main_agent import (
    IntakeResult,
    LLMIntakeError,
    apply_clarification_answers,
    build_intake_prompt,
    compile_call_tasks,
    load_profile,
    parse_requirement,
    parse_requirement_llm,
)
from services.inquiry.schemas import InquiryTaskSpec, SupplierRef


def _fake_llm(payload: dict):
    body = json.dumps(payload, ensure_ascii=False)
    return lambda prompt: body


def _fenced_llm(payload: dict):
    body = "```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```"
    return lambda prompt: body


def _broken_llm():
    def _raise(prompt: str) -> str:
        raise RuntimeError("llm backend down")

    return _raise


class OfflineIntakeTests(unittest.TestCase):
    def test_vague_rental_request_asks_three_clarifications(self) -> None:
        intake = parse_requirement("帮我找几家租4070和4090工作站的公司")
        self.assertEqual(len(intake.clarification_questions), 3)
        asked_fields = {q.field for q in intake.clarification_questions}
        self.assertEqual(
            asked_fields, {"delivery_city", "rental_terms", "stock_policy"}
        )
        self.assertEqual(intake.parser_source, "offline")

    def test_full_constraints_captured_without_questions(self) -> None:
        intake = parse_requirement("深圳4070和4090工作站租赁，半年和一年，只要现货")
        self.assertEqual(intake.clarification_questions, [])
        self.assertEqual(intake.captured_constraints["delivery_city"], "深圳")
        self.assertEqual(intake.captured_constraints["rental_terms"], [6, 12])
        self.assertEqual(intake.captured_constraints["stock_policy"], "required")
        self.assertEqual(intake.spec.constraints["delivery_city"], "深圳")

    def test_stock_policy_preferred_keyword(self) -> None:
        intake = parse_requirement("深圳工作站租赁，最好有现货")
        self.assertEqual(intake.captured_constraints["stock_policy"], "preferred")

    def test_unknown_profile_raises(self) -> None:
        with self.assertRaises(FileNotFoundError):
            load_profile("no_such_profile")

    def test_internal_budget_stays_out_of_compiled_call_tasks(self) -> None:
        intake = parse_requirement(
            "深圳4070和4090工作站租赁，半年和一年，必须现货",
            user_overrides={"internal_budget": {"monthly_rent_max": 900}},
        )
        self.assertEqual(
            intake.spec.internal_budget, {"monthly_rent_max": 900}
        )
        self.assertNotIn("internal_budget", intake.captured_constraints)
        tasks = compile_call_tasks(intake.spec)
        for task in tasks:
            dumped = task.model_dump()
            self.assertNotIn("internal_budget", dumped)
            self.assertNotIn("internal_scoring", dumped)


class LLMIntakeTests(unittest.TestCase):
    def test_llm_extracts_free_text_compressor_constraints(self) -> None:
        payload = {
            "constraints": {
                "quantity": 2,
                "delivery_city": "东莞",
                "working_pressure": "0.8MPa",
            },
            "internal_budget": {"unit_price_max": 50000},
            "clarifications": [
                {
                    "field": "installation_included",
                    "question": "需要供应商包安装调试吗？",
                    "options": ["包安装", "自装"],
                    "default_value": "包安装",
                }
            ],
        }
        intake = parse_requirement_llm(
            "我们要在东莞工厂采购两台37千瓦螺杆空压机，0.8兆帕，预算一台5万以内",
            profile_id="equipment_purchase",
            llm_complete=_fake_llm(payload),
        )
        self.assertEqual(intake.parser_source, "llm")
        self.assertEqual(intake.spec.constraints["quantity"], 2)
        self.assertEqual(intake.spec.constraints["delivery_city"], "东莞")
        self.assertEqual(
            intake.spec.internal_budget, {"unit_price_max": 50000}
        )
        self.assertEqual(intake.captured_constraints["quantity"], 2)
        self.assertEqual(len(intake.clarification_questions), 1)
        self.assertEqual(
            intake.clarification_questions[0].field, "installation_included"
        )

    def test_llm_fenced_json_is_parsed(self) -> None:
        payload = {
            "constraints": {"quantity": 3},
            "internal_budget": None,
            "clarifications": [],
        }
        intake = parse_requirement_llm(
            "买3台空压机",
            profile_id="equipment_purchase",
            llm_complete=_fenced_llm(payload),
        )
        self.assertEqual(intake.parser_source, "llm")
        self.assertEqual(intake.spec.constraints["quantity"], 3)

    def test_llm_clarifications_capped_at_three(self) -> None:
        payload = {
            "constraints": {},
            "internal_budget": None,
            "clarifications": [
                {"field": f"f{i}", "question": f"问题{i}？", "options": [], "default_value": ""}
                for i in range(5)
            ],
        }
        intake = parse_requirement_llm(
            "租一批工作站", llm_complete=_fake_llm(payload)
        )
        self.assertEqual(len(intake.clarification_questions), 3)

    def test_llm_garbage_falls_back_to_offline(self) -> None:
        text = "深圳4070和4090工作站租赁，半年和一年，只要现货"
        intake = parse_requirement_llm(
            text, llm_complete=lambda prompt: "抱歉，我不太明白您的意思。"
        )
        expected = parse_requirement(text)
        self.assertEqual(intake.parser_source, "offline")
        self.assertEqual(intake.captured_constraints, expected.captured_constraints)
        self.assertEqual(
            intake.clarification_questions, expected.clarification_questions
        )

    def test_llm_strict_mode_raises_llm_intake_error(self) -> None:
        with self.assertRaises(LLMIntakeError):
            parse_requirement_llm(
                "租工作站",
                llm_complete=lambda prompt: "不是 JSON 的输出",
                fallback_to_offline=False,
            )

    def test_llm_client_exception_wrapped_in_strict_mode(self) -> None:
        with self.assertRaises(LLMIntakeError):
            parse_requirement_llm(
                "租工作站",
                llm_complete=_broken_llm(),
                fallback_to_offline=False,
            )

    def test_llm_constraints_merge_with_offline_detection(self) -> None:
        payload = {
            "constraints": {"quantity": 3},
            "internal_budget": None,
            "clarifications": [],
        }
        intake = parse_requirement_llm(
            "深圳4070和4090工作站租赁，半年和一年",
            llm_complete=_fake_llm(payload),
        )
        self.assertEqual(intake.parser_source, "llm")
        # LLM-extracted constraint and offline-detected city coexist.
        self.assertEqual(intake.captured_constraints["quantity"], 3)
        self.assertEqual(intake.captured_constraints["delivery_city"], "深圳")
        self.assertEqual(intake.captured_constraints["rental_terms"], [6, 12])
        # Offline backfill only asks the still-missing stock policy.
        self.assertEqual(
            [q.field for q in intake.clarification_questions], ["stock_policy"]
        )

    def test_build_intake_prompt_contains_profile_contract_and_history(self) -> None:
        spec = load_profile("workstation_rental")
        prompt = build_intake_prompt(
            "租两台4090工作站",
            spec,
            history=[
                {"role": "assistant", "content": "设备需要交付到哪个城市现场？"},
                {"role": "user", "content": "深圳"},
            ],
        )
        self.assertIn("workstation_rental", prompt)
        self.assertIn("rental_available", prompt)
        self.assertIn("high_4090", prompt)
        self.assertIn("租两台4090工作站", prompt)
        self.assertIn("clarifications", prompt)
        self.assertIn("internal_budget", prompt)
        self.assertIn("已有多轮澄清记录", prompt)
        self.assertIn("[assistant] 设备需要交付到哪个城市现场？", prompt)

    def test_llm_intake_spec_compiles_safe_call_tasks(self) -> None:
        payload = {
            "constraints": {"quantity": 2, "delivery_city": "东莞"},
            "internal_budget": {"unit_price_max": 50000},
            "clarifications": [],
        }
        intake = parse_requirement_llm(
            "东莞采购两台空压机",
            profile_id="equipment_purchase",
            llm_complete=_fake_llm(payload),
        )
        suppliers = [
            SupplierRef(supplier_id="sup_comp", name="某空压机厂", phone="0769-0000000")
        ]
        tasks = compile_call_tasks(intake.spec, suppliers=suppliers)
        self.assertEqual(len(tasks), 1)
        dumped = tasks[0].model_dump()
        self.assertNotIn("internal_budget", dumped)
        self.assertNotIn("internal_scoring", dumped)
        self.assertEqual(dumped["constraints"]["quantity"], 2)


class MultiRoundIntakeTests(unittest.TestCase):
    def test_answers_narrow_remaining_questions(self) -> None:
        first = parse_requirement("帮我租两台4090工作站")
        self.assertEqual(len(first.clarification_questions), 3)

        second = apply_clarification_answers(
            first, {"delivery_city": "深圳"}
        )
        asked = [q.field for q in second.clarification_questions]
        self.assertNotIn("delivery_city", asked)
        self.assertEqual(len(asked), 2)
        self.assertEqual(second.captured_constraints["delivery_city"], "深圳")
        self.assertEqual(second.spec.constraints["delivery_city"], "深圳")
        self.assertEqual(len(second.rounds), 2)
        self.assertEqual(second.rounds[-1].resolved_fields, ["delivery_city"])

    def test_follow_up_text_updates_stock_policy_and_budget_survives(self) -> None:
        first = parse_requirement(
            "帮我租4090工作站",
            user_overrides={"internal_budget": {"monthly_rent_max": 1200}},
        )
        second = apply_clarification_answers(first, {"delivery_city": "深圳"})
        third = apply_clarification_answers(
            second, {"rental_terms": [6, 12]}, follow_up_text="必须现货"
        )
        self.assertEqual(third.clarification_questions, [])
        self.assertEqual(third.captured_constraints["stock_policy"], "required")
        self.assertEqual(third.spec.constraints["stock_policy"], "required")
        self.assertEqual(third.captured_constraints["rental_terms"], [6, 12])
        # Sensitive budget keeps flowing across rounds inside InquiryTaskSpec only.
        self.assertEqual(
            third.spec.internal_budget, {"monthly_rent_max": 1200}
        )
        self.assertEqual(len(third.rounds), 3)
        self.assertEqual(third.rounds[-1].user_text, "必须现货")
        dumped = compile_call_tasks(third.spec)[0].model_dump()
        self.assertNotIn("internal_budget", dumped)

    def test_answer_override_beats_default(self) -> None:
        first = parse_requirement("租工作站")  # city defaults to 深圳 if asked twice
        second = apply_clarification_answers(first, {"delivery_city": "东莞"})
        self.assertEqual(second.spec.constraints["delivery_city"], "东莞")
        self.assertEqual(
            second.captured_constraints["delivery_city"], "东莞"
        )

    def test_purchase_profile_multi_round_passthrough(self) -> None:
        first = parse_requirement("采购37千瓦空压机", profile_id="equipment_purchase")
        self.assertEqual(first.clarification_questions, [])
        self.assertEqual(first.captured_constraints, {})

        second = apply_clarification_answers(
            first, {"quantity": 2, "delivery_city": "东莞"}
        )
        self.assertEqual(second.captured_constraints["quantity"], 2)
        self.assertEqual(second.spec.constraints["delivery_city"], "东莞")
        self.assertEqual(
            sorted(second.rounds[-1].resolved_fields), ["delivery_city", "quantity"]
        )

    def test_intake_result_serialization_roundtrip(self) -> None:
        intake = parse_requirement("深圳租赁，半年一年，只要现货")
        restored = IntakeResult.model_validate_json(intake.model_dump_json())
        self.assertEqual(restored.captured_constraints, intake.captured_constraints)
        self.assertEqual(restored.spec.constraints["delivery_city"], "深圳")
        self.assertEqual(restored.parser_source, "offline")
        self.assertEqual(restored.rounds[0].user_text, intake.rounds[0].user_text)


if __name__ == "__main__":
    unittest.main()
