"""CCGPT 3.0 声明式 SkillEngine、P0 词库分类器与 CallSettings/CallState 基础层单测。"""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from services.conversation.call_state import CallSettings, CallState
from services.conversation.rules import (
    BACKCHANNEL_MAX_CHARS,
    BARGE_IN_GUARD_S,
    BIZ_REJECT_ATTENTION_TEXT,
    HELLO_STEP1_REPLY,
    HELLO_STEP2_REPLY,
    HELLO_STEP3_WECHAT_HANGUP,
    OPENING_LEAD_SILENCE_S,
    SkillAction,
    SkillEngine,
    SkillOutcome,
    SkillRule,
    SkillTrigger,
    TurnPolicyEngine,
    VAD_TIMEOUT_S,
    WRONG_NUMBER_APOLOGY_REPLY,
    is_assistant_or_voicemail,
    is_explicit_wrong_number,
    is_hostile_utterance,
    is_non_interrupting_backchannel,
    is_soft_business_rejection,
)


class SkillEngineCoreTests(unittest.TestCase):
    def test_all_default_rules_present_and_enabled(self) -> None:
        engine = SkillEngine()
        by_id = {rule.id: rule for rule in engine.rules}
        expected_ids = {
            "assistant_intercept",
            "backchannel_filter",
            "opening_first_hello",
            "hostile_hangup",
            "wrong_number_hangup",
            "thinking_ack_skip",
            "hello_ladder",
            "biz_reject_soft_guide",
            "silence_ladder",
            "duration_wrapup",
            "ai_farewell_close",
        }
        self.assertTrue(expected_ids.issubset(by_id.keys()))
        for rule_id in expected_ids:
            self.assertTrue(by_id[rule_id].enabled, f"{rule_id} 默认必须启用")

    def test_and_or_trigger_composition_match_count_and_steps(self) -> None:
        custom_rules = [
            SkillRule(
                id="and_rule",
                name="AND 组合与分步上限测试",
                hook="on_user_asr",
                priority=10,
                match_count=2,
                logic="AND",
                triggers=(
                    SkillTrigger("hello_probe"),
                    SkillTrigger("max_chars", {"max_chars": 2}),
                ),
                steps={
                    1: (SkillAction("canned_reply", {"text": "step-1"}),),
                    2: (
                        SkillAction("canned_reply", {"text": "step-2"}),
                        SkillAction("boost_volume"),
                    ),
                },
            ),
            SkillRule(
                id="or_rule",
                name="OR 组合兜底测试",
                hook="on_user_asr",
                priority=20,
                match_count=-1,
                logic="OR",
                triggers=(
                    SkillTrigger("thinking_ack"),
                    SkillTrigger("keyword_group", {"group": "wrong_number"}),
                ),
                steps={
                    1: (SkillAction("skip_turn"),),
                },
            ),
        ]
        engine = SkillEngine(rules=custom_rules)

        # 「喂你好」是 hello_probe 但超过 2 字 -> AND 不命中
        miss = engine.evaluate("on_user_asr", {"text": "喂你好"})
        self.assertIsNone(miss.matched_rule_id)

        # 第 1 次命中 and_rule -> step 1
        hit1 = engine.evaluate("on_user_asr", {"text": "喂。"})
        self.assertEqual(hit1.matched_rule_id, "and_rule")
        self.assertEqual(hit1.hit_index, 1)
        self.assertEqual(hit1.canned_reply, "step-1")
        self.assertFalse(hit1.boost_volume)

        # 第 2 次命中 and_rule -> step 2
        hit2 = engine.evaluate("on_user_asr", {"text": "喂？"})
        self.assertEqual(hit2.matched_rule_id, "and_rule")
        self.assertEqual(hit2.hit_index, 2)
        self.assertEqual(hit2.canned_reply, "step-2")
        self.assertTrue(hit2.boost_volume)

        # 第 3 次达到 match_count=2 上限 -> 不再命中
        hit3 = engine.evaluate("on_user_asr", {"text": "喂"})
        self.assertIsNone(hit3.matched_rule_id)
        self.assertEqual(engine.hit_counts["and_rule"], 2)

        # OR 规则任一子条件满足即命中
        or_hit_a = engine.evaluate("on_user_asr", {"text": "嗯。"})
        self.assertEqual(or_hit_a.matched_rule_id, "or_rule")
        self.assertTrue(or_hit_a.skip_turn)
        or_hit_b = engine.evaluate("on_user_asr", {"text": "你们打错了"})
        self.assertEqual(or_hit_b.matched_rule_id, "or_rule")
        self.assertTrue(or_hit_b.skip_turn)

    def test_timer_and_ai_output_hooks(self) -> None:
        policy = TurnPolicyEngine()

        # on_timer: 未达阈值不触发
        idle = policy.evaluate_timer(silence_seconds=3.0, duration_seconds=30.0)
        self.assertIsNone(idle.matched_rule_id)

        # on_timer: 静音阶梯 1 -> 2 -> 3（第 3 次收尾挂断，第 4 次受 match_count 上限约束）
        s1 = policy.evaluate_timer(silence_seconds=8.5)
        self.assertEqual(s1.matched_rule_id, "silence_ladder")
        self.assertEqual(s1.hit_index, 1)
        self.assertTrue(s1.inject_attention)
        self.assertFalse(s1.should_hangup)

        s2 = policy.evaluate_timer(silence_seconds=8.5)
        self.assertEqual(s2.matched_rule_id, "silence_ladder")
        self.assertEqual(s2.hit_index, 2)
        self.assertFalse(s2.should_hangup)

        s3 = policy.evaluate_timer(silence_seconds=8.5)
        self.assertEqual(s3.matched_rule_id, "silence_ladder")
        self.assertEqual(s3.hit_index, 3)
        self.assertTrue(s3.should_hangup)

        # on_timer: 通话时长接近上限触发单次收尾提醒
        wrap = policy.evaluate_timer(silence_seconds=0.0, duration_seconds=145.0)
        self.assertEqual(wrap.matched_rule_id, "duration_wrapup")
        self.assertTrue(wrap.inject_attention)
        wrap_again = policy.evaluate_timer(silence_seconds=0.0, duration_seconds=150.0)
        self.assertIsNone(wrap_again.matched_rule_id)

        # on_ai_output: 轮次 < 2 时即使有告别词也不触发强制挂断；>= 2 轮命中告别词触发挂断
        early = policy.evaluate_ai_output("好的，感谢您的时间，再见。", turn_count=1)
        self.assertFalse(early.should_hangup)
        normal = policy.evaluate_ai_output("那4070现在有几台现货？", turn_count=3)
        self.assertFalse(normal.should_hangup)
        farewell = policy.evaluate_ai_output("好的，感谢您的时间，后续有进展再联系，再见！", turn_count=2)
        self.assertEqual(farewell.matched_rule_id, "ai_farewell_close")
        self.assertTrue(farewell.should_hangup)

    def test_skill_overrides_disable_and_threshold_override(self) -> None:
        policy = TurnPolicyEngine(
            skill_overrides={
                "assistant_intercept": {"enabled": False},
                "backchannel_filter": {"max_chars": 1},
            }
        )
        # assistant_intercept 被关闭后，小助理播报不再触发挂断
        opening_out = policy.evaluate_opening_asr("您好，机主正在忙，我是智能助理")
        self.assertFalse(opening_out.should_hangup)
        self.assertIsNone(opening_out.matched_rule_id)

        # backchannel_filter max_chars=1：1 字「嗯」拦截打断，2 字「好的」不再拦截
        b1 = policy.evaluate_barge_in("嗯。")
        self.assertTrue(b1.block_interruption)
        b2 = policy.evaluate_barge_in("好的")
        self.assertFalse(b2.block_interruption)

        # 动态更新 set_skill_overrides 后恢复默认
        policy.set_skill_overrides({})
        self.assertTrue(policy.evaluate_opening_asr("您好，机主正在忙，我是智能助理").should_hangup)
        self.assertTrue(policy.evaluate_barge_in("好的").block_interruption)


