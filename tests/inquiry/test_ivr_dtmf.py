"""Behavior tests for IVR / DTMF navigation and dual-channel sender."""
from __future__ import annotations

import asyncio
import math
import os
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from services.agent.dtmf import (
    DTMF_FREQS,
    resolve_dtmf_mode,
    send_dtmf_digits,
    synthesize_dtmf_pcm,
)
from services.conversation.ivr import (
    IvrNavigator,
    is_ivr_prompt,
    normalize_digits,
    should_listen_for_ivr,
)
from services.task.schemas.call_task import SupplierRef


class IvrDetectionAndRulesTests(unittest.TestCase):
    def test_detects_real_chinese_ivr_prompts(self) -> None:
        prompts = [
            "技术咨询请按1，商务询价请按2，产品报修请按3，重听请按井号键。",
            "播分机号码，查号，请拨零。",
            "欢迎致电，人工服务请按0。",
            "请输入分机号，以井号键结束。",
        ]
        for p in prompts:
            with self.subTest(p=p):
                self.assertTrue(is_ivr_prompt(p))

    def test_does_not_flag_normal_human_speech_as_ivr(self) -> None:
        human = [
            "喂你好，请问哪位？",
            "我们只能功能替代，软件不兼容。",
            "880一台，有现货。",
            "你加我微信吧。",
        ]
        for h in human:
            with self.subTest(h=h):
                self.assertFalse(is_ivr_prompt(h))

    def test_should_listen_for_ivr_distinguishes_landlines_from_mobile(self) -> None:
        self.assertTrue(should_listen_for_ivr("400-700-9997"))
        self.assertTrue(should_listen_for_ivr("075586226822"))
        self.assertTrue(should_listen_for_ivr("10086"))
        self.assertTrue(should_listen_for_ivr("13802559061", extension="8001#"))
        self.assertFalse(should_listen_for_ivr("13802559061"))
        self.assertFalse(should_listen_for_ivr("13660199577"))

    def test_known_extension_rule_priority(self) -> None:
        sup = SupplierRef(supplier_id="s1", name="测试厂", phone="075512345678", extension="8001#")
        nav = IvrNavigator(known_extension=sup.extension)
        self.assertEqual(nav.rule_digits("请播分机号码，查号请拨零"), ("8001#", "known_extension"))
        self.assertEqual(nav.rule_digits("商务询价请按2"), ("2", "rule_sales_menu"))
        self.assertIsNone(nav.rule_digits("投诉与建议请按3"))

    def test_normalize_digits_handles_chinese_words(self) -> None:
        self.assertEqual(normalize_digits(" 8001 井号键 "), "8001#")
        self.assertEqual(normalize_digits("零"), "0")


class IvrGuardrailTests(unittest.TestCase):
    def test_multi_level_menu_then_exit_to_human(self) -> None:
        nav = IvrNavigator()
        ok1, d1 = nav.validate_and_record("2", "技术咨询请按1，商务询价请按2", now=10.0)
        self.assertTrue(ok1)
        self.assertEqual(d1, "2")
        ok2, d2 = nav.validate_and_record("1", "华南销售请按1，华东销售请按2", now=18.0)
        self.assertTrue(ok2)
        self.assertEqual(d2, "1")
        self.assertTrue(nav.active)
        self.assertTrue(nav.on_human_turn("喂你好，华南销售部"))
        self.assertFalse(nav.active)

    def test_blocks_same_key_on_same_menu(self) -> None:
        nav = IvrNavigator()
        menu = "技术咨询请按1，商务询价请按2，产品报修请按3"
        self.assertEqual(nav.validate_and_record("2", menu, now=1.0), (True, "2"))
        ok, err = nav.validate_and_record("2", menu, now=5.0)
        self.assertFalse(ok)
        self.assertEqual(err, "ivr_same_key_loop")

    def test_blocks_over_max_presses_and_timeout_and_invalid_chars(self) -> None:
        nav = IvrNavigator()
        ok_bad, _ = nav.validate_and_record("2abc", "菜单", now=0.0)
        self.assertFalse(ok_bad)

        for i in range(5):
            ok, _ = nav.validate_and_record(str(i), f"第{i}级菜单选项完全不同{i * 111}", now=float(i * 3))
            self.assertTrue(ok)
        ok_over, err_over = nav.validate_and_record("9", "第6级菜单", now=20.0)
        self.assertFalse(ok_over)
        self.assertEqual(err_over, "ivr_max_presses")

        nav2 = IvrNavigator()
        nav2.note_menu_heard("请按2", now=0.0)
        ok_t, err_t = nav2.validate_and_record("2", "请按2", now=50.0)
        self.assertFalse(ok_t)
        self.assertEqual(err_t, "ivr_timeout")


