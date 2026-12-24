"""CCGPT P3 Task 2 tests: 6x6 comparison matrix, boundary event simulator, and SQLite qa/eval tables."""
from __future__ import annotations

import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from services.conversation.rules import SkillEngine
from services.conversation.scoring import QaReport, evaluate_call_qa, score_call
from services.conversation.simulated_call import (
    ComparisonCell,
    ComparisonResult,
    PromptVariant,
    run_comparison_matrix,
    simulate_boundary_event,
)
from services.task.runtime.checkpointer import (
    SQLiteCheckpointer,
    get_qa_report,
    list_eval_runs,
    save_eval_run,
    save_qa_report,
)


def _make_prompts(count: int) -> list[PromptVariant]:
    return [
        PromptVariant(
            id=f"p{i}",
            label=f"提示词 {i}",
            system_prompt=f"你是专业采购员，版本 {i}。",
        )
        for i in range(1, count + 1)
    ]


class TestComparisonMatrix(unittest.TestCase):
    def test_matrix_rejects_more_than_6_prompts_or_6_models(self) -> None:
        script_turns = ["喂你好，请问哪位？", "我们有4090现货，月租两千。"]
        with self.assertRaises(ValueError):
            run_comparison_matrix(_make_prompts(7), ["m1"], script_turns)

        with self.assertRaises(ValueError):
            run_comparison_matrix(
                _make_prompts(1),
                [f"m{i}" for i in range(1, 8)],
                script_turns,
            )

    def test_matrix_rejects_empty_prompts_or_models(self) -> None:
        script_turns = ["喂你好"]
        with self.assertRaises(ValueError):
            run_comparison_matrix([], ["m1"], script_turns)

        with self.assertRaises(ValueError):
            run_comparison_matrix(_make_prompts(1), [], script_turns)

    def test_matrix_isolates_single_model_failure(self) -> None:
        prompts = _make_prompts(2)
        models = ["m1", "m2"]
        script_turns = [
            "喂你好，请问有什么事？",
            "我们有4090现货，可以加微信发您报价单。",
        ]

        def factory(prompt_variant: PromptVariant, model: str):
            def responder(history: list[dict], supplier_text: str) -> str:
                if prompt_variant.id == "p1" and model == "m2":
                    raise TimeoutError("llm timeout")
                return f"好的，了解，那麻烦微信发一下配置和报价（{prompt_variant.id}/{model}）。"

            return responder

        result = run_comparison_matrix(
            prompts,
            models,
            script_turns,
            responder_factory=factory,
        )

        self.assertIsInstance(result, ComparisonResult)
        self.assertEqual(result.total_cells, 4)
        self.assertEqual(result.ok_cells, 3)
        self.assertEqual(result.error_cells, 1)
        self.assertEqual(len(result.cells), 4)

        failed = [c for c in result.cells if c.status == "error"]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0].prompt_id, "p1")
        self.assertEqual(failed[0].model, "m2")
        self.assertIsNotNone(failed[0].error)
        self.assertIn("timeout", failed[0].error.lower())
        self.assertIsNone(failed[0].qa_report)
        self.assertIsNone(failed[0].score)

        succeeded = [c for c in result.cells if c.status == "ok"]
        self.assertEqual(len(succeeded), 3)
        for cell in succeeded:
            self.assertIsInstance(cell, ComparisonCell)
            self.assertIsNotNone(cell.qa_report)
            self.assertIsNotNone(cell.score)
            self.assertEqual(cell.qa_report.grade, "A")
            self.assertGreater(cell.score.total_score, 0.0)
            self.assertGreaterEqual(cell.latency_ms, 0.0)

        # Ensure full result is dataclass-serializable for bridge/JSON output.
        payload = asdict(result)
        self.assertEqual(payload["total_cells"], 4)
        self.assertEqual(payload["ok_cells"], 3)
        self.assertEqual(payload["error_cells"], 1)

    def test_matrix_offline_default_responder_and_dict_prompts(self) -> None:
        prompts = [
            {"id": "v1", "label": "稳健版", "system_prompt": "简洁口语问询。"},
            {"id": "v2", "label": "礼貌版", "system_prompt": "礼貌确认库存与报价。"},
        ]
        models = ["mock-qwen", "mock-deepseek"]
        script_turns = [
            "喂你好，请问哪位？",
            "我们有做工作站租赁，请问要什么配置？",
            "可以加微信发报价单。",
        ]

        result = run_comparison_matrix(prompts, models, script_turns)
        self.assertEqual(result.total_cells, 4)
        self.assertEqual(result.ok_cells, 4)
        self.assertEqual(result.error_cells, 0)
        for cell in result.cells:
            self.assertEqual(cell.status, "ok")
            self.assertGreaterEqual(len(cell.transcript), 6)
            self.assertEqual(cell.qa_report.grade, "A")
            self.assertEqual(cell.score.status, "ok")


