"""Structured call result and offer quote schemas (M0)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .enums import EvidenceLevel, GoalStatus, HangupReason


class OfferQuote(BaseModel):
    offer_id: str
    is_alternative: bool = False
    subject_label: str
    term_months: int | None = None
    actual_configuration: str | None = None
    config_diff: str | None = None
    monthly_rent: float | None = None
    total_tax_included: float | None = None
    mandatory_extra_fees: float = 0.0
    refundable_deposit: float | None = None
    tax_included: bool | None = None
    invoice_type: str | None = None
    payment_terms: str | None = None
    stock_status: str | None = None
    stock_quantity: int | None = None
    lead_time_days: int | None = None
    earliest_ship_date: str | None = None
    earliest_arrival_date: str | None = None
    arrival_basis: str | None = None
    after_sales: str | None = None
    evidence_level: EvidenceLevel = EvidenceLevel.PHONE_VERBAL
    evidence_quotes: list[str] = Field(default_factory=list)


class UnresolvedGoal(BaseModel):
    offer_id: str
    field_id: str
    dimension_key: str | None = None
    status: GoalStatus
    reason: str = ""


class CallResult(BaseModel):
    call_task_id: str
    parent_task_id: str
    supplier_id: str
    supplier_name: str
    channel: Literal["l1_text", "l2_web_voice", "l3_sip_phone"]
    business_match: Literal["matched", "not_matched", "unknown"]
    hangup_reason: HangupReason
    duration_seconds: float = 0.0
    turn_count: int = 0
    offers: list[OfferQuote] = Field(default_factory=list)
    unresolved_goals: list[UnresolvedGoal] = Field(default_factory=list)
    followup_required: bool = False
    followup_reason: str | None = None
    contact_person: str | None = None
    reply_channel: str | None = None
    transcript: list[dict[str, Any]] = Field(default_factory=list)
    cost_ledger: dict[str, float] = Field(default_factory=dict)
    # M9-B: real-call outcome status (D8).
    call_outcome: Literal[
        "completed",
        "pending_callback",
        "pending_written_quote",
        "not_matched",
        "contact_only",
    ] = "completed"
    callback_time: str | None = None
    sales_contact: str | None = None
    referral: str | None = None
    # M9-G: outbound mode that produced this result. quick-screen calls skip
    # non-core fields on purpose, so "missing" there is by design, not a failure.
    call_mode: Literal["full", "quick_screen"] = "full"
