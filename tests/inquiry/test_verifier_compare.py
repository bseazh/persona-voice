"""Deterministic 0-token unit tests for M6/T1.4 grounded verifier + 60/40 compare.

Cross-scenario coverage: workstation rental (T1.4 invoice/payment/stock-qty/ship-date
extraction) and equipment purchase (air compressor), plus grounded-gate negatives,
alternative-offer isolation, and deterministic ranking/exports.
"""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from services.inquiry.compare import (
    compare_rental_results,
    export_comparison_csv,
    render_comparison_markdown,
)
from services.inquiry.goal_manager import GoalLedger, StateReducer
from services.inquiry.schemas import (
    CallTaskSpec,
    GoalEvent,
    GoalEventType,
    InquiryTaskSpec,
    SupplierRef,
)
from services.inquiry.verifier import verify_and_build_call_result

PROFILES_DIR = Path(__file__).resolve().parents[2] / "services/inquiry/profiles"


def _make_call_task(
    profile_filename: str,
    supplier_id: str = "sup_001",
    supplier_name: str = "优易电脑租赁（深圳）有限公司",
) -> CallTaskSpec:
    raw = json.loads((PROFILES_DIR / profile_filename).read_text(encoding="utf-8"))
    inquiry = InquiryTaskSpec.model_validate(raw)
    supplier = SupplierRef(
        supplier_id=supplier_id, name=supplier_name, phone="0755-25518069"
    )
    return CallTaskSpec.from_inquiry_task(inquiry, supplier, call_task_id="call_vc_001")


def _supplier_transcript(*lines: str) -> list[dict]:
    return [{"speaker": "supplier", "text": line} for line in lines]


def _apply(ledger: GoalLedger, events: list[GoalEvent]) -> None:
    StateReducer.apply_batch(ledger, events)


def _rental_events(monthly_6m: int = 800, monthly_12m: int = 700) -> list[GoalEvent]:
    """Full workstation-rental dialogue for low_4070 with T1.4 detail fields inline."""
    return [
        GoalEvent(
            event_type=GoalEventType.FIELD_OBSERVED,
            turn_id=1,
            offer_id="supplier",
            field_id="rental_available",
            value=True,
            evidence="可以，我们做深圳企业实体工作站租赁",
        ),
        GoalEvent(
            event_type=GoalEventType.FIELD_OBSERVED,
            turn_id=2,
            offer_id="low_4070",
            field_id="stock_status",
            value="2台整机现货",
            evidence="4070现在有2台整机现货",
        ),
        GoalEvent(
            event_type=GoalEventType.FIELD_OBSERVED,
            turn_id=3,
            offer_id="low_4070",
            field_id="rental_price",
            dimension_key="term_months=6",
            value=monthly_6m,
            unit="CNY/月",
            evidence=f"4070半年租{monthly_6m}一个月含税，开13个点专票，支持月付",
        ),
        GoalEvent(
            event_type=GoalEventType.FIELD_OBSERVED,
            turn_id=4,
            offer_id="low_4070",
            field_id="rental_price",
            dimension_key="term_months=12",
            value=monthly_12m,
            unit="CNY/月",
            evidence=f"一年租{monthly_12m}一个月含税",
        ),
        GoalEvent(
            event_type=GoalEventType.FIELD_OBSERVED,
            turn_id=5,
            offer_id="low_4070",
            field_id="delivery_time",
            value="3个工作日到深圳",
            evidence="下单后3个工作日到深圳，明天就能发货",
        ),
        GoalEvent(
            event_type=GoalEventType.FIELD_OBSERVED,
            turn_id=6,
            offer_id="low_4070",
            field_id="extra_fees_and_deposit",
            value="押金2000",
            evidence="押金2000，退租后7天内退",
        ),
    ]


