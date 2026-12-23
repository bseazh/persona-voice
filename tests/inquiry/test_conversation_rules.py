"""Phase 3 FR-013：规则清单 20 条合并为 10 条——每条仍有测试（验收标准）。

清单本体：``services/conversation/rules.RULES``。这里既断言清单完整性
（10 条、编号连续、字段齐全、原 20 条一条不丢），也断言每条规则的关键行为。
"""
from __future__ import annotations

import importlib
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "services" / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from services.conversation import rules  # noqa: E402
from services.conversation.rules import (  # noqa: E402
    HELLO_STEP1_REPLY,
    HELLO_STEP2_REPLY,
    HELLO_STEP3_WECHAT_HANGUP,
    RULES,
    TurnPolicyEngine,
    is_hello_probe,
    is_pure_backchannel,
    is_post_opening_thinking_ack,
    should_skip_extraction,
)


class RuleRegistryTests(unittest.TestCase):
    def test_registry_has_at_most_10_rules(self) -> None:
        # brain-led 第 1 步（1.10）：清单按开关打开后的样子记——R-04「连续被打断
        # 让话」由档案的 on=interrupted 准则承担，从清单移除，10 条变 9 条（编号不连续）。
        self.assertLessEqual(len(RULES), 10)
        self.assertEqual(
            [r["id"] for r in RULES],
            ["R-01", "R-02", "R-03", "R-05", "R-06", "R-07", "R-08", "R-09", "R-10"],
        )
        for entry in RULES:
            for field in ("name", "desc", "threshold", "source", "test", "merged_from"):
                self.assertTrue(entry.get(field), f"{entry['id']} 缺少 {field}")

    def test_merge_keeps_every_original_rule(self) -> None:
        """合并只减编号不丢行为：原 R-01~R-20 必须全部有归属。"""
        merged = sorted(m for entry in RULES for m in entry["merged_from"])
        self.assertEqual(merged, [f"R-{i:02d}" for i in range(1, 21)])

    def test_every_rule_still_has_a_test(self) -> None:
        """每条规则（含合并后的每个来源）都必须指向仍然存在的用例类。"""
        module = importlib.import_module("tests.inquiry.test_conversation_rules")
        for entry in RULES:
            refs = re.findall(r"R\d\d", entry["test"])
            self.assertTrue(refs, f"{entry['id']} 没有指向任何用例")
            for ref in refs:
                self.assertTrue(
                    any(name.startswith(ref) and name != ref for name in dir(module)),
                    f"{entry['id']} 指向的用例类 {ref}_* 已不存在",
                )

    def test_ccgpt_p0_thresholds_consolidated_into_canonical_9_rules(self) -> None:
        """CCGPT 3.0 P0 阈值与分级熔断收口进既有 9 条规则，不新增第 10 个编号。"""
        self.assertEqual(len(RULES), 9)
        by_id = {entry["id"]: entry for entry in RULES}
        self.assertEqual(rules.OPENING_LEAD_SILENCE_S, 0.8)
        self.assertEqual(rules.BARGE_IN_GUARD_S, 2.0)
        self.assertEqual(rules.BACKCHANNEL_MAX_CHARS, 2)
        self.assertEqual(rules.VAD_TIMEOUT_S, 0.25)
        self.assertIn("F_assistant", by_id["R-02"]["threshold"])
        self.assertIn("E_hostile", by_id["R-02"]["threshold"])
        self.assertIn("F_wrong_number", by_id["R-02"]["threshold"])
        self.assertIn("VAD_TIMEOUT_S=0.25", by_id["R-06"]["threshold"])
        self.assertIn("OPENING_LEAD_SILENCE_S=0.8", by_id["R-07"]["threshold"])
        self.assertIn("BARGE_IN_GUARD_S=2.0", by_id["R-08"]["threshold"])
        self.assertIn("BACKCHANNEL_MAX_CHARS=2", by_id["R-08"]["threshold"])


