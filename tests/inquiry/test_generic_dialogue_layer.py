"""云蝠基准 Task 1：通用电话对话核心层与采购业务叠加层的行为等价拆分。

锁定三个接口契约（全部走公开接口，不读源码）：
1. ``prompt_builder``：``SPOKEN_STYLE`` 拆为 ``SPOKEN_STYLE_CORE`` +
   ``SPOKEN_STYLE_PROCUREMENT_EXAMPLES``，拼接结果与原常量逐字一致，且核心层
   不含 4070/4090/觅拓/工作站/配置单等采购词；
2. ``de_robotize``：``ROBOTIC_RULES`` 拆为 ``GENERIC_ROBOTIC_RULES`` +
   ``PROCUREMENT_ROBOTIC_RULES``（保持原顺序与全集），
   ``de_robotize_text(domain="generic")`` 不注入采购专属替换词；
3. ``rules.TurnPolicyEngine(domain=...)``：procurement 默认行为不变，
   generic 模式第 3 次连喂改为通用礼貌收尾并跳过采购/租赁软拒绝词表。
"""
from __future__ import annotations

from collections import Counter
import unittest

from services.conversation import de_robotize as dz
from services.conversation import prompt_builder as pb
from services.conversation.de_robotize import de_robotize_text
from services.conversation.rules import (
    BIZ_REJECT_ATTENTION_TEXT,
    HELLO_STEP3_WECHAT_HANGUP,
    TurnPolicyEngine,
)


class TestGenericDialogueLayer(unittest.TestCase):
    def test_spoken_style_core_has_no_procurement_leakage_and_preserves_full(self):
        self.assertTrue(pb.SPOKEN_STYLE.startswith(pb.SPOKEN_STYLE_CORE))
        for banned in ("4070", "4090", "觅拓", "工作站", "配置单"):
            self.assertNotIn(banned, pb.SPOKEN_STYLE_CORE)

    def test_spoken_style_is_exact_concatenation_of_core_and_procurement(self):
        """SPOKEN_STYLE 必须恰好等于 CORE + PROCUREMENT_EXAMPLES 的逐字拼接。"""
        self.assertTrue(pb.SPOKEN_STYLE_CORE)
        self.assertTrue(pb.SPOKEN_STYLE_PROCUREMENT_EXAMPLES)
        self.assertEqual(
            pb.SPOKEN_STYLE,
            pb.SPOKEN_STYLE_CORE + pb.SPOKEN_STYLE_PROCUREMENT_EXAMPLES,
        )

    def test_de_robotize_generic_vs_procurement_parity(self):
        raw = "请问贵司这边，智能询价助手稍后用这个号加您微信，针对对应款烦请告知。"
        proc_out, _ = de_robotize_text(raw)
        self.assertIn("采购小陈", proc_out)
        self.assertIn("替换型号", proc_out)

        gen_out, _ = de_robotize_text(raw, domain="generic")
        self.assertNotIn("采购小陈", gen_out)
        self.assertNotIn("工作微信", gen_out)
        self.assertNotIn("替换型号", gen_out)
        self.assertIn("你们", gen_out)
        self.assertIn("麻烦说下", gen_out)

    def test_robotic_rules_split_preserves_full_set_and_relative_order(self):
        """ROBOTIC_RULES 全集与原相对顺序都不变：通用/采购各自保持原子序列。"""
        merged_tags = [r[2] for r in dz.ROBOTIC_RULES]
        generic_tags = [r[2] for r in dz.GENERIC_ROBOTIC_RULES]
        proc_tags = [r[2] for r in dz.PROCUREMENT_ROBOTIC_RULES]
        # 全集不丢不重（按 (pattern, repl, tag) 归一比较，编译后的正则对象不相等）。
        norm = lambda rules_seq: tuple((r[0].pattern, r[1], r[2]) for r in rules_seq)
        self.assertEqual(
            Counter(norm(dz.ROBOTIC_RULES)),
            Counter(norm(dz.GENERIC_ROBOTIC_RULES) + norm(dz.PROCUREMENT_ROBOTIC_RULES)),
        )
        # 各自保持原相对顺序。
        generic_tag_set = set(generic_tags)
        proc_tag_set = set(proc_tags)
        self.assertEqual([t for t in merged_tags if t in generic_tag_set], generic_tags)
        self.assertEqual([t for t in merged_tags if t in proc_tag_set], proc_tags)
        self.assertFalse(generic_tag_set & proc_tag_set)

    def test_procurement_robotic_rules_are_the_domain_specific_four(self):
        self.assertEqual(len(dz.PROCUREMENT_ROBOTIC_RULES), 4)
        joined_patterns = "".join(r[0].pattern for r in dz.PROCUREMENT_ROBOTIC_RULES)
        for keyword in ("对应款", "真人跟您沟通", "用这个号加您", "智能询价助手"):
            self.assertIn(keyword, joined_patterns)

    def test_procurement_default_third_hello_reply_unchanged(self):
        """procurement 默认路径：第 3 次连喂仍是转微信话术 + 挂断（行为等价锁定）。"""
        engine = TurnPolicyEngine()
        engine.mark_opening_delivered()
        engine.evaluate_user_turn("喂")
        engine.evaluate_user_turn("喂喂")
        d3 = engine.evaluate_user_turn("喂？")
        self.assertTrue(d3.should_hangup)
        self.assertEqual(d3.canned_reply, HELLO_STEP3_WECHAT_HANGUP)

    def test_turn_policy_generic_domain_contains_no_procurement_leakage(self):
        engine = TurnPolicyEngine(domain="generic")
        engine.mark_opening_delivered()
        engine.evaluate_user_turn("喂")
        engine.evaluate_user_turn("喂喂")
        d3 = engine.evaluate_user_turn("喂？")
        self.assertTrue(d3.should_hangup)
        self.assertNotIn("同事", d3.canned_reply or "")
        self.assertNotIn("工作微信", d3.canned_reply or "")
        self.assertNotIn("采购", d3.canned_reply or "")

    def test_generic_domain_skips_procurement_soft_reject_wordlist(self):
        """租赁软拒绝词表只在 procurement 默认路径注入注意力；generic 跳过。"""
        text = "我们不租这类设备"
        proc_decision = TurnPolicyEngine().evaluate_user_turn(text)
        self.assertEqual(proc_decision.attention_note, BIZ_REJECT_ATTENTION_TEXT)

        gen_decision = TurnPolicyEngine(domain="generic").evaluate_user_turn(text)
        self.assertIsNone(gen_decision.attention_note)
        self.assertIsNone(gen_decision.matched_skill_id)


if __name__ == "__main__":
    unittest.main()