class OpeningAsrAssistantInterceptTests(unittest.TestCase):
    def test_hits_assistant_voicemail_and_carrier_announcements(self) -> None:
        policy = TurnPolicyEngine()
        positives = (
            "您好，机主正在忙，我是智能助理",
            "请在滴声后留言",
            "您拨打的电话是空号",
            "小助理为您代接",
            "您好，智能助理为您代接",
            "您拨打的电话暂时无法接通，请稍后再拨",
            "您拨打的电话已关机",
        )
        for text in positives:
            with self.subTest(text=text):
                self.assertTrue(is_assistant_or_voicemail(text))
                out = policy.evaluate_opening_asr(text)
                self.assertIsInstance(out, SkillOutcome)
                self.assertEqual(out.matched_rule_id, "assistant_intercept")
                self.assertTrue(out.should_hangup)
                self.assertEqual(out.disposition, "F_assistant")

    def test_does_not_false_trigger_on_human_greeting(self) -> None:
        policy = TurnPolicyEngine()
        negatives = (
            "喂，你好，哪位？",
            "请问有什么事",
            "喂，您好，找哪位？",
            "我现在有点忙，你有事快说",
            "我是业务助理小王，您说",
        )
        for text in negatives:
            with self.subTest(text=text):
                self.assertFalse(is_assistant_or_voicemail(text))
                out = policy.evaluate_opening_asr(text)
                self.assertFalse(out.should_hangup)
                self.assertIsNone(out.disposition)


