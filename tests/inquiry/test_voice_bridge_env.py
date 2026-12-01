"""M7 T7.1 0-token unit tests: web_voice_bridge MiniMax env compatibility.

Covers (offline, no network):
1. ``MINIMAX_VOICE`` alias equals ``MINIMAX_VOICE_ID`` (the latter keeps priority);
2. ``MINIMAX_TTS_SPEED`` float parsing with spec default 1.2 kept when unset /
   unparsable / out of the MiniMax [0.5, 2.0] range;
3. Missing keys (本机 .env 无 MINIMAX 键) never change current default behaviour.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from services.inquiry.channels.web_voice_bridge import (
    MINIMAX_TTS_SPEED_DEFAULT,
    resolve_minimax_tts_speed,
    resolve_minimax_voice_id,
)


def _without_minimax_env():
    """Env mapping with every MINIMAX voice/speed key forced unset (empty -> unset)."""
    overrides = {
        "MINIMAX_VOICE_ID": "",
        "MINIMAX_VOICE": "",
        "MINIMAX_TTS_SPEED": "",
    }
    return mock.patch.dict(os.environ, overrides)


class MinimaxVoiceAliasTests(unittest.TestCase):
    def test_defaults_when_no_env_keys(self) -> None:
        with _without_minimax_env():
            self.assertEqual(resolve_minimax_voice_id(), "moss")
            self.assertEqual(resolve_minimax_tts_speed(), MINIMAX_TTS_SPEED_DEFAULT)
            self.assertEqual(resolve_minimax_tts_speed(), 1.2)

    def test_minimax_voice_alias_is_read(self) -> None:
        with mock.patch.dict(os.environ, {"MINIMAX_VOICE_ID": "", "MINIMAX_VOICE": "moss_audio_abc123"}):
            self.assertEqual(resolve_minimax_voice_id(), "moss_audio_abc123")

    def test_minimax_voice_id_keeps_priority_over_alias(self) -> None:
        with mock.patch.dict(
            os.environ,
            {"MINIMAX_VOICE_ID": "moss_official", "MINIMAX_VOICE": "moss_alias"},
        ):
            self.assertEqual(resolve_minimax_voice_id(), "moss_official")

    def test_blank_values_fall_back_to_default(self) -> None:
        with mock.patch.dict(os.environ, {"MINIMAX_VOICE_ID": "   ", "MINIMAX_VOICE": ""}):
            self.assertEqual(resolve_minimax_voice_id(), "moss")


class MinimaxTtsSpeedTests(unittest.TestCase):
    def test_speed_env_parsed_as_float(self) -> None:
        with mock.patch.dict(os.environ, {"MINIMAX_TTS_SPEED": "1.15"}):
            self.assertAlmostEqual(resolve_minimax_tts_speed(), 1.15)

    def test_speed_integer_string_parsed(self) -> None:
        with mock.patch.dict(os.environ, {"MINIMAX_TTS_SPEED": "1"}):
            self.assertAlmostEqual(resolve_minimax_tts_speed(), 1.0)

    def test_speed_invalid_value_keeps_default_behaviour(self) -> None:
        for bad in ("abc", "", "  ", "1.2.3"):
            with mock.patch.dict(os.environ, {"MINIMAX_TTS_SPEED": bad}):
                self.assertEqual(resolve_minimax_tts_speed(), 1.2, bad)

    def test_speed_out_of_range_clamped_to_minimax_bounds(self) -> None:
        with mock.patch.dict(os.environ, {"MINIMAX_TTS_SPEED": "0.1"}):
            self.assertEqual(resolve_minimax_tts_speed(), 0.5)
        with mock.patch.dict(os.environ, {"MINIMAX_TTS_SPEED": "5"}):
            self.assertEqual(resolve_minimax_tts_speed(), 2.0)


class MinimaxKeyAbsentBehaviourTests(unittest.TestCase):
    def test_missing_minimax_key_does_not_change_defaults(self) -> None:
        """本机 .env 无 MINIMAX 键：resolver must stay on the built-in moss/1.2 defaults."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("MINIMAX_")}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(resolve_minimax_voice_id(), "moss")
            self.assertEqual(resolve_minimax_tts_speed(), 1.2)


if __name__ == "__main__":
    unittest.main()