class RentalVerifierGroundedExtractionTests(unittest.TestCase):
    def test_t14_fields_extracted_from_verbatim_evidence(self) -> None:
        ledger = GoalLedger.from_call_task(_make_call_task("workstation_rental.json"))
        _apply(ledger, _rental_events())
        transcript = _supplier_transcript(
            "可以，我们做深圳企业实体工作站租赁",
            "4070现在有2台整机现货",
            "4070半年租800一个月含税，开13个点专票，支持月付",
            "一年租700一个月含税",
            "下单后3个工作日到深圳，明天就能发货",
            "押金2000，退租后7天内退",
        )
        result = verify_and_build_call_result(ledger, transcript, channel="l1_text")

        self.assertEqual(result.business_match, "matched")
        # low_4070 rows only; high_4090 keeps its zero-evidence placeholder rows.
        result.offers = [q for q in result.offers if q.offer_id == "low_4070"]
        self.assertEqual(len(result.offers), 2)
        by_term = {q.term_months: q for q in result.offers}

        q6 = by_term[6]
        self.assertEqual(q6.offer_id, "low_4070")
        self.assertEqual(q6.monthly_rent, 800)
        self.assertEqual(q6.total_tax_included, 4800)
        # T1.4 structured fields grounded in the supplier's verbatim words.
        self.assertEqual(q6.stock_status, "2台整机现货")
        self.assertEqual(q6.stock_quantity, 2)
        self.assertEqual(q6.invoice_type, "增值税专用发票(13%)")
        self.assertEqual(q6.payment_terms, "月付")
        self.assertEqual(q6.earliest_ship_date, "明天")
        self.assertEqual(q6.lead_time_days, 3)
        self.assertEqual(q6.refundable_deposit, 2000)
        self.assertIn("4070半年租800一个月含税，开13个点专票，支持月付", q6.evidence_quotes)

        q12 = by_term[12]
        self.assertEqual(q12.monthly_rent, 700)
        self.assertEqual(q12.total_tax_included, 8400)
        # Offer-level terms propagate to every term row of the same offer.
        self.assertEqual(q12.invoice_type, "增值税专用发票(13%)")
        self.assertEqual(q12.payment_terms, "月付")
        self.assertEqual(q12.stock_quantity, 2)
        self.assertEqual(q12.earliest_ship_date, "明天")

    def test_ungrounded_evidence_drops_only_its_own_fields(self) -> None:
        ledger = GoalLedger.from_call_task(_make_call_task("workstation_rental.json"))
        events = _rental_events()
        # Stock claim with an evidence line that never appears in the transcript.
        events[1] = GoalEvent(
            event_type=GoalEventType.FIELD_OBSERVED,
            turn_id=2,
            offer_id="low_4070",
            field_id="stock_status",
            value="5台整机现货",
            evidence="4070现在有5台整机现货",
        )
        _apply(ledger, events)
        transcript = _supplier_transcript(
            "可以，我们做深圳企业实体工作站租赁",
            "4070没货，要调，",
            "4070半年租800一个月含税，开13个点专票，支持月付",
            "一年租700一个月含税",
            "下单后3个工作日到深圳，明天就能发货",
            "押金2000，退租后7天内退",
        )
        result = verify_and_build_call_result(ledger, transcript, channel="l1_text")
        low_rows = [q for q in result.offers if q.offer_id == "low_4070"]
        self.assertEqual(len(low_rows), 2)
        for q in low_rows:
            self.assertIsNone(q.stock_status)
            self.assertIsNone(q.stock_quantity)
            # Price terms stay grounded and therefore survive.
            self.assertEqual(q.invoice_type, "增值税专用发票(13%)")
            self.assertEqual(q.payment_terms, "月付")

    def test_empty_transcript_yields_no_grounded_fields(self) -> None:
        ledger = GoalLedger.from_call_task(_make_call_task("workstation_rental.json"))
        _apply(ledger, _rental_events())
        result = verify_and_build_call_result(ledger, [], channel="l1_text")
        # Placeholder rows survive (existing behaviour) but nothing may look grounded.
        self.assertTrue(result.offers)
        for q in result.offers:
            self.assertIsNone(q.monthly_rent)
            self.assertIsNone(q.total_tax_included)
            self.assertIsNone(q.stock_quantity)
            self.assertIsNone(q.invoice_type)
            self.assertIsNone(q.payment_terms)
            self.assertIsNone(q.earliest_ship_date)
            self.assertEqual(q.evidence_quotes, [])
        self.assertTrue(result.unresolved_goals)

    def test_deferred_followup_is_carried_into_call_result(self) -> None:
        ledger = GoalLedger.from_call_task(_make_call_task("workstation_rental.json"))
        events = _rental_events()
        events.append(
            GoalEvent(
                event_type=GoalEventType.FIELD_DEFERRED,
                turn_id=7,
                offer_id="high_4090",
                field_id="delivery_time",
                missing_detail="需查库房，下午两点回复",
                evidence="4090调货多久得问库房，下午给你答复",
            )
        )
        _apply(ledger, events)
        transcript = _supplier_transcript(
            "可以，我们做深圳企业实体工作站租赁",
            "4090调货多久得问库房，下午给你答复",
        )
        result = verify_and_build_call_result(ledger, transcript, channel="l1_text")
        self.assertTrue(result.followup_required)
        self.assertIn("需查库房", result.followup_reason or "")

    def test_alternative_offer_stays_isolated_with_own_terms(self) -> None:
        ledger = GoalLedger.from_call_task(_make_call_task("workstation_rental.json"))
        _apply(
            ledger,
            _rental_events()
            + [
                GoalEvent(
                    event_type=GoalEventType.OFFER_ADDED,
                    turn_id=7,
                    offer_id="alt_1",
                    alt_label="RTX 5080 整机",
                    evidence="5080有现货，一年租1500一个月，含13个点专票",
                ),
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=8,
                    offer_id="alt_1",
                    field_id="rental_price",
                    dimension_key="term_months=12",
                    value=1500,
                    unit="CNY/月",
                    evidence="5080一年租1500一个月，含13个点专票",
                ),
            ],
        )
        transcript = _supplier_transcript(
            "可以，我们做深圳企业实体工作站租赁",
            "4070现在有2台整机现货",
            "4070半年租800一个月含税，开13个点专票，支持月付",
            "一年租700一个月含税",
            "下单后3个工作日到深圳，明天就能发货",
            "押金2000，退租后7天内退",
            "5080有现货，一年租1500一个月，含13个点专票",
            "5080一年租1500一个月，含13个点专票",
        )
        result = verify_and_build_call_result(ledger, transcript, channel="l1_text")
        alt_rows = [q for q in result.offers if q.offer_id == "alt_1"]
        self.assertEqual(len(alt_rows), 1)
        alt = alt_rows[0]
        self.assertTrue(alt.is_alternative)
        self.assertEqual(alt.monthly_rent, 1500)
        self.assertEqual(alt.term_months, 12)
        self.assertEqual(alt.invoice_type, "增值税专用发票(13%)")
        # The alternative never pollutes primary subjects.
        primary = [q for q in result.offers if q.offer_id == "low_4070"]
        self.assertEqual(len(primary), 2)


