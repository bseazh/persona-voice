"""TDD tests for 坏案例台词本存储与判分（Core-4Loop 契约 #1 · W1 Day 2）。

锁定边界：
- checkpointer 增量建 ``eval_scripts`` 与 ``agent_versions`` 两张表（不新开存储位置）；
- ``EvalScriptStore`` CRUD 全链路（save/get/list/delete，接受 record 或 dict）；
- ``extract_from_call`` 只保留 customer 轮次、补默认 delay_ms、落 ``source_session_id``；
- ``export_sim_call_json`` 与 ``scripts/sim_call.py --script-file`` 100% 兼容；
- ``evaluate_script_expectations``：提前挂断 / 评级不符 / 漏采字段各判 FAIL 带 diff，
  全满足判 PASS。
- 方案 B 四桶分诊（Task 2）：``diagnose_bad_case`` 离线兜底 / LLM 注入两条路；
  ``apply_triage_suggestion`` 桶 C/D 硬拒、桶 A 参数钳制、桶 B 台词与 1,200 字守卫、
  改前整档版本快照；``rollback_agent_version`` 精确还原上一版。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from services.conversation.eval_script_store import (
    DEFAULT_TURN_DELAY_MS,
    EvalExpectations,
    EvalScriptRecord,
    EvalScriptStore,
    TriageSuggestion,
    apply_triage_suggestion,
    diagnose_bad_case,
    evaluate_script_expectations,
    list_agent_versions,
    rollback_agent_version,
    _render_static_head,
)
from services.conversation.simulated_call import load_script_config
from services.task.agent_store import AgentRecord, AgentStore
from services.task.runtime.checkpointer import SQLiteCheckpointer


def _mixed_transcript() -> list[dict]:
    """一通模拟真机逐字稿：AI 与 customer 交错，customer 有一句缺 delay_ms。"""
    return [
        {"speaker": "ai", "text": "您好，想跟您了解一下工作站租赁的行情。"},
        {"speaker": "customer", "text": "喂，你好，哪位？", "delay_ms": 500},
        {"speaker": "ai", "text": "我这边做算力设备租赁，想问下4090一个月多少钱。"},
        # 用 role 键的条目也应被识别（与 scoring._turn_speaker 同款宽容读取）。
        {"role": "customer", "text": "我们不做4070，只做4090，一台一个月两千八。"},
        {"speaker": "customer", "text": "嗯嗯。", "delay_ms": 600},
    ]


class CheckpointerSchemaTests(unittest.TestCase):
    def test_schema_creates_eval_scripts_and_agent_versions_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            with SQLiteCheckpointer(db_path=Path(tmpdir) / "schema.db") as cp:
                names = {
                    row["name"]
                    for row in cp.connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    ).fetchall()
                }
        self.assertIn("eval_scripts", names)
        self.assertIn("agent_versions", names)


class EvalScriptStoreCrudTests(unittest.TestCase):
    def _store(self, tmpdir: str) -> EvalScriptStore:
        return EvalScriptStore(Path(tmpdir) / "eval-scripts.db")

    def _sample_dict(self, script_id: str) -> dict:
        return {
            "script_id": script_id,
            "title": "真机复盘：对方只做4090且中途插入嗯嗯",
            "agent_id": "workstation-rental",
            "source_session_id": "consult-20261228-xxxx",
            "turns": [
                {"role": "customer", "text": "喂你好哪位", "delay_ms": 400},
                {"role": "customer", "text": "我们不做4070，只做4090", "delay_ms": 600},
            ],
            "expectations": {
                "must_not_hangup_before_turn": 3,
                "expected_grade": "A",
                "must_extract_fields": ["gpu_model", "monthly_price"],
            },
        }

    def test_crud_round_trip_accepts_record_and_dict(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = self._store(tmpdir)
            saved = store.save_script(self._sample_dict("badcase-20261228-workstation-01"))
            self.assertIsInstance(saved, EvalScriptRecord)
            self.assertIsInstance(saved.expectations, EvalExpectations)
            self.assertEqual(saved.expectations.must_not_hangup_before_turn, 3)
            self.assertEqual(saved.expectations.must_extract_fields, ["gpu_model", "monthly_price"])

            fetched = store.get_script("badcase-20261228-workstation-01")
            self.assertIsNotNone(fetched)
            assert fetched is not None
            self.assertEqual(fetched.title, "真机复盘：对方只做4090且中途插入嗯嗯")
            self.assertEqual(fetched.agent_id, "workstation-rental")
            self.assertEqual(fetched.source_session_id, "consult-20261228-xxxx")
            self.assertEqual(
                fetched.turns,
                [
                    {"role": "customer", "text": "喂你好哪位", "delay_ms": 400},
                    {"role": "customer", "text": "我们不做4070，只做4090", "delay_ms": 600},
                ],
            )
            self.assertEqual(fetched.expectations.expected_grade, "A")

            # record 对象回存（更新）同样接受。
            saved.title = "改过的标题"
            updated = store.save_script(saved)
            self.assertIsInstance(updated, EvalScriptRecord)
            refetched = store.get_script("badcase-20261228-workstation-01")
            assert refetched is not None
            self.assertEqual(refetched.title, "改过的标题")

            self.assertTrue(store.delete_script("badcase-20261228-workstation-01"))
            self.assertIsNone(store.get_script("badcase-20261228-workstation-01"))
            self.assertFalse(store.delete_script("badcase-20261228-workstation-01"))
            store.close()

    def test_save_script_generates_script_id_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = self._store(tmpdir)
            payload = self._sample_dict("")
            payload.pop("script_id")
            saved = store.save_script(payload)
            self.assertTrue(saved.script_id.startswith("badcase-"))
            self.assertIsNotNone(store.get_script(saved.script_id))
            store.close()

    def test_upsert_preserves_created_at_and_refreshes_updated_at(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = self._store(tmpdir)
            first = store.save_script(self._sample_dict("badcase-a"))
            second = store.save_script(self._sample_dict("badcase-a"))
            self.assertEqual(second.created_at, first.created_at)
            self.assertGreaterEqual(second.updated_at, first.updated_at)
            store.close()

    def test_list_scripts_filters_by_agent_and_respects_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = self._store(tmpdir)
            for sid, agent in (
                ("badcase-a", "workstation-rental"),
                ("badcase-b", "workstation-rental"),
                ("badcase-c", "gpu-server"),
            ):
                payload = self._sample_dict(sid)
                payload["agent_id"] = agent
                store.save_script(payload)

            self.assertEqual({r.script_id for r in store.list_scripts()}, {"badcase-a", "badcase-b", "badcase-c"})
            self.assertEqual(
                {r.script_id for r in store.list_scripts(agent_id="workstation-rental")},
                {"badcase-a", "badcase-b"},
            )
            self.assertEqual(len(store.list_scripts(limit=2)), 2)
            self.assertEqual(store.list_scripts(agent_id="no-such-agent"), [])
            store.close()


class ExtractFromCallTests(unittest.TestCase):
    def test_extract_keeps_only_customer_turns_and_persists_source_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = EvalScriptStore(Path(tmpdir) / "eval-scripts.db")
            record = store.extract_from_call(
                "consult-20261228-xxxx",
                _mixed_transcript(),
                title="真机复盘：对方只做4090",
                agent_id="workstation-rental",
                expectations={
                    "must_not_hangup_before_turn": 3,
                    "expected_grade": "A",
                    "must_extract_fields": ["gpu_model", "monthly_price"],
                },
            )
            self.assertIsInstance(record, EvalScriptRecord)
            self.assertTrue(record.script_id.startswith("badcase-"))
            self.assertEqual(record.source_session_id, "consult-20261228-xxxx")
            self.assertEqual(record.agent_id, "workstation-rental")
            self.assertEqual(
                record.turns,
                [
                    {"role": "customer", "text": "喂，你好，哪位？", "delay_ms": 500},
                    {"role": "customer", "text": "我们不做4070，只做4090，一台一个月两千八。", "delay_ms": DEFAULT_TURN_DELAY_MS},
                    {"role": "customer", "text": "嗯嗯。", "delay_ms": 600},
                ],
            )
            self.assertEqual(record.expectations.must_not_hangup_before_turn, 3)
            self.assertEqual(record.expectations.must_extract_fields, ["gpu_model", "monthly_price"])

            fetched = store.get_script(record.script_id)
            self.assertIsNotNone(fetched)
            assert fetched is not None
            self.assertEqual(fetched.source_session_id, "consult-20261228-xxxx")
            self.assertEqual(fetched.turns, record.turns)
            self.assertEqual(fetched.expectations, record.expectations)
            store.close()

    def test_extract_defaults_expectations_when_none_given(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = EvalScriptStore(Path(tmpdir) / "eval-scripts.db")
            record = store.extract_from_call(
                "s1",
                [{"speaker": "customer", "text": "不聊了"}],
                title="无预期案例",
                agent_id="a1",
            )
            self.assertEqual(record.expectations, EvalExpectations())
            store.close()

    def test_extract_ai_only_transcript_yields_empty_turns(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = EvalScriptStore(Path(tmpdir) / "eval-scripts.db")
            record = store.extract_from_call(
                "s2", [{"speaker": "ai", "text": "您好？"}], title="空案例", agent_id="a1"
            )
            self.assertEqual(record.turns, [])
            self.assertIsNotNone(store.get_script(record.script_id))
            store.close()


class ExportSimCallJsonTests(unittest.TestCase):
    def test_export_matches_sim_call_script_format(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = EvalScriptStore(Path(tmpdir) / "eval-scripts.db")
            record = store.extract_from_call(
                "consult-20261228-xxxx",
                _mixed_transcript(),
                title="真机复盘：对方只做4090",
                agent_id="workstation-rental",
            )
            exported = store.export_sim_call_json(record.script_id)
            self.assertEqual(
                set(exported.keys()),
                {
                    "_comment",
                    "lines",
                    "script_id",
                    "source_session_id",
                    "agent_id",
                    "turns",
                    "expectations",
                },
            )
            self.assertIn(record.title, exported["_comment"])
            self.assertEqual(
                exported["lines"],
                [
                    "喂，你好，哪位？",
                    "我们不做4070，只做4090，一台一个月两千八。",
                    "嗯嗯。",
                ],
            )
            self.assertTrue(all(isinstance(line, str) for line in exported["lines"]))
            self.assertEqual(exported["script_id"], record.script_id)
            self.assertEqual(exported["source_session_id"], "consult-20261228-xxxx")
            self.assertEqual(exported["agent_id"], "workstation-rental")

            # 真实消费者验收：落盘后用 sim_call.py 同款加载器读回，必须 100% 兼容。
            export_path = Path(tmpdir) / "exported.json"
            export_path.write_text(json.dumps(exported, ensure_ascii=False), encoding="utf-8")
            config = load_script_config(export_path)
            self.assertEqual(config["lines"], exported["lines"])
            self.assertIsNone(config["opening_asr"])
            store.close()

    def test_export_missing_script_raises_key_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store = EvalScriptStore(Path(tmpdir) / "eval-scripts.db")
            with self.assertRaises(KeyError):
                store.export_sim_call_json("badcase-not-exist")
            store.close()


class EvaluateExpectationsTests(unittest.TestCase):
    def test_early_hangup_fails_with_diff(self) -> None:
        result = evaluate_script_expectations(
            {"hung_up_at_turn": 2, "qa_grade": None, "extracted_fields": {}},
            EvalExpectations(must_not_hangup_before_turn=3),
        )
        self.assertFalse(result["passed"])
        self.assertEqual(
            result["diffs"],
            [{"field": "must_not_hangup_before_turn", "expected": 3, "actual": 2}],
        )

    def test_grade_mismatch_fails_with_diff(self) -> None:
        result = evaluate_script_expectations(
            {"hung_up_at_turn": None, "qa_grade": "b", "extracted_fields": {}},
            EvalExpectations(expected_grade="A"),
        )
        self.assertFalse(result["passed"])
        self.assertEqual(
            result["diffs"],
            [{"field": "expected_grade", "expected": "A", "actual": "b"}],
        )

    def test_missing_or_empty_extract_fields_fail_with_diffs(self) -> None:
        result = evaluate_script_expectations(
            {
                "hung_up_at_turn": None,
                "qa_grade": None,
                "extracted_fields": {"gpu_model": "4090", "monthly_price": ""},
            },
            EvalExpectations(must_extract_fields=["gpu_model", "monthly_price"]),
        )
        self.assertFalse(result["passed"])
        self.assertEqual(
            result["diffs"],
            [{"field": "must_extract_fields:monthly_price", "expected": "非空", "actual": ""}],
        )

    def test_multiple_violations_report_every_diff(self) -> None:
        result = evaluate_script_expectations(
            {"hung_up_at_turn": 2, "qa_grade": "C", "extracted_fields": {}},
            EvalExpectations(
                must_not_hangup_before_turn=5,
                expected_grade="A",
                must_extract_fields=["gpu_model"],
            ),
        )
        self.assertFalse(result["passed"])
        self.assertEqual(
            [d["field"] for d in result["diffs"]],
            [
                "must_not_hangup_before_turn",
                "expected_grade",
                "must_extract_fields:gpu_model",
            ],
        )

    def test_all_satisfied_passes_with_empty_diffs(self) -> None:
        result = evaluate_script_expectations(
            {
                "hung_up_at_turn": None,
                "qa_grade": "A",
                "extracted_fields": {"gpu_model": "4090", "monthly_price": 2800},
            },
            EvalExpectations(
                must_not_hangup_before_turn=3,
                expected_grade="A",
                must_extract_fields=["gpu_model", "monthly_price"],
            ),
        )
        self.assertEqual(result, {"passed": True, "diffs": []})

    def test_unset_expectation_fields_are_skipped(self) -> None:
        # 预期全缺省 = 不设任何门槛，任何复跑结果都判 PASS。
        result = evaluate_script_expectations(
            {"hung_up_at_turn": 1, "qa_grade": "F", "extracted_fields": {}},
            EvalExpectations(),
        )
        self.assertEqual(result, {"passed": True, "diffs": []})

    def test_accepts_plain_dict_expectations(self) -> None:
        result = evaluate_script_expectations(
            {"hung_up_at_turn": None, "qa_grade": "A", "extracted_fields": {}},
            {"expected_grade": "A"},
        )
        self.assertEqual(result, {"passed": True, "diffs": []})


# ---------------------------------------------------------------------------
# 方案 B：AI 四桶白盒分诊（Task 2）
# ---------------------------------------------------------------------------


def _plan_b_env(tmpdir: str):
    """一整套分诊环境：同一个 SQLite 里建 Agent、坏案例台词本与版本表。"""
    db_path = Path(tmpdir) / "plan-b.db"
    agents = AgentStore(db_path=db_path)
    agent = agents.clone_from_profile("workstation_rental_dual", name="分诊测试智能体")
    scripts = EvalScriptStore(db_path=db_path)
    target = scripts.extract_from_call(
        "consult-plan-b-1",
        [{"speaker": "customer", "text": "4090一个月多少钱"}],
        title="坏案例：AI 提前挂断",
        agent_id=agent.agent_id,
    )
    return db_path, agents, agent, scripts, target


class PlanBApplyGuardsTests(unittest.TestCase):
    """桶 C/D 硬拒、桶 A 参数钳制、桶 B 守卫：全部在任何写动作之前生效。"""

    def test_apply_bucket_c_and_d_hard_blocked_before_any_mutation(self) -> None:
        for bucket in ("C", "D"):
            with self.subTest(bucket=bucket):
                with tempfile.TemporaryDirectory() as tmpdir:
                    db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
                    before = agents.get_agent(agent.agent_id)
                    suggestion = TriageSuggestion(
                        bucket=bucket,
                        root_cause="疑似记账脑漏记价格字段",
                        turn_index=2,
                        can_auto_apply=False,
                        patch={"diagnosis": "仅诊断报告，不落配置"},
                    )
                    with self.assertRaises(ValueError) as ctx:
                        apply_triage_suggestion(agent.agent_id, suggestion, db_path=db_path)
                    self.assertIn("bucket_not_auto_applicable", str(ctx.exception))

                    after = agents.get_agent(agent.agent_id)
                    self.assertEqual(after.model_dump(), before.model_dump())
                    # 守卫必须在写任何数据之前生效：连版本快照都不许有。
                    self.assertEqual(list_agent_versions(agent.agent_id, db_path=db_path), [])
                    agents.close()
                    scripts.close()

    def test_apply_auto_apply_false_is_rejected_same_as_c_d(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            before = agents.get_agent(agent.agent_id)
            suggestion = TriageSuggestion(
                bucket="A",
                root_cause="参数建议但未过守卫",
                can_auto_apply=False,
                patch={"advanced_voice": {"max_pause_ms": 1200}},
            )
            with self.assertRaises(ValueError) as ctx:
                apply_triage_suggestion(agent.agent_id, suggestion, db_path=db_path)
            self.assertIn("bucket_not_auto_applicable", str(ctx.exception))
            self.assertEqual(
                agents.get_agent(agent.agent_id).model_dump(), before.model_dump()
            )
            agents.close()
            scripts.close()

    def test_apply_bucket_a_out_of_range_values_strictly_clamped(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            suggestion = TriageSuggestion(
                bucket="A",
                root_cause="AI 反复被误打断，放宽打断与判停参数",
                turn_index=1,
                can_auto_apply=True,
                patch={
                    "advanced_voice": {"max_pause_ms": 99999, "tts_speed": 9.9},
                    "skill_overrides": {"vad": {"timeout_s": 99999}},
                },
            )
            result = apply_triage_suggestion(agent.agent_id, suggestion, db_path=db_path)
            self.assertTrue(result["ok"])
            adv = result["agent"]["advanced_voice"]
            self.assertEqual(adv["max_pause_ms"], 2000)
            self.assertEqual(adv["tts_speed"], 1.4)
            saved_overrides = result["agent"]["task_spec"]["prompt_config"]["skill_overrides"]
            self.assertEqual(saved_overrides["vad"]["timeout_s"], 30.0)
            agents.close()
            scripts.close()

    def test_apply_bucket_a_unknown_keys_rejected_and_agent_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            before = agents.get_agent(agent.agent_id)
            for patch in (
                {"advanced_voice": {"no_such_knob": 1}},
                {"skill_overrides": {"vad": {"timeout_s": 2.0, "mystery_key": 3}}},
                {"skill_overrides": {"hello_ladder": {"unknown_rule_param": 1}}},
                {"totally_unknown_section": {"x": 1}},
                {},
            ):
                with self.subTest(patch=patch):
                    suggestion = TriageSuggestion(
                        bucket="A",
                        root_cause="带未知键的建议",
                        can_auto_apply=True,
                        patch=patch,
                    )
                    with self.assertRaises(ValueError):
                        apply_triage_suggestion(agent.agent_id, suggestion, db_path=db_path)
            self.assertEqual(
                agents.get_agent(agent.agent_id).model_dump(), before.model_dump()
            )
            self.assertEqual(list_agent_versions(agent.agent_id, db_path=db_path), [])
            agents.close()
            scripts.close()

    def test_apply_bucket_a_hotwords_addition_saves_version_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            suggestion = TriageSuggestion(
                bucket="A",
                root_cause="对方说 H3C 常被听成华三，补热词",
                turn_index=2,
                can_auto_apply=True,
                patch={"hotwords": ["H3C", "H3C", "  ", "DDR5-5600"]},
            )
            result = apply_triage_suggestion(agent.agent_id, suggestion, db_path=db_path)
            self.assertTrue(result["ok"])
            self.assertTrue(result["version_id"])
            self.assertEqual(
                result["agent"]["advanced_voice"]["hotwords"], ["H3C", "DDR5-5600"]
            )
            versions = list_agent_versions(agent.agent_id, db_path=db_path)
            self.assertEqual(len(versions), 1)
            self.assertEqual(versions[0]["version"], 1)
            self.assertEqual(versions[0]["version_id"], result["version_id"])
            agents.close()
            scripts.close()

    def test_apply_bucket_b_verbatim_quote_rejected_before_save(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            before = agents.get_agent(agent.agent_id)
            suggestion = TriageSuggestion(
                bucket="B",
                root_cause="对方问发货时容易接不上",
                can_auto_apply=True,
                patch={
                    "mode": "add",
                    "guideline": {
                        "id": "triage-shipping",
                        "on": "always",
                        "when": "对方问发货",
                        "do": "照念「我们明天一定给您发货请放心好了」这句承诺",
                    },
                },
            )
            with self.assertRaises(ValueError) as ctx:
                apply_triage_suggestion(agent.agent_id, suggestion, db_path=db_path)
            self.assertIn("台词", str(ctx.exception))
            self.assertEqual(
                agents.get_agent(agent.agent_id).model_dump(), before.model_dump()
            )
            self.assertEqual(list_agent_versions(agent.agent_id, db_path=db_path), [])
            agents.close()
            scripts.close()

    def test_apply_bucket_b_prompt_over_1200_chars_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            before = agents.get_agent(agent.agent_id)
            self.assertLessEqual(len(before.system_prompt), 1200)
            suggestion = TriageSuggestion(
                bucket="B",
                root_cause="想补一条超长准则",
                can_auto_apply=True,
                patch={
                    "mode": "add",
                    "guideline": {
                        "id": "triage-verbose",
                        "on": "always",
                        "when": "任何情况",
                        "do": "遇到任何情况都要先确认对方还在听再继续追问价格和货期，绝不能主动结束通话，还要逐项确认型号数量租期售后等全部细节都问完整" * 12,
                    },
                },
            )
            with self.assertRaises(ValueError) as ctx:
                apply_triage_suggestion(agent.agent_id, suggestion, db_path=db_path)
            self.assertIn("1200", str(ctx.exception))
            self.assertEqual(
                agents.get_agent(agent.agent_id).model_dump(), before.model_dump()
            )
            self.assertEqual(list_agent_versions(agent.agent_id, db_path=db_path), [])
            agents.close()
            scripts.close()


class PlanBApplyRegressionAndRollbackTests(unittest.TestCase):
    """合法桶 A/B 落档、回归上报 regressed_script_ids 与精确回滚。"""

    def _regression_runner_with_regression(self, calls: list):
        def _runner(agent_id: str) -> dict:
            calls.append(agent_id)
            return {
                "passed": 1,
                "failed": 1,
                "regressed_script_ids": ["badcase-old-1"],
                "results": [{"script_id": "badcase-old-1", "passed": False}],
            }

        return _runner

    def test_apply_bucket_b_valid_adds_guideline_and_runs_regression(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            calls: list = []
            suggestion = TriageSuggestion(
                bucket="B",
                root_cause="对方报价后 AI 没有追细节就道别",
                turn_index=4,
                can_auto_apply=True,
                patch={
                    "mode": "add",
                    "guideline": {
                        "id": "triage-chase-details",
                        "on": "always",
                        "when": "对方刚报完价",
                        "do": "接着确认现货和供货时间，再继续问租期档位",
                    },
                },
            )
            result = apply_triage_suggestion(
                agent.agent_id,
                suggestion,
                db_path=db_path,
                run_regression_fn=self._regression_runner_with_regression(calls),
            )
            self.assertTrue(result["ok"])
            self.assertTrue(result["version_id"])
            self.assertEqual(calls, [agent.agent_id])
            # ran=True 是评审新增的回归契约（与未跑回归的全零默认区分开）。
            self.assertEqual(
                result["regression"],
                {
                    "ran": True,
                    "passed": 1,
                    "failed": 1,
                    "regressed_script_ids": ["badcase-old-1"],
                    "results": [{"script_id": "badcase-old-1", "passed": False}],
                },
            )
            saved = agents.get_agent(agent.agent_id)
            guideline_ids = [
                g["id"] for g in saved.task_spec["prompt_config"]["guidelines"]
            ]
            self.assertIn("triage-chase-details", guideline_ids)
            versions = list_agent_versions(agent.agent_id, db_path=db_path)
            self.assertEqual(len(versions), 1)
            self.assertEqual(versions[0]["version"], 1)

            # 第二次采纳：版本号按 agent 递增到 2。
            suggestion2 = suggestion.model_copy(deep=True)
            suggestion2.patch["guideline"]["id"] = "triage-second"
            result2 = apply_triage_suggestion(agent.agent_id, suggestion2, db_path=db_path)
            versions2 = list_agent_versions(agent.agent_id, db_path=db_path)
            self.assertEqual(len(versions2), 2)
            self.assertEqual(
                sorted(v["version"] for v in versions2), [1, 2]
            )
            self.assertEqual(versions2[0]["version"], 2)
            agents.close()
            scripts.close()

    def test_rollback_restores_exact_prior_system_prompt_and_advanced_voice(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            prior = agents.get_agent(agent.agent_id)

            suggestion = TriageSuggestion(
                bucket="A",
                root_cause="放宽打断参数并补热词",
                can_auto_apply=True,
                patch={
                    "advanced_voice": {"max_pause_ms": 1500},
                    "skill_overrides": {"barge_in": {"guard_s": 2.0}},
                    "hotwords": ["H3C"],
                },
            )
            calls: list = []
            result = apply_triage_suggestion(
                agent.agent_id,
                suggestion,
                db_path=db_path,
                run_regression_fn=self._regression_runner_with_regression(calls),
            )
            # 回归上报了回归坏案例：先把改坏的那一版落库，再精确回滚。
            self.assertEqual(result["regression"]["regressed_script_ids"], ["badcase-old-1"])
            mutated = agents.get_agent(agent.agent_id)
            self.assertNotEqual(
                mutated.advanced_voice, prior.advanced_voice
            )

            rolled = rollback_agent_version(
                agent.agent_id, result["version_id"], db_path=db_path
            )
            self.assertTrue(rolled["ok"])
            restored = rolled["agent"]
            self.assertEqual(restored["system_prompt"], prior.system_prompt)
            self.assertEqual(restored["advanced_voice"], prior.advanced_voice)
            self.assertEqual(restored["task_spec"], prior.task_spec)
            self.assertEqual(restored["name"], prior.name)

            # 回滚后再采纳一次：版本号继续递增（历史快照行保留，不删不串号）。
            again = apply_triage_suggestion(agent.agent_id, suggestion, db_path=db_path)
            versions = list_agent_versions(agent.agent_id, db_path=db_path)
            self.assertEqual([v["version"] for v in versions], [2, 1])
            self.assertEqual(again["version_id"], versions[0]["version_id"])
            agents.close()
            scripts.close()

    def test_rollback_unknown_version_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            with self.assertRaises(ValueError):
                rollback_agent_version(agent.agent_id, "av-not-exist", db_path=db_path)
            agents.close()
            scripts.close()

    def test_apply_bucket_b_syncs_rendered_system_prompt(self) -> None:
        # 评审 Important #1：桶 B 采纳后，编辑器可见的 system_prompt 必须是
        # 改后渲染头（含新准则），不得停留在旧文本、与新 guidelines 自相矛盾。
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            before = agents.get_agent(agent.agent_id)
            suggestion = TriageSuggestion(
                bucket="B",
                root_cause="对方报价后 AI 没有追细节就道别",
                turn_index=4,
                can_auto_apply=True,
                patch={
                    "mode": "add",
                    "guideline": {
                        "id": "triage-sync-head",
                        "on": "always",
                        "when": "对方刚报完价",
                        "do": "接着确认现货和供货时间再问租期档位",
                    },
                },
            )
            result = apply_triage_suggestion(agent.agent_id, suggestion, db_path=db_path)
            self.assertTrue(result["ok"])
            saved = agents.get_agent(agent.agent_id)
            self.assertIn(
                "对方刚报完价→接着确认现货和供货时间再问租期档位", saved.system_prompt
            )
            self.assertNotEqual(saved.system_prompt, before.system_prompt)
            self.assertLessEqual(len(saved.system_prompt), 1200)
            # 返回的 agent dict 携带同一份渲染头。
            self.assertEqual(result["agent"]["system_prompt"], saved.system_prompt)
            agents.close()
            scripts.close()

    def test_regression_runner_failure_is_reported_not_raised(self) -> None:
        # 评审 Minor #2：runner 抛异常不能把异常抛给调用方——否则 agent 已改、
        # 却拿不到 version_id 没法回滚。失败必须收敛成 regression["error"]。
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)

            def _boom(agent_id: str) -> dict:
                raise RuntimeError("复跑炸了")

            suggestion = TriageSuggestion(
                bucket="A",
                root_cause="补热词",
                can_auto_apply=True,
                patch={"hotwords": ["H3C"]},
            )
            result = apply_triage_suggestion(
                agent.agent_id, suggestion, db_path=db_path, run_regression_fn=_boom
            )
            self.assertTrue(result["ok"])
            self.assertTrue(result["version_id"])
            self.assertFalse(result["regression"]["ran"])
            self.assertIn("复跑炸了", result["regression"]["error"])
            # 变更本身照常落档，且拿到了可回滚的 version_id。
            self.assertEqual(
                agents.get_agent(agent.agent_id).advanced_voice["hotwords"], ["H3C"]
            )
            agents.close()
            scripts.close()

    def test_regression_ran_flag_distinguishes_real_run_from_default(self) -> None:
        # 评审 Minor #3：默认全零回归与「真跑且全过」必须可区分。
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)

            def _ok(agent_id: str) -> dict:
                return {"passed": 2, "failed": 0, "regressed_script_ids": []}

            first = apply_triage_suggestion(
                agent.agent_id,
                TriageSuggestion(
                    bucket="A",
                    root_cause="放宽判停",
                    can_auto_apply=True,
                    patch={"advanced_voice": {"max_pause_ms": 1200}},
                ),
                db_path=db_path,
            )
            self.assertFalse(first["regression"]["ran"])

            second = apply_triage_suggestion(
                agent.agent_id,
                TriageSuggestion(
                    bucket="A",
                    root_cause="再放宽判停",
                    can_auto_apply=True,
                    patch={"advanced_voice": {"max_pause_ms": 1500}},
                ),
                db_path=db_path,
                run_regression_fn=_ok,
            )
            self.assertTrue(second["regression"]["ran"])
            self.assertEqual(
                second["regression"]["regressed_script_ids"], []
            )
            agents.close()
            scripts.close()


class PlanBDiagnoseTests(unittest.TestCase):
    """diagnose_bad_case：离线确定性兜底 + 可注入 llm_complete 两条路。"""

    def test_diagnose_missing_script_raises_key_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            with self.assertRaises(KeyError):
                diagnose_bad_case("badcase-not-exist", [], db_path=db_path)
            agents.close()
            scripts.close()

    def test_diagnose_interruption_marker_maps_to_bucket_a_with_param_patch(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            trace = [
                {"turn_index": 1, "speaker": "ai", "text": "您好，想咨询下工作站租赁（被打断）"},
                {"turn_index": 2, "speaker": "customer", "text": "喂？"},
            ]
            suggestion = diagnose_bad_case(target.script_id, trace, db_path=db_path)
            self.assertIsInstance(suggestion, TriageSuggestion)
            self.assertEqual(suggestion.bucket, "A")
            self.assertTrue(suggestion.can_auto_apply)
            self.assertEqual(suggestion.turn_index, 1)
            self.assertTrue(suggestion.patch)
            agents.close()
            scripts.close()

    def test_diagnose_duplicate_reask_after_digit_answer_maps_to_bucket_c(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            trace = [
                {"turn_index": 1, "speaker": "ai", "text": "请问一个月租金大概是多少呢？"},
                {"turn_index": 2, "speaker": "customer", "text": "一个月2800，含税。"},
                {"turn_index": 3, "speaker": "ai", "text": "请问一个月租金大概是多少呢？"},
            ]
            suggestion = diagnose_bad_case(target.script_id, trace, db_path=db_path)
            self.assertEqual(suggestion.bucket, "C")
            self.assertFalse(suggestion.can_auto_apply)
            self.assertEqual(suggestion.turn_index, 3)
            agents.close()
            scripts.close()

    def test_diagnose_no_signal_defaults_to_bucket_b_without_fabricated_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            trace = [
                {"turn_index": 1, "speaker": "customer", "text": "你们这边做什么的？"},
                {"turn_index": 2, "speaker": "ai", "text": "做算力设备租赁的。"},
            ]
            suggestion = diagnose_bad_case(target.script_id, trace, db_path=db_path)
            self.assertEqual(suggestion.bucket, "B")
            self.assertTrue(suggestion.can_auto_apply)
            # 离线兜底不代写话术：准则文本必须来自 LLM 或人工，patch 留空。
            self.assertEqual(suggestion.patch, {})
            agents.close()
            scripts.close()

    def test_diagnose_uses_injected_llm_completion(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            prompts: list[str] = []

            def _llm(prompt: str) -> str:
                prompts.append(prompt)
                return json.dumps(
                    {
                        "bucket": "A",
                        "root_cause": "对方说 H3C 未被识别",
                        "turn_index": 2,
                        "patch": {"hotwords": ["H3C"]},
                    },
                    ensure_ascii=False,
                )

            suggestion = diagnose_bad_case(
                target.script_id,
                [{"turn_index": 2, "speaker": "customer", "text": "我们只做H3C"}],
                llm_complete=_llm,
                db_path=db_path,
            )
            self.assertEqual(len(prompts), 1)
            self.assertEqual(suggestion.bucket, "A")
            self.assertEqual(suggestion.patch, {"hotwords": ["H3C"]})
            self.assertTrue(suggestion.can_auto_apply)
            agents.close()
            scripts.close()

    def test_diagnose_llm_garbage_or_invalid_bucket_falls_back_to_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path, agents, agent, scripts, target = _plan_b_env(tmpdir)
            trace = [
                {"turn_index": 1, "speaker": "customer", "text": "你们这边做什么的？"},
                {"turn_index": 2, "speaker": "ai", "text": "做算力设备租赁的。"},
            ]
            for bad_reply in ("抱歉我不知道", json.dumps({"bucket": "Z"})):
                with self.subTest(reply=bad_reply):

                    def _llm(prompt: str, _reply=bad_reply) -> str:
                        return _reply

                    suggestion = diagnose_bad_case(
                        target.script_id, trace, llm_complete=_llm, db_path=db_path
                    )
                    self.assertEqual(suggestion.bucket, "B")
            agents.close()
            scripts.close()


class PlanBParkedMinorTests(unittest.TestCase):
    def test_grade_normalization_toleration_is_intentional_and_locked(self) -> None:
        # 锁定现状（Task 1 review 遗留项）：判分器对评级做去空白+大写归一，
        # 与「逐字比对」的钉死口径有偏差。此断言把这条宽容路径显式固定下来，
        # 防止未来无意识地在两种行为之间摆动；要改回严格比对先改本测试与规格。
        result = evaluate_script_expectations(
            {"hung_up_at_turn": None, "qa_grade": "a", "extracted_fields": {}},
            EvalExpectations(expected_grade="A"),
        )
        self.assertEqual(result, {"passed": True, "diffs": []})


class StaticHeadFallbackTests(unittest.TestCase):
    """终审（W1 Day 4）裁定的 fast-follow，与 17ebb3b 同类缺陷。

    ``_render_static_head`` 的空 task_spec 回退分支曾用不存在的
    ``TransactionType.OTHER`` 与 FieldSpec 旧字段名（key/data_type/required），
    任何未来调用者一进来就 AttributeError/ValidationError。桶 B 守卫
    （``bucket_b_requires_task_spec``）目前使该分支经 apply_triage_suggestion
    不可达，所以按终审裁定直接经模块接口调用私有助手做锁定现状式防回归。
    """

    def test_empty_task_spec_fallback_is_schema_valid_and_renderable(self) -> None:
        # 防回归：空 task_spec 回退分支须可运行（终审裁定 fast-follow，当前不可达路径）
        agent = AgentRecord(agent_id="agent_fallback_1", name="回退分支测试智能体")
        rendered = _render_static_head(agent, {})
        self.assertIsInstance(rendered, str)
        self.assertTrue(rendered.strip())


if __name__ == "__main__":
    unittest.main()