class DtmfSenderTests(unittest.TestCase):
    def test_synthesize_dtmf_pcm_produces_valid_itu_waveform(self) -> None:
        pcm = synthesize_dtmf_pcm("2#", sample_rate=16000, tone_ms=160, gap_ms=120)
        expected_samples = 160 * 16 * 2 + 120 * 16
        self.assertEqual(len(pcm), expected_samples * 2)
        # Verify non-silent energy in first tone and silence in gap
        first_tone = struct.unpack_from("<100h", pcm, 400)
        self.assertGreater(max(abs(s) for s in first_tone), 500)
        gap_offset = (160 * 16 + 20) * 2
        gap_samples = struct.unpack_from("<50h", pcm, gap_offset)
        self.assertEqual(max(abs(s) for s in gap_samples), 0)
        self.assertIn("#", DTMF_FREQS)

    def test_rfc4733_sender_calls_publish_dtmf_for_each_digit(self) -> None:
        participant = SimpleNamespace(publish_dtmf=AsyncMock())
        room = SimpleNamespace(local_participant=participant)
        res = asyncio.run(send_dtmf_digits(room, "2#", mode="rfc4733", inter_digit_delay_s=0.0))
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "rfc4733")
        self.assertEqual(participant.publish_dtmf.await_count, 2)
        calls = participant.publish_dtmf.await_args_list
        self.assertEqual(calls[0].kwargs, {"code": 2, "digit": "2"})
        self.assertEqual(calls[1].kwargs, {"code": 11, "digit": "#"})

    def test_resolve_dtmf_mode_never_double_sends(self) -> None:
        with patch.dict(os.environ, {"VOICE_DTMF_MODE": "inband"}):
            self.assertEqual(resolve_dtmf_mode(), "inband")
        with patch.dict(os.environ, {"VOICE_DTMF_MODE": "both"}):
            self.assertEqual(resolve_dtmf_mode(), "rfc4733")

    def test_inband_sender_publishes_and_unpublishes_pcm_track(self) -> None:
        """验证 Android SIM 网关备用方案（inband）能推送 16kHz PCM 双音多频帧并自动反发布音轨。"""
        captured_frames: list[object] = []

        class _FakeAudioSource:
            def __init__(self, sample_rate: int, num_channels: int) -> None:
                self.sample_rate = sample_rate
                self.num_channels = num_channels

            async def capture_frame(self, frame) -> None:
                captured_frames.append(frame)

        class _FakeLocalAudioTrack:
            @staticmethod
            def create_audio_track(name: str, source) -> SimpleNamespace:
                return SimpleNamespace(name=name, source=source)

        class _FakeAudioFrame:
            def __init__(self, *, data: bytes, sample_rate: int, num_channels: int, samples_per_channel: int) -> None:
                self.data = data
                self.sample_rate = sample_rate

        fake_rtc = SimpleNamespace(
            AudioSource=_FakeAudioSource,
            LocalAudioTrack=_FakeLocalAudioTrack,
            AudioFrame=_FakeAudioFrame,
        )
        participant = SimpleNamespace(
            publish_track=AsyncMock(return_value=SimpleNamespace(sid="TR_DTMF_1")),
            unpublish_track=AsyncMock(),
        )
        room = SimpleNamespace(local_participant=participant)

        with patch.dict("sys.modules", {"livekit": SimpleNamespace(rtc=fake_rtc), "livekit.rtc": fake_rtc}):
            res = asyncio.run(send_dtmf_digits(room, "801", mode="inband"))

        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "inband")
        self.assertGreater(len(captured_frames), 20, "3 位分机号应推送超过 20 个 20ms PCM 帧")
        participant.publish_track.assert_awaited_once()
        participant.unpublish_track.assert_awaited_once_with("TR_DTMF_1")


