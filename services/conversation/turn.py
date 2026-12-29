"""Phase 1 公共底座：统一回合函数（FR-001，D-001 三层中的前两层）。

一个回合分三段（REQ-17 收口后）：
- 准备：``plan_turn`` 回合决策（skip/canned/directive/llm 四类归一），
  加上 ``context.build_turn_system_messages`` 的每轮 system 消息拼装——
  真机 llm_node 与评测 run_turn 共用同一份。
- 调主脑：真机走 LiveKit 流式输出与工具调用，评测走 ``brain.reply`` 接口。
  这一段两处本来就不同，保持原样。
- 收尾：回复后处理（打断标记 / 软截断 / 去机器腔 / 复读兜底判定与提示语，
  判定与措辞只此一份）＋轨迹记录（note_agent_turn）。

``run_turn``：回合执行——决策落地（跳过/固定句/指令注入）、调用主脑、
记账并发或串行、回复后处理、记录轨迹。旧循环（live_session / text_sim）
内部改为调用本函数并传入回合控制（policy），对外签名不变（FR-004）。

音频层（垫音、合成、打断）不在此处——留在真机 LiveKit 入口。
"""
from __future__ import annotations

import asyncio
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any

from services.conversation.rules import (
    TRANSCRIPT_MAX_CHARS,
    TurnDecision,
    TurnPolicyEngine,
    brain_led_enabled,
    format_turn_text_with_interruption,
)


def disposition_to_hangup_reason(disposition: str | None):
    """将 SkillEngine 处置标签映射为账本 HangupReason 枚举。"""
    from services.task.schemas import HangupReason

    mapping = {
        "E_hostile": HangupReason.SUPPLIER_REJECTED,
        "F_wrong_number": HangupReason.WRONG_NUMBER,
        "F_assistant": HangupReason.VOICEMAIL,
    }
    return mapping.get(disposition or "", HangupReason.TECHNICAL_ERROR)


def _set_pending_attention(core, note: str | None) -> None:
    if core is None or not note:
        return
    state = getattr(core, "call_state", None)
    if state is not None:
        state.pending_attention = note
    else:
        core.pending_attention = note


def _clear_pending_attention(core) -> None:
    if core is None:
        return
    state = getattr(core, "call_state", None)
    if state is not None:
        state.pending_attention = None
    elif hasattr(core, "pending_attention"):
        core.pending_attention = None


def _record_turn_disposition(core, decision: TurnDecision) -> None:
    if core is None:
        return
    if getattr(core, "ledger", None) is not None:
        core.ledger.hangup_reason = disposition_to_hangup_reason(decision.disposition)
    state = getattr(core, "call_state", None)
    if state is not None and decision.disposition:
        state.last_disposition = decision.disposition


@dataclass
class TurnPlan:
    """plan_turn 的归一化决策结果（真机与评测共用同一映射）。"""

    action: str  # 'skip' | 'hangup' | 'canned' | 'directive' | 'llm'
    reason: str
    decision: TurnDecision


def plan_turn(policy: TurnPolicyEngine, latest_user_text: str) -> TurnPlan:
    """把回合策略决策归一成五类动作（纯函数；不修改除 policy 状态机外的任何状态）。"""
    decision = policy.evaluate_user_turn(latest_user_text)
    if decision.skip_turn:
        action, reason = "skip", "pure_backchannel_ack"
    elif decision.should_hangup and not decision.canned_reply:
        action = "hangup"
        reason = f"skill_{decision.matched_skill_id or 'hangup'}_{decision.disposition or 'immediate'}"
    elif decision.canned_reply is not None:
        action = "canned"
        if decision.matched_skill_id in (None, "hello_ladder", "opening_first_hello"):
            reason = (
                f"hello_ladder_{decision.hello_streak}"
                + ("_hangup" if decision.should_hangup else ("_boost_volume" if decision.boost_volume else ""))
            )
        else:
            reason = f"skill_{decision.matched_skill_id}_{decision.disposition or 'canned'}"
    elif decision.interruption_directive is not None:
        action, reason = "directive", "yield_pass_after_repeated_interruptions"
    else:
        action = "llm"
        reason = (
            f"skill_attention_{decision.matched_skill_id}"
            if decision.attention_note and decision.matched_skill_id
            else "normal"
        )
    return TurnPlan(action=action, reason=reason, decision=decision)


@dataclass
class TurnOutcome:
    """run_turn 的回合产出（调用方据此拼装各自 API 响应）。"""

    action: str = "llm"
    decision: TurnDecision | None = None
    repeat_guard_next: str | None = None
    reply: str | None = None
    hangup: Any = None
    skipped: bool = False
    should_hangup: bool = False
    llm_ms: float | None = None
    first_token_ms: float | None = None
    extract_ms: float | None = None
    regenerated: bool = False
    # FR-011：三种回复处理的触发记录（供调用方写事件，真机与评测口径一致）
    robotic_hits: list[str] = field(default_factory=list)
    interrupted_marked: bool = False
    events: list[dict] = field(default_factory=list)
    plan: TurnPlan | None = field(default=None, repr=False)