class BargeInBackchannelFilterTests(unittest.TestCase):
    def test_blocks_1_to_2_char_listening_backchannels(self) -> None:
        policy = TurnPolicyEngine()
        positives = ("嗯", "嗯嗯。", "好的", "对对", "行行", "是的", "明白", "了解", "收到", "哦哦")
        for text in positives:
            with self.subTest(text=text):
                self.assertTrue(is_non_interrupting_backchannel(text))
                out = policy.evaluate_barge_in(text)
                self.assertEqual(out.matched_rule_id, "backchannel_filter")
                self.assertTrue(out.block_interruption)

    def test_does_not_block_longer_utterances_or_2_char_substantive_words(self) -> None:
        policy = TurnPolicyEngine()
        longer = ("好的你说", "嗯嗯你说吧", "明白你说吧")
        substantive_2char = ("没有", "不做", "不租", "多少", "哪位", "谁啊", "别打", "挂了", "没货", "有的")
        for text in (*longer, *substantive_2char):
            with self.subTest(text=text):
                self.assertFalse(is_non_interrupting_backchannel(text))
                out = policy.evaluate_barge_in(text)
                self.assertFalse(out.block_interruption)


class GradedCircuitBreakerTests(unittest.TestCase):
    def test_hostile_utterances_trigger_e_hostile_hangup(self) -> None:
        samples = (
            "你这问题好傻逼啊，滚",
            "神经病吧天天打骚扰电话，再打报警投诉你们",
        )
        direct_engine = SkillEngine()
        policy = TurnPolicyEngine(enable_graded_breakers=True)
        policy.mark_opening_delivered()

        for text in samples:
            with self.subTest(text=text):
                self.assertTrue(is_hostile_utterance(text))
                raw_out = direct_engine.evaluate("on_user_asr", {"text": text, "opening_delivered": True})
                self.assertEqual(raw_out.matched_rule_id, "hostile_hangup")
                self.assertTrue(raw_out.should_hangup)
                self.assertIsNone(raw_out.canned_reply)
                self.assertEqual(raw_out.disposition, "E_hostile")

                decision = policy.evaluate_user_turn(text)
                self.assertTrue(decision.should_hangup)
                self.assertIsNone(decision.canned_reply)
                self.assertEqual(decision.disposition, "E_hostile")
                self.assertEqual(decision.matched_skill_id, "hostile_hangup")

        # 工业词汇（滚珠丝杠/滚筒）绝不误判为暴躁「滚」
        self.assertFalse(is_hostile_utterance("我们做滚珠丝杠和滚筒配件的"))

        # 含 12321 子串的手机号/微信号/报价绝不误判为工信部 12321 投诉；明确 12321 举报威胁才熔断
        self.assertFalse(is_hostile_utterance("我手机号是 13812321567，你加微信吧"))
        self.assertFalse(is_hostile_utterance("整套年租报价 12321 元含税"))
        self.assertTrue(is_hostile_utterance("再打我向12321举报投诉你们"))
        self.assertEqual(
            policy.evaluate_user_turn("再打我向12321举报投诉你们").disposition,
            "E_hostile",
        )
        self.assertFalse(
            policy.evaluate_user_turn("我手机号是 13812321567，你加微信吧").should_hangup
        )

    def test_explicit_wrong_number_triggers_apology_and_f_wrong_number(self) -> None:
        samples = (
            "你打错了，我这是私人手机号",
            "没有这个人，你们打错了",
            "不是这家公司",
            "我这是私人电话，不是卖电脑的",
        )
        direct_engine = SkillEngine()
        policy = TurnPolicyEngine(enable_graded_breakers=True)
        policy.mark_opening_delivered()

        for text in samples:
            with self.subTest(text=text):
                self.assertTrue(is_explicit_wrong_number(text))
                raw_out = direct_engine.evaluate("on_user_asr", {"text": text, "opening_delivered": True})
                self.assertEqual(raw_out.matched_rule_id, "wrong_number_hangup")
                self.assertTrue(raw_out.should_hangup)
                self.assertEqual(raw_out.canned_reply, WRONG_NUMBER_APOLOGY_REPLY)
                self.assertEqual(raw_out.disposition, "F_wrong_number")

                decision = policy.evaluate_user_turn(text)
                self.assertTrue(decision.should_hangup)
                self.assertEqual(decision.canned_reply, WRONG_NUMBER_APOLOGY_REPLY)
                self.assertEqual(decision.disposition, "F_wrong_number")
                self.assertEqual(decision.matched_skill_id, "wrong_number_hangup")

        # B2B 正常留联/公司规定不留私人号绝不误触发 F_wrong_number
        contact_replies = (
            "公司规定不方便留私人电话，打400座机吧",
            "微信加我私人电话就行",
            "这是个人手机，微信同号你直接搜",
            "我的私人号码不能留，您发公司邮箱吧",
        )
        for text in contact_replies:
            with self.subTest(contact_text=text):
                self.assertFalse(is_explicit_wrong_number(text))
                d_contact = policy.evaluate_user_turn(text)
                self.assertFalse(d_contact.should_hangup)
                self.assertIsNone(d_contact.disposition)

    def test_soft_business_rejection_injects_attention_without_hangup(self) -> None:
        samples = (
            "我们不做租赁业务的",
            "暂时没兴趣，不需要",
            "我们只卖新机不租",
            "我们只卖新机，不做租赁",
            "我们只做整机销售，不做租赁",
        )
        direct_engine = SkillEngine()
        policy = TurnPolicyEngine(enable_graded_breakers=True)
        policy.mark_opening_delivered()

        for text in samples:
            with self.subTest(text=text):
                self.assertTrue(is_soft_business_rejection(text))
                raw_out = direct_engine.evaluate("on_user_asr", {"text": text, "opening_delivered": True})
                self.assertEqual(raw_out.matched_rule_id, "biz_reject_soft_guide")
                self.assertFalse(raw_out.should_hangup)
                self.assertIsNone(raw_out.canned_reply)
                self.assertEqual(raw_out.inject_attention, BIZ_REJECT_ATTENTION_TEXT)

                decision = policy.evaluate_user_turn(text)
                self.assertFalse(decision.should_hangup)
                self.assertIsNone(decision.canned_reply)
                self.assertEqual(decision.attention_note, BIZ_REJECT_ATTENTION_TEXT)
                self.assertEqual(decision.matched_skill_id, "biz_reject_soft_guide")

    def test_b2b_partial_rejection_never_triggers_soft_rejection_or_hangup(self) -> None:
        """Review Focus #1：部分拒绝/替代型号/起租门槛/费用免除绝不能误触发 biz_reject_soft_guide。"""
        partials = (
            "我们不做 4070，只做 4090，现在有现货",
            "没有 4070 但是有 4090 可以租",
            "不做短租，不过半年以上可以做",
            "没有租赁不过可以先试用",
            "我们不做这个型号，只做高配工作站",
            "外省不租，只做深圳本地",
            "单台不租，最少三台",
            "我们没有这个型号，只有工作站高配版",
            "深圳同城包送，不需要另外加钱",
            "免押金不需要担保",
            "地址先不用了，你先把配置单发微信",
        )
        direct_engine = SkillEngine()
        policy = TurnPolicyEngine(enable_graded_breakers=True)
        policy.mark_opening_delivered()

        for text in partials:
            with self.subTest(text=text):
                self.assertFalse(is_soft_business_rejection(text))
                raw_out = direct_engine.evaluate("on_user_asr", {"text": text, "opening_delivered": True})
                self.assertIsNone(raw_out.matched_rule_id)
                self.assertFalse(raw_out.should_hangup)
                self.assertIsNone(raw_out.inject_attention)

                decision = policy.evaluate_user_turn(text)
                self.assertFalse(decision.should_hangup)
                self.assertIsNone(decision.canned_reply)
                self.assertIsNone(decision.attention_note)
                self.assertIsNone(decision.disposition)

    def test_default_turn_policy_enables_graded_breakers_and_supports_disable_override(self) -> None:
        # Task 3：默认 enable_graded_breakers=True，明确打错号 0ms 触发 wrong_number_hangup
        default_policy = TurnPolicyEngine(supplier_short="优易")
        default_policy.mark_opening_delivered()
        d_default = default_policy.evaluate_user_turn("你打错了，不是这家公司")
        self.assertTrue(d_default.should_hangup)
        self.assertEqual(d_default.canned_reply, WRONG_NUMBER_APOLOGY_REPLY)
        self.assertEqual(d_default.disposition, "F_wrong_number")

        # 显式 enable_graded_breakers=False 可整体关闭分级熔断
        disabled_policy = TurnPolicyEngine(supplier_short="优易", enable_graded_breakers=False)
        disabled_policy.mark_opening_delivered()
        d_disabled = disabled_policy.evaluate_user_turn("你打错了，不是这家公司")
        self.assertFalse(d_disabled.should_hangup)
        self.assertIsNone(d_disabled.canned_reply)

        # 关闭分级熔断时，显式 skill_overrides 启用单条规则仍可生效
        override_enable_policy = TurnPolicyEngine(
            supplier_short="优易",
            enable_graded_breakers=False,
            skill_overrides={"wrong_number_hangup": {"enabled": True}},
        )
        override_enable_policy.mark_opening_delivered()
        d_override = override_enable_policy.evaluate_user_turn("你打错了，不是这家公司")
        self.assertTrue(d_override.should_hangup)
        self.assertEqual(d_override.canned_reply, WRONG_NUMBER_APOLOGY_REPLY)
        self.assertEqual(d_override.disposition, "F_wrong_number")

        # 默认开启时，显式 skill_overrides 关闭单条规则可放行至 LLM
        override_disable_policy = TurnPolicyEngine(
            supplier_short="优易",
            skill_overrides={"wrong_number_hangup": {"enabled": False}},
        )
        override_disable_policy.mark_opening_delivered()
        d_off = override_disable_policy.evaluate_user_turn("你打错了，不是这家公司")
        self.assertFalse(d_off.should_hangup)
        self.assertIsNone(d_off.canned_reply)

    def test_legacy_hello_ladder_opening_and_call_state_sync_preserved(self) -> None:
        state = CallState()
        policy = TurnPolicyEngine(
            supplier_short="优易电脑租赁",
            buyer_short="深圳觅拓",
            biz_short="工作站租赁",
            call_state=state,
            enable_graded_breakers=True,
        )

        # 1) 未开场首声「喂」-> 播开场白，hello_streak=1 并同步到 CallState
        d0 = policy.evaluate_user_turn("喂。")
        self.assertEqual(d0.canned_reply, policy.opening_line)
        self.assertTrue(state.opening_delivered)
        self.assertEqual(state.hello_streak, 1)

        # 2) 已开场第 2 次「喂」-> 轻应二 + boost_volume
        d1 = policy.evaluate_user_turn("喂？")
        self.assertEqual(d1.canned_reply, HELLO_STEP2_REPLY)
        self.assertTrue(d1.boost_volume)
        self.assertEqual(state.hello_streak, 2)

        # 3) 已开场思考口癖「嗯。」-> skip_turn 且清零 hello_streak
        d_ack = policy.evaluate_user_turn("嗯。")
        self.assertTrue(d_ack.skip_turn)
        self.assertEqual(state.hello_streak, 0)

        # 4) 清零后重新连续 3 次「喂」-> step1 -> step2 -> step3 转微信挂断
        self.assertEqual(policy.evaluate_user_turn("喂").canned_reply, HELLO_STEP1_REPLY)
        self.assertEqual(policy.evaluate_user_turn("喂").canned_reply, HELLO_STEP2_REPLY)
        d3 = policy.evaluate_user_turn("喂喂")
        self.assertEqual(d3.canned_reply, HELLO_STEP3_WECHAT_HANGUP)
        self.assertTrue(d3.should_hangup)
        self.assertEqual(state.hello_streak, 3)

        # 5) 实质问答清零 hello_streak
        d_sub = policy.evaluate_user_turn("4070 有两台现货，月租 1200。")
        self.assertIsNone(d_sub.canned_reply)
        self.assertFalse(d_sub.should_hangup)
        self.assertEqual(state.hello_streak, 0)