class IvrHoldAndLlmNodeE2ETests(unittest.TestCase):
    """TDD：真机 llm_node 转分机完整闭环（直拨分机 → 过渡播报静默 → 人工接听恢复对话）。"""

    def test_hold_transfer_announcement_stays_silent_in_ivr(self) -> None:
        from services.conversation.ivr import is_ivr_hold_announcement

        nav = IvrNavigator(known_extension="801")
        nav.note_menu_heard("您好，请拨分机号码，查号请拨零。")
        self.assertTrue(nav.active)
        for hold_text in ("请稍候。", "正在为您转接，请稍候。", "由总机为您服务。"):
            self.assertTrue(is_ivr_hold_announcement(hold_text), hold_text)
            self.assertFalse(nav.on_human_turn(hold_text), f"过渡播报不得误判为人工接通：{hold_text}")
            self.assertTrue(nav.active, f"过渡播报后应保持 IVR 静默态：{hold_text}")
        self.assertTrue(nav.on_human_turn("喂你好，销售部王经理。"))
        self.assertFalse(nav.active)

    def test_llm_node_full_ivr_extension_flow(self) -> None:
        """驱动真实 ConsultationAssistant.llm_node 完整跑通：分机直拨 → 过渡静默 → 人工恢复对话。"""
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        agent_dir = str(root / "services" / "agent")
        if agent_dir not in sys.path:
            sys.path.insert(0, agent_dir)

        from services.agent.consultation_voice import ConsultationAssistant

        class _FakeItem:
            def __init__(self, role: str, text_content: str) -> None:
                self.role = role
                self.text_content = text_content
                self.content = [text_content]
                self.id = f"id-{role}-{len(text_content)}"
                self.interrupted = False

        class _FakeChatCtx:
            def __init__(self) -> None:
                self.items: list[_FakeItem] = [_FakeItem("system", "STATIC_HEAD")]

            def add_message(self, *, role: str, content: str) -> None:
                self.items.append(_FakeItem(role, content))

            def truncate(self, *, max_items: int) -> None:
                if len(self.items) > max_items:
                    self.items = [self.items[0]] + self.items[-(max_items - 1):]

        class _FakeBrain:
            def __init__(self) -> None:
                self.calls = 0

            async def stream(self, _req):
                self.calls += 1
                yield "王经理您好，我是觅拓机器人姓何。"

        events: list[tuple[str, dict]] = []
        journal = SimpleNamespace(emit=lambda name, payload=None: events.append((name, payload or {})))
        participant = SimpleNamespace(publish_dtmf=AsyncMock())
        room = SimpleNamespace(local_participant=participant)
        ctrl = SimpleNamespace(
            finishing=False, closed=False, journal=journal, session=None,
            ctx=SimpleNamespace(room=room),
            force_close_after_farewell=AsyncMock(),
        )
        assistant = ConsultationAssistant(ctrl)
        assistant.chat_brain = _FakeBrain()
        assistant.orchestrator = SimpleNamespace(
            core=SimpleNamespace(
                call_task=SimpleNamespace(supplier=SimpleNamespace(extension="801"), guardrails=None),
                call_state=None, ledger=None, turns=[], turn_id=0,
            )
        )
        # 跳过 core 装配（仅验证 IVR 拦截→静默→人工恢复主脑流）
        assistant.orchestrator.core = SimpleNamespace(
            call_task=SimpleNamespace(supplier=SimpleNamespace(extension="801")),
        )

        async def _run_turn(user_text: str) -> list[str]:
            ctx = _FakeChatCtx()
            ctx.add_message(role="user", content=user_text)
            return [c async for c in assistant.llm_node(ctx, tools=[], model_settings=None)]

        # 1) 总机提示拨分机 → 0ms 静默发键 801，不调 LLM、不出声
        out1 = asyncio.run(_run_turn("您好，请拨分机号码，查号请拨零。"))
        self.assertEqual(out1, [], "规则直拨分机时必须保持静默，不开口说话")
        self.assertEqual(assistant.chat_brain.calls, 0)
        self.assertEqual([c.kwargs["digit"] for c in participant.publish_dtmf.await_args_list], ["8", "0", "1"])

        # 2) 总机过渡播报「请稍候，由总机为您服务」→ 继续静默，不调 LLM、不退出 IVR
        out2 = asyncio.run(_run_turn("请稍候，由总机为您服务。"))
        self.assertEqual(out2, [], "总机过渡播报必须保持静默，不得跟播报说话")
        self.assertEqual(assistant.chat_brain.calls, 0)
        self.assertTrue(assistant.ivr.active)

        # 3) 真实人工接听 → 自动退出 IVR 静默态并恢复主脑回复
        assistant.orchestrator = None  # 无完整 core 时主脑直通回复
        out3 = asyncio.run(_run_turn("喂你好，销售部王经理。"))
        self.assertFalse(assistant.ivr.active)
        self.assertEqual(assistant.chat_brain.calls, 1)
        self.assertIn("王经理您好", "".join(out3))
        self.assertTrue(any(name == "ivr_exited_to_human" for name, _ in events))


