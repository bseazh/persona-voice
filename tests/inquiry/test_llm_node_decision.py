"""Behavior tests for the real-device turn decision path: ConsultationAssistant.llm_node.

These tests lock the CURRENT behavior of the decision half of llm_node (skip /
canned / directive / llm routing, history window, decision journaling) BEFORE
the Phase-1 refactor extracts it into services/conversation. The audio layer
(filler timing, tts_node) is intentionally not covered here — it stays in the
real-device entry and is verified by the whitelist phone call.

Zero-token / zero-network: the LiveKit default brain is stubbed with a fake
stream; the controller and journal are plain recording stubs.
"""
from __future__ import annotations

import asyncio
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "services" / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from consultation_voice import ConsultationAssistant  # noqa: E402
from services.inquiry.phone_agent.turn_policy import (  # noqa: E402
    HELLO_ECHO_REPLY,
    HELLO_STEP1_REPLY,
    HELLO_STEP2_REPLY,
    HELLO_STEP3_WECHAT_HANGUP,
)

DECOUPLED_ENV = {"INQUIRY_DECOUPLED_CHAT": "1"}
SINGLE_BRAIN_ENV = {"INQUIRY_DECOUPLED_CHAT": "0"}

DEFAULT_OPENING_LINE = "您好，想跟您咨询下业务。"


class RecordingJournal:
    """Records every (action, payload) emit — mirrors test_r7's stub."""

    def __init__(self) -> None:
        self.records: list[tuple[str, dict]] = []

    def emit(self, action, payload=None):  # noqa: ANN001
        self.records.append((action, payload or {}))

    def by_action(self, action: str) -> list[dict]:
        return [payload for kind, payload in self.records if kind == action]


class FakeChatItem:
    """Minimal stand-in for a livekit ChatItem (role / text_content / interrupted / id)."""

    def __init__(self, role: str, text: str, *, interrupted: bool = False, id: str = "m") -> None:
        self.role = role
        self.text_content = text
        self.interrupted = interrupted
        self.id = id


class FakeChatCtx:
    def __init__(self, items: list[FakeChatItem]) -> None:
        self.items = list(items)
        self.system_messages: list[str] = []
        self.truncate_calls: list[int] = []

    def add_message(self, role: str, content: str) -> None:
        self.system_messages.append(content)
        self.items.append(FakeChatItem(role, content, id="sys"))

    def truncate(self, max_items: int) -> None:
        self.truncate_calls.append(max_items)
        if len(self.items) > max_items:
            self.items = self.items[:1] + self.items[len(self.items) - max_items + 1:]

    def latest_user_text(self) -> str:
        for item in reversed(self.items):
            if item.role == "user":
                return item.text_content
        return ""


def make_fake_brain(chunks: list[str], calls: list[dict] | None = None):
    """Returns (fake_default_namespace, collected_text_getter)."""

    async def fake_llm_node(agent, chat_ctx, tools, model_settings):  # noqa: ANN001
        if calls is not None:
            calls.append({"prompt": list(chat_ctx.items)})
        for chunk in chunks:
            yield chunk

    return SimpleNamespace(llm_node=fake_llm_node)


def make_controller(journal: RecordingJournal | None = None) -> SimpleNamespace:
    journal = journal or RecordingJournal()
    state = {"force_closed": False}

    async def force_close_after_farewell(delay_seconds: float = 2.0, reason: str = "") -> None:
        await asyncio.sleep(0)
        state["force_closed"] = True

    return SimpleNamespace(
        finishing=False,
        closed=False,
        journal=journal,
        session=None,
        force_close_after_farewell=force_close_after_farewell,
        state=state,
    )


def make_assistant(controller: SimpleNamespace, *, opened: bool = True) -> ConsultationAssistant:
    assistant = ConsultationAssistant(controller)
    if opened:
        assistant.turn_policy.mark_opening_delivered()
    return assistant


async def collect(assistant: ConsultationAssistant, chat_ctx: FakeChatCtx) -> list:
    return [chunk async for chunk in assistant.llm_node(chat_ctx, [], {})]


