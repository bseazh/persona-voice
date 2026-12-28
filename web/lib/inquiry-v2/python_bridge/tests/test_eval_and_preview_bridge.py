"""0-token deterministic bridge tests for the W1 Day 2 ``eval-scripts-*`` commands.

锁定边界（方案 B 四桶分诊闭环的桥接层）：
- driver 暴露 7 个新命令（``eval-scripts-list/save/export/run/diagnose/apply/rollback``），
  与旧命令 ``eval_scripts_list``（scripts/sim-scripts 内置台词本清单）互不冲突；
- save 双模式：``script`` 记录直存 / ``session_id``+``transcript`` 一键提取（只留 customer 轮次）；
- export 与 ``scripts/sim_call.py --script-file`` 100% 兼容（``lines`` + ``_comment``）；
- run 双模式：注入 ``run_result`` 直接判分（离线确定性）；``execute=true`` 委托模块级
  ``_execute_script_simulation`` 钩子（测试 monkeypatch 替换，绝不触网）；
- diagnose 离线规则兜底（打断标记 → 桶 A，可自动采纳）；未开 ``use_llm`` 零 API 花费；
- apply 桶 C/D 硬拒（``ValueError: bucket_not_auto_applicable``）、桶 A 默认不跑回归
  （honest 全零），``run_regression=true`` 经同一 executor 逐条判分上报 regressed_script_ids；
- rollback 精确还原采纳前整档，未知版本号报错。

Run: .venv-agent/bin/python -m unittest web/lib/inquiry-v2/python_bridge/tests/test_eval_and_preview_bridge.py -v
"""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

DRIVER_PATH = Path(__file__).resolve().parents[1] / "driver.py"