# R9：逐字复读兜底相似度阈值（char bigram Jaccard）。
REPEAT_JACCARD_THRESHOLD = 0.80
# P1：句尾/子句复读阈值——专门拦住「前半句换词、后半句照抄同一个问句」。
REPEAT_CLAUSE_JACCARD_THRESHOLD = 0.68
_REPEAT_CLAUSE_SPLIT_RE = re.compile(r"[。！？!?；;]+")
_REPEAT_CLAUSE_MIN_CHARS = 8


def _meaningful_clauses(text: str) -> list[str]:
    return [
        seg.strip()
        for seg in _REPEAT_CLAUSE_SPLIT_RE.split(text or "")
        if len(seg.strip()) >= _REPEAT_CLAUSE_MIN_CHARS
    ]


def detect_verbatim_repeat(previous_ai_texts, reply: str) -> tuple[str | None, float]:
    """逐字复读判定（唯一一份，真机与评测共用）。

    既检查整句 bigram 相似度，也检查句尾/问句子句相似度（≥8 字），防止
    「前半句换词、后半句照抄同一个问句」绕过防复读守卫。
    """
    from services.conversation.de_robotize import char_bigram_jaccard

    reply_clauses = _meaningful_clauses(reply)
    for prev in previous_ai_texts:
        clean = strip_interrupt_tag(prev or "")
        if not clean:
            continue
        similarity = char_bigram_jaccard(clean, reply)
        if similarity > REPEAT_JACCARD_THRESHOLD:
            return clean, similarity
        for prev_clause in _meaningful_clauses(clean):
            for curr_clause in reply_clauses:
                clause_sim = char_bigram_jaccard(prev_clause, curr_clause)
                if clause_sim > REPEAT_CLAUSE_JACCARD_THRESHOLD:
                    return prev_clause, clause_sim
    return None, 0.0


def repeat_guard_text(quoted: str) -> str:
    """复读兜底提示语（唯一一份）。真机下一轮注入，评测当场带反例重生成。"""
    return (
        f"【严禁重复】你刚才说过「{quoted}」，这句已作废，绝不能再重复它或它的变体。"
        "用一句与之前任何一句都不同的全新措辞回应对方；对方已回答过的问题直接推进下一件事。"
    )


# ── brain-led 第 1 步：共用的回合准备段（1.3/1.7/1.9）────────────────────



# 状态类准则当轮最多带一条；优先级 = time_low（最急）> silent（刚被打断双方静默，2.4）
# > thinking（对方久不出声，2.4）> opening（来意未说）> interrupted
GUIDELINE_STATE_PRIORITY = ("time_low", "silent", "thinking", "opening", "interrupted")


def active_guideline_state(
    policy=None, *, time_low: bool = False,
    silent_due: bool = False, thinking_due: bool = False,
) -> str | None:
    """本轮该带哪条状态类准则——只看代码不用听懂话就知道的状态。"""
    if time_low:
        return "time_low"
    if silent_due:
        return "silent"
    if thinking_due:
        return "thinking"
    if policy is not None:
        if getattr(policy, "opening_delivered", True) is False:
            return "opening"
        if getattr(policy, "interruption_streak", 0) >= 1:
            return "interrupted"
    return None


def last_interrupted_played_from_core(core) -> str:
    """统一侧取「上一句实际播出的半句」：被打断标记前的原文（真机由 chat_ctx 取）。"""
    for _role, text in reversed(getattr(core, "turns", [])):
        if (_role or "") == "agent":
            return strip_interrupt_tag(text or "")
    return ""


def guideline_message_for(call_task, state: str | None, *, played_text: str = "") -> str | None:
    """状态类准则消息（唯一拼装）。真机 llm_node 与统一回合函数共用。"""
    if not state:
        return None
    config = getattr(call_task, "prompt_config", None)
    if config is None:
        return None
    matched = config.guidelines_for(state)
    if not matched:
        return None
    guideline = matched[0]
    when = guideline.when
    if state == "interrupted" and played_text:
        # 播出原文附录封顶 24 字：够主脑认出半句，又不撑破每轮变 400 字预算。
        when = f"{when}（你上一句只说到：「{played_text[:24]}」）"
    return f"【本轮准则】\n- {when}→{guideline.do}"


