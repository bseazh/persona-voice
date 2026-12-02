"""Post-call grounded verifier converting GoalLedger + transcript into verified CallResult (M6)."""
from __future__ import annotations

import re
from typing import Any, Literal

from services.inquiry.goal_manager import GoalLedger
from services.inquiry.schemas import (
    CallResult,
    EvidenceLevel,
    GoalInstance,
    GoalStatus,
    HangupReason,
    OfferQuote,
)


def _extract_days(text: str | None) -> int | None:
    if not text:
        return None
    if any(k in text for k in ("当天到", "当日到")):
        return 0
    if any(k in text for k in ("明天能到", "次日到", "第二天到", "1天到", "一天到")):
        return 1
    m = re.search(r"(\d+)\s*(?:个?工作日|个?自然日|天)", text)
    if m:
        return int(m.group(1))
    cn_map = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7}
    m_cn = re.search(r"([一两二三四五六七])\s*(?:个?工作日|个?自然日|天)", text)
    if m_cn:
        return cn_map.get(m_cn.group(1))
    return None


def _extract_deposit(text: str | None, offer_id: str) -> float | None:
    if not text or "押金" not in text:
        return None
    if offer_id == "low_4070":
        m = re.search(r"低配[^\d一二三四五六七八九十]{0,4}(\d{3,5}|[一二三四五]千)", text)
        if m:
            return _parse_cn_or_num(m.group(1))
    if offer_id == "high_4090":
        m = re.search(r"高配[^\d一二三四五六七八九十]{0,4}(\d{3,5}|[一二三四五]千)", text)
        if m:
            return _parse_cn_or_num(m.group(1))
    m = re.search(r"押金[^\d一二三四五六七八九十]{0,6}(\d{3,5}|[一二三四五]千)", text)
    return _parse_cn_or_num(m.group(1)) if m else None


def _parse_cn_or_num(token: str) -> float | None:
    if token.isdigit():
        return float(token)
    cn = {"一千": 1000.0, "两千": 2000.0, "二千": 2000.0, "三千": 3000.0, "四千": 4000.0, "五千": 5000.0}
    return cn.get(token)


