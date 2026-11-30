"""Unit tests for M2 LiveKitGoalAdapter, M4 Agent A intake/compiler, and M6 60/40 compare."""
from __future__ import annotations

import asyncio
import time
import unittest

from services.inquiry.channels import LiveKitGoalAdapter
from services.inquiry.compare import (
    compare_rental_results,
    export_comparison_csv,
    render_comparison_markdown,
)
from services.inquiry.goal_manager import GoalLedger
from services.inquiry.main_agent import compile_call_tasks, parse_requirement
from services.inquiry.phone_agent import HeuristicRuleExtractor, normalize_asr_text
from services.inquiry.schemas import CallResult, GoalEvent, HangupReason, OfferQuote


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


class _SlowWrapper:
    """Extractor wrapper injecting a controllable async delay (barge-in tests)."""

    def __init__(self, delay_seconds: float = 0.0) -> None:
        self._inner = HeuristicRuleExtractor()
        self._delay = delay_seconds
        self.extract_calls = 0
        self.seen_turn_texts: list[str] = []

    async def extract(
        self, ledger: GoalLedger, turns: list[tuple[str, str]], turn_id: int
    ) -> list[GoalEvent]:
        self.extract_calls += 1
        self.seen_turn_texts = [t for _, t in turns]
        if self._delay > 0:
            await asyncio.sleep(self._delay)
        return await self._inner.extract(ledger, turns, turn_id)


class LiveKitVoicePathT21Tests(unittest.TestCase):
    """T2.1: async-bypass extraction, barge-in continuity, ASR hotwords, latency probes."""

    def _make_adapter(self, extractor, **kwargs) -> tuple[LiveKitGoalAdapter, object]:
        intake = parse_requirement("深圳4070和4090工作站租赁，半年和一年，最好有现货")
        call_task = compile_call_tasks(intake.spec)[0]
        adapter = LiveKitGoalAdapter(
            call_task, extractor=extractor, debounce_seconds=0.02, **kwargs
        )
        return adapter, call_task

    def test_t21_user_turn_returns_without_waiting_for_extraction(self) -> None:
        """Async bypass: apply_instant_turn must not wait on the slow LLM extractor."""
        slow = _SlowWrapper(delay_seconds=0.3)

        async def _run() -> float:
            adapter, _ = self._make_adapter(slow)
            started = time.monotonic()
            adapter.on_user_transcript("能租，4070半年1000一个月含税。")
            elapsed = time.monotonic() - started
            await adapter.aclose()
            return elapsed

        elapsed = asyncio.run(_run())
        self.assertLess(elapsed, 0.1, "user turn must return before slow extraction finishes")

    def test_t21_barge_in_restarts_debounce_and_keeps_both_utterances(self) -> None:
        """Mid-extraction speech restarts the debounce and both utterances are extracted."""
        slow = _SlowWrapper(delay_seconds=0.15)
        audits: list[tuple[str, dict]] = []

        async def _run() -> None:
            adapter, _ = self._make_adapter(slow, audit=lambda n, p: audits.append((n, p)))
            adapter.on_user_transcript("能租，4070有2台现货。")
            await asyncio.sleep(0.05)  # inside the first debounce window
            adapter.on_user_transcript("半年租1000一个月含税。")  # barge-in restarts
            await asyncio.sleep(0.4)  # debounce + delayed extraction completes
            await adapter.aclose()

        asyncio.run(_run())
        self.assertGreaterEqual(slow.extract_calls, 1)
        joined = " ".join(slow.seen_turn_texts)
        self.assertIn("4070", joined)
        self.assertIn("1000", joined)
        names = [n for n, _ in audits]
        self.assertIn("v2_extract_latency", names)

    def test_t21_barge_in_restart_cap_never_stalls_extraction(self) -> None:
        """Rapid-fire utterances restart at most max_debounce_restarts times,
        then the in-flight extraction finishes (ledger cannot stall forever)."""
        slow = _SlowWrapper(delay_seconds=0.05)

        async def _run() -> None:
            adapter, _ = self._make_adapter(slow)
            for i in range(6):
                adapter.on_user_transcript(f"补充第{i}句：4070{i}台现货。")
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.5)
            await adapter.aclose()

        asyncio.run(_run())
        self.assertGreaterEqual(slow.extract_calls, 1, "extraction must eventually run")

    def test_t21_asr_hotword_normalization_at_session_entry(self) -> None:
        """Colloquial ASR renderings are canonicalized before guardrails/extraction."""
        slow = _SlowWrapper()

        async def _run() -> LiveKitGoalAdapter:
            adapter, _ = self._make_adapter(slow)
            adapter.on_user_transcript("我们有四零七零的整机，内存ddr5 5600，容量七点六八t。")
            await asyncio.sleep(0.15)
            await adapter.aclose()
            return adapter

        adapter = asyncio.run(_run())
        transcript_text = " ".join(t["text"] for t in adapter.core.transcript if t["speaker"] == "supplier")
        self.assertIn("4070", transcript_text)
        self.assertIn("DDR5-5600", transcript_text)
        self.assertIn("7.68TB", transcript_text)

    def test_t21_normalize_asr_text_keeps_unrelated_digits(self) -> None:
        self.assertEqual(normalize_asr_text("含税单价48000元"), "含税单价48000元")
        self.assertEqual(normalize_asr_text("2024年出货"), "2024年出货")
        self.assertEqual(normalize_asr_text("开转票还是普票"), "开专票还是普票")

    def test_t21_export_latency_stats_p50_p95(self) -> None:
        slow = _SlowWrapper()

        async def _run() -> LiveKitGoalAdapter:
            adapter, _ = self._make_adapter(slow)
            adapter.on_user_transcript("4070半年租1000一个月含税。")
            await asyncio.sleep(0.15)
            await adapter.aclose()
            return adapter

        adapter = asyncio.run(_run())
        stats = adapter.export_latency_stats()
        self.assertGreaterEqual(stats["turns_extracted"], 1)
        self.assertIsNotNone(stats["extract_latency"]["p50"])
        self.assertIsNotNone(stats["turn_to_extract_done"]["p95"])


if __name__ == "__main__":
    unittest.main()
