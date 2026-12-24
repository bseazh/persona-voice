"""0-token deterministic bridge tests for CCGPT S2 workbench commands.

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


class TestDriverWorkbench(unittest.TestCase):
    def test_campaigns_save_status_and_stats_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "s2_workbench.db")

            # Create a draft agent via agents_save
            code_ag, out_ag = _run_driver_cli(
                "agents_save",
                {
                    "db_path": db_path,
                    "agent": {
                        "name": "外呼测试智能体",
                        "direction": "outbound",
                        "status": "draft",
                        "opening_template": "您好，请问贵司有现货吗？",
                        "system_prompt": "询问现货与含税价格",
                    },
                },
            )
            self.assertEqual(code_ag, 0, out_ag)
            agent_id = out_ag["agent"]["agent_id"]

            # Save campaign bound to draft agent
            code_cs, out_cs = _run_driver_cli(
                "campaigns_save",
                {
                    "db_path": db_path,
                    "campaign": {
                        "name": "S2 外呼批次 1",
                        "agent_id": agent_id,
                        "is_test": False,
                        "leads": [{"phone": "19221659824", "name": "优易"}],
                    },
                },
            )
            self.assertEqual(code_cs, 0, out_cs)
            self.assertTrue(out_cs.get("ok"), out_cs)
            campaign_id = out_cs["campaign"]["campaign_id"]

            # Starting campaign with draft agent must fail with agent_not_published
            code_bad, out_bad = _run_driver_cli(
                "campaigns_status",
                {"db_path": db_path, "campaign_id": campaign_id, "status": "running"},
            )
            self.assertEqual(code_bad, 0, out_bad)
            self.assertFalse(out_bad.get("started", True))
            self.assertEqual(out_bad.get("error"), "agent_not_published")

            # Publish agent then start campaign
            code_pub, out_pub = _run_driver_cli(
                "agents_publish",
                {"db_path": db_path, "agent_id": agent_id},
            )
            self.assertEqual(code_pub, 0, out_pub)

            code_ok, out_ok = _run_driver_cli(
                "campaigns_status",
                {"db_path": db_path, "campaign_id": campaign_id, "status": "running"},
            )
            self.assertEqual(code_ok, 0, out_ok)
            self.assertTrue(out_ok.get("started"), out_ok)
            self.assertEqual(out_ok["campaign"]["status"], "running")

            # List campaigns & stats
            code_cl, out_cl = _run_driver_cli("campaigns_list", {"db_path": db_path})
            self.assertEqual(code_cl, 0, out_cl)
            self.assertEqual(len(out_cl["campaigns"]), 1)

            code_st, out_st = _run_driver_cli(
                "workbench_stats",
                {"db_path": db_path, "granularity": "day", "include_test": True},
            )
            self.assertEqual(code_st, 0, out_st)
            self.assertEqual(len(out_st["stats"]["outcomes"]), 14)

    def test_risk_rules_qa_templates_and_call_time_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "s2_rules.db")

            code_rs, out_rs = _run_driver_cli(
                "risk_rules_save",
                {
                    "db_path": db_path,
                    "rule": {
                        "rule_id": "r_7d",
                        "name": "7天内限呼2次",
                        "enabled": True,
                        "window_days": 7,
                        "max_calls_per_number": 2,
                    },
                },
            )
            self.assertEqual(code_rs, 0, out_rs)
            self.assertTrue(out_rs.get("ok"), out_rs)

            code_rl, out_rl = _run_driver_cli("risk_rules_list", {"db_path": db_path})
            self.assertEqual(code_rl, 0, out_rl)
            self.assertEqual(len(out_rl["rules"]), 1)

            code_qs, out_qs = _run_driver_cli(
                "qa_templates_save",
                {
                    "db_path": db_path,
                    "template": {
                        "template_id": "qa_1",
                        "name": "默认客户原话质检",
                        "criteria": [{"grade": "A", "rule": "报价清晰"}],
                    },
                },
            )
            self.assertEqual(code_qs, 0, out_qs)
            self.assertTrue(out_qs["template"]["customer_only"])

            code_ql, out_ql = _run_driver_cli("qa_templates_list", {"db_path": db_path})
            self.assertEqual(code_ql, 0, out_ql)
            self.assertEqual(len(out_ql["templates"]), 1)

            code_ct, out_ct = _run_driver_cli(
                "call_time_save",
                {
                    "db_path": db_path,
                    "rule": {
                        "rule_id": "default",
                        "name": "标准时段",
                        "enabled": True,
                        "windows": ["09:00-12:00", "14:00-20:00"],
                    },
                },
            )
            self.assertEqual(code_ct, 0, out_ct)
            self.assertEqual(out_ct["call_time"]["windows"], ["09:00-12:00", "14:00-20:00"])


if __name__ == "__main__":
    unittest.main()
