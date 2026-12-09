"""M10 tests: PromptConfig declarative talk-track, llm_driven 3-line note, end_call tool."""
from __future__ import annotations

import asyncio
import unittest
from pathlib import Path

from services.inquiry.main_agent import compile_call_tasks, parse_requirement_universal
from services.inquiry.phone_agent import HeuristicRuleExtractor, PhoneSessionCore
from services.inquiry.phone_agent.prompt_builder import build_agent_b_system_prompt
from services.inquiry.schemas import (
    CallTaskSpec,
    PromptConfig,
    PromptQuestionItem,
)

ROOT = Path(__file__).resolve().parents[2]
CONSULTATION_VOICE_PY = ROOT / "services/agent/consultation_voice.py"
ADAPTER_PY = ROOT / "services/inquiry/channels/livekit_adapter.py"

DUAL_REQUEST = (
    "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价："
    "每档分别问有没有现货、供货时间、月租、半年租、年租（含税）和售后服务。"
)


def _dual_core(**overrides) -> PhoneSessionCore:
    spec = parse_requirement_universal(DUAL_REQUEST, mode="offline").spec
    for key, value in overrides.items():
        setattr(spec, key, value)
    return PhoneSessionCore(compile_call_tasks(spec)[0], extractor=HeuristicRuleExtractor())


class M10PromptConfigSchemaTests(unittest.TestCase):
    def test_dual_profile_carries_default_config(self) -> None:
        spec = parse_requirement_universal(DUAL_REQUEST, mode="offline").spec
        cfg = spec.prompt_config
        self.assertIsNotNone(cfg)
        assert cfg is not None
        self.assertEqual(cfg.decision_mode, "llm_driven")
        self.assertIn("工作站出租吗", cfg.opening_template)
        self.assertGreaterEqual(len(cfg.style_rules), 3)
        self.assertGreaterEqual(len(cfg.contingency_rules), 5)
        ids = {q.id for q in cfg.question_items}
        self.assertIn("stock_status", ids)
        self.assertIn("annual_rent", ids)

    def test_prompt_config_overrides_default_opening(self) -> None:
        spec = parse_requirement_universal(DUAL_REQUEST, mode="offline").spec
        task = compile_call_tasks(spec)[0]
        prompt = build_agent_b_system_prompt(task)
        self.assertIn("工作站出租吗", prompt)
        self.assertIn("优易电脑租赁（深圳）有限公司", prompt, "供应商名必须渲染进系统提示")
        self.assertNotIn("{supplier_name}", prompt)

    def test_disabled_question_never_rendered_as_ask(self) -> None:
        spec = parse_requirement_universal(DUAL_REQUEST, mode="offline").spec
        for q in spec.prompt_config.question_items:
            if q.id == "after_sales":
                q.enabled = False
        prompt = build_agent_b_system_prompt(compile_call_tasks(spec)[0])
        self.assertIn("用户已关闭，不要问：售后服务", prompt)
        # 关闭项不应再以「参考问法」形式出现
        self.assertNotIn("（参考问法：坏件怎么换", prompt)

    def test_legacy_tasks_without_config_keep_default_behaviour(self) -> None:
        old = parse_requirement_universal("帮我找深圳能租4070和4090工作站的供应商", mode="offline")
        self.assertIsNone(old.spec.prompt_config)
        prompt = build_agent_b_system_prompt(compile_call_tasks(old.spec)[0])
        self.assertNotIn("工作站出租吗", prompt)
        self.assertIn("【说话方式】", prompt)

    def test_call_task_spec_accepts_and_roundtrips_config(self) -> None:
        cfg = PromptConfig(
            opening_template="hi {supplier_name}",
            question_items=[PromptQuestionItem(id="stock_status", label="现货", enabled=False)],
        )
        intake = parse_requirement_universal(DUAL_REQUEST, mode="offline")
        intake.spec.prompt_config = cfg
        task = compile_call_tasks(intake.spec)[0]
        self.assertEqual(task.prompt_config.is_enabled("stock_status"), False)


