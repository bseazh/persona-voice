"""CCGPT 3.0 voice pipeline P0 tests: parallel opening ASR assistant intercept (F_assistant)."""
from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "services" / "agent") not in sys.path:
    sys.path.insert(0, str(ROOT / "services" / "agent"))

from consultation_voice import ConsultationAssistant, VoiceController  # noqa: E402
from services.conversation.call_state import CallState  # noqa: E402
from services.task.schemas import HangupReason  # noqa: E402


def _make_controller(*, with_clear_turn: bool = True, with_orchestrator: bool = True):
    events: list[tuple[str, dict | None]] = []
    say_mock = MagicMock(side_effect=AssertionError("assistant intercept must not speak farewell"))
    shutdown_mock = MagicMock()
    session_kwargs = {
        "input": SimpleNamespace(set_audio_enabled=lambda _: None),
        "say": say_mock,
        "shutdown": shutdown_mock,
    }
    clear_turn_mock = MagicMock()
    if with_clear_turn:
        session_kwargs["clear_user_turn"] = clear_turn_mock
    session = SimpleNamespace(**session_kwargs)

    journal = SimpleNamespace(
        emit=lambda kind, payload=None: events.append((kind, payload)),
        flush=AsyncMock(),
    )
    delete_room = AsyncMock()
    ctx = SimpleNamespace(
        room=SimpleNamespace(name="consult-ccgpt-test"),
        api=SimpleNamespace(room=SimpleNamespace(delete_room=delete_room)),
    )
    controller = VoiceController(ctx, session, journal)
    assistant = ConsultationAssistant(controller)
    controller.assistant = assistant

    core = None
    if with_orchestrator:
        core = SimpleNamespace(
            ledger=SimpleNamespace(hangup_reason=None),
            call_state=CallState(),
        )
        controller.orchestrator = SimpleNamespace(core=core)

    return SimpleNamespace(
        controller=controller,
        assistant=assistant,
        session=session,
        events=events,
        say_mock=say_mock,
        clear_turn_mock=clear_turn_mock,
        shutdown_mock=shutdown_mock,
        delete_room=delete_room,
        core=core,
    )


