"""Deterministic 0-token unit tests for M4/T1.4 Agent A intake.

Covers the offline deterministic parser (unchanged default), the optional LLM
clarification parser over free-text requirements, multi-round clarification
merging, the workstation-rental + equipment-purchase cross scenarios, and the
M4/T4.1 cross-industry dynamic schema compilation (`parse_requirement_universal`).
"""
from __future__ import annotations

import json
import unittest

from services.inquiry.goal_manager import GoalLedger
from services.inquiry.main_agent import (
    IntakeResult,
    LLMIntakeError,
    SpecValidationError,
    apply_clarification_answers,
    build_dynamic_compile_prompt,
    build_intake_prompt,
    compile_call_tasks,
    load_profile,
    match_known_profile,
    parse_requirement,
    parse_requirement_llm,
    parse_requirement_universal,
    validate_dynamic_spec,
)
from services.inquiry.schemas import CallTaskSpec, InquiryTaskSpec, SupplierRef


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


# 「深圳办公室每日保洁月度报价」的合法动态编译产物（M4/T4.1 验收 fixture）。
_CLEANING_COMPILE = {
    "task_objective": "深圳办公室每日保洁月度报价",
    "transaction_type": "service",
    "subjects": [
        {
            "id": "cleaning_service",
            "label": "办公室日常保洁服务",
            "requirements": {"area": "约300平米", "frequency": "每个工作日一次"},
        }
    ],
    "fields": [
        {
            "id": "service_available",
            "label": "能否承接每日办公室保洁",
            "scope": "supplier",
            "priority": "required",
            "depends_on": [],
            "order": 10,
            "completion_hint": "明确答复能或不能承接",
            "question_hint": "请问贵司能承接每日办公室保洁吗？",
        },
        {
            "id": "monthly_price",
            "label": "月度保洁报价",
            "scope": "offer",
            "priority": "required",
            "value_type": "currency",
            "unit": "元/月",
            "depends_on": ["service_available"],
            "order": 20,
            "completion_hint": "给出含税月度总价",
            "question_hint": "每月报价多少，含税吗？",
        },
        {
            "id": "staff_headcount",
            "label": "驻场保洁人数",
            "scope": "offer",
            "priority": "required",
            "value_type": "number",
            "unit": "人",
            "depends_on": ["service_available"],
            "order": 30,
            "completion_hint": "明确驻场人数",
            "question_hint": "会安排几个人驻场？",
        },
        {
            "id": "cleaning_scope",
            "label": "保洁范围与频次",
            "scope": "offer",
            "priority": "required",
            "depends_on": ["service_available"],
            "order": 40,
            "completion_hint": "说明覆盖区域与频次",
            "question_hint": "保洁范围和频次是怎样的？",
        },
        {
            "id": "start_date",
            "label": "最早进场时间",
            "scope": "offer",
            "priority": "preferred",
            "value_type": "duration",
            "unit": "天",
            "depends_on": ["monthly_price"],
            "order": 50,
            "completion_hint": "给出最早进场时间",
            "question_hint": "最快什么时候能进场？",
        },
    ],
    "constraints": {"delivery_city": "深圳", "frequency": "每日"},
    "clarifications": [
        {
            "field": "monthly_price",
            "question": "月度预算大概什么范围？",
            "options": ["3000元以内", "3000-6000元", "6000元以上"],
            "default_value": "按市场价获取",
        }
    ],
}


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
    def test_llm_extracts_free_text_workstation_constraints(self) -> None:
        payload = {
            "constraints": {
                "quantity": 2,
                "delivery_city": "深圳",
                "rental_terms": [6, 12],
            },
            "internal_budget": {"monthly_rent_max": 1500},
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
            "我们要在深圳租两台4090工作站，半年和一年，最好有现货，预算一台每月1500以内",
            profile_id="workstation_rental",
            llm_complete=_fake_llm(payload),
        )
        self.assertEqual(intake.parser_source, "llm")
        # tuned profile：城市/租期/现货三键写进 spec，其余 LLM 约束只 capture 不直写
        self.assertEqual(intake.spec.constraints["delivery_city"], "深圳")
        self.assertEqual(intake.spec.constraints["rental_terms"], [6, 12])
        self.assertEqual(
            intake.spec.internal_budget, {"monthly_rent_max": 1500}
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
            "租3台工作站",
            profile_id="workstation_rental",
            llm_complete=_fenced_llm(payload),
        )
        self.assertEqual(intake.parser_source, "llm")
        # tuned profile：LLM 约束 quantity 只进 captured（spec.constraints 保持 profile 默认）
        self.assertEqual(intake.captured_constraints["quantity"], 3)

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
            "东莞租两台4090工作站",
            profile_id="workstation_rental",
            llm_complete=_fake_llm(payload),
        )
        suppliers = [
            SupplierRef(supplier_id="sup_comp", name="某工作站租赁商", phone="0755-0000000")
        ]
        tasks = compile_call_tasks(intake.spec, suppliers=suppliers)
        self.assertEqual(len(tasks), 1)
        dumped = tasks[0].model_dump()
        self.assertNotIn("internal_budget", dumped)
        self.assertNotIn("internal_scoring", dumped)
        # tuned profile：delivery_city 直写进 spec；quantity 仅 capture（profile 默认 1 台）
        self.assertEqual(dumped["constraints"]["delivery_city"], "东莞")
        self.assertEqual(intake.captured_constraints["quantity"], 2)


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

    def test_profile_multi_round_passthrough(self) -> None:
        # 阶段 6.6：equipment_purchase（跨行业设备采购）已删除；预填约束→零澄清、
        # 答案直通的语义改由 workstation_rental（文本自带城市/租期/现货三键）覆盖。
        first = parse_requirement(
            "在深圳租一台4090工作站，半年和一年，最好有现货",
            profile_id="workstation_rental",
        )
        self.assertEqual(first.clarification_questions, [])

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


