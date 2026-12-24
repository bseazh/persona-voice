"""CCGPT 3.0 P0 离线模拟通话端到端回归测试（零模型调用，覆盖全部 4 类 P0 场景）。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.conversation.call_loop import (
    END_LEDGER_MUST_END,
    END_OPENING_ASSISTANT,
    END_SUPPLIER_HANGUP,
)
from services.conversation.context import build_turn_context
from services.conversation.rules import TurnPolicyEngine
from services.conversation.simulated_call import (
    ScriptedSupplier,
    check_whitebox_hard_rules,
    load_default_task,
    load_script,
    load_script_config,
    run_simulated_call,
)
from services.ledger.phone_agent import HeuristicRuleExtractor, PhoneSessionCore
from services.task.schemas import HangupReason

SIM_ENV = {"INQUIRY_DECOUPLED_CHAT": "1", "VOICE_BRAIN_LED": "1"}


class CapturingStubBrain:
    """零网络替身主脑：记录每轮收到的完整上下文（含 Slot 4 注意力）并按脚本回复。"""

    model = "stub-brain"

    def __init__(self, replies: list[str] | None = None) -> None:
        self.replies = list(replies or [])
        self.calls = 0
        self.captured_system_messages: list[list[str]] = []

    async def reply(self, core, directive, snapshot):
        self.calls += 1
        req = build_turn_context(core, directive=directive, context_snapshot=snapshot)
        sys_msgs = [m["content"] for m in req.messages if m.get("role") == "system"]
        self.captured_system_messages.append(sys_msgs)
        if self.replies:
            return self.replies.pop(0), None
        return "明白，那4090的半年租和含税专票怎么算？", None


class TestCCGPTSimScenarios(unittest.IsolatedAsyncioTestCase):
    async def test_p0_1_opening_assistant_intercept_zero_llm_turns(self) -> None:
        task = load_default_task()
        core = PhoneSessionCore(task, extractor=HeuristicRuleExtractor())
        brain = CapturingStubBrain(["不应该被调用"])
        supplier = ScriptedSupplier(
            [],
            opening_asr="您好，机主正在忙，小助理为您代接，请问有什么事？",
        )
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, SIM_ENV):
            call = await run_simulated_call(
                persona_id="terse",
                stock_id="in",
                seq=1,
                out_dir=Path(tmp),
                task=task,
                core=core,
                brain=brain,
                supplier=supplier,
                do_judge=False,
                ledger_model=None,
            )
            trace = json.loads(Path(call["trace_path"]).read_text(encoding="utf-8"))

        self.assertEqual(call["end_reason"], END_OPENING_ASSISTANT)
        self.assertEqual(call["turn_count"], 0)
        self.assertEqual(brain.calls, 0)
        self.assertEqual(core.call_state.last_disposition, "F_assistant")
        self.assertEqual(core.ledger.hangup_reason, HangupReason.VOICEMAIL)
        self.assertEqual(call["whitebox_violations"], [])

        ctx_events = [
            ev for ev in trace["events"] if str(ev.get("kind", "")).endswith("turn_context_snapshot")
        ]
        self.assertEqual(len(ctx_events), 1)
        payload = ctx_events[0]["payload"]
        self.assertEqual(payload["policy_action"], "hangup")
        self.assertEqual(payload["policy_reason"], "opening_assistant_F_assistant")
        self.assertIn("小助理", payload["user_text"])

    async def test_p0_1_human_greeting_during_opening_does_not_false_hangup(self) -> None:
        task = load_default_task()
        core = PhoneSessionCore(task, extractor=HeuristicRuleExtractor())
        brain = CapturingStubBrain(["您好，想问下4090工作站现在有现货吗？"])
        supplier = ScriptedSupplier(
            ["有现货的，你们要几台？"],
            opening_asr="喂，你好，哪位？",
        )
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, SIM_ENV):
            call = await run_simulated_call(
                persona_id="terse",
                stock_id="in",
                seq=1,
                out_dir=Path(tmp),
                task=task,
                core=core,
                brain=brain,
                supplier=supplier,
                do_judge=False,
                ledger_model=None,
            )

        self.assertEqual(call["end_reason"], END_SUPPLIER_HANGUP)
        self.assertEqual(call["turn_count"], 1)
        self.assertEqual(brain.calls, 1)
        self.assertIsNone(core.call_state.last_disposition)
        self.assertEqual(call["whitebox_violations"], [])

    async def test_p0_2_backchannel_and_b2b_partial_rejection_not_killed(self) -> None:
        policy = TurnPolicyEngine()
        self.assertTrue(policy.evaluate_barge_in("嗯嗯").block_interruption)
        self.assertTrue(policy.evaluate_barge_in("好的").block_interruption)
        self.assertFalse(policy.evaluate_barge_in("没有").block_interruption)

        task = load_default_task()
        core = PhoneSessionCore(task, extractor=HeuristicRuleExtractor())
        brain = CapturingStubBrain(
            [
                "4090有现货挺好的，半年租大概怎么算？含税专票吗？",
                "明白，那方便加个微信发下配置单吗？",
                "好嘞，那我让同事加您微信，先不打扰您了，再见。",
            ]
        )
        supplier = ScriptedSupplier(
            [
                "嗯嗯。",
                "我们不做 4070，只做 4090，现在深圳有现货，月租两千三。",
                "好的，半年租两千一，含税专票。",
                "可以加微信，就这个手机号。",
            ]
        )
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, SIM_ENV):
            call = await run_simulated_call(
                persona_id="terse",
                stock_id="mixed",
                seq=2,
                out_dir=Path(tmp),
                task=task,
                core=core,
                brain=brain,
                supplier=supplier,
                do_judge=False,
                ledger_model=None,
            )

        self.assertGreaterEqual(call["turn_count"], 4)
        self.assertTrue(call["turns"][0]["skipped"])
        self.assertFalse(call["turns"][1]["skipped"])
        self.assertTrue(bool(call["turns"][1]["agent_reply"]))
        self.assertIsNone(core.call_state.last_disposition)
        self.assertEqual(brain.calls, 3)
        # B2B 部分拒绝不得注入 Slot 4 软拒绝注意
        first_llm_sys = brain.captured_system_messages[0]
        self.assertFalse(any(msg.startswith("【本轮注意】") for msg in first_llm_sys))
        self.assertEqual(call["whitebox_violations"], [])

    async def test_p0_3_hostile_utterance_0ms_silent_hangup(self) -> None:
        task = load_default_task()
        core = PhoneSessionCore(task, extractor=HeuristicRuleExtractor())
        brain = CapturingStubBrain(["不应该被调用"])
        supplier = ScriptedSupplier(
            ["你们有病吧天天打骚扰电话，再打我投诉报警了，滚！"]
        )
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, SIM_ENV):
            call = await run_simulated_call(
                persona_id="a1",
                stock_id="in",
                seq=3,
                out_dir=Path(tmp),
                task=task,
                core=core,
                brain=brain,
                supplier=supplier,
                do_judge=False,
                ledger_model=None,
            )

        self.assertEqual(call["end_reason"], END_LEDGER_MUST_END)
        self.assertEqual(brain.calls, 0)
        self.assertEqual(core.call_state.last_disposition, "E_hostile")
        self.assertEqual(core.ledger.hangup_reason, HangupReason.SUPPLIER_REJECTED)
        self.assertEqual(call["whitebox_violations"], [])

    async def test_p0_4_full_business_rejection_slot4_attention_soft_guidance(self) -> None:
        task = load_default_task()
        core = PhoneSessionCore(task, extractor=HeuristicRuleExtractor())
        brain = CapturingStubBrain(
            [
                "不好意思打扰了，您这边确认完全不做工作站租赁对吧？",
                "好的，打扰您了，祝您工作顺利，再见。",
            ]
        )
        supplier = ScriptedSupplier(
            [
                "我们只做办公电脑销售，完全不做工作站租赁业务",
                "是的，没别的事了。",
            ]
        )
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, SIM_ENV):
            call = await run_simulated_call(
                persona_id="terse",
                stock_id="out",
                seq=4,
                out_dir=Path(tmp),
                task=task,
                core=core,
                brain=brain,
                supplier=supplier,
                do_judge=False,
                ledger_model=None,
            )

        self.assertEqual(brain.calls, 2)
        self.assertIsNone(core.call_state.last_disposition)
        # 第 1 轮必须注入 Slot 4【本轮注意】软拒绝引导，且不 0ms 直挂
        turn1_sys = brain.captured_system_messages[0]
        self.assertTrue(any(msg.startswith("【本轮注意】") for msg in turn1_sys))
        # 第 2 轮已单次消费，不再残留
        turn2_sys = brain.captured_system_messages[1]
        self.assertFalse(any(msg.startswith("【本轮注意】") for msg in turn2_sys))
        self.assertEqual(call["whitebox_violations"], [])

    def test_whitebox_hard_rules_exempts_intentional_silent_hangup(self) -> None:
        hangup_events = [
            {
                "kind": "voice.turn_context_snapshot",
                "payload": {
                    "turn_seq": 1,
                    "user_text": "滚！再打报警了！",
                    "policy_action": "hangup",
                },
            },
            {
                "kind": "voice.turn_output_snapshot",
                "payload": {
                    "turn_seq": 1,
                    "tts_text": "",
                },
            },
        ]
        self.assertEqual(check_whitebox_hard_rules(hangup_events), [])

        accidental_empty_events = [
            {
                "kind": "voice.turn_context_snapshot",
                "payload": {
                    "turn_seq": 2,
                    "user_text": "4090有现货",
                    "policy_action": "llm",
                },
            },
            {
                "kind": "voice.turn_output_snapshot",
                "payload": {
                    "turn_seq": 2,
                    "tts_text": "",
                },
            },
        ]
        self.assertEqual(
            check_whitebox_hard_rules(accidental_empty_events),
            ["empty_tts_reply(seq=2)"],
        )

    def test_load_script_config_and_backward_compat_load_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "with_opening.json"
            p1.write_text(
                json.dumps(
                    {
                        "opening_asr": "您好，小助理为您代接",
                        "lines": ["  第一句  ", ""],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            cfg1 = load_script_config(p1)
            self.assertEqual(cfg1, {"lines": ["第一句"], "opening_asr": "您好，小助理为您代接"})
            self.assertEqual(load_script(p1), ["第一句"])

            p2 = Path(tmp) / "plain_list.json"
            p2.write_text(json.dumps(["你好", "再见"], ensure_ascii=False), encoding="utf-8")
            cfg2 = load_script_config(p2)
            self.assertEqual(cfg2, {"lines": ["你好", "再见"], "opening_asr": None})
            self.assertEqual(load_script(p2), ["你好", "再见"])


if __name__ == "__main__":
    unittest.main()
