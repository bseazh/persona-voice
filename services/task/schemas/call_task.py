"""Single-call delegation specification from Agent A to Agent B (M0)."""
from __future__ import annotations

from services.conversation.rules import WRAPUP_MARGIN_S  # noqa: E402

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .buyer_facts import BuyerFacts
from .prompt_config import PromptConfig
from .field_spec import FieldSpec
from .inquiry_task import InquiryTaskSpec, SubjectSpec


class SupplierRef(BaseModel):
    supplier_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    phone: str = Field(..., min_length=1)
    extension: str | None = Field(default=None, description="可选总机分机号，如 8001#")
    source_url: str | None = None
    notes: str | None = None


class CallGuardrails(BaseModel):
    allow_order_commitment: bool = False
    allow_payment_commitment: bool = False
    allow_budget_disclosure: bool = False
    allow_alternative_offers: bool = True
    confirm_critical_numbers: bool = True
    max_duration_seconds: int = Field(default=600, ge=60)
    closing_buffer_seconds: int = Field(default=WRAPUP_MARGIN_S, ge=10)


class CallTaskSpec(BaseModel):
    """Strictly isolated single-call spec; extra internal fields are forbidden."""

    model_config = ConfigDict(extra="forbid")

    call_task_id: str = Field(..., min_length=1)
    parent_task_id: str = Field(..., min_length=1)
    task_revision: int = Field(default=1, ge=1)
    buyer_identity: str = Field(..., min_length=1)
    objective: str = Field(..., min_length=1)
    supplier: SupplierRef
    subjects: list[SubjectSpec] = Field(..., min_length=1)
    constraints: dict[str, Any] = Field(default_factory=dict)
    target_fields: list[FieldSpec] = Field(..., min_length=1)
    guardrails: CallGuardrails = Field(default_factory=CallGuardrails)
    # M9-B: buyer facts card (honest answers when asked back) + grouping mode.
    buyer_facts: BuyerFacts | None = None
    ask_mode: str = "per_offer"
    prompt_config: PromptConfig | None = None
    # M9-G: "quick_screen" = 30 秒初筛 + 导流微信 (only core fields asked in-call).
    call_mode: Literal["full", "quick_screen"] = "full"
    # W1 Day 4：拨号路由嵌入的 STT 领域热词，worker 侧
    # extract_hotwords_from_call_task_spec 消费（显式键优先于 subjects 回落）；
    # None = 不透传。from_inquiry_task 不填（None），由路由按需嵌入。
    hotwords: list[str] | None = None

    @classmethod
    def from_inquiry_task(
        cls,
        inquiry: InquiryTaskSpec,
        supplier: SupplierRef,
        call_task_id: str,
    ) -> "CallTaskSpec":
        """Compile a CallTaskSpec while physically stripping internal budget & scoring."""
        return cls(
            call_task_id=call_task_id,
            parent_task_id=inquiry.task_id,
            task_revision=inquiry.task_revision,
            buyer_identity=inquiry.buyer_identity,
            objective=inquiry.objective,
            supplier=supplier,
            subjects=list(inquiry.subjects),
            constraints=dict(inquiry.constraints),
            target_fields=list(inquiry.target_fields),
            buyer_facts=inquiry.buyer_facts,
            ask_mode=inquiry.ask_mode,
            prompt_config=inquiry.prompt_config,
            call_mode=inquiry.call_mode,
            guardrails=CallGuardrails(
                allow_alternative_offers=(inquiry.alternative_policy == "record_separately"),
                max_duration_seconds=inquiry.execution_limits.max_call_seconds,
                closing_buffer_seconds=inquiry.execution_limits.closing_buffer_seconds,
            ),
        )
