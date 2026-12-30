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

from services.task.schemas import InquiryTaskSpec
from services.task.schemas.enums import FieldPriority, FieldScope, TransactionType
from services.task.schemas.field_spec import FieldSpec
from services.task.schemas.inquiry_task import SubjectSpec

PROFILES_DIR = Path(__file__).resolve().parents[1] / "profiles"

MAX_CLARIFICATION_QUESTIONS = 3

_CITY_PATTERN = re.compile(r"(深圳|北京|上海|广州|杭州|成都|东莞|苏州|南京|武汉)")

LLMComplete = Callable[[str], str]
"""Contract for any chat-completion client: intake prompt in, raw model text out."""


class ClarificationQuestion(BaseModel):
    field: str
    question: str
    default_value: str = ""
    selection_mode: Literal["single", "multi"] = "single"
    options: list[str] = Field(default_factory=list)
    allow_custom: bool = True


class LLMClarification(BaseModel):
    """One clarification question inside an LLM intake payload."""

    field: str
    question: str = Field(..., min_length=1)
    selection_mode: Literal["single", "multi"] = "single"
    options: list[str] = Field(default_factory=list)
    default_value: str = ""
    allow_custom: bool = True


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
    persona_markdown: str = ""

    def model_post_init(self, __context: Any) -> None:
        if not self.persona_markdown and self.spec is not None:
            self.persona_markdown = render_persona_markdown(self.spec)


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
    # M9-A：低配/高配双档主链条更具体，必须排在泛工作站关键词之前优先命中。
    # 阶段 6.6：equipment_purchase（跨行业设备采购）关键词与 profile 已删除，
    # 未知行业仍走下方通用动态编译模板。
    ("spider_robot_bracket", ("蜘蛛手", "勃肯特", "BKT-D-1200", "bkt-d-1200", "D-1200", "d-1200", "并联机器人")),
    ("plc_replacement", ("PLC", "plc", "S7-1200", "s7-1200", "6ES7214", "6es7214", "西门子", "国产替代", "分选设备")),
    ("workstation_rental_dual", ("低配版", "高配版", "低配高配", "两档配置")),
    ("workstation_rental", ("工作站", "4070", "4090", "5080")),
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
        " 个，按对报价影响排序，每个必须提供 3~4 个精选选项\n"
        '    {"field": "字段id", "question": "口语化澄清问题", '
        '"selection_mode": "single|multi", '
        '"options": ["精选选项1", "精选选项2", "精选选项3"], '
        '"default_value": "默认口径", "allow_custom": true}\n'
        "  ]\n"
        "}\n"
        "硬性规则：\n"
        f"1. fields 数量 {MIN_DYNAMIC_FIELDS}~{MAX_DYNAMIC_FIELDS} 个；\n"
        "2. 恰好 1 个 depends_on 为空的资格类字段，且其 scope 必须是 supplier"
        "（先确认能不能做，再问价格）；\n"
        "3. 其余字段的 depends_on 只能引用 fields 里已出现的 id；\n"
        "4. scope 用 offer 表达每个报价方案一行，不要随意用 offer_term"
        "（除非需求天然按租期/分期分组）；\n"
        "5. 所有 id 用小写 snake_case，禁止重复；\n"
        "6. 口语化去 AI 味：label 简短抓核心（如「能否开专票」，不要写「能否开具13%增值税专用发票」）；"
        "question_hint 必须是真人同行打电话的大白话短句（≤18字），严禁出现「贵司/烦请/承接/是否可以/相应」等书面腔；\n"
        "7. 只列核心决策 Goal，不把过细的追问脚本写死进字段，给外呼主脑留出自然发散和来回接话的空间。"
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
    if any(k in text for k in ("定制", "开模", "加工", "打样", "CNC", "cnc", "机加")):
        return TransactionType.CUSTOM_MANUFACTURING
    if any(k in text for k in ("保洁", "保养", "维修", "服务", "月度", "外包", "团建", "活动", "策划", "绿化", "养护")):
        return TransactionType.SERVICE
    return TransactionType.PURCHASE


MIN_CLARIFICATION_OPTIONS = 3
MAX_CLARIFICATION_OPTIONS = 4

_FALLBACK_CLARIFICATION_OPTIONS: tuple[str, ...] = (
    "按行业标准口径报价",
    "优先高性价比方案",
    "暂不限制（视报价决定）",
)

_MULTI_SELECT_FIELD_HINTS: tuple[str, ...] = (
    "terms",
    "inclusions",
    "preferences",
    "requirements",
    "features",
    "scope",
    "extras",
)


def _normalize_clarification_options(
    options: list[str] | None,
    default_value: str = "",
) -> list[str]:
    """Ensure every clarification card carries 3~4 clean, deduplicated options."""
    cleaned: list[str] = []
    for raw in options or []:
        text = str(raw).strip()
        if text and text not in cleaned:
            cleaned.append(text)
    if len(cleaned) > MAX_CLARIFICATION_OPTIONS:
        cleaned = cleaned[:MAX_CLARIFICATION_OPTIONS]
    if len(cleaned) < MIN_CLARIFICATION_OPTIONS:
        default_clean = (default_value or "").strip()
        if default_clean and default_clean not in cleaned:
            cleaned.append(default_clean)
        for fallback in _FALLBACK_CLARIFICATION_OPTIONS:
            if len(cleaned) >= MIN_CLARIFICATION_OPTIONS:
                break
            if fallback not in cleaned:
                cleaned.append(fallback)
    return cleaned


