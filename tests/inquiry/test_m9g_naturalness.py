"""M9-G: 外呼语音自然度与前半段留存 — 去AI味 prompt、quick_screen 轻量模式、TTS 边界。"""
from __future__ import annotations
import sys
from pathlib import Path
_AGENT_DIR = str(Path(__file__).resolve().parents[2] / "services" / "agent")
if _AGENT_DIR not in sys.path:
    sys.path.insert(0, _AGENT_DIR)

import json
import unittest
from pathlib import Path

from services.ledger.goal_manager import GoalLedger
from services.ledger.goal_manager.reducer import StateReducer
from services.ledger.goal_manager.selector import select_next
from services.task.main_agent import compile_call_tasks, parse_requirement_universal
from services.ledger.phone_agent import HeuristicRuleExtractor, PhoneSessionCore
from services.conversation.prompt_builder import build_chat_brain_prompt
from services.ledger.phone_agent.quick_screen import quick_screen_core_fields
from services.conversation.tts_normalize import normalize_for_tts
from services.task.schemas import GoalEvent, GoalEventType, GoalStatus
from services.delivery.verifier import verify_and_build_call_result

ROOT = Path(__file__).resolve().parents[2]
CONSULTATION_VOICE_PY = ROOT / "services/agent/consultation_voice.py"
PROFILE = ROOT / "services/task/profiles/workstation_rental_dual.json"

DUAL_REQUEST = (
    "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价："
    "每档分别问有没有现货、供货时间、月租、半年租、年租（含税）和售后服务。"
)

# 评测 P2 硬规则里的书面腔词（scripts/llm-eval BANNED_WORDS 子集，电话里最刺耳的那些）
BOOKISH_WORDS = ("贵司", "烦请", "是否可以", "能否告知", "首先", "其次", "总之", "进行", "针对", "以便")


def _spec():
    intake = parse_requirement_universal(DUAL_REQUEST, mode="offline")
    assert intake.matched_profile == "workstation_rental_dual"
    return intake.spec


def _task(**overrides):
    task = compile_call_tasks(_spec())[0]
    values = dict(overrides)
    for key, value in values.items():
        setattr(task, key, value)
    return task


class M9GAntiAIFlavorPromptTests(unittest.TestCase):
    """去AI味成果落地：播音腔/逐字强调指令清理 + 短口语参考问法 + few-shot。"""

    def test_spoken_style_has_no_prosody_orders_and_has_few_shot(self) -> None:
        from services.agent.consultation_voice import SPOKEN_STYLE

        # 「关键数字说清楚」「语调上扬」会让 TTS 逐字强调（自然度调优记录实测）
        self.assertNotIn("关键数字", SPOKEN_STYLE)
        self.assertNotIn("语调上扬", SPOKEN_STYLE)
        self.assertNotIn("每隔一句左右自然带一个口头过渡", SPOKEN_STYLE, "机械节奏指令已移除")
        self.assertIn("示例（只学语气和节奏，内容不照抄）", SPOKEN_STYLE, "few-shot 必须进实时路线提示词")
        self.assertIn("4070 和 4090 的", SPOKEN_STYLE)
        self.assertIn("语气词", SPOKEN_STYLE)
        self.assertIn("好，我记一下", SPOKEN_STYLE)


    def test_profile_question_hints_are_short_spoken_lines(self) -> None:
        raw = json.loads(PROFILE.read_text(encoding="utf-8"))
        for field in raw["target_fields"]:
            hint = field.get("question_hint", "")
            self.assertLessEqual(len(hint), 36, f"参考问法要短口语：{hint}")
            self.assertNotIn("贵司", hint)
            self.assertNotIn("低配版和高配版", hint, "占位词改说 4070 / 4090")
        # 阶段 6.5：参考问法不再渲染进旧版提示词；初筛模式补问微信的覆盖
        # 在 M9GQuickScreenModeTests 的 note/selector 用例里。

    def test_subject_labels_drop_written_tier_marker(self) -> None:
        raw = json.loads(PROFILE.read_text(encoding="utf-8"))
        for subj in raw["subjects"]:
            self.assertNotIn("级", subj["label"], subj["label"])
            self.assertNotIn("级", subj["requirements"]["gpu"])
        prompt = build_chat_brain_prompt(_task())
        self.assertNotIn("4070 级", prompt)

    def test_profile_carries_anti_aiflavor_rules_and_examples(self) -> None:
        from services.agent.consultation_voice import SPOKEN_STYLE

        self.assertIn("不用书面腔和客服腔", SPOKEN_STYLE)
        self.assertIn("示例（只学语气和节奏，内容不照抄）", SPOKEN_STYLE)
        self.assertIn("❌「针对两档配置，烦请告知相应月租报价及其含税情况。」", SPOKEN_STYLE, "好/坏对照")
        self.assertIn("不要写成「四千零七十」", SPOKEN_STYLE)
        good_line = next(l for l in SPOKEN_STYLE.splitlines() if "问价 ✅" in l)
        good_part = good_line.split("❌")[0]
        for word in BOOKISH_WORDS:
            self.assertNotIn(word, good_part)
        prompt = build_chat_brain_prompt(_task())
        self.assertLessEqual(len(prompt), 1400, "chat brain 体积护栏（延迟）")






class M9GTtsSpokenEdgeTests(unittest.TestCase):
    def test_standalone_codes_and_price_context(self) -> None:
        self.assertEqual(normalize_for_tts("想租几台带 4070 和 4090 的"), "想租几台带 四零七零 和 四零九零 的")
        self.assertEqual(normalize_for_tts("3080、3090、3060 都行"), "三零八零、三零九零、三零六零 都行")
        self.assertEqual(normalize_for_tts("月租4070元"), "月租4070元", "明确金额不转型号")
        self.assertEqual(normalize_for_tts("报价 4080 块"), "报价 4080 块")
        self.assertEqual(normalize_for_tts("RTX 4070 级"), "四零七零 级")

    def test_written_out_wrong_reading_is_left_already_chinese(self) -> None:
        # LLM 若写成「四千零七十」属文本问题，清洗层只管数字串；规则在 prompt 里禁止
        self.assertEqual(normalize_for_tts("四千零七十"), "四千零七十")


if __name__ == "__main__":
    unittest.main()
