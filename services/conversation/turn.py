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


@dataclass
class TurnPlan:
    """plan_turn 的归一化决策结果（真机与评测共用同一映射）。"""

    action: str  # 'skip' | 'canned' | 'directive' | 'llm'
    reason: str
    decision: TurnDecision


def plan_turn(policy: TurnPolicyEngine, latest_user_text: str) -> TurnPlan:
    """把回合策略决策归一成四类动作（纯函数；不修改除 policy 状态机外的任何状态）。"""
    decision = policy.evaluate_user_turn(latest_user_text)
    if decision.skip_turn:
        action, reason = "skip", "pure_backchannel_ack"
    elif decision.canned_reply is not None:
        action = "canned"
        reason = (
            f"hello_ladder_{decision.hello_streak}"
            + ("_hangup" if decision.should_hangup else ("_boost_volume" if decision.boost_volume else ""))
        )
    elif decision.interruption_directive is not None:
        action, reason = "directive", "yield_pass_after_repeated_interruptions"
    else:
        action, reason = "llm", "normal"
    return TurnPlan(action=action, reason=reason, decision=decision)


@dataclass
class TurnOutcome:
    """run_turn 的回合产出（调用方据此拼装各自 API 响应）。"""

    action: str = "llm"
    decision: TurnDecision | None = None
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


# R9：刚被打断后的一轮必须短——真机里对方刚抢过话，长句必然再次被掐。
_POST_INTERRUPT_CUT_STOP_RE = re.compile(r"[，。！？；,]")
_POST_INTERRUPT_CUT_MAX = 24
_POST_INTERRUPT_CUT_SOFT_END = 26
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
    """本轮该带哪条状态类准则——只看代码不用听懂话就知道的状态（spec D5）。

    silent_due / thinking_due 由真机静音看门狗（2.4）置位：刚被打断双方静默
    → silent；主脑问完对方久不出声 → thinking。
    """
    from services.conversation.rules import brain_led_enabled

    if not brain_led_enabled():
        return None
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
    ``trace`` 传入字典时写入本次准备段的决策（state / turn_mode / turn_mode_reason），
    供白盒快照记录「为什么这么拼」——只记录不改变行为。
    """
    from services.conversation.context import render_situation_message
    from services.conversation.rules import brain_led_enabled
    from services.conversation.turn_mode import (
        classify_turn_mode,
        compute_dialogue_budget,
        respond_only_message,
        wechat_handoff_message,
    )

    if not brain_led_enabled():
        return None, None
    state = active_guideline_state(
        policy, time_low=time_low, silent_due=silent_due, thinking_due=thinking_due,
    )
    just_now = None
    played_text = ""
    if state == "interrupted":
        played_text = last_interrupted_played_from_core(core)
        if played_text:
            just_now = f"你上一句只说到「{played_text[:40]}」就被打断"

    budget_hint = compute_dialogue_budget(core).render_hint()
    call_task = getattr(core, "call_task", None)
    read_tag_hint = "先写<r>意图|状态|重点</r>（≤15字，不播报）再说口语正文。"

    def _note(mode: str | None, reason: str | None) -> None:
        if trace is not None:
            trace.update(state=state, turn_mode=mode, turn_mode_reason=reason)

    # P2 + 真人化改造：分离「纯回应 / 转微信收尾 / 目标推进」——
    # 对方喊喂、问身份、质疑机器人、要求加微信时，本轮不把 Goal 缺项清单塞进主脑上下文。
    # 只判当轮明确传入的 user_text（避免误读 core.turns 里上一轮残留的「喂」）；
    # 看门狗静音/思考催问和快到时限收尾始终保留准则。
    if user_text is not None and state not in ("time_low", "silent", "thinking"):
        turn_mode = classify_turn_mode(user_text)
        _note(turn_mode.mode, turn_mode.reason)
        if turn_mode.mode == "wechat_handoff":
            situation = wechat_handoff_message(call_task, budget_hint=budget_hint)
            return f"{situation}\n{read_tag_hint}", None
        if turn_mode.mode == "respond_only":
            situation = respond_only_message(
                turn_mode.reason, call_task=call_task, budget_hint=budget_hint
            )
            return f"{situation}\n{read_tag_hint}", None

    _note(None, None)
    situation = render_situation_message(
        core,
        remaining_seconds=remaining_seconds,
        limit_seconds=limit_seconds,
        just_now=just_now,
    )
    if situation:
        extra = f"\n{budget_hint}\n{read_tag_hint}" if budget_hint else f"\n{read_tag_hint}"
        situation = f"{situation}{extra}"
    guideline = guideline_message_for(call_task, state, played_text=played_text)
    return situation, guideline


def _soft_cut_after_interrupt(reply: str, interruption_streak: int) -> str:
    """被打断后的首轮软截断：到第一处句末停顿，超 26 字在 24 字硬截补标点。"""
    if interruption_streak < 1 or not reply:
        return reply
    stop = _POST_INTERRUPT_CUT_STOP_RE.search(reply)
    cut = stop.end() if stop and stop.end() <= _POST_INTERRUPT_CUT_SOFT_END else _POST_INTERRUPT_CUT_MAX
    if len(reply) > cut:
        trimmed = reply[:cut].rstrip("， 、—-")
        return trimmed + ("？" if trimmed.endswith(("吗", "呢", "吧")) else "。")
    return reply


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


def _de_robotize(reply: str) -> tuple[str, list[str]]:
    """FR-011 处理二：0ms 确定性去掉机器腔表达（不二次调用模型）。"""
    from services.conversation.de_robotize import de_robotize_text

    return de_robotize_text(reply)


def postprocess_reply(
    core, reply: str, *, interruption_streak: int = 0, mark_history: bool = True
) -> tuple[str, dict]:
    """FR-011 处理二、三的确定性部分：打断标记 + 被打断软截断 + 去机器腔。

    复读重生成需要调用主脑，见 ``_maybe_regenerate_repeat``（异步）。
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
    cut = reply
    if not brain_led_enabled():
        # brain-led（1.7/N5）：开关打开时不再做被打断后的软截断——它和
        # 「先回应插话，再把没问完的问完」冲突；开关关着保持原样。
        cut = _soft_cut_after_interrupt(reply, interruption_streak)
    record["soft_cut"] = cut != reply
    cleaned, hits = _de_robotize(cut)
    record["robotic_hits"] = hits
    return cleaned, record


