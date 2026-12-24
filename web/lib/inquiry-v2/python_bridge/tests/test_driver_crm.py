"""0-token deterministic bridge tests for CCGPT P4 CRM, redial, outreach, KB review, and dashboard KPI commands."""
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


class TestDriverCrm(unittest.TestCase):
    def test_crm_import_dedup_and_blacklist_toggle(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "crm_bridge.db")
            code_bl, out_bl = _run_driver_cli(
                "crm_blacklist_toggle",
                {"db_path": db_path, "phone": "+86 139-1111-2222", "blocked": True, "reason": "opt_out"},
            )
            self.assertEqual(code_bl, 0, out_bl)
            self.assertTrue(out_bl.get("ok"))
            self.assertTrue(out_bl["entry"]["blocked"])

            code_imp, out_imp = _run_driver_cli(
                "crm_import",
                {
                    "db_path": db_path,
                    "rows": [
                        {"phone": "+86 138-0000-0000", "name": "王五", "company": "测试科技"},
                        {"phone": "13800000000", "name": "王五重复"},
                        {"phone": "13911112222", "name": "黑名单"},
                    ],
                },
            )
            self.assertEqual(code_imp, 0, out_imp)
            self.assertEqual(out_imp["result"], {"inserted": 1, "deduped": 1, "blocked": 1})

            code_list, out_list = _run_driver_cli("crm_list", {"db_path": db_path})
            self.assertEqual(code_list, 0, out_list)
            self.assertEqual(len(out_list["leads"]), 1)
            self.assertEqual(len(out_list["blacklist"]), 1)

    def test_redial_list_and_outreach_send_test(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "crm_outreach.db")
            code_rd, out_rd = _run_driver_cli("redial_list", {"db_path": db_path})
            self.assertEqual(code_rd, 0, out_rd)
            self.assertEqual(out_rd["jobs"], [])

            code_ot, out_ot = _run_driver_cli(
                "outreach_send_test",
                {
                    "db_path": db_path,
                    "event": "A_intent",
                    "payload": {"phone": "13800000000", "note": "mock test"},
                },
            )
            self.assertEqual(code_ot, 0, out_ot)
            self.assertEqual(len(out_ot["records"]), 3)
            self.assertTrue(all(r["status"] == "ok" for r in out_ot["records"]))

    def test_kb_candidates_and_dashboard_kpi_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "crm_kb_kpi.db")
            code_kpi, out_kpi = _run_driver_cli(
                "dashboard_kpi",
                {"db_path": db_path, "direction": "outbound"},
            )
            self.assertEqual(code_kpi, 0, out_kpi)
            self.assertEqual(out_kpi["kpi"]["connected_count"], 0)
            self.assertEqual(out_kpi["kpi"]["avg_duration_s"], 0.0)
            self.assertEqual(out_kpi["kpi"]["grades"]["A"], 0)

            code_kbc, out_kbc = _run_driver_cli("kb_candidates_list", {"db_path": db_path})
            self.assertEqual(code_kbc, 0, out_kbc)
            self.assertEqual(out_kbc["candidates"], [])

            # Seed one candidate via Python so we can test kb_candidate_review via CLI
            from services.delivery.crm_store import CrmStore

            with CrmStore(db_path=db_path) as store:
                cand = store.add_kb_candidate("有现货吗？", session_id="s1", answer_draft="有")

            code_rev, out_rev = _run_driver_cli(
                "kb_candidate_review",
                {"db_path": db_path, "candidate_id": cand["candidate_id"], "action": "approve"},
            )
            self.assertEqual(code_rev, 0, out_rev)
            self.assertEqual(out_rev["candidate"]["status"], "approved")


class TestDriverCrmS4(unittest.TestCase):
    def test_filter_stage_report_and_push_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db = str(Path(tmpdir) / "s4_bridge.db")
            code, out = _run_driver_cli(
                "crm_import",
                {"db_path": db, "rows": [
                    {"phone": "13800000001", "name": "甲", "region": "深圳", "tags": ["现货"], "grade": "A"},
                    {"phone": "13800000002", "name": "乙", "region": "广州", "tags": ["现货"], "grade": "E"},
                ]},
            )
            self.assertEqual(code, 0, out)

            spec = {"include": {"tags": ["现货"]}, "exclude": {"grade": ["E", "F"]}}
            code, out = _run_driver_cli("crm_filter_run", {"db_path": db, "spec": spec})
            self.assertEqual(code, 0, out)
            self.assertEqual([l["phone"] for l in out["leads"]], ["13800000001"])

            code, out = _run_driver_cli("crm_filter_save", {"db_path": db, "name": "现货优质", "spec": spec})
            self.assertEqual(code, 0, out)
            code, out = _run_driver_cli("crm_filter_list", {"db_path": db})
            self.assertEqual(out["filters"][0]["name"], "现货优质")

            code, out = _run_driver_cli(
                "crm_stage_update",
                {"db_path": db, "phone": "13800000001", "to_stage": "following", "owner": "销售甲", "note": "首跟"},
            )
            self.assertEqual(code, 0, out)
            self.assertEqual(out["lead"]["stage"], "following")

            code, out = _run_driver_cli(
                "crm_stage_update", {"db_path": db, "phone": "13800000001", "to_stage": "pool"}
            )
            self.assertNotEqual(code, 0)
            self.assertIn("invalid_stage_transition", out.get("error", ""))

            code, out = _run_driver_cli("crm_follow_logs", {"db_path": db, "phone": "13800000001"})
            self.assertEqual(len(out["logs"]), 1)

            code, out = _run_driver_cli("crm_report", {"db_path": db})
            self.assertEqual(code, 0, out)
            self.assertEqual(len(out["report"]["briefing"]), 8)

            code, out = _run_driver_cli(
                "campaigns_save",
                {"db_path": db, "campaign": {"name": "推送", "agent_id": "a1", "campaign_id": "camp_s4"}},
            )
            self.assertEqual(code, 0, out)
            _run_driver_cli("crm_blacklist_toggle", {"db_path": db, "phone": "13800000002", "blocked": True})
            code, out = _run_driver_cli(
                "crm_push_to_campaign",
                {"db_path": db, "campaign_id": "camp_s4", "phones": ["13800000001", "13800000002"]},
            )
            self.assertEqual(code, 0, out)
            self.assertEqual(out["result"], {"added": 1, "skipped_blacklist": 1})


if __name__ == "__main__":
    unittest.main()
