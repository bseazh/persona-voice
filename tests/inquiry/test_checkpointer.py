"""0-Token unit tests for M7/T7.2 zero-config SQLite Checkpointer.

Uses only ``:memory:`` and ``tempfile.TemporaryDirectory`` so zero ``data/*.db``
files are ever created inside the repository.
"""
from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from services.task.main_agent import (
    analyze_call_feedback,
    apply_feedback_suggestions,
    load_profile,
    parse_requirement_universal,
)
from services.task.runtime import (
    DB_PATH_ENV_VAR,
    DEFAULT_DB_PATH,
    SQLiteCheckpointer,
    append_revision,
    list_tasks,
    load_revisions,
    load_sessions,
    load_task,
    resolve_db_path,
    restore_checkpoint,
    save_session,
    save_task,
)
from services.task.schemas import CallResult, HangupReason, OfferQuote


class SQLiteCheckpointerTests(unittest.TestCase):
    def test_schema_creates_exact_three_tables_and_columns(self) -> None:
        with SQLiteCheckpointer(":memory:") as cp:
            tables = {
                row[0]
                for row in cp._conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            }
            self.assertEqual(
                tables,
                {
                    "inquiry_tasks",
                    "supplier_sessions",
                    "task_revisions",
                    "qa_reports",
                    "eval_runs",
                    "supplier_memories",
                    "skill_groups",
                    "skill_items",
                    "plugin_configs",
                    "crm_leads",
                    "crm_blacklist",
                    "redial_jobs",
                    "outreach_logs",
                    "kb_candidates",
                    "agent_groups",
                    "agents",
                    "campaign_groups",
                    "campaigns",
                    "risk_rules",
                    "qa_templates",
                    "call_time_rules",
                    "knowledge_bases",
                    "kb_items",
                    "intention_groups",
                    "prompt_templates",
                    "crm_saved_filters",
                    "crm_follow_logs",
                    # Core-4Loop 契约 #1（W1 Day 2）：坏案例台词本与人设版本快照。
                    "eval_scripts",
                    "agent_versions",
                },
            )

            task_cols = {row[1] for row in cp._conn.execute("PRAGMA table_info(inquiry_tasks)").fetchall()}
            self.assertEqual(
                task_cols, {"task_id", "title", "profile_id", "revision", "spec_json", "updated_at"}
            )
            sess_cols = {row[1] for row in cp._conn.execute("PRAGMA table_info(supplier_sessions)").fetchall()}
            self.assertEqual(
                sess_cols,
                {"session_id", "task_id", "supplier_id", "status", "state_json", "result_json", "updated_at"},
            )
            rev_cols = {row[1] for row in cp._conn.execute("PRAGMA table_info(task_revisions)").fetchall()}
            self.assertEqual(
                rev_cols, {"id", "task_id", "revision", "change_summary", "created_at"}
            )
            qa_cols = {row[1] for row in cp._conn.execute("PRAGMA table_info(qa_reports)").fetchall()}
            self.assertEqual(
                qa_cols,
                {
                    "call_id",
                    "grade",
                    "tags_json",
                    "reason_summary",
                    "extracted_json",
                    "score_json",
                    "skipped_by_filter",
                    "updated_at",
                },
            )
            eval_cols = {row[1] for row in cp._conn.execute("PRAGMA table_info(eval_runs)").fetchall()}
            self.assertEqual(
                eval_cols,
                {
                    "run_id",
                    "script_name",
                    "prompt_count",
                    "model_count",
                    "ok_cells",
                    "error_cells",
                    "summary_json",
                    "created_at",
                },
            )
            mem_cols = {
                row[1] for row in cp._conn.execute("PRAGMA table_info(supplier_memories)").fetchall()
            }
            self.assertEqual(
                mem_cols,
                {
                    "phone",
                    "task_id",
                    "facts_json",
                    "calls_json",
                    "summary",
                    "disposition",
                    "updated_at",
                },
            )

    def test_full_crud_on_memory_db(self) -> None:
        spec_ws = load_profile("workstation_rental")
        spec_clean = parse_requirement_universal("深圳办公室每日保洁月度报价", mode="offline").spec

        with SQLiteCheckpointer(":memory:") as cp:
            saved_ws = cp.save_task(spec_ws, title="深圳工作站租赁", change_summary="初始化工作站询价任务")
            self.assertEqual(saved_ws["task_id"], spec_ws.task_id)
            self.assertEqual(saved_ws["revision"], 1)

            cp.save_task(spec_clean, title="深圳办公室保洁")

            # list_tasks returns both, most recently updated first.
            items = cp.list_tasks()
            self.assertEqual(len(items), 2)
            self.assertEqual(items[0]["task_id"], spec_clean.task_id)
            self.assertEqual(items[1]["task_id"], spec_ws.task_id)

            # save_session & load_sessions
            call_res = CallResult(
                call_task_id=f"{spec_ws.task_id}__sup_youyi",
                parent_task_id=spec_ws.task_id,
                supplier_id="sup_youyi",
                supplier_name="优易电脑租赁",
                channel="l1_text",
                business_match="matched",
                hangup_reason=HangupReason.NORMAL_COMPLETION,
                offers=[
                    OfferQuote(
                        offer_id="low_4070",
                        subject_label="低配 · RTX 4070 12GB",
                        term_months=12,
                        monthly_rent=900.0,
                    )
                ],
            )
            cp.save_session(
                "sess_01",
                spec_ws.task_id,
                "sup_youyi",
                status="completed",
                state={"turn_count": 6, "active_offer_id": "low_4070"},
                result=call_res,
            )
            cp.save_session(
                "sess_02",
                spec_ws.task_id,
                "sup_edianyun",
                status="in_progress",
                state={"turn_count": 2, "transcript": [{"speaker": "agent", "text": "您好"}]},
                result=None,
            )

            all_sessions = cp.load_sessions(spec_ws.task_id)
            self.assertEqual(len(all_sessions), 2)
            completed_sessions = cp.load_sessions(spec_ws.task_id, status="completed")
            self.assertEqual(len(completed_sessions), 1)
            self.assertEqual(completed_sessions[0]["result"]["offers"][0]["monthly_rent"], 900.0)
            by_sup = cp.load_sessions(spec_ws.task_id, supplier_id="sup_edianyun")
            self.assertEqual(len(by_sup), 1)
            self.assertEqual(by_sup[0]["state"]["turn_count"], 2)

            # append_revision & load_task
            rev = cp.append_revision(spec_ws.task_id, 2, "新增 RTX 5080 替代对比标的")
            self.assertEqual(rev["revision"], 2)
            loaded = cp.load_task(spec_ws.task_id)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded["spec"].task_id, spec_ws.task_id)
            self.assertEqual(len(loaded["revisions"]), 2)
            self.assertIsNone(cp.load_task("nonexistent_task"))

    def test_checkpoint_recovery_across_reopen_with_feedback_upgrade(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_file = Path(tmpdir) / "nested" / "inquiry-test.db"
            spec = load_profile("workstation_rental")
            spec.constraints["stock_policy"] = "required"

            # Process 1: save rev 1 task, finish supplier 1, start supplier 2, apply feedback -> rev 2.
            with SQLiteCheckpointer(db_file) as cp1:
                cp1.save_task(spec, title="深圳工作站询价", change_summary="创建初版 v1")
                res1 = CallResult(
                    call_task_id=f"{spec.task_id}__sup_youyi",
                    parent_task_id=spec.task_id,
                    supplier_id="sup_youyi",
                    supplier_name="优易电脑租赁",
                    channel="l1_text",
                    business_match="matched",
                    hangup_reason=HangupReason.NORMAL_COMPLETION,
                    offers=[
                        OfferQuote(
                            offer_id="alt_1",
                            is_alternative=True,
                            subject_label="RTX 5080 16GB 工作站",
                            monthly_rent=2400.0,
                        )
                    ],
                )
                cp1.save_session(
                    "sess_youyi",
                    spec.task_id,
                    "sup_youyi",
                    status="completed",
                    state={"phase": "close", "answered": 8},
                    result=res1,
                )
                cp1.save_session(
                    "sess_edianyun",
                    spec.task_id,
                    "sup_edianyun",
                    status="in_progress",
                    state={"phase": "explore", "transcript": [{"speaker": "supplier", "text": "可以租"}]},
                )

                suggestions = analyze_call_feedback(spec, [res1])
                upgraded = apply_feedback_suggestions(spec, [suggestions[0].id], suggestions)
                cp1.save_task(upgraded, title="深圳工作站询价")
                cp1.append_revision(upgraded.task_id, upgraded.task_revision, suggestions[0].title)

            # Process 2 (simulated page refresh / server restart): open brand-new Checkpointer instance.
            with SQLiteCheckpointer(db_file) as cp2:
                restored = cp2.restore_checkpoint(spec.task_id)
                self.assertIsNotNone(restored)
                assert restored is not None
                self.assertEqual(restored["spec"].task_revision, 2)
                self.assertTrue(any("5080" in s.label for s in restored["spec"].subjects))
                self.assertEqual(len(restored["sessions"]), 2)
                self.assertEqual(len(restored["revisions"]), 2)

                sess_map = {s["session_id"]: s for s in restored["sessions"]}
                self.assertEqual(sess_map["sess_youyi"]["status"], "completed")
                self.assertEqual(
                    sess_map["sess_youyi"]["result"]["offers"][0]["subject_label"],
                    "RTX 5080 16GB 工作站",
                )
                self.assertEqual(sess_map["sess_edianyun"]["status"], "in_progress")
                self.assertEqual(sess_map["sess_edianyun"]["state"]["phase"], "explore")

    def test_env_var_override_and_module_level_wrappers(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(DB_PATH_ENV_VAR, None)
            self.assertEqual(resolve_db_path(), DEFAULT_DB_PATH)
            self.assertEqual(resolve_db_path("/tmp/explicit.db"), "/tmp/explicit.db")

        with tempfile.TemporaryDirectory() as tmpdir:
            env_db = str(Path(tmpdir) / "env-override.db")
            with mock.patch.dict(os.environ, {DB_PATH_ENV_VAR: env_db}, clear=False):
                self.assertEqual(resolve_db_path(), env_db)

                spec = load_profile("workstation_rental")
                save_task(spec, title="深圳工作站租赁")
                save_session(
                    "sess_ws_1",
                    spec.task_id,
                    "sup_ws_1",
                    status="in_progress",
                    state={"turn": 1},
                )
                append_revision(spec.task_id, 1, "初始化工作站租赁任务")

                tasks = list_tasks()
                self.assertEqual(len(tasks), 1)
                self.assertEqual(tasks[0]["session_count"], 1)

                loaded = load_task(spec.task_id)
                self.assertIsNotNone(loaded)
                assert loaded is not None
                self.assertEqual(loaded["profile_id"], "workstation_rental")
                self.assertEqual(len(load_sessions(spec.task_id)), 1)
                self.assertEqual(len(load_revisions(spec.task_id)), 1)
                self.assertIsNotNone(restore_checkpoint(spec.task_id))

                # Confirm SQLite file physically lives at env_db, not default data/.
                self.assertTrue(Path(env_db).exists())
                conn = sqlite3.connect(env_db)
                try:
                    count = conn.execute("SELECT COUNT(*) FROM inquiry_tasks").fetchone()[0]
                    self.assertEqual(count, 1)
                finally:
                    conn.close()


if __name__ == "__main__":
    unittest.main()
