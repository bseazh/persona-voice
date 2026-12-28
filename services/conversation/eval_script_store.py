"""坏案例台词本存储与判分（Core-4Loop 契约 #1 · W1 Day 2）。

双模式存储的 SQLite 侧：复用 checkpointer 连接管理 ``eval_scripts`` 与
``agent_versions`` 两张表（不新开存储位置），提供 CRUD、从通话逐字稿一键
提取对方台词、``expectations`` 自动判分器（PASS/FAIL + diff）、sim-call
JSON 导出（与 ``scripts/sim_call.py --script-file`` 100% 兼容；另一侧 Git
JSON 落 ``scripts/sim-scripts/`` 由导出文件承担），以及方案 B 的 AI 四桶
白盒分诊：``diagnose_bad_case``（离线规则兜底 + 可注入 LLM）、
``apply_triage_suggestion``（桶 A/B 守卫 + 改前整档版本快照 + 回归上报）、
``rollback_agent_version``（精确还原上一版）。
"""
from __future__ import annotations

import copy
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Callable, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from services.conversation.prompt_builder import build_chat_brain_prompt
from services.task.agent_store import (
    MAX_SYSTEM_PROMPT_CHARS,
    AgentRecord,
    AgentStore,
    _normalize_presets,
    default_advanced_voice,
)
from services.task.runtime.checkpointer import (
    SQLiteCheckpointer,
    _deserialize_json,
    _serialize_json,
    _utc_now,
)
from services.task.schemas import (
    CallTaskSpec,
    FieldScope,
    FieldSpec,
    InquiryTaskSpec,
    SubjectSpec,
    SupplierRef,
    TransactionType,
)
from services.task.schemas.prompt_config import (
    CONVERSATION_PRESET_IDS,
    GUIDELINE_ON_VALUES,
    PromptConfig,
    _VERBATIM_LINE_RE,
)

# 提取台词本时对方轮次缺失/非法 delay_ms 的兜底值（毫秒）。
DEFAULT_TURN_DELAY_MS = 400

# 自动生成的 script_id 前缀（对齐 intent.md §2 示例 badcase-...）。
SCRIPT_ID_PREFIX = "badcase"


class EvalExpectations(BaseModel):
    """台词本回归预期：字段缺省（None / 空列表）= 不设该门槛。

    ``expected_grade`` 词表锁定为 ``"PASS"``/``"FAIL"``（管线实际产出：模拟
    评审总分 ≥7 记 PASS，其余 FAIL；离线无评审为 None；判分去空白大写比较，
    ``"pass"`` 也命中）。
    """

    must_not_hangup_before_turn: int | None = None
    expected_grade: str | None = None
    must_extract_fields: list[str] = Field(default_factory=list)


class EvalScriptRecord(BaseModel):
    """``eval_scripts`` 一行的内存表示（坏案例台词本记录）。

    ``script_id`` 允许空串：由 ``save_script`` 自动生成（``badcase-...``）。
    """

    script_id: str = ""
    title: str = ""
    agent_id: str = ""
    source_session_id: str = ""
    turns: list[dict[str, Any]] = Field(default_factory=list)
    expectations: EvalExpectations = Field(default_factory=EvalExpectations)
    created_at: str = ""
    updated_at: str = ""


def _turn_speaker(turn: dict[str, Any]) -> str:
    """宽容读取轮次说话人：``speaker`` 优先，回退 ``role``（与 scoring 同款）。"""
    raw = turn.get("speaker") or turn.get("role") or ""
    return str(raw).strip().lower()


def _turn_text(turn: dict[str, Any]) -> str:
    """宽容读取轮次文本：``text`` 优先，回退 ``content``（与 scoring 同款）。"""
    raw = turn.get("text") if turn.get("text") is not None else turn.get("content", "")
    return str(raw).strip()


def _coerce_delay_ms(raw: Any) -> int:
    """把逐字稿里的 delay_ms 归一成非负整数，缺失/非法回落默认值。"""
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_TURN_DELAY_MS
    return value if value >= 0 else DEFAULT_TURN_DELAY_MS


def extract_customer_turns(transcript: list[dict] | None) -> list[dict[str, Any]]:
    """从通话逐字稿提取对方（customer）轮次；AI 轮次与空文本一律丢弃。

    输出条目形状固定为 ``{"role": "customer", "text": ..., "delay_ms": ...}``。
    """
    turns: list[dict[str, Any]] = []
    for entry in transcript or []:
        if not isinstance(entry, dict):
            continue
        if _turn_speaker(entry) != "customer":
            continue
        text = _turn_text(entry)
        if not text:
            continue
        turns.append(
            {
                "role": "customer",
                "text": text,
                "delay_ms": _coerce_delay_ms(entry.get("delay_ms")),
            }
        )
    return turns


def _norm_grade(value: Any) -> str:
    """评级归一（去空白 + 大写），None 归空串。"""
    return str(value).strip().upper() if value is not None else ""


def _is_blank(value: Any) -> bool:
    """抽取字段「缺失或为空」的判定：None、空白串、空容器都算空。"""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict, tuple, set)):
        return len(value) == 0
    return False


def evaluate_script_expectations(
    run_result: dict,
    expectations: EvalExpectations | dict,
) -> dict[str, Any]:
    """按 ``expectations`` 给一通复跑结果判分，返回 ``{"passed": bool, "diffs": [...]}``。

    ``run_result`` 形状锁定为
    ``{"hung_up_at_turn": int|None, "qa_grade": str|None, "extracted_fields": dict}``。

    FAIL 规则（每条违例产出一个 diff）：
    - ``hung_up_at_turn`` 非 None 且小于 ``must_not_hangup_before_turn``；
    - ``qa_grade`` 与 ``expected_grade`` 不一致（去空白大写后比较）；
    - ``must_extract_fields`` 任一字段在 ``extracted_fields`` 缺失或为空，
      diff 字段名为 ``must_extract_fields:<name>``。
    预期项为 None / 空列表时不启用对应规则；全部满足返回 ``{"passed": True, "diffs": []}``。
    """
    exp = (
        expectations
        if isinstance(expectations, EvalExpectations)
        else EvalExpectations.model_validate(expectations)
    )
    hangup = run_result.get("hung_up_at_turn")
    qa_grade = run_result.get("qa_grade")
    extracted = run_result.get("extracted_fields") or {}

    diffs: list[dict[str, Any]] = []
    if (
        exp.must_not_hangup_before_turn is not None
        and hangup is not None
        and hangup < exp.must_not_hangup_before_turn
    ):
        diffs.append(
            {
                "field": "must_not_hangup_before_turn",
                "expected": exp.must_not_hangup_before_turn,
                "actual": hangup,
            }
        )
    if exp.expected_grade is not None and _norm_grade(qa_grade) != _norm_grade(exp.expected_grade):
        diffs.append(
            {
                "field": "expected_grade",
                "expected": exp.expected_grade,
                "actual": qa_grade,
            }
        )
    for name in exp.must_extract_fields:
        value = extracted.get(name)
        if _is_blank(value):
            diffs.append(
                {
                    "field": f"must_extract_fields:{name}",
                    "expected": "非空",
                    "actual": value,
                }
            )
    return {"passed": not diffs, "diffs": diffs}


