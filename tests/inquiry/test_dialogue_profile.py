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
        cls.spec = load_profile("workstation_rental_dual")
        cls.config = cls.spec.prompt_config.model_dump(by_alias=True)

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


class SharedBaseGuidelinesTests(unittest.TestCase):
    """跨行业通用电话准则抽离到 _base_phone_guidelines.json，各行业档案只声明差异项。"""

    BASE_PATH = ROOT / "services" / "task" / "profiles" / "_base_phone_guidelines.json"
    PROFILES_DIR = ROOT / "services" / "task" / "profiles"

    def test_base_guidelines_file_exists_and_excluded_from_list_profiles(self) -> None:
        from services.task.main_agent.intake import list_profiles

        self.assertTrue(self.BASE_PATH.exists(), "共享通用准则文件 _base_phone_guidelines.json 必须存在")
        base_raw = json.loads(self.BASE_PATH.read_text(encoding="utf-8"))
        self.assertIsInstance(base_raw.get("guidelines"), list)
        self.assertGreaterEqual(len(base_raw["guidelines"]), 14)

        listed_ids = [spec.profile_id for spec in list_profiles()]
        self.assertNotIn("_base_phone_guidelines", listed_ids)
        self.assertFalse(any(pid.startswith("_") for pid in listed_ids))
        self.assertIn("plc_replacement", listed_ids)
        self.assertIn("workstation_rental_dual", listed_ids)
        self.assertIn("workstation_rental", listed_ids)

    def test_both_profiles_inherit_universal_guidelines_and_isolate_industry_rules(self) -> None:
        dual = load_profile("workstation_rental_dual")
        plc = load_profile("plc_replacement")
        dual_map = {g.id: g for g in dual.prompt_config.guidelines}
        plc_map = {g.id: g for g in plc.prompt_config.guidelines}

        for name, gmap in (("workstation_rental_dual", dual_map), ("plc_replacement", plc_map)):
            for universal_id in (
                "ack_then_ask",
                "answer_first",
                "plain_short",
                "ai_honesty",
                "wechat_pitch",
                "wrong_number",
                "opening_intent",
                "interrupted_ack",
                "silent_resume",
                "still_there",
                "time_low_wrapup",
            ):
                self.assertIn(universal_id, gmap, f"{name} 应继承通用准则 {universal_id}")
            self.assertIn("刚才说过啦", gmap["answer_first"].do, f"{name} 应包含被重复问来历时礼貌重答、不说「刚才说过啦」的规则")
            self.assertIn("采购语音助手", gmap["ai_honesty"].do, f"{name} 应继承如实答采购语音助手准则")

        # 行业专属准则互相隔离
        dual_blob = json.dumps([g.model_dump() for g in dual.prompt_config.guidelines], ensure_ascii=False)
        plc_blob = json.dumps([g.model_dump() for g in plc.prompt_config.guidelines], ensure_ascii=False)
        self.assertIn("4070", dual_blob)
        self.assertNotIn("4070", plc_blob)
        self.assertNotIn("4090", plc_blob)
        self.assertIn("不念长订货号", plc_blob)
        self.assertNotIn("不念长订货号", dual_blob)

        # 原始行业档案本身不再重复写通用准则
        raw_dual_ids = {
            g["id"]
            for g in json.loads((self.PROFILES_DIR / "workstation_rental_dual.json").read_text(encoding="utf-8"))[
                "prompt_config"
            ]["guidelines"]
        }
        raw_plc_ids = {
            g["id"]
            for g in json.loads((self.PROFILES_DIR / "plc_replacement.json").read_text(encoding="utf-8"))[
                "prompt_config"
            ]["guidelines"]
        }
        for universal_id in ("ai_honesty", "wrong_number", "interrupted_ack", "time_low_wrapup"):
            self.assertNotIn(universal_id, raw_dual_ids)
            self.assertNotIn(universal_id, raw_plc_ids)

    def test_industry_guideline_overrides_base_in_place_without_duplicate_id(self) -> None:
        from services.task.main_agent.intake import merge_base_guidelines

        base_raw = json.loads(self.BASE_PATH.read_text(encoding="utf-8"))
        base_ids = [g["id"] for g in base_raw["guidelines"]]
        wechat_idx = base_ids.index("wechat_pitch")

        sample = {
            "prompt_config": {
                "inherit_base_guidelines": True,
                "guidelines": [
                    {
                        "id": "wechat_pitch",
                        "on": "always",
                        "when": "对方要加微信",
                        "do": "行业定制微信交接规则",
                    },
                    {
                        "id": "custom_industry_rule",
                        "on": "always",
                        "when": "提到行业术语",
                        "do": "使用本行业通俗说法",
                    },
                ],
            }
        }
        merged = merge_base_guidelines(sample)
        merged_guidelines = merged["prompt_config"]["guidelines"]
        merged_ids = [g["id"] for g in merged_guidelines]

        self.assertEqual(len(merged_ids), len(set(merged_ids)), "覆盖同名 id 不得产生重复")
        self.assertEqual(merged_ids[wechat_idx], "wechat_pitch", "覆盖同名 id 应保持原有顺序位置")
        self.assertEqual(merged_guidelines[wechat_idx]["do"], "行业定制微信交接规则")
        self.assertEqual(merged_ids[-1], "custom_industry_rule", "新增行业准则应追加在末尾")

        # 未声明 inherit_base_guidelines 的旧档案（如 workstation_rental）不被意外注入
        legacy = load_profile("workstation_rental")
        self.assertIsNone(legacy.prompt_config)

    def test_merged_static_prompts_and_state_guidelines_within_budget(self) -> None:
        import os

        from services.conversation.prompt_builder import build_chat_brain_prompt

        for pid in ("workstation_rental_dual", "plc_replacement"):
            task = compile_call_tasks(load_profile(pid))[0]
            with patch.dict(os.environ, {"VOICE_BRAIN_LED": "1"}):
                total = len(build_chat_brain_prompt(task))
            self.assertLessEqual(total, 1200, f"{pid} 合并后整通不变块超预算：{total} 字")
            for g in task.prompt_config.guidelines:
                if g.on == "always":
                    continue
                line = f"- {g.when}→{g.do}"
                self.assertLessEqual(len(line), 60, f"{pid}.{g.id} 状态准则过长：{len(line)} 字")

    def test_load_task_from_profile_path_merges_base_guidelines(self) -> None:
        from services.conversation.simulated_call import load_task_from_profile_path

        task = load_task_from_profile_path(self.PROFILES_DIR / "plc_replacement.json")
        ids = {g.id for g in task.prompt_config.guidelines}
        self.assertIn("answer_first", ids)
        self.assertIn("ai_honesty", ids)
        self.assertIn("time_low_wrapup", ids)
        self.assertIn("no_order_codes", ids)