async def _maybe_regenerate_repeat(
    core, brain, directive, snapshot, reply: str
) -> tuple[str, Any, bool]:
    """逐字复读兜底：新回复与最近两条 AI 消息高度重合时，带显式反例重生成一次。

    判定与提示语来自共用的 ``detect_verbatim_repeat`` / ``repeat_guard_text``
    （真机下一轮注入与评测当场重生成共用同一份，REQ-17 收口）。
    返回 (回复, 挂断信号, 是否触发了重生成)。
    """
    prev_agents = [t for r, t in reversed(core.turns[:-1]) if r == "agent"][:2]
    quoted_full, _similarity = detect_verbatim_repeat(prev_agents, reply) if reply else (None, 0.0)
    if quoted_full is None:
        return reply, None, False
    quoted = quoted_full[:60]
    core.interruption_directive = repeat_guard_text(quoted)
    try:
        new_reply, hangup = await brain.reply(core, directive, snapshot)
    finally:
        core.interruption_directive = None
    core.turns.pop()  # 撤销复读轮，只保留新回复
    core.note_agent_turn(new_reply)
    return new_reply, hangup, True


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
    reply, hangup, regenerated = await _maybe_regenerate_repeat(
        core, brain, directive, snapshot, reply
    )
    if regenerated:
        outcome.events.append({"step": "repeat_regenerated"})
    outcome.regenerated = reply != original
    return reply, hangup



