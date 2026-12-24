"""CCGPT P2 Task 2 tests: RuntimeOverrideController and SkillAudioVariantPool."""
from __future__ import annotations

import unittest

from services.agent.filler_audio import SkillAudioVariantPool
from services.agent.runtime_overrides import RuntimeOverrideController


class TestRuntimeOverridesAndAudioPool(unittest.TestCase):
    def test_runtime_override_clamps_out_of_range_pause_vad_speed_volume(self) -> None:
        ctrl = RuntimeOverrideController()

        r_pause_hi = ctrl.apply_action("set_max_pause_ms", {"max_pause_ms": 99999})
        self.assertTrue(r_pause_hi.applied)
        self.assertTrue(r_pause_hi.clamped)
        self.assertEqual(r_pause_hi.effective_value, 2000)

        r_pause_lo = ctrl.apply_action("set_max_pause_ms", {"max_pause_ms": 50})
        self.assertTrue(r_pause_lo.applied)
        self.assertTrue(r_pause_lo.clamped)
        self.assertEqual(r_pause_lo.effective_value, 300)

        r_vad_lo = ctrl.apply_action("set_vad_threshold", {"vad_threshold": -50})
        self.assertTrue(r_vad_lo.applied)
        self.assertTrue(r_vad_lo.clamped)
        self.assertEqual(r_vad_lo.effective_value, 0)

        r_vad_hi = ctrl.apply_action("set_vad_threshold", {"vad_threshold": 5000})
        self.assertTrue(r_vad_hi.applied)
        self.assertTrue(r_vad_hi.clamped)
        self.assertEqual(r_vad_hi.effective_value, 1000)

        r_speed_hi = ctrl.apply_action("switch_tts_speed", {"tts_speed": 5.0})
        self.assertTrue(r_speed_hi.applied)
        self.assertTrue(r_speed_hi.clamped)
        self.assertAlmostEqual(float(r_speed_hi.effective_value), 1.4, places=3)

        r_speed_lo = ctrl.apply_action("switch_tts_speed", {"tts_speed": 0.1})
        self.assertTrue(r_speed_lo.applied)
        self.assertTrue(r_speed_lo.clamped)
        self.assertAlmostEqual(float(r_speed_lo.effective_value), 0.7, places=3)

        r_vol_hi = ctrl.apply_action("switch_tts_volume", {"tts_volume": 9.9})
        self.assertTrue(r_vol_hi.applied)
        self.assertTrue(r_vol_hi.clamped)
        self.assertAlmostEqual(float(r_vol_hi.effective_value), 2.0, places=3)

        r_vol_lo = ctrl.apply_action("switch_tts_volume", {"tts_volume": 0.0})
        self.assertTrue(r_vol_lo.applied)
        self.assertTrue(r_vol_lo.clamped)
        self.assertAlmostEqual(float(r_vol_lo.effective_value), 0.2, places=3)

        # In-range values are applied without clamping
        r_ok = ctrl.apply_action("switch_tts_speed", {"tts_speed": 1.15})
        self.assertTrue(r_ok.applied)
        self.assertFalse(r_ok.clamped)
        self.assertAlmostEqual(float(r_ok.effective_value), 1.15, places=3)

        # Model/voice/asr string overrides
        r_llm = ctrl.apply_action("switch_llm_model", {"model": "qwen-plus"})
        self.assertTrue(r_llm.applied)
        self.assertFalse(r_llm.clamped)
        self.assertEqual(r_llm.effective_value, "qwen-plus")

        r_asr = ctrl.apply_action("switch_asr_provider", {"provider": "qwen_8k"})
        self.assertTrue(r_asr.applied)
        self.assertEqual(r_asr.effective_value, "qwen_8k")

        r_voice = ctrl.apply_action("switch_tts_voice", {"voice_id": "voice_warm_01"})
        self.assertTrue(r_voice.applied)
        self.assertEqual(r_voice.effective_value, "voice_warm_01")

        # Boost volume respects upper clamp 2.0
        ctrl.apply_action("switch_tts_volume", {"tts_volume": 1.8})
        r_boost = ctrl.apply_action("boost_volume", {"factor": 1.25})
        self.assertTrue(r_boost.applied)
        self.assertTrue(r_boost.clamped)
        self.assertAlmostEqual(float(r_boost.effective_value), 2.0, places=3)

    def test_runtime_override_rejects_unknown_action_without_crashing(self) -> None:
        ctrl = RuntimeOverrideController()
        res = ctrl.apply_action("unknown_magic_action", {"foo": "bar"})
        self.assertFalse(res.applied)
        self.assertFalse(res.clamped)
        self.assertIsNone(res.effective_value)
        self.assertTrue(res.reason)

    def test_audio_variant_pool_caps_100_and_never_repeats_adjacent(self) -> None:
        many = [f"clip_{i}" for i in range(150)]
        pool = SkillAudioVariantPool(many)
        self.assertEqual(len(pool.variants), 100)

        two = SkillAudioVariantPool(["a.wav", "b.wav"])
        picks = [two.pick_next() for _ in range(20)]
        for prev, curr in zip(picks, picks[1:]):
            self.assertNotEqual(prev, curr)

        # Single item pool returns that item without error
        single = SkillAudioVariantPool(["only.wav"])
        self.assertEqual(single.pick_next(), "only.wav")
        self.assertEqual(single.pick_next(), "only.wav")

    def test_audio_variant_pool_empty_returns_none(self) -> None:
        pool = SkillAudioVariantPool([])
        self.assertIsNone(pool.pick_next())

        pool_ws = SkillAudioVariantPool(["   ", ""])
        self.assertIsNone(pool_ws.pick_next())


if __name__ == "__main__":
    unittest.main()
