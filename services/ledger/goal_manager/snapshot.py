"""Compact Chinese context snapshot renderer for Agent B llm_node injection (M1)."""
from __future__ import annotations

from services.task.schemas import GoalStatus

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


def render_llm_driven_note(
    ledger, prompt_config=None, max_chars: int = 500, *, quick_screen_core: set[str] | None = None
) -> str:
    """M10: 3-line note for decision_mode="llm_driven" — NO per-field commands.

    Line1 已获取 (answered only — goals deferred by breaker/mode are NOT claimed)
    / Line2 还缺 (only enabled question labels) / Line3 pacing + end_call reminder.
    ``quick_screen_core`` (M9-G) narrows 还缺 to the quick-screen core fields and
    swaps the reminder for the 30-second closure rule. The LLM decides how/when
    to ask and hang up.
    """
    answered = {
        g.field_id
        for g in ledger.goals.values()
        if g.status == GoalStatus.ANSWERED
    }
    resolved = answered | {
        g.field_id
        for g in ledger.goals.values()
        if g.status.value in ("deferred", "not_applicable")
    }
    got_items: list[str] = []
    missing_items: list[str] = []
    if prompt_config is not None and getattr(prompt_config, "question_items", None):
        items = [(q.id, q.label) for q in prompt_config.question_items if q.enabled]
        if quick_screen_core is not None:
            items = [(qid, label) for qid, label in items if qid in quick_screen_core]
            covered = {qid for qid, _ in items}
            # Core field without a question item (e.g. written_quote_contact)
            # still counts — the WeChat step is the whole point of quick-screen.
            specs = getattr(ledger, "field_specs", {}) or {}
            items += [
                (fid, spec.label)
                for fid, spec in specs.items()
                if fid in quick_screen_core and fid not in covered
            ]
        for qid, label in items:
            if qid in answered:
                got_items.append(label)
            elif qid not in resolved:
                missing_items.append(label)
    else:
        for g in sorted(ledger.goals.values(), key=lambda x: (x.order, x.key)):
            if g.is_alternative or g.scope.value != "offer":
                continue
            if g.status.value == "answered":
                got_items.append(g.label)
            elif g.status.value in ("pending", "partial") and g.priority.value == "required":
                missing_items.append(g.label)
    reminder = (
        "提醒：这是 30 秒初筛电话，只确认「租不租 + 月租大概区间 + 加微信发配置单」，不追问其他；"
        "三件拿到、对方不耐烦或要挂时，道谢一句后立刻调用 end_call 挂断。"
        if quick_screen_core is not None
        else "提醒：按真人聊天节奏自然衔接，对方不耐烦或重复说过的直接跳过；打错号/聊完/对方要挂时，简短告别后立刻调用 end_call 挂断。"
    )
    lines = [
        "已获取：" + ("；".join(got_items[:8]) if got_items else "（暂无）"),
        "还缺：" + ("；".join(missing_items[:8]) if missing_items else "（无，可以收尾）"),
        reminder,
    ]
    text = "\n".join(lines)
    return text if len(text) <= max_chars else text[:max_chars]


def render_chat_brain_facts(ledger: GoalLedger, call_task, caution_note: str | None = None) -> str:
    """方案3·两脑分离：给聊天主脑的「纯事实」只读快照（全量具体背景，取消截断）。

    只输出客观事实：线索状态、我方对接人、完整采购底牌、已确认的报价/现货、
    还缺哪些信息、对方是否说待确认。严禁包含「建议焦点 / 必须问 / 两档一起问 /
    下一句」等任何指令——主脑怎么说话完全由它的人设和代码回合状态机决定。

    ``caution_note``（FR-007）：护栏（预算打探 / 下单施压等）产生的红线提醒，
    存在时并入快照末尾，真机与演练共用同一读者路径；缺省 None 不改变旧输出。
    """
    # R9：零跨行业硬编码——我方对接人 100% 从 buyer_identity 动态渲染。
    identity = (getattr(call_task, "buyer_identity", None) or "采购专员").strip()
    clue = (getattr(call_task.supplier, "notes", None) or "").strip()
    clue_str = (
        f"首次主动致电（官网线索备注：{clue}），此前对方销售未联系过我方"
        if clue
        else "官网查号首次主动致电，此前无人联系过我方（对方若称已派人联系，可核对对方贵姓或尾号）"
    )
    lines: list[str] = [
        f"采购目标：{call_task.objective[:80]}",
        f"线索状态：{clue_str}",
        f"我方对接：{identity}（直接用当前来电号码搜微信即可，严禁编造其他手机号段）；"
        "未知技术细节由我方技术同事在微信核对",
    ]

    facts = getattr(call_task, "buyer_facts", None)
    if facts is not None:
        fact_parts = [
            f"{k}：{v.strip()}"
            for k, v in (
                ("数量", facts.quantity),
                ("租期", facts.rental_plan),
                ("到位时间", facts.need_by),
                ("用途", facts.usage),
                ("配置底线", facts.spec_floor),
                ("收货开票", facts.delivery_invoice),
                ("备注", facts.notes or ""),
            )
            if v and v.strip()
        ]
        if fact_parts:
            lines.append("我方底牌：" + "；".join(fact_parts))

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

    if confirmed:
        lines.append("已确认：" + "；".join(confirmed[:8]))
    if missing:
        lines.append("还没问到：" + "；".join(missing[:8]))
    if followup:
        lines.append("对方说后续确认（勿追问）：" + "；".join(followup[:4]))
    if caution_note:
        lines.append(f"红线提醒：{caution_note}")
    if ledger.hangup_reason and ledger.hangup_reason.value != "none":
        lines.append(f"通话状态：{ledger.hangup_reason.value}")
    return "\n".join(lines)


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
    """账本三类目标（已确认 / 还缺 / 对方说后续确认）的标签。

    ``render_call_situation`` 与全链路白盒快照共用这一份：日志里「生成前账本认为
    还缺什么」和主脑实际看到的「还没聊到」出自同一函数，不会各算各的。
    """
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
    """brain-led 开关打开时的「通话情况」（spec D4）：只写事实，不写指令。

    上下文收敛（context-facts-not-scripts K4，2026-12-22）：只报事实——
    已记到什么、账本记到第几句、对方说后续确认什么；「还没聊到」缺项清单
    已删（实验证明它是一份常驻待办，主脑会照着把清单问完、翻来覆去）。
    「你已问过什么」由 context.render_situation_message 追加（那里才有 core）。
    """
    brief = ledger_goal_brief(ledger)
    confirmed, missing, followup = brief["confirmed"], brief["missing"], brief["followup"]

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
