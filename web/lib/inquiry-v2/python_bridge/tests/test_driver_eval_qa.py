"""0-token deterministic bridge tests for CCGPT P3 QA & Eval commands.

Run: .venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
DRIVER_PATH = Path(__file__).resolve().parents[1] / "driver.py"
GOLDEN_FIXTURE_PATH = (
    REPO_ROOT / "tests" / "inquiry" / "l1_scenarios" / "ccgpt_qa_golden_fixture.json"
)


def _run_driver_cli(command: str, payload: dict) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(DRIVER_PATH), command],
        input=json.dumps(payload, ensure_ascii=False),
        text=True,
        capture_output=True,
        cwd=str(REPO_ROOT),
        check=False,
    )
    try:
        parsed = json.loads(proc.stdout) if proc.stdout.strip() else {}
    except json.JSONDecodeError:
        parsed = {"raw_stdout": proc.stdout, "raw_stderr": proc.stderr}
    return proc.returncode, parsed


class TestDriverEvalQa(unittest.TestCase):
    def test_driver_qa_analyze_enforces_customer_only_trap(self):
        fixture = json.loads(GOLDEN_FIXTURE_PATH.read_text(encoding="utf-8"))
        g1 = next(c for c in fixture["cases"] if c["id"] == "G1_ai_self_bias_trap")

        code, out = _run_driver_cli(
            "qa_analyze",
            {
                "call_id": "bridge-g1-trap",
                "turns": g1["turns"],
                "duration_s": g1["duration_s"],
                "pre_disposition": g1["pre_disposition"],
            },
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(out.get("ok"), out)
        qa_report = out["qa_report"]
        score = out["score"]
        self.assertEqual(qa_report["grade"], "C")
        self.assertFalse(qa_report["skipped_by_filter"])
        self.assertEqual(score["status"], "ok")
        self.assertEqual(score["qa_grade"], "C")
        self.assertIn("opening", score["dimensions"])

    def test_driver_eval_scripts_list_finds_ccgpt_scripts(self):
        code, out = _run_driver_cli("eval_scripts_list", {})
        self.assertEqual(code, 0, out)
        self.assertTrue(out.get("ok"), out)
        scripts = out["scripts"]
        names = [s["name"] for s in scripts]
        self.assertIn("ccgpt-01-opening-assistant.json", names)
        self.assertIn("ccgpt-02-backchannel-and-partial-reject.json", names)
        self.assertIn("ccgpt-03-hostile-hangup.json", names)

        s01 = next(s for s in scripts if s["name"] == "ccgpt-01-opening-assistant.json")
        self.assertTrue(s01["has_opening_asr"])
        self.assertEqual(s01["lines_count"], 0)
        self.assertIsInstance(s01["comment"], str)

    def test_driver_eval_compare_validates_6x6_cap(self):
        prompts = [
            {"id": "p1", "label": "礼貌版", "system_prompt": "礼貌询问"},
        ]
        seven_models = [f"model-{i}" for i in range(7)]

        code, out = _run_driver_cli(
            "eval_compare",
            {
                "prompts": prompts,
                "models": seven_models,
                "script_turns": ["你好，我们有现货"],
            },
        )
        self.assertNotEqual(code, 0)
        self.assertFalse(out.get("ok", True))
        self.assertIn("error", out)
        self.assertIn("max_models", out["error"])

    def test_driver_eval_compare_runs_with_script_name_and_blocks_traversal(self):
        prompts = [
            {"id": "p1", "label": "礼貌版", "system_prompt": "礼貌询问"},
            {"id": "p2", "label": "直接版", "system_prompt": "直奔主题"},
        ]
        models = ["mock-a", "mock-b"]

        code, out = _run_driver_cli(
            "eval_compare",
            {
                "prompts": prompts,
                "models": models,
                "script_name": "ccgpt-02-backchannel-and-partial-reject.json",
            },
        )
        self.assertEqual(code, 0, out)
        self.assertTrue(out.get("ok"), out)
        result = out["result"]
        self.assertEqual(result["total_cells"], 4)
        self.assertEqual(result["ok_cells"], 4)
        self.assertEqual(result["error_cells"], 0)

        # Path traversal must be rejected cleanly with structured error JSON.
        bad_code, bad_out = _run_driver_cli(
            "eval_compare",
            {
                "prompts": prompts[:1],
                "models": models[:1],
                "script_name": "../eval_hard_scenarios.py",
            },
        )
        self.assertNotEqual(bad_code, 0)
        self.assertFalse(bad_out.get("ok", True))
        self.assertIn("error", bad_out)

    def test_driver_eval_boundary_step_all_three_events(self):
        state: dict = {"silence_hits": 0}
        for expected_step in (1, 2, 3):
            code, out = _run_driver_cli(
                "eval_boundary_step",
                {"event": "no_response", "state": state},
            )
            self.assertEqual(code, 0, out)
            self.assertTrue(out.get("ok"), out)
            self.assertEqual(out["result"]["event"], "no_response")
            self.assertEqual(out["result"]["step"], expected_step)
            self.assertNotIn("engine", out["state"])
            self.assertEqual(out["state"]["silence_hits"], expected_step)
            state = out["state"]

        code_noise, out_noise = _run_driver_cli(
            "eval_boundary_step",
            {"event": "noise", "state": state},
        )
        self.assertEqual(code_noise, 0, out_noise)
        self.assertTrue(out_noise.get("ok"), out_noise)
        self.assertEqual(out_noise["result"]["event"], "noise")
        self.assertTrue(out_noise["result"]["blocked"])

        code_hangup, out_hangup = _run_driver_cli(
            "eval_boundary_step",
            {"event": "hangup", "state": state},
        )
        self.assertEqual(code_hangup, 0, out_hangup)
        self.assertTrue(out_hangup.get("ok"), out_hangup)
        self.assertEqual(out_hangup["result"]["event"], "hangup")
        self.assertTrue(out_hangup["result"]["should_hangup"])

    def test_driver_eval_runs_list_and_save_isolated_db(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "eval_bridge_test.db")
            code_cmp, out_cmp = _run_driver_cli(
                "eval_compare",
                {
                    "prompts": [{"id": "p1", "label": "A", "system_prompt": "测试"}],
                    "models": ["mock-1"],
                    "script_name": "ccgpt-02-backchannel-and-partial-reject.json",
                    "save": True,
                    "db_path": db_path,
                },
            )
            self.assertEqual(code_cmp, 0, out_cmp)
            self.assertTrue(out_cmp.get("ok"), out_cmp)
            run_id = out_cmp["result"]["run_id"]

            code_list, out_list = _run_driver_cli(
                "eval_runs_list",
                {"limit": 10, "offset": 0, "db_path": db_path},
            )
            self.assertEqual(code_list, 0, out_list)
            self.assertTrue(out_list.get("ok"), out_list)
            runs = out_list["runs"]
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["run_id"], run_id)
            self.assertEqual(runs[0]["script_name"], "ccgpt-02-backchannel-and-partial-reject.json")
            self.assertEqual(runs[0]["ok_cells"], 1)


if __name__ == "__main__":
    unittest.main()
