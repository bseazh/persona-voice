"""Semantic goal event and ledger instance schemas (M0)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from .enums import FieldPriority, FieldScope, GoalEventType, GoalStatus


class GoalEvent(BaseModel):
    """Finite semantic event emitted by background extractor; evidence is mandatory."""

    event_type: GoalEventType
    turn_id: int = Field(..., ge=0)
    speaker: Literal["supplier", "agent"] = "supplier"
    offer_id: str = Field(default="supplier", min_length=1)
    field_id: str | None = None
    dimension_key: str | None = None
    value: Any = None
    unit: str | None = None
    missing_detail: str | None = None
    alt_label: str | None = None
    is_wrong_number: bool = False
    # M7: populated only when event_type == SUB_GOAL_SPAWNED.
    spawn_label: str | None = None
    spawn_question_hint: str | None = None
    evidence: str = Field(..., min_length=1, max_length=120)

    @field_validator("evidence")
    @classmethod
    def evidence_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("evidence must contain a non-empty verbatim quote")
        return stripped


class EvidenceEntry(BaseModel):
    turn_id: int
    value: Any = None
    unit: str | None = None
    status: GoalStatus
    evidence: str
    missing_detail: str | None = None


class GoalInstance(BaseModel):
    key: str
    offer_id: str
    field_id: str
    label: str
    scope: FieldScope
    priority: FieldPriority
    order: int = 100
    depends_on: list[str] = Field(default_factory=list)
    # M9-B: topic group copied from FieldSpec for ask_mode="topic_grouped" selection.
    topic_group: str | None = None
    dimension_key: str | None = None
    completion_hint: str = ""
    question_hint: str = ""
    is_alternative: bool = False
    # M7: True when this goal was spawned mid-call from an unplanned hidden
    # fee / constraint (SUB_GOAL_SPAWNED) rather than planned by Agent A.
    is_dynamic: bool = False
    status: GoalStatus = GoalStatus.PENDING
    value: Any = None
    unit: str | None = None
    missing_detail: str | None = None
    evidence_history: list[EvidenceEntry] = Field(default_factory=list)
    ask_count: int = 0