class M10LlmDrivenNoteTests(unittest.TestCase):
    def test_note_is_exactly_three_lines_without_commands(self) -> None:
        core = _dual_core()
        note = core.pop_context_injection(force=True)
        lines = note.strip().splitlines()
        self.assertEqual(len(lines), 3, f"小纸条必须严格 3 行：{lines}")
        self.assertTrue(lines[0].startswith("已获取："))
        self.assertTrue(lines[1].startswith("还缺："))
        self.assertIn("end_call", lines[2])
        # 不含命令式逐题强推（strict_selector 专属文案）
        self.assertNotIn("本轮建议焦点", note)
        self.assertNotIn("两档一起问", note)

    def test_disabled_question_disappears_from_missing_line(self) -> None:
        spec = parse_requirement_universal(DUAL_REQUEST, mode="offline").spec
        for q in spec.prompt_config.question_items:
            if q.id == "after_sales":
                q.enabled = False
        core = PhoneSessionCore(compile_call_tasks(spec)[0], extractor=HeuristicRuleExtractor())
        note = core.pop_context_injection(force=True)
        self.assertNotIn("售后服务", note, "取消勾选的问题不得出现在缺项小纸条")

    def test_answered_question_moves_to_got_line(self) -> None:
        core = _dual_core()

        async def _run():
            core.apply_instant_turn("可以租，低配月租1100含税", remaining_seconds=180)
            await core.extract_and_reduce()

        asyncio.run(_run())
        note = core.pop_context_injection(remaining_seconds=180)
        got_line = note.splitlines()[0]
        self.assertIn("月租（两档）", got_line)
        self.assertNotIn("月租（两档）", note.splitlines()[1])

    def test_strict_selector_mode_keeps_legacy_directive_rendering(self) -> None:
        spec = parse_requirement_universal(DUAL_REQUEST, mode="offline").spec
        spec.prompt_config.decision_mode = "strict_selector"
        core = PhoneSessionCore(compile_call_tasks(spec)[0], extractor=HeuristicRuleExtractor())
        note = core.pop_context_injection(force=True)
        self.assertIn("本轮建议焦点", note, "strict_selector 保持原 Tier 渲染")
        self.assertNotIn("end_call", note)


class M10EndCallToolTests(unittest.TestCase):
    def test_end_call_tool_registered_with_force_close_chain(self) -> None:
        """行为断言（Phase 1 计划 1.9：删除切源码执行写法）：
        end_call / finish_consultation 必须注册在真实工具表里，
        且 force_close_after_farewell → close_room → before_close 先落库再 closed。"""
        from types import SimpleNamespace

        from services.agent.consultation_voice import ConsultationAssistant, VoiceController

        assistant = ConsultationAssistant(SimpleNamespace(finishing=False, closed=False, journal=None, session=None))
        tool_names = {t.info.name for t in assistant.tools}
        self.assertIn("end_call", tool_names, "ConsultationAssistant 必须注册 end_call 工具")
        self.assertIn("finish_consultation", tool_names, "ConsultationAssistant 必须注册 finish_consultation 工具")
        # end_call → force_close_after_farewell → close_room → before_close（先落库）
        order: list[str] = []

        class StubJournal:
            def emit(self, action, payload=None):
                order.append(f"emit:{action}")

            async def flush(self):
                order.append("flush")

        ctrl = VoiceController(
            SimpleNamespace(
                api=SimpleNamespace(room=SimpleNamespace(delete_room=lambda req: None)),
                room=None,
            ),
            SimpleNamespace(shutdown=lambda **kw: None),
            StubJournal(),
        )

        async def hook():
            order.append("before_close")

        ctrl.before_close = hook
        asyncio.run(ctrl.force_close_after_farewell(delay_seconds=0.0))
        self.assertLess(
            order.index("before_close"), order.index("emit:closed"),
            "挂断链路必须先跑 before_close（写 v2_call_result）再发 closed",
        )

    def test_livekit_adapter_uses_core_injection_path(self) -> None:
        source = ADAPTER_PY.read_text(encoding="utf-8")
        self.assertIn("pop_progress", source, "adapter 每轮经 core.pop_context_injection 注入")

    def test_force_close_flushes_result_before_closed_order(self) -> None:
        source = CONSULTATION_VOICE_PY.read_text(encoding="utf-8")
        force_idx = source.index("async def force_close_after_farewell")
        close_idx = source.index("async def close_room", force_idx)
        segment = source[close_idx : close_idx + 500]
        self.assertLess(segment.index("run_before_close"), segment.index("emit('closed'"))


if __name__ == "__main__":
    unittest.main()
