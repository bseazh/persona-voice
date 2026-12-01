"""0-Token unit tests for M7/T7.2 cross-call feedback advisor & revision upgrade."""
from __future__ import annotations

import unittest

from services.inquiry.goal_manager import GoalLedger
from services.inquiry.main_agent import (
    FeedbackSuggestion,
    analyze_call_feedback,
    apply_feedback_suggestions,
    compile_call_tasks,
    load_profile,
    recompile_remaining_call_tasks,
)
from services.inquiry.schemas import (
    CallResult,
    FieldPriority,
    FieldScope,
    GoalInstance,
    GoalStatus,
    HangupReason,
    OfferQuote,
    SupplierRef,
    UnresolvedGoal,
)


def _sample_result_with_alt_and_stockout() -> CallResult:
    return CallResult(
        call_task_id="workstation_rental_sz_001__sup_youyi",
        parent_task_id="workstation_rental_sz_001",
        supplier_id="sup_youyi",
        supplier_name="优易电脑租赁（深圳）有限公司",
        channel="l1_text",
        business_match="matched",
        hangup_reason=HangupReason.NORMAL_COMPLETION,
        offers=[
            OfferQuote(
                offer_id="high_4090",
                is_alternative=False,
                subject_label="高配 · RTX 4090 24GB",
                term_months=12,
                monthly_rent=2800.0,
                stock_status="当前无现货，需调货5天",
                stock_quantity=0,
                lead_time_days=5,
                evidence_quotes=["4090现在没现货，调货大概要5天"],
            ),
            OfferQuote(
                offer_id="alt_1",
                is_alternative=True,
                subject_label="RTX 5080 16GB 工作站",
                term_months=12,
                actual_configuration="i9-14900K / 128GB / RTX 5080 16GB",
                monthly_rent=2400.0,
                stock_status="深圳现货3台",
                stock_quantity=3,
                evidence_quotes=["我们主推RTX 5080 16GB，深圳有3台现货，一年期2400一个月"],
            ),
        ],
        transcript=[
            {
                "turn_id": 1,
                "speaker": "supplier",
                "text": "4090现在没现货，调货大概要5天；我们主推RTX 5080，另外每台要另收800元管理费。",
                "is_dynamic": True,
                "event_type": "SUB_GOAL_SPAWNED",
                "field_id": "management_fee",
                "spawn_label": "附加管理费",
                "spawn_question_hint": "请问另收的800元管理费是一次性还是按月收取？",
                "evidence": "另外每台要另收800元管理费",
            }
        ],
    )


class FeedbackAdvisorAnalyzeTests(unittest.TestCase):
    def test_detects_alternative_model_stockout_and_dynamic_hidden_fee(self) -> None:
        spec = load_profile("workstation_rental")
        spec.constraints["stock_policy"] = "required"

        suggestions = analyze_call_feedback(spec, [_sample_result_with_alt_and_stockout()])
        action_types = {s.action_type for s in suggestions}
        self.assertEqual(action_types, {"add_subject", "add_field", "relax_constraint"})

        alt_sug = next(s for s in suggestions if s.action_type == "add_subject")
        self.assertIn("5080", alt_sug.title)
        self.assertEqual(alt_sug.payload["label"], "RTX 5080 16GB 工作站")

        field_sug = next(s for s in suggestions if s.action_type == "add_field")
        self.assertEqual(field_sug.payload["field_id"], "management_fee")
        self.assertIn("管理费", field_sug.title)

        relax_sug = next(s for s in suggestions if s.action_type == "relax_constraint")
        self.assertEqual(relax_sug.payload["constraint_key"], "stock_policy")
        self.assertEqual(relax_sug.payload["new_value"], "preferred")

    def test_detects_dynamic_goals_from_goal_instance_and_dict_payload(self) -> None:
        spec = load_profile("workstation_rental")
        dyn_goal = GoalInstance(
            key="high_4090:deposit_three_pay_one",
            offer_id="high_4090",
            field_id="deposit_three_pay_one",
            label="押三付一条款",
            scope=FieldScope.OFFER,
            priority=FieldPriority.REQUIRED,
            is_dynamic=True,
            question_hint="请问押金是否强制押三付一，能否协商押一付一？",
        )
        dict_result = CallResult(
            call_task_id="ct_2",
            parent_task_id=spec.task_id,
            supplier_id="sup_2",
            supplier_name="信安云",
            channel="l2_web_voice",
            business_match="matched",
            hangup_reason=HangupReason.NORMAL_COMPLETION,
        ).model_dump()
        dict_result["dynamic_goals"] = [dyn_goal.model_dump()]

        suggestions = analyze_call_feedback(spec, [dict_result])
        field_sugs = [s for s in suggestions if s.action_type == "add_field"]
        self.assertEqual(len(field_sugs), 1)
        self.assertEqual(field_sugs[0].payload["field_id"], "deposit_three_pay_one")
        self.assertIn("押三付一", field_sugs[0].title)

    def test_detects_unknown_unresolved_goal_and_short_term_refusal(self) -> None:
        spec = load_profile("workstation_rental")
        res = CallResult(
            call_task_id="ct_3",
            parent_task_id=spec.task_id,
            supplier_id="sup_3",
            supplier_name="联想商用服务 DaaS",
            channel="l1_text",
            business_match="matched",
            hangup_reason=HangupReason.NORMAL_COMPLETION,
            unresolved_goals=[
                UnresolvedGoal(
                    offer_id="low_4070",
                    field_id="onsite_install_fee",
                    status=GoalStatus.DEFERRED,
                    reason="上门安装调试费另算",
                )
            ],
            transcript=[
                {"turn_id": 2, "speaker": "supplier", "text": "我们半年不做，只租一年起租。"}
            ],
        )
        suggestions = analyze_call_feedback(spec, [res])
        self.assertTrue(any(s.action_type == "add_field" and s.payload["field_id"] == "onsite_install_fee" for s in suggestions))
        self.assertTrue(any(s.action_type == "relax_constraint" and s.payload["constraint_key"] == "rental_terms" for s in suggestions))

    def test_no_suggestions_on_clean_completed_call(self) -> None:
        spec = load_profile("workstation_rental")
        clean = CallResult(
            call_task_id="ct_clean",
            parent_task_id=spec.task_id,
            supplier_id="sup_clean",
            supplier_name="易点云",
            channel="l1_text",
            business_match="matched",
            hangup_reason=HangupReason.NORMAL_COMPLETION,
            offers=[
                OfferQuote(
                    offer_id="low_4070",
                    is_alternative=False,
                    subject_label="低配 · RTX 4070 12GB",
                    term_months=12,
                    monthly_rent=900.0,
                    stock_status="深圳现货5台",
                    stock_quantity=5,
                )
            ],
        )
        self.assertEqual(analyze_call_feedback(spec, [clean]), [])