class IvrLiveBugRegressionTests(unittest.TestCase):
    """TDD 回归：复现真机 21555e53 & c8fe9cae 暴露的 IVR 连环按键与插嘴 Bug。"""

    def test_rule_digits_matches_business_sales_and_operator_menu(self) -> None:
        nav = IvrNavigator()
        hit = nav.rule_digits("业务咨询请按1，售后服务请按2，转人工请按0。")
        self.assertIsNotNone(hit, "标准业务咨询/销售菜单应直接由规则命中，不漏给 LLM")
        self.assertEqual(hit[0], "1")

        nav2 = IvrNavigator()
        hit2 = nav2.rule_digits("售后服务请按2，转人工请按0。")
        self.assertIsNotNone(hit2, "无销售选项时应直接由规则命中转人工")
        self.assertEqual(hit2[0], "0")

    def test_post_press_cooldown_ignores_split_tail_menu_chunk(self) -> None:
        nav = IvrNavigator()
        ok, digits = nav.validate_and_record("1", "业务咨询请按1，", reason="业务咨询", now=10.0)
        self.assertTrue(ok)
        self.assertEqual(digits, "1")
        self.assertTrue(nav.in_cooldown(now=10.8), "刚按完键 0.8s 内收到同句切碎尾段必须处于冷却静默")
        self.assertFalse(nav.in_cooldown(now=14.0), "超过冷却窗口后应允许下一级菜单按键")

    def test_llm_node_after_send_dtmf_tool_output_stays_silent(self) -> None:
        """复现 c8fe9cae：send_dtmf 返回后 LiveKit 二次调 llm_node 时必须完全静默、不再调主脑。"""
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        agent_dir = str(root / "services" / "agent")
        if agent_dir not in sys.path:
            sys.path.insert(0, agent_dir)

        from services.agent.consultation_voice import ConsultationAssistant

        class _FakeItem:
            def __init__(self, *, role: str | None = None, text_content: str = "", item_type: str = "message", name: str = "") -> None:
                self.type = item_type
                self.role = role
                self.text_content = text_content
                self.content = [text_content] if text_content else []
                self.name = name
                self.id = f"id-{item_type}-{name or role}"
                self.interrupted = False

        class _FakeChatCtx:
            def __init__(self) -> None:
                self.items = [
                    _FakeItem(role="system", text_content="STATIC_HEAD"),
                    _FakeItem(role="user", text_content="业务咨询请按1，"),
                    _FakeItem(item_type="function_call", name="send_dtmf"),
                    _FakeItem(item_type="function_call_output", name="send_dtmf", text_content="已发送按键 1"),
                ]

            def add_message(self, *, role: str, content: str) -> None:
                self.items.append(_FakeItem(role=role, text_content=content))

            def truncate(self, *, max_items: int) -> None:
                pass

        class _FakeBrain:
            def __init__(self) -> None:
                self.calls = 0

            async def stream(self, _req):
                self.calls += 1
                yield "不应在 send_dtmf 后开口"

        journal = SimpleNamespace(emit=lambda *_a, **_kw: None)
        ctrl = SimpleNamespace(
            finishing=False, closed=False, journal=journal, session=None,
            ctx=SimpleNamespace(room=SimpleNamespace(local_participant=SimpleNamespace(publish_dtmf=AsyncMock()))),
            force_close_after_farewell=AsyncMock(),
        )
        assistant = ConsultationAssistant(ctrl)
        assistant.chat_brain = _FakeBrain()
        assistant.ivr.validate_and_record("1", "业务咨询请按1，", reason="业务咨询")

        ctx = _FakeChatCtx()
        out = asyncio.run(self._collect(assistant.llm_node(ctx, tools=[], model_settings=None)))
        self.assertEqual(out, [], "send_dtmf 工具返回后的二次 llm_node 必须静默返回空流")
        self.assertEqual(assistant.chat_brain.calls, 0, "send_dtmf 后不得再调主脑导致连环按键或对着 IVR 说话")
        ctrl.force_close_after_farewell.assert_not_called()

    @staticmethod
    async def _collect(agen) -> list[str]:
        return [c async for c in agen]

    def test_inband_dtmf_default_amplitude_is_clear_and_audible(self) -> None:
        import struct

        pcm = synthesize_dtmf_pcm("1")
        samples = struct.unpack(f"<{len(pcm) // 2}h", pcm)
        peak = max(abs(s) for s in samples)
        self.assertGreaterEqual(peak, 14000, f"inband DTMF 峰值过低 ({peak})，手机听筒难以听清")