def _opened_engine() -> TurnPolicyEngine:
    eng = TurnPolicyEngine(supplier_short="优易电脑租赁")
    eng.mark_opening_delivered()
    return eng


class R01_OpeningGateTests(unittest.TestCase):
    def test_first_hello_before_opening_returns_opening_line(self) -> None:
        eng = TurnPolicyEngine(supplier_short="优易")
        decision = eng.evaluate_user_turn("喂。")
        self.assertIsNotNone(decision.canned_reply)
        self.assertIn("优易", decision.canned_reply)
        self.assertTrue(eng.opening_delivered)


class R02_HelloStep1Tests(unittest.TestCase):
    def test_first_repeat_hello_short_ack(self) -> None:
        eng = _opened_engine()
        self.assertEqual(eng.evaluate_user_turn("喂。").canned_reply, HELLO_STEP1_REPLY)


class R03_HelloStep2Tests(unittest.TestCase):
    def test_second_repeat_hello_boosts_volume(self) -> None:
        eng = _opened_engine()
        eng.evaluate_user_turn("喂。")
        decision = eng.evaluate_user_turn("喂。")
        self.assertEqual(decision.canned_reply, HELLO_STEP2_REPLY)
        self.assertTrue(decision.boost_volume)


class R04_HelloStep3Tests(unittest.TestCase):
    def test_third_repeat_hello_wechat_hangup(self) -> None:
        eng = _opened_engine()
        eng.evaluate_user_turn("喂。")
        eng.evaluate_user_turn("喂。")
        decision = eng.evaluate_user_turn("喂？")
        self.assertEqual(decision.canned_reply, HELLO_STEP3_WECHAT_HANGUP)
        self.assertTrue(decision.should_hangup)
        # R-18：第 3 次喂播完 4.5s 挂断（同一清单条目登记）
        self.assertEqual(rules.HELLO_HANGUP_FORCE_CLOSE_S, 4.5)


class R05_ThinkingAckTests(unittest.TestCase):
    def test_post_opening_thinking_ack_skips(self) -> None:
        eng = _opened_engine()
        decision = eng.evaluate_user_turn("嗯。")
        self.assertTrue(decision.skip_turn)
        self.assertTrue(is_post_opening_thinking_ack("啊。"))
        self.assertFalse(is_post_opening_thinking_ack("喂。"))




class R07_SkipExtractionTests(unittest.TestCase):
    def test_short_no_digit_skips_extraction(self) -> None:
        self.assertTrue(should_skip_extraction("喂"))
        self.assertTrue(should_skip_extraction("嗯。"))
        self.assertFalse(should_skip_extraction("4070有2台现货"))
        self.assertFalse(should_skip_extraction("月租1000"))


class R08_TextFillerTimeoutTests(unittest.TestCase):
    def test_text_filler_window_constant(self) -> None:
        self.assertEqual(rules.TEXT_FILLER_TIMEOUT_S, 1.5)
        self.assertTrue(
            any("R-08" in r["merged_from"] and "TEXT_FILLER_TIMEOUT_S=1.5" in r["threshold"] for r in RULES),
            "文字垫音窗口必须仍登记在清单里（现并入 R-06）",
        )


class R09_TextFillerBudgetTests(unittest.TestCase):
    def test_text_filler_max_per_call(self) -> None:
        self.assertEqual(rules.TEXT_FILLER_MAX_PER_CALL, 2)


class R10_FillerMinCharsTests(unittest.TestCase):
    def test_filler_eligibility_min_chars(self) -> None:
        self.assertEqual(rules.TEXT_FILLER_MIN_USER_CHARS, 4)
        self.assertEqual(rules.TURN_FILLER_MIN_CHARS, 3)


class R11_AudioFillerDelayTests(unittest.TestCase):
    def test_audio_filler_delay_constant(self) -> None:
        self.assertEqual(rules.AUDIO_FILLER_DELAY_S, 1.2)


