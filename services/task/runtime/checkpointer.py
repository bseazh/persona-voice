"""Zero-config SQLite Checkpointer for Inquiry Agent v2 (M7 · T7.2).

Persists multi-industry inquiry tasks, per-supplier conversation/ledger sessions,
and task revision audit history using only the Python standard library ``sqlite3``.

Database path resolution order:
1. Explicit ``db_path`` argument (supports ``":memory:"`` or any filesystem path)
2. Environment variable ``INQUIRY_DB_PATH``
3. Default path ``data/inquiry-v2.db``

Schema (6 tables):
- ``inquiry_tasks(task_id, title, profile_id, revision, spec_json, updated_at)``
- ``supplier_sessions(session_id, task_id, supplier_id, status, state_json, result_json, updated_at)``
- ``task_revisions(id, task_id, revision, change_summary, created_at)``
- ``qa_reports(call_id, grade, tags_json, reason_summary, extracted_json, score_json, skipped_by_filter, updated_at)``
- ``eval_runs(run_id, script_name, prompt_count, model_count, ok_cells, error_cells, summary_json, created_at)``
- ``supplier_memories(phone, task_id, facts_json, calls_json, summary, disposition, updated_at)``
- ``eval_scripts(script_id, title, agent_id, source_session_id, turns_json, expectations_json, created_at, updated_at)``
- ``agent_versions(version_id, agent_id, version, snapshot_json, created_at)``
"""
from __future__ import annotations

from dataclasses import asdict, is_dataclass
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from services.task.schemas import CallResult, InquiryTaskSpec

DEFAULT_DB_PATH = "data/inquiry-v2.db"
DB_PATH_ENV_VAR = "INQUIRY_DB_PATH"

# ---------------------------------------------------------------------------
# FR-014 · 任务队列状态五值约定（2026-12-09 重构阶段 5）。
#
# 执行前核对结论（现有取值）：DDL 默认 'pending'；save_session 默认 'in_progress'；
# driver 持久化写入 'in_progress'（start/turn）与 'completed'（finish）。
# 因此新代码只写五值，读取侧通过 STATUS_ALIASES 把旧值归一化：
#   in_progress -> dialing（拨打中）、completed -> done（已结束）。
# ---------------------------------------------------------------------------
TASK_QUEUE_STATUSES = ("pending", "confirmed", "dialing", "done", "callback")
STATUS_ALIASES = {"in_progress": "dialing", "completed": "done"}
# 队列里「待处理」的状态：待打优先，其次待回电。
QUEUE_OPEN_STATUSES = ("pending", "callback")
# 已有结论、不需要再拨的状态。
QUEUE_CLOSED_STATUSES = ("confirmed", "done")