def _new_script_id() -> str:
    """生成新台词本编号：``badcase-<YYYYMMDD>-<8 位随机>``。"""
    stamp = _utc_now()[:10].replace("-", "")
    return f"{SCRIPT_ID_PREFIX}-{stamp}-{uuid4().hex[:8]}"


class EvalScriptStore:
    """坏案例台词本 SQLite 存储（复用 checkpointer 连接，不新开存储位置）。"""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = db_path
        self._cp = SQLiteCheckpointer(db_path=db_path)

    def close(self) -> None:
        self._cp.close()

    def __enter__(self) -> "EvalScriptStore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    @property
    def _conn(self):
        return self._cp.connection

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------

    def save_script(self, record_or_dict: EvalScriptRecord | dict) -> EvalScriptRecord:
        """插入或更新一条台词本；接受 record 或 dict，返回落库后的 record。

        ``script_id`` 缺省时自动生成；重复保存同一 ``script_id`` 保留首次
        ``created_at`` 并刷新 ``updated_at``。
        """
        raw = (
            record_or_dict.model_dump()
            if isinstance(record_or_dict, EvalScriptRecord)
            else dict(record_or_dict)
        )
        record = EvalScriptRecord.model_validate(raw)
        now = _utc_now()
        script_id = (record.script_id or "").strip() or _new_script_id()

        existing = self._conn.execute(
            "SELECT created_at FROM eval_scripts WHERE script_id = ?",
            (script_id,),
        ).fetchone()
        created_at = record.created_at or (existing["created_at"] if existing else now)
        updated_at = record.updated_at or now

        turns_json = _serialize_json(record.turns, default="[]")
        expectations_json = _serialize_json(record.expectations.model_dump(), default="{}")

        with self._conn:
            self._conn.execute(
                """
                INSERT INTO eval_scripts (
                    script_id, title, agent_id, source_session_id,
                    turns_json, expectations_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(script_id) DO UPDATE SET
                    title = excluded.title,
                    agent_id = excluded.agent_id,
                    source_session_id = excluded.source_session_id,
                    turns_json = excluded.turns_json,
                    expectations_json = excluded.expectations_json,
                    updated_at = excluded.updated_at
                """,
                (
                    script_id,
                    record.title,
                    record.agent_id,
                    record.source_session_id,
                    turns_json,
                    expectations_json,
                    created_at,
                    updated_at,
                ),
            )

        return EvalScriptRecord(
            script_id=script_id,
            title=record.title,
            agent_id=record.agent_id,
            source_session_id=record.source_session_id,
            turns=record.turns,
            expectations=record.expectations,
            created_at=created_at,
            updated_at=updated_at,
        )

    def get_script(self, script_id: str) -> EvalScriptRecord | None:
        """按编号取一条台词本，不存在返回 None。"""
        row = self._conn.execute(
            """
            SELECT script_id, title, agent_id, source_session_id,
                   turns_json, expectations_json, created_at, updated_at
            FROM eval_scripts
            WHERE script_id = ?
            """,
            ((script_id or "").strip(),),
        ).fetchone()
        if row is None:
            return None
        return self._record_from_row(row)

    def list_scripts(
        self,
        agent_id: str | None = None,
        limit: int = 50,
    ) -> list[EvalScriptRecord]:
        """列出台词本（可按 agent 过滤），最近更新在前。"""
        params: list[Any] = []
        where_sql = ""
        if agent_id is not None and agent_id != "":
            where_sql = "WHERE agent_id = ?"
            params.append(agent_id)
        params.append(int(limit))
        rows = self._conn.execute(
            f"""
            SELECT script_id, title, agent_id, source_session_id,
                   turns_json, expectations_json, created_at, updated_at
            FROM eval_scripts
            {where_sql}
            ORDER BY updated_at DESC, script_id ASC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [self._record_from_row(row) for row in rows]

    def delete_script(self, script_id: str) -> bool:
        """按编号删除台词本；返回是否真的删掉了。"""
        with self._conn:
            cur = self._conn.execute(
                "DELETE FROM eval_scripts WHERE script_id = ?",
                ((script_id or "").strip(),),
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # 通话提取 & sim-call 导出
    # ------------------------------------------------------------------

    def extract_from_call(
        self,
        session_id: str,
        transcript: list[dict],
        *,
        title: str,
        agent_id: str,
        expectations: dict | None = None,
    ) -> EvalScriptRecord:
        """从一通通话逐字稿一键生成坏案例台词本并落库。

        只保留 customer 轮次；``expectations`` 缺省为全不设门槛。
        """
        record = EvalScriptRecord(
            script_id=_new_script_id(),
            title=title,
            agent_id=agent_id,
            source_session_id=session_id,
            turns=extract_customer_turns(transcript),
            expectations=(
                EvalExpectations.model_validate(expectations)
                if expectations is not None
                else EvalExpectations()
            ),
        )
        return self.save_script(record)

    def export_sim_call_json(self, script_id: str) -> dict[str, Any]:
        """导出与 ``scripts/sim_call.py --script-file`` 100% 兼容的台词本 JSON。

        ``lines`` 为对方台词的字符串数组；``_comment`` 供人读；其余为溯源
        元数据（``script_id`` / ``source_session_id`` / ``agent_id`` /
        ``turns`` / ``expectations``）。台词本不存在抛 ``KeyError``。
        """
        record = self.get_script(script_id)
        if record is None:
            raise KeyError(f"eval_script not found: {script_id}")
        lines = [
            str(turn.get("text") or "").strip()
            for turn in record.turns
            if str(turn.get("text") or "").strip()
        ]
        return {
            "_comment": f"坏案例台词本：{record.title}（来源通话 {record.source_session_id}）",
            "lines": lines,
            "script_id": record.script_id,
            "source_session_id": record.source_session_id,
            "agent_id": record.agent_id,
            "turns": record.turns,
            "expectations": record.expectations.model_dump(),
        }

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _record_from_row(self, row: sqlite3.Row) -> EvalScriptRecord:
        turns = _deserialize_json(row["turns_json"]) or []
        expectations = EvalExpectations.model_validate(
            _deserialize_json(row["expectations_json"]) or {}
        )
        return EvalScriptRecord(
            script_id=row["script_id"],
            title=row["title"],
            agent_id=row["agent_id"],
            source_session_id=row["source_session_id"],
            turns=turns,
            expectations=expectations,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )


# ---------------------------------------------------------------------------
# 方案 B：AI 四桶白盒分诊（W1 Day 2 · Task 2）
# ---------------------------------------------------------------------------

TRIAGE_BUCKETS: tuple[str, ...] = ("A", "B", "C", "D")

# 桶 A 数字参数边界：取自真实消费点已有的钳制口径（skill_registry 动作描述、
# opening_audio.MAX_LEAD_SILENCE_S、技能超时 (0,30] 契约、毫秒时长兜底区间）。
# 表里没有的 advanced_voice 参数一律拒绝，不猜边界。
_ADVANCED_VOICE_BOUNDS: dict[str, tuple[float, float]] = {
    "max_pause_ms": (300.0, 2000.0),  # skill_registry.set_max_pause_ms 描述口径
    "interruption_ms": (100.0, 5000.0),  # 毫秒级时长兜底区间（方案 B 契约）
    "barge_in_guard_s": (0.0, 5.0),  # consultation_voice 只钳 >=0；上限取守卫窗极值
    "opening_lead_silence_s": (0.0, 3.0),  # opening_audio.MAX_LEAD_SILENCE_S
    "tts_speed": (0.7, 1.4),  # skill_registry.switch_tts_speed 描述口径
}
_ADVANCED_VOICE_STR_KEYS: tuple[str, ...] = ("asr_provider", "tts_voice")

# 热词走 ASR 适配器的 100 词上限（qwen_streaming_stt._normalize_hotwords max_words）。
HOTWORDS_MAX = 100

# skill_overrides 特殊配置键 → 数值参数边界（消费点：services/agent/agent.py
# 的 _resolve_vad_timeout_s、consultation_voice 的起手保护窗、opening_audio）。
_SKILL_OVERRIDE_NUMERIC_BOUNDS: dict[tuple[str, str], tuple[float, float]] = {
    ("vad", "timeout_s"): (0.5, 30.0),
    ("barge_in", "guard_s"): (0.0, 5.0),
    ("opening", "lead_silence_s"): (0.0, 3.0),
}
# 规则 ID 覆写只接受 SkillEngine.set_overrides 真正消费的三个键；其余参数一律拒绝。
_SKILL_OVERRIDE_RULE_KEYS: tuple[str, ...] = ("enabled", "priority", "match_count")
_PRIORITY_BOUNDS = (1, 9999)  # skill_registry.SkillItemSpec.priority 口径
_MATCH_COUNT_BOUNDS = (-1, 9999)  # -1 = 不限次，与 SkillItemSpec.ge=-1 同口径

# 回合策略给被打断回复文本打的固定标记（turn.py 同款），离线分诊据此识别误打断。
INTERRUPTION_MARKER = "（被打断"

# 分诊预览里单段文本的最大长度（仅用于人看，超长截断）。
_PREVIEW_TEXT_MAX_CHARS = 40

# 离线兜底的「重复追问」识别：AI 问句归一后的最短长度。
_REASK_MIN_CHARS = 6


def _diagnose_llm_prompt(record: EvalScriptRecord, trace: list[dict[str, Any]]) -> str:
    """离线分诊给 LLM 的提示（分诊元提示，非通话话术；只描述桶语义与输出格式）。

    用普通字符串拼接而不是 ``str.format``：桶语义里带字面 JSON 花括号。
    """
    lines = json.dumps([_turn_text_of(turn) for turn in record.turns], ensure_ascii=False)
    trace_json = json.dumps(trace, ensure_ascii=False, default=str)
    return (
        "你是外呼坏案例分诊助手。依据台词本与执行轨迹判定根因，只输出一个 JSON 对象："
        '{"bucket": "A|B|C|D", "root_cause": "一句话", "turn_index": 数字或null, "patch": {}}。'
        "桶 A=改 hotwords/advanced_voice/skill_overrides 参数"
        "（patch 键仅限这三者，数值会被钳制到既有边界）；"
        '桶 B=增改一条 guidelines 准则（patch 形如 {"mode": "add|edit", '
        '"guideline": {"id", "on", "when", "do"}}，准则里禁止写整句台词）；'
        "桶 C=记账或理解代码缺陷、桶 D=需要改回合硬规则：只给诊断，patch 留空。\n"
        f"台词本标题：{record.title}\n对方台词：{lines}\n执行轨迹：{trace_json}"
    )


class TriageSuggestion(BaseModel):
    """一例坏案例的分诊建议。

    桶语义（方案 B 契约）：
    - A：hotwords / 既有 advanced_voice 与 skill_overrides 参数，可自动采纳；
    - B：``task_spec.prompt_config.guidelines`` 增/改一条准则，可自动采纳（硬守卫）；
    - C：记账/理解代码缺陷；D：需要回合硬规则改动——只出诊断报告，禁止自动采纳。
    ``patch`` 形状按桶锁定：A 为 ``{advanced_voice|skill_overrides|hotwords}``，
    B 为 ``{"mode": "add|edit", "guideline": {id, on, when, do, from}}``，
    C/D 只放诊断说明。``before_preview`` / ``after_preview`` 一律从 patch 与
    当前 agent 记录推导，不新增任何话术文案。
    """

    bucket: Literal["A", "B", "C", "D"]
    root_cause: str = ""
    turn_index: int | None = None
    can_auto_apply: bool = False
    patch: dict[str, Any] = Field(default_factory=dict)
    before_preview: str = ""
    after_preview: str = ""


# ---------------------------------------------------------------------------
# 数值与文本守卫
# ---------------------------------------------------------------------------


def _coerce_number(value: Any, label: str) -> float:
    """参数值必须是数字（bool 不算），否则拒绝。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} 必须是数字，收到 {value!r}")
    return float(value)