def prepare_brain_led_messages(
    core,
    *,
    policy=None,
    time_low: bool = False,
    silent_due: bool = False,
    thinking_due: bool = False,
    remaining_seconds: float | None = None,
    limit_seconds: float | None = None,
    user_text: str | None = None,
    trace: dict | None = None,
) -> tuple[str | None, str | None]:
    """开关打开时的回合准备段（真机与统一函数共用）：通话情况 + 状态准则。

    返回 (situation, guideline)，调用方各自放到自己的注入点（真机 chat_ctx
    原位换新 / 统一侧 core.turn_situation、core.turn_guideline）。开关关着
    返回 (None, None)，一切照旧。
    上下文收敛（context-facts-not-scripts K3，2026-12-22）：按对方这句话的
    语义换模板的正则分流已删——「这句话像什么」交主脑判断；这里只留
    非语义的状态准则（被打断 / 静默 / 思考 / 快到时限）与事实。
    ``trace`` 传入字典时写入本次准备段的状态决策，供白盒快照记录。
    """
    from services.conversation.context import build_situation_card

    state = active_guideline_state(
        policy, time_low=time_low, silent_due=silent_due, thinking_due=thinking_due,
    )
    if trace is not None:
        trace.update(state=state)
    just_now = None
    played_text = ""
    if state == "interrupted":
        played_text = last_interrupted_played_from_core(core)
        if played_text:
            just_now = f"你上一句只说到「{played_text[:40]}」就被打断"

    call_task = getattr(core, "call_task", None)
    state_obj = getattr(core, "call_state", None)
    settings = getattr(state_obj, "settings", None)
    enable_read_tag = True if settings is None else bool(settings.enable_turn_read_tag)

    card = build_situation_card(
        core,
        remaining_seconds=remaining_seconds,
        limit_seconds=limit_seconds,
        just_now=just_now,
    )
    if trace is not None:
        trace["situation_card"] = card.to_trace_dict()
    situation = card.render(enable_turn_read_tag=enable_read_tag)
    guideline = guideline_message_for(call_task, state, played_text=played_text)
    return situation, guideline


def strip_interrupt_tag(text: str) -> str:
    return text.replace("（被打断，后半句对方没听到）", "").strip()


def mark_interrupted_history(core, interruption_streak: int) -> bool:
    """FR-011 处理三：给最近一条 AI 轨迹打上「后半句对方没听到」标记。

    只标记本轮之前的那条 assistant 轮；已带标记则跳过（幂等），
    避免真机与评测各自再实现一份。返回本次是否新打了标记。
    """
    if interruption_streak < 1:
        return False
    for idx in range(len(core.turns) - 1, -1, -1):
        role, text = core.turns[idx]
        if role != "agent":
            continue
        marked = format_turn_text_with_interruption(text, interrupted=True)
        if marked == text:
            return False
        core.turns[idx] = ("agent", marked)
        return True
    return False


def _contact_guard_args(core) -> tuple[str | None, list[str]]:
    """提取 colleague_wechat_id 与对方已报过的手机号白名单，供 0ms 防编造护栏使用。"""
    if core is None:
        return None, []
    facts = getattr(getattr(core, "call_task", None), "buyer_facts", None)
    colleague_wx = (getattr(facts, "colleague_wechat_id", "") or "").strip() if facts is not None else ""
    allowed: list[str] = []
    state = getattr(core, "call_state", None)
    if state is not None and getattr(state, "phone_digits_completed", ""):
        allowed.append(state.phone_digits_completed)
    for role, text in getattr(core, "turns", None) or []:
        if role != "agent":
            for m in re.finditer(r"1[3-9]\d{9}", re.sub(r"[\s\-]+", "", text or "")):
                allowed.append(m.group(0))
    return colleague_wx, allowed


def _de_robotize(reply: str, core=None) -> tuple[str, list[str]]:
    """FR-011 处理二：0ms 确定性去掉机器腔表达 + 防编造微信号/手机号（不二次调用模型）。"""
    from services.conversation.de_robotize import de_robotize_text

    colleague_wx, allowed_numbers = _contact_guard_args(core)
    return de_robotize_text(
        reply,
        colleague_wechat_id=colleague_wx,
        allowed_numbers=allowed_numbers,
    )


