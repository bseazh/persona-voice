"""CCGPT P1：Agent 层多引擎 Adapter 测试（Task 2: 8kHz ASR Adapter）。"""
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

AGENT_DIR = str(Path(__file__).resolve().parents[1] / "services" / "agent")
if AGENT_DIR not in sys.path:
    sys.path.insert(0, AGENT_DIR)

from qwen_streaming_stt import AsrAdapterInfo, create_asr_adapter  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
