"""Phase 1 公共底座：统一上下文拼装 + 三处共用参数（FR-003 / FR-007）。

``TurnParams`` 是真机（agent.py 建模）、评测场（live_session）与文字演练
（text_sim）共用的主脑参数对象，默认值以真机现值为准（D-001 决策）：
温度 0.7、最多 100 字、最近 20 条历史。

``build_turn_context`` 是唯一的历史/快照/红线/指令拼装入口：
- decoupled：system = 聊天主脑极简人设；历史取最近 N 轮；追加「事实快照」
  （含护栏红线提醒，FR-007）与回合指令；
- 非 decoupled：system = core.system_prompt；历史同样取最近 N 轮；追加
  旧版上下文小纸条（context_snapshot）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import os
import re
from typing import Any

from services.conversation.rules import HISTORY_MAX_ITEMS, TRANSCRIPT_MAX_CHARS


def is_decoupled_chat() -> bool:
    """两脑分离已确立为唯一线上路径（保留兼容签名，外部旧环境变量忽略不报错）。"""
    return True


@dataclass
class TurnParams:
    """三处调用点共用的主脑参数（FR-003，以真机现值初始化）。"""

    temperature: float = 0.7
    max_tokens: int = 100
    history_turns: int = HISTORY_MAX_ITEMS
    # 评测场原有的防复读参数，随接口一并统一（真机不使用该字段）。
    presence_penalty: float = 0.5


@dataclass
class BrainRequest:
    """拼装完成的主脑输入：有序 messages（system/user/assistant）。"""

    messages: list[dict[str, str]] = field(default_factory=list)
    params: TurnParams = field(default_factory=TurnParams)


@dataclass(frozen=True)
class DialogueBudget:
    """通话级 0ms 提及预算快照（只盯「整通只说一次」的实体）。"""

    mentioned_buyer: bool = False
    mentioned_supplier: bool = False
    mentioned_model: bool = False

    def render_hint(self) -> str:
        """压缩为 ≤1 行的紧凑提示；无触发项时返回空串（零上下文膨胀）。"""
        mentioned: list[str] = []
        if self.mentioned_buyer or self.mentioned_supplier:
            mentioned.append("公司名")
        if self.mentioned_model:
            mentioned.append("型号全称")
        if not mentioned:
            return ""
        return f"【表达约束】已提过{'与'.join(mentioned)}，非追问改用「我们/咱们/这款」；对方没听清或追问时如实重说。"


def _short_buyer_name(identity: str) -> str:
    clean = re.sub(r"[（(][^）)]*[）)]", "", (identity or "")).strip()
    for suffix in (
        "机器人科技有限公司",
        "信息科技有限公司",
        "电子科技有限公司",
        "网络科技有限公司",
        "科技有限公司",
        "有限责任公司",
        "股份有限公司",
        "有限公司",
        "公司",
    ):
        if clean.endswith(suffix) and len(clean) > len(suffix) + 1:
            clean = clean[: -len(suffix)]
            break
    if clean.startswith("深圳市") and len(clean) > 4:
        clean = "深圳" + clean[3:]
    return clean


def _model_keywords(call_task: Any) -> list[str]:
    keys: list[str] = []
    if call_task is None:
        return keys
    for subj in getattr(call_task, "subjects", None) or []:
        for ref in getattr(subj, "reference_models", None) or []:
            if isinstance(ref, str) and len(ref.strip()) >= 4:
                keys.append(ref.strip())
                m = re.search(r"[A-Za-z][A-Za-z0-9\-]{3,}", ref)
                if m:
                    keys.append(m.group(0))
        req = getattr(subj, "requirements", None) or {}
        if isinstance(req, dict):
            bm = req.get("benchmark_brand")
            if isinstance(bm, str) and len(bm.strip()) >= 4:
                keys.append(bm.strip())
    return list(dict.fromkeys(keys))


def _scan_agent_history(core: Any) -> tuple[list[dict[str, Any]], DialogueBudget]:
    """一次扫描 core.turns 我方历史，同时产出已问问题聚类与实体提及预算。"""
    from services.conversation.de_robotize import char_bigram_jaccard, strip_turn_read_tag
    from services.conversation.prompt_builder import _brief_supplier

    turns = getattr(core, "turns", None) or []
    groups: list[dict[str, Any]] = []
    agent_texts: list[str] = []

    for role, raw in turns:
        if role != "agent":
            continue
        cleaned, _ = strip_turn_read_tag(raw or "")
        cleaned = cleaned.replace("（被打断，后半句对方没听到）", "").strip()
        if not cleaned:
            continue
        agent_texts.append(cleaned)
        for q in re.split(r"(?<=[？?])", cleaned):
            q = q.strip("，,。 ；;、 ")
            if not q or not q.endswith(("？", "?")):
                continue
            for g in groups:
                if char_bigram_jaccard(g["q"], q) > 0.45 or q[-6:] in g["q"] or g["q"][-6:] in q:
                    g["n"] += 1
                    break
            else:
                groups.append({"q": q, "n": 1})

    if not agent_texts:
        return groups, DialogueBudget()

    call_task = getattr(core, "call_task", None)
    buyer_short = _short_buyer_name(getattr(call_task, "buyer_identity", "") or "") if call_task else ""
    supplier_name = getattr(getattr(call_task, "supplier", None), "name", "") or ""
    supplier_short = _brief_supplier(supplier_name) if supplier_name else ""
    models = _model_keywords(call_task)
    joined = "\n".join(agent_texts)
    budget = DialogueBudget(
        mentioned_buyer=bool(buyer_short and len(buyer_short) >= 2 and buyer_short in joined),
        mentioned_supplier=bool(supplier_short and len(supplier_short) >= 2 and supplier_short in joined),
        mentioned_model=any(mk.lower() in joined.lower() for mk in models),
    )
    return groups, budget


def compute_dialogue_budget(core: Any) -> DialogueBudget:
    """0ms 扫描 core.turns 历史 agent 轮次，计算公司名 / 型号全称是否已提过。"""
    _, budget = _scan_agent_history(core)
    return budget


_ASCII_TOKEN_CHAR_RE = re.compile(r"[A-Za-z0-9\-]")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])")
_CLAUSE_SEP_RE = re.compile(r"[。！？!?；;，,、]")


def _trim_asked_question(q: str, max_chars: int = 22) -> str:
    """将已问问题收敛到 ≤max_chars（或为保完整型号略放宽），不劈断 ASCII 型号也不残留半截前缀。"""
    text = (q or "").strip()
    if len(text) <= max_chars:
        return text

    parts = [p.strip("，,、 ") for p in _SENTENCE_SPLIT_RE.split(text) if p.strip("，,、 ")]
    if len(parts) > 1 and 4 <= len(parts[-1]) <= max_chars:
        return parts[-1]

    for m in _CLAUSE_SEP_RE.finditer(text):
        cand = text[m.end() :].lstrip("，,。！？!?；;、 ")
        if 4 <= len(cand) <= max_chars:
            return cand

    start = len(text) - max_chars
    if (
        start > 0
        and _ASCII_TOKEN_CHAR_RE.match(text[start - 1])
        and _ASCII_TOKEN_CHAR_RE.match(text[start])
    ):
        left = start
        while left > 0 and _ASCII_TOKEN_CHAR_RE.match(text[left - 1]) and (start - left) < 12:
            left -= 1
        start = left
    return text[start:].lstrip("，,。！？!?；;、 ")


@dataclass(frozen=True)
class SituationCard:
    """Slot 3 · 结构化动态事实卡（单次扫描生成，原生进入白盒快照与文本渲染）。"""

    confirmed: tuple[str, ...] = ()
    last_event_turn: int = 0
    followup: tuple[str, ...] = ()
    progress_line: str | None = None
    just_now: str | None = None
    caution_note: str | None = None
    asked_questions: tuple[tuple[str, int], ...] = ()
    budget: DialogueBudget = field(default_factory=DialogueBudget)
    caller_title_hint: str | None = None
    supplier_memory_summary: str | None = None
    incomplete_phone_buffer: str | None = None
    incomplete_phone_missing: int = 0

    def render(self, *, enable_turn_read_tag: bool = False) -> str:
        lines: list[str] = []
        if self.caller_title_hint:
            lines.append(f"对方称呼：{self.caller_title_hint}")
        if self.supplier_memory_summary:
            lines.append(f"历史记忆：{self.supplier_memory_summary}")
        if self.incomplete_phone_buffer and self.incomplete_phone_missing > 0:
            lines.append(
                f"【号码未报完】目前只收到 {len(self.incomplete_phone_buffer)} 位"
                f"（{self.incomplete_phone_buffer}），还差 {self.incomplete_phone_missing} 位才满 11 位手机号；"
                f"严禁提前收尾或挂断；对方分段报号时中途只轻应「嗯嗯」或「好」等对方说完，不要催促「继续」，"
                f"等 11 位全报完后再最后按位用中文数字完整复述核对一遍。"
            )
        if self.confirmed:
            lines.append("已记下：" + "；".join(self.confirmed[:8]))
        if self.last_event_turn:
            lines.append(f"账本记到第 {self.last_event_turn} 句")
        if self.followup:
            lines.append("对方说后续确认：" + "；".join(self.followup[:4]))
        if self.progress_line:
            lines.append(self.progress_line)
        if self.just_now:
            lines.append(f"刚才：{self.just_now}")
        if self.caution_note:
            lines.append(f"红线提醒：{self.caution_note}")
        if self.asked_questions:
            parts = [f"「{_trim_asked_question(q)}」" + (f"×{n}" if n > 1 else "") for q, n in self.asked_questions[:6]]
            lines.append("你在这通电话里已经问过的问题（按先后）：" + "；".join(parts) + "。问过而对方还没答的，不要换个说法再问。")
        if not lines:
            lines.append("（账本还没记到内容，先听对方说什么，以对话为准）")
        budget_hint = self.budget.render_hint()
        if budget_hint:
            lines.append(budget_hint)
        if enable_turn_read_tag:
            lines.append("先写<r>意图|状态|重点</r>（≤15字，不播报）再说口语正文。")
        return "【通话情况】\n" + "\n".join(lines)

    def to_trace_dict(self) -> dict[str, Any]:
        trace: dict[str, Any] = {
            "confirmed": list(self.confirmed[:8]),
            "last_event_turn": self.last_event_turn,
            "followup": list(self.followup[:4]),
            "just_now": self.just_now,
            "caution_note": self.caution_note,
            "asked_questions": [{"q": _trim_asked_question(q), "count": n} for q, n in self.asked_questions[:6]],
            "mentioned": {
                "buyer": self.budget.mentioned_buyer,
                "supplier": self.budget.mentioned_supplier,
                "model": self.budget.mentioned_model,
            },
        }
        if self.caller_title_hint:
            trace["caller_title_hint"] = self.caller_title_hint
        if self.supplier_memory_summary:
            trace["supplier_memory_summary"] = self.supplier_memory_summary
        if self.incomplete_phone_buffer and self.incomplete_phone_missing > 0:
            trace["incomplete_phone"] = {
                "buffer": self.incomplete_phone_buffer,
                "missing": self.incomplete_phone_missing,
            }
        return trace


def build_situation_card(
    core,
    *,
    remaining_seconds: float | None = None,
    limit_seconds: float | None = None,
    just_now: str | None = None,
) -> SituationCard:
    """一次扫描账本与历史，构建结构化 SituationCard（取代 4 文件字符串接力）。"""
    from services.ledger.goal_manager.snapshot import _dedup_labels, ledger_goal_brief

    ledger = getattr(core, "ledger", None)
    brief = ledger_goal_brief(ledger) if ledger is not None else {"confirmed": [], "followup": []}
    confirmed = tuple(_dedup_labels(brief["confirmed"]))
    followup = tuple(_dedup_labels(brief["followup"]))
    last_turn = int(getattr(ledger, "last_event_turn", 0) or 0) if ledger is not None else 0
    progress_line = None
    if remaining_seconds is not None and limit_seconds:
        elapsed = max(0.0, float(limit_seconds) - float(remaining_seconds))
        progress_line = (
            f"进度：已通话 {int(elapsed // 60)} 分 {int(elapsed % 60)} 秒，"
            f"上限 {int(float(limit_seconds) // 60)} 分钟"
        )
    groups, budget = _scan_agent_history(core)
    profile = getattr(getattr(core, "call_state", None), "caller_profile", None)
    caller_title_hint = (
        profile.title_hint
        if profile is not None and profile.confidence >= 0.7 and profile.title_hint
        else None
    )
    mem = getattr(core, "supplier_memory", None)
    supplier_memory_summary: str | None = None
    if mem is not None and getattr(mem, "status", None) == "ok":
        mem_summary = str(getattr(mem, "summary", "") or "").strip()
        if mem_summary:
            supplier_memory_summary = mem_summary
        else:
            mem_facts = getattr(mem, "facts", None) or {}
            if isinstance(mem_facts, dict) and mem_facts:
                supplier_memory_summary = "、".join(
                    f"{k}={v}" for k, v in list(mem_facts.items())[:4]
                )
    call_state = getattr(core, "call_state", None)
    incomplete_phone_buffer = (
        call_state.phone_digit_buffer
        if call_state is not None and getattr(call_state, "incomplete_phone", False)
        else None
    )
    incomplete_phone_missing = (
        int(getattr(call_state, "phone_digits_missing", 0) or 0)
        if incomplete_phone_buffer
        else 0
    )
    return SituationCard(
        confirmed=confirmed,
        last_event_turn=last_turn,
        followup=followup,
        progress_line=progress_line,
        just_now=just_now,
        caution_note=getattr(core, "last_caution_note", None),
        asked_questions=tuple((g["q"], g["n"]) for g in groups),
        budget=budget,
        caller_title_hint=caller_title_hint,
        supplier_memory_summary=supplier_memory_summary,
        incomplete_phone_buffer=incomplete_phone_buffer,
        incomplete_phone_missing=incomplete_phone_missing,
    )


def render_situation_message(
    core,
    *,
    remaining_seconds: float | None = None,
    limit_seconds: float | None = None,
    just_now: str | None = None,
) -> str:
    """「通话情况」system 消息（委托单一结构化 SituationCard）。"""
    card = build_situation_card(
        core,
        remaining_seconds=remaining_seconds,
        limit_seconds=limit_seconds,
        just_now=just_now,
    )
    return card.render(enable_turn_read_tag=False)


def interruption_message(directive: str, last_interrupted_played: str = "") -> str:
    """被打断轮给主脑的让话指令消息（拼装只此一份）。

    真机传入实际播出的半句（前缀说明播到哪），演练/评测没有播放态、传空，
    消息退化为指令本身——两处拼出的格式字符串是同一份。
    """
    note = (
        f"（你上一句实际只播到：「{last_interrupted_played}」就被打断，后半句对方没听到）\n"
        if last_interrupted_played
        else ""
    )
    return note + (directive or "")


def build_turn_system_messages(core, *, interruption_directive: str | None = None) -> list[str]:
    """每轮变的 system 消息（唯一主路径：「通话情况」→「本轮准则」→ 打断指令 → 复读反例）。"""
    messages: list[str] = []
    situation = getattr(core, "turn_situation", None) or render_situation_message(core)
    if situation:
        messages.append(situation)
    guideline = getattr(core, "turn_guideline", None)
    if guideline:
        messages.append(guideline)
    if interruption_directive:
        messages.append(interruption_message(interruption_directive))
    state = getattr(core, "call_state", None)
    guard = state.take_repeat_guard() if state is not None else None
    if guard is None and state is None:
        guard = getattr(core, "repeat_guard", None)
        if guard:
            core.repeat_guard = None
    if guard:
        messages.append(guard)
    attention = state.take_pending_attention() if state is not None else None
    if attention is None and state is None:
        attention = getattr(core, "pending_attention", None)
        if attention:
            core.pending_attention = None
    if attention:
        messages.append(attention)
    return messages


def build_static_system_prompt(core, decoupled: bool = True) -> str:
    """整通不变的 system 提示词（唯一来源：build_chat_brain_prompt）。"""
    from services.conversation.prompt_builder import build_chat_brain_prompt

    return build_chat_brain_prompt(core.call_task)


@dataclass(frozen=True)
class AssembledTurnContext:
    """固定 4 槽位统一上下文装配结果（Deep Module 唯一产出，两端只做薄投影）。

    - Slot 1 ``task_brief``：整通不变的静态任务简报（身份/标的/Goal启发/底牌/护栏/准则）；
    - Slot 2 ``history``：按 ``params.history_turns`` 统一裁剪的真实对话历史；
    - Slot 3 ``situation_card`` / ``situation_text``：单次扫描生成的结构化动态事实卡；
    - Slot 4 ``guideline_text`` / ``line_events``：非语义线路突发事件（状态准则/打断/复读反例）。
    """

    task_brief: str
    history: tuple[tuple[str, str], ...]
    situation_card: SituationCard
    situation_text: str
    guideline_text: str | None = None
    line_events: tuple[str, ...] = ()
    state: str | None = None
    repeat_guard_fired: bool = False
    attention_fired: bool = False
    enable_turn_read_tag: bool = True
    params: TurnParams = field(default_factory=TurnParams)

    def to_openai_messages(self) -> list[dict[str, str]]:
        """Adapter 2：投影为文字/模拟/评测侧 OpenAI messages。"""
        messages: list[dict[str, str]] = [{"role": "system", "content": self.task_brief}]
        for role, text in self.history:
            messages.append({"role": "assistant" if role == "agent" else "user", "content": text})
        if self.situation_text:
            messages.append({"role": "system", "content": self.situation_text})
        if self.guideline_text:
            messages.append({"role": "system", "content": self.guideline_text})
        for ev in self.line_events:
            messages.append({"role": "system", "content": ev})
        return messages

    def apply_to_livekit_chat_ctx(self, chat_ctx) -> None:
        """Adapter 1：投影为真机 LiveKit chat_ctx（统一原位替换与历史裁剪）。"""
        for prefix, content in (("【通话情况】", self.situation_text), ("【本轮准则】", self.guideline_text)):
            existing = next(
                (item for item in reversed(chat_ctx.items)
                 if getattr(item, "role", None) == "system"
                 and (getattr(item, "text_content", "") or "").startswith(prefix)),
                None,
            )
            if content:
                if existing is None:
                    chat_ctx.add_message(role="system", content=content)
                elif existing.text_content != content:
                    chat_ctx.items.remove(existing)
                    chat_ctx.add_message(role="system", content=content)
            elif existing is not None:
                chat_ctx.items.remove(existing)
        stale_attention = [
            item for item in chat_ctx.items
            if getattr(item, "role", None) == "system"
            and (getattr(item, "text_content", "") or "").startswith("【本轮注意】")
        ]
        for item in stale_attention:
            chat_ctx.items.remove(item)
        for ev in self.line_events:
            chat_ctx.add_message(role="system", content=ev)
        chat_ctx.truncate(max_items=self.params.history_turns)

    def to_slots_trace(self) -> dict[str, Any]:
        """原生 4 槽位白盒摘要，直接写入 turn_context_snapshot。"""
        return {
            "task_brief_chars": len(self.task_brief),
            "history_turns": len(self.history),
            "situation_card": self.situation_card.to_trace_dict(),
            "guideline_state": self.state,
            "line_events_count": len(self.line_events) + (1 if self.guideline_text else 0),
            "repeat_guard_fired": self.repeat_guard_fired,
            "attention_fired": self.attention_fired,
            "enable_turn_read_tag": self.enable_turn_read_tag,
        }


def assemble_turn_context(
    core,
    *,
    policy=None,
    time_low: bool = False,
    silent_due: bool = False,
    thinking_due: bool = False,
    remaining_seconds: float | None = None,
    limit_seconds: float | None = None,
    interruption_directive: str | None = None,
    last_interrupted_played: str = "",
    consume_repeat_guard: bool = False,
    consume_attention: bool = True,
    params: TurnParams | None = None,
) -> AssembledTurnContext:
    """唯一 4 槽位上下文装配 Deep Module（真机与文字侧共用同一实现）。"""
    from services.conversation.turn import (
        active_guideline_state,
        guideline_message_for,
        last_interrupted_played_from_core,
    )

    state_obj = getattr(core, "call_state", None)
    settings = getattr(state_obj, "settings", None)
    history_max = settings.history_max_items if settings is not None else HISTORY_MAX_ITEMS
    enable_read_tag = True if settings is None else bool(settings.enable_turn_read_tag)
    resolved_params = params or TurnParams(history_turns=history_max)

    task_brief = build_static_system_prompt(core)
    raw_turns = getattr(core, "turns", None) or []
    history = tuple((r, t) for r, t in raw_turns[-resolved_params.history_turns:])

    state = active_guideline_state(
        policy, time_low=time_low, silent_due=silent_due, thinking_due=thinking_due,
    )
    just_now = None
    played_text = last_interrupted_played
    if state == "interrupted":
        if not played_text:
            played_text = last_interrupted_played_from_core(core)
        if played_text:
            just_now = f"你上一句只说到「{played_text[:40]}」就被打断"

    card = build_situation_card(
        core,
        remaining_seconds=remaining_seconds,
        limit_seconds=limit_seconds,
        just_now=just_now,
    )
    situation_text = card.render(enable_turn_read_tag=enable_read_tag)
    guideline_text = guideline_message_for(
        getattr(core, "call_task", None), state, played_text=played_text,
    )

    line_events: list[str] = []
    if interruption_directive:
        line_events.append(interruption_message(interruption_directive, last_interrupted_played))

    repeat_guard_fired = False
    if consume_repeat_guard:
        guard = state_obj.take_repeat_guard() if state_obj is not None else None
        if guard is None and state_obj is None:
            guard = getattr(core, "repeat_guard", None)
            if guard:
                core.repeat_guard = None
        if guard:
            repeat_guard_fired = True
            line_events.append(guard)

    attention_fired = False
    if consume_attention:
        attention = state_obj.take_pending_attention() if state_obj is not None else None
        if attention is None and state_obj is None:
            attention = getattr(core, "pending_attention", None)
            if attention:
                core.pending_attention = None
    else:
        attention = (
            state_obj.pending_attention
            if state_obj is not None
            else getattr(core, "pending_attention", None)
        )
    if attention:
        attention_fired = True
        line_events.append(attention)

    return AssembledTurnContext(
        task_brief=task_brief,
        history=history,
        situation_card=card,
        situation_text=situation_text,
        guideline_text=guideline_text,
        line_events=tuple(line_events),
        state=state,
        repeat_guard_fired=repeat_guard_fired,
        attention_fired=attention_fired,
        enable_turn_read_tag=enable_read_tag,
        params=resolved_params,
    )


def build_turn_context(
    core,
    directive=None,
    context_snapshot: str | None = None,
    params: TurnParams | None = None,
) -> BrainRequest:
    """拼出这一轮给主脑的完整上下文（唯一主路径：静态头 + 历史 + 每轮 system 消息）。"""
    if params is None:
        settings = getattr(getattr(core, "call_state", None), "settings", None)
        history_turns = settings.history_max_items if settings is not None else HISTORY_MAX_ITEMS
        params = TurnParams(history_turns=history_turns)
    sys_prompt = build_static_system_prompt(core)

    messages: list[dict[str, str]] = [{"role": "system", "content": sys_prompt}]
    for role, text in core.turns[-params.history_turns:]:
        messages.append({"role": "assistant" if role == "agent" else "user", "content": text})

    interruption_directive = getattr(core, "interruption_directive", None)
    for content in build_turn_system_messages(
        core, interruption_directive=interruption_directive
    ):
        messages.append({"role": "system", "content": content})

    return BrainRequest(messages=messages, params=params)


def chat_context_signature(request: BrainRequest) -> list[tuple[str, str]]:
    """测试用：把 BrainRequest 折叠成 (role, content) 列表，便于跨入口比对。"""
    return [(m.get("role", ""), m.get("content", "")) for m in request.messages]


def assert_same_context(left: BrainRequest, right: BrainRequest) -> bool:
    """FR-007 验收辅助：同一段对话历史，两处入口拼出的上下文必须相同。"""
    return chat_context_signature(left) == chat_context_signature(right)


# ── 全链路白盒：单轮快照（进 LLM 前后各一条，同一 turn_seq）──────────────────
# 事件名不带 voice. 前缀：入库时 web/app/api/consult-agent/route.ts 统一加，
# 落库 kind 即 voice.turn_context_snapshot / voice.turn_output_snapshot。
TURN_CONTEXT_SNAPSHOT = "turn_context_snapshot"
TURN_OUTPUT_SNAPSHOT = "turn_output_snapshot"

# 每轮变的 system 消息按开头归类（前缀与 turn.py / llm_node 注入时写的一致）
_PER_TURN_SYSTEM_KINDS: tuple[tuple[str, str], ...] = (
    ("【通话情况】", "situation"),
    ("【本轮准则】", "guideline"),
    ("【严禁重复】", "repeat_guard"),
    ("【本轮注意】", "attention"),
)


def summarize_chat_context(items, *, include_static_head: bool = False) -> dict:
    """把这一轮真正发给主脑的消息序列压成可落库的摘要（纯函数，不依赖 LiveKit）。

    ``items`` 是 ``(role, text, interrupted, item_id)`` 四元组。``items[0]`` 若是 system
    就是整通不变的静态头（LiveKit 把 Agent instructions 放在首位，truncate 也保留它）——
    只记长度与指纹，``include_static_head`` 时带全文（每通只在第一轮带，避免 20 轮重复
    20 遍）；其余 system 按开头归到 situation / guideline / repeat_guard，剩下的进
    ``other_system``；非 system 只记条数与最近 4 条的轮廓。
    """
    rows = [tuple(row) for row in items]
    system_rows = [row for row in rows[1:] if row[0] == "system"]
    out: dict[str, Any] = {
        "n_items": len(rows),
        "n_system": len(system_rows) + (1 if rows and rows[0][0] == "system" else 0),
        "situation": None,
        "guideline": None,
        "repeat_guard": None,
        "attention": None,
        "other_system": [],
        "last4": [
            {
                "role": row[0],
                "chars": len(row[1] or ""),
                "interrupted": bool(row[2]),
                "head": (row[1] or "")[:40],
            }
            for row in rows
            if row[0] != "system"
        ][-4:],
    }
    if rows and rows[0][0] == "system":
        head = rows[0][1] or ""
        out["static_head_chars"] = len(head)
        out["static_head_sha1"] = hashlib.sha1(head.encode("utf-8")).hexdigest()[:12]
        if include_static_head:
            out["static_head"] = head
    for row in system_rows:
        text = row[1] or ""
        for prefix, kind in _PER_TURN_SYSTEM_KINDS:
            if text.startswith(prefix):
                out[kind] = text
                break
        else:
            out["other_system"].append({"head": text[:12], "text": text})
    return out


def turn_context_snapshot_payload(
    *,
    turn_seq: int,
    turn_id: int | None,
    entry: str,
    user_text: str,
    user_message_id: str | None,
    policy_action: str | None,
    policy_reason: str | None,
    turn_mode: str | None,
    turn_mode_reason: str | None,
    state: str | None,
    repeat_guard_fired: bool,
    chat_summary: dict,
    goal_brief: dict,
    ledger_turn_id: int | None,
    slots: dict | None = None,
) -> dict:
    """进 LLM 前的白盒快照：这一轮主脑收到了什么、代码为什么这么拼。"""
    payload = {
        "turn_seq": turn_seq,
        "turn_id": turn_id,
        "entry": entry,
        "user_text": (user_text or "")[:TRANSCRIPT_MAX_CHARS],
        "user_message_id": user_message_id,
        "policy_action": policy_action,
        "policy_reason": policy_reason,
        "turn_mode": turn_mode,
        "turn_mode_reason": turn_mode_reason,
        "state": state,
        "repeat_guard_fired": bool(repeat_guard_fired),
        "chat_ctx": chat_summary,
        "goal_before": goal_brief,
        "ledger_turn_id": ledger_turn_id,
    }
    if slots is not None:
        payload["slots"] = slots
    return payload


def text_turn_context_payload(core, messages: list[dict[str, str]] | None) -> dict:
    """文字侧（演练 / 模拟通话 / 评测）进 LLM 前的白盒快照，与真机同一套字段。

    ``messages`` 是 ``build_turn_context`` 真正交给主脑的有序消息（固定句 / 跳过轮没有，
    传 None）；决策元数据来自 ``core.turn_trace``（run_turn 写）；账本「还缺什么」与
    主脑看到的出自同一函数 ``ledger_goal_brief``，取的是调用主脑那一刻的账本。
    """
    from services.ledger.goal_manager.snapshot import ledger_goal_brief

    trace = getattr(core, "turn_trace", None) or {}
    ledger = getattr(core, "ledger", None)
    rows = [(m.get("role", ""), m.get("content", ""), False, None) for m in messages or []]
    return turn_context_snapshot_payload(
        turn_seq=getattr(core, "_trace_seq", None),
        turn_id=getattr(core, "turn_id", None),
        entry="text",
        user_text=trace.get("user_text") or "",
        user_message_id=None,
        policy_action=trace.get("policy_action"),
        policy_reason=trace.get("policy_reason"),
        turn_mode=trace.get("turn_mode"),
        turn_mode_reason=trace.get("turn_mode_reason"),
        state=trace.get("state"),
        repeat_guard_fired=bool(getattr(core, "interruption_directive", None)),
        chat_summary=summarize_chat_context(
            rows, include_static_head=not getattr(core, "_trace_head_sent", False)
        ),
        goal_brief=ledger_goal_brief(ledger) if ledger is not None else {},
        ledger_turn_id=trace.get("ledger_turn_id", getattr(core, "turn_id", None)),
        slots=trace.get("slots"),
    )


def emit_text_turn_context(core, messages: list[dict[str, str]] | None) -> dict | None:
    """有钩子就发一条文字侧 context 快照并分配 turn_seq；没钩子什么都不做。

    turn_seq 与真机同义：第几次走主脑出口。一轮里若因复读重生成又调了一次主脑，
    那是第二次调用、单独一张卡——「第一次吐了什么被丢弃」必须看得见。
    """
    hook = getattr(core, "trace_hook", None)
    if hook is None:
        return None
    core._trace_seq += 1
    core.turn_trace["turn_seq"] = core._trace_seq
    payload = text_turn_context_payload(core, messages)
    core._trace_head_sent = True
    hook(TURN_CONTEXT_SNAPSHOT, payload)
    return payload


def record_text_turn_output(
    core, *, raw_llm_text: str, tts_text: str, robotic_hits, read_note: str | None = None,
) -> None:
    """主脑调用处记下「原话 → 清洗后」；run_turn 在本轮结束时连同后处理一起发出。"""
    if getattr(core, "trace_hook", None) is None:
        return
    trace = core.turn_trace
    trace.setdefault("outputs", []).append({
        "turn_seq": trace.get("turn_seq"),
        "raw_llm_text": raw_llm_text,
        "tts_text": tts_text,
        "robotic_hits": list(robotic_hits or []),
        "read_note": read_note,
    })


def flush_text_turn_outputs(core, outcome) -> list[dict]:
    """一轮结束后，为这一轮的每次主脑调用各发一条 output 快照。

    最后一条是真正说出口的：带后处理命中、隐藏判读、主脑用时，以及 goal_after
    （文字侧记账在回合内 await 完成，账本结果可以直接落在同一张卡上，不像真机滞后）。
    前面的都是被复读守卫丢弃的那次，final=False。
    """
    from services.ledger.goal_manager.snapshot import ledger_goal_brief

    hook = getattr(core, "trace_hook", None)
    outputs = list((getattr(core, "turn_trace", None) or {}).get("outputs") or [])
    if hook is None or not outputs:
        return []
    read_note = next(
        (e.get("note") for e in outcome.events if e.get("step") == "turn_read"), None
    ) or outputs[-1].get("read_note")
    sent = []
    for index, record in enumerate(outputs):
        final = index == len(outputs) - 1
        hits = set(record["robotic_hits"]) | (set(outcome.robotic_hits or []) if final else set())
        payload = turn_output_snapshot_payload(
            turn_seq=record["turn_seq"],
            turn_id=getattr(core, "turn_id", None),
            user_message_id=None,
            raw_llm_text=record["raw_llm_text"],
            tts_text=record["tts_text"],
            robotic_hits=sorted(hits),
            read_note=read_note if final else None,
            repeat_guard_next=(outcome.repeat_guard_next if final else None),
            cancelled=False,
            elapsed_ms=int(outcome.llm_ms) if final and outcome.llm_ms is not None else None,
        )
        payload["final"] = final
        payload["regenerated"] = final and len(outputs) > 1
        payload["extract_ms"] = outcome.extract_ms if final else None
        if final and getattr(core, "ledger", None) is not None:
            payload["goal_after"] = ledger_goal_brief(core.ledger)
        hook(TURN_OUTPUT_SNAPSHOT, payload)
        sent.append(payload)
    return sent


def emit_text_canned_turn(core, reply: str | None) -> None:
    """固定句 / 跳过轮：没有调主脑，也留一张卡，说明这一轮为什么没走主脑。"""
    if getattr(core, "trace_hook", None) is None:
        return
    emit_text_turn_context(core, None)
    if reply is None:
        return
    hook = core.trace_hook
    hook(TURN_OUTPUT_SNAPSHOT, turn_output_snapshot_payload(
        turn_seq=core._trace_seq, turn_id=getattr(core, "turn_id", None), user_message_id=None,
        raw_llm_text=reply, tts_text=reply, robotic_hits=[], read_note=None,
        repeat_guard_next=None, cancelled=False, elapsed_ms=0,
    ))


def turn_output_snapshot_payload(
    *,
    turn_seq: int,
    turn_id: int | None,
    user_message_id: str | None,
    raw_llm_text: str,
    tts_text: str,
    robotic_hits: list[str],
    read_note: str | None,
    repeat_guard_next: str | None,
    cancelled: bool,
    elapsed_ms: int,
) -> dict:
    """出 LLM 后的白盒快照：原话 → 清洗后送 TTS 的文本 → 后处理命中。"""
    return {
        "turn_seq": turn_seq,
        "turn_id": turn_id,
        "user_message_id": user_message_id,
        "raw_llm_text": (raw_llm_text or "")[:TRANSCRIPT_MAX_CHARS],
        "tts_text": (tts_text or "")[:TRANSCRIPT_MAX_CHARS],
        "robotic_hits": sorted(set(robotic_hits or [])),
        "read_note": read_note,
        "repeat_guard_next": repeat_guard_next,
        "cancelled": bool(cancelled),
        "elapsed_ms": int(elapsed_ms) if elapsed_ms is not None else None,
    }