def _clamp_number(value: float, bounds: tuple[float, float]) -> float:
    """把数值严格钳进 [lo, hi]（越界一律钳回边界内）。"""
    lo, hi = bounds
    return min(max(value, lo), hi)


def _clamp_like(value: Any, clamped: float) -> Any:
    """整数入参钳回整数，其余保持浮点（保持 ms 类参数的整数形态）。"""
    if isinstance(value, int) and not isinstance(value, bool):
        return int(round(clamped))
    return clamped


def _normalize_bucket_a_patch(patch: Any) -> dict[str, Any]:
    """校验并钳制桶 A patch；返回可直接并进 agent 记录的规范化 patch。

    - 键只允许 ``advanced_voice`` / ``skill_overrides`` / ``hotwords``；
    - advanced_voice 数值参数钳进既有边界，字符串参数收空白后必须非空；
    - skill_overrides 特殊键（vad/barge_in/opening）按既有边界钳制数值，
      规则 ID 键只接受 enabled/priority/match_count，未知键一律拒绝；
    - hotwords 只收非空字符串（空白条目丢弃），并集去重后截到 100 词；
    - 规范化后没有任何有效改动时按空 patch 拒绝。
    """
    if not isinstance(patch, dict) or not patch:
        raise ValueError("empty_patch")
    unknown = set(patch) - {"advanced_voice", "skill_overrides", "hotwords"}
    if unknown:
        raise ValueError(f"bucket_a_patch_unknown_keys: {sorted(unknown)}")

    normalized: dict[str, Any] = {}

    raw_adv = patch.get("advanced_voice")
    if raw_adv:
        if not isinstance(raw_adv, dict):
            raise ValueError("advanced_voice 必须是 dict")
        normalized_adv: dict[str, Any] = {}
        for key, value in raw_adv.items():
            if key in _ADVANCED_VOICE_BOUNDS:
                label = f"advanced_voice.{key}"
                num = _clamp_number(_coerce_number(value, label), _ADVANCED_VOICE_BOUNDS[key])
                normalized_adv[key] = _clamp_like(value, num)
            elif key in _ADVANCED_VOICE_STR_KEYS:
                text = str(value or "").strip()
                if not text:
                    raise ValueError(f"advanced_voice.{key} 不能为空")
                normalized_adv[key] = text
            else:
                raise ValueError(f"bucket_a_unknown_advanced_voice_key: {key}")
        if normalized_adv:
            normalized["advanced_voice"] = normalized_adv

    raw_so = patch.get("skill_overrides")
    if raw_so:
        if not isinstance(raw_so, dict):
            raise ValueError("skill_overrides 必须是 dict[str, dict]")
        normalized_so: dict[str, dict[str, Any]] = {}
        for top_key, sub in raw_so.items():
            if not isinstance(sub, dict):
                raise ValueError(f"skill_overrides.{top_key} 必须是 dict")
            normalized_sub: dict[str, Any] = {}
            for inner_key, value in sub.items():
                bounds = _SKILL_OVERRIDE_NUMERIC_BOUNDS.get((str(top_key), str(inner_key)))
                label = f"skill_overrides.{top_key}.{inner_key}"
                if bounds is not None:
                    num = _clamp_number(_coerce_number(value, label), bounds)
                    normalized_sub[str(inner_key)] = _clamp_like(value, num)
                elif inner_key in _SKILL_OVERRIDE_RULE_KEYS:
                    if inner_key == "enabled":
                        if not isinstance(value, bool):
                            raise ValueError(f"{label} 必须是布尔值")
                        normalized_sub["enabled"] = value
                    else:  # priority / match_count：整数钳进各自边界
                        numeric_bounds = _PRIORITY_BOUNDS if inner_key == "priority" else _MATCH_COUNT_BOUNDS
                        num = _clamp_number(_coerce_number(value, label), numeric_bounds)
                        normalized_sub[inner_key] = int(round(num))
                else:
                    raise ValueError(f"bucket_a_unknown_skill_override_key: {label}")
            if normalized_sub:
                normalized_so[str(top_key)] = normalized_sub
        if normalized_so:
            normalized["skill_overrides"] = normalized_so

    raw_hot = patch.get("hotwords")
    if raw_hot is not None:
        if not isinstance(raw_hot, list):
            raise ValueError("hotwords 必须是字符串列表")
        words: list[str] = []
        for word in raw_hot:
            if not isinstance(word, str):
                raise ValueError("hotwords 必须是字符串列表")
            text = word.strip()
            if text:
                words.append(text)
        if words:
            normalized["hotwords"] = words[:HOTWORDS_MAX]

    if not normalized:
        raise ValueError("empty_patch")
    return normalized


