"""档案准则与偏好单测（brain-led 第 1 步 / 1.1、1.2）。

钉住三件事：
1. 档案字段：guidelines / preferences / knowledge_base 进 PromptConfig，
   经 CallTaskSpec 编译不丢失（CallTaskSpec 禁多余字段，没进 schema 就会被悄悄丢掉）；
2. 改档案不动 Python：改一条准则的 do、改一个偏好，重新校验即生效；
3. 字数预算（spec D1，工程侧验收）：整通不变块（静态头 + 始终准则 + 偏好）
   ≤ 1200 字；状态类准则单条 ≤ 60 字（每轮最多带一条，与通话情况一起控制在
   每轮 400 字预算内，通话情况本身的预算由 1.4 的实现钉）。

渲染格式是 T1-B 提示词渲染必须遵守的契约：始终/情境准则逐条
``- {when}→{do}``，偏好渲染成一段大白话。
"""
from __future__ import annotations

import json
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pydantic

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.task.main_agent import compile_call_tasks, load_profile  # noqa: E402
from services.task.schemas.prompt_config import (  # noqa: E402
    GUIDELINE_ON_VALUES,
    Guideline,
    PromptConfig,
    PromptPreferences,
)

PROFILE_PATH = ROOT / "services" / "task" / "profiles" / "workstation_rental_dual.json"

# 与 T1-B 提示词渲染一致的契约格式（预算按这个口径量）。
def render_always_guidelines(config: PromptConfig) -> str:
    return "\n".join(f"- {g.when}→{g.do}" for g in config.guidelines_for("always"))


def render_preferences(preferences: PromptPreferences) -> str:
    return (
        "偏好：闲聊点到为止，先接一句再说事；"
        f"同一问题最多追问 {preferences.follow_up_limit} 次；"
        "自然和问全冲突时自然优先；不主动说是哪家，问了如实答"
    )


def static_head(prompt: str) -> str:
    """静态头 = 提示词里准则块之前的身份/标的/底牌/底线四行（整通不变）。"""
    marker = "\n\n【真人电话沟通准则】"
    return prompt.split(marker)[0]


class GuidelineSchemaTests(unittest.TestCase):
    def test_on_values_are_the_six_turn_control_states(self) -> None:
        self.assertEqual(
            set(GUIDELINE_ON_VALUES),
            {"always", "opening", "interrupted", "silent", "thinking", "time_low"},
        )

    def test_guideline_rejects_unknown_on(self) -> None:
        with self.assertRaises(pydantic.ValidationError):
            Guideline(id="x", on=" whenever ", when="w", do="d")

    def test_guidelines_for_filters_by_state(self) -> None:
        config = PromptConfig(guidelines=[
            Guideline(id="a", on="always", when="w", do="d1"),
            Guideline(id="o", on="opening", when="w", do="d2"),
            Guideline(id="i", on="interrupted", when="w", do="d3"),
        ])
        self.assertEqual([g.id for g in config.guidelines_for("always")], ["a"])
        self.assertEqual([g.id for g in config.guidelines_for("opening")], ["o"])
        self.assertEqual(config.guidelines_for("silent"), [])

    def test_preferences_defaults_match_plan(self) -> None:
        prefs = PromptPreferences()
        self.assertEqual(prefs.small_talk, "touch_only")
        self.assertEqual(prefs.follow_up_limit, 1)
        self.assertEqual(prefs.when_conflict, "natural_first")
        self.assertEqual(prefs.identity, "only_when_asked")

    def test_new_fields_survive_call_task_compilation(self) -> None:
        """CallTaskSpec 禁多余字段：新字段必须进 PromptConfig 才不会被悄悄丢掉。"""
        task = compile_call_tasks(load_profile("workstation_rental_dual"))[0]
        config = task.prompt_config
        self.assertIsNotNone(config)
        self.assertTrue(config.guidelines, "准则必须随编译存活")
        self.assertTrue(config.knowledge_base is False)


