"""0-token deterministic tests for the consult-v2 python_bridge driver.

Run: .venv-agent/bin/python -m unittest discover web/lib/inquiry-v2/python_bridge/tests -v
Covers the JSON bridge protocol end to end (incl. one real subprocess round-trip),
offline intake/clarify/plan/run semantics, and the internal-field isolation guarantees
the workbench authorization panel is supposed to display.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

DRIVER_PATH = Path(__file__).resolve().parents[1] / "driver.py"

SPEC = {
    "parent": DRIVER_PATH.parent,
    "location": f"{DRIVER_PATH}:driver",
}


def _load_driver():
    spec = importlib.util.spec_from_file_location("inquiry_v2_driver", DRIVER_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


driver = _load_driver()

STANDARD_REQUEST = "帮我找深圳能租4070和4090工作站的供应商，半年和一年都要问，最好有现货。"


def _std_spec() -> dict:
    out = driver._cmd_intake({"request": STANDARD_REQUEST})
    assert out["ok"], out
    return out["result"]["spec"]


class TestIntake(unittest.TestCase):
    def test_intake_full_conditions_zero_questions(self):
        out = driver._cmd_intake({"request": STANDARD_REQUEST})
        result = out["result"]
        self.assertEqual(result["spec"]["profile_id"], "workstation_rental")
        self.assertEqual(result["spec"]["constraints"]["delivery_city"], "深圳")
        self.assertEqual(result["clarification_questions"], [])
        self.assertEqual(result["parser_source"], "offline")

    def test_intake_missing_city_asks_at_most_three(self):
        out = driver._cmd_intake({"request": "帮我找能租4070工作站的供应商"})
        questions = out["result"]["clarification_questions"]
        self.assertGreaterEqual(len(questions), 1)
        self.assertLessEqual(len(questions), 3)
        self.assertEqual(questions[0]["field"], "delivery_city")
        self.assertTrue(questions[0]["default_value"])

    def test_intake_empty_request_rejected(self):
        # Direct call raises; the JSON error envelope is covered by the subprocess tests.
        with self.assertRaises(ValueError):
            driver._cmd_intake({"request": "   "})


class TestClarify(unittest.TestCase):
    def test_clarify_answer_merges_and_clears_question(self):
        first = driver._cmd_intake({"request": "帮我找能租4070工作站的供应商"})["result"]
        city_q = next(q for q in first["clarification_questions"] if q["field"] == "delivery_city")
        merged = driver._cmd_clarify(
            {"result": first, "answers": {"delivery_city": city_q["default_value"]}}
        )["result"]
        self.assertEqual(merged["spec"]["constraints"]["delivery_city"], city_q["default_value"])
        self.assertNotIn(
            "delivery_city", [q["field"] for q in merged["clarification_questions"]]
        )
        self.assertEqual(len(merged["rounds"]), 2)

    def test_clarify_requires_prior_result(self):
        with self.assertRaises(ValueError):
            driver._cmd_clarify({"answers": {}})


class TestPlan(unittest.TestCase):
    def test_plan_produces_four_isolated_tasks_without_internal_fields(self):
        out = driver._cmd_plan({"spec": _std_spec()})
        tasks = out["call_tasks"]
        self.assertEqual(len(tasks), 4)
        for task in tasks:
            blob = json.dumps(task, ensure_ascii=False)
            self.assertNotIn("internal_scoring", blob)
            self.assertNotIn("internal_budget", blob)
            self.assertFalse(task["guardrails"]["allow_order_commitment"])
            self.assertFalse(task["guardrails"]["allow_budget_disclosure"])
            self.assertTrue(task["call_task_id"].startswith(task["parent_task_id"]))
        supplier_ids = {t["supplier"]["supplier_id"] for t in tasks}
        self.assertEqual(
            supplier_ids,
            {"sup_youyi", "sup_lenovo_daas", "sup_edianyun", "sup_xinanyun"},
        )


class TestRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = driver._cmd_run({"spec": _std_spec()})

    def test_four_call_results(self):
        self.assertEqual(len(self.out["results"]), 4)
        self.assertEqual(len(self.out["goal_states"]), 4)

    def test_not_matched_supplier_single_turn_stop_loss(self):
        xinanyun = next(
            r for r in self.out["results"] if r["supplier_id"] == "sup_xinanyun"
        )
        self.assertEqual(xinanyun["business_match"], "not_matched")
        self.assertEqual(xinanyun["hangup_reason"], "supplier_not_matched")
        self.assertEqual(xinanyun["turn_count"], 1)

    def test_deferred_supplier_flags_followup(self):
        edianyun = next(
            r for r in self.out["results"] if r["supplier_id"] == "sup_edianyun"
        )
        self.assertTrue(edianyun["followup_required"])
        self.assertTrue(edianyun["followup_reason"])

    def test_goal_states_have_progress_and_status(self):
        for state in self.out["goal_states"]:
            self.assertGreater(state["progress"]["total"], 0)
            self.assertGreaterEqual(state["progress"]["done"], 0)
            for goal in state["goals"]:
                self.assertIn(goal["status"], {
                    "pending", "partial", "answered", "deferred",
                    "not_applicable", "declined",
                })

    def test_alternative_offer_ranked_separately(self):
        alt_rows = [row for row in self.out["ranked_rows"] if row["is_alternative"]]
        self.assertTrue(alt_rows)
        self.assertTrue(all("alt_" in row["offer_id"] for row in alt_rows))

    def test_markdown_table_rendered(self):
        self.assertIn("|", self.out["markdown"])
        self.assertIn("4070", self.out["markdown"])

    def test_run_response_never_leaks_internal_budget(self):
        blob = json.dumps(self.out, ensure_ascii=False)
        self.assertNotIn("internal_budget", blob)
        self.assertNotIn("internal_scoring", blob)
        self.assertIn("weights", self.out)

    def test_every_quote_has_evidence(self):
        for result in self.out["results"]:
            for offer in result["offers"]:
                self.assertTrue(offer["evidence_quotes"], offer["offer_id"])


class TestSubprocessProtocol(unittest.TestCase):
    """Real stdin/stdout round-trip, mirroring the Node spawn path."""

    def test_intake_via_subprocess(self):
        proc = subprocess.run(
            [sys.executable, str(DRIVER_PATH), "intake"],
            input=json.dumps({"request": STANDARD_REQUEST}),
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(DRIVER_PATH.parents[4]),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(
            payload["result"]["spec"]["constraints"]["delivery_city"], "深圳"
        )

    def test_bad_command_exit_code(self):
        proc = subprocess.run(
            [sys.executable, str(DRIVER_PATH), "nope"],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(DRIVER_PATH.parents[4]),
        )
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
