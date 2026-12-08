"""R8 话轮日志与阶梯单测（继承 R7 的 4 类因果日志闭环，删除回声正则契约）。

R7 保留项：turn_policy_decision / turn_interrupted / turn_played_summary /
turn_latency(interrupted,turn_id,message_id) 四类日志 + turn_profile 0.65 打断门槛。
R8 删除项：is_likely_echo 回声正则（话轮语义交给 LiveKit min_words=2 + 主脑）。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "services" / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from consultation_voice import (  # noqa: E402
    build_turn_latency_payload,
    emit_turn_interrupted,
    emit_turn_played_summary,
    emit_turn_policy_decision,
)
from services.inquiry.phone_agent.turn_policy import (  # noqa: E402
    HELLO_STEP3_WECHAT_HANGUP,
    TurnPolicyEngine,
)
from turn_profile import PROFILES  # noqa: E402


class _RecordingJournal:
    """mock journal.emit：记录全部 (action, payload) 落盘调用。"""

    def __init__(self) -> None:
        self.records: list[tuple[str, dict]] = []

    def emit(self, action, payload=None):  # noqa: ANN001
        self.records.append((action, payload or {}))

    def by_action(self, action: str) -> list[dict]:
        return [payload for kind, payload in self.records if kind == action]


class HelloLadderR8Tests(unittest.TestCase):
    """R8：第 1/2 次「喂」零拦截零指令交主脑；第 3 次线路故障挂断。"""

    def _engine(self) -> TurnPolicyEngine:
        eng = TurnPolicyEngine(supplier_short="优易电脑租赁")
        eng.mark_opening_delivered()
        return eng

    def test_first_and_second_hello_free(self) -> None:
        eng = self._engine()
        d1 = eng.evaluate_user_turn("喂。")
        self.assertIsNone(d1.canned_reply)
        self.assertIsNone(d1.interruption_directive)
        self.assertFalse(d1.boost_volume)
        self.assertFalse(d1.should_hangup)
        self.assertEqual(d1.hello_streak, 1)
        d2 = eng.evaluate_user_turn("喂。")
        self.assertIsNone(d2.canned_reply)
        self.assertIsNone(d2.interruption_directive)
        self.assertTrue(d2.boost_volume)
        self.assertFalse(d2.should_hangup)
        self.assertEqual(d2.hello_streak, 2)

    def test_third_hello_safe_hangup(self) -> None:
        eng = self._engine()
        eng.evaluate_user_turn("喂。")
        eng.evaluate_user_turn("喂。")
        d3 = eng.evaluate_user_turn("喂？")
        self.assertEqual(d3.canned_reply, HELLO_STEP3_WECHAT_HANGUP)
        self.assertTrue(d3.should_hangup)

    def test_interruption_min_raised(self) -> None:
        self.assertEqual(PROFILES["phone-balanced-v1"]["interruption_min"], 0.65)


class TurnTraceLogTests(unittest.TestCase):
    """mock journal.emit 断言 4 类因果日志字段完整落盘（R7 闭环保留至 R8）。"""

    def test_policy_decision_fields(self) -> None:
        journal = _RecordingJournal()
        emit_turn_policy_decision(
            journal, turn_id=6, action="llm",
            reason="normal", user_text="是的。",
            hello_streak=0, interruption_streak=0,
        )
        payload = journal.by_action("turn_policy_decision")[0]
        for field in ("turn_id", "action", "reason", "user_text", "hello_streak", "interruption_streak", "at"):
            self.assertIn(field, payload, field)
        self.assertEqual(payload["turn_id"], 6)
        self.assertEqual(payload["user_text"], "是的。")

    def test_turn_interrupted_fields(self) -> None:
        journal = _RecordingJournal()
        emit_turn_interrupted(
            journal, turn_id=5, played_text="我们",
            discarded_ms=1005.1, trigger_asr_text="打扰了。",
            trigger_turn_id=6, overlap_with_ai_ms=880.0,
        )
        payload = journal.by_action("turn_interrupted")[0]
        for field in ("turn_id", "played_text", "discarded_ms", "trigger_asr_text",
                      "trigger_turn_id", "overlap_with_ai_ms", "at"):
            self.assertIn(field, payload, field)
        self.assertEqual(payload["played_text"], "我们")
        self.assertEqual(payload["discarded_ms"], 1005.1)

    def test_turn_played_summary_fields(self) -> None:
        journal = _RecordingJournal()
        emit_turn_played_summary(
            journal, turn_id=5, filler_text="嗯。",
            body_text="哎打扰一下哈，我们项目想租两台4070一台4090，有现货吗？",
            interrupted=True, actual_played_text="哎打扰一下哈",
            message_id="item_f65cd9930e12",
        )
        payload = journal.by_action("turn_played_summary")[0]
        for field in ("turn_id", "filler_text", "body_text", "interrupted",
                      "actual_played_text", "fragmented", "message_id", "at"):
            self.assertIn(field, payload, field)
        self.assertTrue(payload["fragmented"])

    def test_turn_latency_payload_fields(self) -> None:
        journal = _RecordingJournal()
        payload = build_turn_latency_payload(
            {"e2e_latency": 1.1045763, "llm_node_ttft": 0.2571, "tts_node_ttfb": 0.1056,
             "playback_latency": 0.001},
            {"end_of_turn_delay": 0.634, "transcription_delay": 0.633},
            turn_id=5, interrupted=True, message_id="item_4f909f4e22ed",
        )
        journal.emit("turn_latency", payload=payload)
        recorded = journal.by_action("turn_latency")[0]
        for field in ("turn_id", "interrupted", "message_id", "e2e_latency",
                      "llm_node_ttft", "end_of_turn_delay"):
            self.assertIn(field, recorded, field)
        self.assertTrue(recorded["interrupted"])
        self.assertEqual(recorded["turn_id"], 5)


if __name__ == "__main__":
    unittest.main()
