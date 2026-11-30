"""Goal ledger with multi-Offer isolation and dynamic alternative slots (M1)."""
from __future__ import annotations

from itertools import product
from typing import Iterable, Literal

from pydantic import BaseModel, Field

from services.inquiry.schemas import (
    CallTaskSpec,
    FieldPriority,
    FieldScope,
    FieldSpec,
    GoalInstance,
    GoalStatus,
    HangupReason,
    UnresolvedGoal,
)

RESOLVED_STATUSES = frozenset({
    GoalStatus.ANSWERED,
    GoalStatus.DEFERRED,
    GoalStatus.NOT_APPLICABLE,
    GoalStatus.DECLINED,
})

# Core field IDs instantiated when a supplier proposes an unplanned alternative offer.
ALTERNATIVE_CORE_FIELDS = frozenset({
    "stock_status",
    "rental_price",
    "unit_price_tax_included",
    "delivery_time",
    "delivery_lead_time",
})


def make_goal_key(offer_id: str, field_id: str, dimension_key: str | None = None) -> str:
    if dimension_key:
        return f"{offer_id}:{field_id}:{dimension_key}"
    return f"{offer_id}:{field_id}"


def _expand_dimensions(field: FieldSpec) -> list[str]:
    if not field.dimensions:
        return []
    keys = list(field.dimensions.keys())
    value_lists = [field.dimensions[k] for k in keys]
    result: list[str] = []
    for combo in product(*value_lists):
        parts = [f"{k}={v}" for k, v in zip(keys, combo)]
        result.append(",".join(parts))
    return result