# ---------------------------------------------------------------------------
# 桶 A / 桶 B 落档前的补丁应用（守卫全部在写库之前）
# ---------------------------------------------------------------------------


def _merge_skill_overrides(agent: AgentRecord, patch: dict[str, Any]) -> dict[str, Any] | None:
    """把规范化后的 skill_overrides 并进 agent.task_spec，返回新 task_spec。

    只有本来就带 task_spec 的 agent 才接受 skill_overrides：空 task_spec 的
    agent 一旦被塞进残缺 spec，``compile_agent_to_call_spec`` 的
    ``InquiryTaskSpec.model_validate`` 会崩——宁可拒绝也不制造这种记录。
    """
    if "skill_overrides" not in patch:
        return None
    if not agent.task_spec:
        raise ValueError("bucket_a_skill_overrides_requires_existing_task_spec")
    task_spec = copy.deepcopy(dict(agent.task_spec))
    prompt_cfg = task_spec.setdefault("prompt_config", {})
    if not isinstance(prompt_cfg, dict):
        raise ValueError("task_spec.prompt_config 必须是 dict")
    overrides = prompt_cfg.setdefault("skill_overrides", {})
    if not isinstance(overrides, dict):
        raise ValueError("task_spec.prompt_config.skill_overrides 必须是 dict")
    for top_key, sub in patch["skill_overrides"].items():
        existing = overrides.get(top_key)
        base = dict(existing) if isinstance(existing, dict) else {}
        overrides[top_key] = {**base, **sub}
    # 结构守卫：并完参数后的 spec 必须仍是合法 InquiryTaskSpec（触发 PromptConfig 校验器）。
    InquiryTaskSpec.model_validate(task_spec)
    return task_spec


