"""Behavior tests for P2 turn_mode (reaction vs goal advancement separation)."""
from __future__ import annotations

import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from services.conversation.rules import TurnPolicyEngine
from services.conversation.turn import prepare_brain_led_messages
from services.conversation.turn_mode import classify_turn_mode
from services.ledger.goal_manager.ledger import GoalLedger
from services.task.main_agent.compiler import compile_call_tasks
from services.task.main_agent.intake import load_profile
from services.task.schemas import SupplierRef


class TurnModeClassificationTests(unittest.TestCase):
    def test_real_ea5dc550_interruption_phrases_route_to_respond_only(self) -> None:
        cases = [
            "喂。",
            "喂喂喂。",
            "你说的是你是哪个公司啊？",
            "喂。 2 几多号？",
            "喂你怎么会来来回回说这些话？喂能听到我说话吗？",
        ]
        for text in cases:
            with self.subTest(text=text):
                decision = classify_turn_mode(text)
                self.assertEqual(decision.mode, "respond_only")

    def test_business_answers_and_continue_cues_route_to_advance_goal(self) -> None:
        cases = [
            "我这边有对应款，然后呢？",
            "推荐自研的 UH1200 系列 1214C",
            "呃880一台，量大的话可以优惠",
            "目前有现货，今天下单明天就能发",
            "可以开 13% 增值税专票",
            "你说吧",
        ]
        for text in cases:
            with self.subTest(text=text):
                decision = classify_turn_mode(text)
                self.assertEqual(decision.mode, "advance_goal")

    def test_prepare_turn_context_hides_goal_ledger_on_respond_only(self) -> None:
        spec = load_profile("plc_replacement")
        call_task = compile_call_tasks(
            spec,
            [SupplierRef(supplier_id="sup_test", name="显控科技（深圳）", phone="13802559061")],
        )[0]
        ledger = GoalLedger.from_call_task(call_task)
        policy = TurnPolicyEngine(supplier_short="显控科技", opening_line="喂您好")

        core_respond = SimpleNamespace(
            call_task=call_task,
            ledger=ledger,
            turns=[("user", "喂你怎么会来来回回说这些话？能听到吗？")],
            last_caution_note=None,
        )
        core_advance = SimpleNamespace(
            call_task=call_task,
            ledger=ledger,
            turns=[("user", "我这边有对应款，然后呢？")],
            last_caution_note=None,
        )

        with patch.dict(os.environ, {"VOICE_BRAIN_LED": "1"}):
            sit_r, gui_r = prepare_brain_led_messages(
                core_respond,
                policy=policy,
                user_text="喂你怎么会来来回回说这些话？能听到吗？",
            )
            sit_a, _gui_a = prepare_brain_led_messages(
                core_advance,
                policy=policy,
                user_text="我这边有对应款，然后呢？",
            )

        self.assertIsNotNone(sit_r)
        self.assertTrue((sit_r or "").startswith("【通话情况】"))
        self.assertIn("纯回应", sit_r or "")
        self.assertNotIn("含税价格", sit_r or "")
        self.assertIsNone(gui_r)

        self.assertIsNotNone(sit_a)
        self.assertIn("通话情况", sit_a or "")


if __name__ == "__main__":
    unittest.main()
