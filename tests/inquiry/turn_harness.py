"""buyer-talk 5.1：真机入口与文字入口共用的等价测试替身与剧本驱动器。

从 test_silence_watchdog_glue.py 的接线替身抽出：RecordingJournal / FakeSession /
ScriptedWatchdog / make_call / run_reply。剧本步骤四种（plan「等价测试的剧本」）：

    ("supplier", 文本)     对方说一句话（可加 mark_interrupted=True 标注主脑上一句被打断）
    ("silence", 动作序列)   双方静默——真机入口跑按次给定的看门狗动作；文字入口今天没有此路
    ("time_low",)          时钟走到快到时限
    ("operator_end",)      业务方要求结束

两个驱动器逐轮记录同一组字段（plan 的「每一轮比四样」）：
    decision  动作/原因/连喂与被打断计数
    brain     主脑这一轮最后收到的 system 消息（逐字、按序）
    reply     说出口的话（流式拼接后的整句）
    tail      机器人腔命中 / 复读触发 / 挂断原因
    ledger    账本状态摘要（goals 的 status/value）
零网络、零模型调用：主脑是按剧本回话的替身，会话/心跳是记录型替身。
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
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
    ConsultationAssistant,
    VoiceController,
)
from services.agent.silence_watchdog import SilenceWatchdog  # noqa: E402
from services.ledger.phone_agent import HeuristicRuleExtractor, PhoneSessionCore  # noqa: E402
from services.task.main_agent import compile_call_tasks, load_profile  # noqa: E402


@contextmanager
def switches(*, brain_led: bool = True, engine: str | None = None):
    """回合开关给明确值：旧三开关（今天的行为）+ 总开关（第 5 步引入后生效）。"""
    values = {
        "VOICE_BRAIN_LED": "1" if brain_led else "0",
        "VOICE_BRAIN_LED_AUDIO": "1",
        "VOICE_AUDIO_WATCHDOG": "1",
        "INQUIRY_DECOUPLED_CHAT": "1",
    }
    if engine is not None:
        values["VOICE_TURN_ENGINE"] = engine
    with patch.dict(os.environ, values):
        yield


class RecordingJournal:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []
        self.phone_remaining = None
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
    def __init__(self) -> None:
        self.said: list[str] = []
        self.replies: list[dict] = []

    def say(self, text, allow_interruptions=True, **_kwargs):  # noqa: ANN001
        self.said.append(text)
        return SimpleNamespace()

    def generate_reply(self, **kwargs):
        self.replies.append(kwargs)

    def shutdown(self, **_kwargs):
        return None


class ScriptedWatchdog(SilenceWatchdog):
    """真看门狗，只把「何时吐哪个动作」换成按次给定；用完时通知。"""

    def __init__(self, actions, *, on_done) -> None:  # noqa: ANN001
        super().__init__()
        self._actions = list(actions)
        self._on_done = on_done

    def poll(self, now=None):  # noqa: ANN001
        if not self._actions:
            self._on_done()
            return None
        return self._actions.pop(0)


def dual_task():
    return compile_call_tasks(load_profile("workstation_rental_dual"))[0]


def make_call(*, actions=(), mark_opening_delivered=True):  # noqa: ANN001
    """一通真机电话：真控制器 + 真主脑入口 + 真账本；对方喊过一声、开场默认已说。"""
    journal = RecordingJournal()
    session = FakeSession()

    async def delete_room(_request) -> None:
        return None

    ctx = SimpleNamespace(
        api=SimpleNamespace(room=SimpleNamespace(delete_room=delete_room)),
        room=SimpleNamespace(name="room"),
    )
    with switches():
        controller = VoiceController(ctx, session, journal)
    controller.silence_watchdog = ScriptedWatchdog(
        list(actions), on_done=lambda: setattr(journal, "watchdog_done", True),
    )
    task = dual_task()
    core = PhoneSessionCore(task, extractor=HeuristicRuleExtractor())
    core.apply_instant_turn("喂？")
    core.note_agent_turn("您好，想跟您咨询下工作站租赁的事。")
    controller.orchestrator = SimpleNamespace(core=core)
    with switches():
        assistant = ConsultationAssistant(controller)
    assistant.orchestrator = controller.orchestrator
    if mark_opening_delivered:
        assistant.turn_policy.mark_opening_delivered()
    controller.assistant = assistant
    return SimpleNamespace(
        controller=controller, journal=journal, session=session,
        core=core, assistant=assistant, chat_ctx=None,
    )


def base_chat_ctx(call) -> ChatContext:  # noqa: ANN001
    """按账本轨迹建主脑历史：system 指令 + 双方逐轮。"""
    ctx = ChatContext.empty()
    ctx.add_message(role="system", content="主脑提示词")
    ctx.add_message(role="user", content="喂？")
    for role, text in call.core.turns:
        ctx.add_message(role="user" if role == "user" else "assistant", content=text)
    return ctx


def run_reply(call, chat_ctx: ChatContext, reply: str):  # noqa: ANN001
    """跑一轮真机主脑入口：主脑换成按剧本回话的替身，记录它看到的 system 消息。"""
    seen: list[str] = []

    async def fake_llm_node(agent, chat_ctx, tools, model_settings):  # noqa: ANN001
        seen.extend(item.text_content for item in chat_ctx.items if item.role == "system")
        yield reply

    async def collect():
        chunks = []
        async for chunk in call.assistant.llm_node(chat_ctx, [], {}):
            chunks.append(chunk if isinstance(chunk, str) else "")
        return "".join(chunks)

    import services.conversation.de_robotize as _dr

    class _FreshTracker:
        def record_turn(self, *_a, **_k) -> None:
            return None

    with switches(engine=ENGINE.get("v")), patch("livekit.agents.Agent.default", SimpleNamespace(llm_node=fake_llm_node)), \
            patch.object(_dr, "PhraseFrequencyTracker", _FreshTracker):
        text = asyncio.run(collect())
    return text, seen


def run_watch_actions(call) -> None:  # noqa: ANN001
    """跑 watch() 直到看门狗动作清单用完（不真等时间、不关房）。"""
    real_sleep = asyncio.sleep

    async def short_sleep(_seconds):
        await real_sleep(0.001)

    async def run():
        with switches(engine=ENGINE.get("v")), patch("asyncio.sleep", new=short_sleep):
            others = [asyncio.create_task(call.controller.watch())]
            try:
                for _ in range(2000):
                    if call.journal.watchdog_done:
                        return
                    await real_sleep(0.005)
                raise AssertionError("看门狗没有把动作用完")
            finally:
                for task in others:
                    task.cancel()
                await asyncio.gather(*others, return_exceptions=True)

    asyncio.run(run())


def ledger_digest(core) -> list[dict]:  # noqa: ANN001
    """账本状态摘要（每轮比对用）：goals 的 offer/field/status/value。"""
    rows = []
    for key, goal in sorted(core.ledger.goals.items()):
        rows.append({
            "k": ":".join(key) if isinstance(key, tuple) else str(key),
            "s": goal.status.value,
            "v": goal.value,
        })
    return rows


def policy_snapshot(assistant) -> dict:  # noqa: ANN001
    policy = assistant.turn_policy
    return {
        "hello_streak": getattr(policy, "hello_streak", 0),
        "interruption_streak": getattr(policy, "interruption_streak", 0),
        "opening_delivered": getattr(policy, "opening_delivered", True),
    }


def events_digest(journal, since: int) -> list[dict]:  # noqa: ANN001
    out = []
    volatile = {"turn_id", "at", "elapsed_ms"}
    for kind, payload in journal.events[since:]:
        if kind in ("turn_policy_decision", "turn_skipped", "postprocess_repeat_guard",
                    "postprocess_repeat_detected", "postprocess_de_robotize",
                    "postprocess_interrupt_mark"):
            out.append({"kind": kind, **{k: v for k, v in payload.items() if k not in volatile}})
    return out


ENGINE: dict = {"v": "unified"}

class RealRunner:
    """真机入口的剧本驱动器：逐轮喂 ChatContext，记录 plan 里的「四样」。

    engine="unified"（默认）走新入口；"legacy" 走改名保留的旧整段（5.8 回归）。"""

    def __init__(self, scenario_name: str, *, engine: str = "unified") -> None:
        self.name = scenario_name
        self.engine = engine
        ENGINE["v"] = engine
        self.call = make_call()
        self.records: list[dict] = []
        self.reply_script: list[str] = []
        self._reply_idx = 0

    def script_reply(self, reply: str) -> None:
        self.reply_script.append(reply)

    def _next_reply(self) -> str:
        reply = self.reply_script[min(self._reply_idx, len(self.reply_script) - 1)]
        self._reply_idx += 1
        return reply

    def run(self, steps: list[tuple]) -> list[dict]:
        for step in steps:
            kind = step[0]
            if kind == "supplier":
                _, text = step[0], step[1]
                mark_interrupted = len(step) > 2 and step[2].get("mark_interrupted")
                if self.call.chat_ctx is None:
                    self.call.chat_ctx = base_chat_ctx(self.call)
                ctx = self.call.chat_ctx.copy()
                ctx.add_message(role="user", content=text)
                if mark_interrupted:
                    for item in reversed(ctx.items):
                        if getattr(item, "role", None) == "assistant":
                            item.interrupted = True
                            break
                since = len(self.call.journal.events)
                reply, brain_seen = run_reply(self.call, ctx, self._next_reply())
                skipped = any(
                    e["kind"] == "turn_skipped" for e in events_digest(self.call.journal, since)
                )
                record = {
                    "step": "supplier",
                    "user": text,
                    "decision": events_digest(self.call.journal, since),
                    "brain_system": brain_seen,
                    "reply": reply,
                    "skipped": skipped,
                    "policy": policy_snapshot(self.call.assistant),
                    "repeat_guard_next": bool(
                        getattr(self.call.assistant, "_repeat_guard", None)
                        or getattr(self.call.core.call_state, "repeat_guard", None)
                    ),
                    "ledger": ledger_digest(self.call.core),
                }
                self.records.append(record)
                # 真机：LiveKit 在播放后把回复合写进历史（含打断标记语义）。
                self.call.chat_ctx.add_message(role="assistant", content=reply)
                self.call.core.note_agent_turn(reply)
            elif kind == "silence":
                actions = step[1]
                self.call.silence_watchdog = ScriptedWatchdog(
                    list(actions), on_done=lambda: setattr(self.call.journal, "watchdog_done", True),
                )
                since = len(self.call.journal.events)
                run_watch_actions(self.call)
                self.records.append({
                    "step": "silence",
                    "said": list(self.call.session.said),
                    "decision": events_digest(self.call.journal, since),
                    "ledger": ledger_digest(self.call.core),
                })
            elif kind == "time_low":
                # 时钟走到快到时限：把心跳剩余秒数压进收尾余量以内，下一轮生效。
                self.call.journal.phone_remaining = 20.0
            elif kind == "operator_end":
                self.call.controller.ending_requested = True
                self.call.controller.end_deadline = time.monotonic() + 30.0
            else:
                raise ValueError(f"未知剧本步骤：{kind}")
        return self.records


class TextRunner:
    """文字入口（drive_turn）的剧本驱动器：同一组剧本、同一组记录字段。"""

    def __init__(self, scenario_name: str) -> None:
        self.name = scenario_name
        task = dual_task()
        self.task = task
        self.state = None
        self.records: list[dict] = []
        self.reply_script: list[str] = []
        self._reply_idx = 0

    def script_reply(self, reply: str) -> None:
        self.reply_script.append(reply)

    def _make_responder(self):
        runner = self

        class ScriptedTextResponder:
            """按剧本回话的替身主脑（与真机入口的 fake_llm_node 同一份台本）。"""

            def __init__(self, *args, **kwargs) -> None:  # noqa: ANN002/ANN003
                self.call_count = 0
                self.prompt_tokens = 0
                self.completion_tokens = 0

            async def reply(self, core, directive, snapshot):  # noqa: ANN001
                from services.conversation.context import build_turn_context
                from services.task.schemas import HangupReason

                request = build_turn_context(core, directive, snapshot)
                runner.brain_system = [
                    m.get("content", "") for m in request.messages if m.get("role") == "system"
                ]
                reply = runner.reply_script[min(runner._reply_idx, len(runner.reply_script) - 1)]
                runner._reply_idx += 1
                return reply, None

        return ScriptedTextResponder

    def run(self, steps: list[tuple]) -> list[dict]:
        from services.conversation import live_session as ls

        async def run_all():
            with switches():
                state = await ls.start_live_session(self.task, mode="offline")
            st = ls.LiveSessionState.model_validate(state["state"])
            for step in steps:
                kind = step[0]
                if kind == "supplier":
                    _, text = step[0], step[1]
                    runner = self

                    class ScriptedResponder:
                        call_count = 0
                        prompt_tokens = 0
                        completion_tokens = 0

                        async def reply(self, core, directive, snapshot):  # noqa: ANN001
                            from services.conversation.context import build_turn_context

                            request = build_turn_context(core, directive, snapshot)
                            runner.brain_system = [
                                m.get("content", "") for m in request.messages if m.get("role") == "system"
                            ]
                            reply = runner.reply_script[min(runner._reply_idx, len(runner.reply_script) - 1)]
                            runner._reply_idx += 1
                            return reply, None

                    with patch.object(ls, "OpenAICompatibleResponder", ScriptedResponder), \
                            patch.object(ls, "_build_responder", lambda state: ScriptedResponder()):
                        with switches():
                            out = await ls.drive_turn(st, text)
                    st = ls.LiveSessionState.model_validate(out["state"])
                    brain_seen = getattr(self, "brain_system", [])
                    self.brain_system = []
                    self.records.append({
                        "step": "supplier",
                        "user": text,
                        "decision": [],
                        "reply": out.get("agent_reply", ""),
                        "brain_system": brain_seen,
                        "ledger": [
                            {"k": k,
                             "s": g["status"].value if hasattr(g["status"], "value") else g["status"],
                             "v": g.get("value")}
                            for k, g in sorted(out["state"].get("ledger", {}).get("goals", {}).items())
                        ],
                        "skipped": bool(out.get("skipped_turn")),
                        "hangup": out.get("hangup_reason"),
                    })
                elif kind == "silence":
                    # 今天文字入口没有看门狗路径（M1.3 第 5 处分叉）——记录占位。
                    self.records.append({"step": "silence", "said": [], "decision": [],
                                         "ledger": self.records[-1]["ledger"] if self.records else []})
                elif kind == "time_low":
                    st.started_at = time.time() - (self.task.guardrails.max_duration_seconds - 20)
                elif kind == "operator_end":
                    pass  # 文字入口今天没有业务方结束通路（M1.3 分叉）
                else:
                    raise ValueError(f"未知剧本步骤：{kind}")
            return self.records

        return asyncio.run(run_all())


def write_golden(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                    encoding="utf-8")


def read_golden(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
