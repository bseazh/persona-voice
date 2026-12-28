"""W1 Day 1 收口优化的 TDD 边界：intake 独立模型/超时可配、可观测字段、离线兜底前缀清洗。

背景（2026-12-28 验收报告实测）：非工作站需求每次等满 12s 推理超时才回退离线模板。
本文件锁定：
1. ``INTAKE_LLM_TIMEOUT_S``（默认 25s，非法值安全回落）与 ``INTAKE_LLM_MODEL``
   （优先读取；未设置时用 ``LLM_MODEL`` 但在 dashscope 兼容端点自动关 thinking——
   实测 deepseek-v4.1-flash-1017 关 thinking 后 2~5s 内稳定编译完整 JSON）；
2. ``create_from_request`` 返回记录新增 ``intake_source``/``used_llm`` 可观测字段
   （不破坏既有字段，save→get 往返保留）；
3. 离线兜底开场白剥离「帮我问」「外呼联系」等给 AI 的指令前缀。
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.task.agent_store import (
    AgentStore,
    _intake_llm_extra_body,
    _intake_llm_model,
    _intake_llm_timeout_s,
)

# 与线上一致的合法 qwen-flash 编译回包形状（真实回包裁剪，0-token 桩）。
_LLM_STUB_REPLY = (
    '{"task_objective": "向注塑机配件厂家询问螺杆报价和质保期", '
    '"transaction_type": "purchase", '
    '"subjects": [{"id": "screw", "label": "注塑机螺杆", '
    '"requirements": {"材质": "耐用"}}], '
    '"fields": ['
    '{"id": "can_supply", "label": "能否做螺杆", "scope": "supplier", '
    '"priority": "required", "value_type": "boolean", "unit": null, '
    '"depends_on": [], "order": 10, "completion_hint": "明确答复能或不能", '
    '"question_hint": "螺杆你们做吗？"}, '
    '{"id": "unit_price", "label": "螺杆单价", "scope": "offer", '
    '"priority": "required", "value_type": "currency", "unit": "元/根", '
    '"depends_on": ["can_supply"], "order": 20, '
    '"completion_hint": "给出单价", "question_hint": "一根什么价？"}, '
    '{"id": "warranty_months", "label": "质保期", "scope": "offer", '
    '"priority": "preferred", "value_type": "duration", "unit": "个月", '
    '"depends_on": ["can_supply"], "order": 30, '
    '"completion_hint": "给出质保月数", "question_hint": "质保多久？"}, '
    '{"id": "delivery_days", "label": "交货周期", "scope": "offer", '
    '"priority": "preferred", "value_type": "duration", "unit": "天", '
    '"depends_on": ["can_supply"], "order": 40, '
    '"completion_hint": "给出天数", "question_hint": "多久能发货？"}], '
    '"constraints": {}, "clarifications": []}'
)

_ENV_KEYS = ("DEEPSEEK_API_KEY", "OPENAI_API_KEY", "DASHSCOPE_API_KEY", "INTAKE_LLM_MODEL", "INTAKE_LLM_TIMEOUT_S")


def _without_llm_keys():
    return patch.dict(os.environ, {k: "" for k in _ENV_KEYS}, clear=False)


class TestIntakeTimeoutResolution(unittest.TestCase):
    def setUp(self):
        for k in _ENV_KEYS:
            os.environ.pop(k, None)

    tearDown = setUp

    def test_default_is_25s_when_unset(self):
        self.assertEqual(_intake_llm_timeout_s(), 25)

    def test_invalid_values_safely_fall_back_to_25s(self):
        for raw in ("abc", "0", "-3", "1.5", ""):
            os.environ["INTAKE_LLM_TIMEOUT_S"] = raw
            self.assertEqual(_intake_llm_timeout_s(), 25, f"INTAKE_LLM_TIMEOUT_S={raw!r} 必须回落 25")

    def test_valid_positive_integer_is_honored(self):
        os.environ["INTAKE_LLM_TIMEOUT_S"] = "30"
        self.assertEqual(_intake_llm_timeout_s(), 30)
        os.environ["INTAKE_LLM_TIMEOUT_S"] = " 18 "
        self.assertEqual(_intake_llm_timeout_s(), 18)

    def test_upper_clamped_to_120s_for_synchronous_web_requests(self):
        os.environ["INTAKE_LLM_TIMEOUT_S"] = "99999"
        self.assertEqual(_intake_llm_timeout_s(), 120)


class TestIntakeModelResolution(unittest.TestCase):
    def setUp(self):
        for k in _ENV_KEYS:
            os.environ.pop(k, None)

    tearDown = setUp

    def test_intake_llm_model_wins_over_everything(self):
        os.environ["INTAKE_LLM_MODEL"] = "qwen-flash"
        os.environ["LLM_MODEL"] = "deepseek-v4.1-flash-1017"
        self.assertEqual(_intake_llm_model("deepseek-chat", "https://api.deepseek.com"), "qwen-flash")

    def test_llm_model_used_when_intake_unset(self):
        os.environ["LLM_MODEL"] = "deepseek-v4.1-flash-1017"
        self.assertEqual(_intake_llm_model("deepseek-chat", "https://api.deepseek.com"), "deepseek-v4.1-flash-1017")

    def test_dashscope_base_gets_fast_default_when_no_env_model(self):
        self.assertEqual(_intake_llm_model("deepseek-chat", "https://dashscope.aliyuncs.com/compatible-mode/v1"), "qwen-plus")
        self.assertEqual(_intake_llm_model("deepseek-chat", "https://api.deepseek.com"), "deepseek-chat")


class TestIntakeThinkingToggle(unittest.TestCase):
    def test_dashscope_compatible_endpoint_disables_thinking(self):
        extra = _intake_llm_extra_body("https://dashscope.aliyuncs.com/compatible-mode/v1")
        self.assertEqual(extra.get("enable_thinking"), False)

    def test_other_endpoints_send_no_thinking_flag(self):
        for base in ("https://api.deepseek.com", "https://api.openai.com/v1"):
            self.assertEqual(_intake_llm_extra_body(base), {}, f"{base} 不应携带 thinking 开关")


class TestIntakeObservability(unittest.TestCase):
    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return AgentStore(db_path=str(Path(tmp.name) / "agents.sqlite"))

    def test_offline_mode_marks_offline_fallback(self):
        with _without_llm_keys(), self._store() as store:
            rec = store.create_from_request("联系冷链物流供应商询价华东到华南每公斤报价", mode="offline")
            self.assertEqual(rec.intake_source, "offline_fallback")
            self.assertFalse(rec.used_llm)

    def test_profile_hit_marks_profile_without_llm(self):
        with _without_llm_keys(), self._store() as store:
            rec = store.create_from_request("帮我找深圳工作站租赁供应商，问 RTX 4090 月租", mode="auto")
            self.assertEqual(rec.intake_source, "profile")
            self.assertFalse(rec.used_llm)

    def test_live_llm_success_marks_llm_and_used_llm_true(self):
        calls = {"n": 0}

        def stub(_prompt: str) -> str:
            calls["n"] += 1
            return _LLM_STUB_REPLY

        with _without_llm_keys(), self._store() as store:
            rec = store.create_from_request(
                "帮我问注塑机配件厂家，没联系人姓氏，问螺杆报价和质保期",
                mode="auto",
                llm_complete=stub,
            )
        self.assertGreaterEqual(calls["n"], 1)
        self.assertEqual(rec.intake_source, "llm")
        self.assertTrue(rec.used_llm)

    def test_auto_without_any_key_falls_back_and_marks_offline(self):
        with _without_llm_keys(), self._store() as store:
            rec = store.create_from_request("联系冷链物流供应商询价华东到华南每公斤报价", mode="auto")
            self.assertEqual(rec.intake_source, "offline_fallback")
            self.assertFalse(rec.used_llm)

    def test_intake_fields_survive_save_reload_roundtrip(self):
        with _without_llm_keys(), self._store() as store:
            rec = store.create_from_request("帮我找深圳工作站租赁供应商，问 RTX 4090 月租", mode="auto")
            saved = store.save_agent(rec)
            reloaded = store.get_agent(saved.agent_id)
            self.assertIsNotNone(reloaded)
            self.assertEqual(reloaded.intake_source, rec.intake_source)
            self.assertEqual(reloaded.used_llm, rec.used_llm)
            # 既有字段不受影响
            self.assertEqual(reloaded.opening_template, rec.opening_template)
            self.assertEqual(reloaded.system_prompt, rec.system_prompt)

    def test_existing_record_fields_untouched_by_new_defaults(self):
        with self._store() as store:
            rec = store.create_agent(name="手工创建", opening_template="您好", system_prompt="x")
            self.assertEqual(rec.intake_source, "")
            self.assertFalse(rec.used_llm)


class TestOfflineFallbackOpeningPrefixCleanup(unittest.TestCase):
    """离线兜底开场白不得携带「外呼联系」「帮我问」这类给 AI 的指令前缀。"""

    def _store(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return AgentStore(db_path=str(Path(tmp.name) / "agents.sqlite"))

    _CASES = [
        ("外呼联系服务器机柜托管服务商，询价 42U 机柜月费和带宽价格", ["外呼联系", "帮我"], "机柜"),
        ("帮我问注塑机配件厂家，没联系人姓氏，问螺杆报价和质保期", ["帮我问", "帮我"], "注塑机配件"),
        ("帮我找第三方检测机构，问 RoHS 测试周期和费用", ["帮我找", "帮我"], "检测机构"),
    ]

    def test_opening_and_subject_label_are_clean(self):
        with _without_llm_keys(), self._store() as store:
            for req, forbidden_parts, must_keep in self._CASES:
                rec = store.create_from_request(req, mode="offline")
                for part in forbidden_parts:
                    self.assertNotIn(
                        part, rec.opening_template, f"开场白不得含指令前缀 {part!r}（需求：{req}）"
                    )
                self.assertEqual(rec.opening_template, "你好，请问是{supplier_short}吗？")
                spec_subjects = (rec.task_spec or {}).get("subjects") or []
                self.assertTrue(spec_subjects, "task_spec.subjects 不能为空")
                subject_label = str(spec_subjects[0].get("label") or "")
                self.assertIn(must_keep, subject_label, f"标的名必须保留标的 {must_keep!r}")
                for part in forbidden_parts:
                    self.assertNotIn(part, subject_label, f"标的名不得含指令前缀 {part!r}")

    def test_prefix_stripper_protects_noun_heads(self):
        """「外呼系统」「问诊系统」「找平砂浆」「问答机器人」是采购名词，首动词不得啃掉。"""
        cases = [
            ("帮我找外呼系统供应商，询价外呼系统的并发和价格", "外呼系统"),
            ("问诊系统采购询价，问部署方式和年费", "问诊系统"),
            ("找平砂浆采购询价，问吨价", "找平砂浆"),
            ("问答机器人采购询价", "问答机器人"),
        ]
        with _without_llm_keys(), self._store() as store:
            for req, keep in cases:
                rec = store.create_from_request(req, mode="offline")
                self.assertEqual(rec.opening_template, "你好，请问是{supplier_short}吗？")
                subjects = (rec.task_spec or {}).get("subjects") or []
                label = str((subjects[0] if subjects else {}).get("label") or "")
                self.assertIn(keep, label, f"标的名必须保留采购名词 {keep!r}")
