"""R8 通用架构大减法单测：跨行业零硬编码、语义判停器优雅降级、连喂物理边界。

规范：docs/archive/pre-refactor/dialogue-rounds/R8_通用架构大减法重构规范.md
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENT_DIR = ROOT / "services" / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.task.main_agent import compile_call_tasks, parse_requirement_universal  # noqa: E402
from services.conversation.prompt_builder import build_chat_brain_prompt  # noqa: E402
from services.conversation.rules import TurnPolicyEngine  # noqa: E402


def _workstation_task():
    intake = parse_requirement_universal(
        "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价，问现货和月租。",
        mode="offline",
    )
    return compile_call_tasks(intake.spec)[0]


def _led_screen_task():
    """R8 跨行业泛化：会展公司租 LED 大屏（与工作站零共享词汇）。"""
    intake = parse_requirement_universal(
        "帮我在广州找年会 LED 大屏与线阵音响租赁供应商，问现货档期和日租金。",
        mode="offline",
    )
    task = compile_call_tasks(intake.spec)[0]
    task.buyer_identity = "广州星河会展的采购专员"
    task.supplier.name = "深圳鹏程舞台灯光有限公司"
    task.objective = "租赁年会 LED 大屏与线阵音响"
    return task


class CrossIndustryZeroHardcodeTests(unittest.TestCase):
    """规范 Step 6-1：换行业零代码修改，模板零残留。"""

    def test_led_screen_prompt_has_zero_workstation_residue(self) -> None:
        prompt = build_chat_brain_prompt(_led_screen_task())
        for banned in ("深圳觅拓", "小陈", "李工", "4070", "4090", "工作站", "样本1", "样本2", "样本3", "样本4", "有现机", "现机吗", "机器人仿真"):
            self.assertNotIn(banned, prompt, f"跨行业模板不得残留硬编码：{banned}")
        # 新行业数据动态渲染
        self.assertIn("广州星河会展", prompt)
        self.assertIn("深圳鹏程舞台灯光", prompt)
        self.assertIn("LED", prompt)
        self.assertIn("现货", prompt)
        self.assertIn("finish_consultation", prompt)

    def test_workstation_prompt_data_driven(self) -> None:
        prompt = build_chat_brain_prompt(_workstation_task())
        # 模板级硬编码已清零（型号/公司仅可经 CallTaskSpec 数据出现）
        self.assertNotIn("样本1", prompt)
        self.assertNotIn("样本4", prompt)
        self.assertNotIn("小陈", prompt)
        self.assertNotIn("李工", prompt)
        self.assertNotIn("有现机", prompt)
        self.assertIn("的「现机」", prompt, "模板明示禁用「现机」")
        self.assertIn("现货", prompt)
        # 价格溯源句随内容栈换位置：基线在头四行，T3 起在 only_reported_numbers 准则里；
        # 合成任务没挂准则时退回头四行断言（红线的意图不因栈而丢）。
        task_ws = _workstation_task()
        if task_ws.prompt_config is not None and task_ws.prompt_config.guidelines:
            self.assertTrue(
                any("亲口" in g_.do for g_ in task_ws.prompt_config.guidelines),
                "价格溯源必须出现在准则里",
            )
        else:
            self.assertIn("亲口原话", prompt, "基线栈的价格溯源句缺失")

    def test_cross_industry_prompts_fully_differ(self) -> None:
        ws = build_chat_brain_prompt(_workstation_task())
        led = build_chat_brain_prompt(_led_screen_task())
        # 模板骨架一致，业务内容随 CallTaskSpec 完全切换
        self.assertIn("LED 大屏", led)
        self.assertNotIn("LED 大屏", ws)
        self.assertIn("工作站", ws)
        self.assertNotIn("4070", led)


class TurnDetectorTests(unittest.TestCase):
    """规范 Step 6-2：语义判停器构造在开启/关闭时均不抛异常（无权重环境回落 VAD）。

    注意：import agent 会触发其模块级 load_dotenv(.env)，把 LARK_* 键注入
    os.environ 并污染 verifier_compare 的 env 回退断言——导入后必须清理。
    """

    def _cleanup_env(self) -> None:
        os.environ.pop("VOICE_SEMANTIC_EOU", None)
        for key in ("LARK_CALLS_TABLE_ID", "LARK_TASKS_TABLE_ID"):
            if key not in self._snapshot:
                os.environ.pop(key, None)

    def setUp(self) -> None:
        self._snapshot = {
            k: os.environ[k] for k in ("LARK_CALLS_TABLE_ID", "LARK_TASKS_TABLE_ID") if k in os.environ
        }

    def test_off_switch_returns_vad(self) -> None:
        os.environ["VOICE_SEMANTIC_EOU"] = "0"
        try:
            from agent import _build_turn_detector
            self.assertEqual(_build_turn_detector(), "vad")
        finally:
            self._cleanup_env()

    def test_on_switch_never_raises(self) -> None:
        os.environ["VOICE_SEMANTIC_EOU"] = "1"
        try:
            from agent import _build_turn_detector
            detector = _build_turn_detector()  # 本地无 job context → 优雅回落 vad
            self.assertIsNotNone(detector)
        finally:
            self._cleanup_env()


class HelloBoundaryR8Tests(unittest.TestCase):
    """规范 Step 6-3：连喂物理边界。"""

    def test_pre_opening_hello_plays_opening(self) -> None:
        eng = TurnPolicyEngine(supplier_short="深圳鹏程舞台灯光")
        d = eng.evaluate_user_turn("喂。")
        self.assertIsNotNone(d.canned_reply)
        self.assertIn("深圳鹏程舞台灯光", d.canned_reply)
        self.assertTrue(eng.opening_delivered)

    def test_first_two_hello_short_ack(self) -> None:
        eng = TurnPolicyEngine(supplier_short="深圳鹏程舞台灯光")
        eng.mark_opening_delivered()
        d1 = eng.evaluate_user_turn("喂。")
        self.assertEqual(d1.canned_reply, "哎，在的。")
        d2 = eng.evaluate_user_turn("喂喂？")
        self.assertEqual(d2.canned_reply, "哎，听得到，您说。")
        self.assertTrue(d2.boost_volume)

    def test_third_hello_hangup(self) -> None:
        eng = TurnPolicyEngine(supplier_short="深圳鹏程舞台灯光")
        eng.mark_opening_delivered()
        eng.evaluate_user_turn("喂。")
        eng.evaluate_user_turn("喂。")
        d3 = eng.evaluate_user_turn("喂。")
        self.assertTrue(d3.should_hangup)
        self.assertIsNotNone(d3.canned_reply)


class ThinkingAckSkipTests(unittest.TestCase):
    """已开场纯「嗯/啊/呃」仍静默跳过（保留物理边界之一）。"""

    def test_thinking_ack_skips(self) -> None:
        eng = TurnPolicyEngine()
        eng.mark_opening_delivered()
        for ack in ("嗯。", "啊。", "呃。"):
            d = eng.evaluate_user_turn(ack)
            self.assertTrue(d.skip_turn, ack)


if __name__ == "__main__":
    unittest.main()