class CompressorVerifierTests(unittest.TestCase):
    def test_purchase_scenario_full_extraction(self) -> None:
        ledger = GoalLedger.from_call_task(
            _make_call_task(
                "equipment_purchase.json",
                supplier_id="sup_comp",
                supplier_name="东莞某空压机厂",
            )
        )
        _apply(
            ledger,
            [
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=1,
                    offer_id="supplier",
                    field_id="supply_available",
                    value=True,
                    evidence="37千瓦的空压机我们厂家直供",
                ),
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=2,
                    offer_id="compressor_37kw",
                    field_id="unit_price_tax_included",
                    value=58000,
                    unit="CNY",
                    evidence="含13%专票一台58000，现货有两台，发货前付清，3月5号发货",
                ),
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=3,
                    offer_id="compressor_37kw",
                    field_id="delivery_lead_time",
                    value="3天送到东莞现场并装好",
                    evidence="3天送到东莞现场并装好",
                ),
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=4,
                    offer_id="compressor_37kw",
                    field_id="warranty_terms",
                    value="整机质保两年，主机三年",
                    evidence="整机质保两年，主机三年",
                ),
            ],
        )
        transcript = _supplier_transcript(
            "37千瓦的空压机我们厂家直供",
            "含13%专票一台58000，现货有两台，发货前付清，3月5号发货",
            "3天送到东莞现场并装好",
            "整机质保两年，主机三年",
        )
        result = verify_and_build_call_result(ledger, transcript, channel="l1_text")
        self.assertEqual(len(result.offers), 1)
        q = result.offers[0]
        self.assertEqual(q.offer_id, "compressor_37kw")
        self.assertEqual(q.total_tax_included, 58000)
        self.assertTrue(q.tax_included)
        self.assertEqual(q.invoice_type, "增值税专用发票(13%)")
        self.assertEqual(q.payment_terms, "发货前付清")
        self.assertEqual(q.stock_quantity, 2)
        self.assertEqual(q.earliest_ship_date, "3月5号")
        self.assertEqual(q.lead_time_days, 3)
        self.assertEqual(q.after_sales, "整机质保两年，主机三年")