_CN_DIGIT = {"零": 0, "一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}

_PAYMENT_TERM_PATTERNS = (
    r"押[零一两二三四五六七八九\d]付[一两二三四五六七八九\d]",
    r"货到付款",
    r"发货前(?:付清|付全款|结清|付尾款)",
    r"(?:一次性)?(?:付清|结清)",
    r"款到发货|先款后货|先付后发",
    r"月付|按月付款?|月结",
    r"季付|按季付款?",
    r"半年付",
    r"年付|按年付款?",
)

_SHIP_TRIGGER = re.compile(r"发货|发出|出货|寄出|安排发|送出")
_SHIP_DATE_TOKEN = re.compile(
    r"今天(?:上午|下午)?|明天(?:上午|下午)?|后天"
    r"|\d{1,2}月\d{1,2}[号日]"
    r"|(?:本|下)?周[一二三四五六日天末]"
    r"|星期[一二三四五六日天]"
)


def _cn_number_to_int(token: str) -> int | None:
    token = token.strip()
    if token.isdigit():
        return int(token)
    if token in _CN_DIGIT:
        return _CN_DIGIT[token]
    if token == "十":
        return 10
    m = re.fullmatch(r"([一二三四五六七八九])?十([一二三四五六七八九])?", token)
    if m:
        tens = _CN_DIGIT.get(m.group(1), 1)
        ones = _CN_DIGIT.get(m.group(2), 0)
        return tens * 10 + ones
    return None


def _extract_invoice_type(text: str | None) -> str | None:
    """Verbatim-grounded invoice type, e.g. '开13个点专票' -> '增值税专用发票(13%)'."""
    if not text:
        return None
    label = None
    if re.search(r"专票|专用发票|增值税专", text):
        label = "增值税专用发票"
    elif re.search(r"普票|普通发票", text):
        label = "增值税普通发票"
    if label is None:
        return None
    rate = re.search(r"(\d{1,2})\s*(?:%|个点|点)", text)
    return f"{label}({rate.group(1)}%)" if rate else label


def _extract_payment_terms(text: str | None) -> str | None:
    """Verbatim-grounded payment term, e.g. '支持月付' -> '月付', '押一付三' as-is."""
    if not text:
        return None
    for pattern in _PAYMENT_TERM_PATTERNS:
        m = re.search(pattern, text)
        if m:
            return m.group(0)
    return None


def _extract_stock_quantity(text: str | None) -> int | None:
    """Verbatim-grounded on-hand unit count, e.g. '有2台整机现货' -> 2, '现货有两台' -> 2."""
    if not text:
        return None
    for pattern in (
        r"(?:现货|库存|备货)[^。,，]{0,8}?([零一两二三四五六七八九十\d]+)\s*台",
        r"([零一两二三四五六七八九十\d]+)\s*台[^。,，]{0,6}?(?:现货|整机|可以出租|能租|可租)",
    ):
        m = re.search(pattern, text)
        if m:
            qty = _cn_number_to_int(m.group(1))
            if qty is not None:
                return qty
    return None


def _extract_ship_date(text: str | None) -> str | None:
    """Verbatim-grounded earliest ship date, e.g. '明天就能发货' -> '明天', '3月5号发货' -> '3月5号'."""
    if not text:
        return None
    for sentence in re.split(r"[。;；\n]", text):
        if not _SHIP_TRIGGER.search(sentence):
            continue
        m = _SHIP_DATE_TOKEN.search(sentence)
        if m:
            return m.group(0)
    return None


def _offer_evidence_corpus(
    ledger: GoalLedger, offer_id: str, supplier_corpus: str
) -> str:
    """Concatenate all verbatim-grounded evidence/values recorded for one offer."""
    texts: list[str] = []
    for goal in ledger.goals.values():
        if goal.offer_id != offer_id:
            continue
        grounded_entries = [
            e for e in goal.evidence_history
            if _evidence_in_transcript(e.evidence, supplier_corpus)
        ]
        for entry in grounded_entries:
            texts.append(entry.evidence)
        if grounded_entries and goal.value is not None:
            texts.append(str(goal.value))
    return "\n".join(dict.fromkeys(texts))


def _evidence_in_transcript(evidence: str, supplier_corpus: str) -> bool:
    clean = (evidence or "").strip()
    if not clean:
        return False
    return clean in supplier_corpus or clean[:16] in supplier_corpus


def _grounded_goal(goal: GoalInstance | None, supplier_corpus: str) -> GoalInstance | None:
    if goal is None or goal.status != GoalStatus.ANSWERED:
        return None
    if not goal.evidence_history:
        return None
    if not any(_evidence_in_transcript(e.evidence, supplier_corpus) for e in goal.evidence_history):
        return None
    return goal


# M5/T5.2: fields the structured OfferQuote columns below already handle verbatim.
# Anything outside this set is a dynamically compiled (cross-industry) field whose
# quotes must still land in evidence_quotes — no field-id hardcoding per industry.
_CANONICAL_FIELD_IDS = frozenset({
    "stock_status",
    "config_capability",
    "delivery_time",
    "delivery_lead_time",
    "extra_fees_and_deposit",
    "after_sales",
    "warranty_terms",
    "rental_price",
    "unit_price_tax_included",
})


def _grounded_dynamic_goals(
    ledger: GoalLedger, offer_id: str, supplier_corpus: str
) -> list[GoalInstance]:
    """Grounded goals on dynamically compiled (non-canonical) fields, in goal order."""
    grounded: list[GoalInstance] = []
    for goal in sorted(ledger.goals.values(), key=lambda g: g.order):
        if goal.offer_id != offer_id or goal.field_id in _CANONICAL_FIELD_IDS:
            continue
        if _grounded_goal(goal, supplier_corpus) is not None:
            grounded.append(goal)
    return grounded


def _dynamic_evidence_quotes(
    dynamic_grounded: list[GoalInstance],
) -> list[str]:
    """Latest verbatim evidence of each grounded dynamic field, deduplicated."""
    quotes = [
        goal.evidence_history[-1].evidence
        for goal in dynamic_grounded
        if goal.evidence_history
    ]
    return list(dict.fromkeys(quotes))


def verify_and_build_call_result(
    ledger: GoalLedger,
    transcript: list[dict[str, Any]],
    *,
    channel: Literal["l1_text", "l2_web_voice", "l3_sip_phone"],
    duration_seconds: float = 0.0,
) -> CallResult:
    """Verify every quote field against verbatim supplier transcript and emit CallResult."""
    supplier_corpus = "\n".join(
        str(t.get("text", "")) for t in transcript if t.get("speaker") == "supplier"
    )
    offers: list[OfferQuote] = []

    if ledger.business_match != "not_matched":
        for offer_id, label in ledger.offer_labels.items():
            if offer_id == "supplier":
                continue
            is_alt = offer_id in ledger.alternative_offer_ids
            stock_g = _grounded_goal(ledger.get_goal(offer_id, "stock_status"), supplier_corpus)
            cfg_g = _grounded_goal(ledger.get_goal(offer_id, "config_capability"), supplier_corpus)
            deliv_g = _grounded_goal(
                ledger.get_goal(offer_id, "delivery_time")
                or ledger.get_goal(offer_id, "delivery_lead_time"),
                supplier_corpus,
            )
            fee_g = _grounded_goal(ledger.get_goal(offer_id, "extra_fees_and_deposit"), supplier_corpus)
            as_g = _grounded_goal(
                ledger.get_goal(offer_id, "after_sales")
                or ledger.get_goal(offer_id, "warranty_terms"),
                supplier_corpus,
            )
            # T1.4: verbatim-grounded structured extraction of invoicing / payment / stock / ship date.
            offer_corpus = _offer_evidence_corpus(ledger, offer_id, supplier_corpus)
            invoice_type = _extract_invoice_type(offer_corpus)
            payment_terms = _extract_payment_terms(offer_corpus)
            stock_quantity = _extract_stock_quantity(offer_corpus)
            earliest_ship_date = _extract_ship_date(offer_corpus)
            dynamic_grounded = _grounded_dynamic_goals(ledger, offer_id, supplier_corpus)

            # Check term-based rental prices (6m, 12m) or single purchase price
            term_goals = [
                g for g in ledger.goals.values()
                if g.offer_id == offer_id and g.field_id == "rental_price"
            ]
            # M9-A: dual-tier flattened rents — 月租/半年租/年租 map onto the SAME
            # term_months=1/6/12 OfferQuote rows the 60/40 compare already consumes,
            # so comparison / feishu / CSV all work with zero downstream changes.
            dual_term_rows = [
                (g, months)
                for field_id, months in (
                    ("monthly_rent", 1),
                    ("half_year_rent", 6),
                    ("annual_rent", 12),
                )
                if (g := ledger.get_goal(offer_id, field_id)) is not None
            ]
            unit_price_g = _grounded_goal(
                ledger.get_goal(offer_id, "unit_price_tax_included"), supplier_corpus
            )

            if term_goals or dual_term_rows:
                priced_rows = [
                    (tg, (
                        int(tg.dimension_key.split("term_months=")[1].split(",")[0])
                        if tg.dimension_key and "term_months=" in tg.dimension_key
                        and tg.dimension_key.split("term_months=")[1].split(",")[0].isdigit()
                        else None
                    ))
                    for tg in sorted(term_goals, key=lambda x: x.dimension_key or "")
                ]
                priced_rows.extend(dual_term_rows)
                for tg, term_months in priced_rows:
                    grounded_tg = _grounded_goal(tg, supplier_corpus)
                    monthly = float(grounded_tg.value) if (grounded_tg and isinstance(grounded_tg.value, (int, float))) else None
                    # Skip empty alternative rows unless they actually have a grounded price or stock
                    if is_alt and monthly is None and stock_g is None:
                        continue
                    total_tax = (monthly * term_months) if (monthly is not None and term_months) else None
                    ev_quotes = []
                    for g_item in (grounded_tg, stock_g, deliv_g, fee_g, as_g):
                        if g_item and g_item.evidence_history:
                            ev_quotes.append(g_item.evidence_history[-1].evidence)
                    offers.append(
                        OfferQuote(
                            offer_id=offer_id,
                            is_alternative=is_alt,
                            subject_label=label,
                            term_months=term_months,
                            actual_configuration=str(cfg_g.value) if cfg_g and cfg_g.value else None,
                            monthly_rent=monthly,
                            total_tax_included=total_tax,
                            refundable_deposit=_extract_deposit(
                                str(fee_g.value) if fee_g else None, offer_id
                            ),
                            tax_included=True if grounded_tg else None,
                            invoice_type=invoice_type,
                            payment_terms=payment_terms,
                            stock_status=str(stock_g.value) if stock_g and stock_g.value else None,
                            stock_quantity=stock_quantity,
                            lead_time_days=_extract_days(str(deliv_g.value) if deliv_g else None),
                            earliest_ship_date=earliest_ship_date,
                            earliest_arrival_date=str(deliv_g.value) if deliv_g and deliv_g.value else None,
                            after_sales=str(as_g.value) if as_g and as_g.value else None,
                            evidence_level=EvidenceLevel.PHONE_VERBAL,
                            evidence_quotes=list(dict.fromkeys(ev_quotes)),
                        )
                    )
            elif unit_price_g is not None or deliv_g is not None:
                total_val = float(unit_price_g.value) if (unit_price_g and isinstance(unit_price_g.value, (int, float))) else None
                ev_quotes = [
                    g.evidence_history[-1].evidence
                    for g in (unit_price_g, deliv_g, as_g)
                    if g and g.evidence_history
                ]
                ev_quotes.extend(_dynamic_evidence_quotes(dynamic_grounded))
                offers.append(
                    OfferQuote(
                        offer_id=offer_id,
                        is_alternative=is_alt,
                        subject_label=label,
                        total_tax_included=total_val,
                        tax_included=True if unit_price_g else None,
                        invoice_type=invoice_type,
                        payment_terms=payment_terms,
                        stock_quantity=stock_quantity,
                        lead_time_days=_extract_days(str(deliv_g.value) if deliv_g else None),
                        earliest_ship_date=earliest_ship_date,
                        after_sales=str(as_g.value) if as_g and as_g.value else None,
                        evidence_level=EvidenceLevel.PHONE_VERBAL,
                        evidence_quotes=list(dict.fromkeys(ev_quotes)),
                    )
                )
            elif dynamic_grounded:
                # M5/T5.2 cross-industry fallback: a dynamically compiled offer has
                # grounded facts but no canonical price/delivery field. Emit the row
                # with its verbatim evidence; total_tax_included stays unset because
                # "6000 元/月" or "399 元/人" is not a comparable total.
                offers.append(
                    OfferQuote(
                        offer_id=offer_id,
                        is_alternative=is_alt,
                        subject_label=label,
                        evidence_level=EvidenceLevel.PHONE_VERBAL,
                        evidence_quotes=_dynamic_evidence_quotes(dynamic_grounded),
                    )
                )

    unresolved = ledger.export_unresolved()
    deferred = [u for u in unresolved if u.status == GoalStatus.DEFERRED]
    hangup = ledger.hangup_reason or HangupReason.NORMAL_COMPLETION

    # M9-B: real-call outcome (D7/D8). Priority: not_matched > callback >
    # (no offers + contact) contact_only > (no offers + wechat) pending_written_quote
    # > completed. Prices present ⇒ completed even if a callback was ALSO promised.
    has_priced_offers = any(
        (o.monthly_rent is not None) or (o.total_tax_included is not None)
        for o in offers
    )
    if ledger.business_match == "not_matched":
        call_outcome = "not_matched"
    elif getattr(ledger, "callback_promised", False) and not has_priced_offers:
        call_outcome = "pending_callback"
    elif not has_priced_offers and (getattr(ledger, "referral", None) or getattr(ledger, "sales_contact", None)):
        call_outcome = "contact_only" if not getattr(ledger, "written_quote_offered", False) else "pending_written_quote"
    elif not has_priced_offers:
        call_outcome = "completed"
    else:
        call_outcome = "completed"

    return CallResult(
        call_outcome=call_outcome,
        call_mode=getattr(ledger, "call_mode", "full"),
        callback_time=getattr(ledger, "callback_time", None),
        sales_contact=getattr(ledger, "sales_contact", None),
        referral=getattr(ledger, "referral", None),
        call_task_id=ledger.call_task_id,
        parent_task_id=ledger.parent_task_id,
        supplier_id=ledger.supplier_id,
        supplier_name=ledger.supplier_name,
        channel=channel,
        business_match=ledger.business_match,
        hangup_reason=hangup,
        duration_seconds=round(duration_seconds, 2),
        turn_count=len([t for t in transcript if t.get("speaker") == "supplier"]),
        offers=offers,
        unresolved_goals=unresolved,
        followup_required=bool(deferred),
        followup_reason="；".join(dict.fromkeys(u.reason for u in deferred if u.reason)) or None,
        contact_person=ledger.contact_person,
        reply_channel=ledger.reply_channel,
        transcript=transcript,
    )
