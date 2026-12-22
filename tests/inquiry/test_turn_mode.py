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

    def test_wechat_handoff_routes_and_hides_product_goals(self) -> None:
        for text in ("你加我微信吧", "你先加我微信吧", "加微信聊吧", "880一台，你加我微信吧"):
            with self.subTest(text=text):
                decision = classify_turn_mode(text)
                self.assertEqual(decision.mode, "wechat_handoff")

        spec = load_profile("plc_replacement")
        call_task = compile_call_tasks(
            spec,
            [SupplierRef(supplier_id="sup_test", name="显控科技（深圳）", phone="13802559061")],
        )[0]
        ledger = GoalLedger.from_call_task(call_task)
        policy = TurnPolicyEngine(supplier_short="显控科技", opening_line="喂您好")
        core = SimpleNamespace(
            call_task=call_task,
            ledger=ledger,
            turns=[("agent", "深圳觅拓的，姓何。"), ("user", "你先加我微信吧")],
            last_caution_note=None,
        )
        with patch.dict(os.environ, {"VOICE_BRAIN_LED": "1"}):
            sit, gui = prepare_brain_led_messages(core, policy=policy, user_text="你先加我微信吧")
        self.assertIsNotNone(sit)
        self.assertIn("转微信收尾", sit or "")
        self.assertIn("同事用工作微信加您", sit or "")
        self.assertIn("觅拓PLC选型", sit or "")
        self.assertNotIn("含税价格", sit or "")
        self.assertNotIn("现货情况", sit or "")
        self.assertIsNone(gui)

    def test_samkoon_zhang_pressure_script_and_dialogue_budget(self) -> None:
        """S1/S2/S3 显控张经理原话压力剧本：哪里？→你们是哪里？→你是机器人吗？→加微信吧。"""
        from services.conversation.prompt_builder import build_chat_brain_prompt
        from services.conversation.turn_mode import compute_dialogue_budget

        spec = load_profile("plc_replacement")
        call_task = compile_call_tasks(
            spec,
            [SupplierRef(supplier_id="sup_zhang", name="显控科技（深圳）", phone="13802559061")],
        )[0]
        # 规则总数 ≤ 8（满足 AGENTS.md ≤10 红线）
        self.assertLessEqual(len(call_task.prompt_config.guidelines), 8)
        # 人设字段进入系统提示词，且总长度 ≤ 1200 字
        with patch.dict(os.environ, {"VOICE_BRAIN_LED": "1"}):
            prompt = build_chat_brain_prompt(call_task)
        self.assertIn("姓何", prompt)
        self.assertIn("觅拓PLC选型", prompt)
        self.assertLessEqual(len(prompt), 1200)

        # 1. 对方问「哪里？」→ 身份盘问 respond_only，首句 ≤10 字直答
        d1 = classify_turn_mode("哪里？")
        self.assertEqual(d1.mode, "respond_only")
        self.assertEqual(d1.reason, "identity_or_side_question")

        # 2. 对方问「你这边是机器人吗？」→ robot_identity_check respond_only
        d2 = classify_turn_mode("你这边是机器人吗？")
        self.assertEqual(d2.mode, "respond_only")
        self.assertEqual(d2.reason, "robot_identity_check")

        # 3. DialogueBudget 追踪公司/型号/口癖/句首语气词
        ledger = GoalLedger.from_call_task(call_task)
        core = SimpleNamespace(
            call_task=call_task,
            ledger=ledger,
            turns=[
                ("agent", "喂您好，请问是显控科技这边吗？"),
                ("user", "哪里？"),
                ("agent", "哎，我深圳觅拓这边的，想问下西门子 S7-1200 G2。"),
                ("user", "什么事？"),
                ("agent", "哎，我这边想问下有没有替换型号？"),
            ],
            last_caution_note=None,
        )
        budget = compute_dialogue_budget(core)
        self.assertTrue(budget.mentioned_buyer)
        self.assertTrue(budget.mentioned_supplier)
        self.assertTrue(budget.mentioned_model)
        self.assertEqual(budget.phrase_counts["想问下"], 2)
        self.assertEqual(budget.last_opener, "哎")
        hint = budget.render_hint()
        self.assertIn("公司名与型号全称", hint)
        self.assertIn("想问下", hint)
        self.assertIn("本轮句首禁「哎」", hint)

        policy = TurnPolicyEngine(supplier_short="显控科技", opening_line="喂您好")
        with patch.dict(os.environ, {"VOICE_BRAIN_LED": "1"}):
            sit_robot, _ = prepare_brain_led_messages(
                core, policy=policy, user_text="你这边是机器人吗？"
            )
        self.assertIn("语音选型助手", sit_robot or "")
        self.assertIn("严禁自称真人", sit_robot or "")
        self.assertIn("本轮句首禁「哎」", sit_robot or "")
        self.assertIn("<r>", sit_robot or "")


if __name__ == "__main__":
    unittest.main()
