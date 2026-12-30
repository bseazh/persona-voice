"""P0 止血 Pack 1（P1-1 / P1-2）接口级测试：
- P1-1: 跨轮分段报手机号 11 位硬校验 + SituationCard 禁提前收尾 + dictation_hold 防抢话 +
  VOICE_AUDIO_WATCHDOG 默认值统一 + 移除硬编码机械「问一句『还在吗』」
- P1-2: 通话中小助理/语音信箱拦截（并入 R-02，守 len(RULES) <= 10）+
  prompt_builder 去除冲突旧微信示例 + de_robotize 防编造微信号/假 11 位号硬拦截
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

_AGENT_DIR = str(Path(__file__).resolve().parents[2] / "services" / "agent")
if _AGENT_DIR not in sys.path:
    sys.path.insert(0, _AGENT_DIR)

from services.agent.consultation_voice import (
    PROACTIVE_REPLY_INSTRUCTIONS,
    VoiceController,
    proactive_instruction,
)
from services.agent.silence_watchdog import SilenceWatchdog, WatchdogConfig
from services.conversation.call_state import CallSettings, CallState
from services.conversation.context import build_situation_card
from services.conversation import de_robotize
from services.conversation.prompt_builder import SPOKEN_STYLE
from services.conversation.rules import RULES, TurnPolicyEngine
from services.conversation.turn import plan_turn, postprocess_reply
from services.ledger.phone_agent.session_core import PhoneSessionCore
from services.task.main_agent import compile_call_tasks, load_profile
from services.task.schemas import HangupReason


def _make_call_task(*, colleague_wechat_id: str = ""):
    profile = load_profile("workstation_rental_dual")
    task = compile_call_tasks(profile)[0]
    if task.buyer_facts is not None:
        task.buyer_facts.colleague_wechat_id = colleague_wechat_id
    return task


class TestP11PhoneDictationAndWatchdog(unittest.TestCase):
    """P1-1：跨轮 11 位手机号累计校验与 dictation_hold。"""

    def test_three_turn_9_digit_phone_blocks_wrapup_and_reports_missing_2(self) -> None:
        core = PhoneSessionCore(_make_call_task())

        core.apply_instant_turn("你记一下我手机号，180")
        self.assertTrue(core.call_state.incomplete_phone)
        self.assertEqual(core.call_state.phone_digits_missing, 8)

        core.apply_instant_turn("773")
        self.assertTrue(core.call_state.incomplete_phone)
        self.assertEqual(core.call_state.phone_digits_missing, 5)

        core.apply_instant_turn("567")
        self.assertTrue(core.call_state.incomplete_phone)
        self.assertEqual(core.call_state.phone_digits_missing, 2)
        self.assertEqual(core.call_state.phone_digit_buffer, "180773567")

        # SituationCard 必须注入禁提前收尾指令并指明还差 2 位；
        # 中途只轻应「嗯嗯」，不再催促「继续报后面」
        card = build_situation_card(core)
        rendered = card.render()
        self.assertIn("180773567", rendered)
        self.assertIn("2", rendered)
        self.assertIn("11", rendered)
        self.assertIn("嗯嗯", rendered)
        self.assertNotIn("提示对方继续报后面", rendered)
        self.assertIn("复述", rendered)

        # 9 位号未收齐时，禁止以正常目标完成收尾挂断
        allowed, detail = core.request_end_call(HangupReason.NORMAL_COMPLETION)
        self.assertFalse(allowed)
        self.assertIn("incomplete_phone", detail)

        # 补齐最后 2 位（满 11 位）后解锁确认
        core.apply_instant_turn("89")
        self.assertFalse(core.call_state.incomplete_phone)
        self.assertEqual(core.call_state.phone_digits_missing, 0)
        self.assertEqual(core.call_state.phone_digits_completed, "18077356789")

        card_after = build_situation_card(core)
        self.assertNotIn("号码未报完", card_after.render())

    def test_ordinary_price_or_quantity_does_not_trigger_incomplete_phone(self) -> None:
        core = PhoneSessionCore(_make_call_task())
        core.apply_instant_turn("1台4090一个月大概1500块，最少租3个月")
        self.assertFalse(core.call_state.incomplete_phone)
        self.assertEqual(core.call_state.phone_digits_missing, 0)

    def test_dictation_hold_suppresses_early_filler_and_check_until_14s(self) -> None:
        wd = SilenceWatchdog(WatchdogConfig(filler_s=6.0, check_s=8.0, dictation_hold_s=14.0))
        wd.note_ai_speaking(False, now=0.0)
        wd.note_user_speaking(False, now=0.0)
        wd.set_dictation_hold(True)

        # 6s / 8s / 12s 均不打断、不垫音、不问「还在吗」
        self.assertIsNone(wd.poll(now=6.5))
        self.assertIsNone(wd.poll(now=8.5))
        self.assertIsNone(wd.poll(now=12.5))
        self.assertEqual(wd.checks_total, 0)

        # 达到 dictation_hold_s (14s) 后才温和触发一次 check
        self.assertEqual(wd.poll(now=14.2), "check")
        self.assertEqual(wd.checks_total, 1)

    def test_voice_audio_watchdog_default_unified_between_call_state_and_controller(self) -> None:
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("VOICE_AUDIO_WATCHDOG", "VOICE_BRAIN_LED_AUDIO")
        }
        with patch.dict(os.environ, clean_env, clear=True):
            settings = CallSettings.from_env()
            controller = VoiceController(SimpleNamespace(), SimpleNamespace(), SimpleNamespace())
            self.assertTrue(settings.brain_led_audio)
            self.assertTrue(settings.audio_watchdog)
            self.assertIsNotNone(controller.silence_watchdog)

    def test_proactive_watchdog_check_removes_robotic_haizaima_literal(self) -> None:
        instr = proactive_instruction("watchdog_check")
        self.assertNotIn("问一句「还在吗」", instr)
        for reason, _head, tail in PROACTIVE_REPLY_INSTRUCTIONS:
            if reason == "watchdog_check":
                self.assertNotIn("问一句「还在吗」", tail)


class TestP12PostOpeningAssistantAndWechatAntiHallucination(unittest.TestCase):
    """P1-2：通话中小助理拦截（R-02，len(RULES)<=10）+ 防编造微信号/手机号硬拦截。"""

    def test_rules_count_stays_within_10_and_post_opening_voicemail_hangs_up(self) -> None:
        self.assertLessEqual(len(RULES), 10)
        policy = TurnPolicyEngine(buyer_short="深圳觅拓", supplier_short="华强北租赁")
        policy.mark_opening_delivered()

        # 通话中突然转入小助理/语音信箱，必须 0ms 拦截挂断并标 F_assistant
        plan = plan_turn(policy, "您好，我是机主的智能助理，机主现在不方便接听，请在滴声后留言。")
        self.assertEqual(plan.action, "hangup")
        self.assertTrue(plan.decision.should_hangup)
        self.assertEqual(plan.decision.disposition, "F_assistant")

    def test_prompt_builder_removes_conflicting_old_wechat_example(self) -> None:
        self.assertNotIn("就这个手机号", SPOKEN_STYLE)

    def test_fabricated_wechat_id_and_phone_blocked_when_colleague_wechat_empty(self) -> None:
        cleaned_wx, hits_wx = de_robotize.guard_fabricated_contact(
            "行，那您加我微信号 miTuo-SZ 吧，我同事通过您。",
            colleague_wechat_id="",
        )
        self.assertNotIn("miTuo-SZ", cleaned_wx)
        self.assertIn("fabricated_wechat_id", hits_wx)

        cleaned_phone, hits_phone = de_robotize.guard_fabricated_contact(
            "好嘞，您加我同事微信 13812345678 发个报价单。",
            colleague_wechat_id="",
        )
        self.assertNotIn("13812345678", cleaned_phone)
        self.assertIn("fabricated_phone_number", hits_phone)

    def test_postprocess_reply_blocks_fabricated_wechat_when_task_has_no_colleague_wechat(self) -> None:
        core = PhoneSessionCore(_make_call_task(colleague_wechat_id=""))
        cleaned, rec = postprocess_reply(core, "好的，您加微信号 miTuo-SZ，稍后发您配置单。")
        self.assertNotIn("miTuo-SZ", cleaned)
        self.assertIn("fabricated_wechat_id", rec["robotic_hits"])

    def test_allowed_supplier_number_and_configured_colleague_wechat_not_stripped(self) -> None:
        # 对方自己报过的手机号允许复述确认
        cleaned_sup, hits_sup = de_robotize.de_robotize_text(
            "好，我确认一下您刚报的号是 18077356789 对吧？",
            colleague_wechat_id="",
            allowed_numbers=["18077356789"],
        )
        self.assertIn("18077356789", cleaned_sup)
        self.assertNotIn("fabricated_phone_number", hits_sup)

        # 配置了真实 colleague_wechat_id 时允许说出真实微信号
        cleaned_real, hits_real = de_robotize.de_robotize_text(
            "您加我同事微信号 real_wx_2026 就行。",
            colleague_wechat_id="real_wx_2026",
        )
        self.assertIn("real_wx_2026", cleaned_real)
        self.assertNotIn("fabricated_wechat_id", hits_real)


if __name__ == "__main__":
    unittest.main()
