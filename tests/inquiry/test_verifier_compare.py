"""Deterministic 0-token unit tests for M6/T1.4 verifier + 60/40 compare + M2/T2.2 Feishu writer.

Cross-scenario coverage: workstation rental (T1.4 invoice/payment/stock-qty/ship-date
extraction), equipment purchase (air compressor), grounded-gate negatives,
alternative-offer isolation, deterministic ranking/exports, and the Feishu bitable
publishing layer (schema alignment, verbatim evidence passthrough, follow-up list,
CSV consistency, mocked clients — no real API).
"""
from __future__ import annotations

import io
import json
from pathlib import Path
import unittest
from unittest import mock

from services.inquiry.compare import (
    CALL_RESULT_OPTIONS,
    CALL_CHANNEL_OPTIONS,
    FEISHU_CALL_FIELD_NAMES,
    FEISHU_TASK_FIELD_NAMES,
    INTENT_OPTIONS,
    QUOTE_STAGE_OPTIONS,
    DryRunFeishuClient,
    LarkCliFeishuClient,
    build_call_records,
    build_followup_items,
    build_task_update,
    compare_rental_results,
    export_comparison_csv,
    make_default_client,
    render_comparison_markdown,
)
from services.inquiry.goal_manager import GoalLedger, StateReducer
from services.inquiry.main_agent import publish_call_result, publish_call_results_to_feishu
from services.inquiry.main_agent import auto_report
from services.inquiry.schemas import (
    CallResult,
    CallTaskSpec,
    GoalEvent,
    GoalEventType,
    HangupReason,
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


class WorkstationRentalVerifierTests(unittest.TestCase):
    """阶段 6.6：原 CompressorVerifierTests（跨行业设备采购）改用工作站租赁场景，
    完整抽取语义（含税专票/付款条款/现货数量/发货日/交期/售后）保持覆盖。"""

    def test_rental_scenario_full_extraction(self) -> None:
        ledger = GoalLedger.from_call_task(
            _make_call_task(
                "workstation_rental.json",
                supplier_id="sup_ws",
                supplier_name="深圳某工作站租赁商",
            )
        )
        _apply(
            ledger,
            [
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
                    value=1100,
                    unit="CNY/月",
                    evidence="4070半年租1100一个月含税，开13个点专票，发货前付清，3月5号发货",
                ),
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=4,
                    offer_id="low_4070",
                    field_id="delivery_time",
                    value="3天送到深圳现场并装好",
                    evidence="3天送到深圳现场并装好",
                ),
                GoalEvent(
                    event_type=GoalEventType.FIELD_OBSERVED,
                    turn_id=5,
                    offer_id="low_4070",
                    field_id="after_sales",
                    value="整机质保两年，主机三年",
                    evidence="整机质保两年，主机三年",
                ),
            ],
        )
        transcript = _supplier_transcript(
            "可以，我们做深圳企业实体工作站租赁",
            "4070现在有2台整机现货",
            "4070半年租1100一个月含税，开13个点专票，发货前付清，3月5号发货",
            "3天送到深圳现场并装好",
            "整机质保两年，主机三年",
        )
        result = verify_and_build_call_result(ledger, transcript, channel="l1_text")
        q = next(o for o in result.offers if o.offer_id == "low_4070" and o.term_months == 6)
        self.assertEqual(q.monthly_rent, 1100)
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


def _rental_verified_result(
    supplier_name: str = "优易电脑租赁（深圳）有限公司",
    monthly_6m: int = 800,
    monthly_12m: int = 700,
    with_followup: bool = False,
) -> CallResult:
    ledger = GoalLedger.from_call_task(
        _make_call_task("workstation_rental.json", supplier_name=supplier_name)
    )
    events = _rental_events(monthly_6m=monthly_6m, monthly_12m=monthly_12m)
    if with_followup:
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
        "4070现在有2台整机现货",
        f"4070半年租{monthly_6m}一个月含税，开13个点专票，支持月付",
        f"一年租{monthly_12m}一个月含税",
        "下单后3个工作日到深圳，明天就能发货",
        "押金2000，退租后7天内退",
        "4090调货多久得问库房，下午给你答复" if with_followup else "",
    )
    return verify_and_build_call_result(ledger, transcript, channel="l1_text")


