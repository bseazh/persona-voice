"""M9-A tests: ASR homophones, humanized prompt, dual-tier workstation compile→verify→compare."""
from __future__ import annotations

import asyncio
import unittest
from pathlib import Path

from services.inquiry.compare.rental_compare import compare_rental_results
from services.inquiry.main_agent import compile_call_tasks, parse_requirement_universal
from services.inquiry.phone_agent import normalize_asr_text
from services.inquiry.phone_agent.asr_hotwords import ASR_HOTWORDS
from services.inquiry.phone_agent.prompt_builder import build_agent_b_system_prompt
from services.inquiry.schemas import GoalEvent, GoalEventType
from services.inquiry.tools.discovery import derive_search_keywords
from services.inquiry.verifier import verify_and_build_call_result
from services.inquiry.goal_manager import GoalLedger, StateReducer

ROOT = Path(__file__).resolve().parents[2]
REALTIME_VOICE_PY = ROOT / "services/agent/realtime_voice.py"

DUAL_REQUEST = (
    "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价："
    "每档分别问有没有现货、供货时间、月租、半年租、年租（含税）和售后服务，不核对详细硬件参数。"
)


class M9AAsrHomophoneTests(unittest.TestCase):
    def test_brand_platform_homophone_corrections(self) -> None:
        cases = {
            "朗潮服务器有货": "浪潮服务器有货",
            "带尔 precision 可以租": "戴尔 precision 可以租",
            "会普Z系列也做": "惠普Z系列也做",
            "华山三通代理": "华三三通代理",
            "滑三设备稳定": "华三设备稳定",
            "志强处理器": "至强处理器",
            "月组多少钱": "月租多少钱",
            "联想 a 6000 卡": "联想 A6000 卡",
            "A六千的卡": "A6000的卡",
            "配 Xeon 处理器": "配 至强 处理器",
        }
        for raw, expected in cases.items():
            self.assertEqual(normalize_asr_text(raw), expected, raw)

    def test_normalization_does_not_overreach(self) -> None:
        self.assertEqual(normalize_asr_text("这台 6000 元"), "这台 6000 元")
        self.assertEqual(normalize_asr_text("编号A7000"), "编号A7000")
        self.assertEqual(normalize_asr_text("报价 1100 每月"), "报价 1100 每月")

    def test_hotwords_cover_workstation_brands_and_terms(self) -> None:
        for word in (
            "联想", "浪潮", "华为", "华三", "H3C", "戴尔", "惠普", "易点云", "一点云",
            "A6000", "Xeon", "至强", "ECC", "工作站", "低配版", "高配版",
            "月租", "半年租", "年租", "现货", "供货时间", "上门售后",
        ):
            self.assertIn(word, ASR_HOTWORDS, word)


class M9AHumanizedPromptTests(unittest.TestCase):
    def test_system_prompt_has_no_filler_and_has_wechat_strategy(self) -> None:
        intake = parse_requirement_universal(DUAL_REQUEST, mode="offline")
        prompt = build_agent_b_system_prompt(compile_call_tasks(intake.spec)[0])
        # 旧版「可以自然地说『嗯……让我想一下』」的引导指令必须消失；
        # prompt 里允许以「严禁说」的方式引用该口癖。
        self.assertNotIn("可以自然地说「嗯……让我想一下」", prompt)
        self.assertNotIn("可以自然地说「嗯……让我想一下」", prompt)
        self.assertIn("严禁说", prompt)
        self.assertIn("卡壳口癖", prompt)
        self.assertIn("我记一下", prompt)
        self.assertIn("加微信", prompt)
        self.assertIn("手机号加微信", prompt)
        self.assertIn("口头先", prompt)
        # 双档三租期必须完整进入约束（含「年租」关键词解析）
        self.assertIn("rental_terms=[1, 6, 12]", prompt)

    def test_realtime_voice_style_drops_filler(self) -> None:
        source = REALTIME_VOICE_PY.read_text(encoding="utf-8")
        self.assertNotIn("可以自然地说「嗯……让我想一下」", source)
        self.assertIn("好，我记一下", source)
        self.assertIn("卡壳口癖", source)


