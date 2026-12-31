"""0-token deterministic bridge tests for CCGPT S1 first-class agents and agent_groups commands."""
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


class TestDriverAgents(unittest.TestCase):
    def test_clone_template_list_get_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "agents_bridge.db")

            code_clone, out_clone = _run_driver_cli(
                "agents_clone_template",
                {
                    "db_path": db_path,
                    "profile_id": "workstation_rental_dual",
                    "name": "工作站双档克隆",
                    "direction": "outbound",
                },
            )
            self.assertEqual(code_clone, 0, out_clone)
            self.assertTrue(out_clone.get("ok"))
            agent = out_clone["agent"]
            agent_id = agent["agent_id"]
            self.assertEqual(agent["status"], "draft")
            self.assertEqual(agent["source_profile_id"], "workstation_rental_dual")
            self.assertTrue(agent["opening_template"].strip())
            self.assertLessEqual(len(agent["system_prompt"]), 1200)

            code_list, out_list = _run_driver_cli(
                "agents_list",
                {"db_path": db_path, "search": "双档"},
            )
            self.assertEqual(code_list, 0, out_list)
            self.assertTrue(out_list.get("ok"))
            self.assertEqual(len(out_list["agents"]), 1)
            self.assertEqual(out_list["agents"][0]["agent_id"], agent_id)
            self.assertTrue(any(g["group_id"] == "default" for g in out_list["groups"]))
            self.assertTrue(len(out_list.get("profiles", [])) >= 1)

            code_get, out_get = _run_driver_cli(
                "agents_get",
                {"db_path": db_path, "agent_id": agent_id},
            )
            self.assertEqual(code_get, 0, out_get)
            self.assertEqual(out_get["agent"]["agent_id"], agent_id)

            code_missing, out_missing = _run_driver_cli(
                "agents_get",
                {"db_path": db_path, "agent_id": "agent_does_not_exist"},
            )
            self.assertFalse(out_missing.get("ok"))
            self.assertEqual(out_missing.get("error"), "agent_not_found")

            code_del, out_del = _run_driver_cli(
                "agents_delete",
                {"db_path": db_path, "agent_id": agent_id},
            )
            self.assertEqual(code_del, 0, out_del)
            self.assertTrue(out_del.get("deleted"))

            code_del2, out_del2 = _run_driver_cli(
                "agents_delete",
                {"db_path": db_path, "agent_id": agent_id},
            )
            self.assertEqual(code_del2, 0, out_del2)
            self.assertFalse(out_del2.get("deleted"))

    def test_profiles_lists_spider_bracket_with_friendly_label(self) -> None:
        """2026-12-31 早验：蜘蛛手支架模板要在拨号页显示友好标签，不是截断的需求长句。"""
        code, out = _run_driver_cli("profiles", {})
        self.assertEqual(code, 0, out)
        self.assertTrue(out.get("ok"))
        by_id = {p["profile_id"]: p for p in out.get("profiles", [])}
        self.assertIn("spider_robot_bracket", by_id)
        self.assertEqual(
            by_id["spider_robot_bracket"]["label"],
            "蜘蛛手支架 · 勃肯特 D-1200 来图定制询价",
        )

    def test_save_and_publish_enforce_opening_template_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "agents_publish_gate.db")

            # Create draft agent with empty opening_template via agents_save
            code_save, out_save = _run_driver_cli(
                "agents_save",
                {
                    "db_path": db_path,
                    "agent": {
                        "name": "空开场白草稿",
                        "direction": "outbound",
                        "status": "draft",
                        "opening_template": "",
                    },
                },
            )
            self.assertEqual(code_save, 0, out_save)
            agent_id = out_save["agent"]["agent_id"]

            # Direct agents_save with status=published and empty opening_template must be rejected
            code_bypass, out_bypass = _run_driver_cli(
                "agents_save",
                {
                    "db_path": db_path,
                    "agent": {
                        "agent_id": agent_id,
                        "name": "空开场白草稿",
                        "direction": "outbound",
                        "status": "published",
                        "opening_template": "   ",
                    },
                },
            )
            self.assertNotEqual(code_bypass, 0)
            self.assertFalse(out_bypass.get("ok"))
            self.assertIn("opening_template_required", str(out_bypass.get("error", "")))

            # agents_publish with empty opening_template must return opening_template_required
            code_pub_fail, out_pub_fail = _run_driver_cli(
                "agents_publish",
                {"db_path": db_path, "agent_id": agent_id},
            )
            self.assertFalse(out_pub_fail.get("ok"))
            self.assertEqual(out_pub_fail.get("error"), "opening_template_required")

            # Update opening_template, then publish succeeds
            code_upd, out_upd = _run_driver_cli(
                "agents_save",
                {
                    "db_path": db_path,
                    "agent": {
                        "agent_id": agent_id,
                        "name": "已补开场白",
                        "direction": "outbound",
                        "status": "draft",
                        "opening_template": "您好，我是采购专员，请问方便报价吗？",
                    },
                },
            )
            self.assertEqual(code_upd, 0, out_upd)
            self.assertEqual(out_upd["agent"]["name"], "已补开场白")

            code_pub_ok, out_pub_ok = _run_driver_cli(
                "agents_publish",
                {"db_path": db_path, "agent_id": agent_id},
            )
            self.assertEqual(code_pub_ok, 0, out_pub_ok)
            self.assertTrue(out_pub_ok.get("ok"))
            self.assertEqual(out_pub_ok["agent"]["status"], "published")

    def test_from_request_and_agent_groups_save(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "agents_groups.db")

            code_grp, out_grp = _run_driver_cli(
                "agent_groups_save",
                {
                    "db_path": db_path,
                    "group_id": "grp_rental",
                    "name": "算力租赁组",
                    "description": "GPU工作站外呼",
                    "sort_order": 10,
                },
            )
            self.assertEqual(code_grp, 0, out_grp)
            self.assertTrue(out_grp.get("ok"))
            self.assertEqual(out_grp["group"]["group_id"], "grp_rental")
            self.assertEqual(out_grp["group"]["name"], "算力租赁组")

            code_grps, out_grps = _run_driver_cli(
                "agent_groups_list",
                {"db_path": db_path},
            )
            self.assertEqual(code_grps, 0, out_grps)
            group_ids = [g["group_id"] for g in out_grps["groups"]]
            self.assertIn("default", group_ids)
            self.assertIn("grp_rental", group_ids)

            code_req, out_req = _run_driver_cli(
                "agents_save",
                {
                    "db_path": db_path,
                    "request": "深圳需要租赁两台4090工作站，配128G内存，问半年租和一年租报价",
                    "name": "一句话工作站询价",
                    "direction": "outbound",
                    "group_id": "grp_rental",
                    "mode": "offline",
                },
            )
            self.assertEqual(code_req, 0, out_req)
            self.assertTrue(out_req.get("ok"))
            agent = out_req["agent"]
            self.assertEqual(agent["group_id"], "grp_rental")
            self.assertEqual(agent["name"], "一句话工作站询价")
            self.assertEqual(agent["status"], "draft")
            self.assertTrue(agent["opening_template"].strip())

    def test_agents_save_reports_intake_source_and_used_llm(self) -> None:
        """收口优化：agents_save 返回体必须携带 intake_source / used_llm 可观测字段。

        工作站文本命中已知档案 → "profile"；档案未命中的离线兜底 → "offline_fallback"。
        既有字段一律不受影响。
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "agents_bridge_obs.db")

            code_hit, out_hit = _run_driver_cli(
                "agents_save",
                {
                    "db_path": db_path,
                    "request": "深圳需要租赁两台4090工作站，配128G内存，问半年租和一年租报价",
                    "name": "档案命中观测",
                    "direction": "outbound",
                    "mode": "offline",
                },
            )
            self.assertEqual(code_hit, 0, out_hit)
            self.assertTrue(out_hit.get("ok"))
            agent_hit = out_hit["agent"]
            self.assertEqual(agent_hit.get("intake_source"), "profile")
            self.assertIs(agent_hit.get("used_llm"), False)
            # 既有字段不受影响
            self.assertTrue(agent_hit.get("opening_template"))

            code_fb, out_fb = _run_driver_cli(
                "agents_save",
                {
                    "db_path": db_path,
                    "request": "帮我问注塑机配件厂家，没联系人姓氏，问螺杆报价和质保期",
                    "name": "离线兜底观测",
                    "direction": "outbound",
                    "mode": "offline",
                },
            )
            self.assertEqual(code_fb, 0, out_fb)
            self.assertTrue(out_fb.get("ok"))
            agent_fb = out_fb["agent"]
            self.assertEqual(agent_fb.get("intake_source"), "offline_fallback")
            self.assertIs(agent_fb.get("used_llm"), False)
            self.assertTrue(agent_fb.get("opening_template"))


if __name__ == "__main__":
    unittest.main()
