"""Deterministic 60/40 workstation rental comparison engine & CSV/Markdown exporter (M6)."""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from dataclasses import dataclass

from services.inquiry.schemas import CallResult, OfferQuote


@dataclass
class RankedQuoteRow:
    group_key: str
    offer_id: str
    subject_label: str
    term_months: int | None
    supplier_id: str
    supplier_name: str
    is_alternative: bool
    stock_status: str
    monthly_rent: float | None
    total_cost: float | None
    refundable_deposit: float | None
    lead_time_days: int | None
    score: float | None
    status_label: str
    reason: str
    evidence_quotes: list[str]


def _is_comparable(quote: OfferQuote) -> tuple[bool, str]:
    if quote.is_alternative:
        return False, "替代型号单列，不混入主档位排名"
    if quote.stock_status in (None, "out_of_stock"):
        return False, "无现货或库存未确认"
    if quote.total_tax_included is None or quote.total_tax_included <= 0:
        return False, "含税总成本待确认"
    if quote.lead_time_days is None or quote.lead_time_days < 0:
        return False, "深圳到场天数待确认"
    return True, "合格可比"


def compare_rental_results(
    results: list[CallResult],
    *,
    price_weight: float = 60.0,
    delivery_weight: float = 40.0,
) -> list[RankedQuoteRow]:
    """Group by (offer_id, term_months), compute exact 60/40 recommendation score."""
    groups: dict[tuple[str, int | None], list[tuple[CallResult, OfferQuote]]] = defaultdict(list)
    for res in results:
        if res.business_match == "not_matched":
            continue
        for q in res.offers:
            groups[(q.offer_id, q.term_months)].append((res, q))

    all_rows: list[RankedQuoteRow] = []
    for (offer_id, term_months), entries in sorted(
        groups.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0)
    ):
        group_key = f"{offer_id} × {term_months}个月" if term_months else offer_id
        qualified: list[tuple[CallResult, OfferQuote, float]] = []
        unqualified: list[tuple[CallResult, OfferQuote, str]] = []

        for res, q in entries:
            # M9-B D9: pending suppliers stay listed but never price-ranked.
            if getattr(res, "call_outcome", "completed") == "pending_callback":
                unqualified.append((res, q, "待回电（已约定回电时间），暂不打分"))
                continue
            if getattr(res, "call_outcome", "completed") == "pending_written_quote":
                unqualified.append((res, q, "待书面报价，暂不打分"))
                continue
            ok, why = _is_comparable(q)
            if ok:
                total_cost = float(q.total_tax_included or 0.0) + float(q.mandatory_extra_fees or 0.0)
                qualified.append((res, q, total_cost))
            else:
                unqualified.append((res, q, why))

        if len(qualified) == 1:
            res, q, total_cost = qualified[0]
            all_rows.append(
                RankedQuoteRow(
                    group_key=group_key,
                    offer_id=offer_id,
                    subject_label=q.subject_label,
                    term_months=term_months,
                    supplier_id=res.supplier_id,
                    supplier_name=res.supplier_name,
                    is_alternative=q.is_alternative,
                    stock_status=q.stock_status or "待确认",
                    monthly_rent=q.monthly_rent,
                    total_cost=total_cost,
                    refundable_deposit=q.refundable_deposit,
                    lead_time_days=q.lead_time_days,
                    score=None,
                    status_label="唯一可用报价",
                    reason="同组仅此一家满足配置、库存、含税总成本与到场时间条件，暂不打相对分",
                    evidence_quotes=q.evidence_quotes,
                )
            )
        elif len(qualified) >= 2:
            min_cost = min(tc for _, _, tc in qualified)
            min_days = min(q.lead_time_days for _, q, _ in qualified if q.lead_time_days is not None)
            scored_rows: list[RankedQuoteRow] = []
            for res, q, total_cost in qualified:
                days = q.lead_time_days or 0
                price_score = price_weight * (min_cost / total_cost)
                delivery_score = delivery_weight * ((min_days + 1) / (days + 1))
                total_score = round(price_score + delivery_score, 1)
                scored_rows.append(
                    RankedQuoteRow(
                        group_key=group_key,
                        offer_id=offer_id,
                        subject_label=q.subject_label,
                        term_months=term_months,
                        supplier_id=res.supplier_id,
                        supplier_name=res.supplier_name,
                        is_alternative=q.is_alternative,
                        stock_status=q.stock_status or "待确认",
                        monthly_rent=q.monthly_rent,
                        total_cost=total_cost,
                        refundable_deposit=q.refundable_deposit,
                        lead_time_days=days,
                        score=total_score,
                        status_label="可比",
                        reason=f"价格分 {price_score:.1f} + 到货分 {delivery_score:.1f}",
                        evidence_quotes=q.evidence_quotes,
                    )
                )
            scored_rows.sort(
                key=lambda r: (
                    -(r.score or 0.0),
                    0 if r.stock_status == "in_stock" else 1,
                    r.total_cost or 1e9,
                )
            )
            all_rows.extend(scored_rows)

        for res, q, why in unqualified:
            total_cost = (
                float(q.total_tax_included) + float(q.mandatory_extra_fees or 0.0)
                if q.total_tax_included is not None
                else None
            )
            all_rows.append(
                RankedQuoteRow(
                    group_key=group_key,
                    offer_id=offer_id,
                    subject_label=q.subject_label,
                    term_months=term_months,
                    supplier_id=res.supplier_id,
                    supplier_name=res.supplier_name,
                    is_alternative=q.is_alternative,
                    stock_status=q.stock_status or "待确认",
                    monthly_rent=q.monthly_rent,
                    total_cost=total_cost,
                    refundable_deposit=q.refundable_deposit,
                    lead_time_days=q.lead_time_days,
                    score=None,
                    status_label="替代单列" if q.is_alternative else "待确认/不可比",
                    reason=why,
                    evidence_quotes=q.evidence_quotes,
                )
            )

    return all_rows