def _load_driver():
    spec = importlib.util.spec_from_file_location("inquiry_v2_driver", DRIVER_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


driver = _load_driver()

from services.conversation.eval_script_store import EvalScriptStore  # noqa: E402
from services.conversation.eval_script_store import list_agent_versions  # noqa: E402
from services.task.agent_store import AgentStore  # noqa: E402

EVAL_COMMANDS = (
    "eval-scripts-list",
    "eval-scripts-save",
    "eval-scripts-export",
    "eval-scripts-run",
    "eval-scripts-diagnose",
    "eval-scripts-apply",
    "eval-scripts-rollback",
)


def _plan_b_env(tmpdir: str):
    """同一 SQLite 里的 Agent + 坏案例台词本（对齐 store 测试的 _plan_b_env）。"""
    db_path = str(Path(tmpdir) / "plan-b-bridge.db")
    agents = AgentStore(db_path=db_path)
    agent = agents.clone_from_profile("workstation_rental_dual", name="分诊桥接测试智能体")
    scripts = EvalScriptStore(db_path=db_path)
    target = scripts.extract_from_call(
        "consult-bridge-1",
        [{"speaker": "customer", "text": "4090一个月多少钱"}],
        title="坏案例：AI 提前挂断",
        agent_id=agent.agent_id,
    )
    return db_path, agents, agent, scripts, target


class EvalScriptsCommandRegistrationTests(unittest.TestCase):
    """7 个新命令必须注册进 COMMANDS，且不得碰旧命令 eval_scripts_list。"""

    def test_all_seven_commands_registered_without_legacy_collision(self) -> None:
        for name in EVAL_COMMANDS:
            self.assertIn(name, driver.COMMANDS, name)
        # 旧命令（内置台词本清单）原样保留，新命令走连字符命名互不冲突。
        self.assertIn("eval_scripts_list", driver.COMMANDS)
        self.assertIsNot(
            driver.COMMANDS["eval-scripts-list"],
            driver.COMMANDS["eval_scripts_list"],
        )


class EvalScriptsSaveListExportTests(unittest.TestCase):
    """save（双模式）/ list（清单+单条）/ export 与 sim_call 100% 同形。"""

    def _saved_script(self, db_path: str) -> dict:
        out = driver.COMMANDS["eval-scripts-save"](
            {
                "db_path": db_path,
                "script": {
                    "script_id": "badcase-bridge-1",
                    "title": "桥接往返",
                    "agent_id": "agt-bridge",
                    "source_session_id": "consult-bridge-1",
                    "turns": [
                        {"role": "customer", "text": "喂你好哪位", "delay_ms": 400},
                        {"role": "customer", "text": "我们不做4070，只做4090", "delay_ms": 600},
                    ],
                    "expectations": {"must_not_hangup_before_turn": 3},
                },
            }
        )
        self.assertTrue(out.get("ok"), out)
        return out["script"]

    def test_save_list_export_round_trip_with_sim_call_parity(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "eval-bridge.db")
            saved = self._saved_script(db_path)
            self.assertEqual(saved["script_id"], "badcase-bridge-1")

            out_list = driver.COMMANDS["eval-scripts-list"]({"db_path": db_path})
            self.assertTrue(out_list.get("ok"), out_list)
            self.assertEqual(
                [s["script_id"] for s in out_list["scripts"]], ["badcase-bridge-1"]
            )

            # 单条模式：script_id 命中返回整条；未命中按 agents_get 同款 ok:false。
            out_one = driver.COMMANDS["eval-scripts-list"](
                {"db_path": db_path, "script_id": "badcase-bridge-1"}
            )
            self.assertTrue(out_one.get("ok"), out_one)
            self.assertEqual(out_one["script"]["title"], "桥接往返")
            out_miss = driver.COMMANDS["eval-scripts-list"](
                {"db_path": db_path, "script_id": "no-such-script"}
            )
            self.assertFalse(out_miss.get("ok"))
            self.assertEqual(out_miss.get("error"), "script_not_found")

            # export 与 scripts/sim_call.py --script-file 同形：lines + _comment。
            out_export = driver.COMMANDS["eval-scripts-export"](
                {"db_path": db_path, "script_id": "badcase-bridge-1"}
            )
            self.assertTrue(out_export.get("ok"), out_export)
            script_json = out_export["script_json"]
            self.assertEqual(script_json["lines"], ["喂你好哪位", "我们不做4070，只做4090"])
            self.assertTrue(str(script_json.get("_comment") or "").strip())
            self.assertEqual(script_json["script_id"], "badcase-bridge-1")
            self.assertEqual(script_json["source_session_id"], "consult-bridge-1")
            self.assertEqual(script_json["expectations"]["must_not_hangup_before_turn"], 3)

    def test_save_extract_mode_keeps_only_customer_turns(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "eval-bridge-extract.db")
            out = driver.COMMANDS["eval-scripts-save"](
                {
                    "db_path": db_path,
                    "session_id": "consult-bridge-2",
                    "title": "从通话一键提取",
                    "agent_id": "agt-bridge",
                    "transcript": [
                        {"speaker": "ai", "text": "您好，了解一下行情。"},
                        {"speaker": "customer", "text": "喂，你好，哪位？", "delay_ms": 500},
                        {"speaker": "ai", "text": "想问下4090报价。"},
                        {"role": "customer", "text": "我们只做4090，两千八一个月。"},
                    ],
                }
            )
            self.assertTrue(out.get("ok"), out)
            record = out["script"]
            self.assertTrue(record["script_id"].startswith("badcase-"))
            self.assertEqual(record["source_session_id"], "consult-bridge-2")
            self.assertEqual(
                [t["text"] for t in record["turns"]],
                ["喂，你好，哪位？", "我们只做4090，两千八一个月。"],
            )
            self.assertEqual(record["turns"][1]["delay_ms"], 400)  # 缺 delay_ms 兜底

    def test_save_without_script_or_transcript_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "eval-bridge-empty.db")
            with self.assertRaises(ValueError):
                driver.COMMANDS["eval-scripts-save"]({"db_path": db_path})