def _clarification_from_llm(item: LLMClarification) -> ClarificationQuestion:
    """Convert an LLMClarification into a normalized structured option-card question."""
    mode = item.selection_mode
    if mode == "single" and (
        "可多选" in item.question
        or "多选" in item.question
        or any(hint in item.field.lower() for hint in _MULTI_SELECT_FIELD_HINTS)
    ):
        mode = "multi"
    options = _normalize_clarification_options(item.options, item.default_value)
    default_val = item.default_value or (options[0] if options else "")
    return ClarificationQuestion(
        field=item.field,
        question=item.question,
        default_value=default_val,
        selection_mode=mode,
        options=options,
        allow_custom=item.allow_custom,
    )


def _build_universal_clarifications(
    text: str,
    transaction_type: TransactionType,
    captured: dict[str, Any],
) -> list[ClarificationQuestion]:
    """Generate 2~3 structured option-card clarifications for any unknown industry."""
    candidates: list[ClarificationQuestion] = []

    if "delivery_city" not in captured and not _CITY_PATTERN.search(text):
        candidates.append(
            ClarificationQuestion(
                field="delivery_city",
                question="服务或交付需要在哪个城市落地？",
                default_value="深圳",
                selection_mode="single",
                options=["深圳", "广州", "上海", "北京"],
                allow_custom=True,
            )
        )

    lowered = text.lower()
    if any(k in text for k in ("保洁", "清洁", "物业", "绿化", "养护")):
        candidates.extend(
            [
                ClarificationQuestion(
                    field="service_area",
                    question="场地面积或服务规模大概多大？",
                    default_value="200-500平米",
                    selection_mode="single",
                    options=["200平米以内", "200-500平米", "500-1000平米", "1000平米以上"],
                    allow_custom=True,
                ),
                ClarificationQuestion(
                    field="service_frequency",
                    question="期望的服务频次是哪种？",
                    default_value="每个工作日1次",
                    selection_mode="single",
                    options=["每个工作日1次", "每周2-3次", "每周1次深度服务", "单次专项服务"],
                    allow_custom=True,
                ),
                ClarificationQuestion(
                    field="service_inclusions",
                    question="报价需要包含哪些配套项？（可多选）",
                    default_value="含工具与清洁耗材",
                    selection_mode="multi",
                    options=["含工具与清洁耗材", "固定驻场人员名单", "支持周末/晚间错峰", "含增值税专用发票"],
                    allow_custom=True,
                ),
            ]
        )
    elif any(k in text for k in ("团建", "年会", "活动", "拓展", "会务")):
        candidates.extend(
            [
                ClarificationQuestion(
                    field="headcount_range",
                    question="本次活动预计参与人数规模？",
                    default_value="20-50人",
                    selection_mode="single",
                    options=["20人以内", "20-50人", "50-100人", "100人以上"],
                    allow_custom=True,
                ),
                ClarificationQuestion(
                    field="event_duration",
                    question="活动时长安排倾向于？",
                    default_value="一天往返",
                    selection_mode="single",
                    options=["半天（含一餐）", "一天往返", "两天一夜", "三天两夜"],
                    allow_custom=True,
                ),
                ClarificationQuestion(
                    field="event_preferences",
                    question="期望包含哪些核心环节？（可多选）",
                    default_value="户外拓展/运动",
                    selection_mode="multi",
                    options=["户外拓展/运动", "餐饮/晚宴策划", "大巴接送与住宿", "摄影摄像与物料"],
                    allow_custom=True,
                ),
            ]
        )
    elif transaction_type == TransactionType.CUSTOM_MANUFACTURING or "cnc" in lowered:
        candidates.extend(
            [
                ClarificationQuestion(
                    field="batch_scale",
                    question="本次加工或定制的预计批量是？",
                    default_value="小批量（10-100件）",
                    selection_mode="single",
                    options=["首版打样（1-5件）", "小批量（10-100件）", "中批量（100-1000件）", "大批量（1000件以上）"],
                    allow_custom=True,
                ),
                ClarificationQuestion(
                    field="quality_requirements",
                    question="工艺与质检方面有哪些重点要求？（可多选）",
                    default_value="常规公差±0.05mm",
                    selection_mode="multi",
                    options=["公差±0.01mm高精度", "常规公差±0.05mm", "需表面处理（氧化/喷砂/电镀）", "需提供材质与检测报告"],
                    allow_custom=True,
                ),
                ClarificationQuestion(
                    field="delivery_urgency",
                    question="期望的交货周期要求？",
                    default_value="标准（7-15天）",
                    selection_mode="single",
                    options=["加急（3-5天内）", "标准（7-15天）", "常规（15-30天）", "按排产协商"],
                    allow_custom=True,
                ),
            ]
        )
    elif transaction_type == TransactionType.RENTAL:
        candidates.extend(
            [
                ClarificationQuestion(
                    field="rental_terms",
                    question="期望了解哪些租期的报价？（可多选）",
                    default_value="半年与一年均获取报价",
                    selection_mode="multi",
                    options=["短期（1-3个月）", "半年（6个月）", "一年（12个月）", "长期（2年及以上）"],
                    allow_custom=True,
                ),
                ClarificationQuestion(
                    field="stock_policy",
                    question="对现货与交付速度的要求？",
                    default_value="优先现货（可接受1周调货）",
                    selection_mode="single",
                    options=["必须现货（3天内到场）", "优先现货（可接受1周调货）", "可接受按需排期"],
                    allow_custom=True,
                ),
                ClarificationQuestion(
                    field="commercial_terms",
                    question="发票与付款条款有哪些偏好？（可多选）",
                    default_value="含13%增值税专票",
                    selection_mode="multi",
                    options=["含13%增值税专票", "按月支付租金", "免押金或低押金", "含上门安装与维保"],
                    allow_custom=True,
                ),
            ]
        )
    elif transaction_type == TransactionType.SERVICE:
        candidates.extend(
            [
                ClarificationQuestion(
                    field="service_cycle",
                    question="期望的合作周期是？",
                    default_value="按月外包",
                    selection_mode="single",
                    options=["单次项目制", "按月外包", "按季/半年签约", "年度框架协议"],
                    allow_custom=True,
                ),
                ClarificationQuestion(
                    field="service_requirements",
                    question="重点关注哪些服务条款？（可多选）",
                    default_value="含税专票",
                    selection_mode="multi",
                    options=["含税专票", "明确SLA响应时效", "含耗材/差旅全包", "支持先试用/试运行"],
                    allow_custom=True,
                ),
                ClarificationQuestion(
                    field="start_timeline",
                    question="期望最快何时启动？",
                    default_value="1周内启动",
                    selection_mode="single",
                    options=["3天内启动", "1周内启动", "1个月内启动", "先比价暂不定时间"],
                    allow_custom=True,
                ),
            ]
        )
    else:
        candidates.extend(
            [
                ClarificationQuestion(
                    field="purchase_quantity",
                    question="本次预计采购规模大概是？",
                    default_value="小批量（5-20件）",
                    selection_mode="single",
                    options=["少量试单（1-5件）", "小批量（5-20件）", "中批量（20-100件）", "大批量（100件以上）"],
                    allow_custom=True,
                ),
                ClarificationQuestion(
                    field="delivery_urgency",
                    question="交货周期与现货要求？",
                    default_value="1-2周内交付即可",
                    selection_mode="single",
                    options=["必须现货（3天内发货）", "1-2周内交付即可", "可接受定制排产（2-4周）"],
                    allow_custom=True,
                ),
                ClarificationQuestion(
                    field="commercial_terms",
                    question="商务条款中重点关注哪些项？（可多选）",
                    default_value="含13%增值税专票",
                    selection_mode="multi",
                    options=["含13%增值税专票", "含送货上门与安装调试", "至少1年原厂质保", "支持账期/分期付款"],
                    allow_custom=True,
                ),
            ]
        )

    filtered = [q for q in candidates if q.field not in captured]
    return filtered[:MAX_CLARIFICATION_QUESTIONS]


