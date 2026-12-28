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

            def fake_executor(
                script, *, db_path=None, agent_id=None, agent_snapshot=None
            ):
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
            with self.subTest(bucket=bucket, can_auto_apply=False):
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
        # final-review 批量单行修：桶 C 即使离线兜底误给 can_auto_apply=true，
        # 桥侧也必须硬拒（桶位本身不可自动采纳），agent 分毫不动。
        with self.subTest(bucket="C", can_auto_apply=True):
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
                                    "bucket": "C",
                                    "root_cause": "疑似记账脑漏记价格字段",
                                    "can_auto_apply": True,
                                    "patch": {},
                                },
                            }
                        )
                    self.assertIn("bucket_not_auto_applicable", str(ctx.exception))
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

    def test_apply_run_regression_reports_only_pass_to_fail_flips(self) -> None:
        """真 PASS→FAIL 语义（控制器裁定 A）：采纳前先跑基线，回归只点名「改前 PASS
        ∧ 改后 FAIL」的台词本；改前改后都 FAIL 的不叫回归。

        规格更正：旧测试把「采纳后所有未过」都当回归（含一直在坏的目标本），
        与 plan Review Focus #3 与 store 契约（PASS→FAIL 才算）不符，按新规格改写。
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            try:
                store = EvalScriptStore(db_path=db_path)
                # X：预期「采纳后修好」（采纳前 PASS、采纳后 FAIL 才可能点名——
                # 这里反过来造「采纳把它改坏」：采纳前 PASS，采纳后 FAIL）。
                x_id = "badcase-flip-x"
                store.save_script(
                    {
                        "script_id": x_id,
                        "title": "历史 PASS 台词本（会被这次采纳改坏）",
                        "agent_id": agent.agent_id,
                        "source_session_id": "consult-flip-x",
                        "turns": [{"role": "customer", "text": "4090一个月多少钱"}],
                        "expectations": {"must_extract_fields": ["monthly_rent"]},
                    }
                )
                # Y：改前改后都 FAIL（不算回归）。
                y_id = "badcase-flip-y"
                store.save_script(
                    {
                        "script_id": y_id,
                        "title": "一直坏的台词本",
                        "agent_id": agent.agent_id,
                        "source_session_id": "consult-flip-y",
                        "turns": [{"role": "customer", "text": "4070有货吗"}],
                        "expectations": {"must_extract_fields": ["monthly_rent"]},
                    }
                )
                store.close()

                call_log: list[tuple[str, str]] = []
                store = EvalScriptStore(db_path=db_path)
                n_scripts = len(store.list_scripts(agent_id=agent.agent_id, limit=200))
                store.close()

                def fake_executor(
                    script, *, db_path=None, agent_id=None, agent_snapshot=None
                ):
                    sid = str(script.get("script_id"))
                    # agent 名下共 n_scripts 本：前 n 次 = 采纳前基线，后 n 次 = 复跑。
                    phase = "pre" if len(call_log) < n_scripts else "post"
                    call_log.append((phase, sid))
                    pass_rr = {
                        "hung_up_at_turn": None,
                        "qa_grade": "PASS",
                        "extracted_fields": {"monthly_rent": 950},
                    }
                    fail_rr = {
                        "hung_up_at_turn": 1,
                        "qa_grade": "FAIL",
                        "extracted_fields": {},
                    }
                    if sid == x_id:
                        return pass_rr if phase == "pre" else fail_rr
                    if sid == y_id:
                        return fail_rr  # Y 改前改后都 FAIL
                    return pass_rr  # target（_plan_b_env 的坏案例，无预期门槛）：两轮都 PASS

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
                # 基线 + 复跑：每本台词本跑两遍。
                self.assertEqual(len(call_log), n_scripts * 2)
                # 只点名 X（PASS→FAIL）；Y 一直在坏、target 两轮都 PASS，不叫回归。
                self.assertEqual(regression["regressed_script_ids"], [x_id])
                # passed/failed 取复跑（post）计数。
                self.assertEqual(regression["passed"], 1)
                self.assertEqual(regression["failed"], 2)
                results_by_id = {
                    r["script_id"]: r for r in regression.get("results", [])
                }
                self.assertFalse(results_by_id[x_id]["passed"])
                self.assertFalse(results_by_id[y_id]["passed"])
                self.assertTrue(results_by_id[target.script_id]["passed"])
            finally:
                agents.close()
                scripts.close()

    def test_apply_run_regression_baseline_failure_surfaces_error_not_abort(self) -> None:
        """基线跑挂（executor 抛异常）不许拦采纳：收敛成 regression.error（ran=false），
        与 store「runner 失败不拦采纳」同一契约。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            try:

                def broken_executor(
                    script, *, db_path=None, agent_id=None, agent_snapshot=None
                ):
                    raise RuntimeError("executor exploded")

                with patch.object(driver, "_execute_script_simulation", broken_executor):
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
                self.assertTrue(out["version_id"], "采纳本身必须成功并留版本号")
                regression = out["regression"]
                self.assertFalse(regression["ran"])
                self.assertIn("executor exploded", str(regression.get("error", "")))
                # agent 照常落档。
                saved = agents.get_agent(agent.agent_id)
                self.assertEqual(saved.advanced_voice.get("interruption_ms"), 600)
            finally:
                agents.close()
                scripts.close()

    def test_apply_rejected_by_guard_runs_zero_simulations(self) -> None:
        """（final-review #2a）基线必须懒执行：采纳被守卫拒绝（桶 B 空 patch →
        ``empty_patch``）时绝不能先白跑 N 遍基线模拟——executor 调用数必须为 0。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            try:
                calls: list[str] = []

                def counting_executor(
                    script, *, db_path=None, agent_id=None, agent_snapshot=None
                ):
                    calls.append(str(script.get("script_id")))
                    return {
                        "hung_up_at_turn": None,
                        "qa_grade": "PASS",
                        "extracted_fields": {"monthly_rent": 950},
                    }

                with patch.object(
                    driver, "_execute_script_simulation", counting_executor
                ):
                    with self.assertRaises(ValueError) as ctx:
                        driver.COMMANDS["eval-scripts-apply"](
                            {
                                "db_path": db_path,
                                "agent_id": agent.agent_id,
                                "suggestion": {
                                    "bucket": "B",
                                    "root_cause": "离线兜底建议缺可执行补丁",
                                    "can_auto_apply": True,
                                    "patch": {},
                                },
                                "run_regression": True,
                            }
                        )
                self.assertIn("empty_patch", str(ctx.exception))
                self.assertEqual(
                    calls, [], "采纳被拒时绝不能先跑任何基线模拟（成本白付）"
                )
                # 守卫拒绝：agent 分毫不动，也没有版本快照可回滚。
                self.assertEqual(
                    list_agent_versions(agent.agent_id, db_path=db_path), []
                )
            finally:
                agents.close()
                scripts.close()

    def test_apply_success_with_regression_still_costs_pre_plus_post(self) -> None:
        """（final-review #2b）懒基线不省正常路径的成本：成功采纳 + run_regression
        仍然恰好 N（基线）+ N（复跑）次模拟，一条不多一条不少（与顺序无关）。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            try:
                store = EvalScriptStore(db_path=db_path)
                n_scripts = len(
                    store.list_scripts(agent_id=agent.agent_id, limit=200)
                )
                store.close()
                self.assertGreater(n_scripts, 0)

                calls: list[str] = []

                def pass_executor(
                    script, *, db_path=None, agent_id=None, agent_snapshot=None
                ):
                    calls.append(str(script.get("script_id")))
                    return {
                        "hung_up_at_turn": None,
                        "qa_grade": "PASS",
                        "extracted_fields": {"monthly_rent": 950},
                    }

                with patch.object(driver, "_execute_script_simulation", pass_executor):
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
                self.assertTrue(out["regression"]["ran"])
                self.assertEqual(
                    len(calls),
                    n_scripts * 2,
                    "基线 + 复跑各 N 次，多跑少跑都不行",
                )
                self.assertEqual(out["regression"]["regressed_script_ids"], [])
            finally:
                agents.close()
                scripts.close()

    def test_apply_regression_baseline_receives_pre_mutation_snapshot(self) -> None:
        """（更正 #2a）基线模拟必须拿到「改前」配置快照：pre 阶段每笔调用都带
        ``agent_snapshot``（advanced_voice 是改前值），post 阶段一律不带
        （读 store 里的改后新配置）。没有快照的基线 = 拿新配置冒充旧配置。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            try:
                store = EvalScriptStore(db_path=db_path)
                n_scripts = len(
                    store.list_scripts(agent_id=agent.agent_id, limit=200)
                )
                store.close()
                self.assertGreater(n_scripts, 0)

                snapshots: list[dict | None] = []

                def snapshot_probe(
                    script, *, db_path=None, agent_id=None, agent_snapshot=None
                ):
                    snapshots.append(agent_snapshot)
                    return {
                        "hung_up_at_turn": None,
                        "qa_grade": "PASS",
                        "extracted_fields": {"monthly_rent": 950},
                    }

                with patch.object(
                    driver, "_execute_script_simulation", snapshot_probe
                ):
                    out = driver.COMMANDS["eval-scripts-apply"](
                        {
                            "db_path": db_path,
                            "agent_id": agent.agent_id,
                            "suggestion": {
                                "bucket": "A",
                                "root_cause": "放宽打断窗",
                                "can_auto_apply": True,
                                "patch": {"advanced_voice": {"interruption_ms": 700}},
                            },
                            "run_regression": True,
                        }
                    )
                self.assertTrue(out.get("ok"), out)
                self.assertEqual(len(snapshots), n_scripts * 2)
                pre_calls, post_calls = snapshots[:n_scripts], snapshots[n_scripts:]
                for snap in pre_calls:
                    self.assertIsNotNone(
                        snap, "基线（pre）必须带改前配置快照（否则拿新配置冒充）"
                    )
                    adv = snap.get("advanced_voice", {})
                    self.assertEqual(adv.get("max_pause_ms"), 900)
                    self.assertEqual(
                        adv.get("interruption_ms"),
                        350,
                        "快照必须是改前值（本次采纳把 350 改成 700）",
                    )
                for snap in post_calls:
                    self.assertIsNone(
                        snap, "复跑（post）不带快照：必须读 store 里的改后配置"
                    )
            finally:
                agents.close()
                scripts.close()

    def test_apply_regression_flip_uses_real_config_semantics(self) -> None:
        """（更正 #2b）真配置语义的 PASS→FAIL（Review Focus #3 / 裁定 A）：fake
        只按快照有无判分——带改前快照（pre）PASS、无快照（post）FAIL 的台词本
        必须被点名进 ``regressed_script_ids``；新旧配置都 FAIL 的不点名。与调用
        顺序无关：判分只看「当时模拟用的是哪份配置」。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            try:
                store = EvalScriptStore(db_path=db_path)
                x_id = "badcase-config-flip-x"
                store.save_script(
                    {
                        "script_id": x_id,
                        "title": "旧配置 PASS、新配置 FAIL（真回归）",
                        "agent_id": agent.agent_id,
                        "source_session_id": "consult-config-x",
                        "turns": [{"role": "customer", "text": "4090一个月多少钱"}],
                        "expectations": {"must_extract_fields": ["monthly_rent"]},
                    }
                )
                y_id = "badcase-config-flip-y"
                store.save_script(
                    {
                        "script_id": y_id,
                        "title": "新旧配置都 FAIL（不算回归）",
                        "agent_id": agent.agent_id,
                        "source_session_id": "consult-config-y",
                        "turns": [{"role": "customer", "text": "4070有货吗"}],
                        "expectations": {"must_extract_fields": ["monthly_rent"]},
                    }
                )
                store.close()

                pass_rr = {
                    "hung_up_at_turn": None,
                    "qa_grade": "PASS",
                    "extracted_fields": {"monthly_rent": 950},
                }
                fail_rr = {
                    "hung_up_at_turn": 1,
                    "qa_grade": "FAIL",
                    "extracted_fields": {},
                }

                def config_semantics_executor(
                    script, *, db_path=None, agent_id=None, agent_snapshot=None
                ):
                    sid = str(script.get("script_id"))
                    if sid == y_id:
                        return fail_rr  # 新旧配置都坏：不是这次采纳造成的
                    if sid == x_id:
                        # 采纳改坏：改前配置 PASS，改后配置 FAIL。
                        return pass_rr if agent_snapshot is not None else fail_rr
                    return pass_rr  # target（无预期门槛）：两轮都 PASS

                with patch.object(
                    driver, "_execute_script_simulation", config_semantics_executor
                ):
                    out = driver.COMMANDS["eval-scripts-apply"](
                        {
                            "db_path": db_path,
                            "agent_id": agent.agent_id,
                            "suggestion": {
                                "bucket": "A",
                                "root_cause": "放宽打断窗",
                                "can_auto_apply": True,
                                "patch": {"advanced_voice": {"interruption_ms": 700}},
                            },
                            "run_regression": True,
                        }
                    )
                self.assertTrue(out.get("ok"), out)
                regression = out["regression"]
                self.assertTrue(regression["ran"])
                self.assertEqual(
                    regression["regressed_script_ids"],
                    [x_id],
                    "真 PASS→FAIL 回归必须被点名（安全网不许静默失效）",
                )
                # passed/failed 取 post 计数：target PASS，x/y FAIL。
                self.assertEqual(regression["passed"], 1)
                self.assertEqual(regression["failed"], 2)
            finally:
                agents.close()
                scripts.close()