class LlmNodeGuardTests(unittest.TestCase):
    def test_finishing_controller_yields_nothing(self) -> None:
        controller = make_controller()
        controller.finishing = True
        assistant = make_assistant(controller)
        ctx = FakeChatCtx([FakeChatItem("user", "月租多少？")])
        chunks = asyncio.run(collect(assistant, ctx))
        self.assertEqual(chunks, [], "finishing 后不得再生成任何内容")

    def test_closed_controller_yields_nothing(self) -> None:
        controller = make_controller()
        controller.closed = True
        assistant = make_assistant(controller)
        ctx = FakeChatCtx([FakeChatItem("user", "月租多少？")])
        chunks = asyncio.run(collect(assistant, ctx))
        self.assertEqual(chunks, [])

    def test_empty_user_turn_skips_policy_and_streams_brain_output(self) -> None:
        """无用户文本 → 不做回合策略评估，主脑输出直通（LiveKit 边缘轮）。"""
        with patch.dict(os.environ, DECOUPLED_ENV):
            controller = make_controller()
            assistant = make_assistant(controller)
            ctx = FakeChatCtx([FakeChatItem("assistant", "您好，想跟您咨询下业务。")])
            fake_default = make_fake_brain(["嗯。"])
            from livekit.agents import Agent as _Agent

            original_default = _Agent.default
            _Agent.default = fake_default
            try:
                chunks = asyncio.run(collect(assistant, ctx))
            finally:
                _Agent.default = original_default
        self.assertEqual(chunks, ["嗯。"])
        self.assertEqual(controller.journal.by_action("turn_policy_decision"), [], "无用户文本不得产生决策日志")