def _slugify_field_id(label: str, existing_ids: set[str]) -> str:
    ascii_part = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
    base = ascii_part if ascii_part else "custom_" + hashlib.md5(label.encode("utf-8")).hexdigest()[:6]
    candidate = base
    idx = 2
    while candidate in existing_ids:
        candidate = f"{base}_{idx}"
        idx += 1
    return candidate


def _find_root_supplier_field_id(fields: list[FieldSpec]) -> str | None:
    for f in fields:
        if f.scope == FieldScope.SUPPLIER and not f.depends_on:
            return f.id
    return fields[0].id if fields else None


def _coerce_new_field_spec(
    raw: dict[str, Any] | FieldSpec,
    *,
    root_id: str | None,
    existing_ids: set[str],
    next_order: int,
) -> FieldSpec:
    if isinstance(raw, FieldSpec):
        return raw.model_copy(deep=True)
    label = str(raw.get("label") or raw.get("id") or "").strip()
    if not label:
        raise ValueError("edited_fields item must provide 'label' or 'id'")
    field_id = str(raw.get("id") or "").strip() or _slugify_field_id(label, existing_ids)
    scope_raw = raw.get("scope", FieldScope.OFFER)
    scope = scope_raw if isinstance(scope_raw, FieldScope) else FieldScope(str(scope_raw))
    priority_raw = raw.get("priority", FieldPriority.REQUIRED)
    priority = priority_raw if isinstance(priority_raw, FieldPriority) else FieldPriority(str(priority_raw))
    depends_on = raw.get("depends_on")
    if depends_on is None:
        depends_on = [root_id] if (root_id and field_id != root_id) else []
    else:
        depends_on = list(depends_on)
    return FieldSpec(
        id=field_id,
        label=label,
        scope=scope,
        priority=priority,
        value_type=raw.get("value_type", "string"),
        unit=raw.get("unit"),
        depends_on=depends_on,
        dimensions=dict(raw.get("dimensions") or {}),
        completion_hint=str(raw.get("completion_hint") or f"明确说明{label}"),
        question_hint=str(raw.get("question_hint") or f"请问关于「{label}」具体是如何约定或收费的？"),
        evidence_required=bool(raw.get("evidence_required", True)),
        order=int(raw.get("order", next_order)),
    )


