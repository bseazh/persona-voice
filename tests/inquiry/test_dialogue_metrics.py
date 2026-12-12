"""通话对话度量脚本单测（brain-led-dialogue 第 0 步 / 0.4）。

只测纯函数：催问率词表、复读事件计数、双向静默的事件还原、开关状态读取。
裁判模型两项要真模型，不在离线单测范围（脚本里标「裁判不可用」的路径走 None）。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.eval_dialogue_metrics import (  # noqa: E402
    compute_rule_metrics,
    count_repeat_events,
    double_silence_segments,
    flatten_events,
    format_report,
    prompt_version_of,
    supplier_urgent_stats,
)


def _event(kind: str, at: float | None = None, *, turn_id: int | None = 0, **payload) -> dict:
    event: dict = {"kind": kind, "payload": dict(payload), "turn_id": turn_id, "created_at": None}
    if at is not None:
        event["payload"]["at"] = at
    return event


def _msg(speaker: str, text: str) -> dict:
    return {"speaker": speaker, "text": text, "interrupted": False}


class SupplierUrgentStatsTest(unittest.TestCase):
    def test_counts_urge_and_counterquestion_turns(self):
        transcript = [
            _msg("supplier", "你刚才说什么？"),
            _msg("agent", "我说月租多少钱。"),
            _msg("supplier", "行，低配有的。"),
            _msg("supplier", "你是哪里啊"),
            _msg("supplier", "月租一千二。"),
            _msg("supplier", ""),  # 空话轮不计总数
        ]
        stats = supplier_urgent_stats(transcript)
        self.assertEqual(stats["supplier_turns"], 4)
        self.assertEqual(stats["urgent_turns"], 2)
        self.assertEqual(stats["rate"], 0.5)
        self.assertEqual(len(stats["matched"]), 2)

    def test_agent_rows_and_empty_transcript_are_safe(self):
        self.assertEqual(supplier_urgent_stats([_msg("agent", "你说什么")])["urgent_turns"], 0)
        empty = supplier_urgent_stats([])
        self.assertEqual(empty["supplier_turns"], 0)
        self.assertEqual(empty["rate"], 0.0)


class RepeatAndConfigTest(unittest.TestCase):
    def test_counts_repeat_events_only(self):
        events = [
            _event("voice.postprocess_repeat_detected", 1.0, similarity=0.91),
            _event("voice.postprocess_repeat_detected", 5.0, similarity=0.83),
            _event("voice.turn_interrupted", 2.0),
        ]
        self.assertEqual(count_repeat_events(events), 2)

    def test_prompt_version_from_config(self):
        self.assertEqual(prompt_version_of({"config": {"prompt_version": "brain-led-v1"}}),
                         "brain-led-v1")
        self.assertIsNone(prompt_version_of({"config": None}))
        self.assertIsNone(prompt_version_of({}))


class DoubleSilenceTest(unittest.TestCase):
    def test_silence_after_interrupt_over_threshold_is_counted(self):
        events = [
            _event("voice.speech_done", 9.0),
            _event("voice.turn_interrupted", 10.0, turn_id=3),
            # 打断后 3.2 秒才有人出声（主脑重新开口）。
            _event("voice.speech_created", 13.2),
        ]
        result = double_silence_segments(events, threshold_s=2.0)
        self.assertEqual(result["interrupted_turns"], 1)
        self.assertEqual(result["count"], 1)
        self.assertFalse(result["approximate_timeline"])
        self.assertEqual(result["segments"][0]["gap_s"], 3.2)
        self.assertEqual(result["segments"][0]["resumed_by"], "agent")
        self.assertEqual(result["max_gap_s"], 3.2)

    def test_state_only_timeline_falls_back_and_flags_approximate(self):
        events = [
            _event("voice.state", 0.0, state="listening"),
            _event("voice.turn_interrupted", 10.0, turn_id=3),
            _event("voice.state", 13.2, state="speaking"),
            _event("voice.state", 20.0, state="listening"),
        ]
        result = double_silence_segments(events, threshold_s=2.0)
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["segments"][0]["gap_s"], 3.2)
        self.assertTrue(result["approximate_timeline"])

    def test_two_interrupts_in_one_silence_counted_once(self):
        # 同一段物理静默里落的两次打断（10s / 12s），14.5s 才出声：只算一段。
        events = [
            _event("voice.speech_done", 9.0),
            _event("voice.turn_interrupted", 10.0, turn_id=3),
            _event("voice.turn_interrupted", 12.0, turn_id=4),
            _event("voice.speech_created", 14.5),
        ]
        result = double_silence_segments(events, threshold_s=2.0)
        self.assertEqual(result["interrupted_turns"], 2)
        self.assertEqual(result["count"], 1)
        self.assertAlmostEqual(result["segments"][0]["gap_s"], 4.5)

    def test_interrupt_during_active_speech_then_later_silence_measured_fresh(self):
        # 第一次打断时对方还在说（对方 11.0s 停声起才构成静默窗），第二次打断
        # 落在同一段静默里，只算一段（11.0→14.6 = 3.6s）。
        events = [
            _event("voice.asr_vad_boundary", 8.0, speaking=True),
            _event("voice.turn_interrupted", 9.0, turn_id=1),
            _event("voice.asr_vad_boundary", 11.0, speaking=False),
            _event("voice.turn_interrupted", 12.0, turn_id=2),
            _event("voice.speech_created", 14.6),
        ]
        result = double_silence_segments(events, threshold_s=2.0)
        self.assertEqual(result["interrupted_turns"], 2)
        self.assertEqual(result["count"], 1)
        self.assertAlmostEqual(result["segments"][0]["gap_s"], 3.6)
        self.assertEqual(result["segments"][0]["turn_id"], 1)

    def test_short_gap_is_not_counted(self):
        events = [
            _event("voice.turn_interrupted", 10.0),
            _event("voice.asr_vad_boundary", 11.5, speaking=True),
        ]
        result = double_silence_segments(events, threshold_s=2.0)
        self.assertEqual(result["count"], 0)

    def test_supplier_interrupt_then_silence_counted_from_when_supplier_stops(self):
        # 打断方（对方）说完才停：0.6 秒后 vad 结束，再过 2.8 秒主脑才开口。
        events = [
            _event("voice.asr_vad_boundary", 9.0, speaking=True),
            _event("voice.turn_interrupted", 9.4),
            _event("voice.asr_vad_boundary", 10.0, speaking=False),
            _event("voice.speech_created", 12.8),
        ]
        result = double_silence_segments(events, threshold_s=2.0)
        self.assertEqual(result["count"], 1)
        self.assertAlmostEqual(result["segments"][0]["gap_s"], 2.8)
        self.assertEqual(result["segments"][0]["resumed_by"], "agent")

    def test_interrupted_while_ai_already_silent_uses_interrupt_time(self):
        # 主脑刚问完（已停），对方短插话后没人接：静默从打断时刻起算。
        events = [
            _event("voice.speech_done", 8.0),
            _event("voice.asr_vad_boundary", 9.0, speaking=True),
            _event("voice.asr_vad_boundary", 9.6, speaking=False),
            _event("voice.turn_interrupted", 9.7),
            _event("voice.asr_vad_boundary", 13.0, speaking=True),
        ]
        result = double_silence_segments(events, threshold_s=2.0)
        self.assertEqual(result["count"], 1)
        self.assertAlmostEqual(result["segments"][0]["gap_s"], 3.3)

    def test_unclosed_silence_reported_separately(self):
        events = [
            _event("voice.speech_done", 9.0),
            _event("voice.turn_interrupted", 10.0),
        ]
        result = double_silence_segments(events, threshold_s=2.0)
        self.assertEqual(result["count"], 0)
        self.assertEqual(len(result["unclosed"]), 1)

    def test_no_interrupt_means_no_segments(self):
        events = [
            _event("voice.speech_created", 0.0),
            _event("voice.speech_done", 30.0),
        ]
        self.assertEqual(double_silence_segments(events, threshold_s=2.0)["count"], 0)


class ComputeRuleMetricsTest(unittest.TestCase):
    def _archive(self, events: list[dict], transcript: list[dict]) -> dict:
        return {
            "ok": True,
            "call_id": "5c671f71",
            "header": {"id": "5c671f71"},
            "config": {"prompt_version": "decoupled-chat-v1"},
            "turns": [{"turn_id": 0, "events": events}],
            "transcript": transcript,
        }

    def test_aggregates_all_rule_metrics(self):
        events = [
            _event("voice.turn_interrupted", 10.0),
            _event("voice.speech_created", 14.0),
            _event("voice.postprocess_repeat_detected", 15.0, similarity=0.9),
        ]
        transcript = [_msg("supplier", "你还有什么事吗"), _msg("agent", "那月租多少")]
        metrics = compute_rule_metrics(self._archive(events, transcript))
        self.assertEqual(metrics["call_id"], "5c671f71")
        self.assertEqual(metrics["prompt_version"], "decoupled-chat-v1")
        self.assertEqual(metrics["repeat_after_interrupt"], 1)
        self.assertEqual(metrics["double_silence"]["count"], 1)
        self.assertEqual(metrics["supplier_urgent"]["urgent_turns"], 1)

    def test_flatten_orders_events_by_time(self):
        events = [_event("voice.state", 13.0, state="speaking"),
                  _event("voice.turn_interrupted", 10.0)]
        flat = flatten_events(self._archive(events, []))
        self.assertEqual([e["kind"] for e in flat],
                         ["voice.turn_interrupted", "voice.state"])

    def test_report_mentions_threshold_and_repeat_count(self):
        events = [
            _event("voice.turn_interrupted", 10.0),
            _event("voice.postprocess_repeat_detected", 11.0, similarity=0.9),
            _event("voice.speech_created", 14.0),
        ]
        metrics = compute_rule_metrics(self._archive(events, []))
        report = format_report(metrics)
        self.assertIn("5c671f71", report)
        self.assertIn("decoupled-chat-v1", report)
        self.assertIn("1 次", report)
        self.assertIn("4.0s", report)


if __name__ == "__main__":
    unittest.main()