class M9ADualTierCompileVerifyCompareTests(unittest.TestCase):
    def _dual_spec(self):
        intake = parse_requirement_universal(DUAL_REQUEST, mode="offline")
        self.assertEqual(intake.matched_profile, "workstation_rental_dual")
        self.assertEqual([s.id for s in intake.spec.subjects], ["low_spec", "high_spec"])
        field_ids = {f.id for f in intake.spec.target_fields}
        for required in (
            "brand_agent_info", "stock_status", "delivery_time",
            "monthly_rent", "half_year_rent", "annual_rent", "after_sales",
        ):
            self.assertIn(required, field_ids)
        # 主链条不塞复杂硬件参数题（对比 M1 profile：无 config_capability）
        self.assertNotIn("config_capability", field_ids)
        return intake.spec

    def test_dual_tier_compiles_two_offers_with_all_fields(self) -> None:
        spec = self._dual_spec()
        tasks = compile_call_tasks(spec)
        self.assertGreaterEqual(len(tasks), 1)
        task = tasks[0]
        self.assertEqual([s.id for s in task.subjects], ["low_spec", "high_spec"])
        task_field_ids = {f.id for f in task.target_fields}
        self.assertIn("monthly_rent", task_field_ids)
        self.assertIn("half_year_rent", task_field_ids)
        self.assertIn("annual_rent", task_field_ids)

    def test_verify_maps_dual_rents_to_term_rows_and_compare_scores(self) -> None:
        spec = self._dual_spec()
        call_task = compile_call_tasks(spec)[0]
        ledger = GoalLedger.from_call_task(call_task)
        transcript = [
            {"turn_id": 1, "speaker": "supplier", "text": "我们是代理商，联想戴尔都做，低配版有3台整机现货，付款后3天能送深圳。"},
            {"turn_id": 2, "speaker": "supplier", "text": "低配版按月租1100，签半年1000，签一年950，都含税，坏件整机换新，深圳上门，当天响应。"},
            {"turn_id": 3, "speaker": "supplier", "text": "高配版月租2100，签半年1950，签一年1850，都含税，深圳上门售后，付款后5天到货。"},
        ]
        events = [
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=1, offer_id="supplier",
                      field_id="rental_available", value=True, evidence="我们是代理商，联想戴尔都做"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=1, offer_id="supplier",
                      field_id="brand_agent_info", value="代理商，联想/戴尔", evidence="我们是代理商，联想戴尔都做"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=1, offer_id="low_spec",
                      field_id="stock_status", value="3台整机现货", evidence="低配版有3台整机现货"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=1, offer_id="low_spec",
                      field_id="delivery_time", value="付款后3天", evidence="付款后3天能送深圳"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=2, offer_id="low_spec",
                      field_id="monthly_rent", value=1100, evidence="按月租1100"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=2, offer_id="low_spec",
                      field_id="half_year_rent", value=1000, evidence="签半年1000"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=2, offer_id="low_spec",
                      field_id="annual_rent", value=950, evidence="签一年950"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=2, offer_id="low_spec",
                      field_id="after_sales", value="坏件整机换新，深圳上门", evidence="坏件整机换新，深圳上门，当天响应"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=3, offer_id="high_spec",
                      field_id="stock_status", value="1台现货", evidence="高配版月租2100"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=3, offer_id="high_spec",
                      field_id="delivery_time", value="付款后5天", evidence="付款后5天到货"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=3, offer_id="high_spec",
                      field_id="monthly_rent", value=2100, evidence="高配版月租2100"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=3, offer_id="high_spec",
                      field_id="half_year_rent", value=1950, evidence="签半年1950"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=3, offer_id="high_spec",
                      field_id="annual_rent", value=1850, evidence="签一年1850"),
            GoalEvent(event_type=GoalEventType.FIELD_OBSERVED, turn_id=3, offer_id="high_spec",
                      field_id="after_sales", value="深圳上门售后", evidence="深圳上门售后"),
        ]
        StateReducer.apply_batch(ledger, events)
        result = verify_and_build_call_result(
            ledger, transcript, channel="l1_text", duration_seconds=90.0
        )
        self.assertEqual(result.business_match, "matched")
        by_offer_term = {(o.offer_id, o.term_months): o for o in result.offers}
        # 三租期各成一行为 60/40 比价直接可用
        self.assertEqual(by_offer_term[("low_spec", 1)].monthly_rent, 1100)
        self.assertEqual(by_offer_term[("low_spec", 6)].monthly_rent, 1000)
        self.assertEqual(by_offer_term[("low_spec", 12)].monthly_rent, 950)
        self.assertEqual(by_offer_term[("high_spec", 6)].monthly_rent, 1950)
        self.assertEqual(by_offer_term[("low_spec", 6)].stock_status, "3台整机现货")
        self.assertIsNotNone(by_offer_term[("low_spec", 1)].after_sales)
        self.assertIsNotNone(by_offer_term[("low_spec", 6)].lead_time_days)

        # 第二家更便宜的供应商 → 同组 ≥2 条合格报价，60/40 相对分生效
        result_b = result.model_copy(deep=True)
        result_b.supplier_id = "s_b"
        result_b.supplier_name = "示例乙"
        result_b.call_task_id = "c2"
        for o in result_b.offers:
            o.monthly_rent = round((o.monthly_rent or 0) * 0.9)
            o.total_tax_included = (o.total_tax_included or 0) * 0.9
            o.evidence_quotes = [f"示例乙：{q}" for q in o.evidence_quotes]
        rows = compare_rental_results([result, result_b])
        scored = [r for r in rows if r.score is not None]
        self.assertGreaterEqual(len(scored), 4, "两档三租期 × 两家应产出带 60/40 分的多行比价")
        for group_key in {r.group_key for r in scored}:
            group_rows = sorted(
                (r for r in scored if r.group_key == group_key),
                key=lambda r: -(r.score or 0),
            )
            self.assertEqual(
                group_rows[0].supplier_name,
                "示例乙",
                "更便宜的示例乙应排名第一",
            )


class M9ADiscoveryKeywordTests(unittest.TestCase):
    def test_brand_keyword_queries_are_derived(self) -> None:
        intake = parse_requirement_universal(DUAL_REQUEST, mode="offline")
        queries = derive_search_keywords(intake.spec)
        joined = " | ".join(queries)
        for brand in ("联想", "浪潮", "华为", "华三", "戴尔", "惠普", "易点云"):
            self.assertIn(brand, joined, brand)
        self.assertIn("深圳", joined)
        self.assertIn("租赁", joined)
        self.assertEqual(len(queries), len(set(queries)), "检索词必须去重")


if __name__ == "__main__":
    unittest.main()