class SelfIntroAndLandlineWechatTests(unittest.TestCase):
    """简化自报家门（仅报深圳觅拓、不报姓氏）+ 座机/400 加微信双选项契约。"""

    def test_self_intro_drops_surname_and_uses_short_company_name(self) -> None:
        from services.conversation.prompt_builder import build_chat_brain_prompt

        plc_spec = load_profile("plc_replacement")
        self.assertEqual(plc_spec.buyer_identity, "深圳觅拓")
        self.assertIsNotNone(plc_spec.buyer_facts)
        self.assertEqual(plc_spec.buyer_facts.caller_surname, "")

        plc_task = compile_call_tasks(plc_spec)[0]
        plc_prompt = build_chat_brain_prompt(plc_task)
        self.assertIn("你是「深圳觅拓」", plc_prompt)
        self.assertNotIn("联系人姓氏", plc_prompt)
        self.assertNotIn("姓何", plc_prompt)

        identity_g = next(g for g in plc_spec.prompt_config.guidelines if g.id == "identity_first")
        self.assertIn("深圳觅拓", identity_g.do)
        self.assertIn("不报姓氏", identity_g.do)

        dual_spec = load_profile("workstation_rental_dual")
        self.assertEqual(dual_spec.buyer_identity, "深圳觅拓")

    def test_colleague_wechat_id_schema_and_prompt_rendering_two_options(self) -> None:
        from services.conversation.prompt_builder import build_chat_brain_prompt
        from services.task.schemas.buyer_facts import BuyerFacts

        # 默认字段为空，向后兼容旧档案
        default_facts = BuyerFacts()
        self.assertEqual(default_facts.colleague_wechat_id, "")

        # 未配置我方微信号时：不渲染「我方微信号」，提示要对方微信号/手机号并禁问座机/400同号
        plc_spec = load_profile("plc_replacement")
        plc_task = compile_call_tasks(plc_spec)[0]
        prompt_without_id = build_chat_brain_prompt(plc_task)
        self.assertNotIn("我方微信号：", prompt_without_id)
        self.assertIn("座机/400", prompt_without_id)
        self.assertIn("微信号", prompt_without_id)

        # 配置了我方同事工作微信号时：渲染「我方微信号」并说明可直接报给对方添加
        spec_with_id = plc_spec.model_copy(deep=True)
        spec_with_id.buyer_facts.colleague_wechat_id = "mituo_sales_01"
        task_with_id = compile_call_tasks(spec_with_id)[0]
        self.assertEqual(task_with_id.buyer_facts.colleague_wechat_id, "mituo_sales_01")
        prompt_with_id = build_chat_brain_prompt(task_with_id)
        self.assertIn("我方微信号：mituo_sales_01", prompt_with_id)
        self.assertIn("座机/400", prompt_with_id)
        self.assertLessEqual(len(prompt_with_id), 1200, f"带我方微信号后整通不变块超预算：{len(prompt_with_id)} 字")

    def test_wechat_pitch_guidelines_handle_landline_with_two_options(self) -> None:
        for pid in ("workstation_rental_dual", "plc_replacement"):
            spec = load_profile(pid)
            wechat_g = next(g for g in spec.prompt_config.guidelines if g.id == "wechat_pitch")
            self.assertIn("座机/400", wechat_g.do, f"{pid}.wechat_pitch 必须明确禁止问座机/400是否同号")
            self.assertIn("我方微信号", wechat_g.do, f"{pid}.wechat_pitch 必须包含报我方微信号选项")
            self.assertIn("对方微信号或手机号", wechat_g.do, f"{pid}.wechat_pitch 必须包含要对方微信号或手机号选项")


