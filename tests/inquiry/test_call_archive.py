"""Phase 4：通话编号贯穿、超大内容落文件、挂断归档与拨号计划生成。

对应 docs/refactor/plan.md 的 4.1–4.4：

1. 事件顶层带轮次编号，超大 payload / 超长正文落文件后只留引用；
2. 录音文件名是 `<通话编号>.wav`，挂断时写一条归档事件；
3. 拨号计划由白名单脚本生成，所有白名单号码都录音；
4. 归档只写一次（多条挂断路径不会重复归档）。

只通过公开接口验证，不切源码、不联网、不写仓库目录。
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT, ROOT / "services" / "agent"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from services.agent import consultation_voice as cv  # noqa: E402
from services.conversation import archive  # noqa: E402


def _load_render_script():
    path = ROOT / "scripts" / "render-asterisk-allowlist.py"
    spec = importlib.util.spec_from_file_location("render_asterisk_allowlist", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


render_allowlist = _load_render_script()


class FakeJournal:
    def __init__(self, consultation_id: str | None = "11111111-1111-1111-1111-111111111111") -> None:
        self.consultation_id = consultation_id
        self.events: list[tuple[str, dict]] = []

    def emit(self, action, payload=None):  # noqa: ANN001
        self.events.append((action, payload or {}))

    def count(self, action: str) -> int:
        return sum(1 for name, _ in self.events if name == action)


class SpillTests(unittest.TestCase):
    def test_oversized_only_above_the_limit(self) -> None:
        self.assertFalse(archive.oversized({"text": "x" * 100}))
        self.assertTrue(archive.oversized({"text": "x" * (archive.SPILL_LIMIT + 1)}))

    def test_spill_payload_writes_file_and_returns_reference(self) -> None:
        payload = {"call_result": {"transcript": [{"text": "话" * 20000}]}}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"INQUIRY_EVENT_SPILL_DIR": tmp}
        ):
            ref = archive.spill_payload("22222222-2222-2222-2222-222222222222", payload)
            stored = (Path(tmp) / ref["ref"]).read_text("utf-8")

        self.assertTrue(ref["spilled"])
        self.assertEqual(ref["ref"], "22222222-2222-2222-2222-222222222222.json")
        self.assertEqual(json.loads(stored), payload)
        self.assertGreater(ref["bytes"], archive.SPILL_LIMIT)

    def test_spill_text_uses_its_own_file_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"INQUIRY_EVENT_SPILL_DIR": tmp}
        ):
            ref = archive.spill_text("33333333-3333-3333-3333-333333333333", "逐字稿正文")
            self.assertEqual(ref, "33333333-3333-3333-3333-333333333333-text.txt")
            self.assertEqual((Path(tmp) / ref).read_text("utf-8"), "逐字稿正文")


class RecordingTests(unittest.TestCase):
    def test_recording_file_is_named_after_the_call(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ASTERISK_MONITOR_DIR", None)
            info = archive.recording_of("44444444-4444-4444-4444-444444444444")

        self.assertEqual(info["file"], "44444444-4444-4444-4444-444444444444.wav")
        self.assertEqual(
            info["path"],
            "/var/spool/asterisk/monitor/44444444-4444-4444-4444-444444444444.wav",
        )

    def test_recording_dir_can_be_overridden_and_missing_call_has_none(self) -> None:
        with patch.dict(os.environ, {"ASTERISK_MONITOR_DIR": "/tmp/monitor"}):
            info = archive.recording_of("c0ffee00-0000-0000-0000-000000000000")
        self.assertEqual(info["path"], "/tmp/monitor/c0ffee00-0000-0000-0000-000000000000.wav")
        self.assertIsNone(archive.recording_of(None))


class FinalizeTests(unittest.TestCase):
    def test_finalize_emits_archive_event_with_recording(self) -> None:
        journal = FakeJournal()
        payload = archive.finalize(journal, reason="farewell_played", duration_seconds=95.44)

        self.assertEqual(journal.count("call_archive"), 1)
        self.assertEqual(payload["consultation_id"], journal.consultation_id)
        self.assertEqual(payload["recording"]["file"], journal.consultation_id + ".wav")
        self.assertEqual(payload["reason"], "farewell_played")
        self.assertEqual(payload["duration_seconds"], 95.4)

    def test_finalize_writes_once_per_call(self) -> None:
        journal = FakeJournal()
        archive.finalize(journal, reason="farewell_played")
        self.assertIsNone(archive.finalize(journal, reason="agent_shutdown"))
        self.assertEqual(journal.count("call_archive"), 1, "多条挂断路径只能归档一次")

    def test_finalize_without_call_id_has_no_recording(self) -> None:
        journal = FakeJournal(consultation_id=None)
        payload = archive.finalize(journal, reason="participant_disconnected")
        self.assertIsNone(payload["recording"])
        self.assertEqual(journal.count("call_archive"), 1)


class JournalEventShapeTests(unittest.TestCase):
    def _emit(self, tmp: str, turn_id=None, action="turn_policy_decision", payload=None):
        async def _run() -> dict:
            with patch.object(cv, "ROOT", Path(tmp)):
                journal = cv.VoiceJournal("room-phase4")
                try:
                    journal.consultation_id = "55555555-5555-5555-5555-555555555555"
                    if turn_id is not None:
                        journal.note_turn(turn_id)
                    journal.emit(action, payload)
                    record = json.loads(next(journal.directory.glob("*.json")).read_text("utf-8"))
                    return record
                finally:
                    await journal.http.close()

        return asyncio.run(_run())

    def test_turn_id_is_carried_at_top_level(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            record = self._emit(tmp, turn_id=7, payload={"action": "llm"})
        self.assertEqual(record["turn_id"], 7)
        self.assertEqual(record["payload"], {"action": "llm"})

    def test_oversized_payload_is_spilled_before_sending(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"INQUIRY_EVENT_SPILL_DIR": str(Path(tmp) / "spill")}
        ):
            record = self._emit(
                tmp,
                action="v2_call_result",
                payload={"call_result": {"transcript": [{"text": "话" * 20000}]}},
            )
            ref = record["payload"]["ref"]
            stored = json.loads((Path(tmp) / "spill" / ref).read_text("utf-8"))

        self.assertTrue(record["payload"]["spilled"])
        self.assertLess(len(json.dumps(record["payload"])), 20000, "事件本体必须低于上限")
        self.assertIn("transcript", stored["call_result"])

    def test_overlong_transcript_text_is_spilled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"INQUIRY_EVENT_SPILL_DIR": str(Path(tmp) / "spill")}
        ):
            record = self._emit(
                tmp, action="message", payload={"id": "m1", "role": "user", "text": "字" * 9000}
            )
            text_ref = record["payload"]["text_ref"]
            stored = (Path(tmp) / "spill" / text_ref).read_text("utf-8")

        self.assertEqual(stored, "字" * 9000)
        self.assertEqual(len(record["payload"]["text"]), archive.TEXT_LIMIT)


class DialplanRenderTests(unittest.TestCase):
    def test_allowlist_is_sorted_deduped_and_validated(self) -> None:
        numbers = render_allowlist.parse_allowlist("19221659824, 13660199577,19221659824")
        self.assertEqual(numbers, ["13660199577", "19221659824"])
        with self.assertRaises(ValueError):
            render_allowlist.parse_allowlist("19221659824;hangup all")
        with self.assertRaises(ValueError):
            render_allowlist.parse_allowlist("  ")

    def test_every_allowlisted_number_records_by_call_id(self) -> None:
        content = render_allowlist.render(
            ["13660199577", "19221659824"],
            profiles={"13660199577": "test-headers"},
            monitor_dir="/var/spool/asterisk/monitor",
        )

        self.assertEqual(
            content.count("Set(CALL_RECORD=${IF("),
            4,
            "两个上下文里每个号码都要设置录音文件名",
        )
        self.assertEqual(content.count("MixMonitor(/var/spool/asterisk/monitor/${CALL_RECORD}.wav)"), 4)
        self.assertIn("b(persona-sim-headers^s^1(${EXTEN}))", content)
        self.assertIn("b(test-headers^s^1)", content)
        self.assertIn("[console-outbound]", content)
        self.assertIn("[sim-ai-outbound]", content)
        self.assertIn("[livekit-ai]", content, "静态上下文不能被脚本丢掉")

    def test_profile_for_number_outside_allowlist_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            render_allowlist.render(["19221659824"], profiles={"13660199577": "test-headers"})


class TurnTraceTests(unittest.TestCase):
    """全链路白盒回放：夹具与 web/tests/call-archive.test.mjs 同一份，两边拼装规则必须一致。"""

    @classmethod
    def setUpClass(cls) -> None:
        path = ROOT / "tests" / "inquiry" / "l1_scenarios" / "turn_trace_fixture.json"
        cls.events: list[dict] = json.loads(path.read_text(encoding="utf-8"))["events"]

    def test_cards_open_in_order_and_pair_by_turn_seq(self) -> None:
        cards = archive.build_turn_trace(self.events)
        self.assertEqual([c["kind"] for c in cards], ["llm", "llm", "canned", "skip"])
        first, second = cards[0], cards[1]
        self.assertEqual((first["turn_seq"], second["turn_seq"]), (1, 2))
        self.assertEqual(first["user_text"], "哪里？")
        self.assertEqual(first["output"]["turn_seq"], 1, "output 必须按 turn_seq 贴回同一张卡")
        self.assertEqual(first["turn_id"], 1, "turn_id 取 output 里的（回合结束后读到的 core.turn_id）")

    def test_context_snapshot_fields_are_visible(self) -> None:
        cards = archive.build_turn_trace(self.events)
        first = cards[0]
        self.assertEqual(first["turn_mode"], "respond_only")
        self.assertEqual(first["turn_mode_reason"], "short_question")
        self.assertEqual(first["policy_action"], "llm")
        self.assertIn("本轮模式：纯回应", first["context"]["situation"])
        self.assertEqual(first["goal_before"]["missing"], ["是否有国产替代方案", "推荐替代型号", "含税价格"])
        self.assertTrue(cards[1]["repeat_guard_fired"])

    def test_played_latency_and_ledger_attach_to_the_right_card(self) -> None:
        cards = archive.build_turn_trace(self.events)
        first, second = cards[0], cards[1]
        self.assertEqual(first["played"]["actual_played_text"], "我这边是想找显控科技，请问是你们吗？")
        self.assertEqual(first["latency"]["e2e_latency"], 1.384)
        self.assertIsNone(first["ledger_after"].get("goals"), "第 1 轮账本没更新，不能贴第 2 轮的")
        self.assertEqual(second["ledger_after"]["goals"][1]["value"], "TH")
        self.assertEqual(second["ledger_after"]["extract_latency"], 2.74)
        self.assertEqual(second["output"]["read_note"], "确认身份|愿聊|报来意")

    def test_canned_card_gets_its_played_text_without_llm_snapshot(self) -> None:
        cards = archive.build_turn_trace(self.events)
        canned = cards[2]
        self.assertEqual(canned["policy_reason"], "hello_ladder_1")
        self.assertIsNone(canned["context"])
        self.assertEqual(canned["played"]["actual_played_text"], "哎，在的。")

    def test_render_shows_why_each_sentence_was_said(self) -> None:
        text = archive.render_turn_trace(archive.build_turn_trace(self.events), static_head=True)
        self.assertIn("对方      ：哪里？", text)
        self.assertIn("回合模式  ：respond_only / short_question", text)
        self.assertIn("【通话情况】本轮模式：纯回应", text)
        self.assertIn("主脑原话  ：我这边是想找显控科技，请问是贵司吗？", text)
        self.assertIn("送 TTS    ：我这边是想找显控科技，请问是你们吗？", text)
        self.assertIn("后处理    ：命中 贵司", text)
        self.assertIn("账本(后)  ：+2.74s 提取", text)
        self.assertIn("固定句播出：哎，在的。", text)
        self.assertNotIn("pure_backchannel_ack", text, "skip 轮不出卡")
        self.assertIn("静态头（整通不变，只在首轮记录）", text)

    def test_render_without_snapshots_says_so(self) -> None:
        text = archive.render_turn_trace(archive.build_turn_trace([
            {"seq": 1, "kind": "voice.turn_policy_decision", "payload": {"action": "llm", "reason": "normal"}},
        ]))
        self.assertIn("没有可回放的回合", text)

    def test_spilled_payload_is_read_back(self) -> None:
        big = {"turn_seq": 1, "chat_ctx": {"static_head": "头" * 20000}}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"INQUIRY_EVENT_SPILL_DIR": tmp}
        ):
            ref = archive.spill_payload("66666666-6666-6666-6666-666666666666", big)
            picked = archive.trace_events([
                {"seq": 1, "kind": "voice.turn_context_snapshot", "payload": ref}
            ])
        self.assertEqual(picked[0]["payload"], big)
        self.assertEqual(
            archive.resolve_payload({"spilled": True, "ref": "../../etc/passwd"}),
            {"spilled": True, "ref": "../../etc/passwd"},
            "引用只认落盘目录里的文件名",
        )


class RealDeviceSnapshotTests(unittest.TestCase):
    """真机回合函数（唯一入口 llm_node，旧 legacy 已删）每轮写两条快照。

    开关显式钉住：过去 web/lib/inquiry-v2/python_bridge/driver.py 在 import 时把
    VOICE_TURN_ENGINE 设成 legacy，整批测试实际跑在旧入口上；现在开关已删，这里只剩
    brain-led 开关要给明确值。"""

    def _run(self, *, user_text: str, chunks: list[str], history: list | None = None, with_core: bool = True):
        from services.conversation.context import TURN_CONTEXT_SNAPSHOT, TURN_OUTPUT_SNAPSHOT
        from tests.inquiry.test_llm_node_decision import (
            FakeChatCtx,
            FakeChatItem,
            make_assistant,
            make_controller,
            make_fake_brain,
        )

        env = {"VOICE_BRAIN_LED": "1", "INQUIRY_DECOUPLED_CHAT": "1"}
        with patch.dict(os.environ, env):
            core = None
            if with_core:
                from services.ledger.phone_agent import HeuristicRuleExtractor, PhoneSessionCore
                from services.task.main_agent import compile_call_tasks, load_profile

                task = compile_call_tasks(load_profile("plc_replacement"))[0]
                core = PhoneSessionCore(task, extractor=HeuristicRuleExtractor())
            controller = make_controller()
            assistant = make_assistant(controller)
            assistant.orchestrator = SimpleNamespace(core=core) if core is not None else None
            # 与 LiveKit 布局一致：items[0] 是整通不变的静态头。
            items = [FakeChatItem("system", "你是「深圳觅拓」…", id="sys0")]
            items += list(history or []) + [FakeChatItem("user", user_text, id="u-turn")]
            ctx = FakeChatCtx(items)
            fake_default = make_fake_brain(chunks)
            from livekit.agents import Agent as _Agent

            original_default = _Agent.default
            _Agent.default = fake_default

            async def _collect() -> list:
                return [chunk async for chunk in assistant.llm_node(ctx, [], {})]

            try:
                out = asyncio.run(_collect())
            finally:
                _Agent.default = original_default
        journal = controller.journal
        contexts = journal.by_action(TURN_CONTEXT_SNAPSHOT)
        outputs = journal.by_action(TURN_OUTPUT_SNAPSHOT)
        return out, contexts, outputs, ctx

    def test_context_then_output_snapshots_share_turn_seq(self) -> None:
        out, contexts, outputs, _ = self._run(user_text="哪里？", chunks=["深圳", "觅拓的。"])
        self.assertEqual(out, ["深圳", "觅拓的。"])
        self.assertEqual(len(contexts), 1, "进 LLM 前恰好一条 context 快照")
        self.assertEqual(len(outputs), 1, "出 LLM 后恰好一条 output 快照")
        ctx, outp = contexts[0], outputs[0]
        self.assertEqual((ctx["turn_seq"], outp["turn_seq"]), (1, 1), "两条快照同一 turn_seq")
        self.assertEqual(ctx["user_text"], "哪里？")
        self.assertEqual(ctx["user_message_id"], "u-turn")
        self.assertEqual(ctx["policy_action"], "llm")
        self.assertEqual(ctx["turn_mode"], "respond_only")
        self.assertIn("本轮模式：纯回应", ctx["chat_ctx"]["situation"])
        self.assertEqual(ctx["chat_ctx"]["static_head"], "你是「深圳觅拓」…", "首轮带静态头全文")
        self.assertEqual(ctx["chat_ctx"]["last4"][0]["role"], "user")
        self.assertEqual(ctx["goal_before"]["missing"][0], "是否有国产替代方案")
        self.assertEqual(outp["raw_llm_text"], "深圳觅拓的。")
        self.assertEqual(outp["tts_text"], "深圳觅拓的。")
        self.assertEqual(outp["robotic_hits"], [])
        self.assertGreaterEqual(outp["elapsed_ms"], 0)

    def test_bookish_word_replacement_is_recorded_as_raw_vs_tts(self) -> None:
        out, contexts, outputs, _ = self._run(user_text="你们有对应款吗？", chunks=["好的，贵司", "有对应款吗？"])
        self.assertEqual(out, ["好的，你们", "有替换型号吗？"])
        self.assertEqual(outputs[0]["raw_llm_text"], "好的，贵司有对应款吗？")
        self.assertEqual(outputs[0]["tts_text"], "好的，你们有替换型号吗？")
        self.assertCountEqual(outputs[0]["robotic_hits"], ["贵司", "对应款"])

    def test_canned_turn_writes_no_snapshot(self) -> None:
        out, contexts, outputs, _ = self._run(user_text="喂。", chunks=["不该调用主脑"])
        self.assertEqual(out, ["哎，在的。"])
        self.assertEqual((contexts, outputs), ([], []), "固定句轮不调主脑，只有 turn_policy_decision")

    def test_session_without_orchestrator_still_snapshots_and_replies(self) -> None:
        """没有账本/档案（无 call_task_spec）的会话不崩：快照里 goal_before 为空、不注入通话情况。"""
        out, contexts, outputs, _ = self._run(user_text="喂你好，多少钱？", chunks=["一千二。"], with_core=False)
        self.assertEqual(out, ["一千二。"])
        self.assertEqual(contexts[0]["goal_before"], {})
        self.assertIsNone(contexts[0]["ledger_turn_id"])
        self.assertIsNone(contexts[0]["chat_ctx"]["situation"])


class ChatContextSummaryTests(unittest.TestCase):
    def test_summary_classifies_system_messages_and_keeps_recent_turns(self) -> None:
        from services.conversation.context import summarize_chat_context

        items = [
            ("system", "静态头", False, "sys0"),
            ("user", "哪里？", False, "u1"),
            ("assistant", "深圳觅拓的。", True, "a1"),
            ("system", "【通话情况】\n还没聊到：价格", False, "sys1"),
            ("system", "【本轮准则】\n- 对方中途打断→只简短回应", False, "sys2"),
            ("system", "【严禁重复】你刚才说过「x」", False, "sys3"),
            ("system", "（你上一句实际只播到：「x」）\n（提示：…）", False, "sys4"),
            ("user", "是。", False, "u2"),
        ]
        summary = summarize_chat_context(items, include_static_head=True)
        self.assertEqual((summary["n_items"], summary["n_system"]), (8, 5))
        self.assertEqual(summary["static_head"], "静态头")
        self.assertEqual(len(summary["static_head_sha1"]), 12)
        self.assertTrue(summary["situation"].startswith("【通话情况】"))
        self.assertTrue(summary["guideline"].startswith("【本轮准则】"))
        self.assertTrue(summary["repeat_guard"].startswith("【严禁重复】"))
        self.assertEqual(len(summary["other_system"]), 1)
        # 非 system 的只有 3 条（system 不算进「最近 4 条」），打断标记跟着那条 assistant 走
        self.assertEqual([r["role"] for r in summary["last4"]], ["user", "assistant", "user"])
        self.assertEqual([r["interrupted"] for r in summary["last4"]], [False, True, False])
        self.assertEqual(summary["last4"][-1]["head"], "是。")

    def test_static_head_text_only_when_requested(self) -> None:
        from services.conversation.context import summarize_chat_context

        items = [("system", "静态头", False, "sys0"), ("user", "喂", False, "u1")]
        without = summarize_chat_context(items)
        with_head = summarize_chat_context(items, include_static_head=True)
        self.assertNotIn("static_head", without)
        self.assertEqual(without["static_head_chars"], 3)
        self.assertEqual(with_head["static_head"], "静态头")


if __name__ == "__main__":
    unittest.main()
