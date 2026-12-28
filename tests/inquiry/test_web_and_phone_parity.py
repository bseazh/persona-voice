"""TDD tests locking 1:1 parity between web-test-* voice testing and real-phone outbound calls."""
from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.agent.room_kind import (
    is_real_device_room,
    should_wait_for_hello,
    uses_phone_voice_controller,
)
from services.conversation.prompt_builder import (
    build_chat_brain_prompt,
    render_opening_template,
)
from services.task.agent_store import AgentRecord, AgentStore


class TestWebAndPhoneParity(unittest.TestCase):
    def test_create_from_request_uses_short_identity_opening_and_base_guidelines(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = AgentStore(db_path=Path(tmpdir) / "agents.db")
            rec = store.create_from_request(
                "帮我找深圳实体工作站租赁供应商，问 4070 和 4090 月租报价",
                mode="offline",
            )
            self.assertEqual(rec.opening_template, "你好，请问是{supplier_short}吗？")
            self.assertLessEqual(len(rec.system_prompt), 1200)

            spec = store.compile_agent_to_call_spec(rec.agent_id)
            self.assertEqual(spec.supplier.name, "智回")
            self.assertEqual(render_opening_template(spec), "你好，请问是智回吗？")
            self.assertTrue(spec.prompt_config.inherit_base_guidelines)
            gids = {g.id for g in spec.prompt_config.guidelines}
            for expected_id in (
                "plain_short",
                "ack_then_ask",
                "interrupted_ack",
                "opening_intent",
                "impatient",
                "wechat_pitch",
                "wrong_number",
            ):
                self.assertIn(expected_id, gids)

            chat_prompt = build_chat_brain_prompt(spec)
            self.assertLessEqual(len(chat_prompt), 1200)

    def test_compile_legacy_agent_record_still_merges_base_phone_guidelines(self) -> None:
        legacy = AgentRecord(
            agent_id="ag_legacy_1",
            name="旧草稿工作站人设",
            opening_template="你好，请问是{supplier_short}吗？",
            task_spec={},
        )
        spec = AgentStore.compile_agent_record_to_call_spec(legacy)
        self.assertTrue(spec.prompt_config.inherit_base_guidelines)
        gids = {g.id for g in spec.prompt_config.guidelines}
        self.assertIn("plain_short", gids)
        self.assertIn("interrupted_ack", gids)
        self.assertEqual(render_opening_template(spec), "你好，请问是智回吗？")

    def test_web_test_room_shares_voice_controller_and_wait_for_hello_without_sip_leak(self) -> None:
        self.assertFalse(is_real_device_room("web-test-abc"))
        self.assertTrue(uses_phone_voice_controller("web-test-abc"))
        self.assertTrue(uses_phone_voice_controller("sim-ai-123"))
        self.assertTrue(uses_phone_voice_controller("consult-456"))
        self.assertFalse(uses_phone_voice_controller("demo-room"))

        self.assertTrue(should_wait_for_hello("pipeline", True, "web-test-abc"))
        self.assertFalse(should_wait_for_hello("pipeline", True, "demo-room"))
        self.assertTrue(should_wait_for_hello("pipeline-minimax", True))
        self.assertFalse(should_wait_for_hello("pipeline", False, "web-test-abc"))

    def test_noop_voice_journal_satisfies_voice_controller_contract(self) -> None:
        from services.agent.room_kind import NoopVoiceJournal

        j = NoopVoiceJournal()
        j.emit("test_event", {"ok": True})

        async def _run() -> dict:
            status = await j.request("heartbeat")
            await j.flush()
            await j.close()
            return status

        status = asyncio.run(_run())
        self.assertEqual(status.get("closed"), False)
        self.assertEqual(status.get("ending"), False)

    def test_base_guidelines_cover_segmented_number_dictation_within_budget(self) -> None:
        from services.task.main_agent.intake import load_profile

        spec = load_profile("workstation_rental_dual")
        wechat = next((g for g in spec.prompt_config.guidelines if g.id == "wechat_pitch"), None)
        self.assertIsNotNone(wechat)
        self.assertIn("分段报号", wechat.do)
        self.assertIn("11位", wechat.do)
        for profile_id in ("workstation_rental_dual", "plc_replacement"):
            p_spec = load_profile(profile_id)
            from services.task.schemas.call_task import CallTaskSpec, SupplierRef

            call_spec = CallTaskSpec.from_inquiry_task(
                p_spec,
                supplier=SupplierRef(supplier_id="s1", name="智回", phone="19221659824"),
                call_task_id=f"call_{profile_id}",
            )
            prompt = build_chat_brain_prompt(call_spec)
            self.assertLessEqual(len(prompt), 1200, f"{profile_id} prompt exceeded 1200 chars: {len(prompt)}")


if __name__ == "__main__":
    unittest.main()
