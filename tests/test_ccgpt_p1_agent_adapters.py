"""CCGPT P1：Agent 层多引擎 Adapter 与语音交互增强测试。"""
from __future__ import annotations

import asyncio
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT_DIR = str(Path(__file__).resolve().parents[1])
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
AGENT_DIR = str(Path(__file__).resolve().parents[1] / "services" / "agent")
if AGENT_DIR not in sys.path:
    sys.path.insert(0, AGENT_DIR)

from qwen_streaming_stt import AsrAdapterInfo, create_asr_adapter  # noqa: E402
from services.conversation.call_state import CallSettings, CallState  # noqa: E402


class AsrAdapterTests(unittest.TestCase):
    def test_create_asr_adapter_tencent_8k_falls_back_gracefully_without_key(self) -> None:
        info = create_asr_adapter("tencent_8k", env={})
        self.assertIsInstance(info, AsrAdapterInfo)
        self.assertEqual(info.requested_provider, "tencent_8k")
        self.assertEqual(info.effective_provider, "mock")
        self.assertTrue(info.fallback_used)
        self.assertEqual(info.fallback_reason, "missing_credentials")
        self.assertEqual(info.sample_rate, 8000)

        configured = create_asr_adapter(
            "tencent_8k",
            env={
                "TENCENTCLOUD_SECRET_ID": "ak-test",
                "TENCENTCLOUD_SECRET_KEY": "sk-test",
            },
        )
        self.assertEqual(configured.effective_provider, "tencent_8k")
        self.assertEqual(configured.sample_rate, 8000)
        self.assertFalse(configured.fallback_used)
        self.assertIsNone(configured.fallback_reason)

    def test_create_asr_adapter_preserves_hotwords_and_records_latency_ms(self) -> None:
        hotwords = ["RTX 4070", "rtx 4070", "联想", " ", "的", "RTX 4090"]
        info = create_asr_adapter("mock", hotwords=hotwords, env={})
        self.assertEqual(info.effective_provider, "mock")
        self.assertFalse(info.fallback_used)
        self.assertEqual(info.hotwords, ("RTX 4070", "联想", "RTX 4090"))
        self.assertIsNone(info.last_latency_ms)

        recorded = info.record_latency_ms(142.5)
        self.assertEqual(recorded, 142.5)
        self.assertEqual(info.last_latency_ms, 142.5)

        # Negative and non-finite inputs are ignored and do not overwrite last valid latency.
        self.assertIsNone(info.record_latency_ms(-10.0))
        self.assertIsNone(info.record_latency_ms(math.nan))
        self.assertIsNone(info.record_latency_ms(math.inf))
        self.assertEqual(info.last_latency_ms, 142.5)

    def test_create_asr_adapter_qwen_funasr_and_unknown_provider(self) -> None:
        qwen_missing = create_asr_adapter("QWEN", env={})
        self.assertEqual(qwen_missing.effective_provider, "mock")
        self.assertTrue(qwen_missing.fallback_used)
        self.assertEqual(qwen_missing.fallback_reason, "missing_credentials")
        self.assertEqual(qwen_missing.sample_rate, 16000)

        qwen_ok = create_asr_adapter("qwen", env={"DASHSCOPE_API_KEY": "dash-key"})
        self.assertEqual(qwen_ok.effective_provider, "qwen")
        self.assertFalse(qwen_ok.fallback_used)
        self.assertEqual(qwen_ok.sample_rate, 16000)

        funasr_missing = create_asr_adapter("funasr", env={})
        self.assertEqual(funasr_missing.effective_provider, "mock")
        self.assertTrue(funasr_missing.fallback_used)
        self.assertEqual(funasr_missing.fallback_reason, "missing_endpoint")

        funasr_ok = create_asr_adapter("funasr", env={"FUNASR_ENDPOINT": "ws://127.0.0.1:10095"})
        self.assertEqual(funasr_ok.effective_provider, "funasr")
        self.assertFalse(funasr_ok.fallback_used)

        unknown = create_asr_adapter("nonexistent_asr", env={})
        self.assertEqual(unknown.effective_provider, "mock")
        self.assertTrue(unknown.fallback_used)
        self.assertEqual(unknown.fallback_reason, "unsupported_provider")


