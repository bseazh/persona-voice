"""TDD tests for propagating cloned tts_voice from AgentRecord -> CallTaskSpec -> MinimaxTTS."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.agent.minimax_tts import MinimaxTTS
from services.task.agent_store import (
    AgentRecord,
    AgentStore,
    default_advanced_voice,
    extract_tts_voice_from_call_task_spec,
)


class TestVoiceCloneTtsWiring(unittest.TestCase):
    def test_compile_agent_forwards_custom_tts_voice_and_ignores_default(self) -> None:
        adv_custom = default_advanced_voice()
        adv_custom["tts_voice"] = "pv_clone_workstation_9988"
        rec_custom = AgentRecord(
            agent_id="ag_clone_1",
            name="克隆音色工作站",
            opening_template="您好，请问工作站怎么租？",
            advanced_voice=adv_custom,
        )
        spec_custom = AgentStore.compile_agent_record_to_call_spec(rec_custom)
        self.assertEqual(spec_custom.prompt_config.tts_voice, "pv_clone_workstation_9988")
        self.assertEqual(
            extract_tts_voice_from_call_task_spec(spec_custom.model_dump(mode="json")),
            "pv_clone_workstation_9988",
        )

        adv_default = default_advanced_voice()
        adv_default["tts_voice"] = "default"
        rec_default = AgentRecord(
            agent_id="ag_clone_2",
            name="默认音色工作站",
            opening_template="您好，请问工作站怎么租？",
            advanced_voice=adv_default,
        )
        spec_default = AgentStore.compile_agent_record_to_call_spec(rec_default)
        self.assertEqual(spec_default.prompt_config.tts_voice, "")
        self.assertEqual(
            extract_tts_voice_from_call_task_spec(spec_default.model_dump(mode="json")),
            "",
        )

    def test_extract_tts_voice_handles_malformed_spec_safely(self) -> None:
        self.assertEqual(extract_tts_voice_from_call_task_spec(None), "")
        self.assertEqual(extract_tts_voice_from_call_task_spec({}), "")
        self.assertEqual(
            extract_tts_voice_from_call_task_spec({"prompt_config": {"tts_voice": "default"}}),
            "",
        )
        self.assertEqual(
            extract_tts_voice_from_call_task_spec({"prompt_config": {"tts_voice": "  pv_clone_abc123  "}}),
            "pv_clone_abc123",
        )

    def test_minimax_tts_uses_explicit_tts_voice_and_falls_back_on_default(self) -> None:
        with patch.dict(os.environ, {"MINIMAX_VOICE_ID": "env_voice_1"}, clear=False):
            tts_custom = MinimaxTTS(tts_voice="pv_clone_workstation_9988")
            self.assertEqual(tts_custom.tts_voice, "pv_clone_workstation_9988")

            tts_default = MinimaxTTS(tts_voice="default")
            self.assertEqual(tts_default.tts_voice, "env_voice_1")

            tts_empty = MinimaxTTS(tts_voice="")
            self.assertEqual(tts_empty.tts_voice, "env_voice_1")


if __name__ == "__main__":
    unittest.main()