class RentalCompareTests(unittest.TestCase):
    def _verified_result(
        self,
        supplier_id: str,
        supplier_name: str,
        monthly_6m: int,
        monthly_12m: int,
        lead_days: int,
        stock_line: str,
        lead_line: str,
    ):
        ledger = GoalLedger.from_call_task(
            _make_call_task("workstation_rental.json", supplier_id, supplier_name)
        )
        events = _rental_events(monthly_6m=monthly_6m, monthly_12m=monthly_12m)
        events[4] = GoalEvent(
            event_type=GoalEventType.FIELD_OBSERVED,
            turn_id=5,
            offer_id="low_4070",
            field_id="delivery_time",
            value=f"{lead_days}个工作日到深圳",
            evidence=lead_line,
        )
        events[1] = GoalEvent(
            event_type=GoalEventType.FIELD_OBSERVED,
            turn_id=2,
            offer_id="low_4070",
            field_id="stock_status",
            value="整机现货",
            evidence=stock_line,
        )
        _apply(ledger, events)
        transcript = _supplier_transcript(
            "可以，我们做深圳企业实体工作站租赁",
            stock_line,
            f"4070半年租{monthly_6m}一个月含税，开13个点专票，支持月付",
            f"一年租{monthly_12m}一个月含税",
            lead_line,
            "押金2000，退租后7天内退",
        )
        return verify_and_build_call_result(ledger, transcript, channel="l1_text")

    def test_exact_60_40_ranking_prefers_cheaper_but_slower_quote_correctly(self) -> None:
        fast = self._verified_result(
            supplier_id="sup_fast",
            supplier_name="快达租赁",
            monthly_6m=800,
            monthly_12m=700,
            lead_days=3,
            stock_line="4070现在有整机现货",
            lead_line="下单后3个工作日到深圳，明天就能发货",
        )
        cheap = self._verified_result(
            supplier_id="sup_cheap",
            supplier_name="实惠租赁",
            monthly_6m=760,
            monthly_12m=660,
            lead_days=7,
            stock_line="4070现在有整机现货",
            lead_line="下单后7个工作日到深圳，明天就能发货",
        )
        rows = compare_rental_results([fast, cheap])
        six_month_rows = [
            r for r in rows
            if r.term_months == 6 and not r.is_alternative and r.status_label == "可比"
        ]
        self.assertEqual(len(six_month_rows), 2)
        scores = {r.supplier_name: r.score for r in six_month_rows}
        # min_cost=4560, min_days=3: fast 57.0+40.0=97.0 vs cheap 60.0+20.0=80.0.
        self.assertEqual(scores["快达租赁"], 97.0)
        self.assertEqual(scores["实惠租赁"], 80.0)
        self.assertEqual(six_month_rows[0].supplier_name, "快达租赁")
        self.assertEqual(six_month_rows[0].status_label, "可比")

        twelve_month_rows = [
            r for r in rows if r.term_months == 12 and r.status_label == "可比"
        ]
        self.assertEqual(len(twelve_month_rows), 2)
        scores_12 = {r.supplier_name: r.score for r in twelve_month_rows}
        # min_cost=7920 (660×12), min_days=3: fast 56.6+40.0=96.6 vs cheap 60.0+20.0=80.0.
        self.assertEqual(scores_12["快达租赁"], 96.6)
        self.assertEqual(scores_12["实惠租赁"], 80.0)

        # With only one supplier, its 12-month quote becomes the sole usable quote.
        single_rows = [
            r for r in compare_rental_results([fast])
            if r.term_months == 12 and r.status_label == "唯一可用报价"
        ]
        self.assertEqual(len(single_rows), 1)
        self.assertIsNone(single_rows[0].score)

    def test_alternative_and_unconfirmed_quotes_are_excluded_from_ranking(self) -> None:
        ledger = GoalLedger.from_call_task(_make_call_task("workstation_rental.json"))
        _apply(
            ledger,
            _rental_events()
            + [
                GoalEvent(
                    event_type=GoalEventType.OFFER_ADDED,
                    turn_id=7,
                    offer_id="alt_1",
                    alt_label="RTX 5080 整机",
                    evidence="5080有现货，一年租1500一个月",
                ),
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=8,
                    offer_id="alt_1",
                    field_id="rental_price",
                    dimension_key="term_months=12",
                    value=1500,
                    unit="CNY/月",
                    evidence="5080有现货，一年租1500一个月",
                ),
            ],
        )
        transcript = _supplier_transcript(
            "可以，我们做深圳企业实体工作站租赁",
            "4070现在有2台整机现货",
            "4070半年租800一个月含税，开13个点专票，支持月付",
            "一年租700一个月含税",
            "下单后3个工作日到深圳，明天就能发货",
            "押金2000，退租后7天内退",
            "5080有现货，一年租1500一个月",
        )
        result = verify_and_build_call_result(ledger, transcript, channel="l1_text")
        rows = compare_rental_results([result])
        alt_rows = [r for r in rows if r.is_alternative]
        self.assertEqual(len(alt_rows), 1)
        self.assertEqual(alt_rows[0].status_label, "替代单列")
        self.assertIsNone(alt_rows[0].score)

    def test_exports_render_everything_for_excel_and_review(self) -> None:
        fast = self._verified_result(
            supplier_id="sup_fast",
            supplier_name="快达租赁",
            monthly_6m=800,
            monthly_12m=700,
            lead_days=3,
            stock_line="4070现在有整机现货",
            lead_line="下单后3个工作日到深圳，明天就能发货",
        )
        cheap = self._verified_result(
            supplier_id="sup_cheap",
            supplier_name="实惠租赁",
            monthly_6m=760,
            monthly_12m=660,
            lead_days=7,
            stock_line="4070现在有整机现货",
            lead_line="下单后7个工作日到深圳，明天就能发货",
        )
        rows = compare_rental_results([fast, cheap])
        csv_text = export_comparison_csv(rows)
        self.assertTrue(csv_text.startswith("﻿"))
        self.assertIn("推荐值", csv_text)
        self.assertIn("快达租赁", csv_text)
        self.assertIn("实惠租赁", csv_text)
        markdown = render_comparison_markdown(rows)
        self.assertIn("| 供应商 |", markdown)
        self.assertIn("快达租赁", markdown)
        self.assertIn("97.0", markdown)
        self.assertIn("80.0", markdown)

    def test_not_matched_result_is_ignored_by_compare(self) -> None:
        ledger = GoalLedger.from_call_task(_make_call_task("workstation_rental.json"))
        _apply(
            ledger,
            [
                GoalEvent(
                    event_type=GoalEventType.NOT_MATCHED,
                    turn_id=1,
                    evidence="我们只做整机销售，不做租赁业务",
                )
            ],
        )
        transcript = _supplier_transcript("我们只做整机销售，不做租赁业务")
        result = verify_and_build_call_result(ledger, transcript, channel="l1_text")
        self.assertEqual(result.business_match, "not_matched")
        self.assertEqual(result.offers, [])
        self.assertEqual(compare_rental_results([result]), [])


if __name__ == "__main__":
    unittest.main()
