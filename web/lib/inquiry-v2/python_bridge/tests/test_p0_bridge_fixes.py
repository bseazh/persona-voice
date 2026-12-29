"""RED -> GREEN tests for Sprint Pack 2 Python bridge P0 fixes (P2-1 & P2-3).

Covers:
1. P2-1 eval_compare: real draft-aware responder when LLM credentials exist (not
   silently falling back to the 4-line _default_offline_matrix_responder), while
   keeping explicit offline=True and no-key fallback deterministic.
2. P2-1 eval-scripts-run: expected_grade convergence between A-F and PASS/FAIL
   without false FAILs.
3. P2-3 qa_analyze: env-keyed fast llm_fn wiring with clean offline fallback.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BRIDGE_DIR = Path(__file__).resolve().parents[1]
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))

import driver  # noqa: E402


class TestP0EvalCompareDraftResponder(unittest.TestCase):
    """P2-1: eval_compare must use a real draft-aware responder when live LLM is available."""

    def test_eval_compare_uses_real_draft_responder_when_key_present(self) -> None:
        captured_calls: list[dict[str, object]] = []

        def fake_chat_completion(
            system_prompt: str,
            history: list[dict[str, str]],
            supplier_text: str,
            model: str,
        ) -> str:
            captured_calls.append(
                {
                    "system_prompt": system_prompt,
                    "history_len": len(history),
                    "supplier_text": supplier_text,
                    "model": model,
                }
            )
            return f"[DRAFT_REPLY:{model}] 收到「{supplier_text}」，按新草稿回复。"

        custom_prompt = "你是深圳精锐科技采购小陈，只问工作站月租和押金，绝不提其他话题。"
        with (
            mock.patch.object(driver, "_has_live_llm_credentials", return_value=True),
            mock.patch.object(driver, "_call_draft_chat_completion", side_effect=fake_chat_completion),
        ):
            out = driver._cmd_eval_compare(
                {
                    "prompts": [
                        {
                            "id": "draft-1",
                            "label": "当前未保存草稿",
                            "system_prompt": custom_prompt,
                        }
                    ],
                    "models": ["deepseek-chat"],
                    "script_turns": ["你好，请问有什么事？", "月租1200元，押金2000。"],
                    "save": False,
                }
            )

        self.assertTrue(out["ok"])
        self.assertEqual(len(captured_calls), 2)
        self.assertEqual(captured_calls[0]["system_prompt"], custom_prompt)
        self.assertEqual(captured_calls[0]["model"], "deepseek-chat")
        cell = out["result"]["cells"][0]
        self.assertEqual(cell["status"], "ok")
        ai_lines = [t["text"] for t in cell["transcript"] if t["speaker"] == "ai"]
        self.assertTrue(any("[DRAFT_REPLY:deepseek-chat]" in line for line in ai_lines))

    def test_eval_compare_explicit_offline_stays_deterministic_without_llm(self) -> None:
        with (
            mock.patch.object(driver, "_has_live_llm_credentials", return_value=True),
            mock.patch.object(
                driver,
                "_call_draft_chat_completion",
                side_effect=AssertionError("offline mode must not call live LLM"),
            ),
        ):
            out = driver._cmd_eval_compare(
                {
                    "prompts": [{"id": "p1", "label": "礼貌版", "system_prompt": "礼貌询问"}],
                    "models": ["deepseek-chat"],
                    "script_turns": ["你好，有现货。"],
                    "offline": True,
                    "save": False,
                }
            )

        self.assertTrue(out["ok"])
        self.assertEqual(out["result"]["ok_cells"], 1)


class TestP0ExpectedGradeConvergence(unittest.TestCase):
    """P2-1: eval-scripts-run accepts both A-F and PASS/FAIL without false FAIL."""

    def _save_script(self, db_path: str, expected_grade: str | None) -> str:
        saved = driver._cmd_eval_script_save(
            {
                "db_path": db_path,
                "script": {
                    "agent_id": "agent_p0_test",
                    "title": f"grade-{expected_grade}",
                    "turns": [{"role": "customer", "text": "有现货，月租1100含税。", "delay_ms": 300}],
                    "expectations": {
                        "must_not_hangup_before_turn": None,
                        "expected_grade": expected_grade,
                        "must_extract_fields": [],
                    },
                },
            }
        )
        return saved["script"]["script_id"]

    def test_pass_expected_accepts_a_b_c_and_rejects_d_e_f(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "eval.sqlite3")
            sid = self._save_script(db_path, "PASS")

            for grade in ("A", "B", "C", "PASS", "pass"):
                res = driver._cmd_eval_script_run(
                    {
                        "db_path": db_path,
                        "script_id": sid,
                        "run_result": {
                            "hung_up_at_turn": None,
                            "qa_grade": grade,
                            "extracted_fields": {},
                        },
                    }
                )
                self.assertTrue(res["passed"], f"expected PASS to accept {grade}, diffs={res['diffs']}")

            for grade in ("D", "E", "F", "FAIL"):
                res = driver._cmd_eval_script_run(
                    {
                        "db_path": db_path,
                        "script_id": sid,
                        "run_result": {
                            "hung_up_at_turn": None,
                            "qa_grade": grade,
                            "extracted_fields": {},
                        },
                    }
                )
                self.assertFalse(res["passed"], f"expected PASS to reject {grade}")

    def test_fail_expected_accepts_d_e_f_and_af_accepts_compatible_pass_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "eval.sqlite3")
            sid_fail = self._save_script(db_path, "FAIL")
            for grade in ("D", "E", "F", "FAIL"):
                res = driver._cmd_eval_script_run(
                    {
                        "db_path": db_path,
                        "script_id": sid_fail,
                        "run_result": {
                            "hung_up_at_turn": None,
                            "qa_grade": grade,
                            "extracted_fields": {},
                        },
                    }
                )
                self.assertTrue(res["passed"], f"expected FAIL to accept {grade}")

            sid_a = self._save_script(db_path, "A")
            res_pass = driver._cmd_eval_script_run(
                {
                    "db_path": db_path,
                    "script_id": sid_a,
                    "run_result": {"hung_up_at_turn": None, "qa_grade": "PASS", "extracted_fields": {}},
                }
            )
            self.assertTrue(res_pass["passed"])
            res_b = driver._cmd_eval_script_run(
                {
                    "db_path": db_path,
                    "script_id": sid_a,
                    "run_result": {"hung_up_at_turn": None, "qa_grade": "B", "extracted_fields": {}},
                }
            )
            self.assertFalse(res_b["passed"])


class TestP0QaAnalyzeLlmWiring(unittest.TestCase):
    """P2-3: _cmd_qa_analyze wires fast llm_fn when key exists, offline fallback when absent."""

    def test_qa_analyze_uses_injected_fast_llm_when_available(self) -> None:
        called_prompts: list[str] = []

        def fake_llm_fn(prompt: str) -> str:
            called_prompts.append(prompt)
            return json.dumps(
                {
                    "grade": "A",
                    "tags": ["高意向", "同意加微"],
                    "reason_summary": "客户明确报价并同意加微信发配置单",
                    "extracted_fields": {"monthly_rent": "1100含税"},
                },
                ensure_ascii=False,
            )

        turns = [
            {"speaker": "customer", "text": "喂你好，我们有工作站现货"},
            {"speaker": "ai", "text": "请问4090月租多少？"},
            {"speaker": "customer", "text": "月租1100含税，可以加微信发报价单"},
            {"speaker": "ai", "text": "好的，加您微信"},
            {"speaker": "customer", "text": "微信号就是这个手机号"},
        ]

        with mock.patch.object(driver, "_make_qa_llm_fn", return_value=fake_llm_fn):
            out = driver._cmd_qa_analyze(
                {
                    "call_id": "call-qa-llm-1",
                    "turns": turns,
                    "duration_s": 48.0,
                    "extraction_schema": {"monthly_rent": "月租价格"},
                }
            )

        self.assertTrue(out["ok"])
        self.assertEqual(len(called_prompts), 1)
        self.assertEqual(out["qa_report"]["grade"], "A")
        self.assertEqual(out["qa_report"]["raw_source"], "llm")
        self.assertEqual(out["qa_report"]["extracted_fields"]["monthly_rent"], "1100含税")

    def test_qa_analyze_falls_back_offline_when_no_key(self) -> None:
        turns = [
            {"speaker": "customer", "text": "有现货，月租1100"},
            {"speaker": "ai", "text": "可以发报价单吗"},
            {"speaker": "customer", "text": "可以，加我微信"},
            {"speaker": "ai", "text": "好的"},
            {"speaker": "customer", "text": "下午发你"},
        ]

        with mock.patch.object(driver, "_make_qa_llm_fn", return_value=None):
            out = driver._cmd_qa_analyze(
                {
                    "call_id": "call-qa-offline-1",
                    "turns": turns,
                    "duration_s": 42.0,
                }
            )

        self.assertTrue(out["ok"])
        self.assertIn(out["qa_report"]["grade"], {"A", "B", "C", "D", "E", "F"})
        self.assertNotEqual(out["qa_report"]["raw_source"], "llm")

    def test_dashscope_http_body_sets_top_level_enable_thinking_false(self) -> None:
        sent_bodies: list[dict[str, object]] = []

        class _FakeResp:
            status = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def json(self):
                return {"choices": [{"message": {"content": '{"grade":"A"}'}}]}

        class _FakeSession:
            def __init__(self, **_kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            def post(self, _url, *, json=None, headers=None):
                sent_bodies.append(dict(json or {}))
                return _FakeResp()

        endpoint = ("https://dashscope.aliyuncs.com/compatible-mode/v1", "sk-test", "qwen3-max")
        with (
            mock.patch(
                "services.ledger.phone_agent.event_extractor.resolve_llm_endpoint",
                return_value=endpoint,
            ),
            mock.patch("aiohttp.ClientSession", _FakeSession),
        ):
            driver._call_draft_chat_completion(
                "你是测试采购", [], "你好", "qwen3-max"
            )
            qa_fn = driver._make_qa_llm_fn()
            self.assertIsNotNone(qa_fn)
            qa_fn("请质检")

        self.assertEqual(len(sent_bodies), 2)
        for idx, body in enumerate(sent_bodies):
            self.assertIs(
                body.get("enable_thinking"),
                False,
                f"body[{idx}] must set top-level enable_thinking=False, got {body!r}",
            )
            self.assertNotIn("extra_body", body)


if __name__ == "__main__":
    unittest.main()
