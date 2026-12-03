"""M9-B tests: buyer facts, topic grouping, identity, contingencies, L1 ≤8 turns."""
from __future__ import annotations

import asyncio
import json
import unittest

from services.inquiry.channels import LiveKitGoalAdapter
from services.inquiry.compare.rental_compare import compare_rental_results
from services.inquiry.main_agent import compile_call_tasks, parse_requirement_universal
from services.inquiry.goal_manager import GoalLedger
from services.inquiry.goal_manager.selector import select_next
from services.inquiry.phone_agent import HeuristicRuleExtractor, PhoneSessionCore
from services.inquiry.phone_agent.prompt_builder import build_agent_b_system_prompt
from services.inquiry.schemas import CallResult, GoalEvent, GoalEventType, HangupReason
from services.inquiry.verifier import verify_and_build_call_result

DUAL_REQUEST = (
    "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价："
    "每档分别问有没有现货、供货时间、月租、半年租、年租（含税）和售后服务。"
)

GROUP_REASON = {
    "qualify": "topic_group:qualify",
    "stock": "topic_group:stock",
    "rent": "topic_group:rent",
    "delivery": "topic_group:delivery",
    "after_sales": "topic_group:after_sales",
}


def _dual_intake():
    intake = parse_requirement_universal(DUAL_REQUEST, mode="offline")
    assert intake.matched_profile == "workstation_rental_dual"
    return intake


def _answered(ledger: GoalLedger, directive) -> None:
    for g in directive.group_goals:
        g.status = "answered"
    if ledger.business_match != "matched":
        ledger.business_match = "matched"


class M9BBuyerFactsPromptTests(unittest.TestCase):
    def test_buyer_facts_enter_prompt_with_guardrails(self) -> None:
        spec = _dual_intake().spec
        self.assertIsNotNone(spec.buyer_facts)
        self.assertEqual(spec.constraints.get("quantity"), 3)
        prompt = build_agent_b_system_prompt(compile_call_tasks(spec)[0])
        self.assertIn("【对方反问时可如实回答的信息（底牌卡）】", prompt)
        self.assertIn("低配 2 台 + 高配 1 台", prompt)
        self.assertIn("机器人仿真与 AI 模型训练", prompt)
        self.assertIn("13% 增值税专票", prompt)
        self.assertIn("这个我确认后回您", prompt)
        self.assertIn("严禁编造", prompt)
        self.assertIn("严禁主动透露预算", prompt)

    def test_old_tasks_without_buyer_facts_still_compile(self) -> None:
        old = parse_requirement_universal("帮我找深圳能租4070和4090工作站的供应商", mode="offline")
        self.assertIsNone(old.spec.buyer_facts)
        self.assertEqual(old.spec.ask_mode, "per_offer")
        prompt = build_agent_b_system_prompt(compile_call_tasks(old.spec)[0])
        self.assertIn("本单未配置底牌卡", prompt)

    def test_buyer_facts_survive_compile_and_strip_still_works(self) -> None:
        spec = _dual_intake().spec
        task = compile_call_tasks(spec)[0]
        self.assertIsNotNone(task.buyer_facts)
        self.assertEqual(task.buyer_facts.need_by, "2 周内到位")
        # internal fields remain stripped (M0 contract intact)
        self.assertNotIn("internal_budget", task.model_dump())
        self.assertNotIn("internal_scoring", task.model_dump())