class OpeningAsrAssistantInterceptTests(unittest.IsolatedAsyncioTestCase):
    async def test_interim_assistant_announcement_cancels_opening_without_farewell(self):
        env = _make_controller()
        handle = SimpleNamespace(interrupt=MagicMock())
        env.controller.begin_opening_playout(handle)

        matched = env.controller.handle_opening_transcript(
            "您好，智能助理为您代接", is_final=False
        )
        await asyncio.sleep(0)

        self.assertTrue(matched)
        handle.interrupt.assert_called_once_with(force=True)
        env.clear_turn_mock.assert_called_once_with()
        env.say_mock.assert_not_called()
        self.assertFalse(env.controller.opening_in_progress)
        self.assertTrue(env.controller.finishing)
        self.assertTrue(env.controller.ending_requested)
        self.assertTrue(env.controller.closed)
        self.assertEqual(env.core.ledger.hangup_reason, HangupReason.VOICEMAIL)
        self.assertEqual(env.core.call_state.last_disposition, "F_assistant")

        disp_events = [p for kind, p in env.events if kind == "call_disposition"]
        self.assertEqual(len(disp_events), 1)
        self.assertEqual(disp_events[0]["disposition"], "F_assistant")
        self.assertEqual(disp_events[0]["hook"], "on_opening_asr")
        self.assertEqual(disp_events[0]["matched_skill"], "assistant_intercept")
        self.assertFalse(disp_events[0]["is_final"])
        self.assertIn("智能助理", disp_events[0]["trigger_text"])

        closed_reasons = [p["reason"] for kind, p in env.events if kind == "closed"]
        self.assertEqual(closed_reasons, ["assistant_intercept:F_assistant"])
        env.delete_room.assert_awaited_once()

    async def test_carrier_and_voicemail_phrases_trigger_f_assistant_intercept(self):
        for phrase in ("您拨打的电话暂时无法接通", "请在滴声后留言"):
            with self.subTest(phrase=phrase):
                env = _make_controller()
                handle = SimpleNamespace(interrupt=MagicMock())
                env.controller.begin_opening_playout(handle)

                matched = env.controller.handle_opening_transcript(phrase, is_final=False)
                await asyncio.sleep(0)

                self.assertTrue(matched)
                handle.interrupt.assert_called_once_with(force=True)
                env.say_mock.assert_not_called()
                self.assertEqual(env.core.ledger.hangup_reason, HangupReason.VOICEMAIL)
                self.assertEqual(
                    [p["reason"] for kind, p in env.events if kind == "closed"],
                    ["assistant_intercept:F_assistant"],
                )

    async def test_human_greeting_during_opening_does_not_interrupt_or_close(self):
        env = _make_controller()
        handle = SimpleNamespace(interrupt=MagicMock())
        env.controller.begin_opening_playout(handle)

        for is_final in (False, True):
            matched = env.controller.handle_opening_transcript(
                "喂，你好，请问哪位？", is_final=is_final
            )
            self.assertFalse(matched)
        await asyncio.sleep(0)

        handle.interrupt.assert_not_called()
        env.clear_turn_mock.assert_not_called()
        env.say_mock.assert_not_called()
        self.assertTrue(env.controller.opening_in_progress)
        self.assertFalse(env.controller.finishing)
        self.assertFalse(env.controller.closed)
        self.assertEqual([k for k, _ in env.events if k == "call_disposition"], [])
        self.assertEqual([k for k, _ in env.events if k == "closed"], [])

    async def test_after_end_opening_playout_assistant_text_returns_false(self):
        env = _make_controller()
        handle = SimpleNamespace(interrupt=MagicMock())
        env.controller.begin_opening_playout(handle)
        env.controller.end_opening_playout()

        matched = env.controller.handle_opening_transcript(
            "您好，智能助理为您代接", is_final=True
        )
        await asyncio.sleep(0)

        self.assertFalse(matched)
        handle.interrupt.assert_not_called()
        self.assertFalse(env.controller.closed)
        self.assertEqual([k for k, _ in env.events if k == "call_disposition"], [])

    async def test_skill_override_disabling_assistant_intercept_skips_hangup(self):
        env = _make_controller()
        env.assistant.turn_policy.set_skill_overrides(
            {"assistant_intercept": {"enabled": False}}
        )
        handle = SimpleNamespace(interrupt=MagicMock())
        env.controller.begin_opening_playout(handle)

        matched = env.controller.handle_opening_transcript(
            "您好，智能助理为您代接", is_final=True
        )
        await asyncio.sleep(0)

        self.assertFalse(matched)
        handle.interrupt.assert_not_called()
        self.assertFalse(env.controller.closed)

    async def test_minimal_fake_session_and_handle_without_optional_methods(self):
        env = _make_controller(with_clear_turn=False, with_orchestrator=False)
        minimal_handle = SimpleNamespace()
        env.controller.begin_opening_playout(minimal_handle)

        matched = env.controller.handle_opening_transcript(
            "您好，机主正在忙，小助理为您代接", is_final=False
        )
        await asyncio.sleep(0)

        self.assertTrue(matched)
        self.assertTrue(env.controller.closed)
        self.assertEqual(
            [p["reason"] for kind, p in env.events if kind == "closed"],
            ["assistant_intercept:F_assistant"],
        )


