"""Phase 3 前置：结束路径的现有保证（FR-012 验收基础）。

Phase 3 要收敛结束路径，但这些保证在任何路径下都必须成立，先钉住：

1. 挂断是幂等的：`force_close_after_farewell` / `finish` 重复调用不再告别、不再落盘；
2. 每通电话只告别一次、只跑一次 `before_close`（通话结果只落盘一次）；
3. 打错号/明确拒绝（`hard_hangup`）致歉后仍会挂断，不因收敛收尾而丢掉兜底。

这里只通过 `VoiceController` 的公开方法（`finish` / `force_close_after_farewell` /
`watch`）验证行为，不切源码、不依赖 LiveKit。
"""
from __future__ import annotations

import asyncio
import contextlib
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "services" / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from services.agent.consultation_voice import VoiceController  # noqa: E402


class RecordingJournal:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []
        self.requests: list[str] = []

    def emit(self, action, payload=None):  # noqa: ANN001
        self.events.append((action, payload or {}))

    async def flush(self) -> None:
        self.events.append(("flush", {}))

    async def request(self, action, payload=None):  # noqa: ANN001
        self.requests.append(action)
        return {"closed": False, "ending": False, "phone_remaining_seconds": None}

    def count(self, action: str) -> int:
        return sum(1 for name, _ in self.events if name == action)

    def payload(self, action: str) -> dict:
        for name, data in self.events:
            if name == action:
                return data
        return {}


def _make_controller(action: str | None = None):
    """构造真实 VoiceController + 假 LiveKit 会话/上下文。"""
    journal = RecordingJournal()
    spoken: list[str] = []
    instructions: list[str] = []

    async def wait_for_playout() -> None:
        return None

    def say(text, allow_interruptions=False):  # noqa: ANN001
        spoken.append(text)
        return SimpleNamespace(wait_for_playout=wait_for_playout)

    session = SimpleNamespace(
        say=say,
        shutdown=lambda **kw: None,
        input=SimpleNamespace(set_audio_enabled=lambda enabled: None),
        generate_reply=lambda **kw: instructions.append(kw.get("instructions")),
    )
    async def delete_room(_req) -> None:  # noqa: ANN001
        return None

    ctx = SimpleNamespace(
        api=SimpleNamespace(
            room=SimpleNamespace(name="room", delete_room=delete_room),
        ),
        room=None,
    )
    ctrl = VoiceController(ctx, session, journal)
    if action is not None:
        directive = SimpleNamespace(action=action, tier="required")
        ctrl.orchestrator = SimpleNamespace(
            core=SimpleNamespace(next_directive=lambda remaining_seconds=None: directive),
            wrapup_text=lambda: "",
        )
    return ctrl, journal, spoken, instructions


def _drive_watch(ctrl, *, iterations: int = 1) -> None:
    """跑 watch 的 N 个轮询周期后中止（不真的等 2 秒）。"""
    calls = {"sleep": 0}

    async def fake_sleep(_seconds):  # noqa: ANN001
        calls["sleep"] += 1
        if calls["sleep"] > iterations:
            raise asyncio.CancelledError

    async def run() -> None:
        from unittest.mock import patch

        with patch("asyncio.sleep", new=fake_sleep):
            await ctrl.watch()

    try:
        asyncio.run(run())
    except asyncio.CancelledError:
        pass


class CloseIsIdempotentTests(unittest.TestCase):
    def test_second_force_close_does_not_say_goodbye_again(self) -> None:
        ctrl, journal, _, _ = _make_controller()
        before_close: list[str] = []

        async def hook() -> None:
            before_close.append("persisted")

        ctrl.before_close = hook
        asyncio.run(ctrl.force_close_after_farewell(delay_seconds=0.0))
        asyncio.run(ctrl.force_close_after_farewell(delay_seconds=0.0))

        self.assertEqual(journal.count("farewell_force_close"), 1, "只记一次告别兜底挂断")
        self.assertEqual(journal.count("closed"), 1, "关房只发生一次")
        self.assertEqual(before_close, ["persisted"], "通话结果只落盘一次")

    def test_finish_says_farewell_only_once(self) -> None:
        ctrl, journal, spoken, _ = _make_controller()
        before_close: list[str] = []

        async def hook() -> None:
            before_close.append("persisted")

        ctrl.before_close = hook
        asyncio.run(ctrl.finish("感谢您的时间，再见。"))
        asyncio.run(ctrl.finish("感谢您的时间，再见。"))

        self.assertEqual(spoken, ["感谢您的时间，再见。"], "告别只播一次")
        self.assertEqual(journal.count("ending"), 1)
        self.assertEqual(journal.count("farewell_played"), 1)
        self.assertEqual(journal.count("closed"), 1)
        self.assertEqual(before_close, ["persisted"])


