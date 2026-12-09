"""通话自评接口（FR-018）：只定义签名与数据结构，本轮不实现。

调用方按这里的结构取结果；真正实现时只填 ``score_call``，调用方不用改。
返回值里的 ``status`` 固定为 ``not_implemented``，``reason`` 说明「尚未实现」，
避免空分数被误当成真实评分。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from services.conversation.archive import NOT_IMPLEMENTED

STATUS_NOT_IMPLEMENTED = "not_implemented"


@dataclass(frozen=True)
class CallScore:
    """一通电话的自评结果。

    - ``call_id``：通话编号（= consult_sessions.id）
    - ``status``：``not_implemented`` / 以后可能为 ``ok`` / ``failed``
    - ``reason``：状态说明；未实现时是「尚未实现」
    - ``dimensions``：分项得分（0~100），键名待定，先留空
    - ``notes``：文字说明
    """

    call_id: str
    status: str
    reason: str
    dimensions: dict[str, float] = field(default_factory=dict)
    notes: str = ""


def score_call(
    call_id: str,
    *,
    transcript: list[dict[str, Any]] | None = None,
    result: dict[str, Any] | None = None,
) -> CallScore:
    """按通话编号给这通电话打分；本轮返回「尚未实现」。"""
    return CallScore(
        call_id=call_id,
        status=STATUS_NOT_IMPLEMENTED,
        reason=NOT_IMPLEMENTED,
        notes="自评接口已预留，实现前不产生任何评分。",
    )
