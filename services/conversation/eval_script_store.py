"""坏案例台词本存储与判分（Core-4Loop 契约 #1 · W1 Day 2）。

双模式存储的 SQLite 侧：复用 checkpointer 连接管理 ``eval_scripts`` 表
（不新开存储位置），提供 CRUD、从通话逐字稿一键提取对方台词、
``expectations`` 自动判分器（PASS/FAIL + diff）与 sim-call JSON 导出
（与 ``scripts/sim_call.py --script-file`` 100% 兼容；另一侧 Git JSON
落 ``scripts/sim-scripts/`` 由导出文件承担）。

方案 B 的 AI 4 桶分诊、桶 A/B 守卫与版本回滚在后续任务接入本模块。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from services.task.runtime.checkpointer import (
    SQLiteCheckpointer,
    _deserialize_json,
    _serialize_json,
    _utc_now,
)

# 提取台词本时对方轮次缺失/非法 delay_ms 的兜底值（毫秒）。
DEFAULT_TURN_DELAY_MS = 400

# 自动生成的 script_id 前缀（对齐 intent.md §2 示例 badcase-...）。
SCRIPT_ID_PREFIX = "badcase"


class EvalExpectations(BaseModel):
    """台词本回归预期：字段缺省（None / 空列表）= 不设该门槛。"""

    must_not_hangup_before_turn: int | None = None
    expected_grade: str | None = None
    must_extract_fields: list[str] = Field(default_factory=list)


class EvalScriptRecord(BaseModel):
    """``eval_scripts`` 一行的内存表示（坏案例台词本记录）。

    ``script_id`` 允许空串：由 ``save_script`` 自动生成（``badcase-...``）。
    """

    script_id: str = ""
    title: str = ""
    agent_id: str = ""
    source_session_id: str = ""
    turns: list[dict[str, Any]] = Field(default_factory=list)
    expectations: EvalExpectations = Field(default_factory=EvalExpectations)
    created_at: str = ""
    updated_at: str = ""


def _turn_speaker(turn: dict[str, Any]) -> str:
    """宽容读取轮次说话人：``speaker`` 优先，回退 ``role``（与 scoring 同款）。"""
    raw = turn.get("speaker") or turn.get("role") or ""
    return str(raw).strip().lower()


def _turn_text(turn: dict[str, Any]) -> str:
    """宽容读取轮次文本：``text`` 优先，回退 ``content``（与 scoring 同款）。"""
    raw = turn.get("text") if turn.get("text") is not None else turn.get("content", "")
    return str(raw).strip()


def _coerce_delay_ms(raw: Any) -> int:
    """把逐字稿里的 delay_ms 归一成非负整数，缺失/非法回落默认值。"""
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_TURN_DELAY_MS
    return value if value >= 0 else DEFAULT_TURN_DELAY_MS


def extract_customer_turns(transcript: list[dict] | None) -> list[dict[str, Any]]:
    """从通话逐字稿提取对方（customer）轮次；AI 轮次与空文本一律丢弃。

    输出条目形状固定为 ``{"role": "customer", "text": ..., "delay_ms": ...}``。
    """
    turns: list[dict[str, Any]] = []
    for entry in transcript or []:
        if not isinstance(entry, dict):
            continue
        if _turn_speaker(entry) != "customer":
            continue
        text = _turn_text(entry)
        if not text:
            continue
        turns.append(
            {
                "role": "customer",
                "text": text,
                "delay_ms": _coerce_delay_ms(entry.get("delay_ms")),
            }
        )
    return turns


def _norm_grade(value: Any) -> str:
    """评级归一（去空白 + 大写），None 归空串。"""
    return str(value).strip().upper() if value is not None else ""


def _is_blank(value: Any) -> bool:
    """抽取字段「缺失或为空」的判定：None、空白串、空容器都算空。"""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict, tuple, set)):
        return len(value) == 0
    return False


def evaluate_script_expectations(
    run_result: dict,
    expectations: EvalExpectations | dict,
) -> dict[str, Any]:
    """按 ``expectations`` 给一通复跑结果判分，返回 ``{"passed": bool, "diffs": [...]}``。

    ``run_result`` 形状锁定为
    ``{"hung_up_at_turn": int|None, "qa_grade": str|None, "extracted_fields": dict}``。

    FAIL 规则（每条违例产出一个 diff）：
    - ``hung_up_at_turn`` 非 None 且小于 ``must_not_hangup_before_turn``；
    - ``qa_grade`` 与 ``expected_grade`` 不一致（去空白大写后比较）；
    - ``must_extract_fields`` 任一字段在 ``extracted_fields`` 缺失或为空，
      diff 字段名为 ``must_extract_fields:<name>``。
    预期项为 None / 空列表时不启用对应规则；全部满足返回 ``{"passed": True, "diffs": []}``。
    """
    exp = (
        expectations
        if isinstance(expectations, EvalExpectations)
        else EvalExpectations.model_validate(expectations)
    )
    hangup = run_result.get("hung_up_at_turn")
    qa_grade = run_result.get("qa_grade")
    extracted = run_result.get("extracted_fields") or {}

    diffs: list[dict[str, Any]] = []
    if (
        exp.must_not_hangup_before_turn is not None
        and hangup is not None
        and hangup < exp.must_not_hangup_before_turn
    ):
        diffs.append(
            {
                "field": "must_not_hangup_before_turn",
                "expected": exp.must_not_hangup_before_turn,
                "actual": hangup,
            }
        )
    if exp.expected_grade is not None and _norm_grade(qa_grade) != _norm_grade(exp.expected_grade):
        diffs.append(
            {
                "field": "expected_grade",
                "expected": exp.expected_grade,
                "actual": qa_grade,
            }
        )
    for name in exp.must_extract_fields:
        value = extracted.get(name)
        if _is_blank(value):
            diffs.append(
                {
                    "field": f"must_extract_fields:{name}",
                    "expected": "非空",
                    "actual": value,
                }
            )
    return {"passed": not diffs, "diffs": diffs}


def _new_script_id() -> str:
    """生成新台词本编号：``badcase-<YYYYMMDD>-<8 位随机>``。"""
    stamp = _utc_now()[:10].replace("-", "")
    return f"{SCRIPT_ID_PREFIX}-{stamp}-{uuid4().hex[:8]}"


class EvalScriptStore:
    """坏案例台词本 SQLite 存储（复用 checkpointer 连接，不新开存储位置）。"""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = db_path
        self._cp = SQLiteCheckpointer(db_path=db_path)

    def close(self) -> None:
        self._cp.close()

    def __enter__(self) -> "EvalScriptStore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    @property
    def _conn(self):
        return self._cp.connection

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def save_script(self, record_or_dict: EvalScriptRecord | dict) -> EvalScriptRecord:
        """插入或更新一条台词本；接受 record 或 dict，返回落库后的 record。

        ``script_id`` 缺省时自动生成；重复保存同一 ``script_id`` 保留首次
        ``created_at`` 并刷新 ``updated_at``。
        """
        raw = (
            record_or_dict.model_dump()
            if isinstance(record_or_dict, EvalScriptRecord)
            else dict(record_or_dict)
        )
        record = EvalScriptRecord.model_validate(raw)
        now = _utc_now()
        script_id = (record.script_id or "").strip() or _new_script_id()

        existing = self._conn.execute(
            "SELECT created_at FROM eval_scripts WHERE script_id = ?",
            (script_id,),
        ).fetchone()
        created_at = record.created_at or (existing["created_at"] if existing else now)
        updated_at = record.updated_at or now

        turns_json = _serialize_json(record.turns, default="[]")
        expectations_json = _serialize_json(record.expectations.model_dump(), default="{}")

        with self._conn:
            self._conn.execute(
                """
                INSERT INTO eval_scripts (
                    script_id, title, agent_id, source_session_id,
                    turns_json, expectations_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(script_id) DO UPDATE SET
                    title = excluded.title,
                    agent_id = excluded.agent_id,
                    source_session_id = excluded.source_session_id,
                    turns_json = excluded.turns_json,
                    expectations_json = excluded.expectations_json,
                    updated_at = excluded.updated_at
                """,
                (
                    script_id,
                    record.title,
                    record.agent_id,
                    record.source_session_id,
                    turns_json,
                    expectations_json,
                    created_at,
                    updated_at,
                ),
            )

        return EvalScriptRecord(
            script_id=script_id,
            title=record.title,
            agent_id=record.agent_id,
            source_session_id=record.source_session_id,
            turns=record.turns,
            expectations=record.expectations,
            created_at=created_at,
            updated_at=updated_at,
        )

    def get_script(self, script_id: str) -> EvalScriptRecord | None:
        """按编号取一条台词本，不存在返回 None。"""
        row = self._conn.execute(
            """
            SELECT script_id, title, agent_id, source_session_id,
                   turns_json, expectations_json, created_at, updated_at
            FROM eval_scripts
            WHERE script_id = ?
            """,
            ((script_id or "").strip(),),
        ).fetchone()
        if row is None:
            return None
        return self._record_from_row(row)

    def list_scripts(
        self,
        agent_id: str | None = None,
        limit: int = 50,
    ) -> list[EvalScriptRecord]:
        """列出台词本（可按 agent 过滤），最近更新在前。"""
        params: list[Any] = []
        where_sql = ""
        if agent_id is not None and agent_id != "":
            where_sql = "WHERE agent_id = ?"
            params.append(agent_id)
        params.append(int(limit))
        rows = self._conn.execute(
            f"""
            SELECT script_id, title, agent_id, source_session_id,
                   turns_json, expectations_json, created_at, updated_at
            FROM eval_scripts
            {where_sql}
            ORDER BY updated_at DESC, script_id ASC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [self._record_from_row(row) for row in rows]

    def delete_script(self, script_id: str) -> bool:
        """按编号删除台词本；返回是否真的删掉了。"""
        with self._conn:
            cur = self._conn.execute(
                "DELETE FROM eval_scripts WHERE script_id = ?",
                ((script_id or "").strip(),),
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # 通话提取 & sim-call 导出
    # ------------------------------------------------------------------

    def extract_from_call(
        self,
        session_id: str,
        transcript: list[dict],
        *,
        title: str,
        agent_id: str,
        expectations: dict | None = None,
    ) -> EvalScriptRecord:
        """从一通通话逐字稿一键生成坏案例台词本并落库。

        只保留 customer 轮次；``expectations`` 缺省为全不设门槛。
        """
        record = EvalScriptRecord(
            script_id=_new_script_id(),
            title=title,
            agent_id=agent_id,
            source_session_id=session_id,
            turns=extract_customer_turns(transcript),
            expectations=(
                EvalExpectations.model_validate(expectations)
                if expectations is not None
                else EvalExpectations()
            ),
        )
        return self.save_script(record)

    def export_sim_call_json(self, script_id: str) -> dict[str, Any]:
        """导出与 ``scripts/sim_call.py --script-file`` 100% 兼容的台词本 JSON。

        ``lines`` 为对方台词的字符串数组；``_comment`` 供人读；其余为溯源
        元数据（``script_id`` / ``source_session_id`` / ``agent_id`` /
        ``turns`` / ``expectations``）。台词本不存在抛 ``KeyError``。
        """
        record = self.get_script(script_id)
        if record is None:
            raise KeyError(f"eval_script not found: {script_id}")
        lines = [
            str(turn.get("text") or "").strip()
            for turn in record.turns
            if str(turn.get("text") or "").strip()
        ]
        return {
            "_comment": f"坏案例台词本：{record.title}（来源通话 {record.source_session_id}）",
            "lines": lines,
            "script_id": record.script_id,
            "source_session_id": record.source_session_id,
            "agent_id": record.agent_id,
            "turns": record.turns,
            "expectations": record.expectations.model_dump(),
        }

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _record_from_row(self, row: sqlite3.Row) -> EvalScriptRecord:
        turns = _deserialize_json(row["turns_json"]) or []
        expectations = EvalExpectations.model_validate(
            _deserialize_json(row["expectations_json"]) or {}
        )
        return EvalScriptRecord(
            script_id=row["script_id"],
            title=row["title"],
            agent_id=row["agent_id"],
            source_session_id=row["source_session_id"],
            turns=turns,
            expectations=expectations,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
