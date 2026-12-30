"""代码级回合策略状态机 + 0ms 机器人腔替换 + 全量具体事实快照单测。"""
from __future__ import annotations

import tempfile
from pathlib import Path
import unittest

from services.ledger.goal_manager.ledger import GoalLedger
from services.task.main_agent import compile_call_tasks, parse_requirement_universal
from services.conversation.de_robotize import (
    PhraseFrequencyTracker,
    char_bigram_jaccard,
    de_robotize_text,
)
from services.conversation.prompt_builder import build_chat_brain_prompt
from services.conversation.rules import (
    HELLO_STEP3_WECHAT_HANGUP,
    INTERRUPTED_TAG,
    TurnPolicyEngine,
    format_turn_text_with_interruption,
)


class TurnPolicyEngineTests(unittest.TestCase):
    def test_pre_opening_first_hello_triggers_active_opening(self) -> None:
        """R2 复盘验收① + R8 参数化：未开场首声「喂」→ 主动完成开场（零硬编码人设）。"""
        eng = TurnPolicyEngine(supplier_short="广州智租", biz_short="工作站出租")
        self.assertEqual(
            eng.opening_line,
            "喂您好，是广州智租那边吧？您好，想跟您咨询下业务。",
        )
        d = eng.evaluate_user_turn("喂。")
        self.assertEqual(d.canned_reply, eng.opening_line)
        self.assertFalse(d.should_hangup)
        self.assertFalse(d.boost_volume)
        self.assertTrue(eng.opening_delivered)

    def test_injected_buyer_identity_flows_into_opening(self) -> None:
        """R8：buyer_short 由外部从 CallTaskSpec.buyer_identity 注入后进入开场句。"""
        eng = TurnPolicyEngine(supplier_short="优易电脑租赁", buyer_short="深圳觅拓机器人采购")
        eng.opening_line = eng._default_opening_line()
        self.assertEqual(
            eng.opening_line,
            "喂您好，是优易电脑租赁那边吧？我是深圳觅拓机器人采购，想问下业务的事。",
        )

    def test_pre_opening_substantive_turn_marks_opening_delivered(self) -> None:
        """对方第一句是实质内容（哪位啊/什么事）→ 走 LLM 且开场视为已完成。"""
        eng = TurnPolicyEngine()
        d = eng.evaluate_user_turn("哪位啊？什么事？")
        self.assertIsNone(d.canned_reply)
        self.assertTrue(eng.opening_delivered)

    def test_post_opening_hello_ladder(self) -> None:
        """R9 迭代：第 1/2 次「喂」极短物理轻应；第 3 次线路故障挂断。"""
        eng = TurnPolicyEngine(supplier_short="广州智租")
        eng.evaluate_user_turn("喂")  # 未开场首声 → 主动开场（streak=1）
        d1 = eng.evaluate_user_turn("喂")
        # streak=1 → 2：轻应二 + 提音量
        self.assertEqual(d1.canned_reply, "哎，听得到，您说。")
        self.assertTrue(d1.boost_volume)
        self.assertFalse(d1.should_hangup)
        self.assertEqual(d1.hello_streak, 2)

        d2 = eng.evaluate_user_turn("喂喂？能听到吗？")
        self.assertEqual(d2.canned_reply, HELLO_STEP3_WECHAT_HANGUP)
        self.assertTrue(d2.should_hangup)

    def test_mark_opening_delivered_skips_canned_opening(self) -> None:
        """callee 未先开口时 agent.py 预缓存直播开场，需手动标记防二次播报。"""
        eng = TurnPolicyEngine()
        eng.mark_opening_delivered()
        d = eng.evaluate_user_turn("喂")
        # R9：已开场后第 1 次「喂」极短物理轻应。
        self.assertEqual(d.canned_reply, "哎，在的。")
        self.assertEqual(d.hello_streak, 1)

    def test_substantive_turn_resets_hello_and_applies_interrupt_rules(self) -> None:
        """R8：打断 ≤1 次零指令；≥2 次仅一句极轻提示。"""
        eng = TurnPolicyEngine()
        eng.evaluate_user_turn("喂")
        eng.note_assistant_outcome(interrupted=True)
        d_int1 = eng.evaluate_user_turn("你说啥事？")
        self.assertIsNone(d_int1.canned_reply)
        self.assertEqual(d_int1.hello_streak, 0)
        self.assertIsNone(d_int1.interruption_directive, "R8 打断 1 次不注入任何指令")

        eng.note_assistant_outcome(interrupted=True)
        d_int2 = eng.evaluate_user_turn("等会我刚没听清，我先跟你说")
        self.assertIsNone(d_int2.interruption_directive, "主脑主导模式下连续打断由档案准则承担，代码不再注入指令")
        self.assertEqual(d_int2.interruption_streak, 2)

        eng.note_assistant_outcome(interrupted=False)
        d_clean = eng.evaluate_user_turn("4070 有现货")
        self.assertIsNone(d_clean.interruption_directive)

    def test_interrupted_history_marker(self) -> None:
        marked = format_turn_text_with_interruption("我是深圳觅拓机", interrupted=True)
        self.assertIn(INTERRUPTED_TAG, marked)
        unmarked = format_turn_text_with_interruption("我是深圳觅拓小陈。", interrupted=False)
        self.assertNotIn(INTERRUPTED_TAG, unmarked)


class DeRobotizeAndFactsTests(unittest.TestCase):
    def test_zero_ms_robotic_rewrite_and_tracker(self) -> None:
        raw = "您好，请问这边是广州智租吗？我这边是智能询价助手，好的，我记一下，烦请告知贵司报价。"
        # 默认 minimal 模式不做嘴替词改写，只剥离舞台说明与换行。
        minimal_out, minimal_hits = de_robotize_text("您好（停顿）\n贵司这边方便吗？")
        self.assertNotIn("（停顿）", minimal_out)
        self.assertNotIn("\n", minimal_out)
        self.assertIn("贵司", minimal_out)
        self.assertIn("舞台说明括号", minimal_hits)

        # 归档 legacy 模式显式开启时仍支持历史词表替换与频次追踪。
        cleaned, hits = de_robotize_text(raw, clean_mode="legacy")
        self.assertNotIn("请问这边是", cleaned)
        self.assertNotIn("我这边是", cleaned)
        self.assertNotIn("贵司", cleaned)
        self.assertNotIn("记一下", cleaned)
        self.assertGreaterEqual(len(hits), 4)

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "freq.json"
            tr = PhraseFrequencyTracker(path=p)
            tr.record_turn(raw, hits=hits)
            self.assertTrue(p.exists())

    def test_bigram_jaccard_detects_self_repeat(self) -> None:
        self.assertGreater(
            char_bigram_jaccard("哎能听到，您这边做工作站租赁吗？", "哎能听到，您这边做工作站租赁吗？"),
            0.9,
        )
        self.assertLess(
            char_bigram_jaccard("嗯嗯，那 4070 现在有现机吗？", "行呀，微信搜我这手机号就行。"),
            0.2,
        )

    def test_full_facts_not_truncated_at_24_chars(self) -> None:
        intake = parse_requirement_universal(
            "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价，问现货和月租。",
            mode="offline",
        )
        task = compile_call_tasks(intake.spec)[0]
        prompt = build_chat_brain_prompt(task)
        self.assertIn("深圳南山", prompt, "底牌不得再被 24 字截断丢掉交付与专票信息")
        self.assertIn("专票", prompt)
        self.assertNotIn("小陈", prompt)
        self.assertNotIn("李工", prompt)


if __name__ == "__main__":
    unittest.main()
