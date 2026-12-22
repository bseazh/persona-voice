"""Compact Chinese call-situation renderer for the unified chat brain."""
from __future__ import annotations

from services.task.schemas import GoalStatus

from .ledger import GoalLedger


def _format_goal_brief(ledger: GoalLedger, key: str) -> str:
    g = ledger.goals[key]
    offer_name = ledger.offer_labels.get(g.offer_id, g.offer_id)
    prefix = "" if g.offer_id == "supplier" else f"{offer_name} "
    val = f"{g.value}{g.unit or ''}" if g.value is not None else ""
    if g.status == GoalStatus.PARTIAL and g.missing_detail:
        return f"{prefix}{g.label}：{val}（待补：{g.missing_detail}）"
    if g.status == GoalStatus.DEFERRED:
        return f"{prefix}{g.label}：{g.missing_detail or '对方需后续确认'}"
    return f"{prefix}{g.label}：{val or '已确认'}"


def render_wrapup_summary(ledger: GoalLedger) -> str:
    """Explicit unresolved summary for 40-second forced wrap-up."""
    left = [
        f"{ledger.offer_labels.get(g.offer_id, g.offer_id)}-{g.label}"
        for g in ledger.goals.values()
        if not g.is_alternative and g.status in (GoalStatus.PENDING, GoalStatus.PARTIAL)
    ]
    if not left:
        return "核心目标已全部核实，请直接复述关键报价并礼貌结束通话。"
    return "以下项目尚未拿到完整信息，收尾时说明后续再补问：" + "、".join(left[:5]) + "。"


def _dedup_labels(items: list[str]) -> list[str]:
    """合并重复项（两档各一条的「月租；月租」→「月租」），保序。"""
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def ledger_goal_brief(ledger: GoalLedger) -> dict[str, list[str]]:
    """账本三类目标（已确认 / 还缺 / 对方说后续确认）的标签。"""
    confirmed: list[str] = []
    missing: list[str] = []
    followup: list[str] = []
    for g in sorted(ledger.goals.values(), key=lambda x: (x.order, x.key)):
        if g.is_alternative:
            continue
        if g.status in (GoalStatus.ANSWERED, GoalStatus.PARTIAL):
            confirmed.append(_format_goal_brief(ledger, g.key))
        elif g.status == GoalStatus.PENDING and g.priority.value == "required":
            missing.append(g.label)
        elif g.status == GoalStatus.DEFERRED:
            followup.append(g.label)
    return {"confirmed": confirmed, "missing": missing, "followup": followup}


def render_call_situation(
    ledger: GoalLedger,
    call_task,
    *,
    caution_note: str | None = None,
    remaining_seconds: float | None = None,
    limit_seconds: float | None = None,
    just_now: str | None = None,
) -> str:
    """主脑主导模式下的「通话情况」：只写客观事实，不写待办清单与指令。"""
    brief = ledger_goal_brief(ledger)
    confirmed, followup = brief["confirmed"], brief["followup"]

    lines: list[str] = []
    if confirmed:
        lines.append("已记下：" + "；".join(_dedup_labels(confirmed)[:8]))
    last_turn = getattr(ledger, "last_event_turn", 0) or 0
    if last_turn:
        lines.append(f"账本记到第 {last_turn} 句")
    if followup:
        lines.append("对方说后续确认：" + "；".join(_dedup_labels(followup)[:4]))
    if remaining_seconds is not None and limit_seconds:
        elapsed = max(0.0, float(limit_seconds) - float(remaining_seconds))
        lines.append(
            f"进度：已通话 {int(elapsed // 60)} 分 {int(elapsed % 60)} 秒，"
            f"上限 {int(float(limit_seconds) // 60)} 分钟"
        )
    if just_now:
        lines.append(f"刚才：{just_now}")
    if caution_note:
        lines.append(f"红线提醒：{caution_note}")
    return "\n".join(lines)
