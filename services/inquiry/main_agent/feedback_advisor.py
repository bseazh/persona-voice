"""Cross-call market feedback advisor for Agent A (M7 · T7.2).

After one or more supplier calls complete, Agent A inspects the completed
``CallResult`` objects (and any mid-call dynamically spawned ``is_dynamic``
goal records) to surface actionable market intelligence:

1. Unplanned alternative models/offers proposed by suppliers (e.g. RTX 5080)
   -> ``action_type="add_subject"``
2. Mid-call dynamically spawned hidden fees or extra terms (``is_dynamic=True``
   records, unexpected unresolved fields, or mandatory extra fees)
   -> ``action_type="add_field"``
3. Widespread stockouts or rigid constraint friction (e.g. no spot stock when
   ``stock_policy="required"`` or suppliers refusing 6-month rental terms)
   -> ``action_type="relax_constraint"``

When the user accepts one or more suggestions, ``apply_feedback_suggestions``
produces a new ``InquiryTaskSpec`` with ``task_revision + 1`` that compiles
cleanly via ``compile_call_tasks`` for all remaining suppliers.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Iterable, Literal, Sequence

from pydantic import BaseModel, Field

from services.inquiry.main_agent.compiler import compile_call_tasks
from services.inquiry.schemas import (
    CallResult,
    CallTaskSpec,
    FieldPriority,
    FieldScope,
    FieldSpec,
    GoalInstance,
    InquiryTaskSpec,
    SubjectSpec,
    SupplierRef,
)

ActionType = Literal["add_subject", "add_field", "relax_constraint"]


class FeedbackSuggestion(BaseModel):
    """Structured cross-call feedback card shown to the user after supplier calls."""

    id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)
    action_type: ActionType
    payload: dict[str, Any] = Field(default_factory=dict)


_STOCKOUT_KEYWORDS: tuple[str, ...] = (
    "缺货",
    "无现货",
    "没现货",
    "没有现货",
    "断货",
    "停产",
    "无货",
    "没货",
    "暂无现货",
    "无库存",
    "需要调货",
    "需调货",
    "需要订货",
    "需订货",
)

_SHORT_TERM_REFUSAL_KEYWORDS: tuple[str, ...] = (
    "半年不做",
    "不做半年",
    "不支持半年",
    "半年租不了",
    "只租一年",
    "一年起租",
    "至少租一年",
    "最低一年",
)

_HIDDEN_FEE_CATALOG: tuple[tuple[str, str, tuple[str, ...], str], ...] = (
    (
        "management_fee",
        "附加管理费/服务费",
        ("管理费", "服务费", "运维管理费", "平台管理费"),
        "请问除了基础报价外，是否另收管理费或服务费？具体金额怎么算？",
    ),
    (
        "installation_fee",
        "上门装机/调试费",
        ("装机费", "安装调试费", "安装费", "上门费", "拆机费"),
        "请问上门装机、调试或拆机是否另收费？具体多少？",
    ),
    (
        "deposit_payment_clause",
        "特殊押付/账期条款",
        ("押三付一", "押二付一", "预付全款", "最低签约", "两年代维", "最低两年"),
        "请问押金和付款方式有无特殊要求（如押三付一或最低签约期）？",
    ),
    (
        "shipping_freight_fee",
        "物流运费/到付条款",
        ("顺丰到付", "运费另算", "物流费另算", "不含运费", "专车运费"),
        "请问物流运费是含在报价内还是另算或到付？大概多少？",
    ),
)


def _normalize_label(label: str) -> str:
    return re.sub(r"[\s·・\-—_()（）\[\]【】:：]+", "", (label or "").lower())


def _make_slug(text: str, prefix: str) -> str:
    ascii_tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    if ascii_tokens:
        slug = "_".join(ascii_tokens)[:40]
        return f"{prefix}_{slug}"
    digest = hashlib.md5((text or "").encode("utf-8")).hexdigest()[:8]
    return f"{prefix}_{digest}"


def _find_root_field_id(spec: InquiryTaskSpec) -> str | None:
    for field in spec.target_fields:
        if field.scope == FieldScope.SUPPLIER and not field.depends_on:
            return field.id
    return spec.target_fields[0].id if spec.target_fields else None


def _extract_dynamic_records_from_item(
    raw_item: CallResult | dict[str, Any],
    call_result: CallResult,
    existing_field_ids: set[str],
) -> list[dict[str, Any]]:
    """Collect any ``is_dynamic`` goal/hidden-fee records carried by a call result."""
    records: list[dict[str, Any]] = []
    supplier_name = call_result.supplier_name

    def _add_goal_dict(g: dict[str, Any]) -> None:
        if not g.get("is_dynamic"):
            return
        field_id = str(g.get("field_id") or "").strip()
        label = str(g.get("label") or g.get("spawn_label") or field_id).strip()
        if not field_id and not label:
            return
        if not field_id:
            field_id = _make_slug(label, "dyn")
        evidence_items: list[str] = []
        if g.get("evidence"):
            evidence_items.append(str(g["evidence"]))
        for entry in g.get("evidence_history") or []:
            if isinstance(entry, dict) and entry.get("evidence"):
                evidence_items.append(str(entry["evidence"]))
        records.append(
            {
                "field_id": field_id,
                "label": label,
                "question_hint": str(
                    g.get("question_hint")
                    or g.get("spawn_question_hint")
                    or f"请问关于「{label}」具体如何收费或约定？"
                ),
                "completion_hint": str(g.get("completion_hint") or f"明确说明{label}的具体金额或条款"),
                "value": g.get("value"),
                "evidence": evidence_items,
                "supplier_name": supplier_name,
            }
        )

    # 1. Raw dict-based CallResult extensions (e.g. API / Checkpointer payload carrying dynamic_goals or ledger)
    if isinstance(raw_item, dict):
        for key in ("dynamic_goals", "goals"):
            val = raw_item.get(key)
            if isinstance(val, dict):
                for item in val.values():
                    if isinstance(item, GoalInstance):
                        _add_goal_dict(item.model_dump())
                    elif isinstance(item, dict):
                        _add_goal_dict(item)
            elif isinstance(val, list):
                for item in val:
                    if isinstance(item, GoalInstance):
                        _add_goal_dict(item.model_dump())
                    elif isinstance(item, dict):
                        _add_goal_dict(item)
        ledger_obj = raw_item.get("ledger")
        if isinstance(ledger_obj, dict):
            ledger_goals = ledger_obj.get("goals")
            if isinstance(ledger_goals, dict):
                for item in ledger_goals.values():
                    if isinstance(item, dict):
                        _add_goal_dict(item)
            elif isinstance(ledger_goals, list):
                for item in ledger_goals:
                    if isinstance(item, dict):
                        _add_goal_dict(item)

    # 2. Transcript entries carrying is_dynamic / SUB_GOAL_SPAWNED / spawned_goals
    for turn in call_result.transcript:
        if not isinstance(turn, dict):
            continue
        if turn.get("is_dynamic") or turn.get("event_type") == "SUB_GOAL_SPAWNED":
            _add_goal_dict(
                {
                    "is_dynamic": True,
                    "field_id": turn.get("field_id"),
                    "label": turn.get("label") or turn.get("spawn_label"),
                    "question_hint": turn.get("question_hint") or turn.get("spawn_question_hint"),
                    "completion_hint": turn.get("completion_hint"),
                    "value": turn.get("value"),
                    "evidence": turn.get("evidence") or turn.get("text"),
                }
            )
        for spawned in turn.get("spawned_goals") or []:
            if isinstance(spawned, dict):
                patched = dict(spawned)
                patched.setdefault("is_dynamic", True)
                _add_goal_dict(patched)

    # 3. Unresolved goals whose field_id was not in original InquiryTaskSpec (spawned mid-call)
    for ug in call_result.unresolved_goals:
        if ug.field_id not in existing_field_ids:
            label = ug.reason.strip() if ug.reason.strip() else ug.field_id
            records.append(
                {
                    "field_id": ug.field_id,
                    "label": label,
                    "question_hint": f"请问关于「{label}」具体怎么约定或收费？",
                    "completion_hint": f"明确说明{label}",
                    "value": None,
                    "evidence": [ug.reason] if ug.reason else [],
                    "supplier_name": supplier_name,
                }
            )

    return records


def _extract_hidden_fees_from_text(
    call_result: CallResult,
    existing_field_ids: set[str],
    existing_field_labels_blob: str,
    already_captured_ids: set[str],
) -> list[dict[str, Any]]:
    """Fallback detector for unplanned hidden fees in mandatory_extra_fees / evidence / transcript."""
    corpus_pieces: list[str] = []
    has_mandatory_extra = False
    for offer in call_result.offers:
        if offer.mandatory_extra_fees and offer.mandatory_extra_fees > 0:
            has_mandatory_extra = True
            corpus_pieces.append(f"附加必缴费用 {offer.mandatory_extra_fees} 元")
        corpus_pieces.extend(offer.evidence_quotes)
        if offer.payment_terms:
            corpus_pieces.append(offer.payment_terms)
    for turn in call_result.transcript:
        if isinstance(turn, dict) and turn.get("speaker") == "supplier" and turn.get("text"):
            corpus_pieces.append(str(turn["text"]))

    detected: list[dict[str, Any]] = []
    for field_id, label, keywords, question_hint in _HIDDEN_FEE_CATALOG:
        if field_id in existing_field_ids or field_id in already_captured_ids:
            continue
        matched_snippets = [
            piece for piece in corpus_pieces if any(kw in piece for kw in keywords)
        ]
        if matched_snippets:
            detected.append(
                {
                    "field_id": field_id,
                    "label": label,
                    "question_hint": question_hint,
                    "completion_hint": f"明确是否收取{label}及具体金额/规则",
                    "value": None,
                    "evidence": matched_snippets[:2],
                    "supplier_name": call_result.supplier_name,
                }
            )

    if (
        has_mandatory_extra
        and not detected
        and "mandatory_extra_fees" not in existing_field_ids
        and "mandatory_extra_fees" not in already_captured_ids
        and "附加费" not in existing_field_labels_blob
    ):
        detected.append(
            {
                "field_id": "mandatory_extra_fees",
                "label": "隐性/强制附加费用",
                "question_hint": "请问除了主报价之外，还有没有其他必缴的附加费用？",
                "completion_hint": "逐项列出所有强制附加费用及金额",
                "value": None,
                "evidence": [p for p in corpus_pieces if "附加" in p][:2],
                "supplier_name": call_result.supplier_name,
            }
        )
    return detected


def analyze_call_feedback(
    inquiry_spec: InquiryTaskSpec,
    completed_results: Sequence[CallResult | dict[str, Any]],
    *,
    dynamic_goals: Sequence[GoalInstance | dict[str, Any]] | None = None,
) -> list[FeedbackSuggestion]:
    """Analyze completed call results and emit structured cross-call feedback suggestions.

    Inspects:
    - Unplanned alternative models/offers (``offer.is_alternative=True``) -> ``add_subject``
    - Dynamically spawned hidden fees/clauses (``is_dynamic=True`` records, unknown
      unresolved fields, or mandatory extra fees) -> ``add_field``
    - Stockout patterns or rigid rental-term refusals -> ``relax_constraint``
    """
    if not completed_results and not dynamic_goals:
        return []

    parsed_pairs: list[tuple[CallResult | dict[str, Any], CallResult]] = []
    for item in completed_results:
        if isinstance(item, CallResult):
            parsed_pairs.append((item, item))
        elif isinstance(item, dict):
            parsed_pairs.append((item, CallResult.model_validate(item)))

    existing_subject_ids = {s.id for s in inquiry_spec.subjects}
    existing_subject_norms = {_normalize_label(s.label) for s in inquiry_spec.subjects}
    existing_field_ids = {f.id for f in inquiry_spec.target_fields}
    existing_field_labels_blob = " ".join(f.label for f in inquiry_spec.target_fields)

    suggestions: list[FeedbackSuggestion] = []

    # ------------------------------------------------------------------
    # 1. Unplanned alternative offers -> add_subject
    # ------------------------------------------------------------------
    alt_buckets: dict[str, dict[str, Any]] = {}
    for _, res in parsed_pairs:
        for offer in res.offers:
            if not offer.is_alternative:
                continue
            label = offer.subject_label.strip()
            norm = _normalize_label(label)
            if not norm or norm in existing_subject_norms:
                continue
            bucket = alt_buckets.setdefault(
                norm,
                {
                    "label": label,
                    "suppliers": [],
                    "sample_prices": [],
                    "sample_configs": [],
                },
            )
            if res.supplier_name not in bucket["suppliers"]:
                bucket["suppliers"].append(res.supplier_name)
            if offer.monthly_rent is not None:
                bucket["sample_prices"].append(f"{offer.monthly_rent:g}元/月")
            elif offer.total_tax_included is not None:
                bucket["sample_prices"].append(f"{offer.total_tax_included:g}元")
            if offer.actual_configuration:
                bucket["sample_configs"].append(offer.actual_configuration)

    for norm, bucket in alt_buckets.items():
        subject_id = _make_slug(bucket["label"], "alt")
        while subject_id in existing_subject_ids:
            subject_id = f"{subject_id}_new"
        suppliers = bucket["suppliers"]
        price_hint = f"（参考报价：{bucket['sample_prices'][0]}）" if bucket["sample_prices"] else ""
        reason = (
            f"已有 {len(suppliers)} 家供应商（{'、'.join(suppliers)}）主动提出替代方案"
            f"「{bucket['label']}」{price_hint}，建议同步加入后续供应商询价标的清单以便横向比价。"
        )
        requirements: dict[str, Any] = {}
        if bucket["sample_configs"]:
            requirements["reference_configuration"] = bucket["sample_configs"][0]
        suggestions.append(
            FeedbackSuggestion(
                id=f"sug_add_subject_{subject_id}",
                title=f"新增对比标的：{bucket['label']}",
                reason=reason,
                action_type="add_subject",
                payload={
                    "subject_id": subject_id,
                    "label": bucket["label"],
                    "requirements": requirements,
                    "source_suppliers": suppliers,
                    "mention_count": len(suppliers),
                },
            )
        )

    # ------------------------------------------------------------------
    # 2. Dynamically spawned hidden fees / clauses -> add_field
    # ------------------------------------------------------------------
    dynamic_buckets: dict[str, dict[str, Any]] = {}

    def _merge_dynamic(rec: dict[str, Any]) -> None:
        fid = str(rec["field_id"]).strip()
        if not fid or fid in existing_field_ids:
            return
        bucket = dynamic_buckets.setdefault(
            fid,
            {
                "field_id": fid,
                "label": rec["label"],
                "question_hint": rec["question_hint"],
                "completion_hint": rec["completion_hint"],
                "suppliers": [],
                "evidence": [],
            },
        )
        sup = rec.get("supplier_name")
        if sup and sup not in bucket["suppliers"]:
            bucket["suppliers"].append(sup)
        for ev in rec.get("evidence") or []:
            ev_s = str(ev).strip()
            if ev_s and ev_s not in bucket["evidence"]:
                bucket["evidence"].append(ev_s)

    for raw_item, res in parsed_pairs:
        explicit_recs = _extract_dynamic_records_from_item(raw_item, res, existing_field_ids)
        for rec in explicit_recs:
            _merge_dynamic(rec)
        text_recs = _extract_hidden_fees_from_text(
            res,
            existing_field_ids,
            existing_field_labels_blob,
            set(dynamic_buckets.keys()),
        )
        for rec in text_recs:
            _merge_dynamic(rec)

    if dynamic_goals:
        for goal in dynamic_goals:
            gdict = goal.model_dump() if isinstance(goal, GoalInstance) else dict(goal)
            if not gdict.get("is_dynamic"):
                continue
            fid = str(gdict.get("field_id") or "").strip()
            label = str(gdict.get("label") or fid).strip()
            if not fid and label:
                fid = _make_slug(label, "dyn")
            ev_list = [
                str(e.get("evidence"))
                for e in (gdict.get("evidence_history") or [])
                if isinstance(e, dict) and e.get("evidence")
            ]
            if gdict.get("evidence"):
                ev_list.append(str(gdict["evidence"]))
            _merge_dynamic(
                {
                    "field_id": fid,
                    "label": label,
                    "question_hint": str(
                        gdict.get("question_hint") or f"请问关于「{label}」具体如何约定或收费？"
                    ),
                    "completion_hint": str(gdict.get("completion_hint") or f"明确说明{label}"),
                    "evidence": ev_list,
                    "supplier_name": str(gdict.get("supplier_name") or "已完成通话供应商"),
                }
            )

    for fid, bucket in dynamic_buckets.items():
        suppliers = bucket["suppliers"] or ["已完成通话供应商"]
        ev_snippet = f"（原话：「{bucket['evidence'][0][:40]}」）" if bucket["evidence"] else ""
        reason = (
            f"在 {'、'.join(suppliers)} 的通话中动态派生出计划外项「{bucket['label']}」"
            f"{ev_snippet}，建议升级为后续供应商必问字段以统一核价口径。"
        )
        suggestions.append(
            FeedbackSuggestion(
                id=f"sug_add_field_{fid}",
                title=f"新增必问字段：{bucket['label']}",
                reason=reason,
                action_type="add_field",
                payload={
                    "field_id": fid,
                    "label": bucket["label"],
                    "scope": FieldScope.OFFER.value,
                    "priority": FieldPriority.REQUIRED.value,
                    "value_type": "string",
                    "question_hint": bucket["question_hint"],
                    "completion_hint": bucket["completion_hint"],
                    "evidence": bucket["evidence"],
                    "source_suppliers": suppliers,
                },
            )
        )

    # ------------------------------------------------------------------
    # 3. Widespread stockouts / constraint friction -> relax_constraint
    # ------------------------------------------------------------------
    matched_results = [res for _, res in parsed_pairs if res.business_match != "not_matched"]
    stockout_suppliers: list[str] = []
    lead_times: list[int] = []
    short_term_refusal_suppliers: list[str] = []

    for res in matched_results:
        supplier_has_stockout = False
        supplier_refused_short_term = False
        for offer in res.offers:
            if offer.is_alternative:
                continue
            status_text = offer.stock_status or ""
            if offer.stock_quantity == 0 or any(kw in status_text for kw in _STOCKOUT_KEYWORDS):
                supplier_has_stockout = True
            if offer.lead_time_days is not None and offer.lead_time_days > 0:
                lead_times.append(offer.lead_time_days)
        for turn in res.transcript:
            if not isinstance(turn, dict) or turn.get("speaker") != "supplier":
                continue
            txt = str(turn.get("text") or "")
            if any(kw in txt for kw in _STOCKOUT_KEYWORDS):
                supplier_has_stockout = True
            if any(kw in txt for kw in _SHORT_TERM_REFUSAL_KEYWORDS):
                supplier_refused_short_term = True
        for ug in res.unresolved_goals:
            if any(kw in ug.reason for kw in _SHORT_TERM_REFUSAL_KEYWORDS):
                supplier_refused_short_term = True

        if supplier_has_stockout and res.supplier_name not in stockout_suppliers:
            stockout_suppliers.append(res.supplier_name)
        if supplier_refused_short_term and res.supplier_name not in short_term_refusal_suppliers:
            short_term_refusal_suppliers.append(res.supplier_name)

    current_stock_policy = inquiry_spec.constraints.get("stock_policy")
    total_matched = len(matched_results)
    widespread_stockout = (
        len(stockout_suppliers) >= 2
        or (total_matched > 0 and len(stockout_suppliers) / total_matched >= 0.5 and len(stockout_suppliers) >= 1)
    )
    if stockout_suppliers and (current_stock_policy == "required" or widespread_stockout):
        max_days = max(lead_times) if lead_times else 7
        if current_stock_policy == "required":
            new_policy = "preferred"
            title = "放宽现货要求：允许调货/备货周期"
            reason = (
                f"已有 {len(stockout_suppliers)}/{max(total_matched, 1)} 家供应商"
                f"（{'、'.join(stockout_suppliers)}）反馈当前无现货或需调货（最长约 {max_days} 天），"
                "建议将 stock_policy 从「必须现货」放宽为「优先现货并记录调货周期」。"
            )
            payload: dict[str, Any] = {
                "constraint_key": "stock_policy",
                "previous_value": current_stock_policy,
                "new_value": new_policy,
                "extra_constraints": {"max_acceptable_lead_time_days": max_days},
                "source_suppliers": stockout_suppliers,
            }
        else:
            title = f"放宽交付约束：允许最长 {max_days} 天调货期"
            reason = (
                f"已有 {len(stockout_suppliers)}/{max(total_matched, 1)} 家供应商"
                f"（{'、'.join(stockout_suppliers)}）反馈普遍缺货或需调货，"
                f"建议在约束中明确可接受最长 {max_days} 天备货/调货周期，避免漏掉高性价比方案。"
            )
            payload = {
                "constraint_key": "max_acceptable_lead_time_days",
                "previous_value": inquiry_spec.constraints.get("max_acceptable_lead_time_days"),
                "new_value": max_days,
                "extra_constraints": {"stock_policy": "flexible"},
                "source_suppliers": stockout_suppliers,
            }
        suggestions.append(
            FeedbackSuggestion(
                id="sug_relax_stock_policy",
                title=title,
                reason=reason,
                action_type="relax_constraint",
                payload=payload,
            )
        )

    current_terms = inquiry_spec.constraints.get("rental_terms")
    if (
        short_term_refusal_suppliers
        and isinstance(current_terms, list)
        and 6 in current_terms
        and 12 in current_terms
    ):
        suggestions.append(
            FeedbackSuggestion(
                id="sug_relax_rental_terms",
                title="放宽租期限制：允许仅报一年期（12个月）",
                reason=(
                    f"已有 {len(short_term_refusal_suppliers)} 家供应商"
                    f"（{'、'.join(short_term_refusal_suppliers)}）反馈不支持半年短租、仅做一年起租，"
                    "建议放宽租期约束为以 12 个月为主，避免后续通话在短租门槛上卡住。"
                ),
                action_type="relax_constraint",
                payload={
                    "constraint_key": "rental_terms",
                    "previous_value": list(current_terms),
                    "new_value": [12],
                    "source_suppliers": short_term_refusal_suppliers,
                },
            )
        )

    return suggestions


def apply_feedback_suggestions(
    inquiry_spec: InquiryTaskSpec,
    accepted_ids: Iterable[str],
    suggestions: Sequence[FeedbackSuggestion],
) -> InquiryTaskSpec:
    """Apply accepted cross-call suggestions and return a task_revision + 1 InquiryTaskSpec.

    The input ``inquiry_spec`` is never mutated. When at least one suggestion is
    accepted, ``task_revision`` is incremented by 1 and the resulting spec is
    verified against ``compile_call_tasks`` before returning.
    """
    accepted_set = set(accepted_ids)
    selected = [s for s in suggestions if s.id in accepted_set]
    updated = inquiry_spec.model_copy(deep=True)
    if not selected:
        return updated

    root_id = _find_root_field_id(updated)

    for suggestion in selected:
        payload = suggestion.payload
        if suggestion.action_type == "add_subject":
            label = str(payload.get("label") or suggestion.title).strip()
            subj_id = str(payload.get("subject_id") or _make_slug(label, "alt")).strip()
            existing_ids = {s.id for s in updated.subjects}
            existing_norms = {_normalize_label(s.label) for s in updated.subjects}
            if subj_id in existing_ids or _normalize_label(label) in existing_norms:
                continue
            updated.subjects.append(
                SubjectSpec(
                    id=subj_id,
                    label=label,
                    requirements=dict(payload.get("requirements") or {}),
                    reference_models=list(payload.get("reference_models") or []),
                )
            )

        elif suggestion.action_type == "add_field":
            label = str(payload.get("label") or suggestion.title).strip()
            field_id = str(payload.get("field_id") or _make_slug(label, "dyn")).strip()
            if any(f.id == field_id for f in updated.target_fields):
                continue
            scope_raw = payload.get("scope", FieldScope.OFFER.value)
            scope = scope_raw if isinstance(scope_raw, FieldScope) else FieldScope(str(scope_raw))
            prio_raw = payload.get("priority", FieldPriority.REQUIRED.value)
            priority = prio_raw if isinstance(prio_raw, FieldPriority) else FieldPriority(str(prio_raw))
            depends_on = payload.get("depends_on")
            if depends_on is None:
                depends_on = [root_id] if (root_id and field_id != root_id) else []
            next_order = max((f.order for f in updated.target_fields), default=0) + 10
            updated.target_fields.append(
                FieldSpec(
                    id=field_id,
                    label=label,
                    scope=scope,
                    priority=priority,
                    value_type=payload.get("value_type", "string"),
                    unit=payload.get("unit"),
                    depends_on=list(depends_on),
                    dimensions=dict(payload.get("dimensions") or {}),
                    completion_hint=str(payload.get("completion_hint") or f"明确说明{label}"),
                    question_hint=str(
                        payload.get("question_hint") or f"请问关于「{label}」具体怎么收费或约定？"
                    ),
                    evidence_required=True,
                    order=int(payload.get("order", next_order)),
                )
            )

        elif suggestion.action_type == "relax_constraint":
            key = str(payload.get("constraint_key") or "").strip()
            if key:
                if payload.get("remove"):
                    updated.constraints.pop(key, None)
                else:
                    updated.constraints[key] = payload.get("new_value")
                if (
                    key == "rental_terms"
                    and isinstance(payload.get("new_value"), list)
                    and payload["new_value"]
                    and all(isinstance(v, int) for v in payload["new_value"])
                ):
                    for field in updated.target_fields:
                        if field.scope == FieldScope.OFFER_TERM and "term_months" in field.dimensions:
                            field.dimensions["term_months"] = list(payload["new_value"])
            extra = payload.get("extra_constraints")
            if isinstance(extra, dict):
                updated.constraints.update(extra)

    updated.task_revision = inquiry_spec.task_revision + 1

    # Verify the upgraded spec compiles cleanly into CallTaskSpec via compiler.
    probe_supplier = SupplierRef(
        supplier_id="__compile_check__",
        name="编译校验供应商",
        phone="400-000-0000",
    )
    compiled = compile_call_tasks(updated, suppliers=[probe_supplier])
    if len(compiled) != 1 or compiled[0].task_revision != updated.task_revision:
        raise RuntimeError("Upgraded InquiryTaskSpec failed CallTaskSpec compilation check")

    return updated


def recompile_remaining_call_tasks(
    updated_spec: InquiryTaskSpec,
    remaining_suppliers: list[SupplierRef],
) -> list[CallTaskSpec]:
    """Compile updated CallTaskSpec objects for all remaining uncalled suppliers."""
    return compile_call_tasks(updated_spec, suppliers=remaining_suppliers)
