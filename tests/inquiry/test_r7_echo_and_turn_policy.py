"""R7 单测：回声自掐过滤 + 连喂第 1 次不闭嘴 + 4 条因果日志（mock journal.emit 断言落盘）。

基线证据：data/call-replays/2026-12-08-鉴别包/R6复测-19221659824-完整记录.md
- R6 病灶：4/7 个 AI 轮次被回声/杂音掐断（碎片率 57%）；两次「喂→在的在的能听到吧」
  答非所问逼用户催话；同一问题逐字重发两遍；复盘靠人工对齐事件流。
- R7 目标：碎片率 <10%、第 1 次「喂」交回 LLM 推进、防逐字复读、4 条日志一键还原话轮因果。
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
    ConsultationAssistant,
    build_turn_latency_payload,
    emit_turn_interrupted,
    emit_turn_played_summary,
    emit_turn_policy_decision,
    is_likely_echo,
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


class EchoFilterTests(unittest.TestCase):
    """R7 改动 2：is_likely_echo 精准拦截回声、绝不误杀实质回复。"""

    GREETING = "不好意思打扰您一分钟哈"
    CANNED = "哎在的在的，能听到吧？"

    def test_r6_real_echoes_are_caught(self) -> None:
        # R6 真机两处回声原句
        self.assertTrue(is_likely_echo("打扰了。", [self.GREETING]))
        self.assertTrue(is_likely_echo("一半的在的。", [self.CANNED]))

    def test_substantive_replies_never_killed(self) -> None:
        for text in ("没有。", "没有现货", "有现货", "1万4", "16000", "挂了吧", "微信发我", "什么事"):
            self.assertFalse(is_likely_echo(text, [self.GREETING, self.CANNED]), text)

    def test_common_acks_not_echo(self) -> None:
        for text in ("好的", "行", "对", "嗯嗯", "是的", "你说"):
            self.assertFalse(is_likely_echo(text, [self.GREETING, self.CANNED]), text)

    def test_identity_confirmation_not_echo_r7_hotfix(self) -> None:
        """R7 真机回归：第 2 通拨测「嗯，是的。」被误杀 → AI 静默 → 用户连催挂断。

        根因：2 个有效字符（「是的」）与开场白单字重合 0.5 即判回声。补丁后
        2 字符需 ≥0.6（近全含）；并对 AI 开场后的身份确认回答永不误杀。
        """
        opening = "喂您好，深圳觅拓小陈，是优易电脑租赁这边吧？"
        for answer in ("嗯，是的。", "是的。", "对呀。", "嗯对。"):
            self.assertFalse(is_likely_echo(answer, [opening]), answer)

    def test_long_or_digit_or_intent_short_circuit(self) -> None:
        long_text = "我们公司最近有个项目想租两台4070"  # >8 字：不进回声判定
        self.assertFalse(is_likely_echo(long_text, [long_text]))
        self.assertFalse(is_likely_echo("呃。", [self.GREETING]))  # 纯口癖 <2 有效字符

    def test_assistant_window_integration(self) -> None:
        assistant = ConsultationAssistant(None)
        assistant.note_ai_played(self.GREETING)
        recent = [t for _, t in assistant._recent_ai_utterances]
        self.assertTrue(is_likely_echo("打扰了。", recent))
        self.assertFalse(is_likely_echo("目前没有。", recent))


class HelloLadderR7Tests(unittest.TestCase):
    """R7 改动 3：已开场后第 1 次纯「喂」绝不闭嘴交权。"""

    def _engine(self) -> TurnPolicyEngine:
        eng = TurnPolicyEngine(supplier_short="优易电脑租赁")
        eng.mark_opening_delivered()
        return eng

    def test_first_hello_hands_back_to_llm(self) -> None:
        d = self._engine().evaluate_user_turn("喂。")
        self.assertIsNone(d.canned_reply, "严禁再回 canned「哎在的在的，能听到吧？」")
        self.assertFalse(d.skip_turn)
        self.assertFalse(d.boost_volume)
        self.assertFalse(d.should_hangup)
        self.assertEqual(d.hello_streak, 1)
        self.assertIn("推进", d.interruption_directive or "")
        self.assertIn("喂", d.interruption_directive or "")

    def test_second_and_third_hello_keep_ladder(self) -> None:
        eng = self._engine()
        eng.evaluate_user_turn("喂。")  # 第 1 次：交回 LLM
        d2 = eng.evaluate_user_turn("喂喂？")
        self.assertIsNotNone(d2.canned_reply)
        self.assertTrue(d2.boost_volume)
        self.assertFalse(d2.should_hangup)
        d3 = eng.evaluate_user_turn("喂？")
        self.assertEqual(d3.canned_reply, HELLO_STEP3_WECHAT_HANGUP)
        self.assertTrue(d3.should_hangup)

    def test_interruption_min_raised(self) -> None:
        # R7 改动 1：真机回声脉冲多为 0.3~0.5s，真人插话 ≥0.65s。
        self.assertEqual(PROFILES["phone-balanced-v1"]["interruption_min"], 0.65)


class TurnTraceLogTests(unittest.TestCase):
    """R7 改动 5：mock journal.emit 断言 4 条因果日志字段完整落盘。"""

    def test_policy_decision_fields(self) -> None:
        journal = _RecordingJournal()
        emit_turn_policy_decision(
            journal, turn_id=6, action="echo_filtered",
            reason="overlap_with_recent_ai", user_text="打扰了。",
            hello_streak=0, interruption_streak=1,
        )
        payload = journal.by_action("turn_policy_decision")[0]
        for field in ("turn_id", "action", "reason", "user_text", "hello_streak", "interruption_streak", "at"):
            self.assertIn(field, payload, field)
        self.assertEqual(payload["turn_id"], 6)
        self.assertEqual(payload["action"], "echo_filtered")
        self.assertEqual(payload["user_text"], "打扰了。")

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
        self.assertEqual(payload["trigger_asr_text"], "打扰了。")
        self.assertEqual(payload["discarded_ms"], 1005.1)

    def test_turn_played_summary_fields(self) -> None:
        journal = _RecordingJournal()
        emit_turn_played_summary(
            journal, turn_id=5, filler_text="嗯。",
            body_text="我们公司最近有个项目想租两台4070一台4090，咱有现机吗？",
            interrupted=True, actual_played_text="我们",
            message_id="item_4f909f4e22ed",
        )
        payload = journal.by_action("turn_played_summary")[0]
        for field in ("turn_id", "filler_text", "body_text", "interrupted",
                      "actual_played_text", "fragmented", "message_id", "at"):
            self.assertIn(field, payload, field)
        self.assertTrue(payload["interrupted"])
        self.assertTrue(payload["fragmented"])
        self.assertEqual(payload["filler_text"], "嗯。")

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
        self.assertEqual(recorded["e2e_latency"], 1.105)

    def test_full_turn_replay_story(self) -> None:
        """R6 复盘的「打扰了掐断我们」场景：4 条日志能一键还原每轮决策→播出→被谁掐断。"""
        journal = _RecordingJournal()
        # 决策：杂音「打扰了」进 LLM（未命中回声窗口时）
        emit_turn_policy_decision(
            journal, turn_id=6, action="llm", reason="normal",
            user_text="打扰了。", hello_streak=0, interruption_streak=1,
        )
        # 播出：垫音「哎。」+ 正文整句
        emit_turn_played_summary(
            journal, turn_id=6, filler_text="哎。",
            body_text="我们公司最近有个项目想租两台4070一台4090，咱有现机吗？",
            interrupted=False, actual_played_text="我们公司最近有个项目想租两台4070一台4090，咱有现机吗？",
            message_id="item_47ac3d15c8d3",
        )
        # 下一轮被掐 + 触发源
        emit_turn_played_summary(
            journal, turn_id=7, filler_text="嗯。",
            body_text="哦，那4070和4090都暂时没有现货是吗？",
            interrupted=True, actual_played_text="哦，那4070和",
            message_id="item_3f461dd19cc7",
        )
        emit_turn_interrupted(
            journal, turn_id=7, played_text="哦，那4070和",
            discarded_ms=1234.0, trigger_asr_text="喂。",
            trigger_turn_id=8, overlap_with_ai_ms=690.0,
        )
        summaries = journal.by_action("turn_played_summary")
        interrupted = journal.by_action("turn_interrupted")
        self.assertEqual(len(summaries), 2)
        self.assertEqual(summaries[1]["actual_played_text"], "哦，那4070和")
        # 碎片率可直接从日志统计：2 轮中 1 轮 fragmented
        frag_rate = sum(1 for s in summaries if s["fragmented"]) / len(summaries)
        self.assertEqual(frag_rate, 0.5)
        self.assertEqual(interrupted[0]["trigger_asr_text"], "喂。")


class PromptR7Tests(unittest.TestCase):
    """R7 改动 4：寒暄压成 4~6 字气口融进问句。"""

    def test_greeting_fused_into_question(self) -> None:
        from services.inquiry.main_agent import compile_call_tasks, parse_requirement_universal
        from services.inquiry.phone_agent.prompt_builder import build_chat_brain_prompt

        intake = parse_requirement_universal(
            "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价，问现货和月租。",
            mode="offline",
        )
        prompt = build_chat_brain_prompt(compile_call_tasks(intake.spec)[0])
        self.assertIn("哎打扰一下哈", prompt)
        self.assertIn("严禁单独起长客套句", prompt)
        self.assertLessEqual(len(prompt), 1400)


if __name__ == "__main__":
    unittest.main()
