"""Phase 1 FR-003 / FR-007：统一上下文拼装与共用参数（唯一主路径）。"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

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
    def test_context_contains_situation_and_window(self) -> None:
        core = _core()
        request = build_turn_context(core)
        self.assertEqual(request.params, TurnParams())
        self.assertEqual(request.messages[0]["role"], "system", "首条必须是 system 静态头")
        situations = [m for m in request.messages if m["content"].startswith("【通话情况】")]
        self.assertEqual(len(situations), 1)

    def test_situation_contains_guardrail_redline(self) -> None:
        """FR-007：通话情况必须并入护栏产生的红线提醒。"""
        core = _core(with_caution="对方在打探预算，绝不透露内部预算数字")
        request = build_turn_context(core)
        sit = [m for m in request.messages if m["content"].startswith("【通话情况】")][0]
        self.assertIn("红线提醒：对方在打探预算", sit["content"])

    def test_history_window_truncates_to_params(self) -> None:
        core = _core()
        for i in range(30):
            core.note_agent_turn(f"填充轮次{i}")
        request = build_turn_context(core)
        non_system = [m for m in request.messages if m["role"] != "system"]
        self.assertEqual(len(non_system), TurnParams().history_turns)
        self.assertEqual(non_system[-1]["content"], "填充轮次29", "窗口保留最近 N 条")

    def test_assert_same_context_helper(self) -> None:
        core = _core()
        left = build_turn_context(core)
        right = build_turn_context(core)
        self.assertTrue(assert_same_context(left, right))
        self.assertIsInstance(left, BrainRequest)
        self.assertEqual(chat_context_signature(left), chat_context_signature(right))


class UnifiedFourSlotAssemblerTests(unittest.TestCase):
    """4 槽位统一 Deep Module 行为测试：结构化槽位 + <r> 一键开关 + 双薄 Adapter 同构。"""

    def test_four_slots_and_turn_read_tag_toggle(self) -> None:
        from services.conversation.call_state import CallSettings, CallState
        from services.conversation.context import assemble_turn_context

        core = _core(with_caution="对方在打探预算")
        core.call_state = CallState(settings=CallSettings(enable_turn_read_tag=False))
        core.call_state.repeat_guard = "【严禁重复】不要重复刚才那句"

        assembled = assemble_turn_context(core, consume_repeat_guard=True)
        self.assertNotIn("<r>", assembled.situation_text, "关闭开关后不得再要求吐 <r>")
        self.assertIn("红线提醒：对方在打探预算", assembled.situation_text)
        self.assertTrue(assembled.repeat_guard_fired)
        self.assertIsNone(core.call_state.repeat_guard, "复读反例单次消费即清")
        slots = assembled.to_slots_trace()
        self.assertFalse(slots["enable_turn_read_tag"])
        self.assertTrue(slots["repeat_guard_fired"])
        self.assertGreater(slots["task_brief_chars"], 100)

    def test_openai_and_livekit_adapters_project_identical_dynamic_system_messages(self) -> None:
        from services.conversation.context import assemble_turn_context

        class _FakeItem:
            def __init__(self, role: str, text_content: str) -> None:
                self.role = role
                self.text_content = text_content

        class _FakeChatCtx:
            def __init__(self) -> None:
                self.items: list[_FakeItem] = [_FakeItem("system", "STATIC_HEAD")]

            def add_message(self, *, role: str, content: str) -> None:
                self.items.append(_FakeItem(role, content))

            def truncate(self, *, max_items: int) -> None:
                if len(self.items) > max_items:
                    self.items = [self.items[0]] + self.items[-(max_items - 1):]

        core = _core(with_caution="对方催促付定金")
        assembled = assemble_turn_context(core)

        openai_sys = [m["content"] for m in assembled.to_openai_messages() if m["role"] == "system"][1:]
        chat_ctx = _FakeChatCtx()
        assembled.apply_to_livekit_chat_ctx(chat_ctx)
        livekit_sys = [i.text_content for i in chat_ctx.items if i.role == "system"][1:]
        self.assertEqual(openai_sys, livekit_sys, "两个薄 Adapter 投影的动态系统消息必须逐字一致")


if __name__ == "__main__":
    unittest.main()
