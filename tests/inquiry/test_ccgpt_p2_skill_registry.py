"""CCGPT P2 Task 1 & Task 3 tests: 22x34 Skill Registry, default templates, and checkpointer CRUD."""
from __future__ import annotations

import unittest

from services.conversation.rules import RULES, SkillEngine
from services.conversation.skill_registry import (
    ACTION_CATALOG,
    TRIGGER_CATALOG,
    export_default_outbound_skills,
    validate_skill_item_payload,
)


class TestSkillRegistry(unittest.TestCase):
    def test_catalog_counts_exact_22_triggers_and_34_actions_across_6_categories(self) -> None:
        self.assertEqual(len(TRIGGER_CATALOG), 22)
        self.assertEqual(len(ACTION_CATALOG), 34)

        trigger_categories = {spec.category for spec in TRIGGER_CATALOG.values()}
        action_categories = {spec.category for spec in ACTION_CATALOG.values()}

        self.assertEqual(
            trigger_categories,
            {"semantic", "temporal", "call", "profile", "rule", "special"},
        )
        self.assertEqual(
            action_categories,
            {"flow", "dialogue", "outreach", "model_override", "tool_call", "environment"},
        )

        # Every catalog entry carries non-empty id, label, category, description
        for tid, spec in TRIGGER_CATALOG.items():
            self.assertEqual(spec.id, tid)
            self.assertTrue(spec.label.strip())
            self.assertTrue(spec.description.strip())
        for aid, spec in ACTION_CATALOG.items():
            self.assertEqual(spec.id, aid)
            self.assertTrue(spec.label.strip())
            self.assertTrue(spec.description.strip())

    def test_validate_rejects_unknown_trigger_and_unknown_action(self) -> None:
        bad_trigger = {
            "id": "bad_trig",
            "name": "非法触发器测试",
            "logic": "AND",
            "triggers": [{"trigger_type": "telepathy_detect", "params": {}}],
            "steps": [{"action_index": 1, "actions": [{"action_type": "skip_turn", "params": {}}]}],
        }
        with self.assertRaises(ValueError):
            validate_skill_item_payload(bad_trigger)

        bad_action = {
            "id": "bad_act",
            "name": "非法动作测试",
            "logic": "AND",
            "triggers": [{"trigger_type": "keyword_match", "params": {"any": ["喂"]}}],
            "steps": [{"action_index": 1, "actions": [{"action_type": "launch_rocket", "params": {}}]}],
        }
        with self.assertRaises(ValueError):
            validate_skill_item_payload(bad_action)

    def test_validate_rejects_bad_logic_and_negative_timeout(self) -> None:
        bad_logic = {
            "id": "bad_logic",
            "name": "非法逻辑",
            "logic": "XOR",
            "triggers": [{"trigger_type": "keyword_match", "params": {"any": ["喂"]}}],
            "steps": [{"action_index": 1, "actions": [{"action_type": "skip_turn", "params": {}}]}],
        }
        with self.assertRaises(ValueError):
            validate_skill_item_payload(bad_logic)

        neg_timeout = {
            "id": "neg_timeout",
            "name": "负超时",
            "logic": "AND",
            "triggers": [{"trigger_type": "keyword_match", "params": {"any": ["价格"]}}],
            "steps": [
                {
                    "action_index": 1,
                    "actions": [
                        {
                            "action_type": "call_webhook",
                            "params": {"endpoint": "https://example.com/hook", "timeout_s": -1},
                        }
                    ],
                }
            ],
        }
        with self.assertRaises(ValueError):
            validate_skill_item_payload(neg_timeout)

        zero_timeout = {
            "id": "zero_timeout",
            "name": "零超时",
            "logic": "AND",
            "triggers": [{"trigger_type": "keyword_match", "params": {"any": ["价格"]}}],
            "steps": [
                {
                    "action_index": 1,
                    "actions": [
                        {
                            "action_type": "call_mcp_tool",
                            "params": {"server": "erp", "tool": "quote", "timeout_s": 0},
                        }
                    ],
                }
            ],
        }
        with self.assertRaises(ValueError):
            validate_skill_item_payload(zero_timeout)

    def test_default_8_outbound_skills_all_pass_validation_and_rules_stay_9(self) -> None:
        self.assertEqual(len(RULES), 9)
        self.assertLessEqual(len(RULES), 10)

        defaults = export_default_outbound_skills()
        self.assertEqual(len(defaults), 8)

        seen_ids: set[str] = set()
        for raw in defaults:
            item = validate_skill_item_payload(raw)
            self.assertNotIn(item.id, seen_ids)
            seen_ids.add(item.id)
            self.assertTrue(item.triggers)
            self.assertTrue(item.steps)

    def test_skill_engine_dynamic_registry_lookup(self) -> None:
        engine = SkillEngine()
        trig_spec = engine.lookup_trigger_spec("keyword_match")
        act_spec = engine.lookup_action_spec("switch_tts_speed")
        self.assertIsNotNone(trig_spec)
        self.assertIsNotNone(act_spec)
        self.assertIsNone(engine.lookup_trigger_spec("nonexistent_trigger"))
        self.assertIsNone(engine.lookup_action_spec("nonexistent_action"))