class FeishuWriterTests(unittest.TestCase):
    """M2/T2.2: field alignment with web/lib/feishu-schema.ts (read-only)."""

    def test_call_records_field_names_align_with_web_schema(self) -> None:
        result = _rental_verified_result()
        records = build_call_records(result, compare_rows=compare_rental_results([result]))
        task = build_task_update(result)
        allowed_calls = set(FEISHU_CALL_FIELD_NAMES)
        allowed_tasks = set(FEISHU_TASK_FIELD_NAMES)
        for record in records:
            self.assertTrue(set(record) <= allowed_calls, set(record) - allowed_calls)
        self.assertTrue(set(task) <= allowed_tasks, set(task) - allowed_tasks)

    def test_select_values_within_schema_options(self) -> None:
        result = _rental_verified_result(with_followup=True)
        records = build_call_records(result)
        task = build_task_update(result)
        for record in records:
            self.assertIn(record["结果"], CALL_RESULT_OPTIONS)
            self.assertIn(record["意向"], INTENT_OPTIONS)
            self.assertIn(record["报价阶段"], QUOTE_STAGE_OPTIONS)
            self.assertIn(record["通话方式"], CALL_CHANNEL_OPTIONS)
        self.assertIn(task["通话结果"], CALL_RESULT_OPTIONS)
        self.assertIn(task["意向"], INTENT_OPTIONS)
        self.assertIn(task["报价阶段"], QUOTE_STAGE_OPTIONS)

    def test_evidence_quotes_passthrough_verbatim(self) -> None:
        result = _rental_verified_result()
        records = build_call_records(result)
        price_row = [r for r in records if "（6 个月）" in r["品牌及完整型号"]][0]
        evidence = price_row["口头答复或书面资料"]
        self.assertIn("4070半年租800一个月含税，开13个点专票，支持月付", evidence)
        self.assertIn("4070现在有2台整机现货", evidence)

    def test_t14_structured_fields_mapped_to_feishu_columns(self) -> None:
        result = _rental_verified_result()
        records = build_call_records(result)
        row = records[0]
        self.assertEqual(row["税率"], "13%（专用发票）")
        self.assertIn("月付", row["运费及其他费用"])
        self.assertEqual(row["现货或定制"], "现货 2 台")
        self.assertIn("最早 明天 发货", row["运费及其他费用"])
        self.assertEqual(row["样机到货周期"], "3 天")

    def test_term_rows_keep_their_own_totals(self) -> None:
        result = _rental_verified_result()
        records = build_call_records(result, compare_rows=compare_rental_results([result]))
        totals = {r["品牌及完整型号"]: r.get("合计") for r in records}
        self.assertEqual(totals["低配 · RTX 4070 12GB（6 个月）"], "4800 元（押金 2000 元可退）")
        self.assertEqual(totals["低配 · RTX 4070 12GB（12 个月）"], "8400 元（押金 2000 元可退）")

    def test_followup_required_enters_followup_list(self) -> None:
        result = _rental_verified_result(with_followup=True)
        self.assertTrue(result.followup_required)
        items = build_followup_items(result)
        self.assertEqual(items[0]["offer_id"], "high_4090")
        self.assertEqual(items[0]["field_id"], "delivery_time")
        self.assertIn("需查库房", items[0]["reason"])
        records = build_call_records(result)
        deferred_rows = [r for r in records if "供应商待答" in r]
        self.assertTrue(deferred_rows)
        for row in deferred_rows:
            self.assertIn("delivery_time：需查库房，下午两点回复", row["供应商待答"])
        price_row = [r for r in records if "（6 个月）" in r["品牌及完整型号"]][0]
        self.assertIn("4070半年租800一个月含税", price_row["口头答复或书面资料"])
        task = build_task_update(result)
        self.assertEqual(task["意向"], "待跟进")
        self.assertIn("high_4090·delivery_time", task["下一步动作"])

    def test_empty_offers_yields_skeleton_row(self) -> None:
        ledger = GoalLedger.from_call_task(_make_call_task("workstation_rental.json"))
        _apply(ledger, [])
        result = verify_and_build_call_result(ledger, [], channel="l1_text")
        records = build_call_records(result)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["品牌及完整型号"], "")
        self.assertIn("本通未获取到有效报价", records[0]["通话摘要"])

    def test_rental_scenario_feishu_records(self) -> None:
        # 阶段 6.6：原 purchase 场景飞书记录用例改用工作站租赁场景。
        ledger = GoalLedger.from_call_task(
            _make_call_task(
                "workstation_rental.json",
                supplier_id="sup_ws",
                supplier_name="深圳某工作站租赁商",
            )
        )
        _apply(
            ledger,
            [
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
                    value=1100,
                    unit="CNY/月",
                    evidence="4070半年租1100一个月含税，开13个点专票，发货前付清，3月5号发货",
                ),
            ],
        )
        transcript = _supplier_transcript(
            "可以，我们做深圳企业实体工作站租赁",
            "4070现在有2台整机现货",
            "4070半年租1100一个月含税，开13个点专票，发货前付清，3月5号发货",
        )
        result = verify_and_build_call_result(ledger, transcript, channel="l1_text")
        records = build_call_records(result, quantity_text="2 台")
        self.assertEqual(len(records), 2)
        row = next(r for r in records if "（6 个月）" in r["品牌及完整型号"])
        self.assertIn("低配 · RTX 4070", row["品牌及完整型号"])
        self.assertEqual(row["税率"], "13%（专用发票）")
        self.assertIn("发货前付清", row["运费及其他费用"])
        self.assertEqual(row["现货或定制"], "现货 2 台")
        self.assertIn("3月5号", row["运费及其他费用"])
        self.assertEqual(row["合计"], "6600 元")
        self.assertEqual(row["数量及单位"], "2 台")
        self.assertEqual(row["初步单价范围（币种、是否含税）"], "1100 元/月 × 6 个月含税")

    def test_csv_and_feishu_records_consistency(self) -> None:
        fast = _rental_verified_result(supplier_name="快达租赁", monthly_6m=800, monthly_12m=700)
        cheap = _rental_verified_result(supplier_name="实惠租赁", monthly_6m=760, monthly_12m=660)
        rows = compare_rental_results([fast, cheap])
        csv_text = export_comparison_csv(rows)
        records = build_call_records(fast, compare_rows=[r for r in rows if r.supplier_name == "快达租赁"])
        by_model = {r["品牌及完整型号"]: r for r in records}
        six = by_model["低配 · RTX 4070 12GB（6 个月）"]
        # CSV 行值与飞书记录值一一对应。
        self.assertIn("快达租赁", csv_text)
        self.assertEqual(six["初步单价范围（币种、是否含税）"], "800 元/月 × 6 个月含税")
        self.assertEqual(six["合计"], "4800 元（押金 2000 元可退）")
        self.assertIn("3 天到现场", six["运费及其他费用"])
        twelve = by_model["低配 · RTX 4070 12GB（12 个月）"]
        self.assertEqual(twelve["初步单价范围（币种、是否含税）"], "700 元/月 × 12 个月含税")
        self.assertEqual(twelve["合计"], "8400 元（押金 2000 元可退）")

    def test_datetime_columns_omitted_without_call_time(self) -> None:
        result = _rental_verified_result()
        record = build_call_records(result)[0]
        task = build_task_update(result)
        self.assertNotIn("通话时间", record)
        self.assertNotIn("最近通话时间", task)
        record_timed = build_call_records(result, call_time_ms=1700000000000)[0]
        task_timed = build_task_update(result, call_time_ms=1700000000000)
        self.assertEqual(record_timed["通话时间"], 1700000000000)
        self.assertEqual(task_timed["最近通话时间"], 1700000000000)