class EvalScriptsRunTests(unittest.TestCase):
    """run 双模式：注入 run_result 直接判分；execute 委托可替换 executor 钩子。"""

    def _save_script_with_expectations(self, db_path: str) -> str:
        out = driver.COMMANDS["eval-scripts-save"](
            {
                "db_path": db_path,
                "script": {
                    "script_id": "badcase-bridge-run",
                    "title": "判分双模式",
                    "agent_id": "agt-bridge",
                    "source_session_id": "consult-bridge-3",
                    "turns": [{"role": "customer", "text": "4090一个月多少钱"}],
                    "expectations": {
                        "must_not_hangup_before_turn": 2,
                        "expected_grade": "PASS",
                        "must_extract_fields": ["monthly_rent"],
                    },
                },
            }
        )
        self.assertTrue(out.get("ok"), out)
        return "badcase-bridge-run"

    def test_run_with_injected_run_result_grads_offline(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "eval-bridge-run.db")
            script_id = self._save_script_with_expectations(db_path)

            out_pass = driver.COMMANDS["eval-scripts-run"](
                {
                    "db_path": db_path,
                    "script_id": script_id,
                    "run_result": {
                        "hung_up_at_turn": None,
                        "qa_grade": "pass",  # 归一大写比较
                        "extracted_fields": {"monthly_rent": 950},
                    },
                }
            )
            self.assertTrue(out_pass.get("ok"), out_pass)
            self.assertTrue(out_pass["passed"])
            self.assertEqual(out_pass["diffs"], [])
            self.assertEqual(out_pass["run_result"]["qa_grade"], "pass")

            out_fail = driver.COMMANDS["eval-scripts-run"](
                {
                    "db_path": db_path,
                    "script_id": script_id,
                    "run_result": {
                        "hung_up_at_turn": 1,
                        "qa_grade": "FAIL",
                        "extracted_fields": {},
                    },
                }
            )
            self.assertTrue(out_fail.get("ok"), out_fail)
            self.assertFalse(out_fail["passed"])
            self.assertEqual(len(out_fail["diffs"]), 3)
            self.assertEqual(out_fail["diffs"][0]["field"], "must_not_hangup_before_turn")

    def test_run_requires_run_result_or_execute(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "eval-bridge-norun.db")
            script_id = self._save_script_with_expectations(db_path)
            with self.assertRaises(ValueError) as ctx:
                driver.COMMANDS["eval-scripts-run"](
                    {"db_path": db_path, "script_id": script_id}
                )
            self.assertIn("run_result_or_execute_required", str(ctx.exception))

    def test_run_execute_mode_delegates_to_swappable_executor(self) -> None:
        """execute=true 必须经模块级 _execute_script_simulation 钩子（测试可替换）。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "eval-bridge-exec.db")
            script_id = self._save_script_with_expectations(db_path)

            captured: dict = {}

            def fake_executor(script, *, db_path=None, agent_id=None):
                captured["script"] = script
                captured["agent_id"] = agent_id
                captured["db_path"] = db_path
                return {
                    "hung_up_at_turn": None,
                    "qa_grade": "PASS",
                    "extracted_fields": {"monthly_rent": 950},
                }

            with patch.object(driver, "_execute_script_simulation", fake_executor):
                out = driver.COMMANDS["eval-scripts-run"](
                    {"db_path": db_path, "script_id": script_id, "execute": True}
                )
            self.assertTrue(out.get("ok"), out)
            self.assertTrue(out["passed"], out)
            # executor 收到的是 sim-call 同形台词本 + 溯源 agent_id + db_path。
            self.assertEqual(captured["script"]["lines"], ["4090一个月多少钱"])
            self.assertEqual(captured["agent_id"], "agt-bridge")
            self.assertEqual(captured["db_path"], db_path)

    def test_run_execute_mode_missing_script_raises_key_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "eval-bridge-exec-miss.db")
            with self.assertRaises(KeyError):
                driver.COMMANDS["eval-scripts-run"](
                    {"db_path": db_path, "script_id": "no-such", "execute": True}
                )


class EvalScriptsDiagnoseTests(unittest.TestCase):
    """diagnose 离线兜底：打断标记 → 桶 A（可自动采纳参数补丁），零 API 花费。"""

    def test_offline_interruption_trace_maps_to_bucket_a(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            try:
                out = driver.COMMANDS["eval-scripts-diagnose"](
                    {
                        "db_path": db_path,
                        "script_id": target.script_id,
                        "trace_turns": [
                            {"turn_index": 0, "speaker": "customer", "text": "喂，你好"},
                            {
                                "turn_index": 1,
                                "speaker": "ai",
                                "text": "您好我想问一下（被打断）4090现",
                            },
                        ],
                    }
                )
                self.assertTrue(out.get("ok"), out)
                suggestion = out["suggestion"]
                self.assertEqual(suggestion["bucket"], "A")
                self.assertTrue(suggestion["can_auto_apply"])
                self.assertIn(
                    "interruption_ms", suggestion["patch"].get("advanced_voice", {})
                )
                self.assertTrue(suggestion["root_cause"])
            finally:
                agents.close()
                scripts.close()


class EvalScriptsApplyRollbackTests(unittest.TestCase):
    """apply 桶 C/D 硬拒、桶 A 默认零回归、run_regression 走同一 executor、rollback 精确还原。"""

    def test_apply_bucket_c_and_d_hard_rejected(self) -> None:
        for bucket in ("C", "D"):
            with self.subTest(bucket=bucket):
                with tempfile.TemporaryDirectory() as tmpdir:
                    db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
                    try:
                        before = agents.get_agent(agent.agent_id).model_dump()
                        with self.assertRaises(ValueError) as ctx:
                            driver.COMMANDS["eval-scripts-apply"](
                                {
                                    "db_path": db_path,
                                    "agent_id": agent.agent_id,
                                    "suggestion": {
                                        "bucket": bucket,
                                        "root_cause": "疑似记账脑漏记价格字段",
                                        "can_auto_apply": False,
                                        "patch": {},
                                    },
                                }
                            )
                        self.assertIn(
                            "bucket_not_auto_applicable", str(ctx.exception)
                        )
                        self.assertEqual(
                            agents.get_agent(agent.agent_id).model_dump(), before
                        )
                        self.assertEqual(
                            list_agent_versions(agent.agent_id, db_path=db_path), []
                        )
                    finally:
                        agents.close()
                        scripts.close()

    def test_apply_bucket_a_default_skips_regression_then_rollback_restores(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            try:
                before = agents.get_agent(agent.agent_id).model_dump()
                out = driver.COMMANDS["eval-scripts-apply"](
                    {
                        "db_path": db_path,
                        "agent_id": agent.agent_id,
                        "suggestion": {
                            "bucket": "A",
                            "root_cause": "对方开口即被打断，放宽打断窗",
                            "can_auto_apply": True,
                            "patch": {"advanced_voice": {"interruption_ms": 700}},
                        },
                    }
                )
                self.assertTrue(out.get("ok"), out)
                self.assertTrue(out["version_id"])
                # 默认不跑回归：honest 全零（绝不假装跑过）。
                self.assertEqual(
                    out["regression"],
                    {"ran": False, "passed": 0, "failed": 0, "regressed_script_ids": []},
                )
                after = agents.get_agent(agent.agent_id)
                self.assertEqual(after.advanced_voice.get("interruption_ms"), 700)

                # rollback：精确还原采纳前整档。
                rb = driver.COMMANDS["eval-scripts-rollback"](
                    {
                        "db_path": db_path,
                        "agent_id": agent.agent_id,
                        "version_id": out["version_id"],
                    }
                )
                self.assertTrue(rb.get("ok"), rb)
                self.assertEqual(rb["agent"]["advanced_voice"], before["advanced_voice"])
                current = agents.get_agent(agent.agent_id)
                self.assertEqual(current.advanced_voice, before["advanced_voice"])

                with self.assertRaises(ValueError) as ctx:
                    driver.COMMANDS["eval-scripts-rollback"](
                        {
                            "db_path": db_path,
                            "agent_id": agent.agent_id,
                            "version_id": "av-does-not-exist",
                        }
                    )
                self.assertIn("agent_version_not_found", str(ctx.exception))
            finally:
                agents.close()
                scripts.close()

    def test_apply_run_regression_grades_agent_scripts_via_executor(self) -> None:
        """run_regression=true：回归 runner 枚举该 agent 全部台词本并逐条判分。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            try:
                # 给坏案例补上会 FAIL 的预期（漏采 monthly_rent）。
                store = EvalScriptStore(db_path=db_path)
                record = store.get_script(target.script_id)
                self.assertIsNotNone(record)
                store.save_script(
                    {
                        "script_id": record.script_id,
                        "title": record.title,
                        "agent_id": record.agent_id,
                        "source_session_id": record.source_session_id,
                        "turns": record.turns,
                        "expectations": {"must_extract_fields": ["monthly_rent"]},
                    }
                )
                store.close()

                def fake_executor(script, *, db_path=None, agent_id=None):
                    return {
                        "hung_up_at_turn": 1,
                        "qa_grade": "FAIL",
                        "extracted_fields": {},
                    }

                with patch.object(driver, "_execute_script_simulation", fake_executor):
                    out = driver.COMMANDS["eval-scripts-apply"](
                        {
                            "db_path": db_path,
                            "agent_id": agent.agent_id,
                            "suggestion": {
                                "bucket": "A",
                                "root_cause": "放宽打断窗",
                                "can_auto_apply": True,
                                "patch": {"advanced_voice": {"interruption_ms": 600}},
                            },
                            "run_regression": True,
                        }
                    )
                self.assertTrue(out.get("ok"), out)
                regression = out["regression"]
                self.assertTrue(regression["ran"])
                self.assertEqual(regression["failed"], 1)
                self.assertEqual(regression["passed"], 0)
                self.assertEqual(
                    regression["regressed_script_ids"], [target.script_id]
                )
                self.assertEqual(
                    regression["results"][0]["script_id"], target.script_id
                )
            finally:
                agents.close()
                scripts.close()


if __name__ == "__main__":
    unittest.main()