def _apply_bucket_a_to_record(agent: AgentRecord, patch: Any) -> AgentRecord:
    """桶 A：hotwords / advanced_voice / skill_overrides 参数补丁（先钳制再合并）。"""
    normalized = _normalize_bucket_a_patch(patch)

    adv = dict(agent.advanced_voice or default_advanced_voice())
    if "advanced_voice" in normalized:
        adv.update(normalized["advanced_voice"])
    if "hotwords" in normalized:
        existing = [str(w).strip() for w in (adv.get("hotwords") or []) if str(w).strip()]
        adv["hotwords"] = list(dict.fromkeys(existing + normalized["hotwords"]))[:HOTWORDS_MAX]

    updates: dict[str, Any] = {"advanced_voice": adv}
    new_task_spec = _merge_skill_overrides(agent, normalized)
    if new_task_spec is not None:
        updates["task_spec"] = new_task_spec
    return agent.model_copy(update=updates)


def _extract_guideline_patch(patch: Any) -> tuple[str, dict[str, str]]:
    """解析并校验桶 B patch，返回 (mode, 规范化 guideline)。"""
    if not isinstance(patch, dict) or not patch:
        raise ValueError("empty_patch")
    unknown = set(patch) - {"mode", "guideline"}
    if unknown:
        raise ValueError(f"bucket_b_patch_unknown_keys: {sorted(unknown)}")
    mode = str(patch.get("mode") or "add").strip()
    if mode not in ("add", "edit"):
        raise ValueError(f"bucket_b_mode_invalid: {mode!r}")
    raw = patch.get("guideline")
    if not isinstance(raw, dict):
        raise ValueError("bucket_b_guideline_required")
    guideline_id = str(raw.get("id") or "").strip()
    if not guideline_id:
        raise ValueError("bucket_b_guideline_id_required")
    on = str(raw.get("on") or "always").strip()
    if on not in GUIDELINE_ON_VALUES:
        raise ValueError(f"bucket_b_guideline_on_invalid: {on!r}")
    when = str(raw.get("when") or "").strip()
    do = str(raw.get("do") or "").strip()
    from_note = str(raw.get("from") or raw.get("from_") or "").strip()
    if not do:
        raise ValueError("bucket_b_guideline_do_required")
    # 台词守卫：准则里不许写 ≥8 字整句台词（与 PromptConfig 校验器同一正则）。
    # Pydantic 校验器只在建模型时触发，这里必须在原始 dict 上先跑一遍。
    for field_name, text in (("when", when), ("do", do)):
        hit = _VERBATIM_LINE_RE.search(text)
        if hit:
            raise ValueError(
                f"准则 {guideline_id} 的 {field_name} 里写了整句台词 {hit.group(0)!r}："
                "只写规则和事实，不写会让主脑照念的句子"
            )
    normalized = {"id": guideline_id, "on": on, "when": when, "do": do}
    if from_note:
        normalized["from"] = from_note
    return mode, normalized


def _render_static_head(agent: AgentRecord, task_spec: dict[str, Any]) -> str:
    """按 ``compile_agent_to_call_spec`` 同一条编译路径渲染静态主脑头。

    守卫要求「改后的静态头超 1,200 字就拒绝」，而守卫必须在落库之前跑，
    所以这里在内存里复刻编译路径（同一个 preview supplier 与 prompt 拼装），
    不落任何数据。
    """
    inquiry = (
        InquiryTaskSpec.model_validate(task_spec)
        if task_spec
        else InquiryTaskSpec(
            task_id=f"task_{agent.agent_id}",
            profile_id=agent.source_profile_id or "custom_agent",
            objective=agent.name,
            # 修复一处与 17ebb3b 同类的潜伏崩溃（W1 Day 4 终审裁定 fast-follow）：
            # 原写法用了不存在的 TransactionType.OTHER 与 FieldSpec 的旧字段名
            # （key/data_type/required），任何走本回退分支的调用一进来就
            # AttributeError/ValidationError。该分支目前被桶 B 守卫
            # （bucket_b_requires_task_spec）挡住不可达，但按现 schema 补最小合法
            # 形状以绝后患，语义不变：单 subject 锚定智能体名 + 一个 quote_summary
            # 目标字段；枚举无 OTHER，取系统默认业务场景 rental（prompt_builder
            # 不渲染该字段，不影响话术），报价类字段按档案惯例用 offer scope。
            transaction_type=TransactionType.RENTAL,
            subjects=[SubjectSpec(id="item_1", label=agent.name)],
            target_fields=[
                FieldSpec(id="quote_summary", label="核心报价", scope=FieldScope.OFFER)
            ],
        )
    )
    base_cfg = (
        inquiry.prompt_config.model_copy(deep=True)
        if inquiry.prompt_config is not None
        else PromptConfig()
    )
    base_cfg.opening_template = agent.opening_template or base_cfg.opening_template
    base_cfg.conversation_presets = [
        p for p in _normalize_presets(agent.conversation_presets) if p in CONVERSATION_PRESET_IDS
    ]  # type: ignore[assignment]
    base_cfg.decision_mode = "llm_driven"
    inquiry = inquiry.model_copy(update={"prompt_config": base_cfg})
    preview_supplier = SupplierRef(supplier_id="sup_preview", name="供应商", phone="19221659824")
    call_spec = CallTaskSpec.from_inquiry_task(
        inquiry,
        supplier=preview_supplier,
        call_task_id=f"call_{agent.agent_id}",
    )
    return build_chat_brain_prompt(call_spec).strip()