def begin_turn(
    core,
    *,
    policy: TurnPolicyEngine | None = None,
    user_text: str = "",
    remaining_seconds: float | None = None,
    interruption_streak: int = 0,
    plan: "TurnPlan | None" = None,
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
        plan = plan or plan_turn(policy, user_text)
        outcome.action, outcome.decision, outcome.plan = plan.action, plan.decision, plan
        if plan.action == "skip":
            outcome.skipped = True
            return outcome
        if plan.action == "canned":
            outcome.reply = plan.decision.canned_reply
            outcome.should_hangup = plan.decision.should_hangup
            if plan.decision.should_hangup and getattr(core, "ledger", None) is not None:
                from services.task.schemas import HangupReason

                core.ledger.hangup_reason = HangupReason.TECHNICAL_ERROR
            return outcome
        if core is not None:
            core.interruption_directive = plan.decision.interruption_directive
    if interruption_streak >= 1 and core is not None:
        outcome.interrupted_marked = mark_interrupted_history(core, interruption_streak)
        if outcome.interrupted_marked:
            outcome.events.append({"step": "interrupted_tag"})
    if policy is not None and core is not None:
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
        plan = plan or plan_turn(policy, user_text)
        outcome.action, outcome.decision, outcome.plan = plan.action, plan.decision, plan
        core.turn_trace.update(policy_action=plan.action, policy_reason=plan.reason)
        if plan.action == "skip":
            outcome.skipped = True
            emit_text_canned_turn(core, None)
            return outcome
        if plan.action == "canned":
            core.note_agent_turn(plan.decision.canned_reply)
            outcome.reply = plan.decision.canned_reply
            outcome.should_hangup = plan.decision.should_hangup
            if plan.decision.should_hangup and getattr(core, "ledger", None) is not None:
                # 三级连喂第 3 级的固定句挂断：账本记挂断原因（原 drive_turn 落地逻辑）。
                from services.task.schemas import HangupReason

                core.ledger.hangup_reason = HangupReason.TECHNICAL_ERROR
            emit_text_canned_turn(core, plan.decision.canned_reply)
            return outcome
        core.interruption_directive = plan.decision.interruption_directive

    # ── FR-011 处理三：上一句被打断 → 先打「只播到一半」标记，主脑本轮就能看到 ──
    if interruption_streak >= 1:
        outcome.interrupted_marked = mark_interrupted_history(core, interruption_streak)
        if outcome.interrupted_marked:
            outcome.events.append({"step": "interrupted_tag"})

    # ── brain-led 准备段（1.3/1.7/1.9）：通话情况 + 状态准则，写在本轮 core 上 ──
    # 真机 llm_node 用同一个 prepare 函数拼出逐字相同的消息后注入 chat_ctx。
    trace: dict = {}
    if policy is not None:
        # buyer-talk 5.4：40 秒只留一个名字（rules.WRAPUP_MARGIN_S）。
        from services.conversation.rules import WRAPUP_MARGIN_S as _WRAPUP

        time_low = remaining_seconds is not None and remaining_seconds < _WRAPUP
        limit_seconds = getattr(
            getattr(getattr(core, "call_task", None), "guardrails", None),
            "max_duration_seconds", None,
        )
        situation, guideline = prepare_brain_led_messages(
            core, policy=policy, time_low=time_low,
            remaining_seconds=remaining_seconds, limit_seconds=limit_seconds,
            user_text=user_text, trace=trace,
        )
        core.turn_situation, core.turn_guideline = situation, guideline
        core.turn_trace.update(trace)

    # ── 2. 记账与主脑调用 ──
    if mode == "concurrent":
        directive = directive if directive is not None else core.next_directive(remaining_seconds=remaining_seconds)
        reply_task = asyncio.create_task(brain.reply(core, directive, None))

        async def _timed_extract() -> float:
            # 记账耗时由记账任务自己量：以前量的是「回合结束 − 开始记账」，恒 ≥ 主脑用时。
            started = time.monotonic()
            await core.extract_and_reduce()
            return time.monotonic() - started

        extract_task = asyncio.create_task(_timed_extract())
        t_reply = time.monotonic()
        reply, hangup = await reply_task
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

    # sequential：先记账（可选）→ 快照 → 指令 → 主脑 → 轨迹。
    if extract:
        t_extract = time.monotonic()
        await core.extract_and_reduce()
        outcome.extract_ms = round((time.monotonic() - t_extract) * 1000, 1)
    if snapshot is None:
        snapshot = core.pop_context_injection(remaining_seconds=remaining_seconds, force=force_snapshot)
    directive = directive if directive is not None else core.next_directive(remaining_seconds=remaining_seconds)
    t_reply = time.monotonic()
    reply, hangup = await brain.reply(core, directive, snapshot)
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
    decoupled = os.getenv("INQUIRY_DECOUPLED_CHAT", "0").strip().lower() in ("1", "true", "yes")

    # 代码级回合控制器：三级连喂阶梯 + 打断 1 补 2 让（不靠 Prompt 赌模型自觉）。
    # REQ-17 收口：advance_turn 只负责按当前状态重建回合控制（policy）并把它连同
    # 归一决策一起传给 run_turn；skip/canned 的落地（写轨迹、固定句、挂断原因）
    # 只发生在 run_turn 里，这里不再各写一份。
    policy = None
    plan = None
    if decoupled:
        # R9：开场句与真机链路对齐——供应商短名从 CallTaskSpec 动态提取（零硬编码）。
        from services.conversation.prompt_builder import _brief_supplier
        _supplier_short = _brief_supplier(core.call_task.supplier.name)
        policy = TurnPolicyEngine(
            supplier_short=_supplier_short,
            opening_line=f"喂您好，是{_supplier_short}那边吧？" if _supplier_short else "",
        )
        policy.hello_streak = hello_streak
        # 已开场判定：本轮之前 transcript 里已有 agent 轮（开场白/上一轮回复），
        # 则对方再「喂」应走三级连喂阶梯，而不是重新播 opening_line。
        if any(r == "agent" for r, _ in core.turns[:-1]):
            policy.mark_opening_delivered()
        # 若调用方把上一轮 AI 消息标了打断（或以省略号/破折号硬截断），计入打断连击；
        # 历史打标记统一由 run_turn（FR-011 处理三）负责，这里不再重复实现。
        last_agent = next((t for r, t in reversed(core.turns[:-1]) if r == "agent"), "")
        if "（被打断" in last_agent:
            policy.interruption_streak = interruption_streak + 1
        else:
            policy.interruption_streak = 0
        # 归一决策只跑一次（evaluate_user_turn 会推进 policy 状态机），
        # 决策结果连同 policy 一起交给 run_turn 落地；连喂计数随决策同步写回
        # （告别块可能在 run_turn 之前早退，必须在这里就持久化）。
        plan = plan_turn(policy, supplier_text)
        hello_streak = plan.decision.hello_streak
        interruption_streak = policy.interruption_streak
    directive = core.next_directive(remaining_seconds=remaining_seconds)
    agent_reply, hangup = None, None
    # 回合决策（skip/canned）优先于账本收尾，与收口前的顺序一致：
    # 这两类轮直接交给 run_turn 落地，不走下面的告别块。
    plan_lands_early = plan is not None and plan.action in ("skip", "canned")
    # R9：hard_hangup/wrapup_close 轮不再静默——返回通用礼貌告别语
    #（对齐真机 controller 的 wrapup 告别行为；通用礼貌语，非业务台词样本）。
    # brain-led（1.6/N2）：开关打开时取消账本触发的收尾——该不该结束由主脑
    # 判断（档案的「问不下去就收尾」「打错号」准则承担）；代码只留三种兜底：
    # 时间上限、说完再见必挂、线路保护。
    from services.conversation.rules import brain_led_enabled

    if (
        not plan_lands_early
        and not brain_led_enabled()
        and mode != "offline"
        and directive.action in ("hard_hangup", "wrapup_close")
    ):
        core.note_agent_turn("不好意思打扰您了，祝您工作顺利，再见。")
        if core.ledger.hangup_reason is None:
            from services.task.schemas import HangupReason

            core.ledger.hangup_reason = HangupReason.SUPPLIER_REJECTED
        allowed_done, _ = _can_finish(core)
        return {
            "agent_reply": "不好意思打扰您了，祝您工作顺利，再见。",
            "skipped_turn": False,
            "hangup_reason": core.ledger.hangup_reason.value,
            "can_finish": allowed_done,
            "guardrails_triggered": guardrails_triggered,
            "extract_latency_ms": 0.0,
            "llm_latency_ms": 0.0,
            "llm_first_token_ms": 0.0,
            "usage": _zero_usage(),
            "hello_streak": hello_streak,
            "interruption_streak": interruption_streak,
        }
    llm_ms: float | None = None
    llm_first_token_ms: float | None = None
    responder = None
    need_reply = (
        plan_lands_early
        or brain_led_enabled()  # 开关打开：账本指令不再压掉主脑回合（1.6/N2）
        or directive.action not in ("hard_hangup", "wrapup_close")
        or mode == "offline"
    )
    if need_reply:
        responder = build_responder()
        # Phase 1：回合执行统一走 services/conversation.turn.run_turn（FR-001/FR-004）。
        # REQ-17：回合控制（policy）与归一决策（plan）传进 run_turn，落地只此一份。
        if decoupled and not skip_extract:
            # 第一轮精简改造：两脑并发——主脑不依赖本轮提取结果（它看到的是上一轮为止的
            # 账本事实 + 本轮原话），reply 与 extract 同时在途，砍掉串行等待。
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
                extract=not skip_extract,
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
        if outcome.action == "canned":
            if outcome.should_hangup:
                # 挂断原因已由 run_turn 写入账本（TECHNICAL_ERROR）。
                from services.task.schemas import HangupReason

                hangup_reason = HangupReason.TECHNICAL_ERROR.value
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
