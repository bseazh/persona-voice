"""Global inquiry task specification owned by Agent A (M0)."""
from __future__ import annotations

from services.conversation.rules import WRAPUP_MARGIN_S  # noqa: E402

from typing import Any, Literal

from pydantic import BaseModel, Field

from .buyer_facts import BuyerFacts
from .prompt_config import PromptConfig
from .enums import TransactionType
from .field_spec import FieldSpec


class SubjectSpec(BaseModel):
    id: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    requirements: dict[str, Any] = Field(default_factory=dict)
    reference_models: list[str] = Field(default_factory=list)


class ExecutionLimits(BaseModel):
    max_suppliers: int = Field(default=14, ge=1)
    max_attempts_per_supplier: int = Field(default=1, ge=1)
    max_call_seconds: int = Field(default=600, ge=60)
    closing_buffer_seconds: int = Field(default=WRAPUP_MARGIN_S, ge=10)
    approval_required: bool = True


class InquiryTaskSpec(BaseModel):
    schema_version: str = "2.0"
    task_id: str = Field(..., min_length=1)
    task_revision: int = Field(default=1, ge=1)
    profile_id: str = Field(..., min_length=1)
    objective: str = Field(..., min_length=1)
    transaction_type: TransactionType
    buyer_identity: str = "深圳市觅拓机器人科技有限公司的智能询价助手"
    subjects: list[SubjectSpec] = Field(..., min_length=1)
    constraints: dict[str, Any] = Field(default_factory=dict)
    target_fields: list[FieldSpec] = Field(..., min_length=1)
    alternative_policy: Literal["ignore", "record_separately"] = "record_separately"
    # M9-B: buyer facts card + question grouping mode.
    buyer_facts: BuyerFacts | None = None
    ask_mode: Literal["per_offer", "topic_grouped"] = "per_offer"
    # M10: declarative talk-track / question config (None → legacy behaviour).
    prompt_config: PromptConfig | None = None
    # M9-G: "quick_screen" = 30 秒初筛 + 导流微信 light outbound mode.
    call_mode: Literal["full", "quick_screen"] = "full"
    execution_limits: ExecutionLimits = Field(default_factory=ExecutionLimits)
    # Internal-only fields: MUST NEVER be forwarded to CallTaskSpec / Agent B.
    internal_scoring: dict[str, float] = Field(
        default_factory=lambda: {"price_weight": 60.0, "delivery_weight": 40.0}
    )
    internal_budget: dict[str, Any] | None = None