class GoalLedger(BaseModel):
    """Deterministic in-memory ledger for a single call session."""

    call_task_id: str
    parent_task_id: str
    supplier_id: str
    supplier_name: str
    allow_alternative_offers: bool = True
    closing_buffer_seconds: int = 40
    max_partial_asks: int = 2

    # Ordered mapping of offer_id -> human label
    offer_labels: dict[str, str] = Field(default_factory=dict)
    alternative_offer_ids: list[str] = Field(default_factory=list)
    field_specs: dict[str, FieldSpec] = Field(default_factory=dict)
    goals: dict[str, GoalInstance] = Field(default_factory=dict)

    # Call-level deterministic state
    business_match: Literal["matched", "not_matched", "unknown"] = "unknown"
    rejected: bool = False
    hangup_reason: HangupReason | None = None
    active_offer_id: str | None = None
    summary_confirmed: bool = False
    contact_person: str | None = None
    reply_channel: str | None = None

    @classmethod
    def from_call_task(cls, call_task: CallTaskSpec) -> "GoalLedger":
        offer_labels = {"supplier": call_task.supplier.name}
        for subj in call_task.subjects:
            offer_labels[subj.id] = subj.label

        field_specs = {f.id: f for f in call_task.target_fields}
        goals: dict[str, GoalInstance] = {}

        sorted_fields = sorted(call_task.target_fields, key=lambda f: (f.order, f.id))
        for field in sorted_fields:
            if field.scope == FieldScope.SUPPLIER:
                key = make_goal_key("supplier", field.id)
                goals[key] = GoalInstance(
                    key=key,
                    offer_id="supplier",
                    field_id=field.id,
                    label=field.label,
                    scope=field.scope,
                    priority=field.priority,
                    order=field.order,
                    depends_on=list(field.depends_on),
                    completion_hint=field.completion_hint,
                    question_hint=field.question_hint,
                )
            elif field.scope == FieldScope.OFFER:
                for subj in call_task.subjects:
                    key = make_goal_key(subj.id, field.id)
                    goals[key] = GoalInstance(
                        key=key,
                        offer_id=subj.id,
                        field_id=field.id,
                        label=field.label,
                        scope=field.scope,
                        priority=field.priority,
                        order=field.order,
                        depends_on=list(field.depends_on),
                        completion_hint=field.completion_hint,
                        question_hint=field.question_hint,
                    )
            elif field.scope == FieldScope.OFFER_TERM:
                dims = _expand_dimensions(field) or ["default"]
                for subj in call_task.subjects:
                    for dim_key in dims:
                        key = make_goal_key(subj.id, field.id, dim_key)
                        goals[key] = GoalInstance(
                            key=key,
                            offer_id=subj.id,
                            field_id=field.id,
                            label=f"{field.label}({dim_key})",
                            scope=field.scope,
                            priority=field.priority,
                            order=field.order,
                            depends_on=list(field.depends_on),
                            dimension_key=dim_key,
                            completion_hint=field.completion_hint,
                            question_hint=field.question_hint,
                        )

        return cls(
            call_task_id=call_task.call_task_id,
            parent_task_id=call_task.parent_task_id,
            supplier_id=call_task.supplier.supplier_id,
            supplier_name=call_task.supplier.name,
            allow_alternative_offers=call_task.guardrails.allow_alternative_offers,
            closing_buffer_seconds=call_task.guardrails.closing_buffer_seconds,
            offer_labels=offer_labels,
            field_specs=field_specs,
            goals=goals,
        )

    def add_alternative_offer(self, alt_label: str, offer_id: str | None = None) -> str | None:
        """Create an isolated slot for an unplanned alternative offer without polluting primary subjects."""
        if not self.allow_alternative_offers:
            return None
        clean_label = alt_label.strip()
        if not clean_label:
            return None

        if offer_id and offer_id in self.offer_labels:
            return offer_id

        new_id = offer_id or f"alt_{len(self.alternative_offer_ids) + 1}"
        self.offer_labels[new_id] = clean_label
        if new_id not in self.alternative_offer_ids:
            self.alternative_offer_ids.append(new_id)

        sorted_fields = sorted(self.field_specs.values(), key=lambda f: (f.order, f.id))
        core_fields = [
            f for f in sorted_fields
            if f.scope in (FieldScope.OFFER, FieldScope.OFFER_TERM)
            and f.id in ALTERNATIVE_CORE_FIELDS
        ]
        # Fallback for unseen cross-scenario profiles: pick first 2 required offer fields.
        if not core_fields:
            core_fields = [
                f for f in sorted_fields
                if f.scope in (FieldScope.OFFER, FieldScope.OFFER_TERM)
                and f.priority == FieldPriority.REQUIRED
            ][:2]

        for field in core_fields:
            if field.scope == FieldScope.OFFER_TERM:
                dims = _expand_dimensions(field) or ["default"]
                for dim_key in dims:
                    key = make_goal_key(new_id, field.id, dim_key)
                    self.goals[key] = GoalInstance(
                        key=key,
                        offer_id=new_id,
                        field_id=field.id,
                        label=f"{field.label}({dim_key})",
                        scope=field.scope,
                        priority=FieldPriority.PREFERRED,
                        order=field.order,
                        depends_on=list(field.depends_on),
                        dimension_key=dim_key,
                        completion_hint=field.completion_hint,
                        question_hint=field.question_hint,
                        is_alternative=True,
                    )
            else:
                key = make_goal_key(new_id, field.id)
                self.goals[key] = GoalInstance(
                    key=key,
                    offer_id=new_id,
                    field_id=field.id,
                    label=field.label,
                    scope=field.scope,
                    priority=FieldPriority.PREFERRED,
                    order=field.order,
                    depends_on=list(field.depends_on),
                    completion_hint=field.completion_hint,
                    question_hint=field.question_hint,
                    is_alternative=True,
                )
        return new_id

    def get_goal(
        self, offer_id: str, field_id: str, dimension_key: str | None = None
    ) -> GoalInstance | None:
        key = make_goal_key(offer_id, field_id, dimension_key)
        if key in self.goals:
            return self.goals[key]
        # Allow supplier-scoped fields to be addressed regardless of offer_id.
        supplier_key = make_goal_key("supplier", field_id, dimension_key)
        return self.goals.get(supplier_key)

    def mark_asked(self, key: str) -> bool:
        """Increment ask_count; auto-degrade PARTIAL to DEFERRED after max_partial_asks."""
        goal = self.goals.get(key)
        if not goal:
            return False
        goal.ask_count += 1
        if goal.status == GoalStatus.PARTIAL and goal.ask_count >= self.max_partial_asks:
            goal.status = GoalStatus.DEFERRED
            goal.missing_detail = goal.missing_detail or "多次追问仍未完整，转入待确认"
            return True
        return False

    def unresolved_goals(
        self,
        *,
        scope: FieldScope | None = None,
        priority: FieldPriority | None = None,
        include_alternatives: bool = False,
    ) -> list[GoalInstance]:
        items: list[GoalInstance] = []
        for g in self.goals.values():
            if g.status in RESOLVED_STATUSES:
                continue
            if not include_alternatives and g.is_alternative:
                continue
            if scope is not None and g.scope != scope:
                continue
            if priority is not None and g.priority != priority:
                continue
            items.append(g)
        return sorted(items, key=lambda g: (g.order, g.offer_id, g.key))

    def goals_for_offer(
        self,
        offer_id: str,
        *,
        statuses: Iterable[GoalStatus] | None = None,
        priority: FieldPriority | None = None,
    ) -> list[GoalInstance]:
        allowed = set(statuses) if statuses is not None else None
        items = [
            g for g in self.goals.values()
            if g.offer_id == offer_id
            and (allowed is None or g.status in allowed)
            and (priority is None or g.priority == priority)
        ]
        return sorted(items, key=lambda g: (g.order, g.key))

    def next_unresolved(
        self,
        *,
        priority: FieldPriority,
        include_alternatives: bool = False,
    ) -> GoalInstance | None:
        candidates = self.unresolved_goals(
            priority=priority, include_alternatives=include_alternatives
        )
        return candidates[0] if candidates else None

    def export_unresolved(self) -> list[UnresolvedGoal]:
        result: list[UnresolvedGoal] = []
        for g in self.goals.values():
            if g.status in (
                GoalStatus.PENDING,
                GoalStatus.PARTIAL,
                GoalStatus.DEFERRED,
                GoalStatus.DECLINED,
            ):
                result.append(
                    UnresolvedGoal(
                        offer_id=g.offer_id,
                        field_id=g.field_id,
                        dimension_key=g.dimension_key,
                        status=g.status,
                        reason=g.missing_detail or "",
                    )
                )
        return result

    def progress_counts(self) -> tuple[int, int]:
        """Return (answered_or_deferred_count, applicable_primary_total)."""
        primary = [
            g for g in self.goals.values()
            if not g.is_alternative and g.status != GoalStatus.NOT_APPLICABLE
        ]
        done = sum(
            1 for g in primary
            if g.status in (GoalStatus.ANSWERED, GoalStatus.DEFERRED, GoalStatus.DECLINED)
        )
        return done, len(primary)