class M9BIdentityAndContingencyPromptTests(unittest.TestCase):
    def test_identity_rule_is_honest_and_non_denial(self) -> None:
        spec = _dual_intake().spec
        prompt = build_agent_b_system_prompt(compile_call_tasks(spec)[0])
        self.assertEqual(spec.buyer_identity, "深圳觅拓机器人采购这边的")
        self.assertIn("不主动提自己是 AI", prompt)
        self.assertIn("我是觅拓的 AI 采购助手，帮同事先收集报价，后续由同事跟您对接", prompt)
        self.assertIn("严禁否认自己是 AI", prompt)
        self.assertIn("开场（参考方向", prompt)
        # M10+/短句灵活开场：不背稿，先简短问业务，被打断灵活接话
        self.assertIn("请问你们这边工作站出租吗", prompt)
        self.assertIn("严禁从头重念开场白", prompt)

    def test_four_contingency_plans_present(self) -> None:
        spec = _dual_intake().spec
        prompt = build_agent_b_system_prompt(compile_call_tasks(spec)[0])
        self.assertIn("【意外与边界应对】", prompt)
        self.assertIn("前台/客服接听", prompt)
        self.assertIn("转租赁销售", prompt)
        self.assertIn("回头打给你", prompt)
        self.assertIn("大概价格区间", prompt)
        self.assertIn("只卖不租", prompt)
        self.assertIn("只肯微信发报价", prompt)


class M9BTopicGroupedSelectorTests(unittest.TestCase):
    def _ledger(self):
        led = GoalLedger.from_call_task(compile_call_tasks(_dual_intake().spec)[0])
        led.business_match = "matched"
        return led

    def test_groups_ask_both_tiers_together_in_order(self) -> None:
        led = self._ledger()
        sequence = []
        for _ in range(8):
            d = select_next(led)
            if not d.reason.startswith("topic_group:"):
                break  # 全部必问组完成 → 进入 preferred/confirm（原行为）
            sequence.append(d.reason)
            offers_in_group = {g.offer_id for g in d.group_goals if g.offer_id != "supplier"}
            if d.reason == GROUP_REASON["stock"]:
                self.assertEqual(offers_in_group, {"low_spec", "high_spec"}, "两档一起问")
            _answered(led, d)
        self.assertEqual(
            sequence,
            [
                GROUP_REASON["qualify"],
                GROUP_REASON["stock"],
                GROUP_REASON["rent"],
                GROUP_REASON["delivery"],
                GROUP_REASON["after_sales"],
            ],
        )

    def test_partial_group_only_asks_unanswered_tier(self) -> None:
        led = self._ledger()
        d = select_next(led)
        self.assertEqual(d.reason, GROUP_REASON["qualify"])
        _answered(led, d)
        # 高配已答、低配没答 → stock 组只带 low_spec
        for g in led.goals.values():
            if g.field_id == "stock_status" and g.offer_id == "high_spec":
                g.status = "answered"
        d2 = select_next(led)
        self.assertEqual(d2.reason, GROUP_REASON["stock"])
        self.assertEqual(
            [g.offer_id for g in d2.group_goals],
            ["low_spec"],
            "某一档已答就只追问没答的那档",
        )

    def test_dynamics_jump_queue_in_grouped_mode(self) -> None:
        led = self._ledger()
        led.business_match = "matched"
        spawned = led.add_dynamic_goal(
            offer_id="low_spec",
            field_id="hidden_management_fee",
            label="管理费",
            question_hint="管理费多少？",
            evidence="另收200管理费",
        )
        self.assertIsNotNone(spawned)
        d = select_next(led)
        self.assertEqual(d.reason, "dynamic_followup_first", "动态追问在 grouped 模式同样最优先")
        self.assertEqual(d.group_goals[0].key, spawned.key)

    def test_per_offer_mode_regression(self) -> None:
        led = GoalLedger.from_call_task(
            compile_call_tasks(
                parse_requirement_universal("帮我找深圳能租4070和4090工作站的供应商", mode="offline").spec
            )[0]
        )
        led.business_match = "matched"
        d = select_next(led)
        self.assertEqual(d.reason, "qualify_supplier_first", "per_offer 行为不变")
        self.assertEqual(d.group_goals, [])