class TestBoundaryEventSimulator(unittest.TestCase):
    def test_simulate_boundary_no_response_escalates_1_2_3_and_hangs_up(self) -> None:
        engine = SkillEngine()
        r1 = simulate_boundary_event("no_response", engine=engine)
        r2 = simulate_boundary_event("no_response", engine=engine)
        r3 = simulate_boundary_event("no_response", engine=engine)

        self.assertEqual(r1["event"], "no_response")
        self.assertEqual(r1["step"], 1)
        self.assertFalse(r1["should_hangup"])

        self.assertEqual(r2["step"], 2)
        self.assertFalse(r2["should_hangup"])

        self.assertEqual(r3["step"], 3)
        self.assertTrue(r3["should_hangup"])
        self.assertEqual(r3["disposition"], "no_answer")

    def test_simulate_boundary_no_response_supports_shared_state_dict(self) -> None:
        state: dict = {}
        r1 = simulate_boundary_event("no_response", state=state)
        r2 = simulate_boundary_event("no_response", state=state)
        r3 = simulate_boundary_event("no_response", state=state)

        self.assertEqual(r1["step"], 1)
        self.assertEqual(r2["step"], 2)
        self.assertEqual(r3["step"], 3)
        self.assertTrue(r3["should_hangup"])

    def test_simulate_boundary_noise_blocks_interruption(self) -> None:
        res = simulate_boundary_event("noise")
        self.assertEqual(res["event"], "noise")
        self.assertTrue(res["blocked"])
        self.assertFalse(res["should_hangup"])
        self.assertEqual(res["action"], "block_interruption")

    def test_simulate_boundary_hangup_emits_disposition(self) -> None:
        res = simulate_boundary_event("hangup")
        self.assertEqual(res["event"], "hangup")
        self.assertTrue(res["should_hangup"])
        self.assertTrue(bool(res["disposition"]))

    def test_simulate_boundary_rejects_unknown_event(self) -> None:
        with self.assertRaises(ValueError):
            simulate_boundary_event("unknown_event")  # type: ignore[arg-type]


class TestCheckpointerQaAndEvalTables(unittest.TestCase):
    def test_checkpointer_qa_report_and_eval_run_roundtrip_in_memory(self) -> None:
        turns = [
            {"speaker": "ai", "text": "您好，请问贵司有工作站租赁吗？"},
            {"speaker": "customer", "text": "有的，可以加微信我把报价发您。"},
            {"speaker": "ai", "text": "好的，那我加您微信。"},
        ]
        report = evaluate_call_qa("call-001", turns, duration_s=45.0)
        score = score_call("call-001", transcript=turns, result={"duration_s": 45.0})

        with SQLiteCheckpointer(":memory:") as cp:
            saved = cp.save_qa_report("call-001", report, score=score)
            self.assertEqual(saved["call_id"], "call-001")
            self.assertEqual(saved["grade"], "A")

            loaded = cp.get_qa_report("call-001")
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded["call_id"], "call-001")
            self.assertEqual(loaded["grade"], "A")
            self.assertEqual(loaded["tags"], report.tags)
            self.assertEqual(loaded["reason_summary"], report.reason_summary)
            self.assertFalse(loaded["skipped_by_filter"])
            self.assertEqual(loaded["score"]["qa_grade"], "A")
            self.assertEqual(loaded["score"]["total_score"], score.total_score)

            # Idempotent overwrite on same call_id
            updated_report = QaReport(
                call_id="call-001",
                grade="B",
                tags=["中意向"],
                reason_summary="人工复核调整为 B 级",
                extracted_fields={"wechat": True},
                skipped_by_filter=False,
                filter_reason="",
                raw_source="manual",
            )
            cp.save_qa_report("call-001", updated_report, score=score)
            reloaded = cp.get_qa_report("call-001")
            assert reloaded is not None
            self.assertEqual(reloaded["grade"], "B")
            self.assertEqual(reloaded["tags"], ["中意向"])
            self.assertEqual(reloaded["extracted_fields"], {"wechat": True})

            self.assertIsNone(cp.get_qa_report("non-existent"))

            # eval_runs roundtrip & idempotent update
            cp.save_eval_run(
                "run-001",
                script_name="workstation_dual.json",
                prompt_count=2,
                model_count=3,
                ok_cells=5,
                error_cells=1,
                summary={"avg_score": 88.5},
            )
            cp.save_eval_run(
                "run-002",
                script_name="plc_inquiry.json",
                prompt_count=3,
                model_count=2,
                ok_cells=6,
                error_cells=0,
                summary={"avg_score": 91.2},
            )
            # Idempotent update on run-001
            cp.save_eval_run(
                "run-001",
                script_name="workstation_dual.json",
                prompt_count=2,
                model_count=3,
                ok_cells=6,
                error_cells=0,
                summary={"avg_score": 90.0},
            )

            runs = cp.list_eval_runs(limit=10)
            self.assertEqual(len(runs), 2)
            by_id = {r["run_id"]: r for r in runs}
            self.assertEqual(by_id["run-001"]["ok_cells"], 6)
            self.assertEqual(by_id["run-001"]["error_cells"], 0)
            self.assertEqual(by_id["run-001"]["summary"], {"avg_score": 90.0})
            self.assertEqual(by_id["run-002"]["script_name"], "plc_inquiry.json")

    def test_module_level_wrappers_work_with_db_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "inquiry-test.db"
            save_qa_report(
                "call-wrap-1",
                {
                    "grade": "C",
                    "tags": ["无意向"],
                    "reason_summary": "客户明确拒绝",
                    "extracted_fields": {},
                    "skipped_by_filter": False,
                },
                score={"total_score": 72.0, "qa_grade": "C"},
                db_path=db_path,
            )
            loaded = get_qa_report("call-wrap-1", db_path=db_path)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded["grade"], "C")

            save_eval_run(
                "run-wrap-1",
                script_name="demo.json",
                prompt_count=1,
                model_count=1,
                ok_cells=1,
                error_cells=0,
                summary={"ok": True},
                db_path=db_path,
            )
            runs = list_eval_runs(db_path=db_path)
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["run_id"], "run-wrap-1")


if __name__ == "__main__":
    unittest.main()