class Call1AuditFixesTests(unittest.TestCase):
    """Call #1 (518925d8) 复盘根因回归：没听清允许重说型号 + 手机优先我方加对方。"""

    def test_dialogue_budget_hint_allows_re_statement_when_callee_asks_or_missed(self) -> None:
        from services.conversation.context import DialogueBudget

        hint = DialogueBudget(mentioned_buyer=True, mentioned_model=True).render_hint()
        self.assertIn("非追问", hint)
        self.assertIn("没听清", hint)
        self.assertIn("如实重说", hint)
        self.assertNotIn("勿再重复全称", hint)

    def test_plc_replacement_allows_model_restatement_and_concise_intro(self) -> None:
        spec = load_profile("plc_replacement")
        gmap = {g.id: g for g in spec.prompt_config.guidelines}
        self.assertEqual(len(spec.prompt_config.guidelines), 19)

        intro = gmap["confirm_then_intro"].do
        self.assertIn("25字内", intro)
        self.assertIn("S7-1200 G2", intro)

        no_codes = gmap["no_order_codes"].do
        self.assertIn("没听清", no_codes)
        self.assertIn("重说", no_codes)
        self.assertIn("S7-1200 G2", no_codes)
        self.assertIn("不念长订货号", no_codes)

    def test_wechat_handoff_prioritizes_adding_mobile_callee_over_dictating_our_id(self) -> None:
        from services.conversation.prompt_builder import build_chat_brain_prompt

        for pid in ("workstation_rental_dual", "plc_replacement"):
            spec = load_profile(pid)
            self.assertEqual(len(spec.prompt_config.guidelines), 19)
            wechat_g = next(g for g in spec.prompt_config.guidelines if g.id == "wechat_pitch")
            self.assertIn("手机", wechat_g.do)
            self.assertIn("道别", wechat_g.do)
            self.assertIn("仅座机/400", wechat_g.do)
            self.assertIn("分段报", wechat_g.do)

        plc_spec = load_profile("plc_replacement").model_copy(deep=True)
        plc_spec.buyer_facts.colleague_wechat_id = "13660199577"
        prompt = build_chat_brain_prompt(compile_call_tasks(plc_spec)[0])
        self.assertIn("手机同号", prompt)
        self.assertIn("勿报我方号", prompt)
        self.assertIn("仅座机/400", prompt)
        self.assertIn("分段报", prompt)
        self.assertLessEqual(len(prompt), 1200, f"带11位我方微信号后超预算：{len(prompt)} 字")


class ModelQuestionNoPrematureWechatTests(unittest.TestCase):
    """TDD：复现 Call #1（显控胡经理）对方问「哪个型号啊？」时抢先甩微信不答型号的缺陷。"""

    def test_plc_subject_requirements_do_not_induce_premature_wechat(self) -> None:
        spec = load_profile("plc_replacement")
        req_blob = json.dumps(spec.subjects[0].requirements, ensure_ascii=False)
        self.assertNotIn("加微信", req_blob, "subjects.requirements 不得含加微信诱因，避免一问型号就甩微信")
        self.assertNotIn("不口播", req_blob, "subjects.requirements 不得写不口播，避免误导模型不敢重说 S7-1200 G2")
        no_order = next(g for g in spec.prompt_config.guidelines if g.id == "no_order_codes")
        self.assertIn("勿提前提微信", no_order.do)

    def test_whitebox_hard_rule_flags_premature_wechat_on_model_question(self) -> None:
        from services.conversation.simulated_call import check_whitebox_hard_rules

        bad_trace = [
            {
                "kind": "voice.turn_context_snapshot",
                "payload": {"turn_seq": 2, "user_text": "嗯，哪个型号啊？", "slots": {"task_brief_chars": 1150}},
            },
            {
                "kind": "voice.turn_output_snapshot",
                "payload": {"turn_seq": 2, "tts_text": "具体订货号我这边不念，方便的话加个微信，我发文字资料给您核对。"},
            },
        ]
        violations = check_whitebox_hard_rules(bad_trace)
        self.assertTrue(
            any("premature_wechat_on_model_question" in v for v in violations),
            f"对方仅问「哪个型号啊？」却甩微信不答型号必须命中白盒硬规则，实际: {violations}",
        )

        good_trace = [
            {
                "kind": "voice.turn_context_snapshot",
                "payload": {"turn_seq": 2, "user_text": "嗯，哪个型号啊？", "slots": {"task_brief_chars": 1150}},
            },
            {
                "kind": "voice.turn_output_snapshot",
                "payload": {"turn_seq": 2, "tts_text": "西门子 S7-1200 G2，想问下你们有能平替的国产 PLC 吗？"},
            },
        ]
        self.assertEqual(check_whitebox_hard_rules(good_trace), [])


if __name__ == "__main__":
    unittest.main()