class LlmNodeDecoupledDecisionTests(unittest.TestCase):
    """decoupled 模式（INQUIRY_DECOUPLED_CHAT=1）下的四类决策路由。"""

    def _run(self, user_text: str, *, history: list[FakeChatItem] | None = None,
             opened: bool = True, brain_chunks: list[str] | None = None):
        journal = RecordingJournal()
        controller = make_controller(journal)
        brain_calls: list[dict] = []
        assistant = make_assistant(controller, opened=opened)
        items = list(history or [])
        if user_text:
            items.append(FakeChatItem("user", user_text, id="u1"))
        ctx = FakeChatCtx(items)
        fake_default = make_fake_brain(brain_chunks or ["您好，", "报价比上次低了。"], brain_calls)
        with patch.dict(os.environ, DECOUPLED_ENV):
            from livekit.agents import Agent as _Agent

            original_default = _Agent.default
            _Agent.default = fake_default
            try:
                chunks = asyncio.run(collect(assistant, ctx))
            finally:
                _Agent.default = original_default
        return chunks, journal, assistant, ctx, brain_calls

    def test_first_hello_before_opening_gets_canned_opening_line(self) -> None:
        """未开场首声「喂」→ 0ms 播 opening_line，不走主脑（R2 主叫开场状态机）。"""
        chunks, journal, assistant, ctx, brain_calls = self._run("喂。", opened=False)
        self.assertEqual(chunks, [DEFAULT_OPENING_LINE])
        self.assertEqual(brain_calls, [], "开场固定句不得调用主脑")
        decision = journal.by_action("turn_policy_decision")[-1]
        self.assertEqual(decision["action"], "canned")
        self.assertEqual(decision["reason"], "hello_ladder_1")

    def test_pure_thinking_ack_skips_turn_silently(self) -> None:
        """已开场后对方只说「嗯。」→ 静默跳过，不调主脑，发 turn_skipped 事件。"""
        chunks, journal, assistant, ctx, brain_calls = self._run("嗯。")
        self.assertEqual(chunks, [])
        self.assertEqual(brain_calls, [])
        self.assertEqual(len(journal.by_action("turn_skipped")), 1)
        decision = journal.by_action("turn_policy_decision")[-1]
        self.assertEqual(decision["action"], "skip")

    def test_first_repeat_hello_gets_short_ack(self) -> None:
        chunks, journal, _, _, brain_calls = self._run("喂。")
        self.assertEqual(chunks, [HELLO_STEP1_REPLY])
        self.assertEqual(brain_calls, [])
        decision = journal.by_action("turn_policy_decision")[-1]
        self.assertEqual(decision["action"], "canned")
        self.assertEqual(decision["reason"], "hello_ladder_1")

    def test_second_repeat_hello_boosts_volume(self) -> None:
        controller = make_controller()
        assistant = make_assistant(controller)
        assistant.turn_policy.evaluate_user_turn("喂。")  # streak = 1
        items = [FakeChatItem("user", "喂。", id="u2")]
        ctx = FakeChatCtx(items)
        brain_calls: list[dict] = []
        fake_default = make_fake_brain(["ignored"], brain_calls)
        with patch.dict(os.environ, DECOUPLED_ENV):
            from livekit.agents import Agent as _Agent

            original_default = _Agent.default
            _Agent.default = fake_default
            try:
                chunks = asyncio.run(collect(assistant, ctx))
            finally:
                _Agent.default = original_default
        self.assertEqual(chunks, [HELLO_STEP2_REPLY])
        self.assertEqual(brain_calls, [], "第 2 次喂仍是 canned，不调主脑")

    def test_third_repeat_hello_hangs_up_with_wechat_line(self) -> None:
        controller = make_controller()
        assistant = make_assistant(controller)
        assistant.turn_policy.evaluate_user_turn("喂。")
        assistant.turn_policy.evaluate_user_turn("喂。")  # streak = 2
        ctx = FakeChatCtx([FakeChatItem("user", "喂？", id="u3")])
        fake_default = make_fake_brain(["ignored"])

        async def _scenario():
            chunks = [c async for c in assistant.llm_node(ctx, [], {})]
            await asyncio.sleep(0.01)  # 给后台挂断兜底任务一个执行周期
            return chunks

        with patch.dict(os.environ, DECOUPLED_ENV):
            from livekit.agents import Agent as _Agent

            original_default = _Agent.default
            _Agent.default = fake_default
            try:
                chunks = asyncio.run(_scenario())
            finally:
                _Agent.default = original_default
        self.assertEqual(chunks, [HELLO_STEP3_WECHAT_HANGUP])
        self.assertTrue(controller.state["force_closed"], "第 3 次喂播完必须触发挂断兜底")

    def test_substantive_text_goes_to_brain_and_resets_hello_streak(self) -> None:
        controller = make_controller()
        assistant = make_assistant(controller)
        assistant.turn_policy.evaluate_user_turn("喂。")  # streak = 1
        ctx = FakeChatCtx([FakeChatItem("user", "月租多少钱？", id="u4")])
        brain_calls: list[dict] = []
        fake_default = make_fake_brain(["您好，", "报价比上次低了。"], brain_calls)
        journal = controller.journal
        with patch.dict(os.environ, DECOUPLED_ENV):
            from livekit.agents import Agent as _Agent

            original_default = _Agent.default
            _Agent.default = fake_default
            try:
                chunks = asyncio.run(collect(assistant, ctx))
            finally:
                _Agent.default = original_default
        self.assertEqual(chunks, ["您好，", "报价比上次低了。"])
        self.assertEqual(len(brain_calls), 1, "实质内容必须恰好调用一次主脑")
        decision = journal.by_action("turn_policy_decision")[-1]
        self.assertEqual(decision["action"], "llm")
        self.assertEqual(decision["hello_streak"], 0, "实质内容清零连喂计数")
        generated = journal.by_action("generated")[-1]
        self.assertEqual(generated["text"], "您好，报价比上次低了。")
        self.assertEqual(generated["status"], "generated_not_playback_confirmation")

    def test_two_interrupted_replies_inject_yield_directive(self) -> None:
        """历史尾部连续 2 条被打断的 AI 消息 → 注入让话指令 + 实际播出半句备注。"""
        history = [
            FakeChatItem("user", "你说吧", id="u1"),
            FakeChatItem("assistant", "月租的话我们低配", interrupted=True, id="a1"),
            FakeChatItem("assistant", "低配一千一，高配", interrupted=True, id="a2"),
            FakeChatItem("user", "你先说月租", id="u3"),
        ]
        chunks, journal, assistant, ctx, brain_calls = self._run("低配月租多少？", history=history)
        self.assertEqual(chunks, ["您好，", "报价比上次低了。"])
        directives = [m for m in ctx.system_messages if "连续两次话音重叠" in m]
        self.assertEqual(len(directives), 1, "必须注入一次让话指令")
        self.assertIn("低配一千一，高配", directives[0], "指令前必须带实际播出的半句")
        self.assertEqual(assistant.turn_policy.interruption_streak, 2)

    def test_history_window_truncated_to_20_items(self) -> None:
        """decoupled + 有账本时：注入事实快照并把历史裁剪到最近 20 条（VOICE_HISTORY_MAX_ITEMS 默认）。"""
        from services.inquiry.main_agent import compile_call_tasks, parse_requirement_universal
        from services.inquiry.phone_agent import HeuristicRuleExtractor, PhoneSessionCore

        intake = parse_requirement_universal(
            "帮我在深圳找企业塔式工作站租赁供应商，问月租、现货和供货时间。", mode="offline"
        )
        core = PhoneSessionCore(compile_call_tasks(intake.spec)[0], extractor=HeuristicRuleExtractor())
        controller = make_controller()
        assistant = make_assistant(controller)
        assistant.orchestrator = SimpleNamespace(core=core)
        ctx = FakeChatCtx([FakeChatItem("user", "月租多少？", id="u9")])
        brain_calls: list[dict] = []
        fake_default = make_fake_brain(["好的。"], brain_calls)
        with patch.dict(os.environ, DECOUPLED_ENV):
            from livekit.agents import Agent as _Agent

            original_default = _Agent.default
            _Agent.default = fake_default
            try:
                asyncio.run(collect(assistant, ctx))
            finally:
                _Agent.default = original_default
        self.assertEqual(ctx.truncate_calls, [20], "必须按 20 条窗口裁剪历史")
        facts = [m for m in ctx.system_messages if m.startswith("当前已确认事实")]
        self.assertEqual(len(facts), 1, "首轮必须注入一条事实快照 system 消息")
        self.assertEqual(len(brain_calls), 1)