def apply_edited_fields(
    spec: InquiryTaskSpec,
    edited_fields: list[dict[str, Any] | FieldSpec] | dict[str, Any] | None,
) -> InquiryTaskSpec:
    """Apply user field additions/removals/updates onto a copy of InquiryTaskSpec.

    Accepts three ergonomic formats so both UI chips and API callers work cleanly:
    1. Dict patch: ``{"add": [...], "remove": ["field_id"], "update": [...]}``
    2. Delta/toggle list: items containing ``"action"`` (``add|remove|update``)
       or ``"enabled"`` (``True|False``).
    3. Full target list: list of ``FieldSpec`` / ``dict`` without ``action`` or
       ``enabled`` flags, representing the user's kept + newly added fields.

    Preserves the root supplier qualification field and rewires any dangling
    ``depends_on`` references to the root so GoalLedger compilation stays valid.
    """
    if edited_fields is None:
        return spec.model_copy(deep=True)

    updated = spec.model_copy(deep=True)
    original_fields = list(updated.target_fields)
    by_id: dict[str, FieldSpec] = {f.id: f.model_copy(deep=True) for f in original_fields}
    root_id = _find_root_supplier_field_id(original_fields)
    root_field = by_id.get(root_id) if root_id else None

    def _next_order(current: list[FieldSpec]) -> int:
        return (max((f.order for f in current), default=0) + 10)

    def _update_existing(target: FieldSpec, patch: dict[str, Any]) -> None:
        for attr in ("label", "unit", "completion_hint", "question_hint", "value_type", "order", "evidence_required"):
            if attr in patch and patch[attr] is not None:
                setattr(target, attr, patch[attr])
        if "scope" in patch and patch["scope"] is not None:
            val = patch["scope"]
            target.scope = val if isinstance(val, FieldScope) else FieldScope(str(val))
        if "priority" in patch and patch["priority"] is not None:
            val = patch["priority"]
            target.priority = val if isinstance(val, FieldPriority) else FieldPriority(str(val))
        if "depends_on" in patch and patch["depends_on"] is not None:
            target.depends_on = list(patch["depends_on"])
        if "dimensions" in patch and patch["dimensions"] is not None:
            target.dimensions = dict(patch["dimensions"])

    if isinstance(edited_fields, dict):
        result_fields = [f.model_copy(deep=True) for f in original_fields]
        remove_ids = {str(fid) for fid in edited_fields.get("remove", []) if str(fid) != root_id}
        if remove_ids:
            result_fields = [f for f in result_fields if f.id not in remove_ids]
        existing_map = {f.id: f for f in result_fields}
        for item in edited_fields.get("update", []):
            if isinstance(item, dict) and item.get("id") in existing_map:
                _update_existing(existing_map[str(item["id"])], item)
        for item in edited_fields.get("add", []):
            existing_ids = {f.id for f in result_fields}
            item_id = item.id if isinstance(item, FieldSpec) else str(item.get("id") or "").strip()
            if item_id and item_id in existing_map:
                if isinstance(item, dict):
                    _update_existing(existing_map[item_id], item)
                continue
            new_field = _coerce_new_field_spec(
                item,
                root_id=root_id,
                existing_ids=existing_ids,
                next_order=_next_order(result_fields),
            )
            result_fields.append(new_field)
            existing_map[new_field.id] = new_field
    else:
        is_delta_mode = any(
            isinstance(item, dict) and ("action" in item or "enabled" in item)
            for item in edited_fields
        )
        if is_delta_mode:
            result_fields = [f.model_copy(deep=True) for f in original_fields]
            existing_map = {f.id: f for f in result_fields}
            for item in edited_fields:
                if isinstance(item, FieldSpec):
                    if item.id in existing_map:
                        idx = result_fields.index(existing_map[item.id])
                        result_fields[idx] = item.model_copy(deep=True)
                        existing_map[item.id] = result_fields[idx]
                    else:
                        copy_f = item.model_copy(deep=True)
                        result_fields.append(copy_f)
                        existing_map[copy_f.id] = copy_f
                    continue
                action = str(item.get("action") or "").strip().lower()
                enabled = item.get("enabled")
                item_id = str(item.get("id") or "").strip()
                if action == "remove" or enabled is False:
                    if item_id and item_id != root_id and item_id in existing_map:
                        result_fields = [f for f in result_fields if f.id != item_id]
                        existing_map.pop(item_id, None)
                    continue
                if item_id and item_id in existing_map:
                    _update_existing(existing_map[item_id], item)
                else:
                    new_field = _coerce_new_field_spec(
                        item,
                        root_id=root_id,
                        existing_ids={f.id for f in result_fields},
                        next_order=_next_order(result_fields),
                    )
                    result_fields.append(new_field)
                    existing_map[new_field.id] = new_field
        else:
            # Full replacement mode: caller supplied the desired list of chips.
            result_fields = []
            seen_ids: set[str] = set()
            for item in edited_fields:
                if isinstance(item, FieldSpec):
                    if item.id not in seen_ids:
                        result_fields.append(item.model_copy(deep=True))
                        seen_ids.add(item.id)
                    continue
                item_id = str(item.get("id") or "").strip()
                if item_id and item_id in by_id:
                    base_field = by_id[item_id].model_copy(deep=True)
                    _update_existing(base_field, item)
                    if base_field.id not in seen_ids:
                        result_fields.append(base_field)
                        seen_ids.add(base_field.id)
                else:
                    new_field = _coerce_new_field_spec(
                        item,
                        root_id=root_id,
                        existing_ids=seen_ids,
                        next_order=_next_order(result_fields),
                    )
                    result_fields.append(new_field)
                    seen_ids.add(new_field.id)

            # Guarantee a root supplier qualification field survives.
            has_root = any(f.scope == FieldScope.SUPPLIER and not f.depends_on for f in result_fields)
            if not has_root and root_field is not None:
                result_fields.insert(0, root_field.model_copy(deep=True))

    # Rewire any dangling depends_on references after removals.
    surviving_ids = {f.id for f in result_fields}
    active_root = _find_root_supplier_field_id(result_fields)
    for f in result_fields:
        if not f.depends_on:
            continue
        cleaned_deps = [dep for dep in f.depends_on if dep in surviving_ids and dep != f.id]
        if not cleaned_deps and active_root and f.id != active_root:
            cleaned_deps = [active_root]
        f.depends_on = list(dict.fromkeys(cleaned_deps))

    if not result_fields:
        raise ValueError("edited_fields cannot remove all target_fields")

    updated.target_fields = result_fields
    return updated


