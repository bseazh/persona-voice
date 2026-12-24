"""Task 3: Slot 4 LineEvent single-consumption attention & unified turn disposition routing tests."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
import unittest

from services.conversation.context import (
    TURN_CONTEXT_SNAPSHOT,
    assemble_turn_context,
    build_turn_context,
    emit_text_turn_context,
    summarize_chat_context,
)
from services.conversation.rules import (
    BIZ_REJECT_ATTENTION_TEXT,
    WRONG_NUMBER_APOLOGY_REPLY,
    TurnPolicyEngine,
)
from services.conversation.turn import (
    advance_turn,
    begin_turn,
    disposition_to_hangup_reason,
    plan_turn,
    run_turn,
)
from services.ledger.phone_agent import HeuristicRuleExtractor, PhoneSessionCore
from services.task.main_agent import compile_call_tasks, load_profile
from services.task.schemas import HangupReason


def _make_task():
    return compile_call_tasks(load_profile("workstation_rental_dual"))[0]


def _make_core(task=None) -> PhoneSessionCore:
    core = PhoneSessionCore(task or _make_task(), extractor=HeuristicRuleExtractor())
    core.note_agent_turn("喂您好，是智租那边吧？")
    return core


class _FakeChatItem:
    def __init__(self, role: str, content: str) -> None:
        self.role = role
        self.text_content = content


class _FakeChatCtx:
    def __init__(self) -> None:
        self.items: list[_FakeChatItem] = [_FakeChatItem("system", "静态系统提示词")]

    def add_message(self, *, role: str, content: str) -> None:
        self.items.append(_FakeChatItem(role, content))

    def truncate(self, *, max_items: int) -> None:
        if len(self.items) > max_items + 1:
            self.items = [self.items[0], *self.items[-max_items:]]


class _CapturingBrain:
    """Fake brain that builds turn context just like OpenAICompatibleResponder."""

    def __init__(self, reply_text: str = "明白，那打扰您了。") -> None:
        self.reply_text = reply_text
        self.call_count = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.captured_messages: list[list[dict[str, str]]] = []

    async def reply(self, core, directive, snapshot):
        self.call_count += 1
        req = build_turn_context(core, directive, snapshot)
        self.captured_messages.append(list(req.messages))
        emit_text_turn_context(core, req.messages)
        return self.reply_text, None


class _StubBrainNoContext:
    """Stub brain that never calls build_turn_context."""

    def __init__(self, reply_text: str = "好的，了解。") -> None:
        self.reply_text = reply_text
        self.call_count = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0

    async def reply(self, core, directive, snapshot):
        self.call_count += 1
        return self.reply_text, None


class DispositionMappingTests(unittest.TestCase):
    def test_disposition_to_hangup_reason_mapping(self) -> None:
        self.assertEqual(disposition_to_hangup_reason("E_hostile"), HangupReason.SUPPLIER_REJECTED)
        self.assertEqual(disposition_to_hangup_reason("F_wrong_number"), HangupReason.WRONG_NUMBER)
        self.assertEqual(disposition_to_hangup_reason("F_assistant"), HangupReason.VOICEMAIL)
        self.assertEqual(disposition_to_hangup_reason(None), HangupReason.TECHNICAL_ERROR)
        self.assertEqual(disposition_to_hangup_reason("unknown_code"), HangupReason.TECHNICAL_ERROR)


class Slot4AttentionTests(unittest.TestCase):
    def test_soft_business_rejection_injects_slot4_attention_and_clears_next_turn(self) -> None:
        core = _make_core()
        trace_events: list[tuple[str, dict]] = []
        core.trace_hook = lambda kind, payload: trace_events.append((kind, payload))
        brain = _CapturingBrain("不好意思打扰了，您这边完全不做工作站租赁对吧？")
        policy = TurnPolicyEngine(supplier_short="智租", call_state=core.call_state)
        policy.mark_opening_delivered()

        # Turn 1: soft business rejection -> LLM called with Slot 4 attention, no forced hangup
        outcome1 = asyncio.run(
            run_turn(
                core,
                brain,
                policy=policy,
                user_text="我们只做整机销售，不做租赁业务的",
                mode="concurrent",
                extract=False,
            )
        )
        self.assertEqual(outcome1.action, "llm")
        self.assertFalse(outcome1.should_hangup)
        self.assertEqual(brain.call_count, 1)

        turn1_sys = [m["content"] for m in brain.captured_messages[0] if m["role"] == "system"]
        self.assertIn(BIZ_REJECT_ATTENTION_TEXT, turn1_sys)

        ctx_snaps = [p for k, p in trace_events if k == TURN_CONTEXT_SNAPSHOT]
        self.assertEqual(len(ctx_snaps), 1)
        self.assertEqual(ctx_snaps[0]["chat_ctx"]["attention"], BIZ_REJECT_ATTENTION_TEXT)
        self.assertTrue(ctx_snaps[0]["slots"]["attention_fired"])
        self.assertIsNone(core.call_state.pending_attention)

        # Turn 2: normal follow-up -> Slot 4 attention already consumed and cleared
        outcome2 = asyncio.run(
            run_turn(
                core,
                brain,
                policy=policy,
                user_text="如果以后有采购需求倒是可以找我们",
                mode="concurrent",
                extract=False,
            )
        )
        self.assertEqual(outcome2.action, "llm")
        self.assertEqual(brain.call_count, 2)

        turn2_sys = [m["content"] for m in brain.captured_messages[1] if m["role"] == "system"]
        self.assertFalse(any("【本轮注意】" in s for s in turn2_sys))

        ctx_snaps = [p for k, p in trace_events if k == TURN_CONTEXT_SNAPSHOT]
        self.assertEqual(len(ctx_snaps), 2)
        self.assertIsNone(ctx_snaps[1]["chat_ctx"]["attention"])
        self.assertFalse(ctx_snaps[1]["slots"]["attention_fired"])

    def test_livekit_assemble_turn_context_consumes_slot4_attention_once(self) -> None:
        core = _make_core()
        policy = TurnPolicyEngine(supplier_short="智租", call_state=core.call_state)
        policy.mark_opening_delivered()

        # begin_turn writes pending_attention for biz_reject_soft_guide
        outcome = begin_turn(
            core,
            policy=policy,
            user_text="我们只做整机销售，不做租赁业务的",
            prepare_context=False,
        )
        self.assertEqual(outcome.action, "llm")
        self.assertEqual(core.call_state.pending_attention, BIZ_REJECT_ATTENTION_TEXT)

        # LiveKit default consume_attention=True consumes it once
        assembled = assemble_turn_context(core, policy=policy)
        self.assertTrue(assembled.attention_fired)
        self.assertIn(BIZ_REJECT_ATTENTION_TEXT, assembled.line_events)
        self.assertTrue(assembled.to_slots_trace()["attention_fired"])
        self.assertIsNone(core.call_state.pending_attention)

        openai_sys = [m["content"] for m in assembled.to_openai_messages() if m["role"] == "system"]
        self.assertIn(BIZ_REJECT_ATTENTION_TEXT, openai_sys)

        fake_ctx = _FakeChatCtx()
        assembled.apply_to_livekit_chat_ctx(fake_ctx)
        ctx_texts = [item.text_content for item in fake_ctx.items if item.role == "system"]
        self.assertIn(BIZ_REJECT_ATTENTION_TEXT, ctx_texts)

        summary = summarize_chat_context(
            [(item.role, item.text_content, False, None) for item in fake_ctx.items]
        )
        self.assertEqual(summary["attention"], BIZ_REJECT_ATTENTION_TEXT)

        # Next assemble_turn_context has zero stale attention (and strips prior 【本轮注意】 from persistent LiveKit chat_ctx)
        assembled2 = assemble_turn_context(core, policy=policy)
        self.assertFalse(assembled2.attention_fired)
        self.assertNotIn(BIZ_REJECT_ATTENTION_TEXT, assembled2.line_events)
        self.assertFalse(assembled2.to_slots_trace()["attention_fired"])

        assembled2.apply_to_livekit_chat_ctx(fake_ctx)
        ctx_texts2 = [item.text_content for item in fake_ctx.items if item.role == "system"]
        self.assertFalse(any(t.startswith("【本轮注意】") for t in ctx_texts2))
        summary2 = summarize_chat_context(
            [(item.role, item.text_content, False, None) for item in fake_ctx.items]
        )
        self.assertIsNone(summary2["attention"])

    def test_stub_brain_not_calling_build_turn_context_still_clears_pending_attention(self) -> None:
        core = _make_core()
        brain = _StubBrainNoContext()
        policy = TurnPolicyEngine(supplier_short="智租", call_state=core.call_state)
        policy.mark_opening_delivered()

        asyncio.run(
            run_turn(
                core,
                brain,
                policy=policy,
                user_text="我们只做整机销售，不做租赁业务的",
                mode="concurrent",
                extract=False,
            )
        )
        self.assertEqual(brain.call_count, 1)
        self.assertIsNone(core.call_state.pending_attention)

        assembled_next = assemble_turn_context(core, policy=policy, consume_attention=False)
        self.assertFalse(assembled_next.attention_fired)

    def test_b2b_partial_rejection_flows_to_llm_without_slot4_attention(self) -> None:
        core = _make_core()
        trace_events: list[tuple[str, dict]] = []
        core.trace_hook = lambda kind, payload: trace_events.append((kind, payload))
        brain = _CapturingBrain("4090 月租大概多少？")
        policy = TurnPolicyEngine(supplier_short="智租", call_state=core.call_state)
        policy.mark_opening_delivered()

        outcome = asyncio.run(
            run_turn(
                core,
                brain,
                policy=policy,
                user_text="我们不做 4070，只做 4090，有两台现货",
                mode="concurrent",
                extract=False,
            )
        )
        self.assertEqual(outcome.action, "llm")
        self.assertFalse(outcome.should_hangup)
        self.assertEqual(brain.call_count, 1)

        turn_sys = [m["content"] for m in brain.captured_messages[0] if m["role"] == "system"]
        self.assertFalse(any("【本轮注意】" in s for s in turn_sys))

        ctx_snaps = [p for k, p in trace_events if k == TURN_CONTEXT_SNAPSHOT]
        self.assertEqual(len(ctx_snaps), 1)
        self.assertFalse(ctx_snaps[0]["slots"]["attention_fired"])
        self.assertIsNone(ctx_snaps[0]["chat_ctx"]["attention"])


class GradedTurnDispositionRoutingTests(unittest.TestCase):
    def test_hostile_utterance_triggers_immediate_hangup_zero_llm(self) -> None:
        # 1) Direct run_turn
        core = _make_core()
        trace_events: list[tuple[str, dict]] = []
        core.trace_hook = lambda kind, payload: trace_events.append((kind, payload))
        brain = _CapturingBrain()
        policy = TurnPolicyEngine(supplier_short="智租", call_state=core.call_state)
        policy.mark_opening_delivered()

        outcome = asyncio.run(
            run_turn(
                core,
                brain,
                policy=policy,
                user_text="神经病啊天天打骚扰电话，滚",
                mode="concurrent",
                extract=False,
            )
        )
        self.assertEqual(outcome.action, "hangup")
        self.assertEqual(brain.call_count, 0)
        self.assertEqual(outcome.reply, "")
        self.assertTrue(outcome.should_hangup)
        self.assertEqual(core.ledger.hangup_reason, HangupReason.SUPPLIER_REJECTED)
        self.assertEqual(core.call_state.last_disposition, "E_hostile")
        self.assertTrue(any(k == TURN_CONTEXT_SNAPSHOT for k, _ in trace_events))

        # 2) Through advance_turn
        core2 = _make_core()
        brain2 = _CapturingBrain()
        result = asyncio.run(
            advance_turn(
                core2,
                supplier_text="神经病啊天天打骚扰电话，滚",
                remaining_seconds=300.0,
                build_responder=lambda: brain2,
            )
        )
        self.assertEqual(brain2.call_count, 0)
        self.assertEqual(result["agent_reply"], "")
        self.assertEqual(result["hangup_reason"], "supplier_rejected")
        self.assertTrue(result["can_finish"])
        self.assertEqual(result["usage"]["llm_calls"], 0)
        self.assertEqual(core2.call_state.last_disposition, "E_hostile")

    def test_explicit_wrong_number_triggers_apology_canned_hangup_zero_llm(self) -> None:
        # 1) Direct run_turn
        core = _make_core()
        brain = _CapturingBrain()
        policy = TurnPolicyEngine(supplier_short="智租", call_state=core.call_state)
        policy.mark_opening_delivered()

        outcome = asyncio.run(
            run_turn(
                core,
                brain,
                policy=policy,
                user_text="你打错了，不是这家公司",
                mode="concurrent",
                extract=False,
            )
        )
        self.assertEqual(outcome.action, "canned")
        self.assertEqual(brain.call_count, 0)
        self.assertEqual(outcome.reply, WRONG_NUMBER_APOLOGY_REPLY)
        self.assertTrue(outcome.should_hangup)
        self.assertEqual(core.ledger.hangup_reason, HangupReason.WRONG_NUMBER)
        self.assertEqual(core.call_state.last_disposition, "F_wrong_number")
        self.assertTrue(core.call_state.canned_played_this_turn)

        # 2) Through advance_turn
        core2 = _make_core()
        brain2 = _CapturingBrain()
        result = asyncio.run(
            advance_turn(
                core2,
                supplier_text="你打错了，不是这家公司",
                remaining_seconds=300.0,
                build_responder=lambda: brain2,
            )
        )
        self.assertEqual(brain2.call_count, 0)
        self.assertEqual(result["agent_reply"], WRONG_NUMBER_APOLOGY_REPLY)
        self.assertEqual(result["hangup_reason"], "wrong_number")
        self.assertTrue(result["can_finish"])
        self.assertEqual(result["usage"]["llm_calls"], 0)
        self.assertEqual(core2.call_state.last_disposition, "F_wrong_number")
        self.assertTrue(core2.call_state.canned_played_this_turn)

    def test_skill_overrides_on_prompt_config_disables_wrong_number_in_advance_turn(self) -> None:
        task = _make_task()
        task.prompt_config.skill_overrides = {"wrong_number_hangup": {"enabled": False}}
        core = _make_core(task=task)
        brain = _CapturingBrain("不好意思，我核对一下号码。")

        result = asyncio.run(
            advance_turn(
                core,
                supplier_text="你打错了，不是这家公司",
                remaining_seconds=300.0,
                build_responder=lambda: brain,
            )
        )
        self.assertEqual(brain.call_count, 1)
        self.assertEqual(result["agent_reply"], "不好意思，我核对一下号码。")


if __name__ == "__main__":
    unittest.main()
