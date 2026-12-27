"""TDD tests for CCGPT S1 first-class Agent & AgentGroup SQLite store."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from services.task.agent_store import AgentRecord, AgentStore
from services.task.schemas import CallTaskSpec, SupplierRef


PROFILES_DIR = Path(__file__).resolve().parents[2] / "services" / "task" / "profiles"


class AgentStoreTests(unittest.TestCase):
    def test_clone_from_builtin_profile_creates_draft_without_mutating_profile_file(self) -> None:
        profile_path = PROFILES_DIR / "workstation_rental_dual.json"
        before_bytes = profile_path.read_bytes()
        before_mtime = profile_path.stat().st_mtime_ns

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "agents.db"
            store = AgentStore(db_path=db_path)
            cloned = store.clone_from_profile(
                "workstation_rental_dual",
                name="工作站双档询价克隆版",
            )
            self.assertIsInstance(cloned, AgentRecord)
            self.assertEqual(cloned.status, "draft")
            self.assertEqual(cloned.source_profile_id, "workstation_rental_dual")
            self.assertEqual(cloned.name, "工作站双档询价克隆版")
            self.assertTrue(cloned.opening_template.strip())
            self.assertLessEqual(len(cloned.system_prompt), 1200)
            self.assertGreater(len(cloned.system_prompt), 0)

            # Mutate the cloned agent and save back
            cloned.opening_template = "您好，我们这边想租几台塔式工作站，方便报个价吗？"
            cloned.system_prompt = "只问低配和高配两档月租与现货。"
            updated = store.save_agent(cloned)
            self.assertEqual(updated.opening_template, cloned.opening_template)
            self.assertEqual(updated.status, "draft")

        after_bytes = profile_path.read_bytes()
        after_mtime = profile_path.stat().st_mtime_ns
        self.assertEqual(before_bytes, after_bytes)
        self.assertEqual(before_mtime, after_mtime)
        # Ensure JSON remains intact
        self.assertEqual(json.loads(after_bytes.decode("utf-8"))["profile_id"], "workstation_rental_dual")

    def test_create_agent_rejects_empty_name_or_invalid_direction(self) -> None:
        store = AgentStore(":memory:")
        for bad_name in ("", "   ", "\n\t"):
            with self.subTest(bad_name=repr(bad_name)):
                with self.assertRaises(ValueError):
                    store.create_agent(name=bad_name)

        with self.assertRaises(ValueError):
            store.create_agent(name="a" * 81)

        with self.assertRaises(ValueError):
            store.create_agent(name="合法名称", direction="sideways")  # type: ignore[arg-type]

        with self.assertRaises(ValueError):
            store.save_agent(
                {
                    "agent_id": "agent_bad",
                    "name": "",
                    "direction": "outbound",
                }
            )

    def test_publish_requires_non_empty_opening_template(self) -> None:
        store = AgentStore(":memory:")
        draft = store.create_agent(
            name="无开场白智能体",
            opening_template="   ",
            system_prompt="简短提示词",
        )
        self.assertEqual(draft.status, "draft")

        with self.assertRaises(ValueError) as ctx:
            store.publish_agent(draft.agent_id)
        self.assertEqual(str(ctx.exception), "opening_template_required")

        # Complete opening_template, then publish succeeds
        draft.opening_template = "您好，请问贵司有工业级工作站出租吗？"
        store.save_agent(draft)
        published = store.publish_agent(draft.agent_id)
        self.assertEqual(published.status, "published")

        reloaded = store.get_agent(draft.agent_id)
        self.assertIsNotNone(reloaded)
        assert reloaded is not None
        self.assertEqual(reloaded.status, "published")

    def test_create_agent_from_one_sentence_request_uses_offline_intake(self) -> None:
        store = AgentStore(":memory:")
        created = store.create_from_request(
            "帮我找深圳供应商租赁5台工业级GPU服务器，租期6个月，确认现货和含税月租",
            direction="outbound",
            mode="offline",
        )
        self.assertEqual(created.status, "draft")
        self.assertEqual(created.direction, "outbound")
        self.assertTrue(created.name.strip())
        self.assertLessEqual(len(created.name), 80)
        self.assertTrue(created.opening_template.strip())
        self.assertLessEqual(len(created.system_prompt), 1200)
        self.assertTrue(created.task_spec)
        self.assertIn("target_fields", created.task_spec)

    def test_group_filter_and_delete_roundtrip_in_memory(self) -> None:
        store = AgentStore(":memory:")
        groups = store.list_groups()
        group_ids = [g["group_id"] for g in groups]
        self.assertIn("default", group_ids)

        store.save_group("sales_out", name="外呼询价组", description="采购外呼", sort_order=1)
        store.save_group("support_in", name="呼入客服组", description="售后呼入", sort_order=2)

        a1 = store.create_agent(name="外呼A", group_id="sales_out", direction="outbound", opening_template="您好")
        a2 = store.create_agent(name="呼入B", group_id="support_in", direction="inbound", opening_template="您好")
        store.publish_agent(a2.agent_id)

        self.assertEqual([a.agent_id for a in store.list_agents(group_id="sales_out")], [a1.agent_id])
        self.assertEqual([a.agent_id for a in store.list_agents(status="published")], [a2.agent_id])
        self.assertEqual([a.agent_id for a in store.list_agents(direction="inbound")], [a2.agent_id])

        deleted = store.delete_agent(a1.agent_id)
        self.assertTrue(deleted)
        self.assertIsNone(store.get_agent(a1.agent_id))
        self.assertFalse(store.delete_agent(a1.agent_id))

    def test_compile_agent_to_call_spec_builds_valid_call_spec(self) -> None:
        store = AgentStore(":memory:")
        cloned = store.clone_from_profile("workstation_rental_dual", name="编译测试")
        cloned.opening_template = "您好，我是深圳觅拓的，想问下工作站租赁报价。"
        store.save_agent(cloned)

        supplier = SupplierRef(supplier_id="sup_01", name="华强北租赁", phone="19221659824")
        call_spec = store.compile_agent_to_call_spec(cloned.agent_id, supplier=supplier)
        self.assertIsInstance(call_spec, CallTaskSpec)
        self.assertEqual(call_spec.supplier.supplier_id, "sup_01")
        self.assertIsNotNone(call_spec.prompt_config)
        assert call_spec.prompt_config is not None
        self.assertEqual(call_spec.prompt_config.opening_template, cloned.opening_template)
        self.assertEqual(call_spec.prompt_config.decision_mode, "llm_driven")


if __name__ == "__main__":
    unittest.main()
