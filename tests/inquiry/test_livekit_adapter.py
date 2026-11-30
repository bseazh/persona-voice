"""Unit tests for M2 LiveKitGoalAdapter, M4 Agent A intake/compiler, and M6 60/40 compare."""
from __future__ import annotations

import asyncio
import unittest

from services.inquiry.channels import LiveKitGoalAdapter
from services.inquiry.compare import (
    compare_rental_results,
    export_comparison_csv,
    render_comparison_markdown,
)
from services.inquiry.main_agent import compile_call_tasks, parse_requirement
from services.inquiry.phone_agent import HeuristicRuleExtractor
from services.inquiry.schemas import CallResult, HangupReason, OfferQuote


class LiveKitAdapterAndCompareTests(unittest.TestCase):
    def test_m4_intake_clarifies_missing_fields_and_compiles_safe_tasks(self) -> None:
        intake = parse_requirement("帮我找几家租4070和4090工作站的公司")
        self.assertEqual(len(intake.clarification_questions), 3)

        intake_full = parse_requirement(
            "帮我找深圳能租4070和4090工作站的供应商，半年和一年都要问，最好有现货",
            user_overrides={"internal_budget": {"cap": 15000}},
        )
        self.assertEqual(intake_full.clarification_questions, [])
        tasks = compile_call_tasks(intake_full.spec)
        self.assertEqual(len(tasks), 4)
        for t in tasks:
            self.assertNotIn("internal_budget", t.model_dump())

    def test_m6_compare_matches_docx_60_40_formula_exactly(self) -> None:
        # Matches docx example: 甲 6600元/2天 -> 94.5; 乙 6000元/5天 -> 80.0
        res_a = CallResult(
            call_task_id="c1",
            parent_task_id="t1",
            supplier_id="s_a",
            supplier_name="示例甲",
            channel="l1_text",
            business_match="matched",
            hangup_reason=HangupReason.NORMAL_COMPLETION,
            offers=[
                OfferQuote(
                    offer_id="low_4070",
                    subject_label="低配 · RTX 4070 12GB",
                    term_months=6,
                    monthly_rent=1100,
                    total_tax_included=6600,
                    refundable_deposit=1000,
                    stock_status="in_stock",
                    lead_time_days=2,
                    evidence_quotes=["低配半年6600含税，付款后2天到"],
                )
            ],
        )
        res_b = CallResult(
            call_task_id="c2",
            parent_task_id="t1",
            supplier_id="s_b",
            supplier_name="示例乙",
            channel="l1_text",
            business_match="matched",
            hangup_reason=HangupReason.NORMAL_COMPLETION,
            offers=[
                OfferQuote(
                    offer_id="low_4070",
                    subject_label="低配 · RTX 4070 12GB",
                    term_months=6,
                    monthly_rent=1000,
                    total_tax_included=6000,
                    refundable_deposit=1000,
                    stock_status="transfer",
                    lead_time_days=5,
                    evidence_quotes=["低配半年6000含税，调货5天到"],
                )
            ],
        )
        rows = compare_rental_results([res_a, res_b])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].supplier_name, "示例甲")
        self.assertEqual(rows[0].score, 94.5)
        self.assertEqual(rows[1].supplier_name, "示例乙")
        self.assertEqual(rows[1].score, 80.0)

        md = render_comparison_markdown(rows)
        self.assertIn("94.5", md)
        csv_text = export_comparison_csv(rows)
        self.assertTrue(csv_text.startswith("\ufeff"))
        self.assertIn("示例甲", csv_text)

    def test_m2_livekit_adapter_async_extract_and_pop_progress(self) -> None:
        intake = parse_requirement("深圳4070和4090工作站租赁，半年和一年，最好有现货")
        call_task = compile_call_tasks(intake.spec)[0]
        audits: list[tuple[str, dict]] = []

        async def _run() -> CallResult:
            adapter = LiveKitGoalAdapter(
                call_task,
                extractor=HeuristicRuleExtractor(),
                audit=lambda name, payload: audits.append((name, payload)),
                channel="l2_web_voice",
                debounce_seconds=0.01,
            )
            adapter.note_assistant("您好，想了解深圳企业工作站租赁。")
            adapter.on_user_transcript("能做，4070有2台现货，半年租1000一个月含税，付款后明天能到深圳现场。")
            await asyncio.sleep(0.05)
            snap = adapter.pop_progress()
            self.assertIsNotNone(snap)
            self.assertIn("1000", snap)
            result = adapter.export_call_result()
            await adapter.aclose()
            return result

        res = asyncio.run(_run())
        self.assertEqual(res.channel, "l2_web_voice")
        self.assertEqual(res.business_match, "matched")
        self.assertTrue(audits)


if __name__ == "__main__":
    unittest.main()