def render_comparison_markdown(rows: list[RankedQuoteRow]) -> str:
    if not rows:
        return "暂无可展示报价。"
    grouped: dict[str, list[RankedQuoteRow]] = defaultdict(list)
    for row in rows:
        grouped[row.group_key].append(row)

    sections: list[str] = []
    for gkey, items in grouped.items():
        sections.append(f"### {gkey}")
        sections.append("| 供应商 | 状态 | 现货 | 月租(元) | 含税总成本(元) | 可退押金(元) | 到深圳(天) | 推荐值 | 说明 |")
        sections.append("|---|---|---|---|---|---|---|---|---|")
        for r in items:
            sections.append(
                "| {sup} | {st} | {stock} | {m} | {tot} | {dep} | {d} | {sc} | {rsn} |".format(
                    sup=r.supplier_name,
                    st=r.status_label,
                    stock=r.stock_status,
                    m=f"{r.monthly_rent:.0f}" if r.monthly_rent is not None else "待确认",
                    tot=f"{r.total_cost:.0f}" if r.total_cost is not None else "待确认",
                    dep=f"{r.refundable_deposit:.0f}" if r.refundable_deposit is not None else "待确认",
                    d=str(r.lead_time_days) if r.lead_time_days is not None else "待确认",
                    sc=f"{r.score:.1f}" if r.score is not None else "—",
                    rsn=r.reason,
                )
            )
        sections.append("")
    return "\n".join(sections).strip()


def export_comparison_csv(rows: list[RankedQuoteRow]) -> str:
    """Return UTF-8-BOM CSV string ready to open directly in Excel."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "分组",
        "供应商",
        "状态",
        "现货状态",
        "月租(元)",
        "含税总成本(元)",
        "可退押金(元)",
        "到深圳现场(自然日)",
        "推荐值(满分100)",
        "理由",
        "原话证据",
    ])
    for r in rows:
        writer.writerow([
            r.group_key,
            r.supplier_name,
            r.status_label,
            r.stock_status,
            f"{r.monthly_rent:.0f}" if r.monthly_rent is not None else "待确认",
            f"{r.total_cost:.0f}" if r.total_cost is not None else "待确认",
            f"{r.refundable_deposit:.0f}" if r.refundable_deposit is not None else "待确认",
            str(r.lead_time_days) if r.lead_time_days is not None else "待确认",
            f"{r.score:.1f}" if r.score is not None else "",
            r.reason,
            " / ".join(r.evidence_quotes[:2]),
        ])
    return "\ufeff" + buf.getvalue()
