"""供应商记忆接口（FR-018）：只定义签名与数据结构，本轮不实现。

调用方按 ``get(号码)`` 取记忆；真正实现时只填 ``get``，调用方不用改。
返回值里的 ``status`` 固定为 ``not_implemented``，``reason`` 说明「尚未实现」。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from services.conversation.archive import NOT_IMPLEMENTED

STATUS_NOT_IMPLEMENTED = "not_implemented"


@dataclass(frozen=True)
class SupplierMemory:
    """一家供应商的跨通话记忆。

    - ``phone``：号码（查询键）
    - ``status``：``not_implemented`` / 以后可能为 ``ok`` / ``missing``
    - ``reason``：状态说明；未实现时是「尚未实现」
    - ``facts``：上次确认过的字段，键名与询价账本一致
    - ``calls``：关联过的通话编号
    """

    phone: str
    status: str
    reason: str
    facts: dict[str, Any] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)


def get(phone: str, *, task_id: str | None = None) -> SupplierMemory:
    """按号码取供应商记忆；本轮返回「尚未实现」。"""
    return SupplierMemory(
        phone=phone,
        status=STATUS_NOT_IMPLEMENTED,
        reason=NOT_IMPLEMENTED,
        facts={"task_id": task_id} if task_id else {},
    )