class FeishuClientTests(unittest.TestCase):
    def test_dry_run_client_collects_tables_and_serializes(self) -> None:
        client = DryRunFeishuClient()
        client.batch_create_records("calls", [{"公司": "甲"}, {"公司": "甲"}])
        client.batch_create_records("tasks", [{"公司名": "甲"}])
        self.assertEqual(len(client.published["calls"]), 2)
        self.assertEqual(len(client.published["tasks"]), 1)
        payload = json.loads(client.to_json())
        self.assertEqual(payload["mode"], "dry-run")
        self.assertIn("calls", payload["tables"])

    def test_lark_cli_client_builds_batch_create_request(self) -> None:
        commands: list[list[str]] = []

        def fake_runner(cmd, **kwargs):
            commands.append(cmd)

            class R:
                returncode = 0
                stdout = "{}"
                stderr = ""

            return R()

        client = LarkCliFeishuClient(
            cli_path="/fake/lark-cli",
            app_token="app123",
            tasks_table_id="tbl_task",
            calls_table_id="tbl_call",
            runner=fake_runner,
        )
        client.batch_create_records("calls", [{"公司": "甲"}])
        self.assertEqual(len(commands), 1)
        cmd = commands[0]
        self.assertEqual(cmd[0], "/fake/lark-cli")
        self.assertIn("/open-apis/bitable/v1/apps/app123/tables/tbl_call/records/batch_create", cmd)
        data_index = cmd.index("--data") + 1
        payload = json.loads(cmd[data_index])
        self.assertEqual(payload["records"][0]["fields"], {"公司": "甲"})

    def test_lark_cli_client_requires_table_ids(self) -> None:
        with self.assertRaises(ValueError):
            LarkCliFeishuClient(
                app_token="app123",
                tasks_table_id="tbl_task",
                calls_table_id="",
            )

    def test_lark_cli_client_backs_off_on_rate_limit(self) -> None:
        attempts: list[list[str]] = []

        def flaky_runner(cmd, **kwargs):
            attempts.append(cmd)

            class R:
                returncode = 0 if len(attempts) >= 2 else 1
                stdout = "{}" if len(attempts) >= 2 else ""
                stderr = "" if len(attempts) >= 2 else "TooManyRequests: rate limited"

            return R()

        client = LarkCliFeishuClient(
            app_token="app", tasks_table_id="t1", calls_table_id="t2", runner=flaky_runner
        )
        # 军团韧性：429 必须 ≥60s 退避，且只重试一次。
        self.assertGreaterEqual(client.RATE_LIMIT_WAIT_SECONDS, 60)
        with mock.patch("services.inquiry.compare.feishu_writer.time.sleep") as slept:
            client.batch_create_records("calls", [{"公司": "甲"}])
        self.assertEqual(len(attempts), 2)
        slept.assert_called_once_with(client.RATE_LIMIT_WAIT_SECONDS)

    def test_default_client_selection_by_env(self) -> None:
        self.assertIsInstance(make_default_client(env={}), DryRunFeishuClient)
        partial = make_default_client(env={"LARK_CALLS_TABLE_ID": "t1"})
        self.assertIsInstance(partial, DryRunFeishuClient)
        full = make_default_client(
            env={"LARK_CALLS_TABLE_ID": "t1", "LARK_TASKS_TABLE_ID": "t2"}
        )
        self.assertIsInstance(full, LarkCliFeishuClient)


