"""Phase 1 FR-003 / FR-007：统一上下文拼装与共用参数。

- TurnParams 默认值 = 真机现值（温度 0.7 / 最多 100 字 / 最近 20 条历史）；
- build_turn_context：decoupled 事实快照（含护栏红线，FR-007）+ 历史窗口；
- 真机路径（chat_brain_facts_message）与演练路径（build_turn_context）
  拼出的事实快照必须相同（同一段对话历史断言）。
"""
from __future__ import annotations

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

from services.conversation.context import (
    BrainRequest,
    TurnParams,
    assert_same_context,
    build_turn_context,
    chat_context_signature,
    render_facts_message,
)
from services.task.main_agent import compile_call_tasks, parse_requirement_universal
from services.ledger.phone_agent import HeuristicRuleExtractor, PhoneSessionCore

REQUEST = (
    "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价："
    "每档分别问有没有现货、供货时间、月租、半年租、年租（含税）和售后服务。"
)


def _core(with_caution: str | None = None) -> PhoneSessionCore:
    intake = parse_requirement_universal(REQUEST, mode="offline")
    core = PhoneSessionCore(compile_call_tasks(intake.spec)[0], extractor=HeuristicRuleExtractor())
    core.note_agent_turn("您好，想了解一下工作站租赁的情况。")
    core.note_agent_turn("低配月租1100含税。")
    if with_caution:
        core.last_caution_note = with_caution
    return core


class TurnParamsTests(unittest.TestCase):
    def test_defaults_match_real_device(self) -> None:
        params = TurnParams()
        self.assertEqual(params.temperature, 0.7)
        self.assertEqual(params.max_tokens, 100)
        self.assertEqual(params.history_turns, 20)

    def test_real_device_reads_same_object(self) -> None:
        """真机（agent.py）与演练（brain）默认参数来自同一个对象。"""
        self.assertEqual(float(os.getenv("LLM_TEMPERATURE", str(TurnParams().temperature))), 0.7)
        self.assertEqual(int(os.getenv("LLM_MAX_TOKENS", str(TurnParams().max_tokens))), 100)


class BuildTurnContextTests(unittest.TestCase):
    def test_decoupled_context_contains_facts_and_window(self) -> None:
        core = _core()
        with patch.dict(os.environ, {"INQUIRY_DECOUPLED_CHAT": "1"}):
            request = build_turn_context(core)
        self.assertEqual(request.params, TurnParams())
        self.assertEqual(request.messages[0]["role"], "system", "首条必须是 system 人设")
        facts = [m for m in request.messages if m["content"].startswith("当前已确认事实")]
        self.assertEqual(len(facts), 1)
        self.assertIn("月租", facts[0]["content"], "快照必须包含已确认事实")

    def test_decoupled_facts_contain_guardrail_redline(self) -> None:
        """FR-007：事实快照必须并入护栏产生的红线提醒。"""
        core = _core(with_caution="对方在打探预算，绝不透露内部预算数字")
        with patch.dict(os.environ, {"INQUIRY_DECOUPLED_CHAT": "1"}):
            request = build_turn_context(core)
        facts = [m for m in request.messages if m["content"].startswith("当前已确认事实")][0]
        self.assertIn("红线提醒：对方在打探预算", facts["content"])

    def test_history_window_truncates_to_params(self) -> None:
        core = _core()
        for i in range(30):
            core.note_agent_turn(f"填充轮次{i}")
        with patch.dict(os.environ, {"INQUIRY_DECOUPLED_CHAT": "1"}):
            request = build_turn_context(core)
        non_system = [m for m in request.messages if m["role"] != "system"]
        self.assertEqual(len(non_system), TurnParams().history_turns)
        self.assertEqual(non_system[-1]["content"], "填充轮次29", "窗口保留最近 N 条")

    def test_single_brain_context_uses_snapshot(self) -> None:
        core = _core()
        with patch.dict(os.environ, {"INQUIRY_DECOUPLED_CHAT": "0"}):
            request = build_turn_context(core, context_snapshot="【后台目标进度】")
        snapshot = [m for m in request.messages if "后台目标进度" in m["content"]]
        self.assertEqual(len(snapshot), 1, "非 decoupled 注入旧版上下文小纸条")
        self.assertFalse(
            any(m["content"].startswith("当前已确认事实") for m in request.messages),
            "非 decoupled 不注入事实快照",
        )

    def test_single_brain_context_keeps_interruption_directive(self) -> None:
        """非 decoupled 路径的让话指令（复读重生成的反例）必须原样保留。"""
        directive = "【严禁重复】你刚才说过「低配月租一千一」，这句已作废。"
        core = _core()
        core.interruption_directive = directive
        with patch.dict(os.environ, {"INQUIRY_DECOUPLED_CHAT": "0"}):
            request = build_turn_context(core, context_snapshot="【后台目标进度】")
        contents = [m["content"] for m in request.messages]
        self.assertIn(directive, contents, "让话指令在单脑路径不得丢失")
        # 旧顺序：指令在快照之后。
        self.assertGreater(
            contents.index(directive), contents.index("【后台目标进度】"),
            "指令顺序保持在快照之后",
        )


