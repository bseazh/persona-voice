"""Agent A requirement intake: deterministic offline parsing + optional LLM clarification (M4/T1.4).

Offline parsing stays the default so 0-token unit tests remain deterministic. The LLM
parser is opt-in via `parse_requirement_llm`, accepts any free-text requirement, and
falls back to the offline parser on client or payload failure unless
`fallback_to_offline=False`.

M4/T4.1 adds cross-industry dynamic compilation (`parse_requirement_universal`):
tuned profiles win when the text matches; otherwise a live LLM compiles a brand-new
InquiryTaskSpec + FieldSpec list on the spot (validated, one error-feedback retry),
or a deterministic generic template runs in offline mode.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from services.inquiry.schemas import InquiryTaskSpec
from services.inquiry.schemas.enums import FieldPriority, FieldScope, TransactionType
from services.inquiry.schemas.field_spec import FieldSpec
from services.inquiry.schemas.inquiry_task import SubjectSpec

PROFILES_DIR = Path(__file__).resolve().parents[1] / "profiles"

MAX_CLARIFICATION_QUESTIONS = 3

_CITY_PATTERN = re.compile(r"(深圳|北京|上海|广州|杭州|成都|东莞|苏州|南京|武汉)")

LLMComplete = Callable[[str], str]
"""Contract for any chat-completion client: intake prompt in, raw model text out."""


class ClarificationQuestion(BaseModel):
    field: str
    question: str
    default_value: str


class LLMClarification(BaseModel):
    """One clarification question inside an LLM intake payload."""

    field: str
    question: str = Field(..., min_length=1)
    options: list[str] = Field(default_factory=list)
    default_value: str = ""


class LLMIntakeDraft(BaseModel):
    """Validated JSON contract the LLM must return for free-text requirement intake."""

    constraints: dict[str, Any] = Field(default_factory=dict)
    internal_budget: dict[str, Any] | None = None
    clarifications: list[LLMClarification] = Field(default_factory=list)


class IntakeRound(BaseModel):
    """One clarification round: user text plus the fields resolved in that round."""

    user_text: str
    parser_source: Literal["offline", "llm"] = "offline"
    resolved_fields: list[str] = Field(default_factory=list)


class IntakeResult(BaseModel):
    spec: InquiryTaskSpec
    clarification_questions: list[ClarificationQuestion] = Field(default_factory=list)
    captured_constraints: dict[str, Any] = Field(default_factory=dict)
    parser_source: Literal["offline", "llm"] = "offline"
    rounds: list[IntakeRound] = Field(default_factory=list)
    matched_profile: str | None = None


class LLMIntakeError(ValueError):
    """LLM intake failed (client error / invalid payload) and fallback was disabled."""


class SpecValidationError(ValueError):
    """A dynamically compiled spec violates the GoalLedger-runnable contract."""


# ---------------------------------------------------------------------------
# M4/T4.1 cross-scenario dynamic schema compilation
# ---------------------------------------------------------------------------

MIN_DYNAMIC_FIELDS = 4
MAX_DYNAMIC_FIELDS = 8

KNOWN_PROFILE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("workstation_rental", ("工作站", "4070", "4090", "5080")),
    ("equipment_purchase", ("空压机", "螺杆机", "螺杆空压机", "压缩机")),
)


class UniversalSubjectDraft(BaseModel):
    """One subject inside an LLM dynamic-compile payload."""

    id: str = Field(..., min_length=1, pattern=r"^[a-z0-9_]+$")
    label: str = Field(..., min_length=1)
    requirements: dict[str, Any] = Field(default_factory=dict)


class UniversalFieldDraft(BaseModel):
    """One target field inside an LLM dynamic-compile payload."""

    id: str = Field(..., min_length=1, pattern=r"^[a-z0-9_]+$")
    label: str = Field(..., min_length=1)
    scope: Literal["supplier", "offer", "offer_term"]
    priority: Literal["required", "preferred"] = "required"
    value_type: Literal[
        "string", "number", "boolean", "duration", "currency", "list"
    ] = "string"
    unit: str | None = None
    depends_on: list[str] = Field(default_factory=list)
    completion_hint: str = ""
    question_hint: str = ""
    order: int = 100


class UniversalCompileDraft(BaseModel):
    """Validated JSON contract the LLM must return for a brand-new industry."""

    task_objective: str = Field(..., min_length=1)
    transaction_type: Literal[
        "rental", "purchase", "service", "custom_manufacturing"
    ] = "purchase"
    subjects: list[UniversalSubjectDraft] = Field(..., min_length=1)
    fields: list[UniversalFieldDraft] = Field(..., min_length=1)
    constraints: dict[str, Any] = Field(default_factory=dict)
    clarifications: list[LLMClarification] = Field(default_factory=list)


def match_known_profile(user_text: str) -> str | None:
    """Return the tuned profile id the text hits, or None for a brand-new industry."""
    text = (user_text or "").strip()
    for profile_id, keywords in KNOWN_PROFILE_KEYWORDS:
        if any(keyword in text for keyword in keywords):
            return profile_id
    return None


def build_dynamic_compile_prompt(user_text: str, *, feedback: str | None = None) -> str:
    """Render the deterministic Chinese prompt that makes the LLM compile a new spec."""
    feedback_block = ""
    if feedback:
        feedback_block = (
            "\n# 上一次编译失败原因（必须修复后重新输出完整 JSON）\n"
            f"{feedback}\n"
        )
    return (
        "你是询价 Agent A 的跨行业需求编译器。用户给了一个仓库里没有预置 profile 的"
        "全新询价需求，你需要现场编译出可直接驱动外呼目标管线的 JSON 规格。\n\n"
        "# 用户需求原文\n"
        f"{user_text}\n"
        f"{feedback_block}\n"
        "# 输出要求\n"
        "只输出一个 JSON 对象，不要输出任何解释性文字，结构如下：\n"
        "{\n"
        '  "task_objective": "一句话目标（中文）",\n'
        '  "transaction_type": "rental|purchase|service|custom_manufacturing 之一",\n'
        '  "subjects": [  // 至少 1 个询价标的\n'
        '    {"id": "snake_case_id", "label": "标的中文名", "requirements": {"关键要求": "值"}}\n'
        "  ],\n"
        f"  \"fields\": [  // {MIN_DYNAMIC_FIELDS}~{MAX_DYNAMIC_FIELDS} 个采集字段，按 order 升序\n"
        '    {\n'
        '      "id": "snake_case_id", "label": "字段中文名",\n'
        '      "scope": "supplier|offer|offer_term 之一",\n'
        '      "priority": "required|preferred",\n'
        '      "value_type": "string|number|boolean|duration|currency|list",\n'
        '      "unit": "单位（如 元/月、台、天），无则 null",\n'
        '      "depends_on": ["依赖的前置字段 id"],\n'
        '      "order": 10,  // 10 起步，每个字段 +10\n'
        '      "completion_hint": "什么算回答完整",\n'
        '      "question_hint": "Agent B 的口语问法"\n'
        "    }\n"
        "  ],\n"
        '  "constraints": {},  // 从原文能确定的约束，禁止编造\n'
        "  \"clarifications\": [  // ≤ "
        f"{MAX_CLARIFICATION_QUESTIONS}"
        " 个，按对报价影响排序\n"
        '    {"field": "字段id", "question": "口语化澄清问题", "options": ["可选答案"], "default_value": "默认口径"}\n'
        "  ]\n"
        "}\n"
        "硬性规则：\n"
        f"1. fields 数量 {MIN_DYNAMIC_FIELDS}~{MAX_DYNAMIC_FIELDS} 个；\n"
        "2. 恰好 1 个 depends_on 为空的资格类字段，且其 scope 必须是 supplier"
        "（先确认能不能做，再问价格）；\n"
        "3. 其余字段的 depends_on 只能引用 fields 里已出现的 id；\n"
        "4. scope 用 offer 表达每个报价方案一行，不要随意用 offer_term"
        "（除非需求天然按租期/分期分组）；\n"
        "5. 所有 id 用小写 snake_case，禁止重复。"
    )


def validate_dynamic_spec(spec: InquiryTaskSpec) -> None:
    """Assert the compiled spec can run through GoalLedger.from_call_task unmodified.

    Contract: >=1 subject, 4~8 target fields, exactly one dependency-free root field
    (supplier-scoped), every depends_on referencing an existing field id, no cycles.
    """
    fields = spec.target_fields
    if not MIN_DYNAMIC_FIELDS <= len(fields) <= MAX_DYNAMIC_FIELDS:
        raise SpecValidationError(
            f"动态编译字段数量必须在 {MIN_DYNAMIC_FIELDS}~{MAX_DYNAMIC_FIELDS} 之间，"
            f"实际 {len(fields)} 个"
        )
    ids = [f.id for f in fields]
    if len(ids) != len(set(ids)):
        raise SpecValidationError(f"字段 id 重复: {ids}")
    id_set = set(ids)
    roots = []
    for f in fields:
        if f.id in f.depends_on:
            raise SpecValidationError(f"字段 {f.id} 依赖自身")
        unknown = [dep for dep in f.depends_on if dep not in id_set]
        if unknown:
            raise SpecValidationError(
                f"字段 {f.id} 的 depends_on 引用了不存在的字段: {unknown}"
            )
        if not f.depends_on:
            roots.append(f)
    if len(roots) != 1:
        raise SpecValidationError(
            f"必须恰好有 1 个无依赖的资格类根字段，实际 {len(roots)} 个: "
            f"{[r.id for r in roots]}"
        )
    if roots[0].scope != FieldScope.SUPPLIER:
        raise SpecValidationError(
            f"根字段 {roots[0].id} 必须是 supplier scope（先确认能否承接），"
            f"实际 {roots[0].scope.value}"
        )


def _universal_transaction_type(text: str) -> TransactionType:
    if "租" in text:
        return TransactionType.RENTAL
    if any(k in text for k in ("定制", "开模", "加工", "打样")):
        return TransactionType.CUSTOM_MANUFACTURING
    if any(k in text for k in ("保洁", "保养", "维修", "服务", "月度", "外包")):
        return TransactionType.SERVICE
    return TransactionType.PURCHASE


def _universal_subject_label(text: str) -> str:
    label = re.sub(r"\s+", "", text)
    return label[:20] or "通用询价标的"


def _compile_universal_template(
    user_text: str,
    overrides: dict[str, Any],
) -> tuple[InquiryTaskSpec, dict[str, Any]]:
    """Deterministic generic spec for offline mode and live-mode final fallback."""
    text = (user_text or "").strip()
    task_id = "universal_" + hashlib.md5(text.encode("utf-8")).hexdigest()[:8]
    subject = SubjectSpec(
        id="main_target",
        label=_universal_subject_label(text),
        requirements={},
    )
    fields = [
        FieldSpec(
            id="supply_available",
            label="能否提供或承接该产品/服务",
            scope=FieldScope.SUPPLIER,
            priority=FieldPriority.REQUIRED,
            order=10,
            completion_hint="明确答复能或不能承接",
            question_hint="请问贵司能承接这个需求吗？",
        ),
        FieldSpec(
            id="offer_specification",
            label="具体规格/型号/服务内容",
            scope=FieldScope.OFFER,
            priority=FieldPriority.REQUIRED,
            depends_on=["supply_available"],
            order=20,
            completion_hint="给出具体规格或服务清单",
            question_hint="具体规格或服务内容是怎样的？",
        ),
        FieldSpec(
            id="unit_price_tax_included",
            label="含税单价或总报价",
            scope=FieldScope.OFFER,
            priority=FieldPriority.REQUIRED,
            value_type="currency",
            unit="元",
            depends_on=["supply_available"],
            order=30,
            completion_hint="给出含税价格与币种",
            question_hint="价格多少，含税吗？",
        ),
        FieldSpec(
            id="quantity_or_capacity",
            label="可供应数量/服务容量",
            scope=FieldScope.OFFER,
            priority=FieldPriority.REQUIRED,
            value_type="number",
            depends_on=["supply_available"],
            order=40,
            completion_hint="明确可供应量或容量",
            question_hint="这个量你们能供应吗？",
        ),
        FieldSpec(
            id="delivery_or_start",
            label="交付周期或最早进场/到货时间",
            scope=FieldScope.OFFER,
            priority=FieldPriority.REQUIRED,
            value_type="duration",
            unit="天",
            depends_on=["unit_price_tax_included"],
            order=50,
            completion_hint="给出明确时间口径",
            question_hint="最快什么时候能交付/进场？",
        ),
        FieldSpec(
            id="payment_and_warranty",
            label="付款方式与质保/售后",
            scope=FieldScope.OFFER,
            priority=FieldPriority.PREFERRED,
            depends_on=["unit_price_tax_included"],
            order=60,
            completion_hint="付款条件与质保口径任一即可",
            question_hint="付款方式和质保是怎么样的？",
        ),
    ]
    constraints: dict[str, Any] = dict(overrides)
    budget = constraints.pop("internal_budget", None)
    city_match = _CITY_PATTERN.search(text)
    if city_match and "delivery_city" not in constraints:
        constraints["delivery_city"] = city_match.group(1)
    spec = InquiryTaskSpec(
        task_id=task_id,
        profile_id="universal",
        objective=text or _universal_subject_label(text),
        transaction_type=_universal_transaction_type(text),
        subjects=[subject],
        constraints=constraints,
        target_fields=fields,
    )
    if budget is not None:
        spec.internal_budget = budget
    captured = dict(constraints)
    captured.pop("internal_budget", None)
    return spec, captured


def _harden_supplier_root_fields(spec: InquiryTaskSpec) -> None:
    """M5/T5.2: make dynamically compiled supplier qualification fields boolean-safe.

    The ledger match rule only flips business_match on a strict True/False value of
    a root supplier field (depends_on=[]), yet the LLM compiler may emit value_type
    "string" for it. Force boolean and teach the extractor the value contract via
    completion_hint (which reaches the extractor prompt through the ledger payload).
    """
    for field in spec.target_fields:
        if field.scope != FieldScope.SUPPLIER or field.depends_on:
            continue
        field.value_type = "boolean"
        contract = "对方确认能做时 value 必须显式填布尔 true，明确不做走 NOT_MATCHED 事件"
        if contract not in field.completion_hint:
            field.completion_hint = f"{field.completion_hint}（{contract}）".strip()
        if not field.question_hint:
            field.question_hint = f"贵司{field.label.replace('能否', '').replace('是否', '')}吗？"


def _spec_from_compile_payload(
    payload: dict[str, Any],
    user_text: str,
    overrides: dict[str, Any],
) -> tuple[InquiryTaskSpec, list[ClarificationQuestion], dict[str, Any]]:
    """Validate an LLM compile payload into a GoalLedger-runnable InquiryTaskSpec."""
    try:
        draft = UniversalCompileDraft.model_validate(payload)
    except ValidationError as exc:
        raise SpecValidationError(f"动态编译 JSON 未通过 Pydantic 校验: {exc}") from exc

    subjects = [
        SubjectSpec(
            id=s.id,
            label=s.label,
            requirements=dict(s.requirements),
        )
        for s in draft.subjects
    ]
    fields = [
        FieldSpec(
            id=f.id,
            label=f.label,
            scope=FieldScope(f.scope),
            priority=FieldPriority(f.priority),
            value_type=f.value_type,
            unit=f.unit,
            depends_on=list(f.depends_on),
            completion_hint=f.completion_hint,
            question_hint=f.question_hint,
            evidence_required=True,
            order=f.order,
        )
        for f in draft.fields
    ]
    constraints: dict[str, Any] = dict(draft.constraints)
    constraints.update(overrides)
    budget = constraints.pop("internal_budget", None)
    task_id = "universal_" + hashlib.md5(
        (user_text or "").strip().encode("utf-8")
    ).hexdigest()[:8]
    spec = InquiryTaskSpec(
        task_id=task_id,
        profile_id="universal",
        objective=draft.task_objective,
        transaction_type=TransactionType(draft.transaction_type),
        subjects=subjects,
        constraints=constraints,
        target_fields=fields,
    )
    if budget is not None:
        spec.internal_budget = budget
    _harden_supplier_root_fields(spec)
    validate_dynamic_spec(spec)

    questions = [
        ClarificationQuestion(
            field=c.field, question=c.question, default_value=c.default_value
        )
        for c in draft.clarifications
    ][:MAX_CLARIFICATION_QUESTIONS]
    captured = dict(draft.constraints)
    captured.update(overrides)
    captured.pop("internal_budget", None)
    return spec, questions, captured


def load_profile(profile_id: str) -> InquiryTaskSpec:
    path = PROFILES_DIR / f"{profile_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Unknown inquiry profile: {profile_id}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    return InquiryTaskSpec.model_validate(raw)


def _apply_internal_overrides(spec: InquiryTaskSpec, overrides: dict[str, Any]) -> None:
    """Route the sensitive internal_budget override into InquiryTaskSpec, never to constraints."""
    budget = overrides.pop("internal_budget", None)
    if budget is not None:
        spec.internal_budget = budget


def _offline_clarify(
    spec: InquiryTaskSpec,
    text: str,
    overrides: dict[str, Any],
) -> tuple[dict[str, Any], list[ClarificationQuestion]]:
    """Deterministic workstation-rental clarification rules; returns (captured, questions).

    `overrides` always win over text matching so multi-round answers stay sticky; keys
    outside the three built-in rules are still captured verbatim for multi-round merges.
    """
    captured: dict[str, Any] = {}
    questions: list[ClarificationQuestion] = []

    if spec.profile_id != "workstation_rental":
        # Generic cross-scenario profiles: merge explicit/LLM constraints verbatim.
        for key, value in overrides.items():
            spec.constraints[key] = value
        captured.update(overrides)
        return captured, questions

    # 1. Delivery city
    city_match = _CITY_PATTERN.search(text)
    if "delivery_city" in overrides:
        spec.constraints["delivery_city"] = overrides["delivery_city"]
        captured["delivery_city"] = overrides["delivery_city"]
    elif city_match:
        spec.constraints["delivery_city"] = city_match.group(1)
        captured["delivery_city"] = city_match.group(1)
    else:
        questions.append(
            ClarificationQuestion(
                field="delivery_city",
                question="设备需要交付到哪个城市现场？",
                default_value=str(spec.constraints.get("delivery_city", "深圳")),
            )
        )

    # 2. Rental terms
    terms: list[int] = []
    if "半年" in text or "6个月" in text or "六个月" in text:
        terms.append(6)
    if "一年" in text or "12个月" in text or "十二个月" in text:
        terms.append(12)
    if "rental_terms" in overrides:
        spec.constraints["rental_terms"] = overrides["rental_terms"]
        captured["rental_terms"] = overrides["rental_terms"]
    elif terms:
        spec.constraints["rental_terms"] = terms
        captured["rental_terms"] = terms
    else:
        questions.append(
            ClarificationQuestion(
                field="rental_terms",
                question="租期是半年、一年都要问，还是只问其中一种？",
                default_value="半年与一年均获取报价",
            )
        )

    # 3. Stock policy
    if "stock_policy" in overrides:
        spec.constraints["stock_policy"] = overrides["stock_policy"]
        captured["stock_policy"] = overrides["stock_policy"]
    elif any(k in text for k in ("必须现货", "只要现货", "现货优先", "最好有现货")):
        policy = "required" if any(k in text for k in ("必须现货", "只要现货")) else "preferred"
        spec.constraints["stock_policy"] = policy
        captured["stock_policy"] = policy
    else:
        questions.append(
            ClarificationQuestion(
                field="stock_policy",
                question="现货是硬性要求，还是优先现货同时也了解调货周期？",
                default_value="优先现货，也记录调货周期",
            )
        )

    # Keep explicit answers (including keys outside the rules above) for multi-round merges.
    captured.update(overrides)
    return captured, questions


def parse_requirement(
    user_text: str,
    *,
    profile_id: str = "workstation_rental",
    user_overrides: dict[str, Any] | None = None,
) -> IntakeResult:
    """Parse natural-language user request into InquiryTaskSpec + minimal critical clarifications."""
    spec = load_profile(profile_id)
    text = (user_text or "").strip()
    overrides = dict(user_overrides or {})
    _apply_internal_overrides(spec, overrides)
    captured, questions = _offline_clarify(spec, text, overrides)
    return IntakeResult(
        spec=spec,
        clarification_questions=questions[:MAX_CLARIFICATION_QUESTIONS],
        captured_constraints=captured,
        parser_source="offline",
        rounds=[
            IntakeRound(
                user_text=text, parser_source="offline", resolved_fields=sorted(captured)
            )
        ],
    )


def apply_clarification_answers(
    result: IntakeResult,
    answers: dict[str, Any],
    *,
    follow_up_text: str | None = None,
) -> IntakeResult:
    """Merge user answers (and an optional free-text follow-up) into an existing intake.

    Already-captured constraints stay sticky; only the still-unresolved clarifications
    remain in `clarification_questions` afterwards. The internal budget keeps flowing
    through rounds unless the user overrides it explicitly.
    """
    texts = [r.user_text for r in result.rounds if r.user_text]
    follow_up = (follow_up_text or "").strip()
    if follow_up:
        texts.append(follow_up)
    merged_text = " ".join(texts)

    overrides: dict[str, Any] = dict(result.captured_constraints)
    overrides.update(answers)
    if result.spec.internal_budget is not None and "internal_budget" not in overrides:
        overrides["internal_budget"] = result.spec.internal_budget

    merged = parse_requirement(
        merged_text, profile_id=result.spec.profile_id, user_overrides=overrides
    )
    merged.rounds = result.rounds + [
        IntakeRound(
            user_text=follow_up,
            parser_source=merged.parser_source,
            resolved_fields=sorted(answers),
        )
    ]
    return merged


def build_intake_prompt(
    user_text: str,
    spec: InquiryTaskSpec,
    *,
    history: list[dict[str, str]] | None = None,
) -> str:
    """Render the deterministic Chinese intake prompt for the LLM clarification parser."""
    subject_lines = "\n".join(f"- {s.id}: {s.label}" for s in spec.subjects)
    field_lines = "\n".join(
        f"- {f.id}（{f.label}，{f.priority.value}）" for f in spec.target_fields
    )
    constraint_lines = (
        "\n".join(f"- {k}: {v}" for k, v in spec.constraints.items()) or "- （无）"
    )
    history_block = ""
    if history:
        turns = "\n".join(
            f"{idx}. [{h.get('role', 'user')}] {h.get('content', '')}"
            for idx, h in enumerate(history, start=1)
        )
        history_block = f"\n已有多轮澄清记录：\n{turns}\n"

    return (
        "你是询价 Agent A 的需求理解模块。任务：从用户的自由文本询价需求中提取关键约束，"
        "并判断还缺哪些对报价有决定性影响的信息。\n\n"
        "# 场景契约（由 profile 固定，不可更改）\n"
        f"profile_id: {spec.profile_id}\n"
        f"transaction_type: {spec.transaction_type.value}\n"
        f"objective: {spec.objective}\n"
        "标的：\n"
        f"{subject_lines}\n"
        "需采集字段：\n"
        f"{field_lines}\n"
        "已知默认约束：\n"
        f"{constraint_lines}\n"
        f"{history_block}\n"
        "# 用户本轮输入\n"
        f"{user_text}\n\n"
        "# 输出要求\n"
        "只输出一个 JSON 对象，不要输出任何解释性文字，结构如下：\n"
        "{\n"
        '  "constraints": {},  // 从用户输入中能确定的约束键值对，未提到的不要编造\n'
        '  "internal_budget": null,  // 用户明确说出的预算上限（如单台最高价、总价上限），没说则为 null\n'
        '  "clarifications": [  // 最多 '
        f"{MAX_CLARIFICATION_QUESTIONS}"
        " 个，按对报价影响从大到小排序\n"
        '    {"field": "字段id", "question": "口语化的中文澄清问题", '
        '"options": ["可选答案"], "default_value": "未回答时的默认口径"}\n'
        "  ]\n"
        "}\n"
        "规则：\n"
        f"1. clarifications 数量 ≤ {MAX_CLARIFICATION_QUESTIONS}；\n"
        "2. constraints 只填用户文本能确定的字段，禁止编造；\n"
        "3. internal_budget 属于敏感内部信息，只在用户明说时输出，绝不下发给供应商。"
    )


def _extract_json_payload(raw: str) -> dict[str, Any]:
    """Best-effort extraction of the JSON object from a raw LLM completion."""
    text = (raw or "").strip()
    candidates: list[str] = []
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        candidates.append(fenced.group(1))
    braced = re.search(r"\{.*\}", text, re.DOTALL)
    if braced:
        candidates.append(braced.group(0))
    candidates.append(text)
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(parsed, dict):
            return parsed
    raise LLMIntakeError("LLM intake response does not contain a valid JSON object")


def _parse_llm_payload(raw: str) -> LLMIntakeDraft:
    payload = _extract_json_payload(raw)
    try:
        return LLMIntakeDraft.model_validate(payload)
    except ValidationError as exc:
        raise LLMIntakeError(f"LLM intake payload failed validation: {exc}") from exc


def parse_requirement_llm(
    user_text: str,
    *,
    profile_id: str = "workstation_rental",
    llm_complete: LLMComplete,
    history: list[dict[str, str]] | None = None,
    user_overrides: dict[str, Any] | None = None,
    fallback_to_offline: bool = True,
) -> IntakeResult:
    """LLM-backed intake over any free-text requirement; deterministic offline parse on failure.

    `llm_complete` is any callable mapping the rendered prompt to raw model output, so
    tests inject a fake client and stay 0-token. Merged result: LLM constraints win over
    offline text rules, explicit `user_overrides` win over everything, and offline
    clarifications backfill any remaining question slots.
    """
    spec = load_profile(profile_id)
    text = (user_text or "").strip()
    prompt = build_intake_prompt(text, spec, history=history)
    try:
        draft = _parse_llm_payload(llm_complete(prompt))
    except Exception as exc:  # noqa: BLE001 - any client/payload failure degrades to offline
        if not fallback_to_offline:
            raise LLMIntakeError(str(exc)) from exc
        return parse_requirement(
            text, profile_id=profile_id, user_overrides=user_overrides
        )

    overrides = dict(user_overrides or {})
    _apply_internal_overrides(spec, overrides)

    llm_constraints = dict(draft.constraints)
    llm_constraints.update(overrides)
    if draft.internal_budget is not None:
        spec.internal_budget = draft.internal_budget

    captured, offline_questions = _offline_clarify(spec, text, llm_constraints)

    questions = [
        ClarificationQuestion(
            field=c.field, question=c.question, default_value=c.default_value
        )
        for c in draft.clarifications
    ][:MAX_CLARIFICATION_QUESTIONS]
    asked_fields = {q.field for q in questions}
    for offline_question in offline_questions:
        if len(questions) >= MAX_CLARIFICATION_QUESTIONS:
            break
        if offline_question.field in asked_fields:
            continue
        questions.append(offline_question)

    return IntakeResult(
        spec=spec,
        clarification_questions=questions,
        captured_constraints=captured,
        parser_source="llm",
        rounds=[
            IntakeRound(
                user_text=text, parser_source="llm", resolved_fields=sorted(captured)
            )
        ],
    )


def parse_requirement_universal(
    user_text: str,
    *,
    mode: Literal["live", "offline"] = "offline",
    user_overrides: dict[str, Any] | None = None,
    llm_complete: LLMComplete | None = None,
    fallback_to_template: bool = True,
) -> IntakeResult:
    """Cross-industry intake: tuned profiles win, unknown industries get compiled.

    - Profile hit (`workstation_rental` / `equipment_purchase`) → deterministic M1
      intake, `matched_profile` set, no LLM call, 0-token.
    - Miss + `mode="offline"` → deterministic generic template spec (still
      GoalLedger-runnable), `matched_profile=None`.
    - Miss + `mode="live"` → `llm_complete` (required, injectable for 0-token tests)
      compiles a brand-new InquiryTaskSpec + FieldSpec list; the payload is validated
      with Pydantic plus `validate_dynamic_spec`, and one failed attempt is fed back
      to the LLM verbatim for a single retry. After a second failure the generic
      template takes over unless `fallback_to_template=False` (then LLMIntakeError).
    """
    text = (user_text or "").strip()
    overrides = dict(user_overrides or {})

    profile_id = match_known_profile(text)
    if profile_id is not None:
        result = parse_requirement(text, profile_id=profile_id, user_overrides=overrides)
        result.matched_profile = profile_id
        return result

    if mode == "offline":
        spec, captured = _compile_universal_template(text, overrides)
        return IntakeResult(
            spec=spec,
            clarification_questions=[],
            captured_constraints=captured,
            parser_source="offline",
            rounds=[
                IntakeRound(
                    user_text=text,
                    parser_source="offline",
                    resolved_fields=sorted(captured),
                )
            ],
            matched_profile=None,
        )

    if llm_complete is None:
        raise ValueError(
            "mode='live' requires an llm_complete callable "
            "(inject a fake in tests to stay 0-token)"
        )

    feedback: str | None = None
    last_error: Exception | None = None
    for attempt in range(2):  # initial attempt + exactly 1 error-feedback retry
        prompt = build_dynamic_compile_prompt(text, feedback=feedback)
        try:
            payload = _extract_json_payload(llm_complete(prompt))
            spec, questions, captured = _spec_from_compile_payload(
                payload, text, overrides
            )
        except (LLMIntakeError, SpecValidationError) as exc:
            feedback = str(exc)[:600]
            last_error = exc
            continue
        return IntakeResult(
            spec=spec,
            clarification_questions=questions,
            captured_constraints=captured,
            parser_source="llm",
            rounds=[
                IntakeRound(
                    user_text=text,
                    parser_source="llm",
                    resolved_fields=sorted(captured),
                )
            ],
            matched_profile=None,
        )

    if not fallback_to_template:
        raise LLMIntakeError(
            f"动态编译两次均失败: {last_error}"
        ) from last_error
    spec, captured = _compile_universal_template(text, overrides)
    return IntakeResult(
        spec=spec,
        clarification_questions=[],
        captured_constraints=captured,
        parser_source="offline",
        rounds=[
            IntakeRound(
                user_text=text,
                parser_source="offline",
                resolved_fields=sorted(captured),
            )
        ],
        matched_profile=None,
    )
