import unittest
from services.conversation.prompt_builder import render_opening_text


class TestOpeningTemplateFallback(unittest.TestCase):
    def test_supports_single_and_double_brace_variables(self):
        out = render_opening_text(
            "你好，请问是{{supplier_short}}吗？我是{buyer_identity}，找{{contact_name}}。",
            {"supplier_short": "华通算力", "buyer_identity": "采购小李", "contact_name": "王总"},
        )
        self.assertEqual(out, "你好，请问是华通算力吗？我是采购小李，找王总。")

    def test_empty_supplier_short_smooths_awkward_question(self):
        out = render_opening_text(
            "你好，请问是{supplier_short}吗？",
            {"supplier_short": ""},
        )
        self.assertNotIn("{", out)
        self.assertNotIn("}", out)
        self.assertNotIn("请问是吗", out)
        self.assertTrue(len(out) >= 6)

    def test_empty_contact_and_surname_leaves_zero_placeholders_or_broken_clauses(self):
        out = render_opening_text(
            "您好，我是{{caller_surname}}先生，想找{{contact_name}}咨询工作站租赁。",
            {"caller_surname": "", "contact_name": ""},
        )
        self.assertNotIn("{", out)
        self.assertNotIn("}", out)
        self.assertNotIn("我是先生", out)
        self.assertNotIn("想找咨询", out)
        self.assertIn("工作站租赁", out)

    def test_unknown_placeholders_are_never_leaked(self):
        out = render_opening_text(
            "您好，{{unknown_var}}这边想问一下{another_missing}报价。",
            {},
        )
        self.assertNotIn("{", out)
        self.assertNotIn("}", out)
        self.assertIn("报价", out)

    def test_dropping_empty_contact_clause_leaves_no_dangling_trailing_comma(self):
        """锁定现状：空联系人小句摘掉后，句尾不悬着逗号（这段文本直接进 TTS）。"""
        out = render_opening_text(
            "你好，请问是{supplier_short}吗？我是{buyer_identity}，找{contact_name}。",
            {"supplier_short": "优易电脑租赁", "buyer_identity": "小李", "contact_name": ""},
        )
        self.assertNotIn("{", out)
        self.assertNotIn("}", out)
        self.assertFalse(out.endswith(("，", "、", "；", ",")))
        self.assertIn("我是小李", out)

    def test_bare_surname_without_honorific_drops_broken_identity_clause(self):
        """人工模板没有称谓后缀时，空姓氏也要把「我是{caller_surname}」整句摘干净。"""
        out = render_opening_text(
            "您好，我是{caller_surname}，想咨询工作站租赁。",
            {"caller_surname": ""},
        )
        self.assertNotIn("{", out)
        self.assertNotIn("}", out)
        self.assertNotIn("我是，", out)
        self.assertIn("想咨询工作站租赁", out)

    def test_malformed_brace_runs_never_reach_tts_text(self):
        """畸形花括号连写剥除后不允许残留任何 { 或 }（绝对不进 TTS 文本）。"""
        out = render_opening_text(
            "您好{{{name}，想问报价。",
            {"name": "X"},
        )
        self.assertNotIn("{", out)
        self.assertNotIn("}", out)
        self.assertIn("您好", out)
        self.assertIn("想问报价", out)

    def test_unknown_placeholder_in_identity_question_smooths_like_empty(self):
        """2026-12-31：未知占位符名（手写模板错名/新变量）按空值平滑，绝不漏出「请问是吗？」。"""
        out = render_opening_text("你好，请问是{mystery}吗？", {})
        self.assertNotIn("{", out)
        self.assertNotIn("}", out)
        self.assertNotIn("请问是吗", out)
        self.assertTrue(len(out) >= 6)

    def test_unknown_placeholder_in_self_intro_and_find_clause_smooths(self):
        out = render_opening_text("我是{name}，想找{target}聊一下。", {})
        self.assertNotIn("{", out)
        self.assertNotIn("}", out)
        self.assertNotIn("我是，", out)
        self.assertNotIn("找聊", out)
        self.assertTrue(len(out) >= 4)

    def test_known_nonempty_values_still_render_verbatim(self):
        out = render_opening_text(
            "你好，请问是{mystery}吗？我是{buyer_identity}。",
            {"buyer_identity": "觅拓采购"},
        )
        self.assertIn("我是觅拓采购", out)
        self.assertNotIn("请问是吗", out)
