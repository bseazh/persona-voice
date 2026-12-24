"""供应商跨通记忆接口（FR-018 / CCGPT P1）。

复用 ``services/task/runtime/checkpointer.py`` 的 SQLite ``supplier_memories`` 表：
- ``get(phone, *, task_id=None, db_path=None, ttl_days=30)`` 按号码查询记忆，
  无记录返回 ``status="missing", reason="no_record"``，过期返回 ``reason="expired"``，
  异常时 0ms 降级返回 ``reason="memory_unavailable"``，绝不抛异常。
- ``record(...)`` 合并写入 ``facts`` 与去重后的 ``calls`` 列表。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from services.task.runtime import checkpointer

STATUS_NOT_IMPLEMENTED = "not_implemented"


@dataclass(frozen=True)
class SupplierMemory:
    """一家供应商的跨通话记忆。

    - ``phone``：号码（查询键）
    - ``status``：``ok`` / ``missing``（兼容保留 ``not_implemented`` 常量）
    - ``reason``：``recalled`` / ``no_record`` / ``expired`` / ``memory_unavailable``
    - ``facts``：上次确认过的字段，键名与询价账本一致
    - ``calls``：关联过的通话编号
    - ``summary``：简短摘要
    - ``disposition``：供应商意向/状态
    - ``updated_at``：最近更新时间（ISO 8601 UTC）
    """

    phone: str
    status: str
    reason: str
    facts: dict[str, Any] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)
    summary: str = ""
    disposition: str = ""
    updated_at: str = ""


def _is_expired(updated_at: str, ttl_days: int) -> bool:
    if not updated_at:
        return True
    parsed = datetime.fromisoformat(updated_at)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - parsed > timedelta(days=ttl_days)


def get(
    phone: str,
    *,
    task_id: str | None = None,
    db_path: str | Path | None = None,
    ttl_days: int = 30,
) -> SupplierMemory:
    """按号码取供应商记忆；过期或异常时安全降级为 ``status="missing"``。"""
    norm_phone = (phone or "").strip()
    if not norm_phone:
        return SupplierMemory(phone="", status="missing", reason="no_record")

    try:
        row = checkpointer.get_supplier_memory(
            norm_phone,
            task_id=task_id,
            db_path=db_path,
        )
    except Exception:
        return SupplierMemory(
            phone=norm_phone,
            status="missing",
            reason="memory_unavailable",
        )

    if row is None:
        return SupplierMemory(phone=norm_phone, status="missing", reason="no_record")

    try:
        expired = _is_expired(str(row.get("updated_at") or ""), ttl_days)
    except ValueError:
        expired = True

    if expired:
        return SupplierMemory(phone=norm_phone, status="missing", reason="expired")

    return SupplierMemory(
        phone=norm_phone,
        status="ok",
        reason="recalled",
        facts=dict(row.get("facts") or {}),
        calls=list(row.get("calls") or []),
        summary=str(row.get("summary") or ""),
        disposition=str(row.get("disposition") or ""),
        updated_at=str(row.get("updated_at") or ""),
    )


def record(
    phone: str,
    *,
    call_id: str,
    facts: dict[str, Any] | None = None,
    summary: str = "",
    disposition: str = "",
    task_id: str | None = None,
    db_path: str | Path | None = None,
    updated_at: str | None = None,
) -> SupplierMemory:
    """写入或合并一条供应商跨通记忆，并返回合并后的 ``SupplierMemory``。"""
    norm_phone = (phone or "").strip()
    if not norm_phone:
        return SupplierMemory(phone="", status="missing", reason="no_record")
    row = checkpointer.save_supplier_memory(
        norm_phone,
        call_id=call_id,
        facts=facts,
        summary=summary,
        disposition=disposition,
        task_id=task_id,
        updated_at=updated_at,
        db_path=db_path,
    )
    return SupplierMemory(
        phone=row["phone"],
        status="ok",
        reason="recalled",
        facts=dict(row.get("facts") or {}),
        calls=list(row.get("calls") or []),
        summary=str(row.get("summary") or ""),
        disposition=str(row.get("disposition") or ""),
        updated_at=str(row.get("updated_at") or ""),
    )