def _apply_bucket_b_to_record(agent: AgentRecord, patch: Any) -> AgentRecord:
    """桶 B：guidelines 增/改一条准则（台词守卫 + 1,200 字预算守卫，全部先于落库）。"""
    mode, guideline = _extract_guideline_patch(patch)
    if not agent.task_spec:
        raise ValueError("bucket_b_requires_task_spec")
    task_spec = copy.deepcopy(dict(agent.task_spec))
    prompt_cfg = task_spec.setdefault("prompt_config", {})
    if not isinstance(prompt_cfg, dict):
        raise ValueError("task_spec.prompt_config 必须是 dict")
    guidelines = prompt_cfg.setdefault("guidelines", [])
    if not isinstance(guidelines, list):
        raise ValueError("task_spec.prompt_config.guidelines 必须是 list")
    target_idx = next(
        (
            i
            for i, item in enumerate(guidelines)
            if isinstance(item, dict) and str(item.get("id") or "").strip() == guideline["id"]
        ),
        None,
    )
    if mode == "edit":
        if target_idx is None:
            raise ValueError(f"bucket_b_edit_target_not_found: {guideline['id']}")
        guidelines[target_idx] = dict(guideline)
    else:
        if target_idx is not None:
            raise ValueError(f"bucket_b_add_target_exists: {guideline['id']}")
        guidelines.append(dict(guideline))
    # 结构守卫：改后的 spec 必须仍是合法 InquiryTaskSpec。
    InquiryTaskSpec.model_validate(task_spec)
    # 预算守卫：改后渲染的静态头超 1,200 字直接拒绝，绝不静默钳短。
    rendered = _render_static_head(agent, task_spec)
    if len(rendered) > MAX_SYSTEM_PROMPT_CHARS:
        raise ValueError(
            f"静态提示词超预算：加这条准则后渲染 {len(rendered)} 字 > "
            f"{MAX_SYSTEM_PROMPT_CHARS} 字上限，请缩短准则或删旧准则"
        )
    # 渲染头同步守卫：save_agent 原样存 system_prompt，get_agent 不重编译，
    # 所以采纳后必须把改后渲染头写回 system_prompt，编辑器可见文本才不会
    # 与新 guidelines 自相矛盾。
    return agent.model_copy(update={"task_spec": task_spec, "system_prompt": rendered})


# ---------------------------------------------------------------------------
# 版本快照 / 回归 / 采纳 / 回滚
# ---------------------------------------------------------------------------