def postprocess_reply(
    core, reply: str, *, interruption_streak: int = 0, mark_history: bool = True
) -> tuple[str, dict]:
    """FR-011 处理二、三的确定性部分：打断标记 + 被打断软截断 + 去机器腔。

    复读兜底见 ``_record_repeat_guard``（命中记反例，下一轮注入）。
    ``mark_history=False`` 时只做文本处理（标记已在回合开始前打过，
    避免把本轮自己刚写进轨迹的回复误标成「被打断」）。
    返回 (处理后文本, 触发记录)。
    """
    record: dict = {"interrupted_tagged": False, "robotic_hits": [], "soft_cut": False, "turn_read": None}
    if mark_history:
        record["interrupted_tagged"] = mark_interrupted_history(core, interruption_streak)
    if not reply:
        return reply, record
    from services.conversation.de_robotize import strip_turn_read_tag

    reply, read_note = strip_turn_read_tag(reply)
    record["turn_read"] = read_note
    if not reply.strip() and read_note:
        # 兜底：模型偶尔只吐 <r>...</r> 未吐正文，避免 AI 整轮哑巴。
        reply = "嗯，您继续说。"
        record["empty_after_read_tag"] = True
    cleaned, hits = _de_robotize(reply, core=core)
    record["robotic_hits"] = hits
    return cleaned, record


def _record_repeat_guard(core, reply: str) -> str | None:
    """逐字复读兜底：新回复与最近两条 AI 消息高度重合时，带显式反例重生成一次。

    上下文收敛（K6 收口）：文字侧与真机同一机制同一字段——命中后把反例写进
    ``call_state.repeat_guard``，下一轮由 ``build_turn_system_messages`` 注入并
    消费一次；文字侧不再当场重生成（实验证明重生成拿不到新内容，且与真机
    行为分叉）。判定与提示语仍只有一份：``detect_verbatim_repeat`` /
    ``repeat_guard_text``。返回反例文本（未命中返回 None）。
    """
    prev_agents = [t for r, t in reversed(core.turns[:-1]) if r == "agent"][:2]
    quoted_full, _similarity = detect_verbatim_repeat(prev_agents, reply) if reply else (None, 0.0)
    if quoted_full is None:
        return None
    guard = repeat_guard_text(quoted_full[:60])
    state = getattr(core, "call_state", None)
    if state is not None:
        state.repeat_guard = guard
    else:
        core.repeat_guard = guard  # 没挂 CallState 的替身/旧调用方走本地兜底
    return guard


async def _apply_postprocess(
    core, brain, directive, snapshot, reply: str, *, interruption_streak: int, outcome: "TurnOutcome"
) -> tuple[str, Any]:
    """FR-011：三种回复处理（打断标记 / 去机器腔 / 复读重生成）统一入口。"""
    original = reply
    reply, record = postprocess_reply(
        core, reply, interruption_streak=interruption_streak, mark_history=False
    )
    outcome.interrupted_marked = bool(record["interrupted_tagged"]) or outcome.interrupted_marked
    if record["interrupted_tagged"]:
        outcome.events.append({"step": "interrupted_tag"})
    if record["soft_cut"]:
        outcome.events.append(
            {"step": "soft_cut_after_interrupt", "before": len(original), "after": len(reply)}
        )
    if record["robotic_hits"]:
        outcome.robotic_hits = list(record["robotic_hits"])
        outcome.events.append({"step": "de_robotize", "hits": list(record["robotic_hits"])})
    if record.get("turn_read"):
        outcome.events.append({"step": "voice.turn_read", "note": record["turn_read"]})
    guard = _record_repeat_guard(core, reply)
    if guard:
        outcome.repeat_guard_next = guard
        outcome.events.append({"step": "repeat_guard_next"})
    outcome.regenerated = reply != original
    return reply, None



def begin_turn(
    core,
    *,
    policy: TurnPolicyEngine | None = None,
    user_text: str = "",
    remaining_seconds: float | None = None,
    interruption_streak: int = 0,
    plan: "TurnPlan | None" = None,
    prepare_context: bool = True,
) -> TurnOutcome:
    """buyer-talk 5.4（B2）：一轮的②「开始一轮」——决策落地与主脑输入拼装。

    skip/canned 的落地（写轨迹、固定句、挂断原因）、上一句被打断的历史标记、
    「通话情况 + 本轮准则」的拼装全部只在这里；两个入口不再各写一遍。
    返回的 TurnOutcome.skip / .canned_reply / .should_hangup 由入口落地各自的
    出声方式（真机流式吐固定句/文字直接返回）。
    ``core`` 为 None（没挂编排器的会话）时只做回合决策，不写轨迹、不拼准备段。
    """
    outcome = TurnOutcome()
    if policy is not None and (user_text or plan is not None):
        state = getattr(core, "call_state", None) if core is not None else None
        if state is not None:
            state.canned_played_this_turn = False
        plan = plan or plan_turn(policy, user_text)
        outcome.action, outcome.decision, outcome.plan = plan.action, plan.decision, plan
        if plan.action == "skip":
            outcome.skipped = True
            return outcome
        if plan.action == "hangup":
            outcome.reply = ""
            outcome.should_hangup = True
            _record_turn_disposition(core, plan.decision)
            return outcome
        if plan.action == "canned":
            if state is not None:
                state.canned_played_this_turn = True
            outcome.reply = plan.decision.canned_reply
            outcome.should_hangup = plan.decision.should_hangup
            if plan.decision.should_hangup:
                _record_turn_disposition(core, plan.decision)
            return outcome
        if plan.decision.attention_note:
            _set_pending_attention(core, plan.decision.attention_note)
        if core is not None:
            core.interruption_directive = plan.decision.interruption_directive
    if interruption_streak >= 1 and core is not None:
        outcome.interrupted_marked = mark_interrupted_history(core, interruption_streak)
        if outcome.interrupted_marked:
            outcome.events.append({"step": "interrupted_tag"})
    if prepare_context and policy is not None and core is not None:
        from services.conversation.rules import WRAPUP_MARGIN_S

        time_low = remaining_seconds is not None and remaining_seconds < WRAPUP_MARGIN_S
        limit_seconds = getattr(
            getattr(getattr(core, "call_task", None), "guardrails", None),
            "max_duration_seconds", None,
        )
        situation, guideline = prepare_brain_led_messages(
            core, policy=policy, time_low=time_low,
            remaining_seconds=remaining_seconds, limit_seconds=limit_seconds,
            user_text=user_text,
        )
        core.turn_situation, core.turn_guideline = situation, guideline
    return outcome


