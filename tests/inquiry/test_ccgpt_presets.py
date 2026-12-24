"""Tests for modular conversation_presets, skill_overrides, and static prompt budget."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import pydantic

ROOT = Path(__file__).resolve().parents[2]
_AGENT_DIR = str(ROOT / "services" / "agent")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if _AGENT_DIR not in sys.path:
    sys.path.insert(0, _AGENT_DIR)

from services.task.main_agent import compile_call_tasks, load_profile  # noqa: E402
from services.task.schemas.prompt_config import (  # noqa: E402
    CONVERSATION_PRESET_IDS,
    DEFAULT_CONVERSATION_PRESETS,
    PromptConfig,
    _VERBATIM_LINE_RE,
)
from services.conversation.prompt_builder import (  # noqa: E402
    CONVERSATION_PRESETS,
    SPOKEN_STYLE,
    build_chat_brain_prompt,
    render_conversation_presets_text,
)


class ConversationPresetSchemaTests(unittest.TestCase):
    def test_defaults_and_constants(self) -> None:
        self.assertEqual(
            CONVERSATION_PRESET_IDS,
            ("colloquial_short", "confirm_key_facts", "role_boundary", "no_filler_stack"),
        )
        self.assertEqual(
            DEFAULT_CONVERSATION_PRESETS,
            ("colloquial_short", "confirm_key_facts", "role_boundary"),
        )
        cfg = PromptConfig()
        self.assertEqual(
            cfg.conversation_presets,
            ["colloquial_short", "confirm_key_facts", "role_boundary"],
        )
        self.assertEqual(cfg.skill_overrides, {})

    def test_rejects_unknown_preset_name(self) -> None:
        with self.assertRaises(pydantic.ValidationError):
            PromptConfig(conversation_presets=["colloquial_short", "nonexistent_preset"])  # type: ignore[list-item]

    def test_rejects_verbatim_quoted_talk_track_in_skill_overrides(self) -> None:
        with self.assertRaises(pydantic.ValidationError):
            PromptConfig(
                skill_overrides={
                    "opening": {
                        "fallback_line": "「您好请问是深圳觅拓采购负责人吗」",
                    }
                }
            )
        with self.assertRaises(pydantic.ValidationError):
            PromptConfig(
                skill_overrides={
                    "barge_in": {
                        "nested": ["\u201c这是一段超过八个字的整句台词模板\u201d"],
                    }
                }
            )

    def test_accepts_numeric_and_short_skill_overrides(self) -> None:
        cfg = PromptConfig(
            skill_overrides={
                "opening": {"lead_silence_s": 0.8},
                "barge_in": {"guard_s": 2.0},
            }
        )
        self.assertEqual(cfg.skill_overrides["opening"]["lead_silence_s"], 0.8)
        self.assertEqual(cfg.skill_overrides["barge_in"]["guard_s"], 2.0)


class ProfileCompilationAndPresetRenderingTests(unittest.TestCase):
    def test_profiles_preserve_presets_and_skill_overrides_after_compilation(self) -> None:
        for pid in ("workstation_rental_dual", "plc_replacement"):
            task = compile_call_tasks(load_profile(pid))[0]
            cfg = task.prompt_config
            self.assertIsNotNone(cfg, f"{pid} must have prompt_config")
            self.assertEqual(
                cfg.conversation_presets,
                ["colloquial_short", "confirm_key_facts", "role_boundary"],
                f"{pid} default conversation_presets mismatch",
            )
            self.assertEqual(
                cfg.skill_overrides.get("opening", {}).get("lead_silence_s"),
                0.8,
                f"{pid} opening.lead_silence_s mismatch",
            )
            self.assertEqual(
                cfg.skill_overrides.get("barge_in", {}).get("guard_s"),
                2.0,
                f"{pid} barge_in.guard_s mismatch",
            )

    def test_preset_texts_are_compact_and_not_verbatim_scripts(self) -> None:
        self.assertEqual(set(CONVERSATION_PRESETS.keys()), set(CONVERSATION_PRESET_IDS))
        for preset_id, text in CONVERSATION_PRESETS.items():
            self.assertTrue(text.strip(), f"{preset_id} must be non-empty")
            self.assertLessEqual(len(text), 60, f"{preset_id} exceeds 60 chars: {len(text)}")
            self.assertIsNone(
                _VERBATIM_LINE_RE.search(text),
                f"{preset_id} contains verbatim quoted script: {text!r}",
            )

    def test_toggling_presets_updates_rendered_prompt(self) -> None:
        self.assertEqual(render_conversation_presets_text([]), "")
        self.assertEqual(render_conversation_presets_text(None), "")

        spec = load_profile("workstation_rental_dual").model_copy(deep=True)
        spec.prompt_config.conversation_presets = []
        prompt_empty = build_chat_brain_prompt(compile_call_tasks(spec)[0])
        self.assertNotIn("预设：", prompt_empty)

        spec.prompt_config.conversation_presets = ["colloquial_short"]
        prompt_one = build_chat_brain_prompt(compile_call_tasks(spec)[0])
        self.assertIn("预设：", prompt_one)
        self.assertIn(CONVERSATION_PRESETS["colloquial_short"], prompt_one)
        self.assertNotIn(CONVERSATION_PRESETS["no_filler_stack"], prompt_one)

        spec.prompt_config.conversation_presets = list(CONVERSATION_PRESET_IDS)
        prompt_all = build_chat_brain_prompt(compile_call_tasks(spec)[0])
        for preset_id in CONVERSATION_PRESET_IDS:
            self.assertIn(CONVERSATION_PRESETS[preset_id], prompt_all)

    def test_static_prompt_budget_under_1200_with_all_presets_and_wechat_id(self) -> None:
        """Review Focus #4: <= 1,200 chars with 11-digit colleague_wechat_id + all 4 presets."""
        for pid in ("workstation_rental_dual", "plc_replacement"):
            spec = load_profile(pid).model_copy(deep=True)
            spec.buyer_facts.colleague_wechat_id = "13660199577"
            spec.prompt_config.conversation_presets = list(CONVERSATION_PRESET_IDS)
            prompt = build_chat_brain_prompt(compile_call_tasks(spec)[0])
            self.assertLessEqual(
                len(prompt),
                1200,
                f"{pid} with 11-digit wechat_id + all 4 presets exceeded 1200 chars: {len(prompt)}",
            )
            self.assertIn("我方微信号：13660199577", prompt)
            for preset_id in CONVERSATION_PRESET_IDS:
                self.assertIn(CONVERSATION_PRESETS[preset_id], prompt)

    def test_spoken_style_importable_from_both_modules(self) -> None:
        from services.agent.consultation_voice import SPOKEN_STYLE as AGENT_SPOKEN_STYLE

        self.assertIs(AGENT_SPOKEN_STYLE, SPOKEN_STYLE)
        self.assertIn("不用书面腔和客服腔", SPOKEN_STYLE)


if __name__ == "__main__":
    unittest.main()