class AutoReportPipelineTests(unittest.TestCase):
    def test_publish_call_result_uses_mock_client_end_to_end(self) -> None:
        result = _rental_verified_result(with_followup=True)
        client = DryRunFeishuClient()
        outcome = publish_call_result(
            result,
            client=client,
            supplier_phone="0755-25518069",
            call_time_ms=1700000000000,
        )
        self.assertEqual(outcome.mode, "dry-run")
        self.assertEqual(outcome.tasks_written, 1)
        self.assertTrue(outcome.calls_written >= 2)
        self.assertEqual(len(client.published["calls"]), outcome.calls_written)
        self.assertEqual(len(client.published["tasks"]), 1)
        self.assertTrue(outcome.followup_items)
        payload = json.loads(outcome.to_json())
        self.assertEqual(payload["mode"], "dry-run")
        self.assertIn("calls", payload["records"]["tables"])
        # 电话号码透传 phone 列；原话溯源在通话记录里。
        self.assertEqual(client.published["calls"][0]["拨打号码"], "0755-25518069")
        any_evidence = any("口头答复或书面资料" in r for r in client.published["calls"])
        self.assertTrue(any_evidence)

    def test_publish_not_matched_call_still_writes_one_skeleton_row(self) -> None:
        ledger = GoalLedger.from_call_task(_make_call_task("workstation_rental.json"))
        _apply(
            ledger,
            [GoalEvent(
                event_type=GoalEventType.NOT_MATCHED,
                turn_id=1,
                evidence="我们只做整机销售，不做租赁业务",
            )],
        )
        transcript = _supplier_transcript("我们只做整机销售，不做租赁业务")
        result = verify_and_build_call_result(ledger, transcript, channel="l1_text")
        client = DryRunFeishuClient()
        outcome = publish_call_result(result, client=client)
        self.assertEqual(outcome.calls_written, 1)
        self.assertEqual(client.published["calls"][0]["结果"], "明确拒绝")
        self.assertEqual(client.published["tasks"][0]["意向"], "无意向")

    def test_demo_cli_dry_run_end_to_end(self) -> None:
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            exit_code = auto_report.main(["--demo", "--dry-run", "--pretty"])
        self.assertEqual(exit_code, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["mode"], "dry-run")
        self.assertTrue(payload["calls_written"] >= 2)
        self.assertEqual(payload["tasks_written"], 1)
        self.assertTrue(payload["records"]["tables"]["calls"])


