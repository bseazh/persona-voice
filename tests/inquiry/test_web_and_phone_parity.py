"""TDD tests locking 1:1 parity between web-test-* voice testing and real-phone outbound calls."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
AGENT_DIR = ROOT / "services" / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from services.agent.room_kind import (
    is_real_device_room,
    should_wait_for_hello,
    uses_phone_voice_controller,
)
from services.conversation.prompt_builder import (
    build_chat_brain_prompt,
    render_opening_template,
)
from services.task.agent_store import AgentRecord, AgentStore, default_advanced_voice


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

    def test_compile_agent_propagates_bucket_a_advanced_voice_to_skill_overrides(self) -> None:
        from services.task.main_agent.intake import load_profile

        base_spec = load_profile("workstation_rental_dual").model_dump(mode="json")
        base_spec["prompt_config"]["skill_overrides"] = {
            "vad": {"timeout_s": 2.2},
            "opening": {"lead_silence_s": 0.8, "extra_flag": True},
            "custom_rule": {"enabled": False},
        }
        adv = default_advanced_voice()
        adv.update(
            {
                "interruption_ms": 650,
                "max_pause_ms": 1350,
                "barge_in_guard_s": 1.8,
                "opening_lead_silence_s": 1.1,
                "tts_speed": 1.25,
            }
        )
        rec = AgentRecord(
            agent_id="ag_adv_1",
            name="声学参数透传测试",
            opening_template="你好，请问是{supplier_short}吗？",
            advanced_voice=adv,
            task_spec=base_spec,
        )
        compiled = AgentStore.compile_agent_record_to_call_spec(rec)
        overrides = compiled.prompt_config.skill_overrides
        self.assertEqual(overrides["opening"]["lead_silence_s"], 1.1)
        self.assertTrue(overrides["opening"]["extra_flag"])
        self.assertEqual(overrides["barge_in"]["guard_s"], 1.8)
        self.assertEqual(overrides["interruption"]["interruption_ms"], 650)
        self.assertEqual(overrides["endpointing"]["max_pause_ms"], 1350)
        self.assertEqual(overrides["tts"]["tts_speed"], 1.25)
        self.assertEqual(overrides["vad"]["timeout_s"], 2.2)
        self.assertEqual(overrides["custom_rule"], {"enabled": False})

        # Out-of-range values clamp safely to eval_script_store / skill_registry bounds
        rec_low = rec.model_copy(
            update={
                "advanced_voice": {
                    "interruption_ms": 10,
                    "max_pause_ms": 50,
                    "barge_in_guard_s": -1.0,
                    "opening_lead_silence_s": -0.5,
                    "tts_speed": 0.1,
                }
            }
        )
        ov_low = AgentStore.compile_agent_record_to_call_spec(rec_low).prompt_config.skill_overrides
        self.assertEqual(ov_low["interruption"]["interruption_ms"], 100)
        self.assertEqual(ov_low["endpointing"]["max_pause_ms"], 300)
        self.assertEqual(ov_low["barge_in"]["guard_s"], 0.0)
        self.assertEqual(ov_low["opening"]["lead_silence_s"], 0.0)
        self.assertEqual(ov_low["tts"]["tts_speed"], 0.7)

        rec_high = rec.model_copy(
            update={
                "advanced_voice": {
                    "interruption_ms": 99999,
                    "max_pause_ms": 99999,
                    "barge_in_guard_s": 99.0,
                    "opening_lead_silence_s": 10.0,
                    "tts_speed": 5.0,
                }
            }
        )
        ov_high = AgentStore.compile_agent_record_to_call_spec(rec_high).prompt_config.skill_overrides
        self.assertEqual(ov_high["interruption"]["interruption_ms"], 5000)
        self.assertEqual(ov_high["endpointing"]["max_pause_ms"], 2000)
        self.assertEqual(ov_high["barge_in"]["guard_s"], 5.0)
        self.assertEqual(ov_high["opening"]["lead_silence_s"], 3.0)
        self.assertEqual(ov_high["tts"]["tts_speed"], 1.4)

        # Dirty values never raise and do not clobber existing overrides
        rec_dirty = rec.model_copy(
            update={
                "advanced_voice": {
                    "interruption_ms": True,
                    "max_pause_ms": "not_a_number",
                    "barge_in_guard_s": None,
                    "opening_lead_silence_s": float("nan"),
                    "tts_speed": float("inf"),
                }
            }
        )
        ov_dirty = AgentStore.compile_agent_record_to_call_spec(rec_dirty).prompt_config.skill_overrides
        self.assertEqual(ov_dirty["opening"]["lead_silence_s"], 0.8)
        self.assertEqual(ov_dirty["vad"]["timeout_s"], 2.2)

    def test_minimax_tts_accepts_and_clamps_speech_rate_with_env_fallback(self) -> None:
        from services.agent.minimax_tts import MinimaxTTS

        with patch.dict(os.environ, {"MINIMAX_TTS_SPEED": "1.15"}, clear=False):
            tts_env = MinimaxTTS()
            self.assertAlmostEqual(tts_env.speech_rate, 1.15)
            self.assertAlmostEqual(tts_env._voice_setting()["speed"], 1.15)

            tts_custom = MinimaxTTS(speech_rate=1.3)
            self.assertAlmostEqual(tts_custom.speech_rate, 1.3)
            self.assertAlmostEqual(tts_custom._voice_setting()["speed"], 1.3)

            self.assertAlmostEqual(MinimaxTTS(speech_rate=0.1).speech_rate, 0.5)
            self.assertAlmostEqual(MinimaxTTS(speech_rate=3.5).speech_rate, 2.0)
            self.assertAlmostEqual(MinimaxTTS(speech_rate=True).speech_rate, 1.15)  # type: ignore[arg-type]

    def test_agent_runtime_resolvers_consume_compiled_overrides_for_web_and_phone(self) -> None:
        from services.agent.agent import (
            _configuration_for_web_test_room,
            _resolve_endpoint_max_delay_s,
            _resolve_interruption_min_duration_s,
            _resolve_tts_speed,
        )
        from services.agent.consultation_voice import ConsultationAssistant
        from services.agent.minimax_tts import MinimaxTTS
        from services.agent.opening_audio import resolve_opening_lead_silence_s

        adv = default_advanced_voice()
        adv.update(
            {
                "interruption_ms": 700,
                "max_pause_ms": 1400,
                "barge_in_guard_s": 1.5,
                "opening_lead_silence_s": 0.9,
                "tts_speed": 1.2,
            }
        )
        rec = AgentRecord(
            agent_id="ag_runtime_parity",
            name="双端声学一致测试",
            opening_template="你好，请问是{supplier_short}吗？",
            advanced_voice=adv,
        )
        compiled = AgentStore.compile_agent_record_to_call_spec(rec)
        spec_json = compiled.model_dump(mode="json")

        # Web-test room unpacks configuration from room metadata; phone gets it from journal.start()
        web_cfg = _configuration_for_web_test_room(
            "web-test-parity-1",
            json.dumps({"call_task_spec": spec_json}, ensure_ascii=False),
        )
        phone_cfg = {"call_task_spec": spec_json}

        for cfg in (web_cfg, phone_cfg):
            overrides = cfg["call_task_spec"]["prompt_config"]["skill_overrides"]
            self.assertAlmostEqual(
                _resolve_interruption_min_duration_s(overrides, default_s=0.45),
                0.7,
            )
            self.assertAlmostEqual(
                _resolve_endpoint_max_delay_s(overrides, default_s=1.5),
                1.4,
            )
            speed = _resolve_tts_speed(overrides)
            self.assertAlmostEqual(speed, 1.2)
            self.assertAlmostEqual(MinimaxTTS(speech_rate=speed).speech_rate, 1.2)
            self.assertAlmostEqual(resolve_opening_lead_silence_s(overrides), 0.9)

            assistant = ConsultationAssistant(None, "test", None)
            assistant.turn_policy.set_skill_overrides(overrides)
            self.assertAlmostEqual(assistant._resolve_barge_in_guard_s(), 1.5)

        # Fallback to env / defaults when overrides absent
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VOICE_INTERRUPTION_MIN_S", None)
            os.environ.pop("VOICE_ENDPOINT_MAX_S", None)
            self.assertAlmostEqual(
                _resolve_interruption_min_duration_s(None, default_s=0.65),
                0.65,
            )
            self.assertAlmostEqual(
                _resolve_endpoint_max_delay_s(None, default_s=1.5),
                1.5,
            )
            self.assertIsNone(_resolve_tts_speed(None))


if __name__ == "__main__":
    unittest.main()