class IvrCall2RegressionTests(unittest.TestCase):
    """TDD 回归：复现 Call #2（英威腾 400 c4f1d86a）暴露的看门狗插嘴与首段非目标菜单抢按。"""

    def test_should_wait_for_more_menu_non_target_cap_and_reset(self) -> None:
        from services.conversation.ivr import is_non_target_menu_only

        self.assertTrue(is_non_target_menu_only("技术咨询请按1。"))
        self.assertTrue(is_non_target_menu_only("产品报修请按3。"))
        self.assertTrue(is_non_target_menu_only("投诉与建议请按4。"))
        self.assertFalse(is_non_target_menu_only("技术咨询请按1，商务询价请按2。"))
        self.assertFalse(is_non_target_menu_only("售后服务请按2，转人工请按0。"))
        self.assertFalse(is_non_target_menu_only("请拨分机号码"))
        self.assertFalse(is_non_target_menu_only("喂你好，请问技术咨询吗？"))

        nav = IvrNavigator()
        self.assertTrue(nav.should_wait_for_more_menu("技术咨询请按1。"))
        self.assertEqual(nav.waited_non_target_chunks, 1)
        self.assertTrue(nav.should_wait_for_more_menu("产品报修请按3。"))
        self.assertEqual(nav.waited_non_target_chunks, 2)
        # 最多等 2 段，第 3 段不再死等，交回 LLM 兜底
        self.assertFalse(nav.should_wait_for_more_menu("投诉与建议请按4。"))

        # 按键成功后计数清零
        ok, _ = nav.validate_and_record("2", "商务询价请按2。", reason="rule_sales_menu", now=10.0)
        self.assertTrue(ok)
        self.assertEqual(nav.waited_non_target_chunks, 0)

        # 退出到人工后计数同样清零
        self.assertTrue(nav.should_wait_for_more_menu("技术咨询请按1。"))
        self.assertEqual(nav.waited_non_target_chunks, 1)
        self.assertTrue(nav.on_human_turn("喂你好，销售部。"))
        self.assertEqual(nav.waited_non_target_chunks, 0)

    def test_llm_node_waits_on_non_target_chunk_then_presses_sales_on_chunk_2(self) -> None:
        """真实 400 分段播报：Chunk 1「技术咨询请按1。」静默等待，Chunk 2「商务询价请按2。」0ms 按 2。"""
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        agent_dir = str(root / "services" / "agent")
        if agent_dir not in sys.path:
            sys.path.insert(0, agent_dir)

        from services.agent.consultation_voice import ConsultationAssistant

        class _FakeItem:
            def __init__(self, role: str, text_content: str) -> None:
                self.role = role
                self.text_content = text_content
                self.content = [text_content]
                self.id = f"id-{role}-{len(text_content)}"
                self.interrupted = False

        class _FakeChatCtx:
            def __init__(self) -> None:
                self.items: list[_FakeItem] = [_FakeItem("system", "STATIC_HEAD")]

            def add_message(self, *, role: str, content: str) -> None:
                self.items.append(_FakeItem(role, content))

            def truncate(self, *, max_items: int) -> None:
                pass

        class _FakeBrain:
            def __init__(self) -> None:
                self.calls = 0

            async def stream(self, _req):
                self.calls += 1
                yield "不应在首段非目标菜单调主脑"

        events: list[tuple[str, dict]] = []
        journal = SimpleNamespace(emit=lambda name, payload=None: events.append((name, payload or {})))
        participant = SimpleNamespace(publish_dtmf=AsyncMock())
        room = SimpleNamespace(local_participant=participant)
        ctrl = SimpleNamespace(
            finishing=False, closed=False, journal=journal, session=None,
            ctx=SimpleNamespace(room=room),
            force_close_after_farewell=AsyncMock(),
        )
        assistant = ConsultationAssistant(ctrl)
        assistant.chat_brain = _FakeBrain()

        async def _run_turn(user_text: str) -> list[str]:
            ctx = _FakeChatCtx()
            ctx.add_message(role="user", content=user_text)
            return [c async for c in assistant.llm_node(ctx, tools=[], model_settings=None)]

        # Chunk 1: 非目标菜单项 → 静默等待，不调 LLM、不发键
        out1 = asyncio.run(_run_turn("技术咨询请按1。"))
        self.assertEqual(out1, [])
        self.assertEqual(assistant.chat_brain.calls, 0, "首段非目标菜单不得提前进 LLM 抢按 1")
        self.assertEqual(participant.publish_dtmf.await_count, 0)
        self.assertTrue(any(name == "ivr_wait_more_menu" for name, _ in events))

        # Chunk 2: 商务询价请按2 → 0ms 规则直按 2，不调 LLM
        out2 = asyncio.run(_run_turn("商务询价请按2。"))
        self.assertEqual(out2, [])
        self.assertEqual(assistant.chat_brain.calls, 0)
        self.assertEqual([c.kwargs["digit"] for c in participant.publish_dtmf.await_args_list], ["2"])
        self.assertEqual(assistant.ivr.waited_non_target_chunks, 0)

    def test_watchdog_loop_suppressed_while_ivr_active(self) -> None:
        """IVR 转接等待（ivr.active == True）期间，SilenceWatchdog 不得轮询或触发 filler/check/giveup。"""
        import sys
        from pathlib import Path
        from unittest.mock import MagicMock

        root = Path(__file__).resolve().parents[2]
        agent_dir = str(root / "services" / "agent")
        if agent_dir not in sys.path:
            sys.path.insert(0, agent_dir)

        import services.agent.consultation_voice as cv
        from services.agent.consultation_voice import VoiceController

        events: list[tuple[str, dict]] = []
        journal = SimpleNamespace(emit=lambda name, payload=None: events.append((name, payload or {})))
        session = SimpleNamespace(generate_reply=MagicMock(), say=MagicMock())
        ctx = SimpleNamespace(room=None)
        ctrl = VoiceController(ctx, session, journal)

        wd = SimpleNamespace(
            poll=MagicMock(return_value="check"),
            silence_since=0.0,
            checks_total=0,
            note_wrapup=MagicMock(),
        )
        ctrl.silence_watchdog = wd
        nav = IvrNavigator()
        nav.active = True
        ctrl.assistant = SimpleNamespace(ivr=nav, _turn_id=lambda: 1, filler_pool=None)

        async def _run_while_ivr_active() -> None:
            task = asyncio.create_task(ctrl._watchdog_loop())
            await asyncio.sleep(0.05)
            ctrl.closed = True
            await task

        with patch.object(cv, "WATCHDOG_POLL_S", 0.01):
            asyncio.run(_run_while_ivr_active())

        self.assertEqual(wd.poll.call_count, 0, "ivr.active=True 时不得调用 wd.poll()")
        self.assertEqual(session.generate_reply.call_count, 0, "ivr.active=True 时不得触发看门狗发言")

        # 退出 IVR 后看门狗恢复正常轮询与触发
        ctrl.closed = False
        nav.active = False
        wd.poll.side_effect = ["check", None, None, None, None]

        async def _run_after_ivr_exit() -> None:
            task = asyncio.create_task(ctrl._watchdog_loop())
            await asyncio.sleep(0.05)
            ctrl.closed = True
            await task

        with patch.object(cv, "WATCHDOG_POLL_S", 0.01):
            asyncio.run(_run_after_ivr_exit())

        self.assertGreaterEqual(wd.poll.call_count, 1)
        self.assertEqual(session.generate_reply.call_count, 1)


