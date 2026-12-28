"""TDD tests for Task 1: Post-hangup async auto-QA & 5-item payload in LiveKitGoalAdapter.aclose()."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "services" / "agent", ROOT):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from services.agent.room_kind import channel_mode_for_room, is_real_device_room
from services.conversation.livekit_adapter import LiveKitGoalAdapter
from services.ledger.phone_agent import HeuristicRuleExtractor
from services.task.main_agent import compile_call_tasks, parse_requirement


def _make_call_task():
    intake = parse_requirement("深圳4070和4090工作站租赁，半年和一年，最好有现货")
    return compile_call_tasks(intake.spec)[0]


class PostCallQaTests(unittest.TestCase):
    """Post-hangup async QA, timeout/error degradation, idempotency, spillover & channel locks."""

    def test_aclose_runs_qa_once_and_emits_five_item_payload(self) -> None:
        audits: list[tuple[str, dict]] = []
        qa_calls: list[str] = []

        async def _fake_qa(call_id: str, transcript: list[dict], result: dict) -> dict:
            qa_calls.append(call_id)
            return {
                "qa_report": {
                    "call_id": call_id,
                    "grade": "A",
                    "tags": ["同意微信"],
                    "reason_summary": "客户明确同意加微信发报价。",
                },
                "score": {
                    "call_id": call_id,
                    "status": "ok",
                    "total_score": 91.5,
                    "dimensions": {
                        "opening": 95.0,
                        "goal_coverage": 90.0,
                        "spoken_conciseness": 90.0,
                        "interruption_control": 90.0,
                        "hallucination_safety": 92.5,
                    },
                },
            }

        async def _run() -> None:
            adapter = LiveKitGoalAdapter(
                _make_call_task(),
                extractor=HeuristicRuleExtractor(),
                audit=lambda action, payload: audits.append((action, payload)),
                channel="l3_sip_phone",
                debounce_seconds=0.01,
                post_call_qa_fn=_fake_qa,
                post_call_qa_timeout_s=2.0,
            )
            adapter.note_assistant("您好，想了解4070工作站租赁。")
            adapter.on_user_transcript("有现货，可以加微信发您报价。")
            await asyncio.sleep(0.03)
            await adapter.aclose()
            await adapter.aclose()

        asyncio.run(_run())

        self.assertEqual(len(qa_calls), 1, "aclose() called twice must run QA at most once")
        v2_events = [p for action, p in audits if action == "v2_call_result"]
        self.assertEqual(len(v2_events), 1)
        payload = v2_events[0]
        self.assertIn("call_result", payload)
        self.assertEqual(payload["qa_status"], "completed")
        self.assertEqual(payload["qa_report"]["grade"], "A")
        self.assertEqual(payload["score"]["total_score"], 91.5)
        self.assertIsNone(payload["qa_error"])

    def test_default_qa_prevents_ai_self_delusion_grading(self) -> None:
        """Default evaluate_call_qa + score_call must not let AI's '加微信' inflate customer grade."""
        audits: list[tuple[str, dict]] = []

        async def _run() -> None:
            adapter = LiveKitGoalAdapter(
                _make_call_task(),
                extractor=HeuristicRuleExtractor(),
                audit=lambda action, payload: audits.append((action, payload)),
                channel="l3_sip_phone",
                debounce_seconds=0.01,
            )
            adapter.started_at -= 30.0
            adapter.note_assistant("您好，方便加微信发您一份工作站租赁需求吗？")
            adapter.on_user_transcript("不用了，我们不做租赁，谢谢。")
            adapter.note_assistant("好的打扰了，再见。")
            adapter.on_user_transcript("没关系，不需要。")
            await asyncio.sleep(0.03)
            await adapter.aclose()

        asyncio.run(_run())

        payload = next(p for action, p in audits if action == "v2_call_result")
        self.assertEqual(payload["qa_status"], "completed")
        self.assertEqual(payload["qa_report"]["grade"], "C")
        self.assertEqual(payload["score"]["status"], "ok")
        self.assertGreater(payload["score"]["total_score"], 0)

    def test_aclose_degrades_to_pending_retry_on_timeout_without_blocking(self) -> None:
        audits: list[tuple[str, dict]] = []

        async def _slow_qa(call_id: str, transcript: list[dict], result: dict) -> dict:
            await asyncio.sleep(1.0)
            return {"qa_report": {"grade": "A"}, "score": {"total_score": 99.0}}

        async def _run() -> None:
            adapter = LiveKitGoalAdapter(
                _make_call_task(),
                extractor=HeuristicRuleExtractor(),
                audit=lambda action, payload: audits.append((action, payload)),
                channel="l3_sip_phone",
                debounce_seconds=0.01,
                post_call_qa_fn=_slow_qa,
                post_call_qa_timeout_s=0.05,
            )
            adapter.note_assistant("您好，想了解工作站租赁。")
            adapter.on_user_transcript("半年一千含税。")
            await asyncio.sleep(0.03)
            await asyncio.wait_for(adapter.aclose(), timeout=0.5)

        asyncio.run(_run())

        payload = next(p for action, p in audits if action == "v2_call_result")
        self.assertTrue(payload["call_result"]["transcript"], "call_result transcript must be preserved")
        self.assertEqual(payload["qa_status"], "pending_retry")
        self.assertIsNone(payload["qa_report"])
        self.assertIsNone(payload["score"])
        self.assertTrue(payload["qa_error"], "qa_error must be non-empty on timeout")

    def test_aclose_degrades_to_pending_retry_on_exception(self) -> None:
        audits: list[tuple[str, dict]] = []

        def _broken_qa(call_id: str, transcript: list[dict], result: dict) -> dict:
            raise RuntimeError("llm_upstream_503")

        async def _run() -> None:
            adapter = LiveKitGoalAdapter(
                _make_call_task(),
                extractor=HeuristicRuleExtractor(),
                audit=lambda action, payload: audits.append((action, payload)),
                channel="l3_sip_phone",
                debounce_seconds=0.01,
                post_call_qa_fn=_broken_qa,
                post_call_qa_timeout_s=2.0,
            )
            adapter.note_assistant("您好，想了解工作站租赁。")
            adapter.on_user_transcript("半年一千含税。")
            await asyncio.sleep(0.03)
            await adapter.aclose()

        asyncio.run(_run())

        payload = next(p for action, p in audits if action == "v2_call_result")
        self.assertEqual(payload["qa_status"], "pending_retry")
        self.assertIsNone(payload["qa_report"])
        self.assertIsNone(payload["score"])
        self.assertIn("llm_upstream_503", payload["qa_error"])

    def test_oversized_v2_call_result_with_qa_spills_via_voice_journal(self) -> None:
        from services.agent import consultation_voice as cv

        long_filler = "企业实体机租赁配置齐全含税发票维保服务，" * 25

        async def _run() -> tuple[dict, dict]:
            with tempfile.TemporaryDirectory() as tmp, patch.dict(
                os.environ, {"INQUIRY_EVENT_SPILL_DIR": str(Path(tmp) / "spill")}
            ), patch.object(cv, "ROOT", Path(tmp)):
                journal = cv.VoiceJournal("room-qa-spill")
                try:
                    adapter = LiveKitGoalAdapter(
                        _make_call_task(),
                        extractor=HeuristicRuleExtractor(),
                        audit=journal.emit,
                        channel="l3_sip_phone",
                        debounce_seconds=0.01,
                    )
                    adapter.started_at -= 40.0
                    adapter.note_assistant("您好，想了解工作站租赁。")
                    for i in range(45):
                        adapter.on_user_transcript(f"{long_filler}第{i}轮，半年一千含税，可加微信。")
                        await asyncio.sleep(0.0)
                    await asyncio.sleep(0.03)
                    await adapter.aclose()
                    records = [
                        json.loads(p.read_text("utf-8")) for p in journal.directory.glob("*.json")
                    ]
                    record = next(r for r in records if r["action"] == "v2_call_result")
                    stored = json.loads(
                        (Path(tmp) / "spill" / record["payload"]["ref"]).read_text("utf-8")
                    )
                    return record, stored
                finally:
                    await journal.http.close()

        record, stored = asyncio.run(_run())
        self.assertTrue(record["payload"]["spilled"])
        self.assertEqual(stored["qa_status"], "completed")
        self.assertIn("qa_report", stored)
        self.assertIn("score", stored)
        self.assertIn("call_result", stored)

    def test_web_test_room_uses_l2_web_voice_and_not_real_device(self) -> None:
        room = "web-test-abc123"
        self.assertFalse(is_real_device_room(room))
        channel = channel_mode_for_room(room)
        self.assertEqual(channel, "l2_web_voice")

        audits: list[tuple[str, dict]] = []

        async def _run() -> None:
            adapter = LiveKitGoalAdapter(
                _make_call_task(),
                extractor=HeuristicRuleExtractor(),
                audit=lambda action, payload: audits.append((action, payload)),
                channel=channel,
                debounce_seconds=0.01,
            )
            adapter.note_assistant("您好，试麦开场白。")
            adapter.on_user_transcript("喂，听得到，有现货，加微信聊。")
            await asyncio.sleep(0.03)
            await adapter.aclose()

        asyncio.run(_run())
        payload = next(p for action, p in audits if action == "v2_call_result")
        self.assertEqual(payload["call_result"]["channel"], "l2_web_voice")
        self.assertIn(payload["qa_status"], ("completed", "skipped"))

    def test_publish_web_test_transcript_emits_utf8_json_data_packet(self) -> None:
        from services.agent.agent import publish_web_test_transcript

        published: list[tuple[bytes, bool]] = []

        class _LocalParticipant:
            async def publish_data(self, payload: bytes, *, reliable: bool = True) -> None:
                published.append((payload, reliable))

        class _FakeRoom:
            local_participant = _LocalParticipant()

        async def _run() -> None:
            task = publish_web_test_transcript(_FakeRoom(), "customer", "喂你好，工作站怎么租？")
            self.assertIsNotNone(task)
            await task

        asyncio.run(_run())
        self.assertEqual(len(published), 1)
        raw_bytes, reliable = published[0]
        self.assertTrue(reliable)
        self.assertEqual(
            json.loads(raw_bytes.decode("utf-8")),
            {"role": "customer", "text": "喂你好，工作站怎么租？"},
        )


if __name__ == "__main__":
    unittest.main()