# 离线兜底开场白直接引用 subject label；这些动词前缀是给 AI 的指令而非采购标的，
# 不剥掉会拼出「想咨询一下外呼联系服务器机柜托管服务商…」这类生硬开场白。
# 负向前瞻保护采购名词头：外呼系统/外呼线路、联系人、找零/找平、问诊/问答/问题 不剥。
_INSTRUCTION_PREFIX_RE = re.compile(
    r"^(?:帮我找|帮我问|帮我联系|帮我|麻烦|劳驾|请问|打电话|电话联系|帮忙|问一下"
    r"|外呼(?![系线])|联系(?![人])|找(?![零平])|问(?![诊答卷题]))+"
)


def _universal_subject_label(text: str) -> str:
    label = re.sub(r"\s+", "", text)
    while True:
        stripped = _INSTRUCTION_PREFIX_RE.sub("", label, count=1)
        if stripped == label:
            break
        label = stripped
    label = label.lstrip("，,。；;：:")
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
            question_hint="你们这边能做这个吗？",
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
            field.question_hint = f"你们{field.label.replace('能否', '').replace('是否', '')}吗？"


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
        _clarification_from_llm(c)
        for c in draft.clarifications
    ][:MAX_CLARIFICATION_QUESTIONS]
    captured = dict(draft.constraints)
    captured.update(overrides)
    captured.pop("internal_budget", None)
    return spec, questions, captured


BASE_GUIDELINES_FILE = PROFILES_DIR / "_base_phone_guidelines.json"


def _load_base_guidelines() -> list[dict[str, Any]]:
    if not BASE_GUIDELINES_FILE.exists():
        return []
    raw = json.loads(BASE_GUIDELINES_FILE.read_text(encoding="utf-8"))
    items = raw.get("guidelines") or []
    return [dict(item) for item in items if isinstance(item, dict)]


def merge_base_guidelines(raw: dict[str, Any]) -> dict[str, Any]:
    """Merge shared universal phone guidelines when a profile opts in via inherit_base_guidelines.

    Base guidelines come first in declared order; an industry guideline with the same ``id``
    replaces the base entry in-place without duplicating ``id``; new industry ``id``s are appended.
    """
    prompt_cfg = raw.get("prompt_config")
    if not isinstance(prompt_cfg, dict) or not prompt_cfg.get("inherit_base_guidelines"):
        return raw

    base_items = _load_base_guidelines()
    if not base_items:
        return raw

    industry_items = [dict(g) for g in (prompt_cfg.get("guidelines") or []) if isinstance(g, dict)]
    merged: list[dict[str, Any]] = [dict(g) for g in base_items]
    index_by_id = {g.get("id"): idx for idx, g in enumerate(merged) if g.get("id")}
    for item in industry_items:
        gid = item.get("id")
        if gid and gid in index_by_id:
            merged[index_by_id[gid]] = item
        else:
            if gid:
                index_by_id[gid] = len(merged)
            merged.append(item)

    result = dict(raw)
    new_prompt_cfg = dict(prompt_cfg)
    new_prompt_cfg["guidelines"] = merged
    result["prompt_config"] = new_prompt_cfg
    return result


def load_profile_from_path(profile_path: str | Path) -> InquiryTaskSpec:
    path = Path(profile_path)
    if not path.exists():
        raise FileNotFoundError(f"Unknown inquiry profile path: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    return InquiryTaskSpec.model_validate(merge_base_guidelines(raw))


def load_profile(profile_id: str) -> InquiryTaskSpec:
    if not profile_id or profile_id.startswith("_"):
        raise FileNotFoundError(f"Unknown inquiry profile: {profile_id}")
    path = PROFILES_DIR / f"{profile_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Unknown inquiry profile: {profile_id}")
    return load_profile_from_path(path)


PROFILE_DISPLAY_ORDER = (
    "plc_replacement",
    "spider_robot_bracket",
    "workstation_rental_dual",
    "workstation_rental",
)


def list_profiles() -> list[InquiryTaskSpec]:
    """Load all inquiry profiles from services/task/profiles/, PLC first."""
    found: dict[str, InquiryTaskSpec] = {}
    for path in sorted(PROFILES_DIR.glob("*.json")):
        if path.name.startswith("_"):
            continue
        try:
            spec = load_profile_from_path(path)
            found[spec.profile_id] = spec
        except Exception:  # noqa: BLE001 — skip malformed extra profile files
            continue
    ordered: list[InquiryTaskSpec] = []
    for pid in PROFILE_DISPLAY_ORDER:
        if pid in found:
            ordered.append(found.pop(pid))
    for pid in sorted(found):
        ordered.append(found[pid])
    return ordered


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

    if spec.profile_id not in ("workstation_rental", "workstation_rental_dual"):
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
                selection_mode="single",
                options=["深圳", "广州", "上海", "北京"],
                allow_custom=True,
            )
        )

    # 2. Rental terms
    terms: list[int] = []
    if "月租" in text or "按月租" in text or "1个月" in text:
        terms.append(1)
    if "半年" in text or "6个月" in text or "六个月" in text:
        terms.append(6)
    if "一年" in text or "12个月" in text or "十二个月" in text or "年租" in text:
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
                question="租期是半年、一年都要问，还是只问其中一种？（可多选）",
                default_value="半年与一年均获取报价",
                selection_mode="multi",
                options=["按月租（1个月起）", "半年（6个月）", "一年（12个月）", "两年及以上"],
                allow_custom=True,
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
                selection_mode="single",
                options=[
                    "必须现货（硬性要求）",
                    "优先现货（可接受3-7天调货）",
                    "可接受按需采购/组装（1-2周）",
                ],
                allow_custom=True,
            )
        )

    # Keep explicit answers (including keys outside the rules above) for multi-round merges.
    captured.update(overrides)
    return captured, questions


_SURNAME_RE = re.compile(
    r"(?:我姓|本人姓|联系人[：:\s]*)([\u4e00-\u9fff])(?:先生|女士|总|工|经理)?"
)


