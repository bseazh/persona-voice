"""Phase 0（0.4）现有行为测试：VoiceController.benchmark_config 的字段契约。

这些测试在改动之前锁定 benchmark_config() 的当前输出：
- 通话配置记录已有 tts/turn_profile/transcription/preflight 等一组键；
- env 覆盖（stage / tts_model / tts_voice / VOICE_VAD_SILENCE_MS）的既有语义；
- route 覆盖（pipeline-mimo-all）的既有语义。

0.4 只会往这份配置里「新增」模型/温度/提示词版本/判停打断阈值字段，
不得删除或改变这里锁定的既有键与语义。测试通过公开方法调用验证行为，
不切源码、不读源码断言文字。
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "services" / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from consultation_voice import VoiceController  # noqa: E402

# benchmark_config() 当前必须存在的键（0.4 只能在此之上叠加新键）。
EXISTING_KEYS = {
    "stage",
    "measurement_version",
    "clock",
    "endpoint",
    "template",
    "tts_provider",
    "tts_model",
    "tts_voice",
    "tts_sample_rate",
    "tts_mode",
    "turn_profile",
    "transcription_timeout",
    "preemptive_generation",
    "preemptive_tts",
    "preflight_mode",
    "preflight_stability_ms",
    "preflight_min_chars",
    "preflight_max_candidates",
    "preemptive_max_speech_duration",
    "voice_route",
}


def _controller(route: str = "pipeline") -> VoiceController:
    """构造一个绕过网络会话的 VoiceController，仅设置 benchmark_config 依赖的属性。"""
    ctrl = object.__new__(VoiceController)
    ctrl.voice_route = route
    return ctrl


class BenchmarkConfigExistingBehaviorTests(unittest.TestCase):
    def test_all_existing_keys_present(self) -> None:
        cfg = _controller().benchmark_config()
        self.assertTrue(EXISTING_KEYS.issubset(cfg.keys()), EXISTING_KEYS - set(cfg))

    def test_measurement_version_and_clock(self) -> None:
        cfg = _controller().benchmark_config()
        self.assertEqual(cfg["measurement_version"], 1)
        self.assertEqual(cfg["clock"], "sdk_source_timestamps")

    def test_default_stage_from_turn_profile(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VOICE_BENCHMARK_STAGE", None)
            os.environ.pop("VOICE_TURN_PROFILE", None)
            os.environ.pop("VOICE_VAD_SILENCE_MS", None)
            cfg = _controller().benchmark_config()
        self.assertEqual(cfg["stage"], "baseline")
        self.assertEqual(cfg["turn_profile"]["name"], "baseline")

    def test_stage_env_override(self) -> None:
        with patch.dict(os.environ, {"VOICE_BENCHMARK_STAGE": "custom-stage"}):
            cfg = _controller().benchmark_config()
        self.assertEqual(cfg["stage"], "custom-stage")

    def test_tts_env_overrides(self) -> None:
        with patch.dict(os.environ, {
            "QWEN_TTS_MODEL": "test-tts-model",
            "QWEN_TTS_VOICE": "test-tts-voice",
        }):
            cfg = _controller().benchmark_config()
        self.assertEqual(cfg["tts_model"], "test-tts-model")
        self.assertEqual(cfg["tts_voice"], "test-tts-voice")

    def test_vad_silence_override_changes_turn_profile(self) -> None:
        with patch.dict(os.environ, {"VOICE_VAD_SILENCE_MS": "900"}):
            cfg = _controller().benchmark_config()
        self.assertEqual(cfg["turn_profile"]["name"], "baseline-vad900")
        self.assertAlmostEqual(cfg["turn_profile"]["vad_silence"], 0.9)

    def test_voice_route_reflected(self) -> None:
        self.assertEqual(_controller("pipeline").benchmark_config()["voice_route"], "pipeline")
        self.assertEqual(_controller("pipeline-minimax").benchmark_config()["voice_route"], "pipeline-minimax")

    def test_pipeline_mimo_all_route_overrides(self) -> None:
        cfg = _controller("pipeline-mimo-all").benchmark_config()
        self.assertEqual(cfg["tts_provider"], "Xiaomi/MiMo")
        self.assertEqual(cfg["tts_model"], "mimo-v2.5-tts")
        self.assertEqual(cfg["asr_provider"], "Xiaomi/MiMo")
        self.assertFalse(cfg["preemptive_generation"])

    def test_pipeline_minimax_route_keeps_qwen_provider(self) -> None:
        cfg = _controller("pipeline-minimax").benchmark_config()
        self.assertEqual(cfg["tts_provider"], "DashScope/Qwen")


if __name__ == "__main__":
    unittest.main()
