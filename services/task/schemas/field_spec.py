"""Dynamic target field specification (M0)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .enums import FieldPriority, FieldScope


class FieldSpec(BaseModel):
    id: str = Field(..., min_length=1, description="Unique field identifier")
    label: str = Field(..., min_length=1, description="Human-readable Chinese label")
    scope: FieldScope
    priority: FieldPriority = FieldPriority.REQUIRED
    value_type: Literal["string", "number", "boolean", "duration", "currency", "list"] = "string"
    unit: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    dimensions: dict[str, list[Any]] = Field(default_factory=dict)
    completion_hint: str = Field(default="")
    question_hint: str = Field(default="")
    evidence_required: bool = True
    order: int = Field(default=100)
    # M9-B: optional topic grouping for ask_mode="topic_grouped" (e.g. qualify/stock/rent/delivery/after_sales).
    topic_group: str | None = None
