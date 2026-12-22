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
from services.conversation.context import build_turn_system_messages
from services.conversation.turn import plan_turn, run_turn  # noqa: E402
from services.task.main_agent import compile_call_tasks, parse_requirement_universal  # noqa: E402
from services.ledger.phone_agent import HeuristicRuleExtractor, PhoneSessionCore  # noqa: E402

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

    def test_inputs_match_turn_by_turn(self) -> None:
        """REQ-17 第 0 步：同一剧本两条路径逐轮决策一致，给主脑的 system
        消息逐字相同（「通话情况」、让话指令都来自同一份拼装）。两侧都在线上
        开关（VOICE_BRAIN_LED=1）下跑；旧「当前已确认事实」快照随 llm_node_legacy 删除。

        两处已知的放置差异（plan REQ-17 表，收口保留）：
        - 「通话情况」真机全通只维护一条、有变化才原位换新；统一侧每轮重拼。
          所以断言「累计上下文等效」，不是每轮新增逐字相等。
        - 复读反例真机下一轮注入、评测当场重生成——含「严禁重复」的消息
          单独断言，不进逐字对比。
        """
        device, _journal = real_device_turn_trace(SCRIPT_INPUT, REPLY_TEXT)
        unified = unified_turn_trace(SCRIPT_INPUT, REPLY_TEXT)
        self.assertEqual([t["action"] for t in device], [t["action"] for t in unified])
        for k, (d, u) in enumerate(zip(device, unified)):
            d_msgs = [m for m in d["system_msgs"] if "严禁重复" not in m]
            # 统一侧消息首位是整通不变的静态提示词（真机由 Agent instructions 持有，
            # 不进 chat_ctx），从第二位起是每轮变的 system 消息。
            u_msgs = [m for m in u["system_msgs"][1:] if "严禁重复" not in m]
            # 真机本轮注入的消息都必须来自同一份拼装（无凭空注入）。
            for message in d_msgs:
                self.assertIn(message, u_msgs, f"第 {k + 1} 轮真机注入了统一侧没有的消息")
            # 统一侧本轮的消息要么本轮注入、要么已在上下文里（快照未变时不重发）。
            for message in u_msgs:
                self.assertTrue(
                    message in d_msgs or message in d["ctx_system_msgs"],
                    f"第 {k + 1} 轮统一侧消息未进真机上下文：{message[:30]}…",
                )
        # 「通话情况」全通只维护一条（R4 语义：有变化原位换新）——数 chat_ctx 的
        # 实际 items 而不是追加日志，快照中途变化时替换也不会算成两条。
        situation_count = sum(
            1 for item in device[-1]["ctx_items"]
            if getattr(item, "role", None) == "system"
            and (getattr(item, "text_content", "") or "").startswith("【通话情况】")
        )
        self.assertEqual(situation_count, 1, "真机全通只维护一条「通话情况」")
        # 复读反例两侧都注入了，只是轮次错开（真机 t+1 / 评测当轮）。
        self.assertTrue(
            any("严禁重复" in m for t in device for m in t["system_msgs"]),
            "真机侧必须出现复读反例",
        )
        self.assertTrue(
            any("严禁重复" in m for t in unified for m in t["system_msgs"]),
            "统一侧必须出现复读反例",
        )

    def test_ending_events_match(self) -> None:
        """REQ-17 第 0 步：收尾触发的事件对得上（去机器腔命中逐条一致，
        复读触发次数一致；事件名映射：postprocess_de_robotize ↔ de_robotize，
        postprocess_repeat_detected ↔ repeat_guard_next（K6 收口：两侧都是下一轮注入）。"""
        device, journal = real_device_turn_trace(SCRIPT_INPUT, REPLY_TEXT)
        unified = unified_turn_trace(SCRIPT_INPUT, REPLY_TEXT)

        device_robotic = [sorted(p.get("hits", [])) for a, p in journal.records
                          if a == "postprocess_de_robotize"]
        unified_robotic = [sorted(e.get("hits", [])) for t in unified
                           for e in t["events"] if e.get("step") == "de_robotize"]
        self.assertEqual(device_robotic, unified_robotic, "去机器腔命中必须一致")

        device_repeat = sum(1 for a, _ in journal.records
                            if a == "postprocess_repeat_detected")
        unified_repeat = sum(1 for t in unified for e in t["events"]
                             if e.get("step") == "repeat_guard_next")
        self.assertEqual(device_repeat, unified_repeat, "复读兜底触发次数必须一致")
        self.assertGreater(device_repeat, 0, "剧本必须触发过复读兜底")

    def test_static_system_prompt_is_single_assembly(self) -> None:
        """整通不变的 system 提示词只有一份拼装：build_static_system_prompt
        与 build_chat_brain_prompt（真机 agent.py 同款）逐字相同。"""
        from services.conversation.context import build_static_system_prompt
        from services.conversation.prompt_builder import build_chat_brain_prompt

        core = _make_core()
        self.assertEqual(
            build_static_system_prompt(core, decoupled=True),
            build_chat_brain_prompt(core.call_task),
        )


class ContextRecordingBrain(FakeBrain):
    """统一侧假主脑：按 OpenAICompatibleResponder 的方式经 build_turn_context 拼输入并记录。"""

    def __init__(self, reply: str = "低配月租一千一，含税。") -> None:
        super().__init__(reply)
        self.turn_system_msgs: list[list[str]] = []

    async def reply(self, core, directive, snapshot):  # noqa: ANN001
        from services.conversation.context import build_turn_context

        request = build_turn_context(core, directive, snapshot)
        self.turn_system_msgs.append(
            [m.get("content", "") for m in request.messages if m.get("role") == "system"]
        )
        return await super().reply(core, directive, snapshot)


