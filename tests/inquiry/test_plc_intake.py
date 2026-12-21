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


if __name__ == "__main__":
    unittest.main()
