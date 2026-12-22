"""Behavior tests for PLC replacement profile registration & GoalLedger expansion."""
from __future__ import annotations

import unittest

from services.ledger.goal_manager.ledger import GoalLedger
from services.task.main_agent.compiler import compile_call_tasks
from services.task.main_agent.intake import list_profiles, parse_requirement_universal
from services.task.schemas import SupplierRef


class PlcProfileIntakeTests(unittest.TestCase):
    def test_list_profiles_puts_plc_replacement_first(self) -> None:
        profiles = list_profiles()
        self.assertGreaterEqual(len(profiles), 1)
        self.assertEqual(profiles[0].profile_id, "plc_replacement")

    def test_parse_requirement_hits_plc_replacement_and_expands_goals(self) -> None:
        text = (
            "您好，我们是深圳市觅拓机器人科技有限公司，目前在研发智能分选设备，"
            "测试单元采用西门子 S7-1200 G2，型号 6ES7214-1AH50-0XB0，"
            "想了解贵司是否有这款国产 PLC 推荐，价格多少，有现货么，开专票吧"
        )
        out = parse_requirement_universal(text, llm_complete=None)
        spec = out.spec
        self.assertEqual(spec.profile_id, "plc_replacement")
        self.assertEqual(len(spec.target_fields), 6)
        call_task = compile_call_tasks(
            spec,
            [SupplierRef(supplier_id="samkoon_sz", name="显控科技（深圳）", phone="13802559061")],
        )[0]
        ledger = GoalLedger.from_call_task(call_task)
        self.assertEqual(len(ledger.goals), 6)
        labels = {g.field_id for g in ledger.goals.values()}
        self.assertTrue(
            {"has_replacement", "recommended_model", "unit_price", "stock_status", "invoice_support"}.issubset(
                labels
            )
        )
        self.assertIsNotNone(call_task.prompt_config)
        self.assertIn("{supplier_short}", call_task.prompt_config.opening_template)
        triggers = {g.on for g in call_task.prompt_config.guidelines}
        self.assertTrue({"always", "interrupted", "silent"}.issubset(triggers))
        # 禁止在模板/话术中出现长订货号，避免 TTS 逐字符播报。
        serialized = call_task.model_dump_json()
        self.assertNotIn("6ES7214", serialized)
        self.assertNotIn("0XB0", serialized)
        # 开票项只扣核心 Goal（口语化「专票」，不写死过细税率官腔）。
        invoice_field = next(f for f in spec.target_fields if f.id == "invoice_support")
        self.assertEqual(invoice_field.label, "能否开专票")
        self.assertNotIn("13%", invoice_field.question_hint or "")

    def test_intake_extracts_surname_and_keeps_oral_universal_prompts(self) -> None:
        from services.task.main_agent.intake import build_dynamic_compile_prompt

        # 固定模板命中时，原文姓氏自动覆盖 buyer_facts.caller_surname
        out_plc = parse_requirement_universal(
            "我姓林，深圳觅拓做智能分选设备，想找西门子 S7-1200 G2 的国产 PLC 替代。",
            mode="offline",
        )
        self.assertIsNotNone(out_plc.spec.buyer_facts)
        self.assertEqual(out_plc.spec.buyer_facts.caller_surname, "林")

        # 未知行业离线兜底模板 0 处「贵司」，且同样提取姓氏
        out_uni = parse_requirement_universal(
            "联系人陈工，需要深圳办公室每周两次保洁服务报价。",
            mode="offline",
        )
        self.assertIsNotNone(out_uni.spec.buyer_facts)
        self.assertEqual(out_uni.spec.buyer_facts.caller_surname, "陈")
        for f in out_uni.spec.target_fields:
            self.assertNotIn("贵司", f.question_hint or "")

        # DeepSeek 动态编译提示词显式包含去 AI 味口语约束与核心 Goal 减法规则
        compile_prompt = build_dynamic_compile_prompt("帮我找深圳 CNC 铝合金打样工厂")
        self.assertIn("口语化去 AI 味", compile_prompt)
        self.assertIn("能否开专票", compile_prompt)
        self.assertIn("核心决策 Goal", compile_prompt)

    def test_detect_verbatim_repeat_catches_repeated_tail_question(self) -> None:
        from services.conversation.turn import detect_verbatim_repeat

        prev = ["好的，我深圳觅拓这边，想问下西门子 S7-1200G2 的国产替代，你们有对应款吗？"]
        curr = "具体的订货号我加微信把文字发您核对。先问下，西门子 S7-1200G2 的国产替代，你们有对应款吗？"
        quoted, sim = detect_verbatim_repeat(prev, curr)
        self.assertIsNotNone(quoted)
        self.assertGreater(sim, 0.68)

        # 正常的下一轮不同问题不应误判。
        next_q = "好的了解。那这款含税价格大概多少呢？"
        quoted2, sim2 = detect_verbatim_repeat(prev, next_q)
        self.assertIsNone(quoted2)
        self.assertEqual(sim2, 0.0)


if __name__ == "__main__":
    unittest.main()
