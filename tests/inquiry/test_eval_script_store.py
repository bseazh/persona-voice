"""TDD tests for 坏案例台词本存储与判分（Core-4Loop 契约 #1 · W1 Day 2）。

锁定边界：
- checkpointer 增量建 ``eval_scripts`` 与 ``agent_versions`` 两张表（不新开存储位置）；
- ``EvalScriptStore`` CRUD 全链路（save/get/list/delete，接受 record 或 dict）；
- ``extract_from_call`` 只保留 customer 轮次、补默认 delay_ms、落 ``source_session_id``；
- ``export_sim_call_json`` 与 ``scripts/sim_call.py --script-file`` 100% 兼容；
- ``evaluate_script_expectations``：提前挂断 / 评级不符 / 漏采字段各判 FAIL 带 diff，
  全满足判 PASS。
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
    evaluate_script_expectations,
)
from services.conversation.simulated_call import load_script_config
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


if __name__ == "__main__":
    unittest.main()