SCRIPT_INPUT = ["你好，想问下月租。", "低配含税。", "月租一千一含税吗？"]
REPLY_TEXT = "低配月租一千一，含税。"


def unified_turn_trace(script: list[str], reply: str) -> list[dict]:
    """统一回合函数逐轮：决策、给主脑的 system 消息、收尾事件。

    core_snapshot 是该轮开始前的账本状态（并发模式下主脑看到的事实快照
    就是这个时刻拼出来的）。
    """
    import copy

    core = _make_core()
    brain = ContextRecordingBrain(reply)
    policy = TurnPolicyEngine(supplier_short="优易电脑租赁")
    per_turn: list[dict] = []
    with patch.dict(os.environ, {"INQUIRY_DECOUPLED_CHAT": "1", "VOICE_BRAIN_LED": "1"}):
        for user_text in script:
            snapshot = copy.deepcopy(core)
            directive = core.next_directive(remaining_seconds=600)
            outcome = asyncio.run(run_turn(
                core, brain,
                policy=policy, user_text=user_text,
                mode="concurrent", extract=True, postprocess=True,
                directive=directive,
                interruption_streak=policy.interruption_streak,
            ))
            per_turn.append({
                "action": outcome.action,
                "system_msgs": list(brain.turn_system_msgs[-1]),
                "events": [dict(e) for e in outcome.events],
                "core_snapshot": copy.deepcopy(snapshot),
            })
    return per_turn


def real_device_turn_trace(script: list[str], reply: str) -> tuple[list[dict], "RecordingJournal"]:
    """真机入口逐轮：决策、注入 chat_ctx 的 system 消息（假 LiveKit，零模型调用）。

    每轮的事实快照取自统一侧同轮开始前的 core 状态（deepcopy）——
    真机 llm_node 不跑记账，两边的输入必须由同一份拼装产出。
    """
    import copy

    from livekit.agents import Agent

    async def fake_llm_node(agent, chat_ctx, tools, model_settings):  # noqa: ANN001
        yield reply

    unified = unified_turn_trace(script, reply)
    journal = RecordingJournal()

    async def force_close(*_a, **_k) -> None:  # noqa: ANN002
        return None

    controller = SimpleNamespace(
        finishing=False, closed=False, journal=journal,
        session=None, force_close_after_farewell=force_close,
    )
    assistant = ConsultationAssistant(controller)
    orchestrator = SimpleNamespace(core=None)
    assistant.orchestrator = orchestrator
    ctx = FakeChatCtx()

    async def drive():
        per_turn: list[dict] = []
        # 一通电话一个 CallState（生产语义）：每轮换成统一侧的 core 快照时状态对象不换，
        # 否则上一轮写在 CallState 里的复读反例会跟着旧快照一起丢掉。
        shared_state = None
        for k, user_text in enumerate(script):
            orchestrator.core = copy.deepcopy(unified[k]["core_snapshot"])
            if shared_state is None:
                shared_state = orchestrator.core.call_state
            else:
                orchestrator.core.call_state = shared_state
            before = len(ctx.system_messages)
            ctx.items.append(FakeChatItem("user", user_text, id=f"u{k}"))
            _ = [c async for c in assistant.llm_node(ctx, [], {})]
            decisions = [p for a, p in journal.records if a == "turn_policy_decision"]
            per_turn.append({
                "action": decisions[len(per_turn)]["action"],
                "system_msgs": list(ctx.system_messages[before:]),
                "ctx_system_msgs": list(ctx.system_messages),
                "ctx_items": list(ctx.items),
            })
        return per_turn

    original_default = Agent.default
    Agent.default = SimpleNamespace(llm_node=fake_llm_node)
    try:
        with patch.dict(os.environ, {"INQUIRY_DECOUPLED_CHAT": "1", "VOICE_BRAIN_LED": "1"}):
            return asyncio.run(drive()), journal
    finally:
        Agent.default = original_default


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

    def test_repeat_guard_is_recorded_and_injected_next_turn(self) -> None:
        """逐字复读兜底（K6 收口）：命中 → 记反例、不再第二次调主脑；
        下一轮 build_turn_system_messages 注入【严禁重复】并消费一次。"""
        core = _make_core()
        core.note_agent_turn("低配一千一一个月含税")
        brain = FakeBrain(reply="低配一千一一个月含税")
        policy = TurnPolicyEngine(supplier_short="优易电脑租赁")
        policy.mark_opening_delivered()
        outcome = asyncio.run(run_turn(
            core, brain, policy=policy, user_text="低配月租多少",
            mode="concurrent", postprocess=True, interruption_streak=0,
        ))
        self.assertEqual(brain.calls, 1, "文字侧不再当场重生成——与真机同机制")
        self.assertEqual(outcome.repeat_guard_next, core.call_state.repeat_guard)
        self.assertIn("repeat_guard_next", [e["step"] for e in outcome.events])
        self.assertIn("严禁重复", core.call_state.repeat_guard)

        next_messages = build_turn_system_messages(core)
        self.assertTrue(any("严禁重复" in m for m in next_messages), "下一轮注入反例")
        self.assertIsNone(core.call_state.repeat_guard, "反例消费一次即清空")
        again = build_turn_system_messages(core)
        self.assertFalse(any("严禁重复" in m for m in again), "不会重复注入")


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
        self.assertEqual(outcome.reply, "你们要几台？")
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