def _apply_persona_from_text(spec: InquiryTaskSpec, text: str) -> None:
    """从用户原文轻量提取联系人姓氏等人设信息，写入 buyer_facts（固定模板与通用解析共用）。"""
    clean = (text or "").strip()
    if not clean:
        return
    m = _SURNAME_RE.search(clean)
    if not m:
        return
    surname = m.group(1).strip()
    if not surname:
        return
    from services.task.schemas.buyer_facts import BuyerFacts

    if spec.buyer_facts is None:
        spec.buyer_facts = BuyerFacts(caller_surname=surname)
    else:
        spec.buyer_facts.caller_surname = surname


def parse_requirement(
    user_text: str,
    *,
    profile_id: str = "workstation_rental",
    user_overrides: dict[str, Any] | None = None,
    edited_fields: list[dict[str, Any] | FieldSpec] | dict[str, Any] | None = None,
) -> IntakeResult:
    """Parse natural-language user request into InquiryTaskSpec + minimal critical clarifications."""
    spec = load_profile(profile_id)
    text = (user_text or "").strip()
    overrides = dict(user_overrides or {})
    _apply_internal_overrides(spec, overrides)
    _apply_persona_from_text(spec, text)
    captured, questions = _offline_clarify(spec, text, overrides)
    if edited_fields is not None:
        spec = apply_edited_fields(spec, edited_fields)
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
    edited_fields: list[dict[str, Any] | FieldSpec] | dict[str, Any] | None = None,
) -> IntakeResult:
    """Merge user answers (and an optional free-text follow-up / field edits) into an existing intake.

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

    if result.spec.profile_id == "universal":
        spec = result.spec.model_copy(deep=True)
        local_overrides = dict(overrides)
        _apply_internal_overrides(spec, local_overrides)
        city_match = _CITY_PATTERN.search(merged_text)
        if city_match and "delivery_city" not in local_overrides and "delivery_city" not in spec.constraints:
            local_overrides["delivery_city"] = city_match.group(1)
        spec.constraints.update(local_overrides)
        if edited_fields is not None:
            spec = apply_edited_fields(spec, edited_fields)
        captured = dict(local_overrides)
        captured.pop("internal_budget", None)
        remaining = [
            q for q in result.clarification_questions if q.field not in captured
        ]
        if not remaining and result.parser_source == "offline":
            remaining = _build_universal_clarifications(
                merged_text, spec.transaction_type, captured
            )
        return IntakeResult(
            spec=spec,
            clarification_questions=remaining[:MAX_CLARIFICATION_QUESTIONS],
            captured_constraints=captured,
            parser_source=result.parser_source,
            rounds=result.rounds
            + [
                IntakeRound(
                    user_text=follow_up,
                    parser_source=result.parser_source,
                    resolved_fields=sorted(answers),
                )
            ],
            matched_profile=result.matched_profile,
        )

    merged = parse_requirement(
        merged_text, profile_id=result.spec.profile_id, user_overrides=overrides
    )
    # Preserve any prior target_fields customizations, then apply new edited_fields if supplied.
    if result.spec.target_fields != load_profile(result.spec.profile_id).target_fields:
        merged.spec.target_fields = [f.model_copy(deep=True) for f in result.spec.target_fields]
    if edited_fields is not None:
        merged.spec = apply_edited_fields(merged.spec, edited_fields)
    merged.matched_profile = result.matched_profile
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
        " 个，按对报价影响从大到小排序，每个必须提供 3~4 个精选选项\n"
        '    {"field": "字段id", "question": "口语化的中文澄清问题", '
        '"selection_mode": "single|multi", '
        '"options": ["精选选项1", "精选选项2", "精选选项3"], '
        '"default_value": "未回答时的默认口径", "allow_custom": true}\n'
        "  ]\n"
        "}\n"
        "规则：\n"
        f"1. clarifications 数量 ≤ {MAX_CLARIFICATION_QUESTIONS}；\n"
        "2. constraints 只填用户文本能确定的字段，禁止编造；\n"
        "3. internal_budget 属于敏感内部信息，只在用户明说时输出，绝不下发给供应商；\n"
        "4. clarifications 的 question 和 options 必须简短口语（如「需要专票」而非「需要开具13%增值税专用发票」），禁用「贵司/烦请/相应」。"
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
    edited_fields: list[dict[str, Any] | FieldSpec] | dict[str, Any] | None = None,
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
            text,
            profile_id=profile_id,
            user_overrides=user_overrides,
            edited_fields=edited_fields,
        )

    overrides = dict(user_overrides or {})
    _apply_internal_overrides(spec, overrides)

    llm_constraints = dict(draft.constraints)
    llm_constraints.update(overrides)
    if draft.internal_budget is not None:
        spec.internal_budget = draft.internal_budget

    captured, offline_questions = _offline_clarify(spec, text, llm_constraints)
    if edited_fields is not None:
        spec = apply_edited_fields(spec, edited_fields)

    questions = [
        _clarification_from_llm(c)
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


def render_persona_markdown(
    spec: InquiryTaskSpec,
    *,
    style_pack: str = "spoken_base",
    clean_mode: str = "none",
) -> str:
    """把 InquiryTaskSpec 渲染为云蝠规范的热插拔 Markdown 人设文档。"""
    persona_id = spec.profile_id or spec.task_id or "custom_persona"
    identity = (spec.buyer_identity or "业务专员").strip()
    objective = (spec.objective or "").strip()
    subjects = [
        f"{s.label}" + (
            f"（{'、'.join(str(v).strip() for v in (s.requirements or {}).values() if str(v).strip() and str(v).strip() not in s.label)}）"
            if any(str(v).strip() and str(v).strip() not in s.label for v in (s.requirements or {}).values())
            else ""
        )
        for s in (spec.subjects or [])[:4]
    ]
    opening = (getattr(spec.prompt_config, "opening_template", "") or "").strip()
    if not opening:
        opening = "你好，请问是{{supplier_short}}吗？"
    else:
        opening = opening.replace("{supplier_short}", "{{supplier_short}}").replace("{supplier_name}", "{{supplier_short}}")

    field_labels = [f.label for f in (spec.target_fields or [])[:6] if getattr(f, "label", "")]
    facts = spec.buyer_facts
    fact_lines: list[str] = []
    if facts is not None:
        for label, val in (
            ("需求台数/数量", facts.quantity),
            ("租期/合作计划", facts.rental_plan),
            ("到位/交期时间", facts.need_by),
            ("具体用途", facts.usage),
            ("规格底线", facts.spec_floor),
            ("交付与开票", facts.delivery_invoice),
            ("备注", facts.notes),
        ):
            if val and str(val).strip():
                fact_lines.append(f"- {label}：{str(val).strip()}")
    if not fact_lines:
        fact_lines.append("- 具体需求细节可在对方问起时按已确认背景如实说明，其余交由同事后续跟进。")

    guardrails = getattr(spec, "guardrails", None)
    guardrail_lines: list[str] = []
    if guardrails is None or not getattr(guardrails, "allow_budget_disclosure", False):
        guardrail_lines.append("- 绝不透露内部预算上限或其他家报价。")
    if guardrails is None or not getattr(guardrails, "allow_order_commitment", False):
        guardrail_lines.append("- 绝不口头承诺下单，均走正式流程。")
    if guardrails is None or not getattr(guardrails, "allow_payment_commitment", False):
        guardrail_lines.append("- 绝不口头承诺定金或打款。")
    guardrail_lines.append("- 未知信息、技术超纲细节与未提供的手机号/微信号绝不编造，交由同事后续确认。")

    parts = [
        "---",
        f"persona_id: {persona_id}",
        f"style_pack: {style_pack}",
        f"clean_mode: {clean_mode}",
        "---",
        "",
        "## 个人与公司背景",
        f"- 身份：{identity}",
        f"- 本次任务：{objective}",
    ]
    if subjects:
        parts.append(f"- 涉及标的：{'；'.join(subjects)}")
    parts.extend([
        "",
        "## 目标设定与业务流程",
        f"1. **开场定位**：「{opening}」确认接通后一句话说清来意。",
        f"2. **核心摸底**：围绕「{'、'.join(field_labels) if field_labels else objective[:24]}」自然推进，对方问起再展开我方底牌。",
        "3. **目标动作**：拿到核心信息后，顺势约定加微信或后续书面资料对接。",
        "4. **结束语**：确认完毕或对方表示忙/无合作可能时，礼貌道谢并说「再见」挂断。",
        "",
        "## 我方已知底牌",
        *fact_lines,
        "",
        "## 沟通边界与防幻觉",
        *guardrail_lines,
    ])
    return "\n".join(parts).strip() + "\n"


def parse_persona_markdown(md_text: str) -> dict[str, Any]:
    """解析云蝠规范或自定义热插拔 Markdown 人设文档。"""
    text = (md_text or "").strip()
    meta: dict[str, str] = {
        "persona_id": "custom_persona",
        "style_pack": "spoken_base",
        "clean_mode": "none",
    }
    body = text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            for line in parts[1].splitlines():
                if ":" in line:
                    k, _, v = line.partition(":")
                    k, v = k.strip(), v.strip().strip("'\"")
                    if k:
                        meta[k] = v
            body = parts[2].strip()

    sections: dict[str, str] = {}
    cur_heading: str | None = None
    cur_lines: list[str] = []
    for line in body.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            if cur_heading is not None:
                sections[cur_heading] = "\n".join(cur_lines).strip()
            cur_heading = m.group(1).strip()
            cur_lines = []
        elif cur_heading is not None:
            cur_lines.append(line)
    if cur_heading is not None:
        sections[cur_heading] = "\n".join(cur_lines).strip()

    # 提取开场白：优先 ### 开场定位 下一行，其次 **开场定位** 引号内容
    opening_template = ""
    m_open_sub = re.search(r"###\s*开场定位\s*\n+([^\n#]+)", body)
    if m_open_sub:
        opening_template = m_open_sub.group(1).strip().strip("「」\"“”")
    else:
        m_open_inline = re.search(r"开场定位[^「\n]*[「“\"]([^」”\"\n]+)[」”\"]", body)
        if m_open_inline:
            opening_template = m_open_inline.group(1).strip()

    return {
        "persona_id": meta["persona_id"],
        "style_pack": meta["style_pack"],
        "clean_mode": meta["clean_mode"],
        "opening_template": opening_template,
        "sections": sections,
        "body": body,
    }


def parse_requirement_universal(
    user_text: str,
    *,
    mode: Literal["live", "offline"] = "offline",
    user_overrides: dict[str, Any] | None = None,
    edited_fields: list[dict[str, Any] | FieldSpec] | dict[str, Any] | None = None,
    llm_complete: LLMComplete | None = None,
    fallback_to_template: bool = True,
) -> IntakeResult:
    """Cross-industry intake: tuned profiles win, unknown industries get compiled.

    - Profile hit (`workstation_rental` / `workstation_rental_dual`) → deterministic
      M1 intake, `matched_profile` set, no LLM call, 0-token.（阶段 6.6：
      equipment_purchase 跨行业 profile 已删除。）
    - Miss + `mode="offline"` → deterministic generic template spec (still
      GoalLedger-runnable) + structured option-card clarifications, `matched_profile=None`.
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
        result = parse_requirement(
            text,
            profile_id=profile_id,
            user_overrides=overrides,
            edited_fields=edited_fields,
        )
        result.matched_profile = profile_id
        return result

    if mode == "offline":
        spec, captured = _compile_universal_template(text, overrides)
        _apply_persona_from_text(spec, text)
        if edited_fields is not None:
            spec = apply_edited_fields(spec, edited_fields)
        questions = _build_universal_clarifications(
            text, spec.transaction_type, captured
        )
        return IntakeResult(
            spec=spec,
            clarification_questions=questions,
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
            _apply_persona_from_text(spec, text)
        except (LLMIntakeError, SpecValidationError) as exc:
            feedback = str(exc)[:600]
            last_error = exc
            continue
        if edited_fields is not None:
            spec = apply_edited_fields(spec, edited_fields)
        if not questions:
            questions = _build_universal_clarifications(
                text, spec.transaction_type, captured
            )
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
    if edited_fields is not None:
        spec = apply_edited_fields(spec, edited_fields)
    questions = _build_universal_clarifications(
        text, spec.transaction_type, captured
    )
    return IntakeResult(
        spec=spec,
        clarification_questions=questions,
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


# ---------------------------------------------------------------------------
# CCGPT P1: Automatic ASR hotword extraction from task specs
# ---------------------------------------------------------------------------

_HOTWORD_SPLIT_RE = re.compile(r"[,，;；、/|()（）:：。！？!?\s]+")
_HOTWORD_STRIP_CHARS = ".,，;；、/|()（）:：。！？!?\"'“”‘’[]【】"
_HOTWORD_COMPOUND_MODEL_RE = re.compile(
    r"\b(?:RTX|GTX|Tesla|Quadro)\s*\d{3,4}(?:\s*(?:Ti|Super|Pro|Ada))?\b"
    r"|\bS7-\d{3,4}(?:\s+[A-Za-z0-9]+)?\b"
    r"|\b[A-Z]{2,6}\d{2,4}(?:\s+[A-Za-z0-9]+)?\b",
    re.IGNORECASE,
)
_HOTWORD_STOP_WORDS = frozenset(
    {
        "的", "了", "有", "是", "在", "和", "与", "或", "及", "等", "吗", "呢", "啊",
        "把", "被", "给", "到", "从", "为", "要", "会", "能", "可以", "有没有",
        "需要", "请问", "您好", "你好", "价格", "报价", "情况", "信息", "要求",
    }
)


def _spec_attr(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _collect_hotword_texts(value: Any, out: list[str]) -> None:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            out.append(stripped)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            _collect_hotword_texts(item, out)
    elif isinstance(value, dict):
        for item in value.values():
            _collect_hotword_texts(item, out)


def _normalize_hotword_token(raw: str) -> str:
    token = raw.strip().strip(_HOTWORD_STRIP_CHARS).strip()
    if len(token) < 2:
        return ""
    if token.casefold() in _HOTWORD_STOP_WORDS:
        return ""
    if not any(ch.isalnum() or "\u4e00" <= ch <= "\u9fff" for ch in token):
        return ""
    return token


def extract_asr_hotwords(task_spec: Any, *, max_words: int = 100) -> list[str]:
    """Extract deduplicated, cleaned ASR hotwords from InquiryTaskSpec / CallTaskSpec / dict."""
    limit = max(0, int(max_words))
    if limit == 0 or task_spec is None:
        return []

    raw_texts: list[str] = []

    supplier_name = _spec_attr(_spec_attr(task_spec, "supplier"), "name")
    if isinstance(supplier_name, str) and supplier_name.strip():
        _collect_hotword_texts(supplier_name, raw_texts)

    constraints = _spec_attr(task_spec, "constraints")
    if isinstance(constraints, dict):
        _collect_hotword_texts(constraints.get("brand_scope"), raw_texts)
        discovery = constraints.get("discovery")
        if isinstance(discovery, dict):
            _collect_hotword_texts(discovery.get("brand_keywords"), raw_texts)
        _collect_hotword_texts(constraints.get("scene_word"), raw_texts)

    subjects = _spec_attr(task_spec, "subjects") or []
    for subj in subjects:
        _collect_hotword_texts(_spec_attr(subj, "reference_models"), raw_texts)
        _collect_hotword_texts(_spec_attr(subj, "label"), raw_texts)
        _collect_hotword_texts(_spec_attr(subj, "requirements"), raw_texts)

    target_fields = _spec_attr(task_spec, "target_fields") or []
    for field in target_fields:
        _collect_hotword_texts(_spec_attr(field, "label"), raw_texts)

    result: list[str] = []
    seen: set[str] = set()

    def _add(candidate: str) -> None:
        if len(result) >= limit:
            return
        token = _normalize_hotword_token(candidate)
        if not token:
            return
        key = token.casefold()
        if key in seen:
            return
        seen.add(key)
        result.append(token)

    if isinstance(supplier_name, str) and supplier_name.strip():
        _add(supplier_name.strip())

    for text in raw_texts:
        if len(result) >= limit:
            break
        # Preserve compound model phrases (e.g. "RTX 4070", "S7-1200 G2") before splitting.
        for match in _HOTWORD_COMPOUND_MODEL_RE.findall(text):
            _add(match)
        cleaned_whole = _normalize_hotword_token(text)
        if cleaned_whole and not _HOTWORD_SPLIT_RE.search(cleaned_whole):
            _add(cleaned_whole)
            continue
        for part in _HOTWORD_SPLIT_RE.split(text):
            _add(part)

    return result[:limit]
