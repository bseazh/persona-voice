"""Hot-plug Markdown prompt pack & clean_mode="none" (zero-regex) tests."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path


class TestHotplugPromptPacks(unittest.TestCase):
    def test_load_spoken_style_pack_reads_markdown_dynamically(self):
        from services.conversation.prompt_builder import load_spoken_style_pack

        text = load_spoken_style_pack("spoken_base")
        self.assertIn("真人口语与临场表达", text)
        self.assertIn("状态推进与情绪承接", text)
        self.assertIn("干脆收尾与纯净输出", text)
        self.assertIn("一三七", text)
        self.assertIn("嗯嗯", text)
        # 2026-12-31 Wave 4：三种坏案例各一条通用规则（dev 集 10/09 号台词本）
        self.assertIn("一句话带过", text)
        self.assertIn("嘴里能念出来", text)
        self.assertIn("一句完整的话", text)
        self.assertLessEqual(len(text), 800)

        # Hot-plug: editing/creating a custom .md pack takes effect immediately without touching Python
        with tempfile.TemporaryDirectory() as tmp:
            custom = Path(tmp) / "custom_pack.md"
            custom.write_text("说话方式：只说一句极短大白话。\n", encoding="utf-8")
            loaded = load_spoken_style_pack("custom_pack", packs_dir=Path(tmp))
            self.assertIn("只说一句极短大白话", loaded)

    def test_de_robotize_clean_mode_none_skips_all_regex_rewrites(self):
        from services.conversation.de_robotize import de_robotize_text

        raw = "请问贵司烦请告知一下。（停顿）\n第一行"
        out_none, hits_none = de_robotize_text(raw, domain="generic", clean_mode="none")
        self.assertEqual(out_none, raw, "clean_mode='none' 必须零正则改写，保留 LLM 原始口语输出")
        self.assertEqual(hits_none, [])

        out_min, hits_min = de_robotize_text(raw, domain="generic", clean_mode="minimal")
        self.assertNotIn("（停顿）", out_min)
        self.assertNotIn("\n", out_min)
        self.assertIn("贵司", out_min, "clean_mode='minimal' 只清舞台说明和换行，不做口癖替换")
        self.assertTrue(hits_min)

    def test_intake_generates_yunfu_style_persona_markdown_for_known_and_unknown_scenarios(self):
        from services.task.main_agent import parse_requirement_universal

        # 1) 已知档案（工作站双档）自动生成规范 Markdown 人设
        res_known = parse_requirement_universal(
            "帮我在深圳找塔式工作站租赁，低配版4070两台和高配版4090一台，问现货和月租",
            mode="offline",
        )
        md = res_known.persona_markdown
        self.assertIn("style_pack: spoken_base", md)
        self.assertIn("clean_mode: none", md)
        for heading in ("## 个人与公司背景", "## 目标设定与业务流程", "## 我方已知底牌", "## 沟通边界与防幻觉"):
            self.assertIn(heading, md)
        self.assertIn("4070", md)
        self.assertIn("4090", md)

        # 2) 未知新行业（非工作站）同样自动产出规范 Markdown 人设
        res_new = parse_requirement_universal(
            "帮我联系北京的展台搭建供应商，需要36平米木结构展台，问报价和搭建工期",
            mode="offline",
        )
        self.assertIn("## 个人与公司背景", res_new.persona_markdown)
        self.assertIn("## 沟通边界与防幻觉", res_new.persona_markdown)
        self.assertIn("展台", res_new.persona_markdown)

    def test_parse_persona_markdown_and_build_brain_prompt_supports_yunfu_and_custom_md(self):
        from services.task.main_agent import parse_persona_markdown
        from services.conversation.prompt_builder import build_chat_brain_prompt_from_markdown

        yunfu_md = (
            "---\n"
            "persona_id: outbound_sales_demo\n"
            "style_pack: spoken_base\n"
            "clean_mode: none\n"
            "---\n\n"
            "## 个人背景\n"
            "你是某大模型外呼机器人销售顾问，姓李。\n\n"
            "## 业务流程\n"
            "### 开场定位\n"
            "您好，我是智能外呼顾问，请问{{supplier_short}}这边方便聊一分钟吗？\n\n"
            "## 防幻觉与引导规则\n"
            "不编造价格与承诺，不确定时引导加微信发资料。\n"
        )
        parsed = parse_persona_markdown(yunfu_md)
        self.assertEqual(parsed["persona_id"], "outbound_sales_demo")
        self.assertEqual(parsed["style_pack"], "spoken_base")
        self.assertEqual(parsed["clean_mode"], "none")
        self.assertIn("个人背景", parsed["sections"])
        self.assertIn("防幻觉与引导规则", parsed["sections"])
        self.assertIn("您好，我是智能外呼顾问", parsed["opening_template"])

        brain_prompt = build_chat_brain_prompt_from_markdown(yunfu_md, supplier_short="张总")
        self.assertIn("张总", brain_prompt)
        self.assertNotIn("{{supplier_short}}", brain_prompt)
        self.assertIn("真人口语与临场表达", brain_prompt)
        self.assertIn("状态推进与情绪承接", brain_prompt)


if __name__ == "__main__":
    unittest.main()
