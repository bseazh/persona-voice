"""Compact Chinese context snapshot renderer for Agent B llm_node injection (M1)."""
from __future__ import annotations

from services.inquiry.schemas import GoalStatus

from .ledger import GoalLedger
from .selector import NextDirective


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


def render_context_snapshot(
    ledger: GoalLedger,
    directive: NextDirective,
    max_chars: int = 360,
) -> str:
    """Render concise progress context (<= 360 chars) to protect real-time voice latency."""
    done, total = ledger.progress_counts()
    lines = [
        "【后台目标进度（仅供衔接，严禁念出括号与字段名）】",
        f"阶段：{directive.phase.value.upper()}（{done}/{total}）",
    ]

    answered = [
        _format_goal_brief(ledger, k)
        for k, g in ledger.goals.items()
        if not g.is_alternative and g.status in (GoalStatus.ANSWERED, GoalStatus.PARTIAL)
    ]
    if answered:
        lines.append("已拿到：" + "；".join(answered[:5]))

    deferred = [
        _format_goal_brief(ledger, k)
        for k, g in ledger.goals.items()
        if g.status == GoalStatus.DEFERRED
    ]
    if deferred:
        lines.append("待跟进（勿重复追问）：" + "；".join(deferred[:3]))

    if ledger.alternative_offer_ids:
        alts = [ledger.offer_labels[oid] for oid in ledger.alternative_offer_ids[:2]]
        lines.append("替代方案（已单列）：" + "、".join(alts))

    if directive.action == "ask_goal" and getattr(directive, "group_goals", None):
        # M9-B topic_grouped: ask one natural question covering the whole group;
        # answered members are already dropped by the selector.
        members = directive.group_goals
        offers = sorted({m.offer_id for m in members if m.offer_id != "supplier"})
        if len(offers) > 1:
            per_offer = "；".join(
                f"{ledger.offer_labels.get(o, o)}的{'、'.join(dict.fromkeys(m.label for m in members if m.offer_id == o))}"
                for o in offers
            )
            lines.append(f"本轮建议焦点：一句话两档一起问——{per_offer}（已答的部分不要重复问）。")
        else:
            fg = members[0]
            offer_name = "" if fg.offer_id == "supplier" else f"{ledger.offer_labels.get(fg.offer_id, fg.offer_id)}的"
            labels = "、".join(dict.fromkeys(m.label for m in members))
            lines.append(f"本轮建议焦点：自然了解{offer_name}{labels}。")
    elif directive.action == "ask_goal" and directive.focus_goal is not None:
        fg = directive.focus_goal
        offer_name = "" if fg.offer_id == "supplier" else f"{ledger.offer_labels.get(fg.offer_id, fg.offer_id)}的"
        detail = f"（重点补齐：{fg.missing_detail}）" if fg.missing_detail else ""
        lines.append(f"本轮建议焦点：自然了解{offer_name}{fg.label}{detail}。")
    elif directive.action == "confirm_summary":
        lines.append("本轮建议焦点：复述已拿到的关键数字、现货与交付时间请对方确认，并要书面报价单。")
    elif directive.action == "wrapup_close":
        lines.append("本轮建议焦点：礼貌告别并调用挂断工具结束通话。")
    elif directive.action == "hard_hangup":
        lines.append("本轮建议焦点：对方已拒绝或错号，立即致歉并调用挂断工具结束。")

    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[: max_chars - 1] + "…"
    return text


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
