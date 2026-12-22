"""Goal ledger with multi-Offer isolation and dynamic alternative slots (M1)."""
from __future__ import annotations

from services.conversation.rules import WRAPUP_MARGIN_S  # noqa: E402

import time
from itertools import product
from typing import Iterable, Literal

from pydantic import BaseModel, Field

from services.task.schemas import (
    CallTaskSpec,
    EvidenceEntry,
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

# M7: hard cap on in-call dynamically spawned sub-goals per offer_id. The 4th
# SUB_GOAL_SPAWNED under the same offer is rejected so a chatty supplier listing
# fee after fee can never diverge the goal set unboundedly.
MAX_DYNAMIC_GOALS_PER_OFFER = 3

# M9-G quick_screen mode: hard stop so a cold call never drags past the 30s
# target (+ grace), and the marker left on goals skipped by the mode.
QUICK_SCREEN_MAX_SECONDS = 45.0
QUICK_SCREEN_SKIP_NOTE = "初筛模式不问，留给微信跟进"
# 45s 预算装不下全局 40s 收尾缓冲（否则只剩 1-2 轮提问就被 time_limit 强制收尾，
# 微信导流必丢）；初筛自带小结，收尾缓冲单独收窄。
QUICK_SCREEN_CLOSING_BUFFER_SECONDS = 12.0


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
    closing_buffer_seconds: int = WRAPUP_MARGIN_S
    max_partial_asks: int = 2
    # M9-B: question grouping mode + real-call outcome bookkeeping.
    ask_mode: str = "per_offer"
    # M9-G: "quick_screen" → only core fields asked in-call, early close-out.
    call_mode: str = "full"
    quick_screen_started: float | None = Field(default=None, exclude=True, repr=False)
    callback_promised: bool = False
    contact_provided: bool = False
    written_quote_offered: bool = False
    callback_time: str | None = None
    sales_contact: str | None = None
    referral: str | None = None

    # Ordered mapping of offer_id -> human label
    # 上下文收敛（K4）：账本已经听到第几句（extract_and_reduce 更新）——
    # render_call_situation 据此报「账本记到第 N 句」，不再给「还没聊到」清单。
    last_event_turn: int = 0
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
                    topic_group=field.topic_group,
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
                        topic_group=field.topic_group,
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

        call_mode = getattr(call_task, "call_mode", "full")
        return cls(
            call_task_id=call_task.call_task_id,
            parent_task_id=call_task.parent_task_id,
            supplier_id=call_task.supplier.supplier_id,
            supplier_name=call_task.supplier.name,
            allow_alternative_offers=call_task.guardrails.allow_alternative_offers,
            closing_buffer_seconds=(
                QUICK_SCREEN_CLOSING_BUFFER_SECONDS
                if call_mode == "quick_screen"
                else call_task.guardrails.closing_buffer_seconds
            ),
            ask_mode=call_task.ask_mode,
            call_mode=call_mode,
            quick_screen_started=(
                time.monotonic() if call_mode == "quick_screen" else None
            ),
            offer_labels=offer_labels,
            field_specs=field_specs,
            goals=goals,
        )

    def apply_quick_screen(self, core_field_ids: set[str]) -> set[str]:
        """M9-G: defer every goal outside the quick-screen core set.

        Returns the skipped field ids. Skipped goals are DEFERRED (resolved for
        the selector / export), carrying ``QUICK_SCREEN_SKIP_NOTE`` so reports
        read "skipped by mode" rather than "supplier refused".
        """
        skipped: set[str] = set()
        for goal in self.goals.values():
            if goal.field_id in core_field_ids:
                continue
            if goal.status in RESOLVED_STATUSES:
                continue
            goal.status = GoalStatus.DEFERRED
            goal.missing_detail = QUICK_SCREEN_SKIP_NOTE
            skipped.add(goal.field_id)
        return skipped

    def quick_screen_budget_exceeded(self) -> bool:
        started = self.quick_screen_started
        return (
            self.call_mode == "quick_screen"
            and started is not None
            and time.monotonic() - started >= QUICK_SCREEN_MAX_SECONDS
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

    def add_dynamic_goal(
        self,
        offer_id: str,
        field_id: str,
        label: str,
        question_hint: str,
        evidence: str,
        *,
        turn_id: int = 0,
        dimension_key: str | None = None,
    ) -> GoalInstance | None:
        """Spawn an in-call dynamic follow-up goal (M7 ``SUB_GOAL_SPAWNED``).

        - ``is_dynamic=True`` and ``priority=REQUIRED`` so Tier 2/3 ask it next;
        - ``scope=OFFER`` so it never masquerades as a Tier 1 supplier qualifier;
        - ``order=0`` so it sorts ahead of planned goals wherever order decides;
        - the supplier's verbatim trigger quote is stored as the first evidence entry;
        - cap: at most ``MAX_DYNAMIC_GOALS_PER_OFFER`` dynamic goals per offer_id —
          the 4th spawn is rejected (returns None, existing ledger untouched);
        - dedup: an existing goal with the same key (static or dynamic) is never
          overwritten (returns None).

        Returns the created GoalInstance, or None when rejected/ignored.
        """
        clean_offer = (offer_id or "").strip() or "supplier"
        clean_field = (field_id or "").strip()
        clean_label = (label or "").strip()
        clean_hint = (question_hint or "").strip()
        clean_evidence = (evidence or "").strip()
        if not clean_field or not clean_label or not clean_evidence:
            return None
        key = make_goal_key(clean_offer, clean_field, dimension_key)
        if key in self.goals:
            return None
        dynamic_count = sum(
            1 for g in self.goals.values()
            if g.is_dynamic and g.offer_id == clean_offer
        )
        if dynamic_count >= MAX_DYNAMIC_GOALS_PER_OFFER:
            return None
        goal = GoalInstance(
            key=key,
            offer_id=clean_offer,
            field_id=clean_field,
            label=clean_label,
            scope=FieldScope.OFFER,
            priority=FieldPriority.REQUIRED,
            order=0,
            dimension_key=dimension_key,
            question_hint=clean_hint,
            is_dynamic=True,
            status=GoalStatus.PENDING,
            evidence_history=[
                EvidenceEntry(
                    turn_id=turn_id,
                    value=None,
                    status=GoalStatus.PENDING,
                    evidence=clean_evidence,
                )
            ],
        )
        self.goals[key] = goal
        return goal

    def dynamic_goals_for_offer(self, offer_id: str) -> list[GoalInstance]:
        """All dynamic sub-goals currently tracked under one offer_id (M7 UI highlight)."""
        return sorted(
            (g for g in self.goals.values() if g.is_dynamic and g.offer_id == offer_id),
            key=lambda g: (g.order, g.key),
        )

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
