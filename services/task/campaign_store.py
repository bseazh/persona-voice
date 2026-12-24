"""CCGPT S2: Outbound Campaign orchestration, 14-outcome stats, Risk Control, Call Time & QA Templates."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from services.task.runtime.checkpointer import SQLiteCheckpointer

CALL_OUTCOME_14_KEYS: tuple[str, ...] = (
    "waiting",
    "connected",
    "carrier_blocked",
    "rejected",
    "no_answer",
    "empty_number",
    "powered_off",
    "suspended",
    "busy",
    "incoming_restricted",
    "overdue",
    "blacklist",
    "user_blocked",
    "assistant",
)

CALL_OUTCOME_14_LABELS: dict[str, str] = {
    "waiting": "等待呼叫",
    "connected": "呼叫成功",
    "carrier_blocked": "运营商拦截",
    "rejected": "拒接",
    "no_answer": "无应答",
    "empty_number": "空号",
    "powered_off": "关机",
    "suspended": "停机",
    "busy": "占线",
    "incoming_restricted": "呼入限制",
    "overdue": "欠费",
    "blacklist": "黑名单",
    "user_blocked": "用户屏蔽",
    "assistant": "小助理",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _empty_14_outcomes() -> dict[str, int]:
    return {k: 0 for k in CALL_OUTCOME_14_KEYS}


def _resolve_cp(
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> tuple[SQLiteCheckpointer, bool]:
    if cp is not None:
        return cp, False
    return SQLiteCheckpointer(db_path=db_path), True


def save_campaign_group(
    group_id: str,
    *,
    name: str,
    description: str = "",
    sort_order: int = 0,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    gid = (group_id or "").strip()
    if not gid:
        raise ValueError("group_id is required")
    now = _utc_now()
    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        conn = conn_owner.connection
        with conn:
            conn.execute(
                """
                INSERT INTO campaign_groups (group_id, name, description, sort_order, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(group_id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    sort_order = excluded.sort_order,
                    updated_at = excluded.updated_at
                """,
                (gid, (name or gid).strip(), str(description or ""), int(sort_order), now, now),
            )
        return {
            "group_id": gid,
            "name": (name or gid).strip(),
            "description": str(description or ""),
            "sort_order": int(sort_order),
            "updated_at": now,
        }
    finally:
        if should_close:
            conn_owner.close()


def list_campaign_groups(
    *,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        rows = conn_owner.connection.execute(
            """
            SELECT group_id, name, description, sort_order, created_at, updated_at
            FROM campaign_groups
            ORDER BY sort_order ASC, updated_at DESC
            """
        ).fetchall()
        return [
            {
                "group_id": r["group_id"],
                "name": r["name"],
                "description": r["description"],
                "sort_order": int(r["sort_order"]),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]
    finally:
        if should_close:
            conn_owner.close()


def create_campaign(
    *,
    name: str,
    agent_id: str,
    group_id: str = "default",
    leads: list[dict[str, Any]] | None = None,
    is_test: bool = False,
    dry_run: bool = True,
    config: dict[str, Any] | None = None,
    campaign_id: str | None = None,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("campaign name is required")
    clean_agent_id = (agent_id or "").strip()
    if not clean_agent_id:
        raise ValueError("agent_id is required")

    cid = (campaign_id or "").strip() or f"camp_{uuid4().hex[:10]}"
    now = _utc_now()
    leads_list = list(leads or [])
    stats_init = {
        "total_calls": 0,
        "total_duration_s": 0.0,
        "outcomes": _empty_14_outcomes(),
    }
    cfg = dict(config or {})

    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        conn = conn_owner.connection
        with conn:
            conn.execute(
                """
                INSERT INTO campaigns (
                    campaign_id, group_id, name, agent_id, status,
                    is_test, dry_run, leads_json, stats_json, config_json,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(campaign_id) DO UPDATE SET
                    group_id = excluded.group_id,
                    name = excluded.name,
                    agent_id = excluded.agent_id,
                    is_test = excluded.is_test,
                    dry_run = excluded.dry_run,
                    leads_json = excluded.leads_json,
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (
                    cid,
                    (group_id or "default").strip(),
                    clean_name,
                    clean_agent_id,
                    "draft",
                    1 if is_test else 0,
                    1 if dry_run else 0,
                    json.dumps(leads_list, ensure_ascii=False),
                    json.dumps(stats_init, ensure_ascii=False),
                    json.dumps(cfg, ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return get_campaign(cid, cp=conn_owner) or {}
    finally:
        if should_close:
            conn_owner.close()


def _row_to_campaign(row: Any) -> dict[str, Any]:
    stats = json.loads(row["stats_json"] or "{}")
    outcomes = _empty_14_outcomes()
    for k, v in (stats.get("outcomes") or {}).items():
        if k in outcomes:
            outcomes[k] = int(v)
    return {
        "campaign_id": row["campaign_id"],
        "group_id": row["group_id"],
        "name": row["name"],
        "agent_id": row["agent_id"],
        "status": row["status"],
        "is_test": bool(row["is_test"]),
        "dry_run": bool(row["dry_run"]),
        "leads": json.loads(row["leads_json"] or "[]"),
        "stats": {
            "total_calls": int(stats.get("total_calls", 0)),
            "total_duration_s": float(stats.get("total_duration_s", 0.0)),
            "outcomes": outcomes,
        },
        "config": json.loads(row["config_json"] or "{}"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def get_campaign(
    campaign_id: str,
    *,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        row = conn_owner.connection.execute(
            "SELECT * FROM campaigns WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchone()
        return _row_to_campaign(row) if row is not None else None
    finally:
        if should_close:
            conn_owner.close()


def list_campaigns(
    *,
    group_id: str | None = None,
    status: str | None = None,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        clauses: list[str] = []
        params: list[Any] = []
        if group_id:
            clauses.append("group_id = ?")
            params.append(group_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn_owner.connection.execute(
            f"SELECT * FROM campaigns {where_sql} ORDER BY updated_at DESC, campaign_id ASC",
            tuple(params),
        ).fetchall()
        return [_row_to_campaign(r) for r in rows]
    finally:
        if should_close:
            conn_owner.close()


def update_campaign_status(
    campaign_id: str,
    new_status: Literal["draft", "running", "paused", "completed"],
    *,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    if new_status not in ("draft", "running", "paused", "completed"):
        return {"ok": False, "error": f"invalid_status:{new_status}"}

    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        camp = get_campaign(campaign_id, cp=conn_owner)
        if camp is None:
            return {"ok": False, "error": "campaign_not_found"}

        if new_status == "running":
            agent_row = conn_owner.get_agent(camp["agent_id"])
            if agent_row is None or agent_row.get("status") != "published":
                return {
                    "ok": False,
                    "error": "agent_not_published",
                    "detail": "绑定智能体不存在或尚未发布，请先发布后再启动外呼任务",
                }

        now = _utc_now()
        with conn_owner.connection:
            conn_owner.connection.execute(
                "UPDATE campaigns SET status = ?, updated_at = ? WHERE campaign_id = ?",
                (new_status, now, campaign_id),
            )
        updated = get_campaign(campaign_id, cp=conn_owner)
        return {"ok": True, "campaign": updated}
    finally:
        if should_close:
            conn_owner.close()


def record_campaign_call_outcome(
    campaign_id: str,
    outcome_key: str,
    *,
    duration_s: float = 0.0,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    if outcome_key not in CALL_OUTCOME_14_KEYS:
        raise ValueError(f"Unknown outcome_key: {outcome_key!r}")
    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        camp = get_campaign(campaign_id, cp=conn_owner)
        if camp is None:
            raise ValueError(f"Campaign not found: {campaign_id}")
        stats = camp["stats"]
        stats["total_calls"] = int(stats["total_calls"]) + 1
        stats["total_duration_s"] = round(float(stats["total_duration_s"]) + max(0.0, float(duration_s)), 3)
        stats["outcomes"][outcome_key] = int(stats["outcomes"].get(outcome_key, 0)) + 1
        now = _utc_now()
        with conn_owner.connection:
            conn_owner.connection.execute(
                "UPDATE campaigns SET stats_json = ?, updated_at = ? WHERE campaign_id = ?",
                (json.dumps(stats, ensure_ascii=False), now, campaign_id),
            )
        return get_campaign(campaign_id, cp=conn_owner) or {}
    finally:
        if should_close:
            conn_owner.close()


def aggregate_workbench_stats(
    *,
    granularity: Literal["day", "month", "year"] = "day",
    include_test: bool = True,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        campaigns = list_campaigns(cp=conn_owner)
        outcomes = _empty_14_outcomes()
        total_calls = 0
        total_duration_s = 0.0
        campaign_count = 0

        for camp in campaigns:
            if not include_test and camp["is_test"]:
                continue
            campaign_count += 1
            stats = camp["stats"]
            total_calls += int(stats.get("total_calls", 0))
            total_duration_s += float(stats.get("total_duration_s", 0.0))
            for k in CALL_OUTCOME_14_KEYS:
                outcomes[k] += int((stats.get("outcomes") or {}).get(k, 0))

        connected = outcomes["connected"]
        connect_rate = round((connected / total_calls) * 100.0, 2) if total_calls > 0 else 0.0
        avg_duration_s = round(total_duration_s / connected, 1) if connected > 0 else 0.0

        return {
            "granularity": granularity,
            "include_test": bool(include_test),
            "campaign_count": campaign_count,
            "total_calls": total_calls,
            "connected_count": connected,
            "connect_rate": connect_rate,
            "avg_duration_s": avg_duration_s,
            "outcomes": outcomes,
            "labels": dict(CALL_OUTCOME_14_LABELS),
        }
    finally:
        if should_close:
            conn_owner.close()


# ---------------------------------------------------------------------------
# Risk Control & Call Time Windows
# ---------------------------------------------------------------------------


def save_risk_rule(
    rule: dict[str, Any],
    *,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    rid = str(rule.get("rule_id") or "").strip() or f"risk_{uuid4().hex[:8]}"
    name = str(rule.get("name") or rid).strip()
    enabled = bool(rule.get("enabled", True))
    window_days = max(1, int(rule.get("window_days", 7)))
    max_calls = max(1, int(rule.get("max_calls_per_number", 2)))
    cfg = {k: v for k, v in rule.items() if k not in ("rule_id", "name", "enabled", "window_days", "max_calls_per_number")}
    now = _utc_now()
    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        with conn_owner.connection:
            conn_owner.connection.execute(
                """
                INSERT INTO risk_rules (rule_id, name, enabled, window_days, max_calls_per_number, config_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rule_id) DO UPDATE SET
                    name = excluded.name,
                    enabled = excluded.enabled,
                    window_days = excluded.window_days,
                    max_calls_per_number = excluded.max_calls_per_number,
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (rid, name, 1 if enabled else 0, window_days, max_calls, json.dumps(cfg, ensure_ascii=False), now),
            )
        return {
            "rule_id": rid,
            "name": name,
            "enabled": enabled,
            "window_days": window_days,
            "max_calls_per_number": max_calls,
            "config": cfg,
            "updated_at": now,
        }
    finally:
        if should_close:
            conn_owner.close()


def list_risk_rules(
    *,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        rows = conn_owner.connection.execute(
            "SELECT * FROM risk_rules ORDER BY updated_at DESC, rule_id ASC"
        ).fetchall()
        return [
            {
                "rule_id": r["rule_id"],
                "name": r["name"],
                "enabled": bool(r["enabled"]),
                "window_days": int(r["window_days"]),
                "max_calls_per_number": int(r["max_calls_per_number"]),
                "config": json.loads(r["config_json"] or "{}"),
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]
    finally:
        if should_close:
            conn_owner.close()


def save_call_time_rule(
    rule: dict[str, Any],
    *,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    rid = str(rule.get("rule_id") or "default").strip()
    name = str(rule.get("name") or "默认呼叫时段").strip()
    enabled = bool(rule.get("enabled", True))
    windows = [str(w).strip() for w in (rule.get("windows") or []) if str(w).strip()]
    now = _utc_now()
    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        with conn_owner.connection:
            conn_owner.connection.execute(
                """
                INSERT INTO call_time_rules (rule_id, name, enabled, windows_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(rule_id) DO UPDATE SET
                    name = excluded.name,
                    enabled = excluded.enabled,
                    windows_json = excluded.windows_json,
                    updated_at = excluded.updated_at
                """,
                (rid, name, 1 if enabled else 0, json.dumps(windows, ensure_ascii=False), now),
            )
        return {
            "rule_id": rid,
            "name": name,
            "enabled": enabled,
            "windows": windows,
            "updated_at": now,
        }
    finally:
        if should_close:
            conn_owner.close()


def get_call_time_rule(
    rule_id: str = "default",
    *,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        row = conn_owner.connection.execute(
            "SELECT * FROM call_time_rules WHERE rule_id = ?",
            (rule_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "rule_id": row["rule_id"],
            "name": row["name"],
            "enabled": bool(row["enabled"]),
            "windows": json.loads(row["windows_json"] or "[]"),
            "updated_at": row["updated_at"],
        }
    finally:
        if should_close:
            conn_owner.close()


def _hhmm_to_minutes(hhmm: str) -> int:
    parts = hhmm.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid HH:MM format: {hhmm!r}")
    return int(parts[0]) * 60 + int(parts[1])


def check_risk_preflight(
    *,
    phone: str,
    recent_calls_count: int = 0,
    current_hhmm: str | None = None,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        # 1. Blacklist check (from P4 crm_blacklist if present)
        bl_row = conn_owner.connection.execute(
            "SELECT phone FROM crm_blacklist WHERE phone = ?",
            (phone.strip(),),
        ).fetchone()
        if bl_row is not None:
            return {"allowed": False, "reason": "blacklisted_number"}

        # 2. Call time window check
        ct = get_call_time_rule("default", cp=conn_owner)
        if ct and ct["enabled"] and ct["windows"] and current_hhmm:
            cur_min = _hhmm_to_minutes(current_hhmm)
            in_window = False
            for win in ct["windows"]:
                if "-" not in win:
                    continue
                start_s, end_s = win.split("-", 1)
                if _hhmm_to_minutes(start_s) <= cur_min <= _hhmm_to_minutes(end_s):
                    in_window = True
                    break
            if not in_window:
                return {"allowed": False, "reason": "outside_call_hours"}

        # 3. Frequency cap check
        for rule in list_risk_rules(cp=conn_owner):
            if not rule["enabled"]:
                continue
            if recent_calls_count >= int(rule["max_calls_per_number"]):
                return {
                    "allowed": False,
                    "reason": "frequency_cap_exceeded",
                    "rule_id": rule["rule_id"],
                }

        return {"allowed": True, "reason": "ok"}
    finally:
        if should_close:
            conn_owner.close()


# ---------------------------------------------------------------------------
# QA Templates CRUD (always defaults customer_only=True)
# ---------------------------------------------------------------------------


def save_qa_template(
    template: dict[str, Any],
    *,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    tid = str(template.get("template_id") or "").strip() or f"qa_{uuid4().hex[:8]}"
    name = str(template.get("name") or tid).strip()
    desc = str(template.get("description") or "").strip()
    # Anti-self-bias default: customer_only defaults to True unless explicitly False
    customer_only = bool(template.get("customer_only", True))
    criteria = list(template.get("criteria") or [])
    now = _utc_now()
    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        with conn_owner.connection:
            conn_owner.connection.execute(
                """
                INSERT INTO qa_templates (template_id, name, description, customer_only, criteria_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(template_id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    customer_only = excluded.customer_only,
                    criteria_json = excluded.criteria_json,
                    updated_at = excluded.updated_at
                """,
                (tid, name, desc, 1 if customer_only else 0, json.dumps(criteria, ensure_ascii=False), now),
            )
        return {
            "template_id": tid,
            "name": name,
            "description": desc,
            "customer_only": customer_only,
            "criteria": criteria,
            "updated_at": now,
        }
    finally:
        if should_close:
            conn_owner.close()


def list_qa_templates(
    *,
    cp: SQLiteCheckpointer | None = None,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    conn_owner, should_close = _resolve_cp(cp, db_path)
    try:
        rows = conn_owner.connection.execute(
            "SELECT * FROM qa_templates ORDER BY updated_at DESC, template_id ASC"
        ).fetchall()
        return [
            {
                "template_id": r["template_id"],
                "name": r["name"],
                "description": r["description"],
                "customer_only": bool(r["customer_only"]),
                "criteria": json.loads(r["criteria_json"] or "[]"),
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]
    finally:
        if should_close:
            conn_owner.close()
