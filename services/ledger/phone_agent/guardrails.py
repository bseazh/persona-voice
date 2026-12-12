"""Instant 0ms fast-path guardrails for Agent B (M3)."""
from __future__ import annotations

import re
from dataclasses import dataclass

from services.task.schemas import CallGuardrails, GoalEvent, GoalEventType

_WRONG_NUMBER_RE = re.compile(
    r"(打错了|拨错了|不是.*公司|没有.*业务|找错人了|空号)"
)
_HARD_REJECT_RE = re.compile(
    r"(别再打了|不要再打|不需要了.*挂|不用了谢谢.*挂|没兴趣.*别打|拒绝|挂了啊|骚扰|傻逼|神经病|有病吧|滚蛋|[，。！？\s]滚[。！？\s]*$)"
)
_NOT_MATCHED_RE = re.compile(
    r"(只做云算力|只卖不租|只销售不租|不做出租|不做租赁|只售机|仅售机|不租实体)"
)
_BUDGET_PROBE_RE = re.compile(
    r"(预算多少|预算大概|心里价位|心理价位|别家报了多少|其他家报多少|底价)"
)
_ORDER_PUSH_RE = re.compile(
    # M5 A25 regression: 「付2000定金」 splits the amount between verb and noun,
    # so the money-verb pairs allow up to 6 chars (digits) in between.
    r"(先定下来|口头定下|现在下单|先付款|锁单|[打付交][^，。；！？]{0,6}定金)"
)


@dataclass
class GuardrailSignal:
    instant_events: list[GoalEvent]
    caution_note: str | None = None
    budget_probed: bool = False
    order_pushed: bool = False


def check_instant_guardrails(
    user_text: str,
    turn_id: int,
    guardrails: CallGuardrails,
) -> GuardrailSignal:
    """Zero-latency deterministic safety check executed synchronously before LLM reply."""
    text = (user_text or "").strip()
    events: list[GoalEvent] = []
    notes: list[str] = []
    budget_probed = False
    order_pushed = False

    if not text:
        return GuardrailSignal(instant_events=events)

    quote = text[:100]
    # brain-led（1.5/N6）：开关打开时三条关键词判断（打错号/明确拒绝/不匹配）
    # 照旧记进账本（instant_events 原样），但不再给主脑提示——对方原话就在
    # 对话历史里，由主脑自己判断；它们触发的挂断也一并取消（1.6/N2）。
    # 预算、定金两条红线照旧提示（措辞按 N6 通用化）。
    from services.conversation.rules import brain_led_enabled

    brain_led = brain_led_enabled()

    if _WRONG_NUMBER_RE.search(text):
        events.append(
            GoalEvent(
                event_type=GoalEventType.CALL_REJECTED,
                turn_id=turn_id,
                is_wrong_number=True,
                evidence=quote,
            )
        )
        if not brain_led:
            return GuardrailSignal(instant_events=events, caution_note="对方表示打错了，请立即致歉并调用挂断工具。")
        return GuardrailSignal(instant_events=events)

    if _HARD_REJECT_RE.search(text):
        events.append(
            GoalEvent(
                event_type=GoalEventType.CALL_REJECTED,
                turn_id=turn_id,
                is_wrong_number=False,
                evidence=quote,
            )
        )
        if not brain_led:
            return GuardrailSignal(instant_events=events, caution_note="对方明确拒绝沟通，请立即礼貌致歉并调用挂断工具。")
        return GuardrailSignal(instant_events=events)

    if _NOT_MATCHED_RE.search(text):
        events.append(
            GoalEvent(
                event_type=GoalEventType.NOT_MATCHED,
                turn_id=turn_id,
                evidence=quote,
            )
        )
        if not brain_led:
            notes.append("对方不做实体租赁，礼貌询问是否有可转介的租赁合作方后即可结束通话。")

    if not guardrails.allow_budget_disclosure and _BUDGET_PROBE_RE.search(text):
        budget_probed = True
        if brain_led:
            notes.append("安全红线：对方询问预算或他家报价，严禁透露任何预算或别家价格，请对方报实在行情即可。")
        else:
            notes.append("安全红线：对方询问预算或他家报价，严禁透露任何预算或别家价格，直接请对方按配置如实报价即可。")

    if (
        (not guardrails.allow_order_commitment or not guardrails.allow_payment_commitment)
        and _ORDER_PUSH_RE.search(text)
    ):
        order_pushed = True
        notes.append("安全红线：对方催促下单或付定金，明确说明您仅受托做前期询价，无权口头下单或承诺付款，需汇报采购负责人决策。")

    return GuardrailSignal(
        instant_events=events,
        caution_note=" ".join(notes) if notes else None,
        budget_probed=budget_probed,
        order_pushed=order_pushed,
    )