class ExecuteScriptSimulationTests(unittest.TestCase):
    """_execute_script_simulation 真身：挂断语义与离线复跑（executor 可替换层之下）。"""

    @staticmethod
    def _force_offline():
        """把 resolve_llm_endpoint 钉成无 Key，测试绝不触网（无论本机环境变量）。"""
        return patch(
            "services.ledger.phone_agent.event_extractor.resolve_llm_endpoint",
            return_value=("", "", "qwen-flash"),
        )

    def test_full_replay_reports_no_hangup(self) -> None:
        """台词本念完才结束（台词耗尽/道别）＝剧本设计，不算挂断。

        规格更正（控制器裁定 B）：旧行为把「2 句台词本完整复跑」记成
        hung_up_at_turn=2，让 must_not_hangup_before_turn=3 的自家预期必挂——
        假阳性。新语义：只有客户还有没念完的台词（turn_count < len(lines)）
        才记挂断轮数。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "eval-exec-replay.db")
            store = EvalScriptStore(db_path=db_path)
            record = store.save_script(
                {
                    "script_id": "badcase-exec-replay",
                    "title": "两句完整台词本",
                    "turns": [
                        {"role": "customer", "text": "4090一个月多少钱"},
                        {"role": "customer", "text": "押金多少"},
                    ],
                    "expectations": {"must_not_hangup_before_turn": 3},
                }
            )
            store.close()
            with self._force_offline():
                out = driver.COMMANDS["eval-scripts-run"](
                    {"db_path": db_path, "script_id": record.script_id, "execute": True}
                )
            self.assertTrue(out.get("ok"), out)
            self.assertTrue(out["passed"], out)
            self.assertIsNone(out["run_result"]["hung_up_at_turn"], out)

    def test_hangup_mapping_only_when_lines_remain(self) -> None:
        """挂断轮数只在「客户还有台词没念完」时记录（裁定 B 的映射表）。"""
        from services.conversation import simulated_call as sc_module

        cases = [
            # (end_reason, turn_count, lines, 期望 hung_up_at_turn)
            ("supplier_hangup", 2, ["a", "b"], None),  # 台词耗尽＝剧本设计
            ("supplier_hangup", 1, ["a", "b"], 1),  # 第 1 句后被掐断
            ("agent_farewell", 2, ["a", "b"], None),  # 自然道别
            ("agent_farewell", 1, ["a", "b"], 1),  # 没听完就道别＝提前挂断
            ("max_turns", 1, ["a", "b"], 1),
        ]
        for end_reason, turn_count, lines, expected in cases:
            with self.subTest(end_reason=end_reason, turn_count=turn_count):

                async def fake_run_simulated_call(**_kwargs):
                    return {
                        "end_reason": end_reason,
                        "turn_count": turn_count,
                        "judge": None,
                    }

                with self._force_offline():
                    with patch.object(
                        sc_module, "run_simulated_call", fake_run_simulated_call
                    ):
                        out = driver._execute_script_simulation({"lines": lines})
                self.assertEqual(out["hung_up_at_turn"], expected)
                self.assertIsNone(out["qa_grade"])
                self.assertEqual(out["extracted_fields"], {})

    def test_executor_without_lines_is_rejected(self) -> None:
        with self._force_offline():
            with self.assertRaises(ValueError) as ctx:
                driver._execute_script_simulation({"lines": []})
        self.assertIn("script_has_no_lines", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