class CallSettingsAndCallStateFoundationTests(unittest.TestCase):
    def test_default_constants_and_env_parsing(self) -> None:
        self.assertEqual(OPENING_LEAD_SILENCE_S, 0.8)
        self.assertEqual(BARGE_IN_GUARD_S, 2.0)
        self.assertEqual(BACKCHANNEL_MAX_CHARS, 2)
        self.assertEqual(VAD_TIMEOUT_S, 0.25)

        with patch.dict(
            os.environ,
            {
                "VOICE_OPENING_LEAD_SILENCE_S": "0.5",
                "VOICE_BARGE_IN_GUARD_S": "1.6",
                "VOICE_BACKCHANNEL_MAX_CHARS": "3",
                "VOICE_VAD_TIMEOUT_S": "0.35",
            },
            clear=False,
        ):
            settings = CallSettings.from_env()
            self.assertEqual(settings.opening_lead_silence_s, 0.5)
            self.assertEqual(settings.barge_in_guard_s, 1.6)
            self.assertEqual(settings.backchannel_max_chars, 3)
            self.assertEqual(settings.vad_timeout_s, 0.35)

        # 非法环境变量安全回落默认常量
        with patch.dict(
            os.environ,
            {
                "VOICE_OPENING_LEAD_SILENCE_S": "bad",
                "VOICE_BARGE_IN_GUARD_S": "bad",
                "VOICE_BACKCHANNEL_MAX_CHARS": "bad",
                "VOICE_VAD_TIMEOUT_S": "bad",
            },
            clear=False,
        ):
            fallback = CallSettings.from_env()
            self.assertEqual(fallback.opening_lead_silence_s, 0.8)
            self.assertEqual(fallback.barge_in_guard_s, 2.0)
            self.assertEqual(fallback.backchannel_max_chars, 2)
            self.assertEqual(fallback.vad_timeout_s, 0.25)

    def test_call_state_single_consumption_pending_attention(self) -> None:
        state = CallState()
        self.assertIsNone(state.pending_attention)
        self.assertIsNone(state.last_disposition)
        self.assertFalse(state.canned_played_this_turn)

        state.pending_attention = BIZ_REJECT_ATTENTION_TEXT
        self.assertEqual(state.take_pending_attention(), BIZ_REJECT_ATTENTION_TEXT)
        self.assertIsNone(state.pending_attention)
        self.assertIsNone(state.take_pending_attention())


if __name__ == "__main__":
    unittest.main()