def _spec_for_publish(category: str | None = None) -> InquiryTaskSpec:
    raw = json.loads((PROFILES_DIR / "workstation_rental.json").read_text("utf-8"))
    spec = InquiryTaskSpec.model_validate(raw)
    if category is not None:
        spec.constraints["category"] = category
    return spec


class PublishMultiCallResultsTests(unittest.TestCase):
    """M4/T4.1: one-shot Feishu publishing for a whole live session."""

    def test_publish_two_call_results_with_injected_client(self) -> None:
        spec = _spec_for_publish()
        result_a = _rental_verified_result(
            supplier_name="优易电脑租赁（深圳）有限公司"
        )
        result_b = _rental_verified_result(
            supplier_name="快达 workstation 设备租赁有限公司",
            monthly_6m=850,
            monthly_12m=760,
        )
        rows = compare_rental_results([result_a, result_b])
        client = DryRunFeishuClient()
        outcome = publish_call_results_to_feishu(
            spec,
            [result_a, result_b],
            rows,
            client=client,
            env={},
            call_time_ms=1700000000000,
            supplier_phones={"sup_001": "0755-25518069"},
        )
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["tasks_written"], 2)
        self.assertEqual(outcome["calls_written"], len(client.published["calls"]))
        self.assertTrue(outcome["calls_written"] >= 2)
        self.assertEqual(len(client.published["tasks"]), 2)
        # 供应商各自一行任务表，共享同一份比价行配对。
        company_names = {row["公司名"] for row in client.published["tasks"]}
        self.assertEqual(
            company_names,
            {"优易电脑租赁（深圳）有限公司", "快达 workstation 设备租赁有限公司"},
        )
        self.assertEqual(client.published["calls"][0]["拨打号码"], "0755-25518069")

    def test_publish_without_credentials_degrades_gracefully(self) -> None:
        spec = _spec_for_publish()
        result = _rental_verified_result()
        outcome = publish_call_results_to_feishu(spec, [result], None, env={})
        self.assertFalse(outcome["ok"])
        self.assertIn("未配置飞书凭证", outcome["message"] or "")
        self.assertIn("LARK_CALLS_TABLE_ID", outcome["message"])
        self.assertEqual(outcome["mode"], "dry-run")
        self.assertIsNone(outcome["wiki_url"])
        self.assertEqual(outcome["tasks_written"], 1)
        self.assertTrue(outcome["calls_written"] >= 2)
        self.assertTrue(outcome["records"]["tables"]["calls"])

    def test_publish_client_failure_is_captured_not_raised(self) -> None:
        class ExplodingClient:
            def batch_create_records(self, table, records):
                raise RuntimeError("lark-cli exit 1: app_scope_not_applied")

            def find_existing_rows(self, table, field_values, return_fields):
                return []  # 幂等查询成功但写入失败 → message 必须是写入错误

        spec = _spec_for_publish()
        result = _rental_verified_result()
        outcome = publish_call_results_to_feishu(
            spec, [result], None, client=ExplodingClient()
        )
        self.assertFalse(outcome["ok"])
        self.assertIn("飞书写入失败", outcome["message"])
        self.assertIn("app_scope_not_applied", outcome["message"])

    def test_publish_wiki_url_and_spec_category_passthrough(self) -> None:
        spec = _spec_for_publish(category="研发计算设备")
        result = _rental_verified_result()
        outcome = publish_call_results_to_feishu(
            spec,
            [result],
            None,
            client=DryRunFeishuClient(),
            env={"LARK_CALLS_TABLE_ID": "tblCalls", "LARK_TASKS_TABLE_ID": "tblTasks"},
        )
        self.assertTrue(outcome["ok"])
        self.assertIn("RyDcb6yP6amvKEs4T7qcoq1enbh", outcome["wiki_url"])
        self.assertIn("table=tblCalls", outcome["wiki_url"])
        records = outcome["records"]["tables"]["calls"]
        for record in records:
            self.assertEqual(record["品类"], "研发计算设备")


if __name__ == "__main__":
    unittest.main()