class DualProfileTests(unittest.TestCase):
    """准则表初稿【待提出人过目】——钉住结构与预算，措辞改了这里会提醒同步。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.raw = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
        cls.config = cls.raw["prompt_config"]

    def test_guideline_table_shape(self) -> None:
        guidelines = self.config["guidelines"]
        self.assertEqual(len(guidelines), 19, "14 条 always + 5 条状态类（评审 P1 补齐后）")
        ids = [g["id"] for g in guidelines]
        self.assertEqual(len(set(ids)), len(ids), "准则 id 不得重复")
        for g in guidelines:
            self.assertTrue(g["when"], f"{g['id']} 缺 when")
            self.assertTrue(g["do"], f"{g['id']} 缺 do")

    def test_hard_requirements_survive_consolidation(self) -> None:
        """评审 P1 钉子：并表时容易丢的 5 处硬要求必须还在准则表里。"""
        blob = json.dumps(self.config["guidelines"], ensure_ascii=False)
        for needle in (
            "付款后X天到",       # 交期口径，不说下单锁单
            "现机",              # 现货/现机防听错
            "不念中文数字",      # 显卡型号读法
            "绝不重念开场白",    # 被打断不从头重念（R8 实测失败模式）
            "内部评估",          # 套预算应对
            "走对公",            # 催定金应对
        ):
            self.assertIn(needle, blob, f"硬要求丢失：{needle}")

    def test_profile_preferences_and_knowledge_base(self) -> None:
        self.assertEqual(self.config["preferences"]["follow_up_limit"], 1)
        self.assertEqual(self.config["preferences"]["when_conflict"], "natural_first")
        self.assertFalse(self.config["knowledge_base"], "N7：工作站租赁不声明知识库")

    def test_editing_a_guideline_needs_no_python(self) -> None:
        """改档案里一条准则、一个偏好，只动 JSON 就能被 schema 读到。"""
        raw = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
        raw["prompt_config"]["guidelines"][0]["do"] = "（测试改写）先接一句再说"
        raw["prompt_config"]["preferences"]["follow_up_limit"] = 2
        config = PromptConfig.model_validate(raw["prompt_config"])
        self.assertEqual(config.guidelines[0].do, "（测试改写）先接一句再说")
        self.assertEqual(config.preferences.follow_up_limit, 2)

    def test_static_budget_under_1200(self) -> None:
        """spec D1：整通不变块 ≤ 1200 字。

        口径 = 开关打开后渲染出的整份系统提示词实测长度（静态头 + 偏好 +
        始终准则 + 拼接换行），不给拼接口径留偏差空间。
        """
        import os

        from services.conversation.prompt_builder import build_chat_brain_prompt

        task = compile_call_tasks(load_profile("workstation_rental_dual"))[0]
        with patch.dict(os.environ, {"VOICE_BRAIN_LED": "1"}):
            total = len(build_chat_brain_prompt(task))
        self.assertLessEqual(total, 1200, f"整通不变块超预算：{total} 字")

    def test_state_guidelines_are_short(self) -> None:
        """状态类每轮最多带一条：单条（含 when→do）必须短，给通话情况留预算。"""
        task = compile_call_tasks(load_profile("workstation_rental_dual"))[0]
        for g in task.prompt_config.guidelines:
            if g.on == "always":
                continue
            line = f"- {g.when}→{g.do}"
            self.assertLessEqual(len(line), 60, f"{g.id} 状态准则过长：{len(line)} 字")


class OpeningAndWordingTuningTests(unittest.TestCase):
    """开场确认公司名 + 简称型号 + 静态预算约束。"""

    def test_workstation_dual_opening_is_short_company_confirmation(self) -> None:
        from services.conversation.prompt_builder import render_opening_template

        task = compile_call_tasks(load_profile("workstation_rental_dual"))[0]
        rendered = render_opening_template(task)
        self.assertEqual(rendered, "你好，请问是优易电脑租赁吗？")
        self.assertLessEqual(len(rendered), 16)
        self.assertNotIn("{supplier_short}", rendered)
        self.assertNotIn("{supplier_name}", rendered)

    def test_plc_replacement_opening_is_concise_company_confirmation(self) -> None:
        from services.conversation.prompt_builder import render_opening_template
        from services.task.schemas import SupplierRef

        spec = load_profile("plc_replacement")
        task = compile_call_tasks(
            spec,
            [SupplierRef(supplier_id="samkoon_sz", name="显控科技（深圳）", phone="13802559061")],
        )[0]
        rendered = render_opening_template(task)
        self.assertEqual(rendered, "你好，请问是显控科技吗？")
        self.assertLessEqual(len(rendered), 16)
        self.assertNotIn("{supplier_short}", rendered)

    def test_workstation_dual_short_model_naming_and_skip_reconfirm_company(self) -> None:
        import os

        from services.conversation.prompt_builder import build_chat_brain_prompt

        task = compile_call_tasks(load_profile("workstation_rental_dual"))[0]
        with patch.dict(os.environ, {"VOICE_BRAIN_LED": "1"}):
            prompt = build_chat_brain_prompt(task)
        self.assertLessEqual(len(prompt), 1200, f"整通不变块超预算：{len(prompt)} 字")
        always_text = render_always_guidelines(task.prompt_config)
        self.assertIn("4070", always_text)
        self.assertIn("4090", always_text)

        opening_g = next(g for g in task.prompt_config.guidelines if g.id == "opening_intent")
        self.assertIn("先把来意", opening_g.do)
        self.assertTrue(
            any(kw in opening_g.do for kw in ("已报公司", "报了公司", "公司名")),
            f"opening_intent 缺少「对方已报公司名不再核对」约束：{opening_g.do}",
        )
        self.assertLessEqual(len(f"- {opening_g.when}→{opening_g.do}"), 60)

    def test_text_sim_opening_renders_supplier_short(self) -> None:
        from services.conversation.text_sim import TextSimRunner

        task = compile_call_tasks(load_profile("workstation_rental_dual"))[0]
        runner = TextSimRunner(task)
        opening = runner._opening_line()
        self.assertEqual(opening, "你好，请问是优易电脑租赁吗？")
        self.assertNotIn("{supplier_short}", opening)


if __name__ == "__main__":
    unittest.main()
