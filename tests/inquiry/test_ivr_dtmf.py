"""Behavior tests for IVR / DTMF navigation and dual-channel sender."""
from __future__ import annotations

import asyncio
import math
import os
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from services.agent.dtmf import (
    DTMF_FREQS,
    resolve_dtmf_mode,
    send_dtmf_digits,
    synthesize_dtmf_pcm,
)
from services.conversation.ivr import (
    IvrNavigator,
    is_ivr_prompt,
    normalize_digits,
    should_listen_for_ivr,
)
from services.task.schemas.call_task import SupplierRef


class IvrDetectionAndRulesTests(unittest.TestCase):
    def test_detects_real_chinese_ivr_prompts(self) -> None:
        prompts = [
            "技术咨询请按1，商务询价请按2，产品报修请按3，重听请按井号键。",
            "播分机号码，查号，请拨零。",
            "欢迎致电，人工服务请按0。",
            "请输入分机号，以井号键结束。",
        ]
        for p in prompts:
            with self.subTest(p=p):
                self.assertTrue(is_ivr_prompt(p))

    def test_does_not_flag_normal_human_speech_as_ivr(self) -> None:
        human = [
            "喂你好，请问哪位？",
            "我们只能功能替代，软件不兼容。",
            "880一台，有现货。",
            "你加我微信吧。",
        ]
        for h in human:
            with self.subTest(h=h):
                self.assertFalse(is_ivr_prompt(h))

    def test_should_listen_for_ivr_distinguishes_landlines_from_mobile(self) -> None:
        self.assertTrue(should_listen_for_ivr("400-700-9997"))
        self.assertTrue(should_listen_for_ivr("075586226822"))
        self.assertTrue(should_listen_for_ivr("10086"))
        self.assertTrue(should_listen_for_ivr("13802559061", extension="8001#"))
        self.assertFalse(should_listen_for_ivr("13802559061"))
        self.assertFalse(should_listen_for_ivr("13660199577"))

    def test_known_extension_rule_priority(self) -> None:
        sup = SupplierRef(supplier_id="s1", name="测试厂", phone="075512345678", extension="8001#")
        nav = IvrNavigator(known_extension=sup.extension)
        self.assertEqual(nav.rule_digits("请播分机号码，查号请拨零"), ("8001#", "known_extension"))
        self.assertIsNone(nav.rule_digits("商务询价请按2"))

    def test_normalize_digits_handles_chinese_words(self) -> None:
        self.assertEqual(normalize_digits(" 8001 井号键 "), "8001#")
        self.assertEqual(normalize_digits("零"), "0")


class IvrGuardrailTests(unittest.TestCase):
    def test_multi_level_menu_then_exit_to_human(self) -> None:
        nav = IvrNavigator()
        ok1, d1 = nav.validate_and_record("2", "技术咨询请按1，商务询价请按2", now=10.0)
        self.assertTrue(ok1)
        self.assertEqual(d1, "2")
        ok2, d2 = nav.validate_and_record("1", "华南销售请按1，华东销售请按2", now=18.0)
        self.assertTrue(ok2)
        self.assertEqual(d2, "1")
        self.assertTrue(nav.active)
        self.assertTrue(nav.on_human_turn("喂你好，华南销售部"))
        self.assertFalse(nav.active)

    def test_blocks_same_key_on_same_menu(self) -> None:
        nav = IvrNavigator()
        menu = "技术咨询请按1，商务询价请按2，产品报修请按3"
        self.assertEqual(nav.validate_and_record("2", menu, now=1.0), (True, "2"))
        ok, err = nav.validate_and_record("2", menu, now=5.0)
        self.assertFalse(ok)
        self.assertEqual(err, "ivr_same_key_loop")

    def test_blocks_over_max_presses_and_timeout_and_invalid_chars(self) -> None:
        nav = IvrNavigator()
        ok_bad, _ = nav.validate_and_record("2abc", "菜单", now=0.0)
        self.assertFalse(ok_bad)

        for i in range(5):
            ok, _ = nav.validate_and_record(str(i), f"第{i}级菜单选项完全不同{i * 111}", now=float(i * 3))
            self.assertTrue(ok)
        ok_over, err_over = nav.validate_and_record("9", "第6级菜单", now=20.0)
        self.assertFalse(ok_over)
        self.assertEqual(err_over, "ivr_max_presses")

        nav2 = IvrNavigator()
        nav2.note_menu_heard("请按2", now=0.0)
        ok_t, err_t = nav2.validate_and_record("2", "请按2", now=50.0)
        self.assertFalse(ok_t)
        self.assertEqual(err_t, "ivr_timeout")


class DtmfSenderTests(unittest.TestCase):
    def test_synthesize_dtmf_pcm_produces_valid_itu_waveform(self) -> None:
        pcm = synthesize_dtmf_pcm("2#", sample_rate=16000, tone_ms=160, gap_ms=120)
        expected_samples = 160 * 16 * 2 + 120 * 16
        self.assertEqual(len(pcm), expected_samples * 2)
        # Verify non-silent energy in first tone and silence in gap
        first_tone = struct.unpack_from("<100h", pcm, 400)
        self.assertGreater(max(abs(s) for s in first_tone), 500)
        gap_offset = (160 * 16 + 20) * 2
        gap_samples = struct.unpack_from("<50h", pcm, gap_offset)
        self.assertEqual(max(abs(s) for s in gap_samples), 0)
        self.assertIn("#", DTMF_FREQS)

    def test_rfc4733_sender_calls_publish_dtmf_for_each_digit(self) -> None:
        participant = SimpleNamespace(publish_dtmf=AsyncMock())
        room = SimpleNamespace(local_participant=participant)
        res = asyncio.run(send_dtmf_digits(room, "2#", mode="rfc4733", inter_digit_delay_s=0.0))
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "rfc4733")
        self.assertEqual(participant.publish_dtmf.await_count, 2)
        calls = participant.publish_dtmf.await_args_list
        self.assertEqual(calls[0].kwargs, {"code": 2, "digit": "2"})
        self.assertEqual(calls[1].kwargs, {"code": 11, "digit": "#"})

    def test_resolve_dtmf_mode_never_double_sends(self) -> None:
        with patch.dict(os.environ, {"VOICE_DTMF_MODE": "inband"}):
            self.assertEqual(resolve_dtmf_mode(), "inband")
        with patch.dict(os.environ, {"VOICE_DTMF_MODE": "both"}):
            self.assertEqual(resolve_dtmf_mode(), "rfc4733")


if __name__ == "__main__":
    unittest.main()
