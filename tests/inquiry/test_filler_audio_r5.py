"""R5 单测：0ms 预缓存微垫音音频池 + 句首叹词剥离 + 已开场纯「嗯」静默跳过 + 含糊报价追问规则。"""
from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "services" / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from filler_audio import (  # noqa: E402
    FILLER_SPECS,
    FillerAudioPool,
    classify_filler_category,
    filler_cache_key,
)
from consultation_voice import strip_leading_filler  # noqa: E402
from services.inquiry.main_agent import compile_call_tasks, parse_requirement_universal  # noqa: E402
from services.inquiry.phone_agent.prompt_builder import build_chat_brain_prompt  # noqa: E402
from services.inquiry.phone_agent.turn_policy import (  # noqa: E402
    HELLO_STEP1_REPLY,
    TurnPolicyEngine,
)


class _DummyTTS:
    provider = "minimax"
    model = "speech-2.8-turbo"
    tts_voice = "Chinese (Mandarin)_Southern_Young_Man"
    speech_rate = 1.1
    sample_rate = 16000
    language_boost = "Chinese"
    volume = 1.35
    pitch = 0


class FillerAudioPoolTests(unittest.TestCase):
    def test_category_routing(self) -> None:
        self.assertEqual(classify_filler_category("1万1万4"), "price")
        self.assertEqual(classify_filler_category("押金一个月，含税"), "price")
        self.assertEqual(classify_filler_category("我们这边深圳仓库今天下午就可以安排调货发过去"), "long")
        self.assertEqual(classify_filler_category("没有现货"), "general")

    def test_prepare_cache_and_anti_repeat(self) -> None:
        fake_pcm = b"\x00\x01" * 1600  # 100ms @ 16kHz mono PCM16
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td)
            tts = _DummyTTS()
            pool = FillerAudioPool(tts, cache_dir=cache_dir)

            with patch("filler_audio.render_pcm", new=AsyncMock(return_value=fake_pcm)) as mock_render:
                asyncio.run(pool._prepare_all())
                self.assertEqual(pool.ready_count, 4)
                self.assertEqual(mock_render.await_count, 4)

            # Second pool with same signature must load 100% from disk (0 TTS calls)
            pool2 = FillerAudioPool(tts, cache_dir=cache_dir)
            with patch("filler_audio.render_pcm", new=AsyncMock(return_value=fake_pcm)) as mock_render2:
                asyncio.run(pool2._prepare_all())
                self.assertEqual(pool2.ready_count, 4)
                self.assertEqual(mock_render2.await_count, 0)

            # Routing + anti-repeat check
            p1 = pool2.pick("月租一万三")
            self.assertIsNotNone(p1)
            assert p1 is not None
            self.assertEqual(p1[0], "price_oh")
            self.assertEqual(p1[1], "哦。")

            # Consecutive price turn must NOT repeat price_oh
            p2 = pool2.pick("4090 一万六")
            self.assertIsNotNone(p2)
            assert p2 is not None
            self.assertNotEqual(p2[0], "price_oh")

            # Long turn picks long_enen
            p3 = pool2.pick("我们这边深圳仓库下午就可以安排顺丰发过去")
            self.assertIsNotNone(p3)
            assert p3 is not None
            self.assertEqual(p3[0], "long_enen")

            # Consecutive general turns alternate gen_en / gen_ai
            g1 = pool2.pick("没有现货")
            g2 = pool2.pick("好的明白")
            assert g1 is not None and g2 is not None
            self.assertNotEqual(g1[0], g2[0])

    def test_cache_key_changes_with_voice(self) -> None:
        tts1 = _DummyTTS()
        tts2 = _DummyTTS()
        tts2.speech_rate = 1.2
        self.assertNotEqual(
            filler_cache_key(tts1, "gen_en", "嗯。"),
            filler_cache_key(tts2, "gen_en", "嗯。"),
        )


class R5TurnPolicyAndStripTests(unittest.TestCase):
    def test_post_opening_thinking_ack_skips_turn(self) -> None:
        eng = TurnPolicyEngine(supplier_short="优易电脑租赁")
        eng.mark_opening_delivered()

        # 纯「嗯。」「啊。」「呃。」静默跳过，不误触发「哎在的在的，能听到吧？」
        for ack in ("嗯。", "嗯", "啊。", "呃"):
            d = eng.evaluate_user_turn(ack)
            self.assertTrue(d.skip_turn, msg=f"expected skip_turn for {ack!r}")
            self.assertIsNone(d.canned_reply)

        # 真喊「喂。」仍正常进入连喂阶梯
        d_hello = eng.evaluate_user_turn("喂。")
        self.assertFalse(d_hello.skip_turn)
        self.assertEqual(d_hello.canned_reply, HELLO_STEP1_REPLY)

    def test_strip_leading_filler_for_audio_filler_join(self) -> None:
        self.assertEqual(strip_leading_filler("哎好嘞，那加微信发配置单哈。"), "那加微信发配置单哈。")
        self.assertEqual(strip_leading_filler("哦好，那大概要调多久能到货？"), "那大概要调多久能到货？")
        self.assertEqual(strip_leading_filler("行呀，那大概一个月多少钱？"), "那大概一个月多少钱？")
        self.assertEqual(strip_leading_filler("嗯嗯，"), "")
        self.assertEqual(strip_leading_filler("4070 有现货吗？"), "4070 有现货吗？")

    def test_prompt_includes_ambiguous_price_confirm_rule(self) -> None:
        intake = parse_requirement_universal(
            "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价，问现货和月租。",
            mode="offline",
        )
        tasks = compile_call_tasks(intake.spec)
        prompt = build_chat_brain_prompt(tasks[0])
        self.assertIn("含糊数字", prompt)
        self.assertIn("复述确认口径", prompt)


if __name__ == "__main__":
    unittest.main()
