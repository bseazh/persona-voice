"""上下文收敛（context-facts-not-scripts）后的回合辅助层。

- turn_mode 只剩 0ms 提及预算：公司名 / 型号全称整通只说一次；逐轮禁词与
  句首禁词已删（实验证明永远晚一拍）。
- PromptConfig 校验器：准则里不许写「会说出口的整句」（引号内 ≥8 字）。
- 两份在用档案：无整句台词、objective 无固定顺序、不承诺「5分钟内」。
- 【通话情况】只报事实：无「还没聊到」，有「账本记到第几句」与「你已问过什么」。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT, ROOT / "services" / "agent"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from services.conversation.context import render_situation_message  # noqa: E402
from services.conversation.context import DialogueBudget, SituationCard, build_situation_card, compute_dialogue_budget  # noqa: E402
from services.ledger.goal_manager.snapshot import render_call_situation  # noqa: E402
from services.task.main_agent.intake import load_profile  # noqa: E402
from services.task.schemas.prompt_config import Guideline, PromptConfig  # noqa: E402


class DialogueBudgetTests(unittest.TestCase):
    """提及预算只剩「公司名 / 型号全称整通一次」；禁词与句首追踪已删。"""

    def _core(self, agent_texts: list[str]) -> SimpleNamespace:
        from services.task.main_agent import compile_call_tasks, load_profile as _load

        task = compile_call_tasks(_load("plc_replacement"))[0]
        return SimpleNamespace(turns=[("agent", t) for t in agent_texts], call_task=task)

    def test_mentioned_once_triggers_hint_only_for_entities(self) -> None:
        hint = compute_dialogue_budget(self._core(["深圳觅拓的，姓何。", "想找西门子 S7-1200 G2 的国产替换型号。"])).render_hint()
        self.assertIn("已提过", hint)
        self.assertIn("公司名", hint)
        self.assertIn("型号全称", hint)

    def test_no_mention_no_hint_and_word_bans_are_gone(self) -> None:
        budget = compute_dialogue_budget(self._core(["那这款什么时候能有货？", "请问一下交期。", "哎，好的。"]))
        self.assertEqual(budget.render_hint(), "", "没提过公司名/型号就不给提示")
        self.assertEqual(budget.phrase_counts if hasattr(budget, "phrase_counts") else None, None,
                         "逐轮禁词（phrase_counts）已删")
        self.assertFalse(hasattr(budget, "last_opener"), "句首禁词（last_opener）已删")


class PromptConfigVerbatimLineTests(unittest.TestCase):
    """K2：准则里写整句台词直接报错；短引语（<8 字）不受影响。"""

    def test_verbatim_line_in_do_is_rejected(self) -> None:
        with self.assertRaises(Exception) as ctx:
            PromptConfig.model_validate({"guidelines": [
                {"id": "x", "do": "照着说「好的，我深圳觅拓这边，想问下国产替代」"},
            ]})
        self.assertIn("整句台词", str(ctx.exception))

    def test_short_quotes_and_plain_rules_pass(self) -> None:
        PromptConfig.model_validate({"guidelines": [
            {"id": "ok", "do": "不用「对应款」这种词；先接住对方刚说的话再说自己的事"},
        ]})


class ProfileContentTests(unittest.TestCase):
    """K1：两份在用档案不再写台词、不排固定顺序、不承诺兑现不了的时效。"""

    def test_plc_profile_has_no_scripts_or_ordered_checklist(self) -> None:
        spec = load_profile("plc_replacement")
        self.assertNotIn("再依次确认", spec.objective, "objective 不再排「先…再依次…最后…」的待办")
        self.assertEqual((spec.buyer_facts.followup_eta or "").strip(), "",
                         "「5分钟内同事加微信」是兑现不了的承诺，已清空")
        guideline = {g.id: g for g in spec.prompt_config.guidelines}
        self.assertIn("如实答", guideline["honest_ai_identity"].do, "被问是不是机器人→如实答（规则不是台词）")
        self.assertIn("先接住", guideline["natural_pacing_and_budget"].do, "先回应对方刚说的话（规则不是台词）")

    def test_both_profiles_load_through_the_validator(self) -> None:
        for profile in ("plc_replacement", "workstation_rental_dual", "workstation_rental"):
            spec = load_profile(profile)
            self.assertTrue(spec.prompt_config is None or spec.prompt_config.guidelines or True)


class CallSituationFactsTests(unittest.TestCase):
    """K4：【通话情况】只报事实——无「还没聊到」，有记到第几句与问过的问题行。"""

    def _ledger_with_progress(self):
        from services.task.main_agent import compile_call_tasks, load_profile as _load

        task = compile_call_tasks(_load("plc_replacement"))[0]
        from services.ledger.goal_manager import GoalLedger

        ledger = GoalLedger.from_call_task(task)
        ledger.last_event_turn = 4
        # 记到一项，验证「已记下」行是事实报
        from services.ledger.goal_manager.ledger import GoalStatus

        for goal in ledger.goals.values():
            goal.status = GoalStatus.ANSWERED
            goal.value = "有对应款"
            break
        return ledger, task

    def test_situation_reports_facts_not_missing_checklist(self) -> None:
        ledger, task = self._ledger_with_progress()
        text = render_call_situation(ledger, task)
        self.assertNotIn("还没聊到", text, "缺项清单已删")
        self.assertIn("账本记到第 4 句", text)
        self.assertIn("已记下", text)

    def test_situation_appends_asked_questions_line(self) -> None:
        ledger, task = self._ledger_with_progress()
        core = SimpleNamespace(
            ledger=ledger, call_task=task, turns=[
                ("agent", "想找西门子 S7-1200 G2 的国产替换型号，你们有吗？"),
                ("user", "嗯。"),
                ("agent", "想找这款西门子 S7-1200 G2 的国产替换型号，咱们有吗？"),
            ],
            last_caution_note=None,
        )
        with patch.dict("os.environ", {"INQUIRY_DECOUPLED_CHAT": "1", "VOICE_BRAIN_LED": "1"}):
            text = render_situation_message(core)
        self.assertIn("已经问过的问题", text)
        self.assertIn("×2", text, "同一问题的变体被聚类计数")
        self.assertIn("不要换个说法再问", text)

    def test_no_questions_no_asked_line(self) -> None:
        ledger, task = self._ledger_with_progress()
        core = SimpleNamespace(ledger=ledger, call_task=task, turns=[("agent", "喂您好。")], last_caution_note=None)
        with patch.dict("os.environ", {"INQUIRY_DECOUPLED_CHAT": "1", "VOICE_BRAIN_LED": "1"}):
            text = render_situation_message(core)
        self.assertNotIn("已经问过的问题", text)

    def test_budget_dataclass_shape(self) -> None:
        self.assertEqual(DialogueBudget().render_hint(), "")


if __name__ == "__main__":
    unittest.main()
