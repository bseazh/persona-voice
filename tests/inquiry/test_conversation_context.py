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

    def test_long_history_truncation_preserves_situation_card_facts(self) -> None:
        from services.conversation.context import assemble_turn_context

        core = _core()
        core.note_agent_turn("请问你们深圳觅拓这边需要的4070现货有吗？")
        for i in range(25):
            core.note_agent_turn(f"对话填充第{i}句。")
        assembled = assemble_turn_context(core)
        self.assertEqual(len(assembled.history), 20, "Slot 2 历史窗口严格裁剪到 20 条")
        self.assertTrue(assembled.situation_card.asked_questions, "裁剪后 Slot 3 仍保留早期问过的问题")
        self.assertIn("4070现货有吗", assembled.situation_text)

    def test_slot4_priority_and_single_consumption(self) -> None:
        from services.conversation.context import assemble_turn_context
        from services.conversation.rules import TurnPolicyEngine

        core = _core()
        policy = TurnPolicyEngine(call_state=core.call_state)
        policy.opening_delivered = True
        policy.interruption_streak = 2
        core.call_state.repeat_guard = "【严禁重复】不要重复上一句"

        first = assemble_turn_context(
            core, policy=policy, time_low=True, silent_due=True, consume_repeat_guard=True
        )
        self.assertEqual(first.state, "time_low", "优先级 time_low 必须压过 silent 与 interrupted")
        self.assertTrue(first.repeat_guard_fired)
        self.assertIsNone(core.call_state.repeat_guard, "repeat_guard 单次消费后立即清空")

        second = assemble_turn_context(core, policy=policy, consume_repeat_guard=True)
        self.assertFalse(second.repeat_guard_fired, "下一轮不再残留上一轮复读反例")

    def test_livekit_adapter_idempotent_across_multiple_turns(self) -> None:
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

        core = _core()
        chat_ctx = _FakeChatCtx()
        for i in range(3):
            core.note_agent_turn(f"第{i}轮询问：你们有现货吗？")
            assemble_turn_context(core).apply_to_livekit_chat_ctx(chat_ctx)
        sit_msgs = [i for i in chat_ctx.items if i.role == "system" and i.text_content.startswith("【通话情况】")]
        self.assertEqual(len(sit_msgs), 1, "连续多轮投影后【通话情况】必须保持唯一 1 条")

    def test_read_tag_only_reply_triggers_fallback_not_empty(self) -> None:
        """TDD RED：主脑只吐 <r>...</r> 没吐正文时，后处理不得返回空串让 AI 整轮哑巴，也不得泄露标签。"""
        from services.conversation.turn import postprocess_reply

        core = _core()
        cleaned, record = postprocess_reply(core, "<r>接住功能替代信息|推进|确认能否替代</r>")
        self.assertEqual(record["turn_read"], "接住功能替代信息|推进|确认能否替代")
        self.assertTrue(cleaned.strip(), "纯 <r> 回复必须给出简短自然兜底，不能整轮哑巴")
        self.assertNotIn("<r>", cleaned)
        self.assertNotIn("</r>", cleaned)

    def test_call_settings_default_disables_turn_read_tag(self) -> None:
        """TDD RED：白盒 4 槽位已完整记录决策，默认关闭 <r> 省延迟并防空正文；显式设 1 可开启。"""
        from unittest.mock import patch
        from services.conversation.call_state import CallSettings

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VOICE_TURN_READ_TAG", None)
            self.assertFalse(CallSettings.from_env().enable_turn_read_tag)
        with patch.dict(os.environ, {"VOICE_TURN_READ_TAG": "1"}):
            self.assertTrue(CallSettings.from_env().enable_turn_read_tag)


if __name__ == "__main__":
    unittest.main()
