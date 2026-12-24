"""CCGPT P1：大脑与语音增强测试（Task 1: 实时画像旁路 / 称呼适配）。"""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from services.conversation.call_state import (
    CallSettings,
    CallState,
    CallerProfile,
    infer_caller_profile,
)
from services.conversation.context import assemble_turn_context, build_situation_card
from services.ledger.phone_agent import HeuristicRuleExtractor, PhoneSessionCore
from services.task.main_agent import compile_call_tasks, parse_requirement_universal

REQUEST = (
    "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价："
    "每档分别问有没有现货、供货时间、月租、半年租、年租（含税）和售后服务。"
)


def _core() -> PhoneSessionCore:
    intake = parse_requirement_universal(REQUEST, mode="offline")
    core = PhoneSessionCore(compile_call_tasks(intake.spec)[0], extractor=HeuristicRuleExtractor())
    core.note_agent_turn("您好，想了解一下工作站租赁的情况。")
    return core


class CallerProfileTests(unittest.TestCase):
    def test_infer_caller_profile_ambiguous_returns_unknown(self) -> None:
        profile = infer_caller_profile(["喂，哪位？"])
        self.assertIsInstance(profile, CallerProfile)
        self.assertEqual(profile.gender, "unknown")
        self.assertLess(profile.confidence, 0.7)
        self.assertEqual(profile.title_hint, "")

        empty_profile = infer_caller_profile([])
        self.assertEqual(empty_profile.gender, "unknown")
        self.assertEqual(empty_profile.confidence, 0.0)
        self.assertEqual(empty_profile.title_hint, "")

    def test_infer_caller_profile_explicit_female_and_male(self) -> None:
        female = infer_caller_profile([], explicit_hint="王女士")
        self.assertEqual(female.gender, "female")
        self.assertGreaterEqual(female.confidence, 0.9)
        self.assertEqual(female.title_hint, "王女士")

        neutral = infer_caller_profile([], explicit_hint="张总")
        self.assertEqual(neutral.gender, "unknown")
        self.assertLess(neutral.confidence, 0.7)
        self.assertEqual(neutral.title_hint, "张总")

        male = infer_caller_profile([], explicit_hint="李先生")
        self.assertEqual(male.gender, "male")
        self.assertGreaterEqual(male.confidence, 0.9)
        self.assertEqual(male.title_hint, "李先生")

        for title in ("王经理", "陈工", "李老板"):
            prof = infer_caller_profile([], explicit_hint=title)
            self.assertEqual(prof.gender, "unknown")
            self.assertLess(prof.confidence, 0.7)
            self.assertEqual(prof.title_hint, title)

        self_intro_female = infer_caller_profile(["喂你好，我姓王，叫我王女士"])
        self.assertEqual(self_intro_female.gender, "female")
        self.assertGreaterEqual(self_intro_female.confidence, 0.9)
        self.assertEqual(self_intro_female.title_hint, "王女士")

        self_intro_male = infer_caller_profile(["我是李先生，什么事？"])
        self.assertEqual(self_intro_male.gender, "male")
        self.assertGreaterEqual(self_intro_male.confidence, 0.9)
        self.assertEqual(self_intro_male.title_hint, "李先生")

    def test_context_injects_title_hint_only_when_confident_and_stays_under_1200(self) -> None:
        core = _core()
        core.call_state = CallState(
            settings=CallSettings(enable_turn_read_tag=False),
            caller_profile=CallerProfile(gender="unknown", confidence=0.5, title_hint="张总"),
        )
        low_card = build_situation_card(core)
        self.assertIsNone(low_card.caller_title_hint)
        low_ctx = assemble_turn_context(core)
        self.assertNotIn("对方称呼：", low_ctx.situation_text)
        self.assertNotIn("caller_title_hint", low_card.to_trace_dict())

        core.call_state.caller_profile = CallerProfile(
            gender="female", confidence=0.95, title_hint="王女士"
        )
        high_card = build_situation_card(core)
        self.assertEqual(high_card.caller_title_hint, "王女士")
        high_ctx = assemble_turn_context(core)
        self.assertIn("对方称呼：王女士", high_ctx.situation_text)
        self.assertEqual(high_card.to_trace_dict().get("caller_title_hint"), "王女士")
        self.assertLessEqual(len(high_ctx.task_brief), 1200)

    def test_call_state_and_settings_defaults(self) -> None:
        state = CallState()
        self.assertEqual(state.caller_profile, CallerProfile())
        self.assertEqual(state.backchannel_count, 0)
        self.assertEqual(state.tts_chars_total, 0)
        self.assertEqual(state.tts_cost_cny_est, 0.0)
        self.assertFalse(state.settings.backchannel_enabled)

        with patch.dict(os.environ, {"VOICE_BACKCHANNEL_ENABLED": "1"}):
            enabled_settings = CallSettings.from_env()
        self.assertTrue(enabled_settings.backchannel_enabled)


if __name__ == "__main__":
    unittest.main()
