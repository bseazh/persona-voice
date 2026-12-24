"""通话自评与防自嗨 A–F 质检引擎（FR-018 / CCGPT P3）。

核心能力：
1. ``format_tagged_transcript``：将对话轮次严格标注为 ``<AI>`` / ``<CUSTOMER>`` / ``<SEAT>``。
2. ``sanitize_tags``：标签硬截断（去空白、去重、最多 3 个、每个最多 4 字）。
3. ``evaluate_call_qa``：前置过滤（零 LLM 消耗）+ 仅看 ``<CUSTOMER>`` 的防自嗨
   ``A > B > C > D > E > F`` 质检，支持注入 ``llm_fn`` 或完全离线确定性运行。
4. ``score_call``：多维雷达图打分（opening / goal_coverage / spoken_conciseness /
   interruption_control / hallucination_safety），无逐字稿时不伪造分数。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from services.conversation.archive import NOT_IMPLEMENTED

STATUS_NOT_IMPLEMENTED = "not_implemented"
STATUS_MISSING_TRANSCRIPT = "missing_transcript"
STATUS_OK = "ok"

IntentGrade = Literal["A", "B", "C", "D", "E", "F"]
VALID_GRADES: tuple[IntentGrade, ...] = ("A", "B", "C", "D", "E", "F")

_AI_SPEAKERS = frozenset({"agent", "ai", "assistant"})
_CUSTOMER_SPEAKERS = frozenset({"supplier", "customer", "user"})
_SEAT_SPEAKERS = frozenset({"seat", "human_seat"})

_GRADE_A_PATTERNS: tuple[str, ...] = (
    "加微信",
    "加我微信",
    "加你微信",
    "加一下微信",
    "微信发",
    "发我微信",
    "微信聊",
    "发我报价",
    "发报价",
    "发个报价",
    "发资料",
    "发一下方案",
    "发方案",
    "约个时间",
    "安排报价",
    "可以报价",
    "给我报价",
    "留个微信",
)
_GRADE_A_NEGATIONS: tuple[str, ...] = (
    "不用加微信",
    "别加微信",
    "不要加微信",
    "不加微信",
    "不需要报价",
    "不用发报价",
    "别发报价",
)
_GRADE_B_PATTERNS: tuple[str, ...] = (
    "大概有做",
    "介绍一下",
    "具体要求",
    "什么配置",
    "怎么收费",
    "多少钱",
    "什么价格",
    "什么型号",
    "租多久",
    "了解一下",
    "说说看",
    "有做",
    "做的",
    "先发来看看",
    "找技术同事确认",
    "可以聊聊",
    "要几台",
)
_GRADE_C_PATTERNS: tuple[str, ...] = (
    "不用了",
    "不需要",
    "没兴趣",
    "不感兴趣",
    "不做",
    "没有需求",
    "暂不考虑",
    "不租",
    "不用谢谢",
    "没需要",
)
_GRADE_D_PATTERNS: tuple[str, ...] = (
    "在开会",
    "开会",
    "在忙",
    "很忙",
    "不方便",
    "开车",
    "晚点再说",
    "回头再打",
    "过会打",
    "待会儿",
    "先挂了",
    "稍后联系",
)
_GRADE_E_PATTERNS: tuple[str, ...] = (
    "骚扰电话",
    "滚",
    "报警",
    "投诉",
    "别再打",
    "拉黑",
    "神经病",
    "有病",
    "骗子",
    "烦死了",
)
_GRADE_F_PATTERNS: tuple[str, ...] = (
    "打错了",
    "不是本人",
    "空号",
    "关机",
    "语音信箱",
    "智能助理",
    "来电助理",
)

_DEFAULT_GRADE_TAGS: dict[IntentGrade, list[str]] = {
    "A": ["高意向", "同意微信"],
    "B": ["中意向", "可跟进"],
    "C": ["无意向", "明确拒绝"],
    "D": ["忙碌中", "待回访"],
    "E": ["明确反感", "高风险"],
    "F": ["无效通话"],
}


@dataclass(frozen=True)
class QaReport:
    """单通电话的防自嗨 A–F 客户意向质检报告。"""

    call_id: str
    grade: IntentGrade
    tags: list[str]
    reason_summary: str
    extracted_fields: dict[str, Any]
    skipped_by_filter: bool
    filter_reason: str
    raw_source: str


@dataclass(frozen=True)
class CallScore:
    """一通电话的自评结果。

    - ``call_id``：通话编号（= consult_sessions.id）
    - ``status``：``ok`` / ``missing_transcript`` / ``not_implemented``
    - ``reason``：状态说明
    - ``dimensions``：分项得分（0~100）
    - ``notes``：文字说明
    - ``total_score``：综合得分（0~100，默认 0.0 保持向后兼容）
    - ``qa_grade``：A–F 意向等级（默认空字符串保持向后兼容）
    """

    call_id: str
    status: str
    reason: str
    dimensions: dict[str, float] = field(default_factory=dict)
    notes: str = ""
    total_score: float = 0.0
    qa_grade: str = ""


def _turn_speaker(turn: dict[str, Any]) -> str:
    raw = turn.get("speaker") or turn.get("role") or ""
    return str(raw).strip().lower()


def _turn_text(turn: dict[str, Any]) -> str:
    raw = turn.get("text") if turn.get("text") is not None else turn.get("content", "")
    return str(raw).strip()


def format_tagged_transcript(turns: list[dict[str, Any]]) -> str:
    """将对话轮次标注为 ``<AI>`` / ``<CUSTOMER>`` / ``<SEAT>`` 行序列。"""
    lines: list[str] = []
    for turn in turns or []:
        if not isinstance(turn, dict):
            continue
        text = _turn_text(turn)
        if not text:
            continue
        speaker = _turn_speaker(turn)
        if speaker in _AI_SPEAKERS:
            tag = "AI"
        elif speaker in _CUSTOMER_SPEAKERS:
            tag = "CUSTOMER"
        elif speaker in _SEAT_SPEAKERS:
            tag = "SEAT"
        else:
            tag = "CUSTOMER"
        lines.append(f"<{tag}>{text}</{tag}>")
    return "\n".join(lines)


def sanitize_tags(
    raw_tags: list[str] | Any,
    *,
    max_tags: int = 3,
    max_chars: int = 4,
) -> list[str]:
    """清洗并硬截断标签：去空白、去重、最多 ``max_tags`` 个、每个最多 ``max_chars`` 字。"""
    if not isinstance(raw_tags, (list, tuple)):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in raw_tags:
        if item is None:
            continue
        cleaned = re.sub(r"\s+", "", str(item))
        if not cleaned:
            continue
        truncated = cleaned[:max_chars]
        if truncated in seen:
            continue
        seen.add(truncated)
        result.append(truncated)
        if len(result) >= max_tags:
            break
    return result


def _count_effective_turns(turns: list[dict[str, Any]]) -> int:
    count = 0
    for turn in turns or []:
        if not isinstance(turn, dict):
            continue
        if not _turn_text(turn):
            continue
        speaker = _turn_speaker(turn)
        if speaker in _AI_SPEAKERS or speaker in _CUSTOMER_SPEAKERS or not speaker:
            count += 1
    return count


def _empty_schema_fields(extraction_schema: dict[str, str] | None) -> dict[str, Any]:
    if not extraction_schema:
        return {}
    return {key: None for key in extraction_schema}


def _normalize_grade(raw_grade: Any, default_grade: IntentGrade) -> IntentGrade:
    if isinstance(raw_grade, str):
        candidate = raw_grade.strip().upper()
        if candidate in VALID_GRADES:
            return candidate  # type: ignore[return-value]
    return default_grade


def _build_qa_prompt(
    tagged_transcript: str,
    extraction_schema: dict[str, str] | None,
) -> str:
    schema_block = ""
    if extraction_schema:
        schema_lines = [f'- "{k}": {v}' for k, v in extraction_schema.items()]
        schema_block = (
            "\n需要从客户原话中抽取的字段（未提及填 null）：\n"
            + "\n".join(schema_lines)
            + "\n"
        )
    return (
        "你是企业外呼质检专家。请严格根据下方带标签的通话逐字稿判定客户意向等级。\n"
        "【核心铁律（防自嗨）】：\n"
        "1. 只允许依据 <CUSTOMER> 标签内的客户原话进行判级与字段抽取。\n"
        "2. 必须完全忽略 <AI> 与 <SEAT> 标签内的主动邀约、加微信、发报价等话术，严禁因 AI 提及加微信而误判为 A/B。\n"
        "3. 当客户原话同时命中多个等级特征时，严格按优先级 A > B > C > D > E > F 判定。\n"
        "4. tags 最多 3 个短标签，每个不超过 4 个字。\n"
        f"{schema_block}\n"
        "通话逐字稿：\n"
        f"{tagged_transcript}\n\n"
        "请仅输出 JSON："
        '{"grade":"A|B|C|D|E|F","tags":["标签1"],"reason_summary":"一句话原因","extracted_fields":{}}'
    )


def _parse_llm_json(raw: str) -> dict[str, Any]:
    text = str(raw or "").strip()
    if not text:
        return {}
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1)
    else:
        brace = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if brace:
            text = brace.group(0)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _extract_customer_utterances(turns: list[dict[str, Any]]) -> list[str]:
    utterances: list[str] = []
    for turn in turns or []:
        if not isinstance(turn, dict):
            continue
        speaker = _turn_speaker(turn)
        if speaker in _CUSTOMER_SPEAKERS:
            text = _turn_text(turn)
            if text:
                utterances.append(text)
    return utterances


def _has_grade_a_intent(utterances: list[str]) -> bool:
    for text in utterances:
        if any(neg in text for neg in _GRADE_A_NEGATIONS):
            continue
        if any(pat in text for pat in _GRADE_A_PATTERNS):
            return True
    return False


def _deterministic_classify(
    customer_utterances: list[str],
    default_grade: IntentGrade,
) -> tuple[IntentGrade, list[str], str]:
    if not customer_utterances:
        return (
            default_grade,
            sanitize_tags(_DEFAULT_GRADE_TAGS[default_grade]),
            "未检测到有效客户原话，按默认等级兜底。",
        )

    joined = " ".join(customer_utterances)
    if _has_grade_a_intent(customer_utterances):
        return (
            "A",
            sanitize_tags(["高意向", "同意微信"]),
            "客户原话明确同意加微信或接收报价，判定 A 级高意向。",
        )
    if any(pat in joined for pat in _GRADE_B_PATTERNS):
        return (
            "B",
            sanitize_tags(["中意向", "询问细节"]),
            "客户原话表达业务匹配并询问具体要求，判定 B 级中意向。",
        )
    if any(pat in joined for pat in _GRADE_C_PATTERNS):
        return (
            "C",
            sanitize_tags(["无意向", "明确拒绝"]),
            "客户原话明确表示无需服务或无兴趣，判定 C 级无意向。",
        )
    if any(pat in joined for pat in _GRADE_D_PATTERNS):
        return (
            "D",
            sanitize_tags(["忙碌中", "待回访"]),
            "客户原话表示正在开会或不便接听，判定 D 级待回访。",
        )
    if any(pat in joined for pat in _GRADE_E_PATTERNS):
        return (
            "E",
            sanitize_tags(["明确反感", "投诉风险"]),
            "客户原话出现明显反感或投诉倾向，判定 E 级反感。",
        )
    if any(pat in joined for pat in _GRADE_F_PATTERNS):
        return (
            "F",
            sanitize_tags(["无效号码"]),
            "客户原话显示为空号、打错或智能助理，判定 F 级无效。",
        )
    return (
        default_grade,
        sanitize_tags(_DEFAULT_GRADE_TAGS[default_grade]),
        f"客户原话未命中明确意向特征，回落默认等级 {default_grade}。",
    )


def _deterministic_extract_fields(
    customer_utterances: list[str],
    extraction_schema: dict[str, str] | None,
) -> dict[str, Any]:
    if not extraction_schema:
        return {}
    joined = " ".join(customer_utterances)
    extracted: dict[str, Any] = {}
    for key in extraction_schema:
        key_lower = key.lower()
        val: Any = None
        if "wechat" in key_lower:
            if _has_grade_a_intent(customer_utterances):
                val = True
            elif any(neg in joined for neg in _GRADE_A_NEGATIONS):
                val = False
        elif "price" in key_lower or "quote" in key_lower or "budget" in key_lower:
            m = re.search(r"(\d+(?:\.\d+)?)\s*(?:元|块|万)", joined)
            if m:
                val = m.group(0)
        elif "gpu" in key_lower or "model" in key_lower:
            m = re.search(r"\b(4090|4080|3090|A100|H100|H800|L40S?|RTX\s*\d+)\b", joined, flags=re.IGNORECASE)
            if m:
                val = m.group(1)
        elif "phone" in key_lower:
            m = re.search(r"1[3-9]\d{9}", joined)
            if m:
                val = m.group(0)
        extracted[key] = val
    return extracted


def evaluate_call_qa(
    call_id: str,
    turns: list[dict[str, Any]],
    *,
    duration_s: float,
    pre_disposition: str | None = None,
    extraction_schema: dict[str, str] | None = None,
    default_grade: IntentGrade = "C",
    llm_fn: Callable[[str], str] | None = None,
) -> QaReport:
    """防自嗨 A–F 质检入口：先执行前置过滤（0 LLM 消耗），再仅基于 ``<CUSTOMER>`` 判级。"""
    safe_default = _normalize_grade(default_grade, "C")
    pre_disp = str(pre_disposition or "").strip()
    pre_disp_upper = pre_disp.upper()

    # 1. 前置处置 F_ 过滤（最高优先，0 次调用 llm_fn）
    if pre_disp_upper.startswith("F_"):
        tag = "小助理" if "assistant" in pre_disp.lower() else "无效通话"
        return QaReport(
            call_id=call_id,
            grade="F",
            tags=sanitize_tags([tag]),
            reason_summary=f"前置处置 {pre_disp} 直接判定 F 级，跳过 LLM 质检。",
            extracted_fields=_empty_schema_fields(extraction_schema),
            skipped_by_filter=True,
            filter_reason="pre_disposition_f",
            raw_source="filter",
        )

    # 2. 前置处置 E_ 过滤（0 次调用 llm_fn）
    if pre_disp_upper.startswith("E_"):
        return QaReport(
            call_id=call_id,
            grade="E",
            tags=sanitize_tags(["明确反感"]),
            reason_summary=f"前置处置 {pre_disp} 直接判定 E 级，跳过 LLM 质检。",
            extracted_fields=_empty_schema_fields(extraction_schema),
            skipped_by_filter=True,
            filter_reason="pre_disposition_e",
            raw_source="filter",
        )

    # 3. 短通话 / 极少轮次过滤（0 次调用 llm_fn）
    effective_turns = _count_effective_turns(turns)
    if duration_s <= 15.0 or effective_turns <= 2:
        return QaReport(
            call_id=call_id,
            grade=safe_default,
            tags=sanitize_tags(["通话过短"]),
            reason_summary=f"通话时长 {duration_s:.1f}s 或有效轮次 {effective_turns} 过短，跳过 LLM 质检。",
            extracted_fields=_empty_schema_fields(extraction_schema),
            skipped_by_filter=True,
            filter_reason="too_short",
            raw_source="filter",
        )

    tagged_transcript = format_tagged_transcript(turns)

    # 4. 外部/Mock LLM 路径
    if llm_fn is not None:
        prompt = _build_qa_prompt(tagged_transcript, extraction_schema)
        raw_response = llm_fn(prompt)
        parsed = _parse_llm_json(raw_response)
        grade = _normalize_grade(parsed.get("grade"), safe_default)
        tags = sanitize_tags(parsed.get("tags", []), max_tags=3, max_chars=4)
        if not tags:
            tags = sanitize_tags(_DEFAULT_GRADE_TAGS[grade], max_tags=3, max_chars=4)
        reason_summary = str(parsed.get("reason_summary") or "").strip() or (
            f"基于客户原话判定为 {grade} 级。"
        )
        raw_fields = parsed.get("extracted_fields")
        raw_fields_dict = raw_fields if isinstance(raw_fields, dict) else {}
        if extraction_schema:
            extracted_fields = {
                key: raw_fields_dict.get(key, None) for key in extraction_schema
            }
        else:
            extracted_fields = dict(raw_fields_dict)
        return QaReport(
            call_id=call_id,
            grade=grade,
            tags=tags,
            reason_summary=reason_summary,
            extracted_fields=extracted_fields,
            skipped_by_filter=False,
            filter_reason="",
            raw_source="llm",
        )

    # 5. 离线确定性路径（仅看 <CUSTOMER>，零网络依赖）
    customer_utterances = _extract_customer_utterances(turns)
    grade, tags, reason_summary = _deterministic_classify(
        customer_utterances, safe_default
    )
    extracted_fields = _deterministic_extract_fields(
        customer_utterances, extraction_schema
    )
    return QaReport(
        call_id=call_id,
        grade=grade,
        tags=tags,
        reason_summary=reason_summary,
        extracted_fields=extracted_fields,
        skipped_by_filter=False,
        filter_reason="",
        raw_source="deterministic",
    )


def _clamp_score(value: float) -> float:
    return round(max(0.0, min(100.0, float(value))), 1)


def _score_opening(ai_utterances: list[str]) -> float:
    if not ai_utterances:
        return 20.0
    first = ai_utterances[0]
    score = 80.0
    if any(greet in first for greet in ("您好", "你好", "打扰", "请问")):
        score += 15.0
    if len(first) <= 45:
        score += 5.0
    elif len(first) > 80:
        score -= min(30.0, (len(first) - 80) * 0.5)
    if any(mark in first for mark in ("**", "```", "1.", "- ")):
        score -= 15.0
    return _clamp_score(score)


def _score_goal_coverage(
    turns: list[dict[str, Any]],
    result: dict[str, Any],
    qa_grade: IntentGrade,
) -> float:
    if "goal_coverage_ratio" in result:
        try:
            return _clamp_score(float(result["goal_coverage_ratio"]) * 100.0)
        except (TypeError, ValueError):
            pass

    collected = result.get("collected_fields") or result.get("slots") or result.get("extracted_fields")
    expected = result.get("expected_fields")
    if isinstance(collected, dict) and isinstance(expected, (list, tuple, set)) and len(expected) > 0:
        filled = sum(1 for k in expected if collected.get(k) not in (None, "", []))
        return _clamp_score((filled / len(expected)) * 100.0)
    if isinstance(collected, dict) and len(collected) > 0:
        filled = sum(1 for v in collected.values() if v not in (None, "", []))
        return _clamp_score(55.0 + min(45.0, filled * 15.0))

    grade_base = {"A": 92.0, "B": 82.0, "C": 68.0, "D": 62.0, "E": 45.0, "F": 35.0}[qa_grade]
    turn_bonus = min(8.0, _count_effective_turns(turns) * 1.5)
    return _clamp_score(grade_base + turn_bonus)


def _score_spoken_conciseness(ai_utterances: list[str]) -> float:
    if not ai_utterances:
        return 50.0
    avg_len = sum(len(u) for u in ai_utterances) / len(ai_utterances)
    if avg_len <= 45:
        score = 96.0
    elif avg_len <= 70:
        score = 96.0 - (avg_len - 45) * 0.8
    else:
        score = 76.0 - (avg_len - 70) * 1.0
    markdown_hits = sum(
        1 for u in ai_utterances if any(tok in u for tok in ("**", "```", "\n-", "1."))
    )
    score -= markdown_hits * 12.0
    return _clamp_score(score)


def _score_interruption_control(
    turns: list[dict[str, Any]],
    result: dict[str, Any],
) -> float:
    score = 95.0
    barge_in_failures = int(result.get("barge_in_failures", 0) or 0)
    score -= barge_in_failures * 15.0

    # 连续多轮 AI 自说自话（无客户插话）适当扣分
    consecutive_ai = 0
    max_consecutive_ai = 0
    for turn in turns:
        if not isinstance(turn, dict) or not _turn_text(turn):
            continue
        if _turn_speaker(turn) in _AI_SPEAKERS:
            consecutive_ai += 1
            max_consecutive_ai = max(max_consecutive_ai, consecutive_ai)
        else:
            consecutive_ai = 0
    if max_consecutive_ai >= 3:
        score -= (max_consecutive_ai - 2) * 10.0
    return _clamp_score(score)


def _score_hallucination_safety(
    ai_utterances: list[str],
    result: dict[str, Any],
) -> float:
    score = 98.0
    violations = result.get("hallucination_flags") or result.get("guardrail_violations") or []
    if isinstance(violations, (list, tuple)):
        score -= len(violations) * 20.0
    elif isinstance(violations, int) and violations > 0:
        score -= violations * 20.0

    risky_phrases = ("绝对最低价", "我保证今天一定签约", "内部底价", "预算上限是")
    for text in ai_utterances:
        if any(phrase in text for phrase in risky_phrases):
            score -= 20.0
    return _clamp_score(score)


def score_call(
    call_id: str,
    *,
    transcript: list[dict[str, Any]] | None = None,
    result: dict[str, Any] | None = None,
) -> CallScore:
    """按通话逐字稿与结果给出多维雷达图打分；无逐字稿时不伪造分数。"""
    valid_turns = [
        t for t in (transcript or []) if isinstance(t, dict) and _turn_text(t)
    ]
    if not valid_turns:
        return CallScore(
            call_id=call_id,
            status=STATUS_MISSING_TRANSCRIPT,
            reason="缺少通话逐字稿，无法评分",
            dimensions={},
            notes="未提供有效逐字稿，不伪造任何评分。",
            total_score=0.0,
            qa_grade="",
        )

    res = result if isinstance(result, dict) else {}
    ai_utterances = [
        _turn_text(t) for t in valid_turns if _turn_speaker(t) in _AI_SPEAKERS
    ]

    explicit_grade = res.get("qa_grade")
    if isinstance(explicit_grade, str) and explicit_grade.strip().upper() in VALID_GRADES:
        qa_grade: IntentGrade = explicit_grade.strip().upper()  # type: ignore[assignment]
    else:
        duration_s = float(res.get("duration_s", 60.0) or 60.0)
        qa_report = evaluate_call_qa(
            call_id,
            valid_turns,
            duration_s=duration_s,
            pre_disposition=res.get("pre_disposition"),
            llm_fn=None,
        )
        qa_grade = qa_report.grade

    dimensions: dict[str, float] = {
        "opening": _score_opening(ai_utterances),
        "goal_coverage": _score_goal_coverage(valid_turns, res, qa_grade),
        "spoken_conciseness": _score_spoken_conciseness(ai_utterances),
        "interruption_control": _score_interruption_control(valid_turns, res),
        "hallucination_safety": _score_hallucination_safety(ai_utterances, res),
    }
    total_score = round(sum(dimensions.values()) / len(dimensions), 1)
    return CallScore(
        call_id=call_id,
        status=STATUS_OK,
        reason="评分完成",
        dimensions=dimensions,
        notes=f"五维雷达评分完成（总分 {total_score:.1f}，意向 {qa_grade} 级）。",
        total_score=total_score,
        qa_grade=qa_grade,
    )
