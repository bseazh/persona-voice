"""0-token deterministic bridge tests for CCGPT P2 skills & plugins commands.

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


class TestDriverSkillsAndPlugins(unittest.TestCase):
    def test_driver_skills_catalog_returns_22_and_34(self) -> None:
        code, out = _run_driver_cli("skills_catalog", {})
        self.assertEqual(code, 0, out)
        self.assertTrue(out.get("ok"), out)
        catalog = out["catalog"]
        self.assertEqual(catalog["trigger_count"], 22)
        self.assertEqual(catalog["action_count"], 34)
        self.assertEqual(len(catalog["triggers"]), 22)
        self.assertEqual(len(catalog["actions"]), 34)
        self.assertEqual(len(out["default_skills"]), 8)

    def test_driver_skills_save_and_list_roundtrip_isolated_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "skills_test.db")
            code_save, out_save = _run_driver_cli(
                "skills_save",
                {
                    "db_path": db_path,
                    "group": {
                        "group_id": "grp_demo",
                        "name": "演示技能组",
                        "description": "TDD 测试组",
                        "enabled": True,
                    },
                    "item": {
                        "id": "sk_custom_1",
                        "name": "测试自定义技能",
                        "group_id": "grp_demo",
                        "enabled": True,
                        "priority": 50,
                        "match_count": 2,
                        "logic": "AND",
                        "triggers": [
                            {"trigger_type": "keyword_match", "params": {"any": ["含税"]}}
                        ],
                        "steps": [
                            {
                                "action_index": 1,
                                "actions": [
                                    {
                                        "action_type": "inject_attention",
                                        "params": {"text": "对方提到含税，记得确认专票点位。"},
                                    }
                                ],
                            }
                        ],
                    },
                },
            )
            self.assertEqual(code_save, 0, out_save)
            self.assertTrue(out_save.get("ok"), out_save)

            code_list, out_list = _run_driver_cli("skills_list", {"db_path": db_path})
            self.assertEqual(code_list, 0, out_list)
            self.assertTrue(out_list.get("ok"), out_list)
            self.assertEqual(len(out_list["groups"]), 1)
            self.assertEqual(out_list["groups"][0]["group_id"], "grp_demo")
            self.assertEqual(len(out_list["items"]), 1)
            self.assertEqual(out_list["items"][0]["item_id"], "sk_custom_1")

    def test_driver_plugins_test_runs_mock_without_network(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "plugins_test.db")
            plugin_payload = {
                "id": "mcp_erp_stock",
                "kind": "mcp",
                "name": "ERP 库存查询",
                "endpoint": "https://unreachable.invalid/mcp",
                "method": "POST",
                "timeout_s": 2.0,
                "loading_voice": "我帮您查一下库存。",
                "headers": {},
                "input_schema": {"sku": "string"},
                "output_schema": {"stock": "number"},
            }
            code_save, out_save = _run_driver_cli(
                "plugins_save",
                {"db_path": db_path, "plugin": plugin_payload},
            )
            self.assertEqual(code_save, 0, out_save)
            self.assertTrue(out_save.get("ok"), out_save)

            code_list, out_list = _run_driver_cli("plugins_list", {"db_path": db_path})
            self.assertEqual(code_list, 0, out_list)
            self.assertTrue(out_list.get("ok"), out_list)
            self.assertEqual(len(out_list["plugins"]), 1)
            self.assertEqual(out_list["plugins"][0]["id"], "mcp_erp_stock")

            code_test, out_test = _run_driver_cli(
                "plugins_test",
                {"plugin": plugin_payload, "sample_input": {"sku": "RTX-4090"}},
            )
            self.assertEqual(code_test, 0, out_test)
            self.assertTrue(out_test.get("ok"), out_test)
            self.assertTrue(out_test["result"]["mock"])
            self.assertEqual(out_test["result"]["status"], "ok")
            self.assertEqual(out_test["result"]["loading_voice"], "我帮您查一下库存。")
            self.assertLessEqual(out_test["result"]["timeout_s"], 3.0)


if __name__ == "__main__":
    unittest.main()