class R12_AudioFillerCapTests(unittest.TestCase):
    def test_audio_filler_cap_and_long_category(self) -> None:
        self.assertEqual(rules.AUDIO_FILLER_MAX_MS, 420)
        self.assertEqual(rules.AUDIO_FILLER_LONG_MIN_CHARS, 10)
        from filler_audio import classify_filler_category  # noqa: E402

        self.assertEqual(classify_filler_category("嗯"), "general")
        self.assertEqual(classify_filler_category("这个问题吧让我想想再跟你仔细说说看下"), "long")
        self.assertEqual(classify_filler_category("月租1000"), "price")


class R13_WaitForHelloTests(unittest.TestCase):
    def test_wait_for_hello_window(self) -> None:
        self.assertEqual(rules.WAIT_FOR_HELLO_WINDOW_S, 0.6)
        from wait_for_hello import DEFAULT_WINDOW_SECONDS, HelloGate  # noqa: E402

        self.assertEqual(DEFAULT_WINDOW_SECONDS, rules.WAIT_FOR_HELLO_WINDOW_S)
        gate = HelloGate()

        async def _run():
            gate.on_user_state("speaking")
            return await gate.callee_spoke_first(timeout=1.0)

        import asyncio

        self.assertTrue(asyncio.run(_run()))


class R14_HistoryWindowTests(unittest.TestCase):
    def test_history_window_constant(self) -> None:
        self.assertEqual(rules.HISTORY_MAX_ITEMS, 20)


class R15_EndpointingProfileTests(unittest.TestCase):
    def test_phone_balanced_profile_values(self) -> None:
        profile = rules.ENDPOINTING_PROFILES["phone-balanced-v1"]
        self.assertEqual(profile["vad_silence"], 0.40)
        self.assertEqual(profile["endpoint_min"], 0.30)
        self.assertEqual(profile["endpoint_max"], 1.5)
        self.assertEqual(profile["interruption_min"], 0.65)
        from turn_profile import turn_profile  # noqa: E402

        self.assertEqual(turn_profile(prefer_phone=True)["interruption_min"], 0.65)


class R16_LiveKitInterruptionGateTests(unittest.TestCase):
    def test_interruption_gate_constants(self) -> None:
        self.assertEqual(rules.INTERRUPTION_MIN_WORDS, 2)
        self.assertEqual(rules.FALSE_INTERRUPTION_TIMEOUT_S, 1.2)


class R17_FarewellForceCloseTests(unittest.TestCase):
    def test_farewell_force_close_constant(self) -> None:
        self.assertEqual(rules.FAREWELL_FORCE_CLOSE_S, 2.0)
        from consultation_voice import VoiceController  # noqa: E402

        self.assertEqual(VoiceController.force_close_after_farewell.__defaults__[0], 2.0)


class R18_HelloHangupDelayTests(unittest.TestCase):
    def test_hello_hangup_delay_constant(self) -> None:
        self.assertEqual(rules.HELLO_HANGUP_FORCE_CLOSE_S, 4.5)


class R19_WrapupMarginTests(unittest.TestCase):
    def test_wrapup_margin_constant(self) -> None:
        self.assertEqual(rules.WRAPUP_MARGIN_S, 40)
        from consultation_voice import VoiceController  # noqa: E402

        self.assertEqual(VoiceController.WRAPUP_MARGIN, 40)


class R20_TranscriptCapTests(unittest.TestCase):
    def test_transcript_cap_constant(self) -> None:
        self.assertEqual(rules.TRANSCRIPT_MAX_CHARS, 8000)


class HelpersStillExportedTests(unittest.TestCase):
    """兼容旧单测的导出（迁入 rules 后语义不变）。"""

    def test_classifiers(self) -> None:
        self.assertTrue(is_pure_backchannel("喂喂喂"))
        self.assertTrue(is_hello_probe("喂你好"))
        self.assertFalse(is_hello_probe("月租多少钱啊你说说看呢"))


if __name__ == "__main__":
    unittest.main()
