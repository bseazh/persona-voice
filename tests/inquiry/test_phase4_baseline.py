"""Phase 4 前置：事件账簿与通话结果的现有保证。

Phase 4 要给事件补轮次编号、改录音命名、不再清空逐字稿。这些改动都会经过
``VoiceJournal.emit`` 与 ``LiveKitGoalAdapter.aclose``，先把两条现有保证钉住：

1. ``emit`` 是耐久写入：一条事件一个文件、原子替换、再入队回传；单条事件只发一次。
2. ``aclose`` 只发一条 ``v2_call_result``（重复调用也只发一次），且里面带完整通话结果。

只通过公开方法验证行为，不切源码、不依赖数据库与网络。
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT / "services" / "agent", ROOT):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from services.agent import consultation_voice as cv  # noqa: E402
from services.inquiry.channels.livekit_adapter import LiveKitGoalAdapter  # noqa: E402
from services.inquiry.main_agent import compile_call_tasks  # noqa: E402
from services.inquiry.main_agent.intake import parse_requirement  # noqa: E402


class VoiceJournalDurabilityTests(unittest.TestCase):
    def test_emit_writes_one_atomic_record_and_enqueues_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            async def _run() -> tuple[dict, list[str], int]:
                with patch.object(cv, "ROOT", Path(tmp)):
                    journal = cv.VoiceJournal("room-baseline")
                    try:
                        journal.emit("turn_policy_decision", {"turn_id": 3, "action": "llm"})
                        files = sorted(p.name for p in journal.directory.iterdir())
                        self.assertEqual(len(files), 1, "一条事件只能产生一个文件")
                        self.assertFalse(files[0].endswith(".pending"), "不得残留半成品文件")
                        record = json.loads((journal.directory / files[0]).read_text("utf-8"))
                        return record, files, journal.queue.qsize()
                    finally:
                        await journal.http.close()

            record, files, queued = asyncio.run(_run())

        self.assertEqual(files[0], record["event_id"] + ".json")
        self.assertEqual(set(record), {"room", "action", "payload", "event_id"})
        self.assertEqual(record["room"], "room-baseline")
        self.assertEqual(record["action"], "turn_policy_decision")
        self.assertEqual(record["payload"], {"turn_id": 3, "action": "llm"})
        self.assertEqual(len(record["event_id"]), 36)
        self.assertEqual(queued, 1, "写入后必须进入回传队列")

    def test_emit_defaults_payload_to_empty_object(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            async def _run() -> dict:
                with patch.object(cv, "ROOT", Path(tmp)):
                    journal = cv.VoiceJournal("room-baseline")
                    try:
                        journal.emit("closed")
                        path = next(journal.directory.glob("*.json"))
                        return json.loads(path.read_text("utf-8"))
                    finally:
                        await journal.http.close()

            record = asyncio.run(_run())

        self.assertEqual(record["payload"], {})


class CallResultEmittedOnceTests(unittest.TestCase):
    def test_aclose_emits_single_call_result_even_when_called_twice(self) -> None:
        call_task = compile_call_tasks(
            parse_requirement("深圳4070工作站租赁，半年，最好有现货").spec
        )[0]
        audits: list[tuple[str, dict]] = []

        async def _run() -> None:
            adapter = LiveKitGoalAdapter(
                call_task,
                channel="l3_sip_phone",
                debounce_seconds=0.0,
                audit=lambda name, payload: audits.append((name, payload)),
            )
            adapter.note_assistant("您好，想了解工作站租赁。")
            adapter.on_user_transcript("4070有现货，半年1000一个月含税。")
            await adapter.aclose()
            await adapter.aclose()

        asyncio.run(_run())

        results = [payload for name, payload in audits if name == "v2_call_result"]
        self.assertEqual(len(results), 1, "通话结果只能落盘一次")
        call_result = results[0]["call_result"]
        self.assertEqual(call_result["channel"], "l3_sip_phone")
        self.assertIn("hangup_reason", call_result)
        self.assertIn("offers", call_result)


if __name__ == "__main__":
    unittest.main()
