"""Phase 4 / FR-018：自评与供应商记忆的空接口。

本轮只定义签名与数据结构；调用时必须明确回「尚未实现」，
不能返回空分数或空事实让调用方误以为拿到了真实结果。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.conversation import scoring, supplier_memory  # noqa: E402


class ScoreCallStubTests(unittest.TestCase):
    def test_score_call_without_transcript_returns_missing_transcript(self) -> None:
        result = scoring.score_call("66666666-6666-6666-6666-666666666666")

        self.assertEqual(result.call_id, "66666666-6666-6666-6666-666666666666")
        self.assertEqual(result.status, "missing_transcript")
        self.assertEqual(result.dimensions, {}, "无逐字稿时不得给出任何分数")
        self.assertTrue(result.notes)

    def test_score_call_rejects_empty_transcript_without_fabricating_score(self) -> None:
        result = scoring.score_call("66666666-6666-6666-6666-666666666666", transcript=[], result={})
        self.assertEqual(result.status, "missing_transcript")
        self.assertEqual(result.dimensions, {})
        self.assertTrue(result.notes)


class SupplierMemoryStubTests(unittest.TestCase):
    def test_get_returns_missing_for_unknown_phone(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            memory = supplier_memory.get("13660199577", db_path=Path(tmp) / "mem.db")

        self.assertEqual(memory.phone, "13660199577")
        self.assertEqual(memory.status, "missing")
        self.assertEqual(memory.reason, "no_record")
        self.assertEqual(memory.facts, {})
        self.assertEqual(memory.calls, [])

    def test_get_with_task_id_returns_missing_without_fabricating_facts(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            memory = supplier_memory.get("13660199577", task_id="task_1", db_path=Path(tmp) / "mem.db")
        self.assertEqual(memory.phone, "13660199577")
        self.assertEqual(memory.status, "missing")
        self.assertEqual(memory.facts, {})
        self.assertEqual(memory.calls, [])


if __name__ == "__main__":
    unittest.main()
