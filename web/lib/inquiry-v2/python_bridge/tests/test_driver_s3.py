"""0-token deterministic bridge tests for CCGPT S3 knowledge, intention groups, and prompt templates."""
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


class TestDriverS3(unittest.TestCase):
    def test_kb_lifecycle_and_empty_doc_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "s3_kb.db")
            code_save, out_save = _run_driver_cli(
                "kb_base_save",
                {"db_path": db_path, "name": "工作站FAQ", "description": "常见问答"},
            )
            self.assertEqual(code_save, 0, out_save)
            kb_id = out_save["kb"]["kb_id"]

            code_qa, out_qa = _run_driver_cli(
                "kb_item_add_qa",
                {"db_path": db_path, "kb_id": kb_id, "question": "开什么发票？", "answer": "开13%增值税专票。"},
            )
            self.assertEqual(code_qa, 0, out_qa)

            code_empty, out_empty = _run_driver_cli(
                "kb_item_add_doc",
                {"db_path": db_path, "kb_id": kb_id, "title": "空文档", "content": "   "},
            )
            self.assertNotEqual(code_empty, 0)
            self.assertIn("empty_document", out_empty.get("error", ""))

            code_doc, out_doc = _run_driver_cli(
                "kb_item_add_doc",
                {
                    "db_path": db_path,
                    "kb_id": kb_id,
                    "title": "退租说明",
                    "content": "提前7天通知即可退租。押金在验收后3个工作日原路退回。",
                },
            )
            self.assertEqual(code_doc, 0, out_doc)
            self.assertGreaterEqual(len(out_doc["chunks"]), 1)

            code_search, out_search = _run_driver_cli(
                "kb_search",
                {"db_path": db_path, "query": "发票"},
            )
            self.assertEqual(code_search, 0, out_search)
            self.assertGreaterEqual(len(out_search["results"]), 1)

    def test_intention_groups_protect_default_and_prompt_templates_crud(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "s3_intent.db")
            code_list, out_list = _run_driver_cli("intentions_list", {"db_path": db_path})
            self.assertEqual(code_list, 0, out_list)
            self.assertTrue(any(g["is_default"] for g in out_list["groups"]))

            code_del_def, out_del_def = _run_driver_cli(
                "intentions_delete",
                {"db_path": db_path, "group_id": "default"},
            )
            self.assertNotEqual(code_del_def, 0)
            self.assertIn("cannot_delete_default_group", out_del_def.get("error", ""))

            code_pt, out_pt = _run_driver_cli(
                "prompt_templates_save",
                {"db_path": db_path, "name": "PLC开场模板", "content": "您好，问下西门子替代型号有现货吗？"},
            )
            self.assertEqual(code_pt, 0, out_pt)
            tid = out_pt["template"]["template_id"]

            code_pt_list, out_pt_list = _run_driver_cli("prompt_templates_list", {"db_path": db_path})
            self.assertEqual(code_pt_list, 0, out_pt_list)
            self.assertEqual(len(out_pt_list["templates"]), 1)

            code_pt_del, out_pt_del = _run_driver_cli(
                "prompt_templates_delete",
                {"db_path": db_path, "template_id": tid},
            )
            self.assertEqual(code_pt_del, 0, out_pt_del)
            self.assertTrue(out_pt_del["deleted"])


if __name__ == "__main__":
    unittest.main()