class LoadingVoiceAndBackchannelTests(unittest.TestCase):
    def test_loading_voice_skipped_when_tool_finishes_fast(self) -> None:
        from consultation_voice import run_with_loading_voice

        speak_calls: list[str] = []

        async def fast_tool() -> str:
            await asyncio.sleep(0.05)
            return "fast-result"

        async def run() -> str:
            return await run_with_loading_voice(
                fast_tool(),
                delay_s=0.6,
                speak_fn=speak_calls.append,
            )

        result = asyncio.run(run())
        self.assertEqual(result, "fast-result")
        self.assertEqual(speak_calls, [])

    def test_loading_voice_fires_once_when_tool_is_slow(self) -> None:
        from consultation_voice import run_with_loading_voice

        speak_calls: list[str] = []

        async def slow_tool() -> dict[str, str]:
            await asyncio.sleep(0.3)
            return {"status": "ok"}

        async def speak_async(phrase: str) -> None:
            speak_calls.append(phrase)

        async def run() -> dict[str, str]:
            return await run_with_loading_voice(
                slow_tool(),
                delay_s=0.05,
                speak_fn=speak_async,
                phrase="稍等我查一下哈",
            )

        result = asyncio.run(run())
        self.assertEqual(result, {"status": "ok"})
        self.assertEqual(speak_calls, ["稍等我查一下哈"])

    def test_loading_voice_propagates_exception_without_leaking_task(self) -> None:
        from consultation_voice import run_with_loading_voice

        speak_calls: list[str] = []

        async def failing_tool() -> str:
            await asyncio.sleep(0.02)
            raise RuntimeError("kb_timeout")

        async def run() -> str:
            return await run_with_loading_voice(
                failing_tool(),
                delay_s=0.5,
                speak_fn=speak_calls.append,
            )

        with self.assertRaisesRegex(RuntimeError, "kb_timeout"):
            asyncio.run(run())
        self.assertEqual(speak_calls, [])

    def test_backchannel_waits_6s_caps_at_8_and_never_repeats_adjacent(self) -> None:
        from consultation_voice import BackchannelController

        ctrl = BackchannelController(max_per_call=8, min_user_speaking_s=6.0, min_interval_s=5.0)
        # Speaking duration under 6.0s never emits.
        self.assertIsNone(ctrl.maybe_emit(5.9, now=10.0))
        self.assertEqual(ctrl.emitted_count, 0)

        emitted: list[str] = []
        now = 20.0
        for _ in range(12):
            phrase = ctrl.maybe_emit(6.5, now=now)
            if phrase is not None:
                self.assertLessEqual(len(phrase), 6)
                if emitted:
                    self.assertNotEqual(phrase, emitted[-1])
                emitted.append(phrase)
            now += 6.0

        self.assertEqual(len(emitted), 8)
        self.assertEqual(ctrl.emitted_count, 8)

        # Interval guard: emitting too soon returns None even if speaking >= 6s.
        interval_ctrl = BackchannelController(max_per_call=8, min_user_speaking_s=6.0, min_interval_s=5.0)
        self.assertIsNotNone(interval_ctrl.maybe_emit(6.0, now=100.0))
        self.assertIsNone(interval_ctrl.maybe_emit(6.0, now=104.9))
        self.assertIsNotNone(interval_ctrl.maybe_emit(6.0, now=105.0))

    def test_consultation_assistant_backchannel_defaults_off(self) -> None:
        from consultation_voice import BackchannelController, ConsultationAssistant

        assistant = ConsultationAssistant(controller=SimpleNamespace())
        self.assertIsInstance(assistant.backchannel, BackchannelController)

        # Default off when no orchestrator / call_state is attached.
        self.assertIsNone(assistant.maybe_emit_backchannel(7.0, now=10.0))
        self.assertEqual(assistant.backchannel.emitted_count, 0)

        # Default off with CallState(settings=CallSettings()) (VOICE_BACKCHANNEL_ENABLED=0).
        default_state = CallState(settings=CallSettings())
        assistant.orchestrator = SimpleNamespace(core=SimpleNamespace(call_state=default_state))
        self.assertFalse(default_state.settings.backchannel_enabled)
        self.assertIsNone(assistant.maybe_emit_backchannel(7.0, now=10.0))
        self.assertEqual(default_state.backchannel_count, 0)

        # Enabled state emits phrase and increments call_state.backchannel_count.
        enabled_state = CallState(settings=CallSettings(backchannel_enabled=True))
        assistant.orchestrator = SimpleNamespace(core=SimpleNamespace(call_state=enabled_state))
        phrase = assistant.maybe_emit_backchannel(7.0, now=10.0)
        self.assertIsNotNone(phrase)
        self.assertLessEqual(len(phrase or ""), 6)
        self.assertEqual(enabled_state.backchannel_count, 1)


class TtsOptionsAndCostTests(unittest.TestCase):
    def test_tts_options_default_off_and_dynamic_tags_report_150ms(self) -> None:
        from minimax_tts import TtsOptions

        default_opts = TtsOptions()
        self.assertFalse(default_opts.numeric_normalization)
        self.assertFalse(default_opts.dynamic_sound_tags)
        self.assertEqual(default_opts.estimated_extra_latency_ms, 0)

        norm_only = TtsOptions(numeric_normalization=True)
        self.assertTrue(norm_only.numeric_normalization)
        self.assertFalse(norm_only.dynamic_sound_tags)
        self.assertEqual(norm_only.estimated_extra_latency_ms, 0)

        tags_on = TtsOptions(dynamic_sound_tags=True)
        self.assertTrue(tags_on.dynamic_sound_tags)
        self.assertEqual(tags_on.estimated_extra_latency_ms, 150)

    def test_estimate_tts_cost_cny_handles_zero_and_negative_safely(self) -> None:
        from minimax_tts import estimate_tts_cost_cny

        self.assertEqual(estimate_tts_cost_cny(0), 0.0)
        self.assertEqual(estimate_tts_cost_cny(-250), 0.0)
        self.assertEqual(estimate_tts_cost_cny(1000, unit_price_per_1k_chars=0.0), 0.0)
        self.assertEqual(estimate_tts_cost_cny(1000, unit_price_per_1k_chars=-0.03), 0.0)
        self.assertEqual(estimate_tts_cost_cny(1000, unit_price_per_1k_chars=math.nan), 0.0)
        self.assertEqual(estimate_tts_cost_cny(1000, unit_price_per_1k_chars=math.inf), 0.0)
        self.assertEqual(estimate_tts_cost_cny(True), 0.0)  # type: ignore[arg-type]
        self.assertEqual(estimate_tts_cost_cny(1000), 0.03)
        self.assertEqual(estimate_tts_cost_cny(500, unit_price_per_1k_chars=0.04), 0.02)


if __name__ == "__main__":
    unittest.main()
