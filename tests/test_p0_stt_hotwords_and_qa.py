"""P0 止血 Pack 1（P1-3 / P1-4）接口级测试：
- P1-3: QwenStreamingSTT 将 self.hotwords 真透传到 DashScope recognize(...)；
  web-test-* 试麦房间支持 _wd.note_interrupted() 与声明的 ProcurementKnowledge，同时严守
  is_real_device_room == False 与 l2_web_voice；
  compile_agent_record_to_call_spec 保留用户编辑的 agent.system_prompt（<= 1200 字）。
- P1-4: LiveKitGoalAdapter._default_post_call_qa 接入 env 驱动的 fast 非思考 llm_fn（无 key
  平滑回退规则质检，保持 8s pending_retry 护栏）；
  infer_caller_profile 接入回合处理；supplier_memory.get()/record() 接入通话开场与 archive.finalize。
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

_AGENT_DIR = str(Path(__file__).resolve().parents[1] / "services" / "agent")
if _AGENT_DIR not in sys.path:
    sys.path.insert(0, _AGENT_DIR)

from livekit import rtc

from services.agent.qwen_streaming_stt import QwenStreamingSTT
from services.agent.room_kind import channel_mode_for_room, is_real_device_room
from services.conversation import archive as call_archive
from services.conversation import livekit_adapter
from services.conversation import supplier_memory
from services.conversation.context import build_situation_card
from services.conversation.livekit_adapter import LiveKitGoalAdapter
from services.conversation.prompt_builder import build_chat_brain_prompt
from services.ledger.phone_agent.session_core import PhoneSessionCore
from services.task.agent_store import AgentStore
from services.task.main_agent import compile_call_tasks, load_profile
from services.task.schemas import SupplierRef


def _make_call_task(*, phone: str = "13800138000"):
    profile = load_profile("workstation_rental_dual")
    task = compile_call_tasks(profile)[0]
    task.supplier.phone = phone
    return task


class _FakeAsrSession:
    def __init__(self) -> None:
        self.request_id = "req-hotword-1"
        self.started = False
        self.stopped = False
        self.closed = False

    def start(self) -> None:
        self.started = True

    def results(self):
        return iter([])

    def send_audio_frame(self, _data: bytes) -> None:
        return None

    def stop(self) -> None:
        self.stopped = True

    def close(self) -> None:
        self.closed = True


class TestP13SttHotwordsWebTestAndSystemPrompt(unittest.TestCase):
    """P1-3：ASR 热词透传 + web-test-* 试麦补齐 + agent.system_prompt 编译生效。"""

    def test_qwen_streaming_stt_forwards_hotwords_to_dashscope_recognize(self) -> None:
        captured_calls: list[dict] = []

        class _FakeAsr:
            def recognize(self, **kwargs):
                captured_calls.append(dict(kwargs))
                return _FakeAsrSession()

        class _FakeClient:
            def __init__(self) -> None:
                self.audio = SimpleNamespace(asr=_FakeAsr())

            def close(self) -> None:
                return None

        stt_client = QwenStreamingSTT(
            key="sk-test",
            workspace="ws-test",
            hotwords=["RTX4090", "塔式工作站", "RTX4090"],
        )

        async def _drive() -> None:
            stream = stt_client.stream()
            try:
                frame = rtc.AudioFrame(
                    data=b"\x00\x00" * 160,
                    sample_rate=16000,
                    num_channels=1,
                    samples_per_channel=160,
                )
                stream._input_ch.send_nowait(frame)
                stream._input_ch.close()
                await stream._run_turns(_FakeClient(), "qwen-audio-3.1-asr-flash-streaming", lambda _e: None)
            finally:
                await stream.aclose()

        asyncio.run(_drive())
        self.assertEqual(len(captured_calls), 1)
        self.assertEqual(captured_calls[0].get("hotwords"), ["RTX4090", "塔式工作站"])

    def test_qwen_streaming_stt_safely_falls_back_if_sdk_rejects_hotwords_kwarg(self) -> None:
        calls: list[dict] = []

        class _StrictAsr:
            def recognize(self, *, model, format, sample_rate, timeout):
                calls.append({"model": model, "format": format, "sample_rate": sample_rate, "timeout": timeout})
                return _FakeAsrSession()

        class _StrictClient:
            def __init__(self) -> None:
                self.audio = SimpleNamespace(asr=_StrictAsr())

            def close(self) -> None:
                return None

        stt_client = QwenStreamingSTT(key="sk-test", workspace="ws-test", hotwords=["RTX4090"])

        async def _drive() -> None:
            stream = stt_client.stream()
            try:
                frame = rtc.AudioFrame(
                    data=b"\x00\x00" * 160,
                    sample_rate=16000,
                    num_channels=1,
                    samples_per_channel=160,
                )
                stream._input_ch.send_nowait(frame)
                stream._input_ch.close()
                await stream._run_turns(_StrictClient(), "qwen-audio-3.1-asr-flash-streaming", lambda _e: None)
            finally:
                await stream.aclose()

        asyncio.run(_drive())
        self.assertEqual(len(calls), 1)

    def test_web_test_room_enables_kb_and_r7_interrupt_while_staying_non_sip(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            from services.agent import agent as agent_module
        room = "web-test-abc123"
        self.assertFalse(is_real_device_room(room))
        self.assertEqual(channel_mode_for_room(room), "l2_web_voice")

        task = _make_call_task()
        assert task.prompt_config is not None
        task.prompt_config.knowledge_base = True

        # web-test-* 即使走非 minimax 路由（pipeline）也应按声明挂载知识库
        self.assertTrue(
            agent_module.should_mount_knowledge_base(
                route="pipeline",
                room_name=room,
                business_instructions="你是采购专员",
                v2_task=task,
            )
        )
        # web-test-* 虽然 journal=None，但挂载了 VoiceController，应启用 r7_turn_trace（触发 _wd.note_interrupted）
        fake_ctrl = agent_module.VoiceController(SimpleNamespace(), SimpleNamespace(), SimpleNamespace())
        self.assertTrue(
            agent_module.should_attach_r7_turn_trace(
                journal=None,
                controller=fake_ctrl,
                room_name=room,
            )
        )

    def test_compile_agent_record_preserves_user_edited_system_prompt_within_1200_chars(self) -> None:
        store = AgentStore(":memory:")
        rec = store.clone_from_profile("workstation_rental_dual", name="自定义系统提示词测试")
        edited = "你是深圳觅拓采购顾问，只核实RTX4090塔式工作站月租、押金与交期，单轮不超过25字。"
        rec.system_prompt = edited
        store.save_agent(rec)

        compiled = store.compile_agent_to_call_spec(
            rec.agent_id,
            supplier=SupplierRef(supplier_id="sup_1", name="深圳智算", phone="13800138000"),
        )
        rendered = build_chat_brain_prompt(compiled)
        self.assertEqual(rendered, edited)
        self.assertLessEqual(len(rendered), 1200)

        # 超出 1200 字的编辑内容必须被钳制在 <= 1200 字以内
        rec_long = rec.model_copy(update={"system_prompt": "你是采购顾问。" + ("确认交期与报价。" * 200)})
        compiled_long = AgentStore.compile_agent_record_to_call_spec(rec_long)
        rendered_long = build_chat_brain_prompt(compiled_long)
        self.assertLessEqual(len(rendered_long), 1200)
        self.assertTrue(rendered_long.startswith("你是采购顾问。"))


class TestP14PostCallQaCallerProfileAndSupplierMemory(unittest.TestCase):
    """P1-4：通后真 LLM 质检 + infer_caller_profile + supplier_memory 接线。"""

    def test_livekit_adapter_post_call_qa_uses_injected_llm_fn_and_falls_back_offline(self) -> None:
        task = _make_call_task()
        transcript = [
            {"speaker": "agent", "text": "您好，问下工作站租赁报价。"},
            {"speaker": "supplier", "text": "我们有的，您加我微信我把配置报价发给您。"},
            {"speaker": "agent", "text": "好的，方便留个微信号吗？"},
            {"speaker": "supplier", "text": "就13800138000，加我微信聊。"},
        ]
        res_dict = {
            "call_task_id": "call-qa-live",
            "duration_seconds": 42.0,
            "hangup_reason": "goal_completed",
            "transcript": transcript,
        }

        llm_calls: list[str] = []

        def _fake_llm(prompt: str) -> str:
            llm_calls.append(prompt)
            return json.dumps(
                {
                    "grade": "A",
                    "tags": ["高意向", "微信跟进"],
                    "reason_summary": "客户明确同意微信发送配置报价",
                    "extracted_fields": {},
                },
                ensure_ascii=False,
            )

        # 1) 注入 llm_fn 走真 LLM 质检路径
        adapter_live = LiveKitGoalAdapter(task, post_call_qa_llm_fn=_fake_llm)
        status, qa_report, score, qa_err = asyncio.run(adapter_live._run_post_call_qa(res_dict))
        self.assertEqual(status, "completed")
        self.assertIsNone(qa_err)
        self.assertEqual(len(llm_calls), 1)
        self.assertIsNotNone(qa_report)
        assert qa_report is not None
        self.assertEqual(qa_report["raw_source"], "llm")
        self.assertEqual(qa_report["grade"], "A")
        self.assertIsNotNone(score)

        # 2) 无环境变量 API key 时，平滑回退到规则质检
        empty_env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("DASHSCOPE_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY")
        }
        with patch.dict(os.environ, empty_env, clear=True):
            self.assertIsNone(livekit_adapter.resolve_post_call_qa_llm_fn())
            adapter_offline = LiveKitGoalAdapter(task)
            status_off, qa_off, _score_off, err_off = asyncio.run(
                adapter_offline._run_post_call_qa(res_dict)
            )
            self.assertEqual(status_off, "completed")
            self.assertIsNone(err_off)
            assert qa_off is not None
            self.assertNotEqual(qa_off["raw_source"], "llm")
            self.assertEqual(qa_off["grade"], "A")

    def test_infer_caller_profile_wired_into_turn_processing_and_situation_card(self) -> None:
        core = PhoneSessionCore(_make_call_task())
        core.apply_instant_turn("您好，我叫李女士，工作站租赁这边我负责。")
        self.assertEqual(core.call_state.caller_profile.gender, "female")
        self.assertEqual(core.call_state.caller_profile.title_hint, "李女士")
        self.assertGreaterEqual(core.call_state.caller_profile.confidence, 0.7)

        card = build_situation_card(core)
        self.assertEqual(card.caller_title_hint, "李女士")
        self.assertIn("对方称呼：李女士", card.render())

    def test_supplier_memory_roundtrip_between_archive_finalize_and_next_call_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "memory.sqlite"
            phone = "13911112222"

            class _FakeJournal:
                def __init__(self) -> None:
                    self.consultation_id = "call-mem-001"
                    self.archived = False
                    self.events: list[tuple[str, dict]] = []

                def emit(self, action: str, payload: dict) -> None:
                    self.events.append((action, payload))

            journal = _FakeJournal()
            call_archive.finalize(
                journal,
                reason="goal_completed",
                duration_seconds=55.0,
                supplier_phone=phone,
                supplier_facts={"monthly_rent": "1800元/月"},
                supplier_summary="4090有现货，月租1800",
                supplier_disposition="A",
                memory_db_path=db_path,
            )

            # 下一通拨同一供应商号码，PhoneSessionCore 初始化自动召回历史记忆并注入 SituationCard
            with patch.dict(os.environ, {"INQUIRY_DB_PATH": str(db_path)}):
                recalled = supplier_memory.get(phone, db_path=db_path)
                self.assertEqual(recalled.status, "ok")
                self.assertEqual(recalled.facts.get("monthly_rent"), "1800元/月")

                core = PhoneSessionCore(_make_call_task(phone=phone))
                self.assertIsNotNone(getattr(core, "supplier_memory", None))
                self.assertEqual(core.supplier_memory.status, "ok")
                card = build_situation_card(core)
                self.assertIn("4090有现货", card.render())


if __name__ == "__main__":
    unittest.main()