async def finish_turn(
    core,
    brain,
    directive,
    snapshot,
    reply: str,
    *,
    interruption_streak: int = 0,
    outcome: "TurnOutcome | None" = None,
) -> tuple[str, Any]:
    """buyer-talk 5.4（B2）：一轮的③「说完一轮」——后处理与轨迹记录。

    打断标记记录 / 软截断 / 去机器腔 / 复读重生成 / 写轨迹只在这里。
    返回 (说出口的话, 挂断信号)。"""
    outcome = outcome or TurnOutcome()
    if reply:
        core.note_agent_turn(reply)
    reply, hangup = await _apply_postprocess(
        core, brain, directive, snapshot, reply,
        interruption_streak=interruption_streak, outcome=outcome,
    )
    return reply, hangup


async def run_turn(
    core,
    brain,
    *,
    policy: TurnPolicyEngine | None = None,
    user_text: str = "",
    remaining_seconds: float | None = None,
    mode: str = "sequential",  # 'sequential' | 'concurrent'（decoupled 双脑并发）
    extract: bool = True,
    force_snapshot: bool = False,
    postprocess: bool = True,
    directive=None,
    snapshot: str | None = None,
    interruption_streak: int = 0,
    plan: "TurnPlan | None" = None,
) -> TurnOutcome:
    """统一回合执行：决策 → 记账 → 主脑 → 回复后处理 → 轨迹记录。

    mode='concurrent'（decoupled 主路径）：主脑与记账脑并发，主脑只看到
    上一轮为止的账本事实 + 本轮原话；回复后处理照常。
    mode='sequential'：先记账再回复（文字演练与非 decoupled / 跳过提取轮）。
    调用方已有归一决策（plan_turn 只允许跑一次）时经 ``plan`` 传入；
    skip/canned 的落地（写轨迹、固定句、挂断原因）都发生在本函数内。
    全链路白盒（文字侧）：决策留痕写在 ``core.turn_trace``，主脑调用处据此发
    context 快照；本轮每次主脑调用的输出来不及当场发（后面还有后处理），
    先记在 ``outputs`` 里，本轮结束由 ``flush_text_turn_outputs`` 一起发出。
    """
    from services.conversation.context import emit_text_canned_turn, flush_text_turn_outputs

    outcome = TurnOutcome()
    # 账本记到第几句：并发模式下主脑开工时本轮提取还没开始，主脑看到的是上一轮为止的账本。
    ledger_turn_id = core.turn_id - (1 if mode == "concurrent" or not extract else 0)
    core.turn_trace = {
        "user_text": user_text, "outputs": [], "ledger_turn_id": ledger_turn_id,
    }

    # ── 1. 回合决策（仅 decoupled 提供 policy）──
    # 调用方已传入归一决策（plan）时，即使是空话轮也要落地（drive_turn 收口前
    # 对空文本同样跑过 plan_turn 并同步状态）；没有预计算时仍要求有话轮文本。
    if policy is not None and (user_text or plan is not None):
        state = getattr(core, "call_state", None)
        if state is not None:
            state.canned_played_this_turn = False
        plan = plan or plan_turn(policy, user_text)
        outcome.action, outcome.decision, outcome.plan = plan.action, plan.decision, plan
        core.turn_trace.update(policy_action=plan.action, policy_reason=plan.reason)
        if plan.action == "skip":
            outcome.skipped = True
            emit_text_canned_turn(core, None)
            return outcome
        if plan.action == "hangup":
            outcome.reply = ""
            outcome.should_hangup = True
            _record_turn_disposition(core, plan.decision)
            emit_text_canned_turn(core, None)
            return outcome
        if plan.action == "canned":
            if state is not None:
                state.canned_played_this_turn = True
            core.note_agent_turn(plan.decision.canned_reply)
            outcome.reply = plan.decision.canned_reply
            outcome.should_hangup = plan.decision.should_hangup
            if plan.decision.should_hangup:
                _record_turn_disposition(core, plan.decision)
            emit_text_canned_turn(core, plan.decision.canned_reply)
            return outcome
        if plan.decision.attention_note:
            _set_pending_attention(core, plan.decision.attention_note)
        core.interruption_directive = plan.decision.interruption_directive

    # ── FR-011 处理三：上一句被打断 → 先打「只播到一半」标记，主脑本轮就能看到 ──
    if interruption_streak >= 1:
        outcome.interrupted_marked = mark_interrupted_history(core, interruption_streak)
        if outcome.interrupted_marked:
            outcome.events.append({"step": "interrupted_tag"})

    # ── 固定 4 槽位统一上下文装配（Deep Module 唯一入口）──
    trace: dict = {}
    if policy is not None:
        from services.conversation.context import assemble_turn_context
        from services.conversation.rules import WRAPUP_MARGIN_S as _WRAPUP

        time_low = remaining_seconds is not None and remaining_seconds < _WRAPUP
        limit_seconds = getattr(
            getattr(getattr(core, "call_task", None), "guardrails", None),
            "max_duration_seconds", None,
        )
        assembled = assemble_turn_context(
            core,
            policy=policy,
            time_low=time_low,
            remaining_seconds=remaining_seconds,
            limit_seconds=limit_seconds,
            consume_repeat_guard=False,
            consume_attention=False,
        )
        core.turn_situation = assembled.situation_text
        core.turn_guideline = assembled.guideline_text
        trace.update(state=assembled.state, slots=assembled.to_slots_trace())
        core.turn_trace.update(trace)

    # ── 2. 记账与主脑调用 ──
    if mode == "concurrent":
        reply_task = asyncio.create_task(brain.reply(core, directive, None))

        async def _timed_extract() -> float:
            # 记账耗时由记账任务自己量：以前量的是「回合结束 − 开始记账」，恒 ≥ 主脑用时。
            started = time.monotonic()
            await core.extract_and_reduce()
            return time.monotonic() - started

        extract_task = asyncio.create_task(_timed_extract())
        t_reply = time.monotonic()
        reply, hangup = await reply_task
        _clear_pending_attention(core)
        outcome.llm_ms = round((time.monotonic() - t_reply) * 1000, 1)
        first = getattr(brain, "last_first_token_seconds", None)
        outcome.first_token_ms = round(first * 1000, 1) if first is not None else None
        outcome.extract_ms = round((await extract_task) * 1000, 1)
        # ── ③「说完一轮」（5.4：只在这里）──
        if postprocess:
            reply, hangup_after = await finish_turn(
                core, brain, directive, None, reply,
                interruption_streak=interruption_streak, outcome=outcome,
            )
            if hangup_after is not None:
                hangup = hangup_after
        else:
            core.note_agent_turn(reply)
        outcome.reply, outcome.hangup = reply, hangup
        flush_text_turn_outputs(core, outcome)
        return outcome

    # sequential：先记账（可选）→ 主脑 → 轨迹。
    if extract:
        t_extract = time.monotonic()
        await core.extract_and_reduce()
        outcome.extract_ms = round((time.monotonic() - t_extract) * 1000, 1)
    t_reply = time.monotonic()
    reply, hangup = await brain.reply(core, directive, snapshot)
    _clear_pending_attention(core)
    outcome.llm_ms = round((time.monotonic() - t_reply) * 1000, 1)
    first = getattr(brain, "last_first_token_seconds", None)
    outcome.first_token_ms = round(first * 1000, 1) if first is not None else None
    # ── ③「说完一轮」：后处理与轨迹（5.4：只在这里；文字演练/桥/离线与真机口径一致）──
    if postprocess:
        reply, hangup_after = await finish_turn(
            core, brain, directive, snapshot, reply,
            interruption_streak=interruption_streak, outcome=outcome,
        )
        if hangup_after is not None:
            hangup = hangup_after
    outcome.reply, outcome.hangup = reply, hangup
    flush_text_turn_outputs(core, outcome)
    return outcome


