"""台词本回放硬指标脚本单测（tracka-hangup-fix Task 2）。

只测纯函数：沉默收尾、原样复读、超长轮、结尾雷同、整段复述、
舞台说明、只剩标点。calls.json 的结构契约是 sim_call.py 的产物：
每个 call 带 ``opening`` / ``end_reason`` / ``turn_count`` / ``turns``，
每轮带 ``supplier_text`` / ``agent_reply``（没有 ``transcript`` 字段）。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.sim_replay_metrics import (  # noqa: E402
    count_full_recap,
    count_overlong,
    count_punct_only,
    count_silent_end,
    count_stage_direction,
    count_tail_repeat,
    count_verbatim_repeats,
)


class TestSimReplayMetrics(unittest.TestCase):
    def test_verbatim_repeat_counts_identical_ai_turns(self) -> None:
        turns = [("ai", "你好"), ("supplier", "几台?"), ("ai", "低配2台"), ("supplier", "预算?"),
                 ("ai", "低配2台"), ("supplier", "租多久?"), ("ai", "低配2台。")]
        self.assertEqual(count_verbatim_repeats(turns), 2)  # 第 2、3 次出现「低配2台」算复读——「低配2台。」带句号去标点后算同一句，故第 2、3 次出现均计复读

    def test_tail_repeat_counts_consecutive_same_6char_tail(self) -> None:
        turns = [("ai", "开场"), ("supplier", "x"), ("ai", "周四四点半，我等您"), ("supplier", "y"), ("ai", "名额留好了，我等您")]
        self.assertEqual(count_tail_repeat(turns), 1)

    def test_full_recap_detects_rehash_of_supplier_numbers(self) -> None:
        turns = [("ai", "开场"), ("supplier", "4070月租1000半年900年租800"), ("ai", "4070月租1000、半年900、年租800对吧"),
                 ("supplier", "对"), ("ai", "好的，那售后呢")]
        self.assertEqual(count_full_recap(turns), 1)

    def test_light_confirmation_is_not_full_recap(self) -> None:
        turns = [("ai", "开场"), ("supplier", "月租1000，半年900"), ("ai", "1000和900含税对吧"), ("supplier", "对"), ("ai", "好")]
        self.assertEqual(count_full_recap(turns), 0)  # 两个数字的轻确认不算整段复述

    def test_silent_end_detects_empty_last_ai_turn(self) -> None:
        self.assertEqual(count_silent_end([("ai", "开场"), ("supplier", "先挂了"), ("ai", "（没说话）")]), 1)
        self.assertEqual(count_silent_end([("ai", "开场"), ("supplier", "先挂了"), ("ai", "好的再见")]), 0)

    def test_stage_direction_counts_system_narration_leaks(self) -> None:
        turns = [("ai", "开场"), ("supplier", "x"), ("ai", "好，再见！"), ("supplier", "y"),
                 ("ai", "（通话结束）"), ("supplier", "z"), ("ai", "（系统静默，等待微信添加动作）"), ("supplier", "w"), ("ai", "好的")]
        self.assertEqual(count_stage_direction(turns), 2)

    def test_punct_only_counts_empty_replies(self) -> None:
        turns = [("ai", "开场"), ("supplier", "x"), ("ai", "。"), ("supplier", "y"), ("ai", "嗯"), ("supplier", "z"), ("ai", " ， ")]
        self.assertEqual(count_punct_only(turns), 2)  # 「。」和「 ， 」算；「嗯」是一句完整的话不算

    def test_overlong_counts_ai_turns_over_35_chars(self) -> None:
        short = "低配2台、高配1台，先租半年，2周内要到位。"
        long_ = "低配2台、高配1台，先租半年，效果好续一年，2周内要到位，配置按4070单卡和4090单卡来。"
        turns = [("ai", "开场"), ("supplier", "x"), ("ai", short), ("supplier", "y"), ("ai", long_), ("supplier", "z"), ("ai", short)]
        self.assertEqual(count_overlong(turns), 1)


if __name__ == "__main__":
    unittest.main()
