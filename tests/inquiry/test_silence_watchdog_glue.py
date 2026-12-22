"""静音看门狗的接线测试（brain-led 第 2 步 / 2.4 修复）。

真看门狗什么时候吐哪个动作，由 test_silence_watchdog.py 钉住。这里钉的是接线：

1. VoiceController 到点真的出声。修复前循环里取轮次编号调的是 VoiceController 上
   不存在的方法，到点第一步就抛异常，整条循环退出，之后整通不再出声；
2. 一步出错了，后面到点照常；
3. 「代码请主脑开口」的那一轮（看门狗接话、问在吗、收尾；到时限收尾）不会再被
   当成对方又说了一遍上一句——上一句是「喂」不会被记成连着喂，是「嗯」不会被
   当成想事情而整轮不说。

全程走接口：真的 VoiceController.watch()、真的 ConsultationAssistant.llm_node、真的
LiveKit ChatContext；会话、主脑、心跳是记录型替身，看门狗只把「何时吐哪个动作」
换成按次给定。零网络、零模型调用。
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "services" / "agent"
for _path in (ROOT, AGENT_DIR):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from livekit.agents import ChatContext  # noqa: E402

from consultation_voice import (  # noqa: E402
    PROACTIVE_REPLY_INSTRUCTIONS,
    ConsultationAssistant,
    VoiceController,
    proactive_instruction,
    proactive_reply_reason,
)
from services.agent.silence_watchdog import SilenceWatchdog  # noqa: E402
from services.conversation.rules import HELLO_STEP1_REPLY, WATCHDOG_GIVEUP_CLOSE_S  # noqa: E402
from services.ledger.phone_agent import HeuristicRuleExtractor, PhoneSessionCore  # noqa: E402
from services.task.main_agent import compile_call_tasks, load_profile  # noqa: E402

CHECK_INSTRUCTION = proactive_instruction("watchdog_check")
AGENT_REPLY = "喂，还在吗？"


@contextmanager
def switches(*, brain_led: bool = True):
    """三个开关都给明确的值，不取决于跑测试的机器上设了什么。"""
    values = {
        "VOICE_BRAIN_LED": "1" if brain_led else "0",
        "VOICE_BRAIN_LED_AUDIO": "1",
        "VOICE_AUDIO_WATCHDOG": "1",
        "INQUIRY_DECOUPLED_CHAT": "1",
    }
    with patch.dict(os.environ, values):
        yield


class RecordingJournal:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []
        self.phone_remaining = None  # 心跳回给 watch() 的电话剩余秒数
        self.watchdog_done = False

    def emit(self, action, payload=None) -> None:  # noqa: ANN001
        self.events.append((action, payload or {}))

    def payloads(self, action: str) -> list[dict]:
        return [payload for kind, payload in self.events if kind == action]

    async def flush(self) -> None:
        return None

    async def request(self, action, payload=None):  # noqa: ANN001
        return {"closed": False, "ending": False, "phone_remaining_seconds": self.phone_remaining}


class FakeSession:
    """记录主脑被请着说了什么；可以指定第几次请主脑开口时失败（会话正在关）。"""

    def __init__(self, failing_replies=()) -> None:
        self.said: list[str] = []
        self.replies: list[dict] = []
        self._failing = set(failing_replies)
        self._reply_count = 0

    def say(self, text, allow_interruptions=True, **_kwargs):  # noqa: ANN001
        self.said.append(text)
        return SimpleNamespace()

    def generate_reply(self, **kwargs):
        self._reply_count += 1
        if self._reply_count in self._failing:
            raise RuntimeError("AgentSession is closing, cannot use generate_reply()")
        self.replies.append(kwargs)

    def shutdown(self, **_kwargs):
        return None


class ScriptedWatchdog(SilenceWatchdog):
    """真的看门狗，只把「何时吐哪个动作」换成按次给定；动作用完时通知测试。"""

    def __init__(self, actions, *, on_done) -> None:  # noqa: ANN001
        super().__init__()
        self._actions = list(actions)
        self._on_done = on_done

    def poll(self, now=None):  # noqa: ANN001
        if not self._actions:
            self._on_done()
            return None
        return self._actions.pop(0)


def make_call(*, actions=(), failing_replies=(), brain_led=True):  # noqa: ANN001
    """一通电话：真控制器 + 真主脑入口 + 真账本；对方喊过一声、开场已说。"""
    journal = RecordingJournal()
    session = FakeSession(failing_replies)

    async def delete_room(_request) -> None:
        return None

    ctx = SimpleNamespace(
        api=SimpleNamespace(room=SimpleNamespace(delete_room=delete_room)),
        room=SimpleNamespace(name="room"),
    )
    with switches(brain_led=brain_led):
        controller = VoiceController(ctx, session, journal)
    if brain_led:
        controller.silence_watchdog = ScriptedWatchdog(
            actions, on_done=lambda: setattr(journal, "watchdog_done", True),
        )
    # 设置（CallSettings）是接通时读一次的：core 必须和 controller 在同一段开关里构造。
    with switches(brain_led=brain_led):
        task = compile_call_tasks(load_profile("workstation_rental_dual"))[0]
        core = PhoneSessionCore(task, extractor=HeuristicRuleExtractor())
    core.apply_instant_turn("喂？")
    core.note_agent_turn("您好，想跟您咨询下工作站租赁的事。")
    controller.orchestrator = SimpleNamespace(core=core)
    with switches(brain_led=brain_led):
        assistant = ConsultationAssistant(controller)
    assistant.orchestrator = controller.orchestrator
    assistant.turn_policy.mark_opening_delivered()
    controller.assistant = assistant
    return SimpleNamespace(
        brain_led=brain_led, controller=controller, journal=journal,
        session=session, core=core, assistant=assistant,
    )


def run_watch(call) -> None:
    """让 watch() 跑到看门狗把动作用完为止。

    不真等时间，也不关房——真机上主脑接话发生在关房之前，后面的用例还要接着用它。
    """
    real_sleep = asyncio.sleep

    async def short_sleep(_seconds):
        await real_sleep(0.001)

    async def run():
        with switches(brain_led=call.brain_led), patch("asyncio.sleep", new=short_sleep):
            others = [asyncio.create_task(call.controller.watch())]
            try:
                for _ in range(2000):
                    if call.journal.watchdog_done:
                        return
                    await real_sleep(0.005)
                raise AssertionError("看门狗没有把动作用完：watch() 没有带着它跑")
            finally:
                for task in others:
                    task.cancel()
                await asyncio.gather(*others, return_exceptions=True)

    asyncio.run(run())


def history(last_user_text: str) -> ChatContext:
    """对方最后说的一句话之后，双方都没再出声。"""
    ctx = ChatContext.empty()
    ctx.add_message(role="system", content="主脑提示词")
    ctx.add_message(role="user", content="喂？")
    ctx.add_message(role="assistant", content="您好，想跟您咨询下工作站租赁的事。")
    ctx.add_message(role="user", content=last_user_text)
    return ctx


def delivered_reply(base: ChatContext, instructions: str) -> ChatContext:
    """LiveKit 替 generate_reply(instructions=...) 交给主脑入口的历史：拷贝一份，指令接在末尾。"""
    ctx = base.copy()
    ctx.add_message(role="system", content=[instructions])
    return ctx


def run_reply(call, chat_ctx: ChatContext, reply: str = AGENT_REPLY):  # noqa: ANN001
    """跑一轮主脑入口：主脑换成回一句话的替身，记下它这一轮看到的 system 消息。"""
    seen: list[str] = []

    async def fake_llm_node(agent, chat_ctx, tools, model_settings):  # noqa: ANN001
        seen.extend(item.text_content for item in chat_ctx.items if item.role == "system")
        yield reply

    async def collect() -> list[str]:
        return [chunk async for chunk in call.assistant.llm_node(chat_ctx, [], {})]

    with switches(brain_led=call.brain_led), \
            patch("livekit.agents.Agent.default", SimpleNamespace(llm_node=fake_llm_node)):
        chunks = asyncio.run(collect())
    return "".join(chunks), seen


def decisions(call) -> list[tuple[str, str]]:  # noqa: ANN001
    return [(item["action"], item["reason"]) for item in call.journal.payloads("turn_policy_decision")]


class WatchdogWiringTests(unittest.TestCase):
    """看门狗到点 → 真的会出声，而且出的是对的声音。"""

    def test_check_reaches_brain_instead_of_hello_ladder(self) -> None:
        """对方上一句是「喂」：修复前这一轮会被当成又喊了一次「喂」，回固定轻应。"""
        call = make_call(actions=["check"])
        run_watch(call)
        self.assertEqual(call.session.replies, [
            {"instructions": CHECK_INSTRUCTION, "allow_interruptions": True},
        ])
        self.assertTrue(call.controller.thinking_due)
        event = call.journal.payloads("silence_watchdog")[0]
        self.assertEqual(event["action"], "check")
        self.assertEqual(event["turn_id"], call.core.turn_id, "事件带上当前轮次编号")

        reply, seen = run_reply(call, delivered_reply(history("喂。"), CHECK_INSTRUCTION))
        self.assertEqual(reply, AGENT_REPLY, "交给主脑说，不回固定轻应")
        self.assertEqual(decisions(call), [("llm", "proactive_watchdog_check")])
        self.assertEqual(call.assistant.turn_policy.hello_streak, 0, "对方没有再喊，不能记成连着喂")
        self.assertTrue(
            any(text.startswith("【本轮准则】") and "还在吗" in text for text in seen),
            "主脑这一轮看到「对方久不出声」的准则",
        )
        self.assertFalse(call.controller.thinking_due, "准则只服务这一轮")

    def test_thinking_ack_is_not_swallowed(self) -> None:
        """对方上一句是「嗯」：修复前这一轮会被当成想事情，整轮不说。"""
        call = make_call(actions=["check"])
        run_watch(call)
        reply, _seen = run_reply(call, delivered_reply(history("嗯。"), CHECK_INSTRUCTION))
        self.assertEqual(reply, AGENT_REPLY)
        self.assertEqual(call.journal.payloads("turn_skipped"), [], "不能按上一句跳过这一轮")
        self.assertEqual(decisions(call), [("llm", "proactive_watchdog_check")])

    def test_resume_hands_the_unfinished_sentence_to_brain(self) -> None:
        call = make_call(actions=["resume"])
        run_watch(call)
        self.assertTrue(call.controller.silent_due)
        reply, seen = run_reply(call, delivered_reply(history("嗯。"), call.session.replies[0]["instructions"]))
        self.assertEqual(reply, AGENT_REPLY)
        self.assertEqual(decisions(call), [("llm", "proactive_watchdog_resume")])
        self.assertTrue(
            any(text.startswith("【本轮准则】") and "先应一声" in text for text in seen),
            "主脑这一轮看到「刚才双方都没出声」的准则",
        )

    def test_giveup_wraps_up_once(self) -> None:
        call = make_call(actions=["giveup"])
        run_watch(call)
        self.assertEqual(call.session.replies, [
            {"instructions": proactive_instruction("watchdog_giveup"), "allow_interruptions": False},
        ])
        self.assertTrue(call.controller.ending_requested)
        self.assertLess(call.controller.end_deadline - time.monotonic(), WATCHDOG_GIVEUP_CLOSE_S)
        self.assertGreater(call.controller.end_deadline - time.monotonic(), WATCHDOG_GIVEUP_CLOSE_S - 5)
        self.assertTrue(call.controller.silence_watchdog.wrapup_started, "收尾开始后看门狗不再出声")
        reply, _seen = run_reply(call, delivered_reply(history("嗯。"), call.session.replies[0]["instructions"]))
        self.assertEqual(reply, AGENT_REPLY)
        self.assertEqual(decisions(call), [("llm", "proactive_watchdog_giveup")])

    def test_filler_plays_a_sound_without_the_brain(self) -> None:
        call = make_call(actions=["filler"])
        run_watch(call)
        self.assertEqual(call.session.said, ["嗯。"])
        self.assertEqual(call.session.replies, [], "垫音不经过主脑")
        self.assertEqual(call.journal.payloads("silence_watchdog")[0]["action"], "filler")

    def test_failed_step_does_not_stop_the_watchdog(self) -> None:
        """第一次请主脑开口时失败（会话正在关）：记下来，下一次到点照常。"""
        call = make_call(actions=["check", "check"], failing_replies={1})
        with self.assertLogs("consultation_voice", level="WARNING") as logs:
            run_watch(call)
        self.assertIn("voice_watchdog_action_failed", " ".join(logs.output))
        self.assertEqual(
            [(item["action"], item.get("failed")) for item in call.journal.payloads("silence_watchdog")],
            [("check", None), ("check", True), ("check", None)],
        )
        self.assertEqual(len(call.session.replies), 1, "第二次照常请主脑开口")
        self.assertTrue(call.controller.thinking_due)

    def test_next_real_hello_is_answered_by_the_ladder(self) -> None:
        """主脑问完「还在吗」，对方真的又喊「喂」——这一轮照旧走回合策略。"""
        call = make_call(actions=["check"])
        run_watch(call)
        run_reply(call, delivered_reply(history("喂。"), CHECK_INSTRUCTION))

        next_turn = history("喂。")
        next_turn.add_message(role="assistant", content=AGENT_REPLY)
        next_turn.add_message(role="user", content="喂。")
        reply, _seen = run_reply(call, next_turn)
        self.assertEqual(reply, HELLO_STEP1_REPLY)
        self.assertEqual(call.assistant.turn_policy.hello_streak, 1)
        self.assertEqual(decisions(call)[-1], ("canned", "hello_ladder_1"))


class TimeLimitWrapupTests(unittest.TestCase):
    def test_time_limit_wrapup_is_not_swallowed_by_a_stale_ack(self) -> None:
        """快到时限请主脑收尾时，对方上一句恰好是「嗯」：修复前这一轮会被跳过，电话不说再见就到点挂断。"""
        call = make_call()
        call.journal.phone_remaining = 20  # 截止前 40 秒就该收尾
        run_watch(call)
        self.assertEqual(call.session.replies, [
            {"instructions": proactive_instruction("time_limit"), "allow_interruptions": False},
        ])
        self.assertTrue(call.controller.time_low_due)
        self.assertEqual(call.journal.payloads("wrapup_due")[0]["reason"], "phone_duration_limit")

        reply, seen = run_reply(call, delivered_reply(history("嗯。"), call.session.replies[0]["instructions"]))
        self.assertEqual(reply, AGENT_REPLY)
        self.assertEqual(call.journal.payloads("turn_skipped"), [])
        self.assertEqual(decisions(call), [("llm", "proactive_time_limit")])
        self.assertTrue(
            any(text.startswith("【本轮准则】") and "现在收尾" in text for text in seen),
            "主脑这一轮看到「快到时长上限」的准则",
        )


class ProactiveReplyReasonTests(unittest.TestCase):
    def test_normal_turn_is_not_proactive(self) -> None:
        self.assertIsNone(proactive_reply_reason(history("喂。")))
        self.assertIsNone(proactive_reply_reason(ChatContext.empty()))

    def test_every_instruction_is_recognized(self) -> None:
        for reason, _head, _tail in PROACTIVE_REPLY_INSTRUCTIONS:
            with self.subTest(reason=reason):
                ctx = delivered_reply(history("嗯。"), proactive_instruction(reason))
                # LiveKit 在指令之后还可能再接别的 system 消息，不影响认领。
                ctx.add_message(role="system", content="合成语音的附加说明")
                self.assertEqual(proactive_reply_reason(ctx), reason)

    def test_user_speaking_after_the_instruction_is_a_normal_turn(self) -> None:
        ctx = delivered_reply(history("喂。"), CHECK_INSTRUCTION)
        ctx.add_message(role="assistant", content=AGENT_REPLY)
        ctx.add_message(role="user", content="在的在的，你说。")
        self.assertIsNone(proactive_reply_reason(ctx))

    def test_other_instructions_are_not_claimed(self) -> None:
        legacy = "对方表示打错了或明确不匹配：只说一句「不好意思打扰您了，祝您工作顺利，再见」"
        self.assertIsNone(proactive_reply_reason(delivered_reply(history("你打错了"), legacy)))

    def test_unknown_reason_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            proactive_instruction("watchdog_nap")


class SwitchOffTests(unittest.TestCase):
    def test_switch_off_keeps_the_old_behavior(self) -> None:
        """开关关着：不启用看门狗，主脑入口照旧拿对方上一句走回合策略（原行为，不改）。"""
        call = make_call(brain_led=False)
        self.assertIsNone(call.controller.silence_watchdog)
        reply, _seen = run_reply(call, delivered_reply(history("嗯。"), CHECK_INSTRUCTION))
        self.assertEqual(reply, "", "开关关着照旧：上一句是「嗯」就整轮不说")
        self.assertTrue(call.journal.payloads("turn_skipped"))
        self.assertEqual(decisions(call), [("skip", "pure_backchannel_ack")])


if __name__ == "__main__":
    unittest.main()
