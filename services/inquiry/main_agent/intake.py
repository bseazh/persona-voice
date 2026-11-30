"""Agent A requirement intake: deterministic offline parsing + optional LLM clarification (M4/T1.4).

Offline parsing stays the default so 0-token unit tests remain deterministic. The LLM
parser is opt-in via `parse_requirement_llm`, accepts any free-text requirement, and
falls back to the offline parser on client or payload failure unless
`fallback_to_offline=False`.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from services.inquiry.schemas import InquiryTaskSpec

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


class LLMIntakeError(ValueError):
    """LLM intake failed (client error / invalid payload) and fallback was disabled."""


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