class M9BL1ScriptEightTurnsTests(unittest.TestCase):
    """D5: supplier reports both tiers at once → ≤8 agent turns to finish 5 groups."""

    def test_dual_script_finishes_within_eight_agent_turns(self) -> None:
        spec = _dual_intake().spec
        core = PhoneSessionCore(compile_call_tasks(spec)[0], extractor=HeuristicRuleExtractor())

        # 每条 supplier 台词一次报完对应话题组的两档信息（含税齐全 → 全 observed）
        script = [
            "可以租，我们是联想代理商，两个档都有货。",
            "低配版和高配版都有整机现货，低配3台高配1台；低配付款后3天到深圳，高配付款后5天到。",
            "低配版按月租1100、签半年1000、签一年950；高配版月租2100、签半年1950、签一年1850，都含税。",
            "低配版和高配版售后都是坏件整机换新，深圳上门，当天响应。",
        ]
        agent_turns = 0
        script_idx = 0
        for _ in range(24):
            directive = core.next_directive(remaining_seconds=180)
            if directive.reason == "topic_group:qualify" and core.ledger.business_match != "matched":
                core.ledger.business_match = "matched"
            if directive.action in ("confirm_summary", "wrapup_close") or script_idx >= len(script):
                break
            if directive.action == "ask_goal":
                agent_turns += 1
            core.apply_instant_turn(script[script_idx], remaining_seconds=180)
            script_idx += 1
            asyncio.run(core.extract_and_reduce())
        self.assertLessEqual(agent_turns, 8, f"5 组问题应在 ≤8 轮 Agent 发言内完成，实际 {agent_turns} 轮")
        unresolved_required = [
            g for g in core.ledger.goals.values()
            if g.priority.value == "required" and g.status.value in ("pending", "partial")
        ]
        self.assertEqual(unresolved_required, [], "一次报完两档后所有必问目标都应核销")
        self.assertEqual(script_idx, len(script), "4 条台词全部消费完")

    def test_outcome_completed_and_payload_under_20kb(self) -> None:
        spec = _dual_intake().spec
        core = PhoneSessionCore(compile_call_tasks(spec)[0], extractor=HeuristicRuleExtractor())

        async def _run():
            for line in (
                "可以租，我们是联想代理商。",
                "低配版有3台整机现货，付款后3天送深圳；高配版有现货，付款后5天到。",
                "低配版按月租1100、签半年1000、签一年950；高配版月租2100、签半年1950、签一年1850，都含税。",
                "售后坏件换新深圳上门。",
            ):
                core.apply_instant_turn(line, remaining_seconds=300)
                await core.extract_and_reduce()

        asyncio.run(_run())
        audits = []
        adapter = LiveKitGoalAdapter(
            compile_call_tasks(spec)[0],
            extractor=HeuristicRuleExtractor(),
            audit=lambda name, payload: audits.append((name, payload)),
            channel="l3_sip_phone",
            debounce_seconds=0.01,
        )
        asyncio.run(adapter.aclose())
        payload = [p for n, p in audits if n == "v2_call_result"][-1]
        self.assertLess(len(json.dumps(payload, ensure_ascii=False).encode()), 20 * 1024)


