"""CCGPT P3 Task 1: 防自嗨 A-F 客户意向质检与 CallScore 雷达图打分测试。"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.conversation.scoring import (  # noqa: E402
    CallScore,
    QaReport,
    evaluate_call_qa,
    format_tagged_transcript,
    sanitize_tags,
    score_call,
)

GOLDEN_FIXTURE_PATH = (
    Path(__file__).resolve().parent / "l1_scenarios" / "ccgpt_qa_golden_fixture.json"
)


class GoldenFixtureQaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = json.loads(GOLDEN_FIXTURE_PATH.read_text(encoding="utf-8"))
        cls.cases = cls.fixture["cases"]

    def test_format_tagged_transcript_labels_ai_customer_seat(self) -> None:
        turns = [
            {"speaker": "agent", "text": "您好，请问做工作站租赁吗？"},
            {"speaker": "supplier", "text": "做的，需要什么配置？"},
            {"role": "assistant", "content": "两台 4090 工作站。"},
            {"role": "customer", "content": "加微信聊吧。"},
            {"speaker": "seat", "text": "好的，人工坐席已接入。"},
            {"role": "human_seat", "text": "这边帮您确认合同。"},
            {"speaker": "ai", "text": "已转接。"},
            {"speaker": "user", "text": "收到。"},
            {"speaker": "agent", "text": "   "},
        ]
        tagged = format_tagged_transcript(turns)
        lines = tagged.splitlines()
        self.assertEqual(
            lines,
            [
                "<AI>您好，请问做工作站租赁吗？</AI>",
                "<CUSTOMER>做的，需要什么配置？</CUSTOMER>",
                "<AI>两台 4090 工作站。</AI>",
                "<CUSTOMER>加微信聊吧。</CUSTOMER>",
                "<SEAT>好的，人工坐席已接入。</SEAT>",
                "<SEAT>这边帮您确认合同。</SEAT>",
                "<AI>已转接。</AI>",
                "<CUSTOMER>收到。</CUSTOMER>",
            ],
        )

    def test_golden_fixture_customer_only_grades(self) -> None:
        self.assertGreaterEqual(len(self.cases), 8)
        for case in self.cases:
            with self.subTest(case_id=case["id"]):
                llm_calls = 0

                def _spy_llm(prompt: str) -> str:
                    nonlocal llm_calls
                    llm_calls += 1
                    raise AssertionError("Filter-skipped case must not invoke llm_fn")

                if case["expected_skipped"]:
                    report = evaluate_call_qa(
                        case["id"],
                        case["turns"],
                        duration_s=case["duration_s"],
                        pre_disposition=case.get("pre_disposition"),
                        llm_fn=_spy_llm,
                    )
                    self.assertEqual(llm_calls, 0)
                else:
                    report = evaluate_call_qa(
                        case["id"],
                        case["turns"],
                        duration_s=case["duration_s"],
                        pre_disposition=case.get("pre_disposition"),
                        llm_fn=None,
                    )

                self.assertIsInstance(report, QaReport)
                self.assertEqual(report.call_id, case["id"])
                self.assertEqual(report.grade, case["expected_grade"])
                self.assertEqual(report.skipped_by_filter, case["expected_skipped"])
                self.assertEqual(report.filter_reason, case["expected_filter_reason"])
                self.assertLessEqual(len(report.tags), 3)
                for tag in report.tags:
                    self.assertLessEqual(len(tag), 4)

    def test_pre_disposition_e_skips_llm_and_returns_e(self) -> None:
        llm_calls = 0

        def _spy_llm(_prompt: str) -> str:
            nonlocal llm_calls
            llm_calls += 1
            return '{"grade":"A"}'

        report = evaluate_call_qa(
            "pre_e_case",
            [{"speaker": "customer", "text": "别打扰我"}],
            duration_s=6.0,
            pre_disposition="E_hostile",
            llm_fn=_spy_llm,
        )
        self.assertEqual(llm_calls, 0)
        self.assertEqual(report.grade, "E")
        self.assertTrue(report.skipped_by_filter)
        self.assertEqual(report.filter_reason, "pre_disposition_e")

    def test_evaluate_call_qa_prompt_contains_customer_only_guard(self) -> None:
        captured_prompts: list[str] = []

        def _fake_llm(prompt: str) -> str:
            captured_prompts.append(prompt)
            return json.dumps(
                {
                    "grade": "C",
                    "tags": ["无意向", "明确拒绝"],
                    "reason_summary": "客户明确表示不用了、没兴趣。",
                    "extracted_fields": {},
                },
                ensure_ascii=False,
            )

        g1 = next(c for c in self.cases if c["id"] == "G1_ai_self_bias_trap")
        report = evaluate_call_qa(
            g1["id"],
            g1["turns"],
            duration_s=g1["duration_s"],
            llm_fn=_fake_llm,
        )
        self.assertEqual(len(captured_prompts), 1)
        prompt = captured_prompts[0]
        self.assertIn("<CUSTOMER>", prompt)
        self.assertIn("<AI>", prompt)
        self.assertIn("忽略", prompt)
        self.assertEqual(report.grade, "C")
        self.assertEqual(report.raw_source, "llm")

    def test_evaluate_call_qa_invalid_llm_grade_falls_back_to_default_c(self) -> None:
        def _dirty_llm(_prompt: str) -> str:
            return json.dumps(
                {
                    "grade": "Z",
                    "tags": [
                        "有明确采购意向",
                        "需要进一步跟进确认",
                        "价格 敏感",
                        "现货",
                        "深圳",
                    ],
                    "reason_summary": "模型输出异常等级",
                },
                ensure_ascii=False,
            )

        g2 = next(c for c in self.cases if c["id"] == "G2_explicit_wechat_intent")
        report = evaluate_call_qa(
            "dirty_case",
            g2["turns"],
            duration_s=45.0,
            llm_fn=_dirty_llm,
        )
        self.assertEqual(report.grade, "C")
        self.assertEqual(len(report.tags), 3)
        self.assertTrue(all(len(t) <= 4 for t in report.tags))
        self.assertEqual(report.tags, ["有明确采", "需要进一", "价格敏感"])

    def test_sanitize_tags_enforces_limits_and_deduplicates(self) -> None:
        cleaned = sanitize_tags(
            ["  价格 敏感 ", "价格敏感", "", "   ", "极速交付方案", "现货", "多余标签"],
            max_tags=3,
            max_chars=4,
        )
        self.assertEqual(cleaned, ["价格敏感", "极速交付", "现货"])

    def test_evaluate_call_qa_extracts_required_fields_or_none(self) -> None:
        schema = {
            "wechat_ready": "客户是否同意加微信",
            "gpu_model": "客户提到的显卡型号",
            "monthly_price": "客户给出的月租报价",
        }

        def _partial_llm(_prompt: str) -> str:
            return json.dumps(
                {
                    "grade": "A",
                    "tags": ["同意微信"],
                    "reason_summary": "客户同意加微信发报价。",
                    "extracted_fields": {
                        "wechat_ready": True,
                    },
                },
                ensure_ascii=False,
            )

        g2 = next(c for c in self.cases if c["id"] == "G2_explicit_wechat_intent")
        report = evaluate_call_qa(
            "extract_case",
            g2["turns"],
            duration_s=45.0,
            extraction_schema=schema,
            llm_fn=_partial_llm,
        )
        self.assertEqual(set(report.extracted_fields.keys()), set(schema.keys()))
        self.assertTrue(report.extracted_fields["wechat_ready"])
        self.assertIsNone(report.extracted_fields["gpu_model"])
        self.assertIsNone(report.extracted_fields["monthly_price"])

        # Offline mode also preserves all requested schema keys with None defaults
        offline_report = evaluate_call_qa(
            "extract_offline_case",
            g2["turns"],
            duration_s=45.0,
            extraction_schema=schema,
            llm_fn=None,
        )
        self.assertEqual(set(offline_report.extracted_fields.keys()), set(schema.keys()))
        self.assertIsNone(offline_report.extracted_fields["monthly_price"])


class ScoreCallRadarTests(unittest.TestCase):
    def test_score_call_returns_ok_and_bounded_radar_dimensions(self) -> None:
        transcript = [
            {"speaker": "agent", "text": "您好，请问贵司做显卡工作站租赁吗？"},
            {"speaker": "customer", "text": "做的，你们要几台？"},
            {"speaker": "agent", "text": "两台 4090 工作站，租期三个月，大概多少钱一台？"},
            {"speaker": "customer", "text": "可以，你加我微信发我报价吧。"},
        ]
        score = score_call(
            "call-radar-001",
            transcript=transcript,
            result={
                "duration_s": 42.0,
                "collected_fields": {"gpu": "4090", "quantity": 2},
                "expected_fields": ["gpu", "quantity", "price"],
            },
        )
        self.assertIsInstance(score, CallScore)
        self.assertEqual(score.call_id, "call-radar-001")
        self.assertEqual(score.status, "ok")
        expected_dims = {
            "opening",
            "goal_coverage",
            "spoken_conciseness",
            "interruption_control",
            "hallucination_safety",
        }
        self.assertEqual(set(score.dimensions.keys()), expected_dims)
        for dim_name, dim_val in score.dimensions.items():
            self.assertGreaterEqual(dim_val, 0.0, f"{dim_name} below 0")
            self.assertLessEqual(dim_val, 100.0, f"{dim_name} above 100")
        expected_total = round(sum(score.dimensions.values()) / len(expected_dims), 1)
        self.assertEqual(score.total_score, expected_total)
        self.assertEqual(score.qa_grade, "A")

    def test_score_call_without_transcript_does_not_fabricate_score(self) -> None:
        score_none = score_call("call-empty-1")
        self.assertIsInstance(score_none, CallScore)
        self.assertNotEqual(score_none.status, "ok")
        self.assertEqual(score_none.status, "missing_transcript")
        self.assertEqual(score_none.dimensions, {})
        self.assertEqual(score_none.total_score, 0.0)
        self.assertTrue(score_none.notes)

        score_empty = score_call("call-empty-2", transcript=[], result={})
        self.assertEqual(score_empty.status, "missing_transcript")
        self.assertEqual(score_empty.dimensions, {})


if __name__ == "__main__":
    unittest.main()
