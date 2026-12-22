"""第一轮精简改造：短话轮跳过提取、三步开场跳步、纯事实快照。"""
from __future__ import annotations

import unittest

from services.ledger.goal_manager.ledger import GoalLedger
from services.ledger.goal_manager.reducer import StateReducer
from services.ledger.goal_manager.snapshot import render_chat_brain_facts
from services.task.main_agent import compile_call_tasks, parse_requirement_universal
from services.conversation.rules import (
    is_pure_backchannel,
    should_skip_extraction,
)


def _ledger_with_quoted_rent():
    intake = parse_requirement_universal(
        "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价："
        "每档分别问有没有现货、供货时间、月租、半年租、年租（含税）和售后服务，不核对详细硬件参数。",
        mode="offline",
    )
    task = compile_call_tasks(intake.spec)[0]
    ledger = GoalLedger.from_call_task(task)
    StateReducer.apply_batch(ledger, [
        __import__("services.task.schemas", fromlist=["GoalEvent"]).GoalEvent(
            offer_id="low_spec", field_id="monthly_rent",
            event_type=__import__("services.task.schemas", fromlist=["GoalEventType"]).GoalEventType.FIELD_OBSERVED,
            value=1000, evidence="4070月租1000含税", turn_id=1,
        ),
    ])
    return ledger, task


class ShortTurnRulesTests(unittest.TestCase):
    """短话轮规则：≤4 字且无数字的口癖不提取；连喂阶梯由 TurnPolicyEngine 承担（见 test_conversation_rules）。

    （旧 HalloEchoGate 合并器随 llm_node_legacy 于 2026-12-22 删除。）
    """

    def test_skip_extraction_on_short_backchannel(self) -> None:
        self.assertTrue(should_skip_extraction("喂"))
        self.assertTrue(should_skip_extraction("嗯。"))
        self.assertFalse(should_skip_extraction("4070有2台现货"))
        self.assertFalse(should_skip_extraction("月租1000"))

    def test_chat_brain_prompt_has_no_line_diagnosis_bait(self) -> None:
        """prompt 层不得再含「线路确认/信号」诱导词（防小模型条件反射复读）。"""
        from services.task.main_agent import parse_requirement_universal
        from services.conversation.prompt_builder import build_chat_brain_prompt

        intake = parse_requirement_universal(
            "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价，问现货和月租。",
            mode="offline",
        )
        prompt = build_chat_brain_prompt(compile_call_tasks(intake.spec)[0])
        for banned in ("确认线路", "15字", "信号好像", "换个手机"):
            self.assertNotIn(banned, prompt, banned)


class OpeningSkipTests(unittest.TestCase):
    """R8：chat brain 模板 100% 由 CallTaskSpec 驱动（目标/供应商/身份动态渲染）。"""

    def test_prompt_has_dynamic_skip_and_no_ai_ad(self) -> None:
        from services.task.main_agent import compile_call_tasks, parse_requirement_universal
        from services.conversation.prompt_builder import build_chat_brain_prompt

        intake = parse_requirement_universal(
            "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价，问现货和月租。",
            mode="offline",
        )
        prompt = build_chat_brain_prompt(compile_call_tasks(intake.spec)[0])
        self.assertIn("深圳觅拓机器人采购这边", prompt, "buyer_identity 动态渲染")
        self.assertIn("优易电脑租赁", prompt, "供应商短名动态渲染")
        self.assertIn("低配版", prompt, "标的动态渲染")


class PureFactsSnapshotTests(unittest.TestCase):
    """验收③：decoupled 只读快照是纯事实，无任何指令残留。"""

    def test_facts_snapshot_contains_values_and_no_directives(self) -> None:
        ledger, task = _ledger_with_quoted_rent()
        out = render_chat_brain_facts(ledger, task)
        self.assertIn("1000", out, "已确认报价必须出现")
        self.assertIn("已确认", out)
        for banned in ("建议焦点", "必须问", "两档一起问", "下一句"):
            self.assertNotIn(banned, out, f"只读快照严禁指令词：{banned}")

    def test_facts_snapshot_signature_takes_no_directive(self) -> None:
        # 签名级防回归：只吃 (ledger, call_task, caution_note)，没有 directive/焦点参数位。
        # FR-007（Phase 1 计划 1.3）：caution_note 是护栏红线提醒的唯一位参，缺省不改变旧输出。
        import inspect
        sig = inspect.signature(render_chat_brain_facts)
        self.assertEqual(list(sig.parameters), ["ledger", "call_task", "caution_note"])
        self.assertIsNone(sig.parameters["caution_note"].default)

    def test_backchannel_classifier(self) -> None:
        self.assertTrue(is_pure_backchannel("喂喂喂"))
        self.assertTrue(is_pure_backchannel("嗯。"))
        self.assertFalse(is_pure_backchannel("喂，你是哪家的？"))
        self.assertFalse(is_pure_backchannel(""))


if __name__ == "__main__":
    unittest.main()