def _ledger_from_universal(spec: InquiryTaskSpec) -> GoalLedger:
    """Compile a dynamic spec the way the call pipeline does and instantiate goals."""
    call_task = CallTaskSpec.from_inquiry_task(
        spec,
        SupplierRef(supplier_id="sup_clean", name="深圳某保洁服务有限公司", phone="0755-25518069"),
        call_task_id="ut_dynamic_001",
    )
    return GoalLedger.from_call_task(call_task)


class UniversalIntakeTests(unittest.TestCase):
    """M4/T4.1: tuned profiles win; unknown industries compile at runtime."""

    def test_matched_workstation_profile_stays_offline(self) -> None:
        intake = parse_requirement_universal("深圳4070和4090工作站租赁，半年，只要现货")
        self.assertEqual(intake.matched_profile, "workstation_rental")
        self.assertEqual(intake.spec.profile_id, "workstation_rental")
        self.assertEqual(intake.parser_source, "offline")
        self.assertEqual(intake.spec.constraints["delivery_city"], "深圳")
        self.assertEqual(intake.spec.constraints["rental_terms"], [6])

    def test_matched_workstation_rental_dual_profile(self) -> None:
        # 阶段 6.6：equipment_purchase 关键词与 profile 已删除，双档关键词命中
        # workstation_rental_dual；未知行业仍走通用模板（matched_profile=None）。
        intake = parse_requirement_universal("深圳找工作站租赁供应商，要低配版和高配版两档一起询价")
        self.assertEqual(intake.matched_profile, "workstation_rental_dual")
        self.assertEqual(intake.spec.profile_id, "workstation_rental_dual")
        self.assertIsNone(parse_requirement_universal("办公室绿化养护报价").matched_profile)

    def test_offline_unknown_industry_uses_generic_template(self) -> None:
        intake = parse_requirement_universal(
            "深圳办公室每日保洁月度报价", mode="offline"
        )
        self.assertIsNone(intake.matched_profile)
        self.assertEqual(intake.parser_source, "offline")
        self.assertEqual(intake.spec.profile_id, "universal")
        self.assertEqual(intake.spec.transaction_type.value, "service")
        self.assertEqual(intake.spec.constraints["delivery_city"], "深圳")
        fields = intake.spec.target_fields
        self.assertTrue(4 <= len(fields) <= 8)
        validate_dynamic_spec(intake.spec)
        ledger = _ledger_from_universal(intake.spec)
        self.assertEqual(len(ledger.goals), len(fields))
        self.assertEqual(intake.spec.task_id, "universal_eb13fc6a")

    def test_live_mock_llm_compiles_cleaning_service(self) -> None:
        intake = parse_requirement_universal(
            "深圳办公室每日保洁月度报价",
            mode="live",
            llm_complete=_fake_llm(_CLEANING_COMPILE),
        )
        self.assertIsNone(intake.matched_profile)
        self.assertEqual(intake.parser_source, "llm")
        self.assertEqual(intake.spec.objective, "深圳办公室每日保洁月度报价")
        self.assertEqual(intake.spec.transaction_type.value, "service")
        self.assertEqual(len(intake.spec.subjects), 1)
        fields = intake.spec.target_fields
        self.assertTrue(4 <= len(fields) <= 8)
        self.assertEqual(
            [f.order for f in sorted(fields, key=lambda f: f.order)],
            [10, 20, 30, 40, 50],
        )
        self.assertEqual(fields[0].depends_on, [])
        self.assertEqual(fields[1].depends_on, ["service_available"])
        self.assertEqual(len(intake.clarification_questions), 1)
        self.assertNotIn("internal_budget", intake.spec.constraints)
        validate_dynamic_spec(intake.spec)
        ledger = _ledger_from_universal(intake.spec)
        self.assertEqual(len(ledger.goals), len(fields))

    def test_live_retry_once_after_invalid_payload(self) -> None:
        calls: list[str] = []

        def flaky(prompt: str) -> str:
            calls.append(prompt)
            if len(calls) == 1:
                return "抱歉，这不是 JSON"  # invalid payload -> one feedback retry
            body = dict(_CLEANING_COMPILE)
            body["task_objective"] = "办公室绿化养护月度服务报价"
            return json.dumps(body, ensure_ascii=False)

        intake = parse_requirement_universal(
            "办公室绿化养护月度服务报价", mode="live", llm_complete=flaky
        )
        self.assertEqual(len(calls), 2)
        self.assertIn("上一次编译失败原因", calls[1])
        self.assertEqual(intake.parser_source, "llm")
        self.assertEqual(intake.spec.objective, "办公室绿化养护月度服务报价")

    def test_live_feedback_prompt_contains_compile_contract(self) -> None:
        prompt = build_dynamic_compile_prompt("深圳办公室每日保洁月度报价")
        self.assertIn("深圳办公室每日保洁月度报价", prompt)
        self.assertIn("transaction_type", prompt)
        self.assertIn("depends_on", prompt)
        feedback_prompt = build_dynamic_compile_prompt("保洁", feedback="字段数量不足")
        self.assertIn("字段数量不足", feedback_prompt)

    def test_live_falls_back_to_template_after_two_failures(self) -> None:
        calls: list[str] = []

        def always_bad(prompt: str) -> str:
            calls.append(prompt)
            return "仍然是坏输出"

        intake = parse_requirement_universal(
            "园区绿化养护服务月度报价", mode="live", llm_complete=always_bad
        )
        self.assertEqual(len(calls), 2)  # exactly one error-feedback retry
        self.assertEqual(intake.parser_source, "offline")
        self.assertEqual(intake.spec.profile_id, "universal")
        validate_dynamic_spec(intake.spec)

        with self.assertRaises(LLMIntakeError):
            parse_requirement_universal(
                "园区绿化养护服务月度报价",
                mode="live",
                llm_complete=always_bad,
                fallback_to_template=False,
            )
        self.assertEqual(len(calls), 4)

    def test_live_mode_requires_llm_callback(self) -> None:
        with self.assertRaises(ValueError):
            parse_requirement_universal("深圳办公室每日保洁月度报价", mode="live")

    def test_internal_budget_routes_into_spec_not_constraints(self) -> None:
        intake = parse_requirement_universal(
            "深圳办公室每日保洁月度报价",
            mode="offline",
            user_overrides={"internal_budget": {"monthly_max": 5000}},
        )
        self.assertEqual(intake.spec.internal_budget, {"monthly_max": 5000})
        self.assertNotIn("internal_budget", intake.spec.constraints)
        self.assertNotIn("internal_budget", intake.captured_constraints)

    def test_validate_dynamic_spec_rejects_bad_contracts(self) -> None:
        spec = parse_requirement_universal(
            "深圳办公室每日保洁月度报价",
            mode="live",
            llm_complete=_fake_llm(_CLEANING_COMPILE),
        ).spec
        # too few fields
        few = spec.model_copy(deep=True)
        few.target_fields = spec.target_fields[:2]
        with self.assertRaises(SpecValidationError):
            validate_dynamic_spec(few)
        # unknown depends_on reference
        bad_dep = spec.model_copy(deep=True)
        bad_dep.target_fields[1].depends_on = ["ghost_field"]
        with self.assertRaises(SpecValidationError):
            validate_dynamic_spec(bad_dep)
        # two dependency-free root fields
        two_roots = spec.model_copy(deep=True)
        two_roots.target_fields[2].depends_on = []
        with self.assertRaises(SpecValidationError):
            validate_dynamic_spec(two_roots)
        # duplicate field ids
        dup = spec.model_copy(deep=True)
        dup.target_fields[2].id = dup.target_fields[3].id
        with self.assertRaises(SpecValidationError):
            validate_dynamic_spec(dup)

    def test_match_known_profile_keyword_table(self) -> None:
        # 阶段 6.6：equipment_purchase 关键词已删除，双档关键词命中 workstation_rental_dual。
        self.assertEqual(match_known_profile("租两台4090工作站"), "workstation_rental")
        self.assertEqual(match_known_profile("低配版高配版两档一起询价"), "workstation_rental_dual")
        self.assertEqual(match_known_profile("37千瓦螺杆机采购"), None)
        self.assertIsNone(match_known_profile("深圳办公室每日保洁月度报价"))


if __name__ == "__main__":
    unittest.main()
