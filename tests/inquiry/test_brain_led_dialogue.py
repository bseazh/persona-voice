"""brain-led 第 1 步行为测试（1.3–1.11）：开关打开时的新行为。

原则（spec D10 / A13）：开关关着的行为由既有测试钉住（一个不变）；这里
全部在 VOICE_BRAIN_LED=1 下跑，钉新行为——档案准则渲染、通话情况消息、
状态类准则、软截断停用、护栏三条不再提示主脑、账本触发收尾取消、
prompt_version 换新。一律走接口，不读源码。
"""
from __future__ import annotations

import asyncio
import os
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "services" / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from services.conversation.context import build_turn_context, render_situation_message  # noqa: E402
from services.conversation.prompt_builder import build_chat_brain_prompt  # noqa: E402
from services.conversation.rules import (  # noqa: E402
    BRAIN_LED_PROMPT_VERSION,
    RULES,
    TurnPolicyEngine,
    brain_led_enabled,
)
from services.conversation.rules import WRAPUP_MARGIN_S  # noqa: E402
from services.conversation.turn import (  # noqa: E402
    prepare_brain_led_messages,
    run_turn,
)
from services.ledger.goal_manager import GoalLedger  # noqa: E402
from services.ledger.goal_manager.snapshot import render_call_situation  # noqa: E402
from services.ledger.phone_agent import HeuristicRuleExtractor, PhoneSessionCore  # noqa: E402
from services.task.main_agent import compile_call_tasks, load_profile  # noqa: E402
from services.task.schemas import HangupReason  # noqa: E402


@contextmanager
def brain_led_on():
    with patch.dict(os.environ, {"VOICE_BRAIN_LED": "1", "INQUIRY_DECOUPLED_CHAT": "1"}):
        yield


def _task():
    return compile_call_tasks(load_profile("workstation_rental_dual"))[0]


def _core(with_caution: str | None = None) -> PhoneSessionCore:
    core = PhoneSessionCore(_task(), extractor=HeuristicRuleExtractor())
    core.note_agent_turn("喂您好，是智租那边吧？")
    if with_caution:
        core.last_caution_note = with_caution
    return core


class FakeBrain:
    def __init__(self, reply: str = "低配月租一千一。") -> None:
        self.reply_text = reply
        self.calls = 0

    async def reply(self, core, directive, snapshot):
        self.calls += 1
        return self.reply_text, None


