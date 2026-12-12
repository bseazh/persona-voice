"""静音看门狗单测（brain-led 第 2 步 / 2.4）。

纯计时逻辑、时钟注入：钉住每条时长、两次没人应收尾、开口即清零、
收尾/挂断中不出声、整通问句上限、被打断后的 1.5s 接话只发一次。
静默起点 = 「停止说话的事件时刻」（基线用 note_user_speaking(False, t0) 建立）。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.agent.silence_watchdog import SilenceWatchdog, WatchdogConfig  # noqa: E402


def _wd(**overrides) -> SilenceWatchdog:
    return SilenceWatchdog(WatchdogConfig(
        resume_s=1.5, filler_s=6.0, check_s=8.0, recheck_every_s=8.0,
        max_checks=2, **overrides,
    ))


class ThinkingPathTests(unittest.TestCase):
    def test_filler_at_6s_check_at_8s(self) -> None:
        wd = _wd()
        t0 = 1000.0
        wd.note_user_speaking(False, t0)   # 基线：双方都不出声，静默从 t0 起算
        self.assertIsNone(wd.poll(t0 + 5.9))
        self.assertEqual(wd.poll(t0 + 6.0), "filler")
        self.assertIsNone(wd.poll(t0 + 7.9))
        self.assertEqual(wd.poll(t0 + 8.0), "check")
        self.assertEqual(wd.checks_total, 1)

    def test_second_check_then_giveup_at_cap(self) -> None:
        wd = _wd()
        t0 = 1000.0
        wd.note_user_speaking(False, t0)
        wd.poll(t0)
        wd.poll(t0 + 6.0)   # filler
        wd.poll(t0 + 8.0)   # check #1
        self.assertIsNone(wd.poll(t0 + 15.9))
        self.assertEqual(wd.poll(t0 + 16.0), "check", "8 秒后再问一次")
        self.assertEqual(wd.checks_total, 2)
        self.assertIsNone(wd.poll(t0 + 23.9))
        self.assertEqual(wd.poll(t0 + 24.0), "giveup", "两次都没人应 → 按对方不在收尾")

    def test_user_speaking_resets_all_timers(self) -> None:
        wd = _wd()
        t0 = 1000.0
        wd.note_user_speaking(False, t0)
        wd.poll(t0)
        wd.poll(t0 + 5.0)
        wd.note_user_speaking(True, t0 + 5.5)   # 对方开口 → 清零
        wd.note_user_speaking(False, t0 + 6.0)  # 又停了 → 静默从 6.0 起算
        self.assertIsNone(wd.poll(t0 + 11.0), "重新起算后 5 秒不到垫音点")
        self.assertEqual(wd.poll(t0 + 12.0), "filler", "从停止说话的事件时刻计 6 秒")

    def test_wrapup_and_closed_never_speak(self) -> None:
        for stop in ("wrapup", "closed"):
            wd = _wd()
            t0 = 1000.0
            wd.note_user_speaking(False, t0)
            wd.poll(t0)
            if stop == "wrapup":
                wd.note_wrapup(t0 + 1.0)
            else:
                wd.note_closed(t0 + 1.0)
            for t in (t0 + 7.0, t0 + 9.0, t0 + 30.0):
                self.assertIsNone(wd.poll(t), f"{stop} 之后不得出声")

    def test_checks_capped_at_two_per_call_across_cycles(self) -> None:
        """整通累计两次问句（回给提出人第 3 条）：跨静默周期也不超额。"""
        wd = _wd()
        t0 = 1000.0
        wd.note_user_speaking(False, t0)
        wd.poll(t0)
        wd.poll(t0 + 6.0)   # filler
        wd.poll(t0 + 8.0)   # check #1（checks=1）
        wd.note_user_speaking(True, t0 + 9.0)
        wd.note_user_speaking(False, t0 + 10.0)   # 新静默从 10.0 起算
        wd.poll(t0 + 16.0)  # filler（周期二）
        self.assertEqual(wd.poll(t0 + 18.0), "check")  # check #2（checks=2）
        wd.note_user_speaking(True, t0 + 19.0)
        wd.note_user_speaking(False, t0 + 20.0)   # 周期三
        self.assertEqual(wd.poll(t0 + 26.0), "filler", "垫音不计次，照常")
        self.assertIsNone(wd.poll(t0 + 28.0), "第三次问句被整通上限拦住")
        self.assertEqual(wd.checks_total, 2)
        self.assertEqual(wd.poll(t0 + 36.0), "giveup", "到点按对方不在收尾")


class InterruptedResumeTests(unittest.TestCase):
    def test_resume_fires_once_at_1_5s_after_interrupted_silence(self) -> None:
        wd = _wd()
        t0 = 1000.0
        wd.note_user_speaking(False, t0)
        wd.poll(t0)
        wd.note_interrupted(t0 + 0.2)
        wd.note_user_speaking(True, t0 + 0.3)    # 对方插话（打断）
        wd.note_user_speaking(False, t0 + 0.5)   # 说完，静默从 0.5 起算
        self.assertIsNone(wd.poll(t0 + 1.9))
        self.assertEqual(wd.poll(t0 + 2.0), "resume", "静默后 1.5s 接话")
        self.assertIsNone(wd.poll(t0 + 3.0), "resume 只发一次")

    def test_resume_not_fired_without_interrupt(self) -> None:
        wd = _wd()
        t0 = 1000.0
        wd.note_user_speaking(False, t0)
        wd.poll(t0)
        self.assertIsNone(wd.poll(t0 + 1.6), "没被打断不触发 1.5s 接话")
        self.assertEqual(wd.poll(t0 + 6.0), "filler", "照走对方在想路径")

    def test_ai_speaking_after_resume_clears_state(self) -> None:
        wd = _wd()
        t0 = 1000.0
        wd.note_user_speaking(False, t0)
        wd.poll(t0)
        wd.note_interrupted(t0)
        wd.note_user_speaking(True, t0 + 0.2)
        wd.note_user_speaking(False, t0 + 0.5)
        self.assertEqual(wd.poll(t0 + 2.0), "resume")
        wd.note_ai_speaking(True, t0 + 2.1)    # 主脑接着说
        wd.note_ai_speaking(False, t0 + 4.0)   # 说完了，静默从 4.0 起算
        self.assertIsNone(wd.poll(t0 + 9.0), "新静默段重新起算，不到点")
        self.assertEqual(wd.poll(t0 + 10.0), "filler", "从主脑说完重新计 6 秒")


if __name__ == "__main__":
    unittest.main()