class WatchEndingPathTests(unittest.TestCase):
    def test_hard_hangup_apologises_then_still_closes(self) -> None:
        ctrl, journal, _, instructions = _make_controller(action="hard_hangup")
        _drive_watch(ctrl, iterations=1)

        self.assertEqual(journal.count("wrapup_due"), 1, "收尾提醒事件只发一条")
        self.assertEqual(journal.payload("wrapup_due").get("reason"), "v2_goal_hard_hangup")
        self.assertEqual(len(instructions), 1, "只要求主脑生成一句致歉告别")
        self.assertIn("不好意思打扰您了", instructions[0] or "", "打错号必须致歉")
        self.assertIsNotNone(ctrl.end_deadline, "打错号/明确拒绝仍保留强制挂断兜底")

    def test_wrapup_close_reminds_model_only_once(self) -> None:
        ctrl, journal, _, instructions = _make_controller(action="wrapup_close")
        _drive_watch(ctrl, iterations=2)

        self.assertEqual(journal.count("wrapup_due"), 1, "账本问齐只提醒一次")
        self.assertEqual(len(instructions), 1, "不得反复催主脑收尾")

    def test_wrapup_close_no_longer_forces_close(self) -> None:
        """FR-012：账本问齐只发提醒事件，不再设 45 秒强制关房，由模型决定何时结束。"""
        ctrl, journal, _, _ = _make_controller(action="wrapup_close")
        _drive_watch(ctrl, iterations=2)

        self.assertIsNone(ctrl.end_deadline, "不得设置强制关房截止")
        self.assertFalse(journal.payload("wrapup_due").get("forced_close"), "必须标明非强制")

    def test_hard_hangup_marks_forced_close(self) -> None:
        """FR-012 兜底：打错号/明确拒绝仍是强制挂断（与问齐提醒区分开）。"""
        ctrl, journal, _, _ = _make_controller(action="hard_hangup")
        _drive_watch(ctrl, iterations=1)

        self.assertTrue(journal.payload("wrapup_due").get("forced_close"))
        self.assertIsNotNone(ctrl.end_deadline)


class TurnTrackingJournal(RecordingJournal):
    def __init__(self) -> None:
        super().__init__()
        self.noted_turn_ids: list = []

    def note_turn(self, turn_id):  # noqa: ANN001
        self.noted_turn_ids.append(turn_id)


class DisconnectFlushTests(unittest.TestCase):
    """Phase 4 回归修复的行为验收（真实通话暴露的两个缺口）：

    1. message handler 必须经 assistant 回引解析 turn_id——直接调 controller 上
       不存在的 _turn_id 会 AttributeError，打断逐字稿落库（2026-12-11 真机实测）；
    2. 对端先挂（session close）必须先跑 before_close（flush v2_call_result）再归档，
       且与主动挂断共用幂等守卫，结果只落盘一次。
    """

    def _attachable_controller(self) -> tuple:
        ctrl, journal, _, _ = _make_controller()
        journal = TurnTrackingJournal()
        ctrl.journal = journal
        handlers: dict[str, list] = {}
        ctrl.session.on = lambda name: (
            lambda fn: (handlers.setdefault(name, []).append(fn), fn)[1]
        )
        ctrl.ctx.add_shutdown_callback = lambda fn: None
        return ctrl, journal, handlers

    def _attach_and_idle(self, ctrl, handlers) -> None:
        async def run() -> None:
            ctrl.attach()
            if ctrl.poll_task:
                ctrl.poll_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await ctrl.poll_task

        asyncio.run(run())
        return handlers

    def test_message_handler_notes_assistant_turn_id_and_emits(self) -> None:
        ctrl, journal, handlers = self._attachable_controller()
        ctrl.assistant = SimpleNamespace(_turn_id=lambda: 7)
        self._attach_and_idle(ctrl, handlers)

        async def fire() -> None:
            for fn in handlers.get("conversation_item_added", []):
                fn(SimpleNamespace(item=SimpleNamespace(
                    role="user", text_content="4070月租多少钱", id="m1",
                    interrupted=False, metrics={})))
            # farewell 检查在 assistant 轮才触发；user 轮不创建后台任务
            await asyncio.sleep(0)

        asyncio.run(fire())
        self.assertEqual(journal.count("message"), 1, "message 事件必须发出（回归前会被异常打断）")
        self.assertEqual(journal.noted_turn_ids, [7], "turn_id 必须来自 assistant._turn_id")

    def test_participant_disconnect_flushes_call_result_once(self) -> None:
        ctrl, journal, handlers = self._attachable_controller()
        flushed: list[str] = []

        async def hook() -> None:
            flushed.append("persisted")

        ctrl.before_close = hook
        self._attach_and_idle(ctrl, handlers)

        async def disconnect() -> None:
            for fn in handlers.get("close", []):
                fn(SimpleNamespace())
            await ctrl._disconnect_flush_task

        asyncio.run(disconnect())
        asyncio.run(ctrl.run_before_close())  # close_room 兜底路径再跑一次

        self.assertEqual(flushed, ["persisted"], "对端先挂必须 flush v2_call_result，且只落盘一次")
        self.assertEqual(journal.count("closed"), 1)
        self.assertEqual(
            journal.payload("closed").get("reason"), "participant_disconnected",
            "归档事件必须标明对端挂断",
        )


if __name__ == "__main__":
    unittest.main()
