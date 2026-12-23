"""TDD tests for the 4 real-call voice tuning fixes (from 58bbb9a2 whitebox audit).

1. Short spoken style + honest assistant identity + no fake signal excuse in prompt.
2. SilenceWatchdog suppresses polling while AI is thinking (llm_node in flight),
   and watchdog_resume instruction never induces 'signal断续' excuses.
3. Audio filler tightened: AUDIO_FILLER_DELAY_S >= 1.2 and per-call cap = 2.
4. end_call farewell force-close grace delay >= 1.0s to prevent clipping tail words.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "services" / "agent"
for _p in (str(ROOT), str(AGENT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from services.agent.silence_watchdog import SilenceWatchdog, WatchdogConfig  # noqa: E402
from services.conversation import rules  # noqa: E402
from services.conversation.prompt_builder import build_chat_brain_prompt  # noqa: E402
from services.task.main_agent import compile_call_tasks, load_profile  # noqa: E402


class RealCallVoiceTuningTests(unittest.TestCase):
    def test_prompt_enforces_short_spoken_style_assistant_honesty_and_no_signal_excuse(self) -> None:
        task = compile_call_tasks(load_profile("workstation_rental"))[0]
        prompt = build_chat_brain_prompt(task)
        self.assertIn("15到30字", prompt)
        self.assertIn("不复述", prompt)
        self.assertIn("采购语音助手", prompt)
        self.assertIn("不扯信号问题", prompt)

    def test_watchdog_suppresses_resume_while_ai_is_thinking(self) -> None:
        wd = SilenceWatchdog(WatchdogConfig(resume_s=1.5))
        # Simulate user interrupting AI, then user stops speaking at t=10.0
        wd.note_ai_speaking(True, now=8.0)
        wd.note_interrupted(now=9.0)
        wd.note_ai_speaking(False, now=9.0)
        wd.note_user_speaking(True, now=9.0)
        wd.note_user_speaking(False, now=10.0)
        # LLM starts generating at t=10.2 and takes 2.7s (past 1.5s resume_s!)
        wd.note_ai_thinking(True, now=10.2)
        self.assertIsNone(wd.poll(now=12.0), "主脑生成中绝不能误触发 watchdog_resume")
        self.assertIsNone(wd.poll(now=12.9), "主脑生成中持续禁止触发")
        # Once thinking ends without speaking, silence timer restarts from 12.9
        wd.note_ai_thinking(False, now=12.9)
        self.assertIsNone(wd.poll(now=13.5))

    def test_proactive_watchdog_resume_instruction_has_no_signal_excuse(self) -> None:
        import consultation_voice as cv

        instr = cv.proactive_instruction("watchdog_resume")
        self.assertNotIn("断了一下", instr)
        self.assertIn("喂，能听到吗", instr)

    def test_audio_filler_delay_and_cap_are_tightened(self) -> None:
        self.assertGreaterEqual(rules.AUDIO_FILLER_DELAY_S, 1.2)
        self.assertEqual(rules.AUDIO_FILLER_MAX_PER_CALL, 2)

    def test_end_call_force_close_grace_delay_is_at_least_one_second(self) -> None:
        import consultation_voice as cv

        self.assertGreaterEqual(cv.END_CALL_FORCE_CLOSE_S, 1.0)


if __name__ == "__main__":
    unittest.main()
