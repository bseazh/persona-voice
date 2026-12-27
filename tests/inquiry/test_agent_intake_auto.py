import tempfile
import unittest
from pathlib import Path
from services.task.agent_store import AgentStore
from services.conversation.prompt_builder import render_opening_text


FIVE_OUTBOUND_REQUESTS = [
    "帮我找深圳工作站租赁供应商，问清楚 RTX 4090 月租、半年租和 13% 专票",
    "外呼联系服务器机柜托管服务商，询价 42U 机柜月费和带宽价格",
    "找工业视觉相机供应商询价，确认 500 万像素型号现货和交期",
    "帮我问注塑机配件厂家，没联系人姓氏，问螺杆报价和质保期",
    "联系冷链物流供应商，询价华东到华南恒温运输每公斤报价和时效",
]


class TestAgentIntakeAuto(unittest.TestCase):
    def test_five_outbound_demands_respect_budget_and_zero_placeholder_leaks(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "agents.sqlite")
            with AgentStore(db_path=db) as store:
                for req in FIVE_OUTBOUND_REQUESTS:
                    rec = store.create_from_request(req, direction="outbound", mode="offline")
                    self.assertEqual(rec.direction, "outbound")
                    self.assertTrue(rec.opening_template.strip())
                    self.assertLessEqual(len(rec.system_prompt), 1200)
                    rendered = render_opening_text(rec.opening_template, {"supplier_short": "", "contact_name": ""})
                    self.assertNotIn("{", rendered)
                    self.assertNotIn("}", rendered)

    def test_auto_mode_uses_injected_llm_and_falls_back_cleanly_on_error(self):
        calls = {"n": 0}
        def failing_llm(system_prompt: str, user_prompt: str) -> str:
            calls["n"] += 1
            raise RuntimeError("simulated_llm_timeout")

        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "agents.sqlite")
            with AgentStore(db_path=db) as store:
                rec = store.create_from_request(
                    "联系冷链物流供应商询价华东到华南每公斤报价和时效",
                    direction="outbound",
                    mode="auto",
                    llm_complete=failing_llm,
                )
                self.assertGreaterEqual(calls["n"], 1)
                self.assertTrue(rec.opening_template.strip())
                self.assertLessEqual(len(rec.system_prompt), 1200)


class TestAutoModeSingleArgCallableAdapter(unittest.TestCase):
    """锁定缺陷（2026-12-28 5 组真实需求实测发现）：_complete 用默认参数绑定
    api_key/base_url/model，inspect 统计出 4 个位置参数，被 _adapt_llm_complete
    误判为双参 callable，中文 request_text 被塞进 Authorization 头导致
    UnicodeEncodeError 秒退离线。契约：只有一个必需位置参数的 callable 必须按
    单参契约调用（只收到渲染后的 prompt）。"""

    def test_callable_with_only_one_required_param_receives_prompt_only(self):
        received: list[tuple] = []

        def env_style_callable(prompt, _api_key="k", _base_url="b", _model="m"):
            received.append((prompt, _api_key, _base_url, _model))
            return '{"constraints": {}, "clarifications": []}'

        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "agents.sqlite")
            with AgentStore(db_path=db) as store:
                store.create_from_request(
                    "联系冷链物流供应商询价华东到华南每公斤报价和时效",
                    direction="outbound",
                    mode="auto",
                    llm_complete=env_style_callable,
                )
        self.assertGreaterEqual(len(received), 1, "callable 至少被调用一次")
        for prompt, api_key, base_url, model in received:
            self.assertIsInstance(prompt, str)
            self.assertIn("冷链", prompt, "首参必须是渲染后的 intake prompt")
            self.assertEqual(api_key, "k", "request_text 不得经默认参数位传入")
            self.assertEqual(base_url, "b")
            self.assertEqual(model, "m")