# ── buyer-talk 第 2 步（2.2）：单轮主体从 live_session.drive_turn 原样搬入 ─────
# drive_turn 只保留「还原状态 → 调 advance_turn → 保存状态 → 拼返回」；
# 一轮内的顺序（护栏 → 回合控制重建 → 账本收尾分支 → run_turn → 产出归一）
# 只写在这里。纯搬家，行为不变；对外签名（drive_turn / step_live_session）不变。


def _can_finish(core) -> tuple[bool, str]:
    """判定本通现在能不能结束（原 live_session._can_finish 随单轮主体一并搬入）。"""
    from services.ledger.goal_manager import can_end_call
    from services.task.schemas import HangupReason

    reason = core.ledger.hangup_reason or HangupReason.NORMAL_COMPLETION
    return can_end_call(core.ledger, reason)


def _zero_usage() -> dict[str, int]:
    return {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0}


async def advance_turn(
    core,
    *,
    supplier_text: str,
    remaining_seconds: float,
    mode: str = "live",
    build_responder,
    hello_streak: int = 0,
    interruption_streak: int = 0,
) -> dict[str, Any]:
    """单轮主体（评测入口与文字侧循环共用）。

    调用方负责：还原会话状态、传入口径（hello/interruption 连击、mode、
    responder 工厂）、调用后保存状态并拼 API 返回。返回 dict 携带拼返回
    所需的全部字段，以及需要写回会话状态的 hello_streak / interruption_streak。
    """
    signal = core.apply_instant_turn(supplier_text, remaining_seconds=remaining_seconds)
    guardrails_triggered = bool(signal.budget_probed or signal.order_pushed or signal.instant_events)
    hangup_reason = core.ledger.hangup_reason.value if core.ledger.hangup_reason else None

    extract_ms: float | None = None
    # 第一轮精简改造：≤4 字且无数字的纯口癖（喂/嗯/好/行）没有可记账事实，跳过 LLM 提取。
    # Phase 1：策略逻辑统一从 services/conversation.rules 导入（FR-001/FR-006）。
    from services.conversation.rules import (
        TurnPolicyEngine,
        should_skip_extraction,
    )

    skip_extract = should_skip_extraction(supplier_text)

    # 代码级回合控制器：三级连喂阶梯 + 思考口癖静默（唯一主路径）。
    from services.conversation.prompt_builder import _brief_supplier
    _supplier_short = _brief_supplier(core.call_task.supplier.name)
    _skill_overrides = getattr(
        getattr(core.call_task, "prompt_config", None), "skill_overrides", None
    )
    policy = TurnPolicyEngine(
        supplier_short=_supplier_short,
        opening_line=f"喂您好，是{_supplier_short}那边吧？" if _supplier_short else "",
        call_state=getattr(core, "call_state", None),
        skill_overrides=_skill_overrides,
    )
    policy.hello_streak = hello_streak
    if any(r == "agent" for r, _ in core.turns[:-1]):
        policy.mark_opening_delivered()
    last_agent = next((t for r, t in reversed(core.turns[:-1]) if r == "agent"), "")
    if "（被打断" in last_agent:
        policy.interruption_streak = interruption_streak + 1
    else:
        policy.interruption_streak = 0
    plan = plan_turn(policy, supplier_text)
    hello_streak = plan.decision.hello_streak
    interruption_streak = policy.interruption_streak
    directive = core.next_directive(remaining_seconds=remaining_seconds)
    agent_reply, hangup = None, None
    llm_ms: float | None = None
    llm_first_token_ms: float | None = None
    responder = build_responder()
    if not skip_extract:
        outcome = await run_turn(
            core,
            responder,
            mode="concurrent",
            extract=True,
            postprocess=True,
            directive=directive,
            interruption_streak=interruption_streak,
            policy=policy,
            user_text=supplier_text,
            plan=plan,
        )
    else:
        outcome = await run_turn(
            core,
            responder,
            mode="sequential",
            extract=False,
            force_snapshot=False,
            postprocess=True,
            interruption_streak=interruption_streak,
            policy=policy,
            user_text=supplier_text,
            plan=plan,
        )
    if outcome.skipped:
        # R9：已开场后纯「嗯/啊/呃」思考口癖静默跳过本轮（0ms LLM、空回复）。
        allowed_done, _ = _can_finish(core)
        return {
            "agent_reply": "",
            "skipped_turn": True,
            "hangup_reason": hangup_reason,
            "can_finish": allowed_done,
            "guardrails_triggered": guardrails_triggered,
            "extract_latency_ms": 0.0,
            "llm_latency_ms": 0.0,
            "llm_first_token_ms": 0.0,
            "usage": _zero_usage(),
            "hello_streak": hello_streak,
            "interruption_streak": interruption_streak,
        }
    if outcome.action == "hangup":
        hangup_reason = (
            core.ledger.hangup_reason.value
            if getattr(core, "ledger", None) is not None and core.ledger.hangup_reason is not None
            else disposition_to_hangup_reason(
                outcome.decision.disposition if outcome.decision is not None else None
            ).value
        )
        allowed_done, _ = _can_finish(core)
        return {
            "agent_reply": "",
            "skipped_turn": False,
            "hangup_reason": hangup_reason,
            "can_finish": allowed_done or outcome.should_hangup,
            "guardrails_triggered": guardrails_triggered,
            "extract_latency_ms": 0.0,
            "llm_latency_ms": 0.0,
            "llm_first_token_ms": 0.0,
            "usage": _zero_usage(),
            "hello_streak": hello_streak,
            "interruption_streak": interruption_streak,
        }
    if outcome.action == "canned":
        if outcome.should_hangup:
            hangup_reason = (
                core.ledger.hangup_reason.value
                if getattr(core, "ledger", None) is not None and core.ledger.hangup_reason is not None
                else disposition_to_hangup_reason(
                    outcome.decision.disposition if outcome.decision is not None else None
                ).value
            )
        allowed_done, _ = _can_finish(core)
        return {
            "agent_reply": outcome.reply or "",
            "skipped_turn": False,
            "hangup_reason": hangup_reason,
            "can_finish": allowed_done or outcome.should_hangup,
            "guardrails_triggered": guardrails_triggered,
            "extract_latency_ms": 0.0,
            "llm_latency_ms": 0.0,
            "llm_first_token_ms": 0.0,
            "usage": _zero_usage(),
            "hello_streak": hello_streak,
            "interruption_streak": interruption_streak,
        }
    agent_reply = outcome.reply
    hangup = outcome.hangup
    llm_ms = outcome.llm_ms
    llm_first_token_ms = outcome.first_token_ms
    if outcome.extract_ms is not None:
        extract_ms = outcome.extract_ms
    if hangup is not None:
        hangup_reason = core.ledger.hangup_reason.value if core.ledger.hangup_reason else hangup.value

    allowed_done, _ = _can_finish(core)
    # M5 cost ledger: per-turn LLM usage delta (responder + extractor are per-turn
    # instances, so their counters are exactly this turn's delta).
    usage = {
        "llm_calls": int(getattr(responder, "call_count", 0) or 0)
        + int(getattr(core.extractor, "call_count", 0) or 0),
        "prompt_tokens": int(getattr(responder, "prompt_tokens", 0) or 0)
        + int(getattr(core.extractor, "prompt_tokens", 0) or 0),
        "completion_tokens": int(getattr(responder, "completion_tokens", 0) or 0)
        + int(getattr(core.extractor, "completion_tokens", 0) or 0),
    }
    return {
        "agent_reply": agent_reply,
        "skipped_turn": False,
        "hangup_reason": hangup_reason,
        "can_finish": allowed_done,
        "guardrails_triggered": guardrails_triggered,
        "extract_latency_ms": extract_ms,
        "llm_latency_ms": llm_ms,
        "llm_first_token_ms": llm_first_token_ms,
        "usage": usage,
        "hello_streak": hello_streak,
        "interruption_streak": interruption_streak,
    }