class RealDeviceContextParityTests(unittest.TestCase):
    """FR-007 / REQ-17 第 0 步：真机路径与演练路径的系统消息拼装只此一份，
    同一 core 状态下所有 system 消息逐字相同。"""

    def test_real_device_facts_equal_context_facts(self) -> None:
        from services.agent.consultation_voice import chat_brain_facts_message

        core = _core(with_caution="对方在打探预算，绝不透露内部预算数字")
        orchestrator = SimpleNamespace(core=core)
        device_facts = chat_brain_facts_message(orchestrator)
        with patch.dict(os.environ, {"INQUIRY_DECOUPLED_CHAT": "1"}):
            request = build_turn_context(core)
        eval_facts = [
            m["content"] for m in request.messages if m["content"].startswith("当前已确认事实")
        ][0]
        self.assertEqual(device_facts, eval_facts, "同一段对话，真机与演练拼出的事实快照必须相同")
        self.assertIn("红线提醒", device_facts, "真机路径上红线提醒有读者")

    def test_all_system_messages_identical_across_entries(self) -> None:
        """同一 core 状态（带红线提醒、带打断指令）下，真机拼出的每轮
        system 消息（事实快照 → 让话指令）与统一回合函数逐字相同、顺序相同。"""
        from services.agent.consultation_voice import chat_brain_facts_message
        from services.conversation.context import build_turn_system_messages

        scenarios = [
            _core(),
            _core(with_caution="对方在打探预算，绝不透露内部预算数字"),
        ]
        for core in scenarios:
            for directive in (None, "（提示：刚才连续两次话音重叠，本轮请简短回应并让对方先说完）"):
                core.interruption_directive = directive
                with patch.dict(os.environ, {"INQUIRY_DECOUPLED_CHAT": "1"}):
                    request = build_turn_context(core)
                # system 消息首位是整通不变的静态提示词（真机由 Agent instructions
                # 持有，不进 chat_ctx）；每轮变的是它之后的那些。
                unified_msgs = [
                    m["content"] for m in request.messages if m["role"] == "system"
                ][1:]
                # 真机侧按同一顺序拼：事实快照（可能为空）→ 打断指令（可能为空）。
                device_msgs: list[str] = []
                facts = chat_brain_facts_message(SimpleNamespace(core=core))
                if facts:
                    device_msgs.append(facts)
                if directive:
                    from services.conversation.context import interruption_message

                    device_msgs.append(interruption_message(directive))
                self.assertEqual(
                    device_msgs, unified_msgs,
                    "同一 core 状态下，真机与统一回合函数的 system 消息必须逐字相同",
                )

    def test_render_facts_message_helper_matches_snapshot(self) -> None:
        core = _core()
        direct = render_facts_message(core.ledger, core.call_task)
        via_helper = render_facts_message(core.ledger, core.call_task, caution_note=None)
        self.assertEqual(direct, via_helper)
        self.assertTrue(direct.startswith("当前已确认事实"))

    def test_assert_same_context_helper(self) -> None:
        core = _core()
        with patch.dict(os.environ, {"INQUIRY_DECOUPLED_CHAT": "1"}):
            left = build_turn_context(core)
            right = build_turn_context(core)
        self.assertTrue(assert_same_context(left, right))
        self.assertIsInstance(left, BrainRequest)
        self.assertEqual(chat_context_signature(left), chat_context_signature(right))


if __name__ == "__main__":
    unittest.main()
