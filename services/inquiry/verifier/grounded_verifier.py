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

            # Check term-based rental prices (6m, 12m) or single purchase price
            term_goals = [
                g for g in ledger.goals.values()
                if g.offer_id == offer_id and g.field_id == "rental_price"
            ]
            unit_price_g = _grounded_goal(
                ledger.get_goal(offer_id, "unit_price_tax_included"), supplier_corpus
            )

            if term_goals:
                for tg in sorted(term_goals, key=lambda x: x.dimension_key or ""):
                    grounded_tg = _grounded_goal(tg, supplier_corpus)
                    term_months = None
                    if tg.dimension_key and "term_months=" in tg.dimension_key:
                        try:
                            term_months = int(tg.dimension_key.split("term_months=")[1].split(",")[0])
                        except ValueError:
                            term_months = None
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
                            stock_status=str(stock_g.value) if stock_g and stock_g.value else None,
                            lead_time_days=_extract_days(str(deliv_g.value) if deliv_g else None),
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
                offers.append(
                    OfferQuote(
                        offer_id=offer_id,
                        is_alternative=is_alt,
                        subject_label=label,
                        total_tax_included=total_val,
                        tax_included=True if unit_price_g else None,
                        lead_time_days=_extract_days(str(deliv_g.value) if deliv_g else None),
                        after_sales=str(as_g.value) if as_g and as_g.value else None,
                        evidence_level=EvidenceLevel.PHONE_VERBAL,
                        evidence_quotes=list(dict.fromkeys(ev_quotes)),
                    )
                )

    unresolved = ledger.export_unresolved()
    deferred = [u for u in unresolved if u.status == GoalStatus.DEFERRED]
    hangup = ledger.hangup_reason or HangupReason.NORMAL_COMPLETION

    return CallResult(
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
