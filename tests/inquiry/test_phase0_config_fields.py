"""Phase 0（0.4）行为测试：benchmark_config 补全通话配置记录。

FR-010 要求通话开始时的配置记录包含：模型、温度、提示词版本、判停与打断阈值。
这些是 0.4 新增字段，在 0.4 之前应失败（字段不存在），确认因预期原因失败后
再改代码。测试通过公开方法调用验证行为。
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

# 0.4 要新增的字段：模型 / 温度 / 提示词版本 / 判停打断阈值。
REQUIRED_NEW_KEYS = {
    "llm_model",
    "llm_temperature",
    "prompt_version",
    "vad_silence",
    "interruption_min_words",
    "false_interruption_timeout_s",
    "transcription_timeout",
}


def _controller(route: str = "pipeline") -> VoiceController:
    ctrl = object.__new__(VoiceController)
    ctrl.voice_route = route
    return ctrl


class BenchmarkConfigTelemetryFieldsTests(unittest.TestCase):
    def test_required_telemetry_keys_present(self) -> None:
        cfg = _controller().benchmark_config()
        self.assertTrue(REQUIRED_NEW_KEYS.issubset(cfg.keys()), REQUIRED_NEW_KEYS - set(cfg))

    def test_model_defaults_to_qwen_plus(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LLM_MODEL", None)
            cfg = _controller().benchmark_config()
        self.assertEqual(cfg["llm_model"], "qwen-plus")

    def test_model_env_override(self) -> None:
        with patch.dict(os.environ, {"LLM_MODEL": "custom-model"}):
            cfg = _controller().benchmark_config()
        self.assertEqual(cfg["llm_model"], "custom-model")

    def test_temperature_default_matches_turn_params(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LLM_TEMPERATURE", None)
            cfg = _controller().benchmark_config()
        self.assertAlmostEqual(cfg["llm_temperature"], 0.7)

    def test_temperature_env_override(self) -> None:
        with patch.dict(os.environ, {"LLM_TEMPERATURE": "0.42"}):
            cfg = _controller().benchmark_config()
        self.assertAlmostEqual(cfg["llm_temperature"], 0.42)

    def test_prompt_version_present_and_nonempty(self) -> None:
        cfg = _controller().benchmark_config()
        self.assertIsInstance(cfg["prompt_version"], str)
        self.assertTrue(cfg["prompt_version"])

    def test_endpointing_thresholds_present(self) -> None:
        cfg = _controller().benchmark_config()
        self.assertEqual(cfg["interruption_min_words"], 2)
        self.assertAlmostEqual(cfg["false_interruption_timeout_s"], 1.2)
        self.assertAlmostEqual(cfg["transcription_timeout"], 4.0)

    def test_vad_silence_matches_turn_profile(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VOICE_VAD_SILENCE_MS", None)
            os.environ.pop("VOICE_TURN_PROFILE", None)
            cfg = _controller().benchmark_config()
        self.assertAlmostEqual(cfg["vad_silence"], cfg["turn_profile"]["vad_silence"])


if __name__ == "__main__":
    unittest.main()