class LlmNodeSingleBrainEchoTests(unittest.TestCase):
    """非 decoupled（旧路线）下的 HalloEchoGate 合并器行为。"""

    def _collect(self, assistant, ctx):
        fake_default = make_fake_brain(["好的，我记一下。"])
        with patch.dict(os.environ, SINGLE_BRAIN_ENV):
            from livekit.agents import Agent as _Agent

            original_default = _Agent.default
            _Agent.default = fake_default
            try:
                return asyncio.run(collect(assistant, ctx))
            finally:
                _Agent.default = original_default

    def test_second_consecutive_backchannel_within_window_merges(self) -> None:
        """60s 静默窗内连续第 2 声「喂」→ 固定「哎，在的，您说。」，不调主脑。"""
        controller = make_controller()
        assistant = make_assistant(controller)
        ctx1 = FakeChatCtx([FakeChatItem("user", "喂", id="u1")])
        first = self._collect(assistant, ctx1)
        self.assertEqual(first, ["好的，我记一下。"], "第一声喂走主脑")
        ctx2 = FakeChatCtx([FakeChatItem("user", "喂", id="u2")])
        second = self._collect(assistant, ctx2)
        self.assertEqual(second, [HELLO_ECHO_REPLY], "第二声喂被合并器接管")

    def test_substantive_text_resets_echo_gate(self) -> None:
        controller = make_controller()
        assistant = make_assistant(controller)
        ctx1 = FakeChatCtx([FakeChatItem("user", "喂", id="u1")])
        self._collect(assistant, ctx1)
        ctx2 = FakeChatCtx([FakeChatItem("user", "月租多少？", id="u2")])
        self._collect(assistant, ctx2)
        ctx3 = FakeChatCtx([FakeChatItem("user", "喂", id="u3")])
        third = self._collect(assistant, ctx3)
        self.assertEqual(third, ["好的，我记一下。"], "实质内容后回声计数清零，喂不再被合并")


class WaitForHelloGateTests(unittest.TestCase):
    """Wait-for-Hello 开场窗口：对方先开口则 AI 不抢话。"""

    def _gate(self):
        from wait_for_hello import HelloGate

        return HelloGate()

    def test_callee_speaking_within_window_returns_true(self) -> None:
        gate = self._gate()

        async def _run():
            gate.on_user_state("speaking")
            return await gate.callee_spoke_first(timeout=1.0)

        self.assertTrue(asyncio.run(_run()))
        self.assertTrue(gate.spoke)

    def test_callee_silent_times_out_returns_false(self) -> None:
        gate = self._gate()

        async def _run():
            return await gate.callee_spoke_first(timeout=0.05)

        self.assertFalse(asyncio.run(_run()))
        self.assertFalse(gate.spoke)

    def test_late_speech_after_window_open_still_reports_spoke(self) -> None:
        gate = self._gate()

        async def _run():
            gate.on_user_state("listening")
            task = asyncio.ensure_future(gate.callee_spoke_first(timeout=1.0))
            await asyncio.sleep(0.01)
            gate.on_user_state("speaking")
            return await task

        self.assertTrue(asyncio.run(_run()))


class InterruptionHistoryTagTests(unittest.TestCase):
    """format_turn_text_with_interruption：截半句历史必须显式带打断标记。"""

    def test_interrupted_text_gets_tag_once(self) -> None:
        from services.inquiry.phone_agent.turn_policy import (
            INTERRUPTED_TAG,
            format_turn_text_with_interruption,
        )

        tagged = format_turn_text_with_interruption("低配一千一", interrupted=True)
        self.assertIn(INTERRUPTED_TAG, tagged)
        again = format_turn_text_with_interruption(tagged, interrupted=True)
        self.assertEqual(tagged, again, "重复标记不得叠加")

    def test_clean_text_untouched(self) -> None:
        from services.inquiry.phone_agent.turn_policy import format_turn_text_with_interruption

        self.assertEqual(format_turn_text_with_interruption("低配一千一", interrupted=False), "低配一千一")
        self.assertEqual(format_turn_text_with_interruption("", interrupted=True), "")


if __name__ == "__main__":
    unittest.main()