class BargeInGuardAndBackchannelTests(unittest.IsolatedAsyncioTestCase):
    async def test_backchannel_after_2s_guard_blocks_and_clears_turn(self):
        for phrase in ("嗯嗯", "好的", "对对"):
            with self.subTest(phrase=phrase):
                env = _make_controller()
                env.assistant.note_ai_speech_started(now=10.0)

                blocked, reason = env.assistant.should_block_barge_in(
                    phrase, now=13.5, is_final=True
                )
                self.assertTrue(blocked)
                self.assertEqual(reason, "backchannel_filter")

                handled = env.controller.handle_barge_in_transcript(
                    phrase, is_final=True, now=13.5
                )
                self.assertTrue(handled)
                env.clear_turn_mock.assert_called_once_with()

                decisions = [
                    p for kind, p in env.events if kind == "turn_policy_decision"
                ]
                self.assertEqual(len(decisions), 1)
                self.assertEqual(decisions[0]["action"], "block_interruption")
                self.assertEqual(decisions[0]["reason"], "backchannel_filter")

    async def test_substantive_2char_and_question_replies_are_never_blocked(self):
        env = _make_controller()
        env.assistant.note_ai_speech_started(now=10.0)

        for phrase in ("没有", "不做", "4070多少钱", "哪位", "多少"):
            with self.subTest(phrase=phrase):
                blocked, reason = env.assistant.should_block_barge_in(
                    phrase, now=13.5, is_final=True
                )
                self.assertFalse(blocked)
                self.assertIsNone(reason)

                handled = env.controller.handle_barge_in_transcript(
                    phrase, is_final=True, now=13.5
                )
                self.assertFalse(handled)

        env.clear_turn_mock.assert_not_called()

    async def test_2s_start_guard_blocks_short_fragments_but_bypasses_hostile_and_questions(self):
        env = _make_controller()
        env.assistant.note_ai_speech_started(now=10.0)

        for short_frag in ("嗯好嘞", "啊是的"):
            with self.subTest(short_frag=short_frag):
                blocked, reason = env.assistant.should_block_barge_in(
                    short_frag, now=10.8, is_final=True
                )
                self.assertTrue(blocked)
                self.assertEqual(reason, "barge_in_start_guard_2s")

        # High-priority bypass: hostile speech must never be blocked during 2s guard
        blocked, reason = env.assistant.should_block_barge_in(
            "傻逼滚", now=10.5, is_final=True
        )
        self.assertFalse(blocked)
        self.assertIsNone(reason)

        # Explicit negation/question must never be blocked during 2s guard
        for phrase in ("没有", "不做", "哪位", "打错了"):
            with self.subTest(phrase=phrase):
                blocked, reason = env.assistant.should_block_barge_in(
                    phrase, now=10.5, is_final=True
                )
                self.assertFalse(blocked)
                self.assertIsNone(reason)

    async def test_not_blocked_when_ai_not_speaking_or_guard_overridden(self):
        env = _make_controller()
        env.assistant.note_ai_speech_started(now=10.0)
        env.assistant.note_ai_speech_ended()

        blocked, reason = env.assistant.should_block_barge_in("嗯嗯", now=10.5, is_final=True)
        self.assertFalse(blocked)
        self.assertIsNone(reason)

        # Custom skill_overrides barge_in.guard_s = 0.5
        env.assistant.turn_policy.set_skill_overrides({"barge_in": {"guard_s": 0.5}})
        env.assistant.note_ai_speech_started(now=10.0)
        blocked, reason = env.assistant.should_block_barge_in("嗯好嘞", now=10.8, is_final=True)
        self.assertFalse(blocked)
        self.assertIsNone(reason)


class TimeoutProtectedTurnDetectorTests(unittest.IsolatedAsyncioTestCase):
    async def test_slow_detector_times_out_quickly_and_emits_audit(self):
        import time
        from agent import TimeoutProtectedTurnDetector

        events: list[tuple[str, dict | None]] = []

        class SlowInner:
            model = "fake-eou"
            provider = "local"

            def supports_language(self, language):
                return True

            async def predict_end_of_turn(self, chat_ctx, *, timeout=None):
                await asyncio.sleep(0.5)
                return 0.1

        detector = TimeoutProtectedTurnDetector(
            SlowInner(), timeout_s=0.05, audit=lambda k, p=None: events.append((k, p))
        )
        t0 = time.monotonic()
        prob = await detector.predict_end_of_turn(SimpleNamespace(items=[]))
        elapsed = time.monotonic() - t0

        self.assertEqual(prob, 1.0)
        self.assertLess(elapsed, 0.15)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0][0], "vad_timeout_skipped")
        self.assertEqual(events[0][1]["stage"], "turn_detector")

    async def test_fast_detector_passes_through_without_warning(self):
        from agent import TimeoutProtectedTurnDetector

        events: list[tuple[str, dict | None]] = []

        class FastInner:
            async def predict_end_of_turn(self, chat_ctx, *, timeout=None):
                return 0.42

        detector = TimeoutProtectedTurnDetector(
            FastInner(), timeout_s=0.25, audit=lambda k, p=None: events.append((k, p))
        )
        prob = await detector.predict_end_of_turn(SimpleNamespace(items=[]))
        self.assertAlmostEqual(prob, 0.42)
        self.assertEqual(events, [])

    async def test_observe_vad_inference_latency_flags_over_threshold(self):
        from agent import observe_vad_inference_latency

        events: list[tuple[str, dict | None]] = []

        class VADMetrics:
            def __init__(self, total, count):
                self.inference_duration_total = total
                self.inference_count = count

        slow_flagged = observe_vad_inference_latency(
            VADMetrics(0.6, 2),
            timeout_s=0.25,
            audit=lambda k, p=None: events.append((k, p)),
        )
        self.assertTrue(slow_flagged)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0][0], "vad_timeout_skipped")
        self.assertEqual(events[0][1]["stage"], "vad_metrics")

        fast_flagged = observe_vad_inference_latency(
            VADMetrics(0.05, 5),
            timeout_s=0.25,
            audit=lambda k, p=None: events.append((k, p)),
        )
        self.assertFalse(fast_flagged)
        self.assertEqual(len(events), 1)


if __name__ == "__main__":
    unittest.main()