class SwitchTest(unittest.TestCase):
    def test_default_off(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VOICE_BRAIN_LED", None)
            self.assertFalse(brain_led_enabled())
            self.assertEqual(os.getenv("PROMPT_VERSION", "decoupled-chat-v1"), "decoupled-chat-v1")

    def test_prompt_version_constant(self) -> None:
        self.assertEqual(BRAIN_LED_PROMPT_VERSION, "brain-led-v1")

    def test_rule_registry_is_nine_entries(self) -> None:
        """1.10：清单按开关打开后的样子记，R-04 移除后 10 条变 9 条。"""
        self.assertEqual(len(RULES), 9)
        self.assertNotIn("R-04", [r["id"] for r in RULES])


class PromptRenderingTests(unittest.TestCase):
    def test_on_prompt_uses_profile_guidelines(self) -> None:
        task = _task()
        with brain_led_on():
            prompt = build_chat_brain_prompt(task)
        self.assertNotIn("【真人电话沟通准则】", prompt, "开关打开不得再出写死的 9 条规则")
        self.assertIn("【通话准则】", prompt)
        self.assertIn("先直接回答再顺势往下说", prompt, "档案准则进了输入")
        self.assertIn("偏好：闲聊点到为止", prompt)
        # 静态头（身份/标的/底牌/底线）与开关关着逐字相同（整通不变）。
        off_prompt = build_chat_brain_prompt(task)
        self.assertTrue(off_prompt.startswith(prompt.split("\n\n偏好：")[0].rsplit("\n", 1)[0]))

    def test_on_prompt_without_declared_guidelines_hides_default_rules(self) -> None:
        """A14：档案没声明准则时只带内容/偏好/红线，不另藏一套默认准则。"""
        task = _task()
        task.prompt_config.guidelines = []
        with brain_led_on():
            prompt = build_chat_brain_prompt(task)
        self.assertNotIn("【真人电话沟通准则】", prompt)
        self.assertNotIn("【通话准则】", prompt)
        self.assertIn("偏好：", prompt)
        self.assertIn("沟通底线：", prompt, "红线保留")

    def test_off_prompt_untouched(self) -> None:
        with patch.dict(os.environ, {"VOICE_BRAIN_LED": "0"}):
            prompt = build_chat_brain_prompt(_task())
        self.assertIn("【真人电话沟通准则】", prompt)
        self.assertNotIn("【通话准则】", prompt)


class SituationMessageTests(unittest.TestCase):
    def test_situation_reports_facts_and_progress(self) -> None:
        """上下文收敛（K4）：只报事实——已记到、账本记到第几句、进度；缺项清单已删。"""
        core = _core()
        core.ledger.last_event_turn = 2
        with brain_led_on():
            message = render_situation_message(core, remaining_seconds=550.0, limit_seconds=600.0)
        self.assertIsNotNone(message)
        self.assertTrue(message.startswith("【通话情况】"))
        self.assertIn("账本记到第 2 句", message)
        self.assertIn("进度：已通话 0 分 50 秒，上限 10 分钟", message)
        self.assertNotIn("还没聊到", message, "缺项清单已删（K4）")
        self.assertNotIn("还没问到", message, "待办式说法不得出现")
        self.assertNotIn("线索状态", message, "场景句行不再写死在代码输出里")
        self.assertNotIn("我方底牌", message, "底牌在整通不变的静态头里")
        self.assertNotIn("通话状态", message, "N6：护栏结论行不再送给主脑")
        self.assertNotIn("建议焦点", message)
        self.assertNotIn("必须", message)

    def test_situation_merges_duplicate_labels(self) -> None:
        """1.4：「月租；月租」这类两档重复必须合并（D4），不能原样罗列。

        K4 后「已记下」行沿用同一份去重（_dedup_labels）：把两个目标记成已答，
        断言合并后的已记到行不重复。
        """
        from services.ledger.goal_manager.ledger import GoalStatus
        from services.ledger.goal_manager.snapshot import _dedup_labels

        self.assertEqual(_dedup_labels(["月租", "月租", "半年租", "月租"]), ["月租", "半年租"])
        core = _core()
        answered = [g for g in core.ledger.goals.values()][:2]
        for goal, value in zip(answered, ("一千一", "两千三")):
            goal.status = GoalStatus.ANSWERED
            goal.value = value
        with brain_led_on():
            message = render_situation_message(core)
        recorded = next(
            (line for line in (message or "").split("\n") if line.startswith("已记下：")), ""
        )
        self.assertTrue(recorded, "已记到行必须存在（事实口径）")
        labels = [item.strip() for item in recorded[len("已记下："):].split("；")]
        self.assertEqual(len(labels), len(set(labels)), "重复项必须合并")

    def test_off_situation_returns_none(self) -> None:
        with patch.dict(os.environ, {"VOICE_BRAIN_LED": "0"}):
            self.assertIsNone(render_situation_message(_core()))

    def test_guardrail_caution_still_reaches_situation(self) -> None:
        """1.5：预算/定金两条红线提醒保留；三条结论行不出现。"""
        core = _core(with_caution="安全红线：对方询问预算，严禁透露")
        with brain_led_on():
            message = render_situation_message(core)
        self.assertIn("红线提醒", message)
        self.assertIn("严禁透露", message)

    def test_situation_and_state_guideline_fit_per_turn_budget(self) -> None:
        """spec D1：每轮变 ≤ 400 字 = 通话情况（最坏带红线提醒，实测 ≤290）
        + 单条状态准则（interrupted 带播出原文附录最坏 ≤110，附录封顶 40 字）。"""
        core = _core(with_caution="安全红线：对方询问预算或他家报价，严禁透露任何预算或别家价格，请对方报实在行情即可。")
        with brain_led_on():
            message = render_situation_message(core, remaining_seconds=100.0, limit_seconds=600.0)
        self.assertLessEqual(len(message or ""), 290, f"通话情况过长：{len(message or '')} 字")
        task = _task()
        from services.conversation.turn import guideline_message_for

        for state in ("opening", "interrupted", "silent", "thinking", "time_low"):
            line = guideline_message_for(task, state, played_text="低" * 40)
            if line:
                self.assertLessEqual(len(line), 110, f"{state} 准则过长：{len(line)} 字")
        worst_sum = len(message or "") + len(guideline_message_for(task, "interrupted", played_text="低" * 40) or "")
        self.assertLessEqual(worst_sum, 400, f"每轮变合计超预算：{worst_sum} 字")


class GuidelineMessageTests(unittest.TestCase):
    def test_prepare_returns_guideline_by_state(self) -> None:
        core = _core()
        policy = TurnPolicyEngine(supplier_short="智租")
        with brain_led_on():
            situation, guideline = prepare_brain_led_messages(core, policy=policy)
        self.assertIsNotNone(guideline, "开场未说 → opening 准则")
        self.assertIn("先把来意", guideline)
        self.assertIsNotNone(situation)

    def test_prepare_interrupted_state_carries_played_text(self) -> None:
        core = _core()
        core.note_agent_turn("低配月租一千一含税（被打断，后半句对方没听到）")
        policy = TurnPolicyEngine(supplier_short="智租")
        policy.mark_opening_delivered()
        policy.interruption_streak = 1
        with brain_led_on():
            _, guideline = prepare_brain_led_messages(core, policy=policy)
        self.assertIn("你上一句只说到：「低配月租一千一含税」", guideline, "附播到哪（D2）")
        self.assertIn("绝不重念开场白", guideline)

    def test_prepare_time_low_beats_other_states(self) -> None:
        core = _core()
        policy = TurnPolicyEngine(supplier_short="智租")  # opening 未说
        with brain_led_on():
            _, guideline = prepare_brain_led_messages(core, policy=policy, time_low=True)
        self.assertIn("现在收尾", guideline, "time_low 最急，优先于 opening")

    def test_prepare_off_returns_none(self) -> None:
        with patch.dict(os.environ, {"VOICE_BRAIN_LED": "0", "INQUIRY_DECOUPLED_CHAT": "1"}):
            situation, guideline = prepare_brain_led_messages(_core(), policy=TurnPolicyEngine())
        self.assertIsNone(situation)
        self.assertIsNone(guideline)

    def test_time_low_margin_constant(self) -> None:
        self.assertEqual(WRAPUP_MARGIN_S, 40.0)

    def test_turn_context_includes_on_messages(self) -> None:
        """统一侧：准备段写进 core 后，build_turn_context 带出通话情况；
        正常轮（已开场、没被打断）不带状态准则。"""
        core = _core()
        policy = TurnPolicyEngine(supplier_short="智租")
        policy.mark_opening_delivered()
        with brain_led_on():
            situation, guideline = prepare_brain_led_messages(core, policy=policy)
            core.turn_situation, core.turn_guideline = situation, guideline
            request = build_turn_context(core)
        contents = [m["content"] for m in request.messages]
        self.assertTrue(any(c.startswith("【通话情况】") for c in contents))
        self.assertIsNone(guideline, "正常轮不带状态类准则")
        self.assertFalse(
            any(c.startswith("当前已确认事实") for c in contents),
            "开关打开后旧事实快照不再出现",
        )
        self.assertNotIn("严禁重复", "".join(contents), "复读反例通路独立于本轮准则")


class RunTurnBehaviorTests(unittest.TestCase):
    def test_on_soft_cut_disabled(self) -> None:
        """1.7/N5：开关打开不再做被打断后的软截断，回复保持原样。"""
        core = _core()
        brain = FakeBrain(reply="低配一千一一个月含税，高配两千一，押金另外算一个月，明天就能送到深圳现场。")
        policy = TurnPolicyEngine(supplier_short="智租")
        policy.mark_opening_delivered()
        with brain_led_on():
            outcome = asyncio.run(run_turn(
                core, brain, policy=policy, user_text="你先说月租",
                mode="concurrent", postprocess=True, interruption_streak=1,
            ))
        self.assertEqual(len(outcome.reply), len(brain.reply_text), "开关打开不得软截断")

    def test_off_soft_cut_kept(self) -> None:
        core = _core()
        brain = FakeBrain(reply="低配一千一一个月含税，高配两千一，押金另外算一个月，明天就能送到深圳现场。")
        policy = TurnPolicyEngine(supplier_short="智租")
        policy.mark_opening_delivered()
        with patch.dict(os.environ, {"VOICE_BRAIN_LED": "0", "INQUIRY_DECOUPLED_CHAT": "1"}):
            outcome = asyncio.run(run_turn(
                core, brain, policy=policy, user_text="你先说月租",
                mode="concurrent", postprocess=True, interruption_streak=1,
            ))
        self.assertLess(len(outcome.reply), len(brain.reply_text), "开关关着软截断保持原样")

    def test_on_r04_directive_not_injected(self) -> None:
        policy = TurnPolicyEngine(supplier_short="智租")
        policy.mark_opening_delivered()
        policy.interruption_streak = 2
        with brain_led_on():
            plan_decision = policy.evaluate_user_turn("你先说月租")
        self.assertIsNone(plan_decision.interruption_directive, "R-04 开关打开时由准则承担")
        policy2 = TurnPolicyEngine(supplier_short="智租")
        policy2.mark_opening_delivered()
        policy2.interruption_streak = 2
        with patch.dict(os.environ, {"VOICE_BRAIN_LED": "0"}):
            off_decision = policy2.evaluate_user_turn("你先说月租")
        self.assertIsNotNone(off_decision.interruption_directive, "开关关着让话指令保持原样")

    def test_on_brain_sees_situation_and_guideline(self) -> None:
        """1.3：开关打开时 run_turn 的准备段把通话情况写进 core，主脑经
        build_turn_context 看得到；被插入打断时带 on=interrupted 准则。"""
        core = _core()
        brain = FakeBrain()
        policy = TurnPolicyEngine(supplier_short="智租")
        with brain_led_on():
            outcome = asyncio.run(run_turn(
                core, brain, policy=policy, user_text="低配月租多少",
                mode="concurrent", postprocess=True,
            ))
        self.assertEqual(outcome.action, "llm")
        with brain_led_on():
            request = build_turn_context(core)
        contents = [m["content"] for m in request.messages if m["role"] == "system"]
        self.assertTrue(any(c.startswith("【通话情况】") for c in contents))

        # 被打断的轮次带 on=interrupted 准则（开场未说的 opening 准则由
        # GuidelineMessageTests 直驱覆盖；plan_turn 对实质首声会标记已开场，
        # 这是第 1 步保持的原判据，2.1 才改）。
        core2 = _core()
        policy2 = TurnPolicyEngine(supplier_short="智租")
        policy2.mark_opening_delivered()
        policy2.interruption_streak = 1
        with brain_led_on():
            asyncio.run(run_turn(
                core2, brain, policy=policy2, user_text="你先说月租",
                mode="concurrent", postprocess=True, interruption_streak=1,
            ))
            request2 = build_turn_context(core2)
        contents2 = [m["content"] for m in request2.messages if m["role"] == "system"]
        self.assertTrue(
            any(c.startswith("【本轮准则】") and "绝不重念开场白" in c for c in contents2),
            "被打断的轮次带 interrupted 准则",
        )


class LedgerWrapupRemovedTests(unittest.TestCase):
    def _state(self) -> "LiveSessionState":
        from services.conversation.live_session import LiveSessionState

        task = _task()
        ledger = GoalLedger.from_call_task(task)
        import time as _time

        return LiveSessionState(
            call_task=task.model_dump(), ledger=ledger.model_dump(),
            started_at=_time.time() - 8.0, mode="live",
        )

    def test_on_ledger_hard_hangup_no_canned_farewell(self) -> None:
        """1.6/N2：开关打开时打错号不再回固定告别语、不再强制收尾——主脑照常回话，
        账本照旧记下 CALL_REJECTED（记账不动，取消的只是强制路径）。

        替身主脑不读 directive（真主脑的语义）：DeterministicDemoResponder 自带
        hard_hangup 告别分支，用它测不出「主脑是否被账本压掉」。"""
        from services.conversation.live_session import drive_turn

        calls: list[tuple[str, str]] = []

        class DirectiveBlindResponder:
            call_count = 0

            async def reply(self, core, directive, snapshot):
                type(self).call_count += 1
                calls.append((directive.action if directive else "", "好的，明白您这边的情况。"))
                return "好的，明白您这边的情况。", None

        with patch.dict(os.environ, {"VOICE_BRAIN_LED": "1", "INQUIRY_DECOUPLED_CHAT": "1"}), \
                patch("services.conversation.live_session._build_responder", return_value=DirectiveBlindResponder()), \
                patch("services.conversation.live_session._build_extractor", return_value=HeuristicRuleExtractor()):
            result = asyncio.run(drive_turn(self._state(), "你打错了，我们不是这家公司"))
        self.assertEqual(result["agent_reply"], "好的，明白您这边的情况。", "主脑照常回话，不被账本压掉")
        self.assertTrue(calls, "主脑确实被调用")
        # 账本照旧记（记账不动）：CALL_REJECTED 已进账本，挂断原因可查。
        self.assertEqual(result["hangup_reason"], "wrong_number", "记账侧不受开关影响")

    def test_off_ledger_hard_hangup_keeps_farewell(self) -> None:
        """开关关着：打错号仍走固定告别语，主脑不被调用（原路径，A13 保留）。"""
        from services.conversation.live_session import drive_turn
        from services.conversation.text_sim import DeterministicDemoResponder

        with patch.dict(os.environ, {"VOICE_BRAIN_LED": "0", "INQUIRY_DECOUPLED_CHAT": "1"}), \
                patch("services.conversation.live_session._build_responder", return_value=DeterministicDemoResponder()), \
                patch("services.conversation.live_session._build_extractor", return_value=HeuristicRuleExtractor()):
            result = asyncio.run(drive_turn(self._state(), "你打错了，我们不是这家公司"))
        self.assertEqual(result["agent_reply"], "不好意思打扰您了，祝您工作顺利，再见。", "开关关着保持原样")

    def test_wrapup_instructions_on_is_short(self) -> None:
        from consultation_voice import VoiceController

        controller = SimpleNamespace(orchestrator=None)
        with brain_led_on():
            text = VoiceController.wrapup_instructions(controller, operator_end=False)
        self.assertNotIn("逐项复述", text, "1.9：不再替主脑规定复述内容")
        self.assertIn("现在收尾", text)


class GuardrailNoteTests(unittest.TestCase):
    def test_three_judgments_not_sent_when_on(self) -> None:
        """1.5/N6：打错号/明确拒绝/不匹配照旧记账，但不再给主脑提示。"""
        from services.ledger.phone_agent.guardrails import check_instant_guardrails

        guardrails = _task().guardrails
        with brain_led_on():
            wrong = check_instant_guardrails("你打错了", 1, guardrails)
            reject = check_instant_guardrails("不需要了别再打了", 1, guardrails)
            not_matched = check_instant_guardrails("我们只卖不租", 1, guardrails)
        self.assertTrue(wrong.instant_events and wrong.caution_note is None)
        self.assertTrue(reject.instant_events and reject.caution_note is None)
        self.assertTrue(not_matched.instant_events and not_matched.caution_note is None)

    def test_budget_note_generic_wording_when_on(self) -> None:
        from services.ledger.phone_agent.guardrails import check_instant_guardrails

        guardrails = _task().guardrails
        with brain_led_on():
            probe = check_instant_guardrails("你预算多少", 1, guardrails)
        self.assertTrue(probe.budget_probed)
        self.assertIn("报实在行情", probe.caution_note)
        self.assertNotIn("按配置如实报价", probe.caution_note, "场景措辞换通用说法")


if __name__ == "__main__":
    unittest.main()