def _write_agent_version_snapshot(cp: SQLiteCheckpointer, agent: AgentRecord) -> str:
    """把改前整档快照写入 ``agent_versions``，版本号按该 agent 现有最大值 +1。"""
    row = cp.connection.execute(
        "SELECT COALESCE(MAX(version), 0) AS v FROM agent_versions WHERE agent_id = ?",
        (agent.agent_id,),
    ).fetchone()
    version = int(row["v"]) + 1
    version_id = f"av-{uuid4().hex[:12]}"
    with cp.connection:
        cp.connection.execute(
            """
            INSERT INTO agent_versions (version_id, agent_id, version, snapshot_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                version_id,
                agent.agent_id,
                version,
                _serialize_json(agent.model_dump(), default="{}"),
                _utc_now(),
            ),
        )
    return version_id


def list_agent_versions(agent_id: str, *, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    """列出某 agent 的版本快照元数据（版本号新在前；不含整档快照内容）。"""
    cp = SQLiteCheckpointer(db_path=db_path)
    try:
        rows = cp.connection.execute(
            """
            SELECT version_id, agent_id, version, created_at
            FROM agent_versions
            WHERE agent_id = ?
            ORDER BY version DESC
            """,
            ((agent_id or "").strip(),),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        cp.close()


def rollback_agent_version(
    agent_id: str,
    version_id: str,
    *,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """把 agent 精确还原到指定版本快照的整档内容。

    返回 ``{"ok": True, "agent": <还原后的整档 dict>, "version_id": ...}``；
    快照不存在抛 ``ValueError("agent_version_not_found: ...")``。
    """
    aid = (agent_id or "").strip()
    vid = (version_id or "").strip()
    if not aid or not vid:
        raise ValueError("rollback_agent_version 需要 agent_id 与 version_id")
    cp = SQLiteCheckpointer(db_path=db_path)
    try:
        row = cp.connection.execute(
            """
            SELECT version_id, agent_id, version, snapshot_json
            FROM agent_versions
            WHERE version_id = ? AND agent_id = ?
            """,
            (vid, aid),
        ).fetchone()
    finally:
        cp.close()
    if row is None:
        raise ValueError(f"agent_version_not_found: {vid}")
    snapshot = _deserialize_json(row["snapshot_json"]) or {}
    agents = AgentStore(db_path=db_path)
    try:
        restored = agents.save_agent(AgentRecord.model_validate(snapshot))
        return {
            "ok": True,
            "agent": restored.model_dump(),
            "version_id": row["version_id"],
            "version": int(row["version"]),
        }
    finally:
        agents.close()


def _run_regression(agent_id: str, run_regression_fn: Callable[[str], dict] | None) -> dict[str, Any]:
    """采纳后跑历史台词本回归，返回 ``{ran, passed, failed, regressed_script_ids[, results][, error]}``。

    ``run_regression_fn(agent_id)`` 由调用方注入（线上复跑在后续任务的路由/
    抽屉里接线，复用 Task 1 的 ``evaluate_script_expectations`` 判分）。

    - ``ran=False``：未注入 runner（默认全零，绝不假装跑过回归），或注入的
      runner 抛异常 / 返回非 dict——失败收敛成 ``error`` 字段，采纳本身照常
      返回 ``{ok, version_id, agent, regression}``，不让调用方拿到「报错但
      agent 已改、又没有 version_id 可回滚」的悬空状态；
    - ``ran=True``：runner 真跑完。``regressed_script_ids`` 的契约是真回归：
      只点名「采纳前 PASS ∧ 采纳后 FAIL」的台词本（runner 采纳前跑基线、采纳后
      复跑并对照，本函数只透传 runner 的结果），由调用方拿 ``version_id`` 调
      ``rollback_agent_version`` 还原。
    """
    if run_regression_fn is None:
        return {"ran": False, "passed": 0, "failed": 0, "regressed_script_ids": []}
    try:
        raw = run_regression_fn(agent_id)
        if not isinstance(raw, dict):
            raise ValueError(f"run_regression_fn 必须返回 dict，收到 {type(raw).__name__}")
    except Exception as exc:  # runner 失败不拦采纳：收敛成 error 字段
        return {
            "ran": False,
            "passed": 0,
            "failed": 0,
            "regressed_script_ids": [],
            "error": f"{type(exc).__name__}: {exc}",
        }
    regression: dict[str, Any] = {
        "ran": True,
        "passed": int(raw.get("passed") or 0),
        "failed": int(raw.get("failed") or 0),
        "regressed_script_ids": [str(s) for s in (raw.get("regressed_script_ids") or [])],
    }
    if "results" in raw:
        regression["results"] = raw["results"]
    return regression


def apply_triage_suggestion(
    agent_id: str,
    suggestion: TriageSuggestion | dict,
    *,
    db_path: str | Path | None = None,
    run_regression_fn: Callable[[str], dict] | None = None,
) -> dict[str, Any]:
    """采纳一条分诊建议：守卫 → 版本快照 → 落档 → 回归上报。

    - 桶 C/D（或 ``can_auto_apply=False``）在任何读写之前直接抛
      ``ValueError("bucket_not_auto_applicable")``：agent 记录与版本表都不动；
    - 桶 A/B 的 patch 守卫（钳制 / 台词 / 1,200 字预算）全部先于落库执行，
      任何守卫不过 agent 记录保持原样、也不写版本快照；
    - 守卫全过先把**改前**整档快照写进 ``agent_versions``（版本号 = 现有
      最大值 +1），再让变更可见；
    - 成功返回 ``{"ok": True, "version_id": ..., "agent": ..., "regression": ...}``。
    """
    sug = (
        suggestion
        if isinstance(suggestion, TriageSuggestion)
        else TriageSuggestion.model_validate(suggestion)
    )
    if sug.bucket in ("C", "D") or not sug.can_auto_apply:
        raise ValueError("bucket_not_auto_applicable")

    agents = AgentStore(db_path=db_path)
    try:
        agent = agents.get_agent(agent_id)
        if agent is None:
            raise ValueError(f"agent_not_found: {agent_id}")
        if sug.bucket == "A":
            candidate = _apply_bucket_a_to_record(agent, sug.patch)
        else:
            candidate = _apply_bucket_b_to_record(agent, sug.patch)

        cp = SQLiteCheckpointer(db_path=db_path)
        try:
            version_id = _write_agent_version_snapshot(cp, agent)
        finally:
            cp.close()

        saved = agents.save_agent(candidate)
        return {
            "ok": True,
            "version_id": version_id,
            "agent": saved.model_dump(),
            "regression": _run_regression(agent_id, run_regression_fn),
        }
    finally:
        agents.close()


# ---------------------------------------------------------------------------
# 分诊诊断（离线规则兜底 + 可注入 LLM）
# ---------------------------------------------------------------------------


def _turn_speaker_of(trace_turn: dict[str, Any]) -> str:
    """执行轨迹轮次的说话人（speaker 优先，回退 role）。"""
    raw = trace_turn.get("speaker") or trace_turn.get("role") or ""
    return str(raw).strip().lower()


def _turn_text_of(trace_turn: dict[str, Any]) -> str:
    """执行轨迹轮次的文本（text 优先，回退 content）。"""
    raw = trace_turn.get("text")
    if raw is None:
        raw = trace_turn.get("content", "")
    return str(raw).strip()


def _trace_turn_index(trace_turn: dict[str, Any], position: int) -> int:
    """轮次编号：轮次自带 turn_index（整数）优先，否则用轨迹下标。"""
    raw = trace_turn.get("turn_index")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    return position


def _find_interruption_hit(trace: list[dict[str, Any]]) -> tuple[int, dict[str, Any]] | None:
    """第一条带打断标记的 AI 轮次：返回 (轮次编号, 轮次) 或 None。"""
    for position, turn in enumerate(trace):
        if _turn_speaker_of(turn) == "ai" and INTERRUPTION_MARKER in _turn_text_of(turn):
            return _trace_turn_index(turn, position), turn
    return None


def _normalize_question(text: str) -> str:
    """问句归一：去空白与常见标点，只留实字，用于等值比对。"""
    return re.sub(r"[\s，。？！、,.?:：；;！!？]+", "", text)


def _find_ledger_miss_hit(trace: list[dict[str, Any]]) -> tuple[int, str] | None:
    """疑似记账脑漏记：同一句问 ≥6 字的 AI 问句问了两遍，中间夹着带数字的对方回答。

    返回 (第二次追问的轮次编号, 重复问句) 或 None。
    """
    ai_question_positions: dict[str, list[int]] = {}
    for position, turn in enumerate(trace):
        if _turn_speaker_of(turn) != "ai":
            continue
        text = _turn_text_of(turn)
        if len(text) < _REASK_MIN_CHARS or not text.endswith(("？", "?")):
            continue
        ai_question_positions.setdefault(_normalize_question(text), []).append(position)
    for question, positions in ai_question_positions.items():
        if len(positions) < 2:
            continue
        first, second = positions[0], positions[1]
        between = trace[first + 1 : second]
        if any(
            _turn_speaker_of(turn) == "customer" and any(ch.isdigit() for ch in _turn_text_of(turn))
            for turn in between
        ):
            return _trace_turn_index(trace[second], second), question
    return None


def _first_customer_turn_index(trace: list[dict[str, Any]]) -> int | None:
    for position, turn in enumerate(trace):
        if _turn_speaker_of(turn) == "customer":
            return _trace_turn_index(turn, position)
    return None


def _interruption_param_patch(agent: AgentRecord | None) -> dict[str, Any]:
    """误打断信号对应的桶 A 参数补丁：打断窗翻倍（钳进既有边界）。"""
    adv = dict(agent.advanced_voice or default_advanced_voice()) if agent else default_advanced_voice()
    raw = adv.get("interruption_ms")
    current = float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else 350.0
    clamped = _clamp_number(current * 2, _ADVANCED_VOICE_BOUNDS["interruption_ms"])
    return {"advanced_voice": {"interruption_ms": _clamp_like(raw, clamped)}}


def _brief(text: str, limit: int = _PREVIEW_TEXT_MAX_CHARS) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _patch_previews(
    bucket: str, patch: dict[str, Any], agent: AgentRecord | None
) -> tuple[str, str]:
    """从 patch 与当前 agent 记录推导改前/改后预览（不新增任何话术文案）。"""
    if not patch:
        return "", ""
    before_bits: list[str] = []
    after_bits: list[str] = []
    if bucket == "B":
        guideline = patch.get("guideline") if isinstance(patch, dict) else None
        if isinstance(guideline, dict):
            gid = str(guideline.get("id") or "").strip() or "?"
            rule = f"{guideline.get('when', '')}→{guideline.get('do', '')}"
            before_bits.append(f"guidelines[{gid}]: 未配置")
            after_bits.append(f"guidelines[{gid}]: {_brief(rule)}")
        return "；".join(before_bits), "；".join(after_bits)

    adv = dict(agent.advanced_voice or default_advanced_voice()) if agent else {}
    patch_adv = patch.get("advanced_voice") or {}
    if isinstance(patch_adv, dict):
        for key, value in patch_adv.items():
            before_bits.append(f"advanced_voice.{key}: {adv.get(key, '缺省')}")
            after_bits.append(f"advanced_voice.{key}: {value}")
    patch_so = patch.get("skill_overrides") or {}
    if isinstance(patch_so, dict):
        current_task_spec = (agent.task_spec if agent else {}) or {}
        current_cfg = current_task_spec.get("prompt_config") or {}
        current_so = current_cfg.get("skill_overrides") or {}
        for top_key, sub in patch_so.items():
            if not isinstance(sub, dict):
                continue
            for inner_key, value in sub.items():
                before_bits.append(f"skill_overrides.{top_key}.{inner_key}: "
                                   f"{(current_so.get(top_key) or {}).get(inner_key, '缺省')}")
                after_bits.append(f"skill_overrides.{top_key}.{inner_key}: {value}")
    hotwords = patch.get("hotwords")
    if isinstance(hotwords, list) and hotwords:
        existing_hot = [str(w).strip() for w in ((adv.get("hotwords") or []) if adv else []) if str(w).strip()]
        before_bits.append(f"hotwords: 现有 {len(existing_hot)} 词")
        after_bits.append("hotwords: +" + "、".join(hotwords))
    return "；".join(before_bits), "；".join(after_bits)


def _load_agent_for_script(record: EvalScriptRecord, db_path: str | Path | None) -> AgentRecord | None:
    if not record.agent_id:
        return None
    agents = AgentStore(db_path=db_path)
    try:
        return agents.get_agent(record.agent_id)
    finally:
        agents.close()


def _build_suggestion(
    bucket: str,
    root_cause: str,
    turn_index: Any,
    patch: dict[str, Any],
    *,
    agent: AgentRecord | None,
) -> TriageSuggestion:
    """按桶语义收敛出 TriageSuggestion：C/D 强制不可自动采纳，turn_index 归一。"""
    idx: int | None = None
    if isinstance(turn_index, int) and not isinstance(turn_index, bool):
        idx = turn_index
    clean_patch = dict(patch) if isinstance(patch, dict) else {}
    if bucket in ("C", "D"):
        clean_patch = {}
    before_preview, after_preview = _patch_previews(bucket, clean_patch, agent)
    return TriageSuggestion(
        bucket=bucket,  # type: ignore[arg-type]
        root_cause=root_cause,
        turn_index=idx,
        can_auto_apply=bucket in ("A", "B"),
        patch=clean_patch,
        before_preview=before_preview,
        after_preview=after_preview,
    )


def _extract_json_object(reply: str) -> dict[str, Any]:
    """从 LLM 回复里抠出第一个 JSON 对象（容忍 ``` 围栏与前后闲话）。"""
    text = str(reply or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("reply_has_no_json_object")
    payload = json.loads(text[start : end + 1])
    if not isinstance(payload, dict):
        raise ValueError("reply_json_not_object")
    return payload


def diagnose_bad_case(
    script_id: str,
    trace_turns: list[dict],
    *,
    llm_complete: Callable[[str], str] | None = None,
    db_path: str | Path | None = None,
) -> TriageSuggestion:
    """给一例坏案例出四桶分诊建议。

    参数：
    - ``script_id``：坏案例台词本编号，本函数自己从 ``EvalScriptStore`` 加载，
      不存在抛 ``KeyError``；
    - ``trace_turns``：那次执行的观测轨迹，最小形状为
      ``{"turn_index": int, "speaker": "ai"|"customer", "text": str,
      "hangup_after": bool}``（speaker 可用 role 代替；``hangup_after``
      目前只透传给 LLM 提示，离线规则以文本信号为准）；
    - ``llm_complete``：可注入的单参补全函数（0-token 单测用）。注入时先走
      LLM 路径，回复不是合法 JSON / 桶名不合法 / 调用异常一律回落到下面的
      确定性规则；未注入就是纯离线 0-token。

    离线规则（按序首中即返回）：
    1. AI 轮次文本带打断标记 → 桶 A：打断窗参数翻倍的补丁；
    2. 同一句 AI 问句问了两遍、中间夹着带数字的对方回答 → 桶 C（疑似记账
       脑漏记，只诊断）；
    3. 其余 → 桶 B 且 patch 留空：需要补一条情境准则，但**准则文本不代写**
       （话术只能来自 LLM 建议或人工），避免在代码里沉淀业务话术。
    """
    store = EvalScriptStore(db_path=db_path)
    try:
        record = store.get_script(script_id)
    finally:
        store.close()
    if record is None:
        raise KeyError(f"eval_script not found: {(script_id or '').strip()}")
    trace = [turn for turn in (trace_turns or []) if isinstance(turn, dict)]
    agent = _load_agent_for_script(record, db_path)

    if llm_complete is not None:
        try:
            payload = _extract_json_object(llm_complete(_diagnose_llm_prompt(record, trace)))
            bucket = str(payload.get("bucket") or "").strip().upper()
            if bucket in TRIAGE_BUCKETS:
                return _build_suggestion(
                    bucket,
                    str(payload.get("root_cause") or ""),
                    payload.get("turn_index"),
                    payload.get("patch") if isinstance(payload.get("patch"), dict) else {},
                    agent=agent,
                )
        except Exception:
            pass  # LLM 不可用 / 回复不合法：一律回落确定性规则，分诊不因 LLM 失败而中断

    interruption = _find_interruption_hit(trace)
    if interruption is not None:
        idx, _turn = interruption
        return _build_suggestion(
            "A",
            "AI 轮次出现打断标记，疑似对方开口即被误打断：放宽打断窗参数",
            idx,
            _interruption_param_patch(agent),
            agent=agent,
        )
    ledger_miss = _find_ledger_miss_hit(trace)
    if ledger_miss is not None:
        idx, question = ledger_miss
        return _build_suggestion(
            "C",
            f"对方已报数字后 AI 仍原句追问「{_brief(question)}」：疑似记账脑漏记价格，只出诊断报告",
            idx,
            {},
            agent=agent,
        )
    return _build_suggestion(
        "B",
        "轨迹没有命中可确证的参数或代码信号：默认按缺一条情境准则处理"
        "（准则文本由 AI 建议或人工填写，离线分诊不代写话术）",
        _first_customer_turn_index(trace),
        {},
        agent=agent,
    )
