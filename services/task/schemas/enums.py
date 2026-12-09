"""Core enums for the Universal Inquiry Agent (M0)."""
from __future__ import annotations

from enum import StrEnum


class TransactionType(StrEnum):
    RENTAL = "rental"
    PURCHASE = "purchase"
    SERVICE = "service"
    CUSTOM_MANUFACTURING = "custom_manufacturing"


class FieldScope(StrEnum):
    SUPPLIER = "supplier"
    OFFER = "offer"
    OFFER_TERM = "offer_term"


class FieldPriority(StrEnum):
    REQUIRED = "required"
    PREFERRED = "preferred"


class GoalStatus(StrEnum):
    """MVP 6-state goal lifecycle."""

    PENDING = "pending"
    PARTIAL = "partial"
    ANSWERED = "answered"
    DEFERRED = "deferred"
    NOT_APPLICABLE = "not_applicable"
    DECLINED = "declined"


class GoalEventType(StrEnum):
    """Finite semantic events emitted by the background extractor."""

    FIELD_OBSERVED = "FIELD_OBSERVED"
    FIELD_PARTIAL = "FIELD_PARTIAL"
    FIELD_DEFERRED = "FIELD_DEFERRED"
    OFFER_ADDED = "OFFER_ADDED"
    NOT_MATCHED = "NOT_MATCHED"
    CALL_REJECTED = "CALL_REJECTED"
    # M7: in-call dynamically spawned follow-up goal (e.g. hidden fee / new
    # constraint surfaced by the supplier mid-call); see GoalInstance.is_dynamic.
    SUB_GOAL_SPAWNED = "SUB_GOAL_SPAWNED"
    # M9-B: real-call contingencies → CallResult.call_outcome (no goals created).
    CALLBACK_PROMISED = "CALLBACK_PROMISED"
    CONTACT_PROVIDED = "CONTACT_PROVIDED"
    # M9-D: supplier impatience / already-answered → skip current focus goals.
    IMPATIENCE_SIGNAL = "IMPATIENCE_SIGNAL"


class CallPhase(StrEnum):
    ESTABLISH = "establish"
    QUALIFY = "qualify"
    EXPLORE = "explore"
    CONFIRM = "confirm"
    CLOSE = "close"


class HangupReason(StrEnum):
    NORMAL_COMPLETION = "normal_completion"
    SUPPLIER_NOT_MATCHED = "supplier_not_matched"
    SUPPLIER_REJECTED = "supplier_rejected"
    WRONG_NUMBER = "wrong_number"
    TIME_LIMIT_REACHED = "time_limit_reached"
    NO_ANSWER = "no_answer"
    VOICEMAIL = "voicemail"
    USER_STOPPED = "user_stopped"
    TECHNICAL_ERROR = "technical_error"


class EvidenceLevel(StrEnum):
    WEB_REFERENCE = "web_reference"
    PHONE_VERBAL = "phone_verbal"
    WRITTEN_QUOTE = "written_quote"