def finish_turn_streaming(
    core,
    reply: str,
    *,
    freq_tracker=None,
    recent_ai_utterances: list[str] | None = None,
    journal=None,
    turn_id=None,
    robotic_hits: list[str] | None = None,
) -> tuple[str, str | None]:
    """buyer-talk 5.6（M1.3）：流式入口的③「说完一轮」——顺序只在 turn.py。

    流式无法回滚重生成：复读只做检测并把反例交给下一轮（与 finish_turn 的
    重生成语义对齐：不让同一句再出现）。返回 (正文, 下一轮反例或 None)。
    """
    from services.conversation.de_robotize import strip_turn_read_tag
    from services.conversation.turn import detect_verbatim_repeat, repeat_guard_text

    cleaned_reply, read_note = strip_turn_read_tag(reply or "")
    raw_text = cleaned_reply[:TRANSCRIPT_MAX_CHARS]
    if read_note and journal is not None:
        journal.emit("turn_read", {"turn_id": turn_id, "note": read_note})
    if freq_tracker is not None and raw_text:
        freq_tracker.record_turn(raw_text)
    if robotic_hits and journal is not None:
        journal.emit('postprocess_de_robotize', {
            'turn_id': turn_id, 'hits': sorted(set(robotic_hits)),
        })
    repeat_guard = None
    if raw_text and recent_ai_utterances:
        prev_played = list(reversed(recent_ai_utterances[-2:]))
        quoted_full, similarity = detect_verbatim_repeat(prev_played, raw_text)
        if quoted_full is not None:
            repeat_guard = repeat_guard_text(quoted_full[:60])
            if journal is not None:
                journal.emit('postprocess_repeat_detected', {
                    'turn_id': turn_id, 'similarity': similarity,
                })
    return raw_text, repeat_guard
