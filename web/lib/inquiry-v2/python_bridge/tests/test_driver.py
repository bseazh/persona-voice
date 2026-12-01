"""0-token deterministic tests for the consult-v2 python_bridge driver.

Run: .venv-agent/bin/python -m unittest discover web/lib/inquiry-v2/python_bridge/tests -v
Covers the JSON bridge protocol end to end (incl. one real subprocess round-trip),
offline intake/clarify/plan/run semantics, and the internal-field isolation guarantees
the workbench authorization panel is supposed to display.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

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


class TestIntakeMode(unittest.TestCase):
    """M4-T4.3: intake mode switch (offline default; live degrades without creds)."""

    def test_intake_explicit_offline_mode(self):
        out = driver._cmd_intake({"request": STANDARD_REQUEST, "mode": "offline"})
        self.assertEqual(out["mode_requested"], "offline")
        self.assertEqual(out["mode_effective"], "offline")
        self.assertEqual(out["matched_profile"], "workstation_rental")

    def test_intake_live_without_credentials_degrades_offline(self):
        with patch.dict(
            os.environ,
            {"DASHSCOPE_API_KEY": "", "DEEPSEEK_API_KEY": ""},
        ):
            out = driver._cmd_intake({"request": STANDARD_REQUEST, "mode": "live"})
        self.assertEqual(out["mode_requested"], "live")
        self.assertEqual(out["mode_effective"], "offline")
        self.assertEqual(out["degraded_reason"], "live_llm_credentials_missing")
        self.assertEqual(out["matched_profile"], "workstation_rental")

    def test_intake_miss_profile_uses_universal_template(self):
        out = driver._cmd_intake({"request": "帮我订一份公司午餐", "mode": "offline"})
        self.assertIsNone(out["matched_profile"])
        self.assertEqual(out["result"]["spec"]["profile_id"], "universal")

    def test_intake_invalid_mode_rejected(self):
        with self.assertRaises(ValueError):
            driver._cmd_intake({"request": STANDARD_REQUEST, "mode": "yolo"})


class TestDiscover(unittest.TestCase):
    def test_discover_seed_fallback_without_serpapi(self):
        with patch.dict(os.environ, {"SERPAPI_API_KEY": ""}):
            out = driver._cmd_discover({"spec": _std_spec()})
        self.assertEqual(out["source"], "seed_fallback")
        self.assertTrue(out["keywords"])
        ids = {c["supplier_id"] for c in out["candidates"]}
        self.assertEqual(
            ids,
            {"sup_youyi", "sup_lenovo_daas", "sup_edianyun", "sup_xinanyun"},
        )
        for candidate in out["candidates"]:
            self.assertTrue(candidate["phone"], candidate["supplier_id"])

    def test_discover_requires_spec(self):
        with self.assertRaises(ValueError):
            driver._cmd_discover({})


class TestSupplierScript(unittest.TestCase):
    def test_scripted_supplier_lines(self):
        task = driver._cmd_plan({"spec": _std_spec()})["call_tasks"][0]
        out = driver._cmd_supplier_script({"task": task})
        self.assertEqual(out["supplier_id"], "sup_youyi")
        self.assertTrue(out["scripted"])
        self.assertEqual(len(out["lines"]), 8)

    def test_generic_fallback_for_unscripted_supplier(self):
        task = driver._cmd_plan({"spec": _std_spec()})["call_tasks"][0]
        task["supplier"]["supplier_id"] = "sup_manual_x"
        out = driver._cmd_supplier_script({"task": task})
        self.assertFalse(out["scripted"])
        self.assertEqual(out["lines"], driver.GENERIC_SUPPLIER_SCRIPT)

    def test_requires_task(self):
        with self.assertRaises(ValueError):
            driver._cmd_supplier_script({})


class TestLiveSessionOffline(unittest.TestCase):
    """0-token live-session bridge: deterministic responder/extractor, channel l2_web_voice."""

    @classmethod
    def setUpClass(cls):
        cls.spec = _std_spec()
        cls.task = driver._cmd_plan({"spec": cls.spec})["call_tasks"][0]
        cls.started = driver._cmd_session_start({"task": cls.task, "mode": "offline"})
        cls.turn = driver._cmd_session_turn({
            "state": cls.started["state"],
            "supplier_text": "你好，能做，低配4070有2台现货半年租每月1100含税一年租每月950含税；高配4090有1台现货半年租每月2100含税一年租每月1850含税。",
        })
        cls.finished = driver._cmd_session_finish({"state": cls.turn["state"]})

    def test_start_produces_opening_and_initial_state(self):
        self.assertTrue(self.started["opening_text"])
        self.assertEqual(self.started["state"]["mode"], "offline")
        self.assertGreater(self.started["goal_state"]["progress"]["total"], 0)
        self.assertTrue(self.started["directive"]["action"])

    def test_turn_advances_progress_and_six_status_ledger(self):
        self.assertTrue(self.turn["agent_reply"])
        self.assertGreaterEqual(self.turn["goal_state"]["progress"]["done"], 1)
        goals = self.turn["state"]["ledger"]["goals"]
        self.assertGreater(len(goals), 0)
        valid = {"pending", "partial", "answered", "deferred", "not_applicable", "declined"}
        for goal in goals.values():
            self.assertIn(goal["status"], valid)

    def test_finish_builds_grounded_call_result(self):
        result = self.finished["call_result"]
        self.assertEqual(result["channel"], "l2_web_voice")
        self.assertGreaterEqual(result["turn_count"], 1)
        self.assertGreaterEqual(len(result["offers"]), 1)
        for offer in result["offers"]:
            self.assertTrue(offer["evidence_quotes"], offer["offer_id"])

    def test_custom_supplier_compiled_on_demand(self):
        out = driver._cmd_session_start({
            "spec": self.spec,
            "supplier": {
                "supplier_id": "sup_manual_x",
                "name": "手动测试供应商A",
                "phone": "0755-00000000",
            },
            "mode": "offline",
        })
        self.assertTrue(out["call_task"]["call_task_id"].endswith("sup_manual_x"))
        self.assertEqual(out["call_task"]["supplier"]["name"], "手动测试供应商A")

    def test_session_commands_require_prior_payloads(self):
        with self.assertRaises(ValueError):
            driver._cmd_session_turn({"supplier_text": "hello"})
        with self.assertRaises(ValueError):
            driver._cmd_session_turn({"state": self.started["state"], "supplier_text": "  "})
        with self.assertRaises(ValueError):
            driver._cmd_session_start({"mode": "offline"})


def _finished_offline_call():
    """One full 0-token session (start -> turn -> finish) shared by compare/publish tests."""
    spec = _std_spec()
    task = driver._cmd_plan({"spec": spec})["call_tasks"][0]
    started = driver._cmd_session_start({"task": task, "mode": "offline"})
    turn = driver._cmd_session_turn({
        "state": started["state"],
        "supplier_text": "你好，能做，低配4070有2台现货半年租每月1100含税一年租每月950含税；高配4090有1台现货半年租每月2100含税一年租每月1850含税。",
    })
    finished = driver._cmd_session_finish({"state": turn["state"]})
    return spec, finished["call_result"]


class TestCompareLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec, cls.result = _finished_offline_call()

    def test_compare_ranks_live_result(self):
        out = driver._cmd_compare({"spec": self.spec, "results": [self.result]})
        self.assertGreaterEqual(len(out["ranked_rows"]), 1)
        self.assertEqual(out["weights"]["price_weight"], 60.0)
        self.assertEqual(out["weights"]["delivery_weight"], 40.0)
        self.assertIn("|", out["markdown"])

    def test_compare_requires_results(self):
        with self.assertRaises(ValueError):
            driver._cmd_compare({"spec": self.spec, "results": []})


class TestPublishFeishu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec, cls.result = _finished_offline_call()
        cls.ranked = driver._cmd_compare(
            {"spec": cls.spec, "results": [cls.result]}
        )["ranked_rows"]

    def test_publish_dry_run_without_credentials(self):
        with patch.dict(
            os.environ,
            {"LARK_APP_TOKEN": "", "LARK_CALLS_TABLE_ID": "", "LARK_TASKS_TABLE_ID": ""},
        ):
            out = driver._cmd_publish_feishu({
                "spec": self.spec,
                "results": [self.result],
                "ranked_rows": self.ranked,
            })
        self.assertTrue(out["ok"])          # bridge command succeeded
        publish = out["publish"]
        self.assertFalse(publish["ok"])     # degraded: nothing really written
        self.assertEqual(publish["mode"], "dry-run")
        self.assertGreaterEqual(publish["calls_written"], 1)
        self.assertGreaterEqual(publish["tasks_written"], 1)

    def test_publish_requires_results(self):
        with self.assertRaises(ValueError):
            driver._cmd_publish_feishu({"spec": self.spec, "results": []})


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

    def test_discover_via_subprocess(self):
        spec = _std_spec()
        proc = subprocess.run(
            [sys.executable, str(DRIVER_PATH), "discover"],
            input=json.dumps({"spec": spec}, ensure_ascii=False),
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(DRIVER_PATH.parents[4]),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertIn(payload["source"], {"seed_fallback", "discovery_pipeline"})
        self.assertTrue(payload["candidates"])

    def test_bad_command_exit_code(self):
        proc = subprocess.run(
            [sys.executable, str(DRIVER_PATH), "nope"],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(DRIVER_PATH.parents[4]),
        )
        self.assertEqual(proc.returncode, 2)


class TestM7CheckpointerAndFeedback(unittest.TestCase):
    """M7-T7.3 bridge tests: SQLite checkpointer, edited_fields, dynamic goals, feedback advisor."""

    def setUp(self):
        import tempfile

        self._tmp = tempfile.TemporaryDirectory()
        self._db_path = str(Path(self._tmp.name) / "test-m7.db")
        self._env_patch = patch.dict(os.environ, {"INQUIRY_DB_PATH": self._db_path})
        self._env_patch.start()

    def tearDown(self):
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_clarify_with_edited_fields(self):
        first = driver._cmd_intake({"request": "帮我找办公室保洁公司", "mode": "offline"})["result"]
        self.assertTrue(first["clarification_questions"])
        self.assertTrue(first["clarification_questions"][0].get("options"))
        merged = driver._cmd_clarify({
            "result": first,
            "answers": {q["field"]: q["options"][0] for q in first["clarification_questions"]},
            "edited_fields": {
                "add": [{"label": "是否提供环保检测报告"}],
                "remove": ["payment_and_warranty"],
            },
        })["result"]
        labels = [f["label"] for f in merged["spec"]["target_fields"]]
        ids = [f["id"] for f in merged["spec"]["target_fields"]]
        self.assertIn("是否提供环保检测报告", labels)
        self.assertNotIn("payment_and_warranty", ids)

    def test_tasks_crud_and_session_checkpoint_recovery(self):
        spec = _std_spec()
        saved = driver._cmd_tasks_save({"spec": spec, "title": "工作站测试任务"})
        self.assertTrue(saved["ok"])
        self.assertEqual(saved["task"]["task_id"], spec["task_id"])

        listed = driver._cmd_tasks_list({})
        self.assertEqual(len(listed["tasks"]), 1)
        self.assertEqual(listed["tasks"][0]["title"], "工作站测试任务")

        task = driver._cmd_plan({"spec": spec})["call_tasks"][0]
        started = driver._cmd_session_start({
            "task": task,
            "mode": "offline",
            "persist": True,
            "task_id": spec["task_id"],
            "session_id": task["call_task_id"],
        })
        self.assertIn("checkpoint", started)

        turn = driver._cmd_session_turn({
            "state": started["state"],
            "supplier_text": "对了，除了租金外还要另收800元管理费，高配4090没货了，有5080可以替代，一年1500一个月含税。",
            "persist": True,
            "task_id": spec["task_id"],
            "session_id": task["call_task_id"],
        })
        goals = list(turn["state"]["ledger"]["goals"].values())
        self.assertTrue(any(g.get("is_dynamic") for g in goals))

        finished = driver._cmd_session_finish({
            "state": turn["state"],
            "persist": True,
            "task_id": spec["task_id"],
            "session_id": task["call_task_id"],
        })
        self.assertIn("checkpoint", finished)

        loaded = driver._cmd_tasks_load({"task_id": spec["task_id"]})
        self.assertTrue(loaded["found"])
        self.assertEqual(len(loaded["sessions"]), 1)
        self.assertEqual(loaded["sessions"][0]["status"], "completed")
        self.assertIsNotNone(loaded["sessions"][0]["result"])

        # Cross-call feedback analyze & apply -> revision + 1
        analyzed = driver._cmd_feedback_analyze({
            "spec": spec,
            "results": [finished["call_result"]],
            "dynamic_goals": [g for g in goals if g.get("is_dynamic")],
        })
        self.assertGreaterEqual(len(analyzed["suggestions"]), 1)

        applied = driver._cmd_feedback_apply({
            "spec": spec,
            "accepted_ids": [s["id"] for s in analyzed["suggestions"]],
            "suggestions": analyzed["suggestions"],
            "persist": True,
        })
        self.assertEqual(applied["previous_revision"], 1)
        self.assertEqual(applied["new_revision"], 2)
        self.assertEqual(applied["spec"]["task_revision"], 2)

        reloaded = driver._cmd_tasks_load({"task_id": spec["task_id"]})
        self.assertEqual(reloaded["task"]["revision"], 2)
        self.assertGreaterEqual(len(reloaded["revisions"]), 1)


if __name__ == "__main__":
    unittest.main()
