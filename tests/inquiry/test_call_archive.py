"""Phase 4：通话编号贯穿、超大内容落文件、挂断归档与拨号计划生成。

对应 docs/refactor-plan.md 的 4.1–4.4：

1. 事件顶层带轮次编号，超大 payload / 超长正文落文件后只留引用；
2. 录音文件名是 `<通话编号>.wav`，挂断时写一条归档事件；
3. 拨号计划由白名单脚本生成，所有白名单号码都录音；
4. 归档只写一次（多条挂断路径不会重复归档）。

只通过公开接口验证，不切源码、不联网、不写仓库目录。
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT, ROOT / "services" / "agent"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from services.agent import consultation_voice as cv  # noqa: E402
from services.conversation import archive  # noqa: E402


def _load_render_script():
    path = ROOT / "scripts" / "render-asterisk-allowlist.py"
    spec = importlib.util.spec_from_file_location("render_asterisk_allowlist", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


render_allowlist = _load_render_script()


class FakeJournal:
    def __init__(self, consultation_id: str | None = "11111111-1111-1111-1111-111111111111") -> None:
        self.consultation_id = consultation_id
        self.events: list[tuple[str, dict]] = []

    def emit(self, action, payload=None):  # noqa: ANN001
        self.events.append((action, payload or {}))

    def count(self, action: str) -> int:
        return sum(1 for name, _ in self.events if name == action)


class SpillTests(unittest.TestCase):
    def test_oversized_only_above_the_limit(self) -> None:
        self.assertFalse(archive.oversized({"text": "x" * 100}))
        self.assertTrue(archive.oversized({"text": "x" * (archive.SPILL_LIMIT + 1)}))

    def test_spill_payload_writes_file_and_returns_reference(self) -> None:
        payload = {"call_result": {"transcript": [{"text": "话" * 20000}]}}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"INQUIRY_EVENT_SPILL_DIR": tmp}
        ):
            ref = archive.spill_payload("22222222-2222-2222-2222-222222222222", payload)
            stored = (Path(tmp) / ref["ref"]).read_text("utf-8")

        self.assertTrue(ref["spilled"])
        self.assertEqual(ref["ref"], "22222222-2222-2222-2222-222222222222.json")
        self.assertEqual(json.loads(stored), payload)
        self.assertGreater(ref["bytes"], archive.SPILL_LIMIT)

    def test_spill_text_uses_its_own_file_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"INQUIRY_EVENT_SPILL_DIR": tmp}
        ):
            ref = archive.spill_text("33333333-3333-3333-3333-333333333333", "逐字稿正文")
            self.assertEqual(ref, "33333333-3333-3333-3333-333333333333-text.txt")
            self.assertEqual((Path(tmp) / ref).read_text("utf-8"), "逐字稿正文")


class RecordingTests(unittest.TestCase):
    def test_recording_file_is_named_after_the_call(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ASTERISK_MONITOR_DIR", None)
            info = archive.recording_of("44444444-4444-4444-4444-444444444444")

        self.assertEqual(info["file"], "44444444-4444-4444-4444-444444444444.wav")
        self.assertEqual(
            info["path"],
            "/var/spool/asterisk/monitor/44444444-4444-4444-4444-444444444444.wav",
        )

    def test_recording_dir_can_be_overridden_and_missing_call_has_none(self) -> None:
        with patch.dict(os.environ, {"ASTERISK_MONITOR_DIR": "/tmp/monitor"}):
            info = archive.recording_of("c0ffee00-0000-0000-0000-000000000000")
        self.assertEqual(info["path"], "/tmp/monitor/c0ffee00-0000-0000-0000-000000000000.wav")
        self.assertIsNone(archive.recording_of(None))


class FinalizeTests(unittest.TestCase):
    def test_finalize_emits_archive_event_with_recording(self) -> None:
        journal = FakeJournal()
        payload = archive.finalize(journal, reason="farewell_played", duration_seconds=95.44)

        self.assertEqual(journal.count("call_archive"), 1)
        self.assertEqual(payload["consultation_id"], journal.consultation_id)
        self.assertEqual(payload["recording"]["file"], journal.consultation_id + ".wav")
        self.assertEqual(payload["reason"], "farewell_played")
        self.assertEqual(payload["duration_seconds"], 95.4)

    def test_finalize_writes_once_per_call(self) -> None:
        journal = FakeJournal()
        archive.finalize(journal, reason="farewell_played")
        self.assertIsNone(archive.finalize(journal, reason="agent_shutdown"))
        self.assertEqual(journal.count("call_archive"), 1, "多条挂断路径只能归档一次")

    def test_finalize_without_call_id_has_no_recording(self) -> None:
        journal = FakeJournal(consultation_id=None)
        payload = archive.finalize(journal, reason="participant_disconnected")
        self.assertIsNone(payload["recording"])
        self.assertEqual(journal.count("call_archive"), 1)


class JournalEventShapeTests(unittest.TestCase):
    def _emit(self, tmp: str, turn_id=None, action="turn_policy_decision", payload=None):
        async def _run() -> dict:
            with patch.object(cv, "ROOT", Path(tmp)):
                journal = cv.VoiceJournal("room-phase4")
                try:
                    journal.consultation_id = "55555555-5555-5555-5555-555555555555"
                    if turn_id is not None:
                        journal.note_turn(turn_id)
                    journal.emit(action, payload)
                    record = json.loads(next(journal.directory.glob("*.json")).read_text("utf-8"))
                    return record
                finally:
                    await journal.http.close()

        return asyncio.run(_run())

    def test_turn_id_is_carried_at_top_level(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            record = self._emit(tmp, turn_id=7, payload={"action": "llm"})
        self.assertEqual(record["turn_id"], 7)
        self.assertEqual(record["payload"], {"action": "llm"})

    def test_oversized_payload_is_spilled_before_sending(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"INQUIRY_EVENT_SPILL_DIR": str(Path(tmp) / "spill")}
        ):
            record = self._emit(
                tmp,
                action="v2_call_result",
                payload={"call_result": {"transcript": [{"text": "话" * 20000}]}},
            )
            ref = record["payload"]["ref"]
            stored = json.loads((Path(tmp) / "spill" / ref).read_text("utf-8"))

        self.assertTrue(record["payload"]["spilled"])
        self.assertLess(len(json.dumps(record["payload"])), 20000, "事件本体必须低于上限")
        self.assertIn("transcript", stored["call_result"])

    def test_overlong_transcript_text_is_spilled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"INQUIRY_EVENT_SPILL_DIR": str(Path(tmp) / "spill")}
        ):
            record = self._emit(
                tmp, action="message", payload={"id": "m1", "role": "user", "text": "字" * 9000}
            )
            text_ref = record["payload"]["text_ref"]
            stored = (Path(tmp) / "spill" / text_ref).read_text("utf-8")

        self.assertEqual(stored, "字" * 9000)
        self.assertEqual(len(record["payload"]["text"]), archive.TEXT_LIMIT)


class DialplanRenderTests(unittest.TestCase):
    def test_allowlist_is_sorted_deduped_and_validated(self) -> None:
        numbers = render_allowlist.parse_allowlist("19221659824, 13660199577,19221659824")
        self.assertEqual(numbers, ["13660199577", "19221659824"])
        with self.assertRaises(ValueError):
            render_allowlist.parse_allowlist("19221659824;hangup all")
        with self.assertRaises(ValueError):
            render_allowlist.parse_allowlist("  ")

    def test_every_allowlisted_number_records_by_call_id(self) -> None:
        content = render_allowlist.render(
            ["13660199577", "19221659824"],
            profiles={"13660199577": "test-headers"},
            monitor_dir="/var/spool/asterisk/monitor",
        )

        self.assertEqual(
            content.count("Set(CALL_RECORD=${IF("),
            4,
            "两个上下文里每个号码都要设置录音文件名",
        )
        self.assertEqual(content.count("MixMonitor(/var/spool/asterisk/monitor/${CALL_RECORD}.wav)"), 4)
        self.assertIn("b(persona-sim-headers^s^1(${EXTEN}))", content)
        self.assertIn("b(test-headers^s^1)", content)
        self.assertIn("[console-outbound]", content)
        self.assertIn("[sim-ai-outbound]", content)
        self.assertIn("[livekit-ai]", content, "静态上下文不能被脚本丢掉")

    def test_profile_for_number_outside_allowlist_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            render_allowlist.render(["19221659824"], profiles={"13660199577": "test-headers"})


if __name__ == "__main__":
    unittest.main()
