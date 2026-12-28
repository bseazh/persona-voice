"""W2 IVR 穿透与声学/防打断/0ms 熔断护栏接口级回归锁。

严格通过公开接口验证行为（不读源码、不切片）：
1. 400 / 座机分机 IVR 识别（should_listen_for_ivr）与 IvrNavigator 端到端导航守卫；
2. 0.8s 开场静音前导（OPENING_LEAD_SILENCE_S / resolve_opening_lead_silence_s / prepend_lead_silence）；
3. 2.0s 起手防打断保护窗（BARGE_IN_GUARD_S / should_block_barge_in / handle_barge_in_transcript）；
4. <=2 字纯听讲附和不打断（BACKCHANNEL_MAX_CHARS / is_non_interrupting_backchannel / backchannel_filter）；
5. 0ms 强暴躁（E_hostile）与小助理/语音信箱（F_assistant）并行秒挂且不被护栏屏蔽；
6. skill_overrides 停顿窗口（600–800ms）与护栏参数覆写/钳制。
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
AGENT_DIR = ROOT / "services" / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from consultation_voice import ConsultationAssistant, VoiceController  # noqa: E402
from opening_audio import prepend_lead_silence, resolve_opening_lead_silence_s  # noqa: E402
from runtime_overrides import RuntimeOverrideController  # noqa: E402
from services.conversation.ivr import (  # noqa: E402
    IvrNavigator,
    is_ivr_hold_announcement,
    is_ivr_key_timeout,
    is_ivr_prompt,
    normalize_digits,
    should_listen_for_ivr,
)
from services.conversation.rules import (  # noqa: E402
    BACKCHANNEL_MAX_CHARS,
    BARGE_IN_GUARD_S,
    ENDPOINTING_PROFILES,
    OPENING_LEAD_SILENCE_S,
    TurnPolicyEngine,
    is_assistant_or_voicemail,
    is_hostile_utterance,
    is_non_interrupting_backchannel,
)
from services.conversation.skill_registry import ACTION_CATALOG  # noqa: E402


class _FakeJournal:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def emit(self, event_type: str, payload: dict) -> None:
        self.events.append((event_type, dict(payload)))

    async def flush(self) -> None:
        return None


class _FakeSession:
    def __init__(self) -> None:
        self.cleared_turns = 0
        self.shutdown_called = False
        self.shutdown_drain = None

    def clear_user_turn(self) -> None:
        self.cleared_turns += 1

    def shutdown(self, *, drain: bool = True) -> None:
        self.shutdown_called = True
        self.shutdown_drain = drain


class _FakeOpeningHandle:
    def __init__(self) -> None:
        self.interrupted = False
        self.force_flag = None

    def interrupt(self, *, force: bool = False) -> None:
        self.interrupted = True
        self.force_flag = force


class _FakeRoom:
    def __init__(self, name: str = "sim-ai-test-w2") -> None:
        self.name = name
        self.disconnected = False

    async def disconnect(self) -> None:
        self.disconnected = True


def _make_assistant_and_controller(
    *,
    skill_overrides: dict | None = None,
) -> tuple[ConsultationAssistant, VoiceController, _FakeJournal, _FakeSession]:
    journal = _FakeJournal()
    session = _FakeSession()
    ctx = SimpleNamespace(room=_FakeRoom())
    controller = VoiceController(ctx, session, journal)
    assistant = ConsultationAssistant(
        controller,
        instructions="简短询价",
        knowledge=None,
    )
    controller.assistant = assistant
    if skill_overrides is not None:
        assistant.turn_policy.set_skill_overrides(skill_overrides)
    return assistant, controller, journal, session


class TestW2IvrPenetrationGuardrails(unittest.TestCase):
    def test_should_listen_for_ivr_distinguishes_400_landlines_and_extensions(self) -> None:
        for phone, ext in (
            ("400-700-9997", None),
            ("+864008001234", None),
            ("0755-86226822", None),
            ("01065001122", None),
            ("10086", None),
            ("10010", None),
            ("10000", None),
            ("13802559061", "8001#"),
        ):
            with self.subTest(phone=phone, ext=ext):
                self.assertTrue(should_listen_for_ivr(phone, ext))

        for mobile in ("13802559061", "19221659824", "+8613900139000", ""):
            with self.subTest(mobile=mobile):
                self.assertFalse(should_listen_for_ivr(mobile))

    def test_ivr_navigator_end_to_end_rules_guards_and_human_exit(self) -> None:
        nav = IvrNavigator(known_extension="8001#")
        t0 = 100.0

        # 1) 分段非目标菜单先等待，最多等 2 段防死等
        non_target = "技术咨询请按1，产品报修请按3。"
        self.assertTrue(is_ivr_prompt(non_target))
        self.assertTrue(nav.should_wait_for_more_menu(non_target))
        self.assertTrue(nav.should_wait_for_more_menu(non_target))
        self.assertFalse(nav.should_wait_for_more_menu(non_target))

        # 2) 已知分机优先直拨 + 规范化口语数字
        self.assertEqual(normalize_digits("八零零一井号"), "8001#")
        ok, err = nav.note_menu_heard("请输入分机号", now=t0)
        self.assertTrue(ok)
        self.assertIsNone(err)
        self.assertEqual(nav.rule_digits("请输入分机号，以井号结束"), ("8001#", "known_extension"))
        ok, digits = nav.validate_and_record("8001#", "请输入分机号", reason="known_extension", now=t0 + 0.5)
        self.assertTrue(ok)
        self.assertEqual(digits, "8001#")

        # 3) 3s 冷却窗内忽略碎句，冷却过后可继续按键
        self.assertTrue(nav.in_cooldown(now=t0 + 1.0))
        self.assertFalse(nav.in_cooldown(now=t0 + 3.6))

        # 4) 销售菜单优先于人工菜单
        sales_menu = "商务询价请按2，人工服务请按0。"
        self.assertEqual(nav.rule_digits(sales_menu), ("2", "rule_sales_menu"))
        self.assertEqual(nav.rule_digits("查号请拨0，重听请按井号键。"), ("0", "rule_operator_menu"))

        # 5) 转接播报与超时提示保持 IVR 静默态，不误退出
        self.assertTrue(is_ivr_hold_announcement("正在为您转接，请稍候。"))
        self.assertTrue(is_ivr_key_timeout("按键超时，请重新输入。"))
        self.assertFalse(nav.on_human_turn("正在为您转接，请稍候。"))
        self.assertTrue(nav.active)
        self.assertIn("【通话情况】", nav.ivr_system_message(sales_menu))
        self.assertIn("8001#", nav.ivr_system_message(sales_menu))

        # 6) DTMF 通道回退每段 IVR 最多 1 次，真人接听后退出并重置
        self.assertEqual(nav.alternate_dtmf_mode("inband"), "rfc4733")
        self.assertIsNone(nav.alternate_dtmf_mode("rfc4733"))
        self.assertTrue(nav.on_human_turn("喂你好，这边是销售部，请问租什么配置？"))
        self.assertFalse(nav.active)
        self.assertEqual(nav.alternate_dtmf_mode("inband"), "rfc4733")

    def test_ivr_navigator_loop_breakers_and_45s_timeout(self) -> None:
        nav = IvrNavigator()
        t0 = 10.0

        # 非法字符拦截
        ok, reason = nav.validate_and_record("abc", "请按1", now=t0)
        self.assertFalse(ok)
        self.assertTrue(reason.startswith("invalid_digits:"))

        # 同键同菜单连按熔断
        ok1, _ = nav.validate_and_record("2", "商务询价请按2，技术支持请按1。", now=t0)
        self.assertTrue(ok1)
        ok2, reason2 = nav.validate_and_record("2", "商务询价请按2，技术支持请按1。", now=t0 + 4.0)
        self.assertFalse(ok2)
        self.assertEqual(reason2, "ivr_same_key_loop")

        # 最多 5 次按键熔断
        nav_max = IvrNavigator()
        for idx in range(5):
            ok, _ = nav_max.validate_and_record(str(idx + 1), f"第{idx}级菜单请按{idx + 1}", now=t0 + idx * 4.0)
            self.assertTrue(ok)
        ok_over, reason_over = nav_max.validate_and_record("0", "第6级菜单请按0", now=t0 + 25.0)
        self.assertFalse(ok_over)
        self.assertEqual(reason_over, "ivr_max_presses")

        # 45s 超时熔断
        nav_to = IvrNavigator()
        nav_to.note_menu_heard("欢迎致电，请按1", now=t0)
        ok_late, reason_late = nav_to.note_menu_heard("欢迎致电，请按1", now=t0 + 46.0)
        self.assertFalse(ok_late)
        self.assertEqual(reason_late, "ivr_timeout")


class TestW2AcousticAndBargeInGuardrails(unittest.TestCase):
    def test_opening_lead_silence_08s_default_override_and_pcm_padding(self) -> None:
        self.assertAlmostEqual(OPENING_LEAD_SILENCE_S, 0.8)
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VOICE_OPENING_LEAD_SILENCE_S", None)
            self.assertAlmostEqual(resolve_opening_lead_silence_s(None), 0.8)
            self.assertAlmostEqual(resolve_opening_lead_silence_s({"opening": {"lead_silence_s": 1.2}}), 1.2)
            self.assertAlmostEqual(resolve_opening_lead_silence_s({"opening": {"lead_silence_s": -1.0}}), 0.0)
            self.assertAlmostEqual(resolve_opening_lead_silence_s({"opening": {"lead_silence_s": 9.0}}), 3.0)

        voiced = b"\x10\x20" * 100
        padded = prepend_lead_silence(voiced, sample_rate=16000, lead_silence_s=OPENING_LEAD_SILENCE_S)
        expected_zero_bytes = int(round(16000 * 0.8)) * 2  # 25600 bytes
        self.assertEqual(len(padded), expected_zero_bytes + len(voiced))
        self.assertEqual(padded[:expected_zero_bytes], b"\x00" * expected_zero_bytes)
        self.assertEqual(padded[expected_zero_bytes:], voiced)

    def test_2s_barge_in_start_guard_blocks_short_echo_but_allows_substantive_and_post_2s(self) -> None:
        self.assertAlmostEqual(BARGE_IN_GUARD_S, 2.0)
        assistant, controller, journal, session = _make_assistant_and_controller()
        t0 = 1000.0
        assistant.note_ai_speech_started(now=t0)

        # 起手 2s 内短回声碎片被拦截
        blocked, reason = assistant.should_block_barge_in("对的啊", now=t0 + 0.5)
        self.assertTrue(blocked)
        self.assertEqual(reason, "barge_in_start_guard_2s")

        # Controller 接线：is_final=True 时清 user_turn 并记 turn_policy_decision
        self.assertTrue(controller.handle_barge_in_transcript("你好呀", is_final=True, now=t0 + 1.5))
        self.assertEqual(session.cleared_turns, 1)
        self.assertTrue(
            any(
                ev == "turn_policy_decision"
                and payload.get("action") == "block_interruption"
                and payload.get("reason") == "barge_in_start_guard_2s"
                for ev, payload in journal.events
            )
        )

        # 起手 2s 内实质性否定/疑问不拦截
        for cue in ("没有", "多少钱", "哪位", "打错了", "什么？"):
            with self.subTest(cue=cue):
                self.assertEqual(assistant.should_block_barge_in(cue, now=t0 + 0.4), (False, None))

        # 超过 2.0s 后非附和话语放行
        self.assertEqual(assistant.should_block_barge_in("对的啊", now=t0 + 2.05), (False, None))

    def test_backchannel_le_2_chars_blocked_even_after_2s_guard(self) -> None:
        self.assertEqual(BACKCHANNEL_MAX_CHARS, 2)
        assistant, _, _, _ = _make_assistant_and_controller()
        t0 = 2000.0
        assistant.note_ai_speech_started(now=t0)

        for phrase in ("嗯", "嗯嗯。", "好的", "对！", "明白"):
            with self.subTest(phrase=phrase):
                self.assertTrue(is_non_interrupting_backchannel(phrase))
                blocked, reason = assistant.should_block_barge_in(phrase, now=t0 + 5.0)
                self.assertTrue(blocked)
                self.assertEqual(reason, "backchannel_filter")

        for long_or_substantive in ("好知道了", "嗯好的明白", "没有"):
            with self.subTest(text=long_or_substantive):
                self.assertFalse(is_non_interrupting_backchannel(long_or_substantive))
                self.assertEqual(assistant.should_block_barge_in(long_or_substantive, now=t0 + 5.0), (False, None))

    def test_0ms_hostile_and_assistant_hangup_bypass_all_barge_in_guards(self) -> None:
        assistant, controller, journal, session = _make_assistant_and_controller()
        t0 = 3000.0
        assistant.note_ai_speech_started(now=t0)

        # 强暴躁：绝不被 2s 保护窗屏蔽，且 TurnPolicyEngine 0ms 直接 hangup(E_hostile)
        hostile_samples = ("别再打了我要报警", "12321举报你们", "滚")
        for text in hostile_samples:
            with self.subTest(text=text):
                self.assertTrue(is_hostile_utterance(text))
                self.assertEqual(assistant.should_block_barge_in(text, now=t0 + 0.1), (False, None))
                policy = TurnPolicyEngine()
                policy.mark_opening_delivered()
                decision = policy.evaluate_user_turn(text)
                self.assertTrue(decision.should_hangup)
                self.assertEqual(decision.disposition, "E_hostile")
                self.assertFalse(decision.skip_turn)

        # 小助理/语音信箱/空号：不被 2s 屏蔽，且开场并行拦截立即中断开场并关房（不播告别）
        assistant_samples = (
            "您好，我是手机智能助理，请问有什么可以帮您",
            "您拨打的电话已关机",
            "您拨打的号码是空号",
        )
        for text in assistant_samples:
            with self.subTest(text=text):
                self.assertTrue(is_assistant_or_voicemail(text))
                self.assertEqual(assistant.should_block_barge_in(text, now=t0 + 0.1), (False, None))

        async def _run_opening_intercept() -> None:
            handle = _FakeOpeningHandle()
            controller.begin_opening_playout(handle)
            intercepted = controller.handle_opening_transcript(
                "您好，我是手机智能助理，请问有什么可以帮您",
                is_final=True,
            )
            self.assertTrue(intercepted)
            self.assertTrue(handle.interrupted)
            self.assertTrue(handle.force_flag)
            self.assertEqual(session.cleared_turns, 1)
            self.assertTrue(
                any(
                    ev == "call_disposition"
                    and payload.get("disposition") == "F_assistant"
                    and payload.get("hook") == "on_opening_asr"
                    for ev, payload in journal.events
                )
            )
            if controller._opening_close_task is not None:
                await controller._opening_close_task

        asyncio.run(_run_opening_intercept())

    def test_skill_overrides_pause_window_600_to_800ms_and_guardrail_tuning(self) -> None:
        # 默认停顿窗口 800ms，600–800ms 区间内不钳制直接生效；越界安全钳制 [300, 2000]
        self.assertEqual(ACTION_CATALOG["set_max_pause_ms"].default_params, {"max_pause_ms": 800})
        ctrl = RuntimeOverrideController()
        self.assertEqual(ctrl.max_pause_ms, 800)

        for target_ms in (600, 700, 800):
            res = ctrl.apply_action("set_max_pause_ms", {"max_pause_ms": target_ms})
            self.assertTrue(res.applied)
            self.assertFalse(res.clamped)
            self.assertEqual(res.effective_value, target_ms)
            self.assertEqual(ctrl.max_pause_ms, target_ms)

        clamped_low = ctrl.apply_action("set_max_pause_ms", {"max_pause_ms": 100})
        self.assertTrue(clamped_low.applied)
        self.assertTrue(clamped_low.clamped)
        self.assertEqual(clamped_low.effective_value, 300)

        clamped_high = ctrl.apply_action("set_max_pause_ms", {"max_pause_ms": 99999})
        self.assertTrue(clamped_high.applied)
        self.assertTrue(clamped_high.clamped)
        self.assertEqual(clamped_high.effective_value, 2000)

        # phone-balanced-v1 真机打断门槛落在 600–800ms 窗口内（0.65s）
        self.assertGreaterEqual(ENDPOINTING_PROFILES["phone-balanced-v1"]["interruption_min"], 0.6)
        self.assertLessEqual(ENDPOINTING_PROFILES["phone-balanced-v1"]["interruption_min"], 0.8)

        # skill_overrides 可覆写 2s 起手窗与 backchannel_filter 开关
        assistant, _, _, _ = _make_assistant_and_controller(
            skill_overrides={
                "barge_in": {"guard_s": 1.0},
                "backchannel_filter": {"enabled": False},
            }
        )
        t0 = 4000.0
        assistant.note_ai_speech_started(now=t0)
        self.assertEqual(assistant.should_block_barge_in("对的啊", now=t0 + 0.5)[0], True)
        self.assertEqual(assistant.should_block_barge_in("对的啊", now=t0 + 1.2), (False, None))
        self.assertEqual(assistant.should_block_barge_in("嗯嗯", now=t0 + 1.2), (False, None))


if __name__ == "__main__":
    unittest.main()