class TestPluginSpecAndCheckpointer(unittest.TestCase):
    def test_plugin_spec_rejects_empty_endpoint_and_invalid_timeout(self) -> None:
        from services.conversation.skill_registry import validate_plugin_spec_payload

        with self.assertRaises(ValueError):
            validate_plugin_spec_payload(
                {
                    "id": "p_empty",
                    "kind": "webhook",
                    "name": "空地址",
                    "endpoint": "   ",
                    "timeout_s": 2.0,
                }
            )

        with self.assertRaises(ValueError):
            validate_plugin_spec_payload(
                {
                    "id": "p_low_to",
                    "kind": "mcp",
                    "name": "超时太短",
                    "endpoint": "mcp://erp/quote",
                    "timeout_s": 0.1,
                }
            )

        with self.assertRaises(ValueError):
            validate_plugin_spec_payload(
                {
                    "id": "p_high_to",
                    "kind": "client",
                    "name": "超时太长",
                    "endpoint": "client://notify",
                    "timeout_s": 60.0,
                }
            )

        ok = validate_plugin_spec_payload(
            {
                "id": "p_ok",
                "kind": "mcp",
                "name": "ERP 报价查询",
                "endpoint": "mcp://erp/quote",
                "method": "POST",
                "timeout_s": 2.5,
                "loading_voice": "我帮您查一下库存。",
                "headers": {"X-Mock": "1"},
                "input_schema": {"sku": "string"},
                "output_schema": {"price": "number"},
            }
        )
        self.assertEqual(ok.id, "p_ok")
        self.assertEqual(ok.kind, "mcp")
        self.assertEqual(ok.timeout_s, 2.5)

    def test_checkpointer_skill_group_and_plugin_roundtrip_in_memory(self) -> None:
        from services.task.runtime.checkpointer import SQLiteCheckpointer

        with SQLiteCheckpointer(db_path=":memory:") as cp:
            cp.save_skill_group(
                "grp_outbound",
                name="标准外呼技能组",
                description="默认外呼安全与促单规则",
                enabled=True,
            )
            groups = cp.list_skill_groups()
            self.assertEqual(len(groups), 1)
            self.assertEqual(groups[0]["group_id"], "grp_outbound")

            defaults = export_default_outbound_skills()
            cp.save_skill_item(defaults[0], group_id="grp_outbound")
            cp.save_skill_item(defaults[1], group_id="grp_outbound")

            items = cp.list_skill_items(group_id="grp_outbound")
            self.assertEqual(len(items), 2)
            self.assertEqual(items[0]["item_id"], defaults[0]["id"])

            cp.save_plugin_config(
                {
                    "id": "wecom_sales",
                    "kind": "webhook",
                    "name": "企微销售群通知",
                    "endpoint": "https://mock.local/wecom",
                    "method": "POST",
                    "timeout_s": 2.0,
                    "loading_voice": "稍等，我帮您登记一下。",
                }
            )
            plugins = cp.list_plugin_configs()
            self.assertEqual(len(plugins), 1)
            self.assertEqual(plugins[0]["id"], "wecom_sales")
            self.assertEqual(plugins[0]["kind"], "webhook")


if __name__ == "__main__":
    unittest.main()