def normalize_status(status: str | None) -> str:
    """把 supplier_sessions.status 归一化到五值约定（未知值原样返回）。"""
    if status is None:
        return "pending"
    return STATUS_ALIASES.get(status, status)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS inquiry_tasks (
    task_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    profile_id TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    spec_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS supplier_sessions (
    session_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    supplier_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    state_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (task_id) REFERENCES inquiry_tasks(task_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_supplier_sessions_task_id
    ON supplier_sessions(task_id, updated_at);

CREATE INDEX IF NOT EXISTS idx_supplier_sessions_task_supplier
    ON supplier_sessions(task_id, supplier_id);

CREATE TABLE IF NOT EXISTS task_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    change_summary TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (task_id) REFERENCES inquiry_tasks(task_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_task_revisions_task_rev
    ON task_revisions(task_id, revision, id);

CREATE TABLE IF NOT EXISTS qa_reports (
    call_id TEXT PRIMARY KEY,
    grade TEXT NOT NULL,
    tags_json TEXT NOT NULL DEFAULT '[]',
    reason_summary TEXT NOT NULL DEFAULT '',
    extracted_json TEXT NOT NULL DEFAULT '{}',
    score_json TEXT,
    skipped_by_filter INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS eval_runs (
    run_id TEXT PRIMARY KEY,
    script_name TEXT NOT NULL,
    prompt_count INTEGER NOT NULL,
    model_count INTEGER NOT NULL,
    ok_cells INTEGER NOT NULL,
    error_cells INTEGER NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_eval_runs_created_at
    ON eval_runs(created_at DESC, run_id ASC);

CREATE TABLE IF NOT EXISTS supplier_memories (
    phone TEXT NOT NULL,
    task_id TEXT NOT NULL DEFAULT '',
    facts_json TEXT NOT NULL DEFAULT '{}',
    calls_json TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL DEFAULT '',
    disposition TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (phone, task_id)
);

CREATE TABLE IF NOT EXISTS skill_groups (
    group_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS skill_items (
    item_id TEXT PRIMARY KEY,
    group_id TEXT NOT NULL,
    name TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    priority INTEGER NOT NULL DEFAULT 100,
    spec_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_skill_items_group_priority
    ON skill_items(group_id, priority ASC, item_id ASC);

CREATE TABLE IF NOT EXISTS plugin_configs (
    plugin_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    method TEXT NOT NULL DEFAULT 'POST',
    timeout_s REAL NOT NULL DEFAULT 2.5,
    loading_voice TEXT NOT NULL DEFAULT '',
    config_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS crm_leads (
    phone TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    company TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    grade TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    reason_summary TEXT NOT NULL DEFAULT '',
    extracted_json TEXT NOT NULL DEFAULT '{}',
    direction TEXT NOT NULL DEFAULT 'outbound',
    duration_s REAL NOT NULL DEFAULT 0.0,
    call_count INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'import',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'pool',
    owner TEXT NOT NULL DEFAULT '',
    follow_status TEXT NOT NULL DEFAULT '',
    group_id TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL DEFAULT '',
    carrier TEXT NOT NULL DEFAULT '',
    industry TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_crm_leads_grade_updated
    ON crm_leads(grade, updated_at DESC);

CREATE TABLE IF NOT EXISTS crm_saved_filters (
    filter_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    spec_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS crm_follow_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phone TEXT NOT NULL,
    from_stage TEXT NOT NULL,
    to_stage TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_crm_follow_logs_phone
    ON crm_follow_logs(phone, id ASC);

CREATE TABLE IF NOT EXISTS crm_blacklist (
    phone TEXT PRIMARY KEY,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS redial_jobs (
    job_id TEXT PRIMARY KEY,
    phone TEXT NOT NULL,
    grade TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 1,
    scheduled_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled',
    dry_run INTEGER NOT NULL DEFAULT 1,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_redial_jobs_status_sched
    ON redial_jobs(status, scheduled_at ASC);

CREATE TABLE IF NOT EXISTS outreach_logs (
    log_id TEXT PRIMARY KEY,
    channel TEXT NOT NULL,
    event TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_outreach_logs_created
    ON outreach_logs(created_at DESC);

CREATE TABLE IF NOT EXISTS kb_candidates (
    candidate_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL DEFAULT '',
    question TEXT NOT NULL,
    answer_draft TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    reviewed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_kb_candidates_status
    ON kb_candidates(status, created_at DESC);

CREATE TABLE IF NOT EXISTS agent_groups (
    group_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY,
    group_id TEXT NOT NULL DEFAULT 'default',
    name TEXT NOT NULL,
    direction TEXT NOT NULL DEFAULT 'outbound',
    status TEXT NOT NULL DEFAULT 'draft',
    source_profile_id TEXT NOT NULL DEFAULT '',
    config_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_agents_group_status_updated
    ON agents(group_id, status, updated_at DESC);

CREATE TABLE IF NOT EXISTS campaign_groups (
    group_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS campaigns (
    campaign_id TEXT PRIMARY KEY,
    group_id TEXT NOT NULL DEFAULT 'default',
    name TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    is_test INTEGER NOT NULL DEFAULT 0,
    dry_run INTEGER NOT NULL DEFAULT 1,
    leads_json TEXT NOT NULL DEFAULT '[]',
    stats_json TEXT NOT NULL DEFAULT '{}',
    config_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_campaigns_group_status
    ON campaigns(group_id, status, updated_at DESC);

CREATE TABLE IF NOT EXISTS risk_rules (
    rule_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    window_days INTEGER NOT NULL DEFAULT 7,
    max_calls_per_number INTEGER NOT NULL DEFAULT 2,
    config_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS qa_templates (
    template_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    customer_only INTEGER NOT NULL DEFAULT 1,
    criteria_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS call_time_rules (
    rule_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    windows_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_bases (
    kb_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kb_items (
    item_id TEXT PRIMARY KEY,
    kb_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    question TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    chunk_index INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'manual_qa',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (kb_id) REFERENCES knowledge_bases(kb_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_kb_items_kb_kind
    ON kb_items(kb_id, kind, chunk_index ASC);

CREATE TABLE IF NOT EXISTS intention_groups (
    group_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'public',
    is_default INTEGER NOT NULL DEFAULT 0,
    fallback_grade TEXT NOT NULL DEFAULT 'C',
    tags_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompt_templates (
    template_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'outbound',
    description TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS eval_scripts (
    script_id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    agent_id TEXT NOT NULL DEFAULT '',
    source_session_id TEXT NOT NULL DEFAULT '',
    turns_json TEXT NOT NULL DEFAULT '[]',
    expectations_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_eval_scripts_agent_updated
    ON eval_scripts(agent_id, updated_at DESC, script_id ASC);

-- Core-4Loop 方案 B：人设版本快照（每次采纳建议前整条落档，支持一键回滚）。
CREATE TABLE IF NOT EXISTS agent_versions (
    version_id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    snapshot_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE (agent_id, version)
);

CREATE INDEX IF NOT EXISTS idx_agent_versions_agent_version
    ON agent_versions(agent_id, version DESC);
"""


def resolve_db_path(db_path: str | Path | None = None) -> str:
    """Resolve SQLite path: explicit arg > INQUIRY_DB_PATH env > data/inquiry-v2.db."""
    if db_path is not None and str(db_path).strip():
        return str(db_path).strip()
    env_val = os.environ.get(DB_PATH_ENV_VAR, "").strip()
    if env_val:
        return env_val
    return DEFAULT_DB_PATH


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _serialize_json(value: Any, *, default: str = "{}") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        # Validate it is valid JSON or wrap as JSON string.
        try:
            json.loads(value)
            return value
        except json.JSONDecodeError:
            return json.dumps(value, ensure_ascii=False)
    if isinstance(value, BaseModel):
        return value.model_dump_json()
    if is_dataclass(value) and not isinstance(value, type):
        return json.dumps(asdict(value), ensure_ascii=False, default=str)
    return json.dumps(value, ensure_ascii=False, default=str)


def _deserialize_json(raw: str | None) -> Any:
    if raw is None:
        return None
    return json.loads(raw)


class SQLiteCheckpointer:
    """Zero-config SQLite persistence & checkpoint recovery for Inquiry Agent v2."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = resolve_db_path(db_path)
        self._is_memory = self.db_path == ":memory:" or self.db_path.startswith("file::memory:")
        if not self._is_memory:
            parent = Path(self.db_path).expanduser().parent
            if str(parent) and str(parent) != ".":
                parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self) -> None:
        self._conn.execute("PRAGMA foreign_keys = ON;")
        if not self._is_memory:
            self._conn.execute("PRAGMA journal_mode = WAL;")
            self._conn.execute("PRAGMA busy_timeout = 5000;")
        self._conn.executescript(_SCHEMA_SQL)
        self._migrate_crm_leads()
        self._conn.commit()

    _CRM_LEADS_NEW_COLUMNS = (
        ("stage", "TEXT NOT NULL DEFAULT 'pool'"),
        ("owner", "TEXT NOT NULL DEFAULT ''"),
        ("follow_status", "TEXT NOT NULL DEFAULT ''"),
        ("group_id", "TEXT NOT NULL DEFAULT ''"),
        ("region", "TEXT NOT NULL DEFAULT ''"),
        ("carrier", "TEXT NOT NULL DEFAULT ''"),
        ("industry", "TEXT NOT NULL DEFAULT ''"),
    )

    def _migrate_crm_leads(self) -> None:
        """Idempotently add S4 columns to a legacy ``crm_leads`` table (no data loss)."""
        existing = {row[1] for row in self._conn.execute("PRAGMA table_info(crm_leads)").fetchall()}
        for col, ddl in self._CRM_LEADS_NEW_COLUMNS:
            if col not in existing:
                self._conn.execute(f"ALTER TABLE crm_leads ADD COLUMN {col} {ddl}")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_crm_leads_stage ON crm_leads(stage, updated_at DESC)"
        )

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()

    def __enter__(self) -> "SQLiteCheckpointer":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Tasks CRUD
    # ------------------------------------------------------------------

    def save_task(
        self,
        spec: InquiryTaskSpec | dict[str, Any],
        *,
        title: str | None = None,
        change_summary: str | None = None,
    ) -> dict[str, Any]:
        """Insert or update an InquiryTaskSpec; optionally append a revision entry."""
        model = (
            spec
            if isinstance(spec, InquiryTaskSpec)
            else InquiryTaskSpec.model_validate(spec)
        )
        task_id = model.task_id
        resolved_title = (title or model.objective or task_id).strip()[:120]
        profile_id = model.profile_id
        revision = int(model.task_revision)
        spec_json = model.model_dump_json()
        updated_at = _utc_now()

        with self._conn:
            self._conn.execute(
                """
                INSERT INTO inquiry_tasks (task_id, title, profile_id, revision, spec_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    title = excluded.title,
                    profile_id = excluded.profile_id,
                    revision = excluded.revision,
                    spec_json = excluded.spec_json,
                    updated_at = excluded.updated_at
                """,
                (task_id, resolved_title, profile_id, revision, spec_json, updated_at),
            )
            if change_summary:
                self._conn.execute(
                    """
                    INSERT INTO task_revisions (task_id, revision, change_summary, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (task_id, revision, change_summary, updated_at),
                )

        return {
            "task_id": task_id,
            "title": resolved_title,
            "profile_id": profile_id,
            "revision": revision,
            "spec": model,
            "spec_json": spec_json,
            "updated_at": updated_at,
        }

    def list_tasks(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        """List saved inquiry tasks ordered by most recently updated first."""
        rows = self._conn.execute(
            """
            SELECT
                t.task_id,
                t.title,
                t.profile_id,
                t.revision,
                t.updated_at,
                COUNT(s.session_id) AS session_count
            FROM inquiry_tasks t
            LEFT JOIN supplier_sessions s ON s.task_id = t.task_id
            GROUP BY t.task_id
            ORDER BY t.updated_at DESC, t.task_id ASC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ).fetchall()
        return [
            {
                "task_id": row["task_id"],
                "title": row["title"],
                "profile_id": row["profile_id"],
                "revision": int(row["revision"]),
                "updated_at": row["updated_at"],
                "session_count": int(row["session_count"]),
            }
            for row in rows
        ]

    def load_task(self, task_id: str) -> dict[str, Any] | None:
        """Load one task record with validated InquiryTaskSpec and revision history."""
        row = self._conn.execute(
            """
            SELECT task_id, title, profile_id, revision, spec_json, updated_at
            FROM inquiry_tasks
            WHERE task_id = ?
            """,
            (task_id,),
        ).fetchone()
        if row is None:
            return None
        spec = InquiryTaskSpec.model_validate_json(row["spec_json"])
        revisions = self.load_revisions(task_id)
        return {
            "task_id": row["task_id"],
            "title": row["title"],
            "profile_id": row["profile_id"],
            "revision": int(row["revision"]),
            "spec": spec,
            "spec_json": row["spec_json"],
            "updated_at": row["updated_at"],
            "revisions": revisions,
        }

    # ------------------------------------------------------------------
    # Supplier Sessions CRUD
    # ------------------------------------------------------------------

    def save_session(
        self,
        session_id: str,
        task_id: str,
        supplier_id: str,
        *,
        status: str = "in_progress",
        state: dict[str, Any] | BaseModel | str | None = None,
        result: CallResult | dict[str, Any] | str | None = None,
    ) -> dict[str, Any]:
        """Insert or update a per-supplier session state & optional CallResult."""
        state_json = _serialize_json(state, default="{}")
        result_json = None if result is None else _serialize_json(result, default="null")
        updated_at = _utc_now()

        with self._conn:
            self._conn.execute(
                """
                INSERT INTO supplier_sessions (
                    session_id, task_id, supplier_id, status, state_json, result_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    task_id = excluded.task_id,
                    supplier_id = excluded.supplier_id,
                    status = excluded.status,
                    state_json = excluded.state_json,
                    result_json = excluded.result_json,
                    updated_at = excluded.updated_at
                """,
                (session_id, task_id, supplier_id, status, state_json, result_json, updated_at),
            )

        return {
            "session_id": session_id,
            "task_id": task_id,
            "supplier_id": supplier_id,
            "status": status,
            "state": _deserialize_json(state_json),
            "state_json": state_json,
            "result": _deserialize_json(result_json),
            "result_json": result_json,
            "updated_at": updated_at,
        }

    def load_sessions(
        self,
        task_id: str,
        *,
        supplier_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        """Load all supplier sessions for a task (optionally filtered by supplier/status)."""
        clauses = ["task_id = ?"]
        params: list[Any] = [task_id]
        if supplier_id is not None:
            clauses.append("supplier_id = ?")
            params.append(supplier_id)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        where_sql = " AND ".join(clauses)
        rows = self._conn.execute(
            f"""
            SELECT session_id, task_id, supplier_id, status, state_json, result_json, updated_at
            FROM supplier_sessions
            WHERE {where_sql}
            ORDER BY updated_at ASC, session_id ASC
            """,
            tuple(params),
        ).fetchall()
        return [
            {
                "session_id": row["session_id"],
                "task_id": row["task_id"],
                "supplier_id": row["supplier_id"],
                "status": row["status"],
                "state": _deserialize_json(row["state_json"]),
                "state_json": row["state_json"],
                "result": _deserialize_json(row["result_json"]),
                "result_json": row["result_json"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Task Queue (FR-014 · 阶段 5)
    # ------------------------------------------------------------------

    def task_queue_next(self, task_id: str) -> dict[str, Any] | None:
        """返回这一单「下一家待拨打」的供应商会话（数据库层队列指针）。

        - 待打（pending）优先，其次待回电（callback）；同级按 updated_at 升序。
        - 状态按五值约定归一化（旧值 in_progress/completed 分别映射 dialing/done）。
        - 名单里还没排进 SQLite 的供应商由桥命令层（driver）从 spec 名单推导，
          本方法只回答数据库里已有的会话。
        """
        sessions = self.load_sessions(task_id)
        open_items = [
            s
            for s in sessions
            if normalize_status(s["status"]) in QUEUE_OPEN_STATUSES
        ]
        if not open_items:
            return None
        pending = [s for s in open_items if normalize_status(s["status"]) == "pending"]
        chosen = pending[0] if pending else open_items[0]
        return {
            "session_id": chosen["session_id"],
            "task_id": chosen["task_id"],
            "supplier_id": chosen["supplier_id"],
            "status": normalize_status(chosen["status"]),
            "state": chosen["state"],
            "result": chosen["result"],
            "updated_at": chosen["updated_at"],
        }

    # ------------------------------------------------------------------
    # Task Revisions CRUD
    # ------------------------------------------------------------------

    def append_revision(
        self,
        task_id: str,
        revision: int,
        change_summary: str,
    ) -> dict[str, Any]:
        """Append one revision audit entry to ``task_revisions``."""
        created_at = _utc_now()
        with self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO task_revisions (task_id, revision, change_summary, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (task_id, int(revision), change_summary, created_at),
            )
            rev_id = int(cursor.lastrowid)
        return {
            "id": rev_id,
            "task_id": task_id,
            "revision": int(revision),
            "change_summary": change_summary,
            "created_at": created_at,
        }

    def load_revisions(self, task_id: str) -> list[dict[str, Any]]:
        """Load ordered revision history for a task."""
        rows = self._conn.execute(
            """
            SELECT id, task_id, revision, change_summary, created_at
            FROM task_revisions
            WHERE task_id = ?
            ORDER BY revision ASC, id ASC
            """,
            (task_id,),
        ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "task_id": row["task_id"],
                "revision": int(row["revision"]),
                "change_summary": row["change_summary"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Full Checkpoint Recovery
    # ------------------------------------------------------------------

    def restore_checkpoint(self, task_id: str) -> dict[str, Any] | None:
        """Restore complete task + sessions + revisions state for seamless resume."""
        task = self.load_task(task_id)
        if task is None:
            return None
        sessions = self.load_sessions(task_id)
        return {
            "task": task,
            "spec": task["spec"],
            "sessions": sessions,
            "revisions": task["revisions"],
        }

    # ------------------------------------------------------------------
    # QA Reports & Eval Runs CRUD (CCGPT P3)
    # ------------------------------------------------------------------

    def save_qa_report(
        self,
        call_id: str,
        qa_report: Any,
        score: Any = None,
    ) -> dict[str, Any]:
        """Insert or idempotently update one QA report (+ optional radar score) by call_id."""
        if is_dataclass(qa_report) and not isinstance(qa_report, type):
            report_dict = asdict(qa_report)
        elif isinstance(qa_report, BaseModel):
            report_dict = qa_report.model_dump()
        elif isinstance(qa_report, dict):
            report_dict = dict(qa_report)
        else:
            raise TypeError(f"qa_report must be a dataclass, BaseModel, or dict, got {type(qa_report).__name__}")

        grade = str(report_dict.get("grade") or "C")
        tags = list(report_dict.get("tags") or [])
        reason_summary = str(report_dict.get("reason_summary") or "")
        extracted_fields = report_dict.get("extracted_fields")
        if extracted_fields is None:
            extracted_fields = {}
        skipped_by_filter = bool(report_dict.get("skipped_by_filter", False))

        tags_json = _serialize_json(tags, default="[]")
        extracted_json = _serialize_json(extracted_fields, default="{}")
        score_json = None if score is None else _serialize_json(score, default="null")
        updated_at = _utc_now()

        with self._conn:
            self._conn.execute(
                """
                INSERT INTO qa_reports (
                    call_id, grade, tags_json, reason_summary,
                    extracted_json, score_json, skipped_by_filter, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(call_id) DO UPDATE SET
                    grade = excluded.grade,
                    tags_json = excluded.tags_json,
                    reason_summary = excluded.reason_summary,
                    extracted_json = excluded.extracted_json,
                    score_json = excluded.score_json,
                    skipped_by_filter = excluded.skipped_by_filter,
                    updated_at = excluded.updated_at
                """,
                (
                    call_id,
                    grade,
                    tags_json,
                    reason_summary,
                    extracted_json,
                    score_json,
                    1 if skipped_by_filter else 0,
                    updated_at,
                ),
            )

        return {
            "call_id": call_id,
            "grade": grade,
            "tags": _deserialize_json(tags_json),
            "reason_summary": reason_summary,
            "extracted_fields": _deserialize_json(extracted_json),
            "score": _deserialize_json(score_json),
            "skipped_by_filter": skipped_by_filter,
            "updated_at": updated_at,
        }

    def get_qa_report(self, call_id: str) -> dict[str, Any] | None:
        """Load one persisted QA report by call_id, or None if not found."""
        row = self._conn.execute(
            """
            SELECT
                call_id, grade, tags_json, reason_summary,
                extracted_json, score_json, skipped_by_filter, updated_at
            FROM qa_reports
            WHERE call_id = ?
            """,
            (call_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "call_id": row["call_id"],
            "grade": row["grade"],
            "tags": _deserialize_json(row["tags_json"]) or [],
            "reason_summary": row["reason_summary"],
            "extracted_fields": _deserialize_json(row["extracted_json"]) or {},
            "score": _deserialize_json(row["score_json"]),
            "skipped_by_filter": bool(row["skipped_by_filter"]),
            "updated_at": row["updated_at"],
        }

    def save_eval_run(
        self,
        run_id: str,
        *,
        script_name: str,
        prompt_count: int,
        model_count: int,
        ok_cells: int,
        error_cells: int,
        summary: Any = None,
    ) -> dict[str, Any]:
        """Insert or idempotently update one comparison matrix eval run summary."""
        summary_json = _serialize_json(summary if summary is not None else {}, default="{}")
        created_at = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO eval_runs (
                    run_id, script_name, prompt_count, model_count,
                    ok_cells, error_cells, summary_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    script_name = excluded.script_name,
                    prompt_count = excluded.prompt_count,
                    model_count = excluded.model_count,
                    ok_cells = excluded.ok_cells,
                    error_cells = excluded.error_cells,
                    summary_json = excluded.summary_json,
                    created_at = excluded.created_at
                """,
                (
                    run_id,
                    str(script_name),
                    int(prompt_count),
                    int(model_count),
                    int(ok_cells),
                    int(error_cells),
                    summary_json,
                    created_at,
                ),
            )
        return {
            "run_id": run_id,
            "script_name": str(script_name),
            "prompt_count": int(prompt_count),
            "model_count": int(model_count),
            "ok_cells": int(ok_cells),
            "error_cells": int(error_cells),
            "summary": _deserialize_json(summary_json),
            "created_at": created_at,
        }

    def list_eval_runs(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        """List saved eval runs ordered by most recently created first."""
        rows = self._conn.execute(
            """
            SELECT
                run_id, script_name, prompt_count, model_count,
                ok_cells, error_cells, summary_json, created_at
            FROM eval_runs
            ORDER BY created_at DESC, run_id ASC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ).fetchall()
        return [
            {
                "run_id": row["run_id"],
                "script_name": row["script_name"],
                "prompt_count": int(row["prompt_count"]),
                "model_count": int(row["model_count"]),
                "ok_cells": int(row["ok_cells"]),
                "error_cells": int(row["error_cells"]),
                "summary": _deserialize_json(row["summary_json"]) or {},
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Supplier Memories CRUD (CCGPT P1)
    # ------------------------------------------------------------------

    def save_supplier_memory(
        self,
        phone: str,
        *,
        call_id: str,
        facts: dict[str, Any] | None = None,
        summary: str = "",
        disposition: str = "",
        task_id: str | None = None,
        updated_at: str | None = None,
    ) -> dict[str, Any]:
        """Insert or merge cross-call supplier memory keyed by (phone, task_id)."""
        norm_phone = (phone or "").strip()
        norm_task_id = (task_id or "").strip()
        existing = self.get_supplier_memory(norm_phone, task_id=norm_task_id)

        merged_facts: dict[str, Any] = dict(existing["facts"]) if existing else {}
        if facts:
            merged_facts.update(facts)

        merged_calls: list[str] = list(existing["calls"]) if existing else []
        clean_call_id = (call_id or "").strip()
        if clean_call_id and clean_call_id not in merged_calls:
            merged_calls.append(clean_call_id)

        merged_summary = summary if summary else (existing["summary"] if existing else "")
        merged_disposition = (
            disposition if disposition else (existing["disposition"] if existing else "")
        )
        resolved_updated_at = updated_at if updated_at is not None else _utc_now()

        facts_json = _serialize_json(merged_facts, default="{}")
        calls_json = _serialize_json(merged_calls, default="[]")

        with self._conn:
            self._conn.execute(
                """
                INSERT INTO supplier_memories (
                    phone, task_id, facts_json, calls_json, summary, disposition, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(phone, task_id) DO UPDATE SET
                    facts_json = excluded.facts_json,
                    calls_json = excluded.calls_json,
                    summary = excluded.summary,
                    disposition = excluded.disposition,
                    updated_at = excluded.updated_at
                """,
                (
                    norm_phone,
                    norm_task_id,
                    facts_json,
                    calls_json,
                    merged_summary,
                    merged_disposition,
                    resolved_updated_at,
                ),
            )

        return {
            "phone": norm_phone,
            "task_id": norm_task_id,
            "facts": merged_facts,
            "calls": merged_calls,
            "summary": merged_summary,
            "disposition": merged_disposition,
            "updated_at": resolved_updated_at,
        }

    def get_supplier_memory(
        self,
        phone: str,
        *,
        task_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Load one supplier memory record by (phone, task_id), or None if not found."""
        norm_phone = (phone or "").strip()
        norm_task_id = (task_id or "").strip()
        row = self._conn.execute(
            """
            SELECT phone, task_id, facts_json, calls_json, summary, disposition, updated_at
            FROM supplier_memories
            WHERE phone = ? AND task_id = ?
            """,
            (norm_phone, norm_task_id),
        ).fetchone()
        if row is None:
            return None
        return {
            "phone": row["phone"],
            "task_id": row["task_id"],
            "facts": _deserialize_json(row["facts_json"]) or {},
            "calls": _deserialize_json(row["calls_json"]) or [],
            "summary": row["summary"],
            "disposition": row["disposition"],
            "updated_at": row["updated_at"],
        }

    # Skill Groups, Skill Items & Plugin Configs CRUD (CCGPT P2)
    # ------------------------------------------------------------------

    def save_skill_group(
        self,
        group_id: str,
        *,
        name: str,
        description: str = "",
        enabled: bool = True,
    ) -> dict[str, Any]:
        gid = str(group_id).strip()
        if not gid:
            raise ValueError("group_id must be non-empty")
        gname = str(name).strip() or gid
        updated_at = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO skill_groups (group_id, name, description, enabled, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(group_id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    enabled = excluded.enabled,
                    updated_at = excluded.updated_at
                """,
                (gid, gname, str(description or ""), 1 if enabled else 0, updated_at),
            )
        return {
            "group_id": gid,
            "name": gname,
            "description": str(description or ""),
            "enabled": bool(enabled),
            "updated_at": updated_at,
        }

    def list_skill_groups(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT group_id, name, description, enabled, updated_at
            FROM skill_groups
            ORDER BY updated_at DESC, group_id ASC
            """
        ).fetchall()
        return [
            {
                "group_id": row["group_id"],
                "name": row["name"],
                "description": row["description"],
                "enabled": bool(row["enabled"]),
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    def save_skill_item(
        self,
        item_payload: dict[str, Any],
        *,
        group_id: str | None = None,
    ) -> dict[str, Any]:
        from services.conversation.skill_registry import validate_skill_item_payload

        merged = dict(item_payload)
        if group_id is not None:
            merged["group_id"] = group_id
        spec = validate_skill_item_payload(merged)
        spec_json = spec.model_dump_json()
        updated_at = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO skill_items (
                    item_id, group_id, name, enabled, priority, spec_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(item_id) DO UPDATE SET
                    group_id = excluded.group_id,
                    name = excluded.name,
                    enabled = excluded.enabled,
                    priority = excluded.priority,
                    spec_json = excluded.spec_json,
                    updated_at = excluded.updated_at
                """,
                (
                    spec.id,
                    spec.group_id,
                    spec.name,
                    1 if spec.enabled else 0,
                    int(spec.priority),
                    spec_json,
                    updated_at,
                ),
            )
        return {
            "item_id": spec.id,
            "group_id": spec.group_id,
            "name": spec.name,
            "enabled": spec.enabled,
            "priority": spec.priority,
            "spec": spec.model_dump(mode="json"),
            "updated_at": updated_at,
        }

    def list_skill_items(self, *, group_id: str | None = None) -> list[dict[str, Any]]:
        if group_id is not None:
            rows = self._conn.execute(
                """
                SELECT item_id, group_id, name, enabled, priority, spec_json, updated_at
                FROM skill_items
                WHERE group_id = ?
                ORDER BY priority ASC, item_id ASC
                """,
                (group_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT item_id, group_id, name, enabled, priority, spec_json, updated_at
                FROM skill_items
                ORDER BY priority ASC, item_id ASC
                """
            ).fetchall()
        return [
            {
                "item_id": row["item_id"],
                "group_id": row["group_id"],
                "name": row["name"],
                "enabled": bool(row["enabled"]),
                "priority": int(row["priority"]),
                "spec": _deserialize_json(row["spec_json"]) or {},
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    def save_plugin_config(self, plugin_payload: dict[str, Any]) -> dict[str, Any]:
        from services.conversation.skill_registry import validate_plugin_spec_payload

        spec = validate_plugin_spec_payload(plugin_payload)
        config_json = spec.model_dump_json()
        updated_at = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO plugin_configs (
                    plugin_id, kind, name, endpoint, method,
                    timeout_s, loading_voice, config_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(plugin_id) DO UPDATE SET
                    kind = excluded.kind,
                    name = excluded.name,
                    endpoint = excluded.endpoint,
                    method = excluded.method,
                    timeout_s = excluded.timeout_s,
                    loading_voice = excluded.loading_voice,
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (
                    spec.id,
                    spec.kind,
                    spec.name,
                    spec.endpoint,
                    spec.method,
                    float(spec.timeout_s),
                    spec.loading_voice,
                    config_json,
                    updated_at,
                ),
            )
        return {
            **spec.model_dump(mode="json"),
            "updated_at": updated_at,
        }

    def list_plugin_configs(self, *, kind: str | None = None) -> list[dict[str, Any]]:
        if kind is not None:
            rows = self._conn.execute(
                """
                SELECT plugin_id, kind, name, endpoint, method, timeout_s, loading_voice, config_json, updated_at
                FROM plugin_configs
                WHERE kind = ?
                ORDER BY updated_at DESC, plugin_id ASC
                """,
                (kind,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT plugin_id, kind, name, endpoint, method, timeout_s, loading_voice, config_json, updated_at
                FROM plugin_configs
                ORDER BY updated_at DESC, plugin_id ASC
                """
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            cfg = _deserialize_json(row["config_json"]) or {}
            cfg.setdefault("id", row["plugin_id"])
            cfg.setdefault("kind", row["kind"])
            cfg.setdefault("name", row["name"])
            cfg.setdefault("endpoint", row["endpoint"])
            cfg.setdefault("method", row["method"])
            cfg.setdefault("timeout_s", float(row["timeout_s"]))
            cfg.setdefault("loading_voice", row["loading_voice"])
            cfg["updated_at"] = row["updated_at"]
            out.append(cfg)
        return out

    # ------------------------------------------------------------------
    # Agent Groups & Agents CRUD (CCGPT S1)
    # ------------------------------------------------------------------

    def save_agent_group(
        self,
        group_id: str,
        *,
        name: str,
        description: str = "",
        sort_order: int = 0,
        created_at: str | None = None,
        updated_at: str | None = None,
    ) -> dict[str, Any]:
        gid = (group_id or "").strip()
        if not gid:
            raise ValueError("group_id is required")
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("group name is required")
        now = updated_at or _utc_now()
        with self._conn:
            existing = self._conn.execute(
                "SELECT created_at FROM agent_groups WHERE group_id = ?",
                (gid,),
            ).fetchone()
            created = created_at or (existing["created_at"] if existing else now)
            self._conn.execute(
                """
                INSERT INTO agent_groups (group_id, name, description, sort_order, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(group_id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    sort_order = excluded.sort_order,
                    updated_at = excluded.updated_at
                """,
                (gid, clean_name, description, int(sort_order), created, now),
            )
        return {
            "group_id": gid,
            "name": clean_name,
            "description": description,
            "sort_order": int(sort_order),
            "created_at": created,
            "updated_at": now,
        }

    def list_agent_groups(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT group_id, name, description, sort_order, created_at, updated_at
            FROM agent_groups
            ORDER BY sort_order ASC, created_at ASC, group_id ASC
            """
        ).fetchall()
        return [
            {
                "group_id": row["group_id"],
                "name": row["name"],
                "description": row["description"],
                "sort_order": int(row["sort_order"]),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    def save_agent(
        self,
        agent_id: str,
        *,
        group_id: str = "default",
        name: str,
        direction: str = "outbound",
        status: str = "draft",
        source_profile_id: str = "",
        config: dict[str, Any] | str | None = None,
        created_at: str | None = None,
        updated_at: str | None = None,
    ) -> dict[str, Any]:
        aid = (agent_id or "").strip()
        if not aid:
            raise ValueError("agent_id is required")
        now = updated_at or _utc_now()
        config_json = _serialize_json(config, default="{}")
        with self._conn:
            existing = self._conn.execute(
                "SELECT created_at FROM agents WHERE agent_id = ?",
                (aid,),
            ).fetchone()
            created = created_at or (existing["created_at"] if existing else now)
            self._conn.execute(
                """
                INSERT INTO agents (
                    agent_id, group_id, name, direction, status,
                    source_profile_id, config_json, updated_at, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(agent_id) DO UPDATE SET
                    group_id = excluded.group_id,
                    name = excluded.name,
                    direction = excluded.direction,
                    status = excluded.status,
                    source_profile_id = excluded.source_profile_id,
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (
                    aid,
                    group_id or "default",
                    name,
                    direction,
                    status,
                    source_profile_id or "",
                    config_json,
                    now,
                    created,
                ),
            )
        return {
            "agent_id": aid,
            "group_id": group_id or "default",
            "name": name,
            "direction": direction,
            "status": status,
            "source_profile_id": source_profile_id or "",
            "config": _deserialize_json(config_json) or {},
            "created_at": created,
            "updated_at": now,
        }

    def get_agent(self, agent_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            """
            SELECT agent_id, group_id, name, direction, status,
                   source_profile_id, config_json, created_at, updated_at
            FROM agents
            WHERE agent_id = ?
            """,
            (agent_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "agent_id": row["agent_id"],
            "group_id": row["group_id"],
            "name": row["name"],
            "direction": row["direction"],
            "status": row["status"],
            "source_profile_id": row["source_profile_id"],
            "config": _deserialize_json(row["config_json"]) or {},
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_agents(
        self,
        *,
        group_id: str | None = None,
        status: str | None = None,
        direction: str | None = None,
        query: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if group_id is not None and group_id != "":
            clauses.append("group_id = ?")
            params.append(group_id)
        if status is not None and status != "":
            clauses.append("status = ?")
            params.append(status)
        if direction is not None and direction != "":
            clauses.append("direction = ?")
            params.append(direction)
        if query is not None and query.strip():
            clauses.append("(name LIKE ? OR agent_id LIKE ?)")
            like_q = f"%{query.strip()}%"
            params.extend([like_q, like_q])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"""
            SELECT agent_id, group_id, name, direction, status,
                   source_profile_id, config_json, created_at, updated_at
            FROM agents
            {where_sql}
            ORDER BY updated_at DESC, agent_id ASC
            """,
            params,
        ).fetchall()
        return [
            {
                "agent_id": row["agent_id"],
                "group_id": row["group_id"],
                "name": row["name"],
                "direction": row["direction"],
                "status": row["status"],
                "source_profile_id": row["source_profile_id"],
                "config": _deserialize_json(row["config_json"]) or {},
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    def delete_agent(self, agent_id: str) -> bool:
        with self._conn:
            cur = self._conn.execute("DELETE FROM agents WHERE agent_id = ?", (agent_id,))
            return cur.rowcount > 0

    @property
    def connection(self) -> sqlite3.Connection:
        """Expose underlying SQLite connection for cohesive domain stores (e.g. CrmStore)."""
        return self._conn


# ---------------------------------------------------------------------------
# Module-level zero-config convenience wrappers (respect INQUIRY_DB_PATH)
# ---------------------------------------------------------------------------


def save_task(
    spec: InquiryTaskSpec | dict[str, Any],
    *,
    title: str | None = None,
    change_summary: str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.save_task(spec, title=title, change_summary=change_summary)


def list_tasks(
    *,
    limit: int = 50,
    offset: int = 0,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.list_tasks(limit=limit, offset=offset)


def load_task(
    task_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.load_task(task_id)


def save_session(
    session_id: str,
    task_id: str,
    supplier_id: str,
    *,
    status: str = "in_progress",
    state: dict[str, Any] | BaseModel | str | None = None,
    result: CallResult | dict[str, Any] | str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.save_session(
            session_id,
            task_id,
            supplier_id,
            status=status,
            state=state,
            result=result,
        )


def load_sessions(
    task_id: str,
    *,
    supplier_id: str | None = None,
    status: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.load_sessions(task_id, supplier_id=supplier_id, status=status)


def append_revision(
    task_id: str,
    revision: int,
    change_summary: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.append_revision(task_id, revision, change_summary)


def load_revisions(
    task_id: str,
    *,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.load_revisions(task_id)


def restore_checkpoint(
    task_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.restore_checkpoint(task_id)


def task_queue_next(
    task_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.task_queue_next(task_id)


def save_qa_report(
    call_id: str,
    qa_report: Any,
    score: Any = None,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.save_qa_report(call_id, qa_report, score=score)


def get_qa_report(
    call_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.get_qa_report(call_id)


def save_eval_run(
    run_id: str,
    *,
    script_name: str,
    prompt_count: int,
    model_count: int,
    ok_cells: int,
    error_cells: int,
    summary: Any = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.save_eval_run(
            run_id,
            script_name=script_name,
            prompt_count=prompt_count,
            model_count=model_count,
            ok_cells=ok_cells,
            error_cells=error_cells,
            summary=summary,
        )


def list_eval_runs(
    *,
    limit: int = 50,
    offset: int = 0,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.list_eval_runs(limit=limit, offset=offset)


def save_supplier_memory(
    phone: str,
    *,
    call_id: str,
    facts: dict[str, Any] | None = None,
    summary: str = "",
    disposition: str = "",
    task_id: str | None = None,
    updated_at: str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.save_supplier_memory(
            phone,
            call_id=call_id,
            facts=facts,
            summary=summary,
            disposition=disposition,
            task_id=task_id,
            updated_at=updated_at,
        )


def get_supplier_memory(
    phone: str,
    *,
    task_id: str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.get_supplier_memory(phone, task_id=task_id)
def save_skill_group(
    group_id: str,
    *,
    name: str,
    description: str = "",
    enabled: bool = True,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.save_skill_group(
            group_id, name=name, description=description, enabled=enabled
        )


def list_skill_groups(*, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.list_skill_groups()


def save_skill_item(
    item_payload: dict[str, Any],
    *,
    group_id: str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.save_skill_item(item_payload, group_id=group_id)


def list_skill_items(
    *,
    group_id: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.list_skill_items(group_id=group_id)


def save_plugin_config(
    plugin_payload: dict[str, Any],
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.save_plugin_config(plugin_payload)


def list_plugin_configs(
    *,
    kind: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.list_plugin_configs(kind=kind)


def save_agent_group(
    group_id: str,
    *,
    name: str,
    description: str = "",
    sort_order: int = 0,
    created_at: str | None = None,
    updated_at: str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.save_agent_group(
            group_id,
            name=name,
            description=description,
            sort_order=sort_order,
            created_at=created_at,
            updated_at=updated_at,
        )


def list_agent_groups(*, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.list_agent_groups()


def save_agent(
    agent_id: str,
    *,
    group_id: str = "default",
    name: str,
    direction: str = "outbound",
    status: str = "draft",
    source_profile_id: str = "",
    config: dict[str, Any] | str | None = None,
    created_at: str | None = None,
    updated_at: str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.save_agent(
            agent_id,
            group_id=group_id,
            name=name,
            direction=direction,
            status=status,
            source_profile_id=source_profile_id,
            config=config,
            created_at=created_at,
            updated_at=updated_at,
        )


def get_agent(agent_id: str, *, db_path: str | Path | None = None) -> dict[str, Any] | None:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.get_agent(agent_id)


def list_agents(
    *,
    group_id: str | None = None,
    status: str | None = None,
    direction: str | None = None,
    query: str | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.list_agents(group_id=group_id, status=status, direction=direction, query=query)


def delete_agent(agent_id: str, *, db_path: str | Path | None = None) -> bool:
    with SQLiteCheckpointer(db_path=db_path) as cp:
        return cp.delete_agent(agent_id)