class IvrCall9AndFallbackTests(unittest.TestCase):
    """TDD 回归：复现 Call #7/#8（雷赛按键超时）与 Call #9（西门子转回主菜单超时及购买咨询菜单）。"""

    def test_on_human_turn_resets_timer_and_menu_state_so_reentry_does_not_timeout(self) -> None:
        nav = IvrNavigator()
        ok1, _ = nav.validate_and_record("7", "订单支持请按7", reason="llm_choice", now=0.0)
        ok2, _ = nav.validate_and_record("2", "常规查询请按2", reason="llm_choice", now=10.0)
        self.assertTrue(ok1 and ok2)
        nav.fallback_used = True
        nav.stuck_rounds = 1
        nav.waited_non_target_chunks = 1

        self.assertTrue(nav.on_human_turn("喂你好，西门子订单支持，请问有什么帮您？"))
        self.assertFalse(nav.active)
        self.assertIsNone(nav.started_at)
        self.assertEqual(nav.stuck_rounds, 0)
        self.assertEqual(nav.last_menu_text, "")
        self.assertIsNone(nav.last_digits)
        self.assertIsNone(nav.last_press_at)
        self.assertEqual(nav.waited_non_target_chunks, 0)
        self.assertFalse(nav.fallback_used)
        # 单通累计按键数与历史保留
        self.assertEqual(nav.press_count, 2)
        self.assertEqual(len(nav.history), 2)

        # >45s 后回到主菜单不得触发 ivr_timeout
        ok_heard, err_heard = nav.note_menu_heard("购买及其他咨询请按五", now=60.0)
        self.assertTrue(ok_heard)
        self.assertIsNone(err_heard)
        ok3, d3 = nav.validate_and_record("5", "购买及其他咨询请按五", reason="rule_sales_menu", now=61.0)
        self.assertTrue(ok3)
        self.assertEqual(d3, "5")

    def test_rule_digits_recognizes_siemens_purchase_menu(self) -> None:
        nav = IvrNavigator()
        self.assertTrue(is_ivr_prompt("购买及其他咨询请按五"))
        self.assertEqual(nav.rule_digits("购买及其他咨询请按五"), ("5", "rule_sales_menu"))

    def test_is_ivr_key_timeout_and_alternate_dtmf_mode(self) -> None:
        from services.conversation.ivr import is_ivr_key_timeout

        self.assertTrue(is_ivr_key_timeout("按键超时。您好，欢迎致电雷赛智能客户服务中心，商务咨询请按1。"))
        self.assertTrue(is_ivr_key_timeout("未检测到按键，请重新输入。"))
        self.assertTrue(is_ivr_key_timeout("输入超时，请按1。"))
        self.assertTrue(is_ivr_key_timeout("您没有按键。"))
        self.assertTrue(is_ivr_key_timeout("没有收到您的按键。"))
        self.assertFalse(is_ivr_key_timeout("喂你好，请问有什么可以帮您？"))

        nav = IvrNavigator()
        self.assertEqual(nav.alternate_dtmf_mode("inband"), "rfc4733")
        self.assertTrue(nav.fallback_used)
        self.assertIsNone(nav.alternate_dtmf_mode("rfc4733"))

        nav2 = IvrNavigator()
        self.assertEqual(nav2.alternate_dtmf_mode("rfc4733"), "inband")
        self.assertIsNone(nav2.alternate_dtmf_mode("inband"))

    def test_llm_node_key_timeout_falls_back_to_rfc4733_once_and_stays_silent(self) -> None:
        import sys
        import time
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        agent_dir = str(root / "services" / "agent")
        if agent_dir not in sys.path:
            sys.path.insert(0, agent_dir)

        from services.agent.consultation_voice import ConsultationAssistant

        class _FakeItem:
            def __init__(self, role: str, text_content: str) -> None:
                self.role = role
                self.text_content = text_content
                self.content = [text_content]
                self.id = f"id-{role}-{len(text_content)}"
                self.interrupted = False

        class _FakeChatCtx:
            def __init__(self) -> None:
                self.items: list[_FakeItem] = [_FakeItem("system", "STATIC_HEAD")]

            def add_message(self, *, role: str, content: str) -> None:
                self.items.append(_FakeItem(role, content))

            def truncate(self, *, max_items: int) -> None:
                pass

        class _FakeBrain:
            def __init__(self) -> None:
                self.calls = 0

            async def stream(self, _req):
                self.calls += 1
                yield "不应在按键超时回退时开口"

        events: list[tuple[str, dict]] = []
        journal = SimpleNamespace(emit=lambda name, payload=None: events.append((name, payload or {})))
        participant = SimpleNamespace(publish_dtmf=AsyncMock())
        room = SimpleNamespace(local_participant=participant)
        ctrl = SimpleNamespace(
            finishing=False, closed=False, journal=journal, session=None,
            ctx=SimpleNamespace(room=room),
            force_close_after_farewell=AsyncMock(),
        )
        assistant = ConsultationAssistant(ctrl)
        assistant.chat_brain = _FakeBrain()

        # 模拟 70s 前已通过 inband 按下 "1"
        t_old = time.monotonic() - 70.0
        ok, _ = assistant.ivr.validate_and_record(
            "1", "您好，欢迎致电雷赛智能客户服务中心，商务咨询请按1。", reason="rule_sales_menu", now=t_old,
        )
        self.assertTrue(ok)

        async def _run_turn(user_text: str) -> list[str]:
            ctx = _FakeChatCtx()
            ctx.add_message(role="user", content=user_text)
            return [c async for c in assistant.llm_node(ctx, tools=[], model_settings=None)]

        timeout_prompt = "按键超时。您好，欢迎致电雷赛智能客户服务中心，商务咨询请按1。"
        with patch.dict(os.environ, {"VOICE_DTMF_MODE": "inband"}):
            out1 = asyncio.run(_run_turn(timeout_prompt))
            self.assertEqual(out1, [], "按键超时回退时必须保持静默")
            self.assertEqual(assistant.chat_brain.calls, 0, "按键超时回退时不得调用主脑")
            self.assertEqual(participant.publish_dtmf.await_count, 1)
            self.assertEqual(participant.publish_dtmf.await_args_list[0].kwargs, {"code": 1, "digit": "1"})
            fb_events = [p for name, p in events if name == "dtmf_sent" and p.get("reason") == "key_timeout_fallback"]
            self.assertEqual(len(fb_events), 1)
            self.assertEqual(fb_events[0]["mode"], "rfc4733")
            self.assertEqual(fb_events[0]["digits"], "1")

            # 第二次收到按键超时不得再次触发回退
            out2 = asyncio.run(_run_turn(timeout_prompt))
            self.assertEqual(out2, [])
            self.assertEqual(participant.publish_dtmf.await_count, 1)
            fb_events_2 = [p for name, p in events if name == "dtmf_sent" and p.get("reason") == "key_timeout_fallback"]
            self.assertEqual(len(fb_events_2), 1)


if __name__ == "__main__":
    unittest.main()