class FeedbackAdvisorApplyTests(unittest.TestCase):
    def test_apply_all_suggestions_bumps_revision_and_recompiles_remaining(self) -> None:
        spec = load_profile("workstation_rental")
        spec.constraints["stock_policy"] = "required"
        spec.internal_budget = {"monthly_rent_max": 2500}
        original_revision = spec.task_revision
        original_subject_count = len(spec.subjects)
        original_field_count = len(spec.target_fields)

        suggestions = analyze_call_feedback(spec, [_sample_result_with_alt_and_stockout()])
        accepted_ids = [s.id for s in suggestions]
        upgraded = apply_feedback_suggestions(spec, accepted_ids, suggestions)

        # Original spec remains untouched.
        self.assertEqual(spec.task_revision, original_revision)
        self.assertEqual(len(spec.subjects), original_subject_count)
        self.assertEqual(len(spec.target_fields), original_field_count)

        # Upgraded spec has revision + 1 and all 3 mutations applied.
        self.assertEqual(upgraded.task_revision, original_revision + 1)
        self.assertEqual(len(upgraded.subjects), original_subject_count + 1)
        self.assertTrue(any("5080" in s.label for s in upgraded.subjects))
        self.assertEqual(len(upgraded.target_fields), original_field_count + 1)
        self.assertTrue(any(f.id == "management_fee" for f in upgraded.target_fields))
        self.assertEqual(upgraded.constraints["stock_policy"], "preferred")

        # Recompile remaining suppliers and verify CallTaskSpec + GoalLedger.
        remaining = [
            SupplierRef(supplier_id="sup_edianyun", name="易点云", phone="400-810-9528"),
            SupplierRef(supplier_id="sup_xinanyun", name="深圳市信安云", phone="13543262833"),
        ]
        recompiled = recompile_remaining_call_tasks(upgraded, remaining)
        self.assertEqual(len(recompiled), 2)
        for task in recompiled:
            self.assertEqual(task.task_revision, 2)
            self.assertNotIn("internal_budget", task.model_dump())
            self.assertNotIn("internal_scoring", task.model_dump())
            ledger = GoalLedger.from_call_task(task)
            self.assertTrue(any(g.field_id == "management_fee" for g in ledger.goals.values()))
            self.assertTrue(any("5080" in lbl for lbl in ledger.offer_labels.values()))

    def test_empty_accepted_ids_keeps_revision_unchanged(self) -> None:
        spec = load_profile("workstation_rental")
        suggestions = analyze_call_feedback(spec, [_sample_result_with_alt_and_stockout()])
        same = apply_feedback_suggestions(spec, [], suggestions)
        self.assertEqual(same.task_revision, spec.task_revision)
        self.assertEqual(len(same.subjects), len(spec.subjects))
        self.assertEqual(len(same.target_fields), len(spec.target_fields))

    def test_partial_acceptance_only_applies_selected_suggestion(self) -> None:
        spec = load_profile("workstation_rental")
        spec.constraints["stock_policy"] = "required"
        suggestions = analyze_call_feedback(spec, [_sample_result_with_alt_and_stockout()])
        only_alt = [s.id for s in suggestions if s.action_type == "add_subject"]
        upgraded = apply_feedback_suggestions(spec, only_alt, suggestions)
        self.assertEqual(upgraded.task_revision, 2)
        self.assertEqual(len(upgraded.subjects), len(spec.subjects) + 1)
        self.assertEqual(len(upgraded.target_fields), len(spec.target_fields))
        self.assertEqual(upgraded.constraints["stock_policy"], "required")

    def test_relax_rental_terms_syncs_offer_term_dimensions(self) -> None:
        spec = load_profile("workstation_rental")
        sug = FeedbackSuggestion(
            id="sug_relax_rental_terms",
            title="仅报一年期",
            reason="多家仅支持一年起租",
            action_type="relax_constraint",
            payload={"constraint_key": "rental_terms", "new_value": [12]},
        )
        upgraded = apply_feedback_suggestions(spec, [sug.id], [sug])
        self.assertEqual(upgraded.constraints["rental_terms"], [12])
        price_field = next(f for f in upgraded.target_fields if f.id == "rental_price")
        self.assertEqual(price_field.dimensions["term_months"], [12])
        tasks = compile_call_tasks(upgraded)
        self.assertEqual(tasks[0].task_revision, 2)


if __name__ == "__main__":
    unittest.main()
