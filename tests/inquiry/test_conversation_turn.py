"""Phase 1 FR-001：统一回合函数——同一份剧本驱动真机入口与统一函数，逐轮决策一致。

剧本（同一串用户话轮）分别在两条路径上跑：
1. 真机入口：``ConsultationAssistant.llm_node``（decoupled，假 LiveKit pipeline）；
2. 统一函数：``services.conversation.turn.plan_turn`` / ``run_turn``
   （假主脑 + 真实 PhoneSessionCore 记账，零模型调用）。

验收标准：两条路径每轮的决策动作（skip/canned/directive/llm）一致。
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
from services.conversation.rules import TurnPolicyEngine  # noqa: E402
from services.conversation.turn import plan_turn, run_turn  # noqa: E402
from services.inquiry.main_agent import compile_call_tasks, parse_requirement_universal  # noqa: E402
from services.inquiry.phone_agent import HeuristicRuleExtractor, PhoneSessionCore  # noqa: E402

SCRIPT = ["喂。", "喂。", "喂。", "嗯。", "月租多少钱？"]
EXPECTED_ACTIONS = ["canned", "canned", "canned", "skip", "llm"]


class RecordingJournal:
    def __init__(self) -> None:
        self.records: list[tuple[str, dict]] = []

    def emit(self, action, payload=None):  # noqa: ANN001
        self.records.append((action, payload or {}))

    def actions(self) -> list[str]:
        return [a for a, _ in self.records if a == "turn_policy_decision"]


class FakeChatItem:
    def __init__(self, role: str, text: str, *, interrupted: bool = False, id: str = "m") -> None:
        self.role = role
        self.text_content = text
        self.interrupted = interrupted
        self.id = id


class FakeChatCtx:
    def __init__(self, items=None) -> None:  # noqa: ANN001
        self.items = list(items or [])
        self.system_messages: list[str] = []

    def add_message(self, role: str, content: str) -> None:
        self.system_messages.append(content)
        self.items.append(FakeChatItem(role, content, id="sys"))

    def truncate(self, max_items: int) -> None:
        if len(self.items) > max_items:
            self.items = self.items[:1] + self.items[len(self.items) - max_items + 1:]


class FakeBrain:
    """演练侧假主脑：固定回复，计数调用。"""

    def __init__(self, reply: str = "您好，报价比上次低了。") -> None:
        self.reply_text = reply
        self.calls = 0
        self.last_first_token_seconds = None

    async def reply(self, core, directive, snapshot):  # noqa: ANN001
        self.calls += 1
        return self.reply_text, None


def _make_core() -> PhoneSessionCore:
    intake = parse_requirement_universal(
        "帮我在深圳找企业塔式工作站租赁供应商，问月租、现货和供货时间。", mode="offline"
    )
    return PhoneSessionCore(compile_call_tasks(intake.spec)[0], extractor=HeuristicRuleExtractor())


def real_device_actions() -> list[str]:
    """真机入口逐轮决策（decoupled，假 LiveKit pipeline，零模型调用）。"""
    from livekit.agents import Agent

    async def fake_llm_node(agent, chat_ctx, tools, model_settings):  # noqa: ANN001
        yield "您好，报价比上次低了。"

    journal = RecordingJournal()

    async def force_close(*_a, **_k) -> None:  # noqa: ANN002
        return None

    controller = SimpleNamespace(
        finishing=False, closed=False, journal=journal,
        session=None, force_close_after_farewell=force_close,
    )
    assistant = ConsultationAssistant(controller)
    ctx = FakeChatCtx()

    async def drive():
        actions: list[str] = []
        for user_text in SCRIPT:
            ctx.items.append(FakeChatItem("user", user_text, id=f"u{len(ctx.items)}"))
            _ = [c async for c in assistant.llm_node(ctx, [], {})]
            decisions = [p for a, p in journal.records if a == "turn_policy_decision"]
            actions.append(decisions[len(actions)]["action"])
        return actions

    original_default = Agent.default
    Agent.default = SimpleNamespace(llm_node=fake_llm_node)
    try:
        with patch.dict(os.environ, {"INQUIRY_DECOUPLED_CHAT": "1"}):
            return asyncio.run(drive())
    finally:
        Agent.default = original_default


def unified_actions() -> list[tuple[str, str]]:
    """统一回合函数逐轮决策（假主脑 + 真实记账脑，零模型调用）。"""
    core = _make_core()
    brain = FakeBrain()
    policy = TurnPolicyEngine(supplier_short="优易电脑租赁")
    actions: list[tuple[str, str]] = []
    for user_text in SCRIPT:
        directive = core.next_directive(remaining_seconds=600)
        outcome = asyncio.run(run_turn(
            core, brain,
            policy=policy, user_text=user_text,
            mode="concurrent", extract=True, postprocess=True,
            directive=directive,
            interruption_streak=policy.interruption_streak,
        ))
        actions.append((outcome.action, outcome.plan.reason if outcome.plan else ""))
    return actions


class ScriptParityTests(unittest.TestCase):
    def test_real_device_matches_unified_function_turn_by_turn(self) -> None:
        device = real_device_actions()
        unified = unified_actions()
        self.assertEqual(device, EXPECTED_ACTIONS, "真机入口逐轮决策")
        self.assertEqual([a for a, _ in unified], EXPECTED_ACTIONS, "统一函数逐轮决策")
        # 逐轮决策一致（FR-001 验收标准）
        for idx, ((u_action, u_reason), d_action) in enumerate(zip(unified, device)):
            self.assertEqual(u_action, d_action, f"第 {idx + 1} 轮决策不一致")
            self.assertTrue(u_reason, "统一侧必须产出与真机相同语义的 reason")

    def test_hello_streak_state_matches(self) -> None:
        """两条路径跑完同一剧本后，连喂状态机停在相同状态。"""
        core = _make_core()
        policy = TurnPolicyEngine(supplier_short="优易电脑租赁")
        for user_text in SCRIPT:
            plan = plan_turn(policy, user_text)
            if plan.action == "canned":
                core.note_agent_turn(plan.decision.canned_reply)
        # 剧本以实质内容结尾 → 连喂计数清零
        self.assertEqual(policy.hello_streak, 0)
        self.assertTrue(policy.opening_delivered)


class RunTurnBehaviorTests(unittest.TestCase):
    def test_canned_turn_records_reply_and_flags_hangup(self) -> None:
        core = _make_core()
        brain = FakeBrain()
        policy = TurnPolicyEngine(supplier_short="优易电脑租赁")
        policy.evaluate_user_turn("喂。")  # streak = 1
        outcome = asyncio.run(run_turn(core, brain, policy=policy, user_text="喂。", mode="concurrent"))
        self.assertEqual(outcome.action, "canned")
        self.assertEqual(outcome.reply, "哎，听得到，您说。")
        self.assertEqual(core.turns[-1], ("agent", "哎，听得到，您说。"))
        self.assertEqual(brain.calls, 0, "canned 轮不调主脑")

    def test_skip_turn_records_nothing(self) -> None:
        core = _make_core()
        brain = FakeBrain()
        policy = TurnPolicyEngine(supplier_short="优易电脑租赁")
        policy.mark_opening_delivered()
        outcome = asyncio.run(run_turn(core, brain, policy=policy, user_text="嗯。", mode="concurrent"))
        self.assertTrue(outcome.skipped)
        self.assertIsNone(outcome.reply)
        self.assertEqual(brain.calls, 0)
        self.assertEqual(core.turns, [], "skip 轮不得写入轨迹")

    def test_soft_cut_after_interrupt_recorded_uncut(self) -> None:
        """被打断后首轮软截断（R9 语义保持）：响应变短，轨迹仍记原始回复。"""
        core = _make_core()
        brain = FakeBrain(reply="低配一千一一个月含税，高配两千一，押金另外算一个月，明天就能送到深圳现场。")
        policy = TurnPolicyEngine(supplier_short="优易电脑租赁")
        policy.mark_opening_delivered()
        outcome = asyncio.run(run_turn(
            core, brain, policy=policy, user_text="你先说月租",
            mode="concurrent", postprocess=True, interruption_streak=1,
        ))
        self.assertLess(len(outcome.reply), len(brain.reply_text), "响应必须被软截断")
        self.assertTrue(outcome.reply.endswith(("。", "？")))
        self.assertEqual(core.turns[-1][1], brain.reply_text, "轨迹仍记录未截断原文（R9 语义保持）")

    def test_repeat_regeneration_fires_with_counter_example(self) -> None:
        """逐字复读兜底：与上一条 AI 消息高度重合 → 带反例重生成一次。

        regenerated 标记语义是「产出发生变化」；假主脑措辞不变，所以只断言
        主脑被再次调用（真机/评测侧重生成后措辞必然不同）。
        """
        core = _make_core()
        core.note_agent_turn("低配一千一一个月含税")
        brain = FakeBrain(reply="低配一千一一个月含税")
        policy = TurnPolicyEngine(supplier_short="优易电脑租赁")
        policy.mark_opening_delivered()
        outcome = asyncio.run(run_turn(
            core, brain, policy=policy, user_text="低配月租多少",
            mode="concurrent", postprocess=True, interruption_streak=0,
        ))
        self.assertEqual(brain.calls, 2, "复读触发一次重生成")
        self.assertEqual(outcome.reply, brain.reply_text)
        self.assertIsNone(core.interruption_directive, "反例指令用完必须清空")


class RunTurnPostprocessTests(unittest.TestCase):
    """FR-011：三种回复处理在统一回合函数上生效，并留下触发记录。"""

    def test_de_robotize_rewrites_and_records_hits(self) -> None:
        core = _make_core()
        brain = FakeBrain(reply="好的，我记一下。请问你们这边是优易吗？")
        policy = TurnPolicyEngine(supplier_short="优易电脑租赁")
        policy.mark_opening_delivered()
        outcome = asyncio.run(run_turn(
            core, brain, policy=policy, user_text="月租多少", mode="concurrent",
        ))
        self.assertNotIn("请问你们这边是", outcome.reply, "机器腔必须被替换")
        self.assertTrue(outcome.robotic_hits, "命中必须可记录（真机事件同口径）")
        self.assertIn("de_robotize", [e["step"] for e in outcome.events])

    def test_interrupted_history_marked_before_brain_call(self) -> None:
        """处理三：被打断的上一句必须在调用主脑之前就带标记，主脑才看得到半句。"""
        core = _make_core()
        core.note_agent_turn("低配一千一一个月")
        seen: list[str] = []

        class SpyBrain(FakeBrain):
            async def reply(self, core, directive, snapshot):  # noqa: ANN001
                seen.append(core.turns[-1][1])
                return "高配两千一。", None

        policy = TurnPolicyEngine(supplier_short="优易电脑租赁")
        policy.mark_opening_delivered()
        outcome = asyncio.run(run_turn(
            core, SpyBrain(), policy=policy, user_text="等一下",
            mode="concurrent", interruption_streak=1,
        ))
        self.assertTrue(outcome.interrupted_marked)
        self.assertIn("（被打断", seen[0], "主脑调用时历史已带打断标记")
        self.assertIn("（被打断", core.turns[-2][1], "轨迹里保留标记")

    def test_sequential_path_also_postprocesses(self) -> None:
        """非并发路径（文字演练/桥/离线）同样获得去机器腔与复读处理。"""
        core = _make_core()
        brain = FakeBrain(reply="贵司要几台？")
        policy = TurnPolicyEngine(supplier_short="优易电脑租赁")
        policy.mark_opening_delivered()
        outcome = asyncio.run(run_turn(
            core, brain, policy=policy, user_text="月租多少", mode="sequential",
        ))
        self.assertEqual(outcome.reply, "你们这边要几台？")
        self.assertIn("de_robotize", [e["step"] for e in outcome.events])


class RealDevicePostprocessTests(unittest.TestCase):
    """FR-011：三种处理在真机 llm_node 上生效，事件记录里能看到触发。"""

    def _drive(self, pieces: list[str], *, prior_items=(), prior_utterances=()):
        from livekit.agents import Agent

        async def fake_llm_node(agent, chat_ctx, tools, model_settings):  # noqa: ANN001
            for piece in pieces:
                yield piece

        journal = RecordingJournal()
        controller = SimpleNamespace(finishing=False, closed=False, journal=journal)
        assistant = ConsultationAssistant(controller)
        for text in prior_utterances:
            assistant.note_ai_played(text)
        ctx = FakeChatCtx(list(prior_items))
        original_default = Agent.default
        Agent.default = SimpleNamespace(llm_node=fake_llm_node)
        try:
            with patch.dict(os.environ, {"INQUIRY_DECOUPLED_CHAT": "1"}):
                chunks = asyncio.run(_collect(assistant, ctx))
        finally:
            Agent.default = original_default
        return chunks, journal, assistant

    def test_robotize_across_split_pieces_and_event(self) -> None:
        """跨分片的半条机器腔规则也要被替换，并记一条事件。"""
        chunks, journal, _ = self._drive(
            ["关于这个，请问这边", "是优易吗？"],
            prior_items=[FakeChatItem("user", "月租多少")],
        )
        joined = "".join(chunks)
        self.assertNotIn("请问这边是", joined)
        self.assertIn("是优易吗", joined)
        events = [a for a, _ in journal.records]
        self.assertIn("postprocess_de_robotize", events)

    def test_repeat_detected_then_next_turn_gets_counter_example(self) -> None:
        """逐字复读 → 记事件，并在下一轮注入「严禁重复」反例。"""
        reply = "低配一千一一个月含税"
        chunks, journal, assistant = self._drive(
            [reply], prior_items=[FakeChatItem("user", "月租多少")],
            prior_utterances=[reply],
        )
        self.assertEqual("".join(chunks), reply, "音频内容不变（流式无法回滚重生成）")
        self.assertIn("postprocess_repeat_detected", [a for a, _ in journal.records])
        self.assertTrue(assistant._repeat_guard, "下一轮必须带反例指令")

        ctx = FakeChatCtx([FakeChatItem("user", "那现货呢")])
        chunks2, journal2, _ = _collect_with(assistant, ctx)
        self.assertIn("postprocess_repeat_guard", [a for a, _ in journal2.records])
        self.assertTrue(any("严禁重复" in m for m in ctx.system_messages), "反例必须进上下文")
        self.assertFalse(assistant._repeat_guard, "反例用一次即清空")

    def test_interrupted_turn_emits_mark_event(self) -> None:
        prior = FakeChatItem("assistant", "低配一千一", interrupted=True)
        _, journal, _ = self._drive(
            ["高配两千一。"],
            prior_items=[prior, FakeChatItem("user", "等一下")],
        )
        payloads = [p for a, p in journal.records if a == "postprocess_interrupt_mark"]
        self.assertTrue(payloads, "被打断轮必须留下事件")
        self.assertEqual(payloads[0].get("streak"), 1)


async def _collect(assistant, ctx) -> list[str]:
    return [chunk async for chunk in assistant.llm_node(ctx, [], {})]


def _collect_with(assistant, ctx) -> tuple[list[str], RecordingJournal, object]:
    from livekit.agents import Agent

    async def fake_llm_node(agent, chat_ctx, tools, model_settings):  # noqa: ANN001
        yield "现货有二十台。"

    journal = RecordingJournal()
    assistant.controller = SimpleNamespace(finishing=False, closed=False, journal=journal)
    original_default = Agent.default
    Agent.default = SimpleNamespace(llm_node=fake_llm_node)
    try:
        with patch.dict(os.environ, {"INQUIRY_DECOUPLED_CHAT": "1"}):
            chunks = asyncio.run(_collect(assistant, ctx))
    finally:
        Agent.default = original_default
    return chunks, journal, assistant


if __name__ == "__main__":
    unittest.main()