class M9BCallOutcomeTests(unittest.TestCase):
    def _ledger(self):
        led = GoalLedger.from_call_task(compile_call_tasks(_dual_intake().spec)[0])
        led.business_match = "matched"
        return led

    def test_callback_promised_maps_to_pending_callback(self) -> None:
        led = self._ledger()
        StateReducer_apply = __import__(
            "services.inquiry.goal_manager.reducer", fromlist=["StateReducer"]
        ).StateReducer
        StateReducer_apply.apply_batch(
            led,
            [
                GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=1, offer_id="supplier",
                          field_id="rental_available", value=True, evidence="可以租"),
                GoalEvent(event_type=GoalEventType.CALLBACK_PROMISED, turn_id=2, offer_id="supplier",
                          field_id="callback_time", evidence="价格我得问下仓库，明天上午回复你电话。"),
            ],
        )
        self.assertTrue(led.callback_promised)
        self.assertIn("明天上午", led.callback_time or "")
        result = verify_and_build_call_result(led, [{"turn_id": 2, "speaker": "supplier",
            "text": "价格我得问下仓库，明天上午回复你电话。"}], channel="l1_text", duration_seconds=60)
        self.assertEqual(result.call_outcome, "pending_callback")
        self.assertIsNotNone(result.callback_time)
        rows = compare_rental_results([result])
        self.assertEqual(
            [r for r in rows if r.score is not None],
            [],
            "待回电供应商不参与价格排名",
        )

    def test_wechat_written_quote_maps_to_pending_written_quote(self) -> None:
        led = self._ledger()
        StateReducer_apply = __import__(
            "services.inquiry.goal_manager.reducer", fromlist=["StateReducer"]
        ).StateReducer
        StateReducer_apply.apply_batch(
            led,
            [
                GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=1, offer_id="supplier",
                          field_id="rental_available", value=True, evidence="可以租"),
                GoalEvent(event_type=GoalEventType.CONTACT_PROVIDED, turn_id=2, offer_id="supplier",
                          field_id="sales_contact", value="微信", evidence="你加个微信，报价单微信发你。"),
            ],
        )
        self.assertTrue(led.written_quote_offered)
        result = verify_and_build_call_result(led, [{"turn_id": 2, "speaker": "supplier",
            "text": "你加个微信，报价单微信发你。"}], channel="l1_text", duration_seconds=60)
        self.assertEqual(result.call_outcome, "pending_written_quote")
        self.assertEqual(result.sales_contact, "微信")
        rows = compare_rental_results([result])
        self.assertTrue(
            all(r.score is None for r in rows),
            "待书面报价供应商不参与价格排名但仍列在表里",
        )
        self.assertTrue(rows, "待书面报价仍要列在表里")

    def test_referral_contact_only(self) -> None:
        led = self._ledger()
        StateReducer_apply = __import__(
            "services.inquiry.goal_manager.reducer", fromlist=["StateReducer"]
        ).StateReducer
        StateReducer_apply.apply_batch(
            led,
            [
                GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=1, offer_id="supplier",
                          field_id="rental_available", value=True, evidence="可以租"),
                GoalEvent(event_type=GoalEventType.CONTACT_PROVIDED, turn_id=2, offer_id="supplier",
                          field_id="sales_contact", value="13811112222", evidence="租赁的事你打我们销售电话13811112222。"),
            ],
        )
        result = verify_and_build_call_result(led, [{"turn_id": 2, "speaker": "supplier",
            "text": "租赁的事你打我们销售电话13811112222。"}], channel="l1_text", duration_seconds=60)
        self.assertEqual(result.call_outcome, "contact_only")
        self.assertEqual(result.referral, "13811112222")

    def test_not_matched_stays_not_matched(self) -> None:
        led = self._ledger()
        led.business_match = "not_matched"
        result = verify_and_build_call_result(led, [], channel="l1_text", duration_seconds=30)
        self.assertEqual(result.call_outcome, "not_matched")

    def test_completed_default_with_prices(self) -> None:
        led = self._ledger()
        StateReducer_apply = __import__(
            "services.inquiry.goal_manager.reducer", fromlist=["StateReducer"]
        ).StateReducer
        StateReducer_apply.apply_batch(
            led,
            [
                GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=1, offer_id="supplier",
                          field_id="rental_available", value=True, evidence="可以租"),
                GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=1, offer_id="low_spec",
                          field_id="monthly_rent", value=1100, evidence="月租1100含税"),
                GoalEvent(event_type=GoalEventType.CALLBACK_PROMISED, turn_id=2, offer_id="supplier",
                          field_id="callback_time", evidence="明细我明天发你。"),
            ],
        )
        result = verify_and_build_call_result(led, [{"turn_id": 1, "speaker": "supplier",
            "text": "月租1100含税"}], channel="l1_text", duration_seconds=60)
        self.assertEqual(result.call_outcome, "completed", "已有价格即完成；回电仅为补充")
        self.assertIn("明天", result.callback_time or "")

    def test_old_call_results_default_completed(self) -> None:
        old = CallResult(
            call_task_id="c", parent_task_id="t", supplier_id="s", supplier_name="甲",
            channel="l1_text", business_match="matched", hangup_reason=HangupReason.NORMAL_COMPLETION,
        )
        self.assertEqual(old.call_outcome, "completed")


if __name__ == "__main__":
    unittest.main()
