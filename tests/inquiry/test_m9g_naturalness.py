"""M9-G: 外呼语音自然度与前半段留存 — 去AI味 prompt、quick_screen 轻量模式、TTS 边界。"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from services.inquiry.goal_manager import GoalLedger
from services.inquiry.goal_manager.reducer import StateReducer
from services.inquiry.goal_manager.selector import select_next
from services.inquiry.goal_manager.snapshot import render_llm_driven_note
from services.inquiry.main_agent import compile_call_tasks, parse_requirement_universal
from services.inquiry.phone_agent import HeuristicRuleExtractor, PhoneSessionCore
from services.inquiry.phone_agent.prompt_builder import build_agent_b_system_prompt, build_chat_brain_prompt
from services.inquiry.phone_agent.quick_screen import quick_screen_core_fields
from services.inquiry.phone_agent.tts_normalize import normalize_for_tts
from services.inquiry.schemas import GoalEvent, GoalEventType, GoalStatus
from services.inquiry.verifier import verify_and_build_call_result

ROOT = Path(__file__).resolve().parents[2]
REALTIME_VOICE_PY = ROOT / "services/agent/realtime_voice.py"
CONSULTATION_VOICE_PY = ROOT / "services/agent/consultation_voice.py"
PROFILE = ROOT / "services/inquiry/profiles/workstation_rental_dual.json"

DUAL_REQUEST = (
    "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价："
    "每档分别问有没有现货、供货时间、月租、半年租、年租（含税）和售后服务。"
)

# 评测 P2 硬规则里的书面腔词（scripts/llm-eval BANNED_WORDS 子集，电话里最刺耳的那些）
BOOKISH_WORDS = ("贵司", "烦请", "是否可以", "能否告知", "首先", "其次", "总之", "进行", "针对", "以便")


def _spec():
    intake = parse_requirement_universal(DUAL_REQUEST, mode="offline")
    assert intake.matched_profile == "workstation_rental_dual"
    return intake.spec


def _task(**overrides):
    task = compile_call_tasks(_spec())[0]
    values = dict(overrides)
    for key, value in values.items():
        setattr(task, key, value)
    return task


class M9GAntiAIFlavorPromptTests(unittest.TestCase):
    """去AI味成果落地：播音腔/逐字强调指令清理 + 短口语参考问法 + few-shot。"""

    def test_spoken_style_has_no_prosody_orders_and_has_few_shot(self) -> None:
        source = REALTIME_VOICE_PY.read_text(encoding="utf-8")
        # 「关键数字说清楚」「语调上扬」会让 TTS 逐字强调（自然度调优记录实测）
        self.assertNotIn("关键数字", source)
        self.assertNotIn("语调上扬", source)
        self.assertNotIn("每隔一句左右自然带一个口头过渡", source, "机械节奏指令已移除")
        self.assertIn("示例（只学语气和节奏，内容不照抄）", source, "few-shot 必须进实时路线提示词")
        self.assertIn("4070 和 4090 的", source)
        self.assertIn("语气词", source)
        self.assertIn("好，我记一下", source)

    def test_free_chat_instructions_drop_prosody_orders(self) -> None:
        source = CONSULTATION_VOICE_PY.read_text(encoding="utf-8")
        self.assertNotIn("关键数字", source)
        self.assertNotIn("像真人边想边说", source)

    def test_profile_question_hints_are_short_spoken_lines(self) -> None:
        raw = json.loads(PROFILE.read_text(encoding="utf-8"))
        for field in raw["target_fields"]:
            hint = field.get("question_hint", "")
            self.assertLessEqual(len(hint), 36, f"参考问法要短口语：{hint}")
            self.assertNotIn("贵司", hint)
            self.assertNotIn("低配版和高配版", hint, "占位词改说 4070 / 4090")
        for item in raw["prompt_config"]["question_items"]:
            self.assertNotIn("贵司", item["hint"])
        prompt = build_agent_b_system_prompt(_task())
        self.assertIn("咱们这边工作站能租吗", prompt)
        self.assertIn("按月租的话，4070 和 4090 的一个月分别多少钱？含税吗？", prompt)
        quick = build_agent_b_system_prompt(_task(call_mode="quick_screen"))
        self.assertIn("- 微信发报价单（参考问法：配置单和报价单微信发我一份行吗？）", quick,
                      "初筛模式把导流微信补成明确问题")
        self.assertNotIn("- 微信发报价单（参考问法", prompt, "full 模式问题清单不变")

    def test_subject_labels_drop_written_tier_marker(self) -> None:
        raw = json.loads(PROFILE.read_text(encoding="utf-8"))
        for subj in raw["subjects"]:
            self.assertNotIn("级", subj["label"], subj["label"])
            self.assertNotIn("级", subj["requirements"]["gpu"])
        prompt = build_agent_b_system_prompt(_task())
        self.assertNotIn("4070 级", prompt.replace("不说『RTX 4070 级』", ""))

    def test_profile_carries_anti_aiflavor_rules_and_examples(self) -> None:
        prompt = build_agent_b_system_prompt(_task())
        self.assertIn("不用书面腔和客服腔", prompt)
        self.assertIn("示例（只学语气和节奏，内容不照抄）", prompt)
        self.assertIn("❌『针对两档配置，烦请告知相应月租报价及其含税情况。』", prompt, "好/坏对照")
        self.assertIn("不要写成『四千零七十』", prompt)
        # 禁词以「禁止」形式出现，参考问法与开场不得带书面腔
        opening_line = next(l for l in prompt.splitlines() if "工作站出租吗" in l)
        for word in BOOKISH_WORDS:
            self.assertNotIn(word, opening_line)
        self.assertLess(len(prompt), 4200, "系统提示词控制体积（延迟）")


class M9P0ChatBrainTests(unittest.TestCase):
    """P0-3+第一轮精简改造：chat brain ≤250 字、三步动态开场、纯中文、动态短名。"""

    def test_chat_brain_compact_with_three_step_opening(self) -> None:
        prompt = build_chat_brain_prompt(_task())
        # R2 复盘改动 2：新增「通话三拍节奏」块（+约 190 字），护栏同步放宽至 1400。
        self.assertLessEqual(len(prompt), 1400, f"chat brain（含角色卡+完整底牌+3组多轮样本）体积护栏：\n{prompt}")
        self.assertIn("真人采购通话样本", prompt)
        self.assertIn("纯中文", prompt)
        self.assertIn("workstation", prompt, "英文词反例必须点名（不说 workstation）")
        # 第一轮精简改造：删「确认线路/15字」（防小模型条件反射反复说信号不好），
        # 换真人三步动态开场（确认公司→报身份→聊需求，对方抢答就跳步）。
        self.assertNotIn("确认线路", prompt)
        self.assertNotIn("15字", prompt)
        self.assertIn("跳步", prompt)
        self.assertIn("不主动说是 AI", prompt)
        self.assertNotIn("的的", prompt, "identity 以「的」结尾时不得出现双「的」")


class M9GQuickScreenModeTests(unittest.TestCase):
    """任务 4：30 秒初筛 + 导流微信。"""

    def test_quick_screen_closing_buffer_fits_budget(self) -> None:
        # 45s 预算装不下全局 40s 收尾缓冲（只剩 1-2 轮就被 time_limit 收尾）；
        # quick 模式必须用收窄的专用缓冲，full 保持 guardrails 原值。
        quick = PhoneSessionCore(_task(call_mode="quick_screen"), extractor=HeuristicRuleExtractor())
        self.assertEqual(quick.ledger.closing_buffer_seconds, 12.0)
        full = PhoneSessionCore(_task(), extractor=HeuristicRuleExtractor())
        self.assertEqual(full.ledger.closing_buffer_seconds, 40)

    def test_core_fields_are_capability_price_and_wechat(self) -> None:
        self.assertEqual(
            quick_screen_core_fields(_task(call_mode="quick_screen")),
            {"rental_available", "monthly_rent", "written_quote_contact"},
        )

    def test_non_core_goals_skipped_with_mode_marker(self) -> None:
        core = PhoneSessionCore(_task(call_mode="quick_screen"), extractor=HeuristicRuleExtractor())
        ledger = core.ledger
        self.assertEqual(ledger.call_mode, "quick_screen")
        self.assertEqual(ledger.get_goal("low_spec", "monthly_rent").status.value, "pending")
        for offer, field in (("low_spec", "stock_status"), ("high_spec", "annual_rent"),
                             ("supplier", "brand_agent_info"), ("low_spec", "delivery_time"),
                             ("high_spec", "after_sales"), ("low_spec", "half_year_rent")):
            goal = ledger.get_goal(offer, field)
            self.assertEqual(goal.status.value, "deferred", field)
            self.assertEqual(goal.missing_detail, "初筛模式不问，留给微信跟进")

    def test_note_narrows_to_core_and_uses_quick_screen_reminder(self) -> None:
        core = PhoneSessionCore(_task(call_mode="quick_screen"), extractor=HeuristicRuleExtractor())
        note = core.pop_context_injection(force=True)
        lines = note.strip().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("企业工作站租赁能力", lines[1])
        self.assertIn("月租（两档）", lines[1])
        self.assertIn("微信发报价单", lines[1], "导流微信项即使不在 question_items 也要出现")
        self.assertNotIn("两档现货", lines[1])
        self.assertNotIn("售后服务", lines[1])
        self.assertIn("30 秒初筛电话", lines[2])
        self.assertIn("end_call", lines[2])

    def test_prompt_has_quick_screen_block_and_defers_rest_to_wechat(self) -> None:
        prompt = build_agent_b_system_prompt(_task(call_mode="quick_screen"))
        self.assertIn("【本通模式：30 秒初筛 + 导流微信】", prompt)
        self.assertIn("①租不租 ②大概月租区间", prompt)
        self.assertIn("立刻调用 end_call 挂断", prompt)
        self.assertIn("- （初筛模式不问，留给微信跟进：两档现货）", prompt)
        self.assertIn("- （初筛模式不问，留给微信跟进：售后服务）", prompt)
        self.assertNotIn("（参考问法：4070 和 4090 的现在有现货吗？各几台？）", prompt)
        # 默认 full 模式完全不受影响
        full = build_agent_b_system_prompt(_task())
        self.assertNotIn("初筛", full)
        self.assertIn("（参考问法：4070 和 4090 的现在有现货吗？各几台？）", full)

    def test_selector_closes_once_core_resolved(self) -> None:
        core = PhoneSessionCore(_task(call_mode="quick_screen"), extractor=HeuristicRuleExtractor())
        ledger = core.ledger
        self.assertEqual(select_next(ledger).action, "ask_goal", "核心未答完照常问")
        StateReducer.apply_batch(ledger, [
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=1, offer_id="supplier",
                      field_id="rental_available", value=True, evidence="能租"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=2, offer_id="low_spec",
                      field_id="monthly_rent", value=1100, evidence="4070 的一千一"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=2, offer_id="high_spec",
                      field_id="monthly_rent", value=2100, evidence="4090 的两千一"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=3, offer_id="supplier",
                      field_id="written_quote_contact", value="加微信发配置单", evidence="行你加我微信"),
        ])
        directive = select_next(ledger)
        self.assertEqual(directive.action, "wrapup_close", "三件拿齐直接收尾，不走复述确认")
        self.assertEqual(directive.reason, "quick_screen_core_resolved")

    def test_selector_hard_stops_after_budget(self) -> None:
        ledger = GoalLedger.from_call_task(_task(call_mode="quick_screen"))
        ledger.apply_quick_screen(quick_screen_core_fields(_task(call_mode="quick_screen")))
        self.assertFalse(ledger.quick_screen_budget_exceeded())
        ledger.quick_screen_started -= 46.0  # 模拟通话已进行 46 秒
        self.assertTrue(ledger.quick_screen_budget_exceeded())
        directive = select_next(ledger)
        self.assertEqual((directive.action, directive.reason), ("wrapup_close", "quick_screen_time_budget"))

    def test_wechat_agreement_resolves_contact_and_result_carries_mode(self) -> None:
        core = PhoneSessionCore(_task(call_mode="quick_screen"), extractor=HeuristicRuleExtractor())

        async def _run():
            core.apply_instant_turn("可以租，低配月租1100含税，高配月租2100含税。行，你加我微信，配置单发你。", remaining_seconds=180)
            return await core.extract_and_reduce()

        import asyncio
        asyncio.run(_run())
        self.assertEqual(core.ledger.get_goal("supplier", "written_quote_contact").status.value, "answered")
        self.assertTrue(core.ledger.written_quote_offered)
        result = verify_and_build_call_result(core.ledger, core.transcript, channel="l3_sip_phone")
        self.assertEqual(result.call_mode, "quick_screen")
        self.assertEqual(select_next(core.ledger).action, "wrapup_close")
        skipped = [u for u in result.unresolved_goals if u.field_id == "after_sales"]
        self.assertTrue(skipped and skipped[0].status.value == "deferred")
        self.assertIn("初筛模式不问", skipped[0].reason)

    def test_full_mode_unchanged(self) -> None:
        core = PhoneSessionCore(_task(), extractor=HeuristicRuleExtractor())
        self.assertEqual(core.ledger.call_mode, "full")
        self.assertEqual(core.quick_screen_core, set())
        self.assertEqual(select_next(core.ledger).action, "ask_goal")
        note = core.pop_context_injection(force=True)
        self.assertIn("两档现货", note)
        self.assertIn("按真人聊天节奏", note)

    def test_note_does_not_claim_deferred_items_as_obtained(self) -> None:
        ledger = GoalLedger.from_call_task(_task())
        ledger.get_goal("low_spec", "after_sales").status = GoalStatus.DEFERRED
        cfg = _task().prompt_config
        note = render_llm_driven_note(ledger, cfg)
        self.assertNotIn("售后服务", note.splitlines()[0], "被跳过的不算已获取")
        self.assertNotIn("售后服务", note.splitlines()[1], "也不催重复追问")


class M9GTtsSpokenEdgeTests(unittest.TestCase):
    def test_standalone_codes_and_price_context(self) -> None:
        self.assertEqual(normalize_for_tts("想租几台带 4070 和 4090 的"), "想租几台带 四零七零 和 四零九零 的")
        self.assertEqual(normalize_for_tts("3080、3090、3060 都行"), "三零八零、三零九零、三零六零 都行")
        self.assertEqual(normalize_for_tts("月租4070元"), "月租4070元", "明确金额不转型号")
        self.assertEqual(normalize_for_tts("报价 4080 块"), "报价 4080 块")
        self.assertEqual(normalize_for_tts("RTX 4070 级"), "四零七零 级")

    def test_written_out_wrong_reading_is_left_already_chinese(self) -> None:
        # LLM 若写成「四千零七十」属文本问题，清洗层只管数字串；规则在 prompt 里禁止
        self.assertEqual(normalize_for_tts("四千零七十"), "四千零七十")


if __name__ == "__main__":
    unittest.main()
