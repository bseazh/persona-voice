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
import re
import time
from dataclasses import dataclass, field
from typing import Any

from services.conversation.rules import (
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


def detect_verbatim_repeat(previous_ai_texts, reply: str) -> tuple[str | None, float]:
    """逐字复读判定（唯一一份，真机与评测共用）。

    previous_ai_texts 是最近的 AI 消息文本（调用方各自提供来源：真机是
    播出缓存，评测是 core.turns）；命中时返回 (去标记后的上一句原文, 相似度)。
    """
    from services.conversation.de_robotize import char_bigram_jaccard

    for prev in previous_ai_texts:
        clean = strip_interrupt_tag(prev or "")
        if clean:
            similarity = char_bigram_jaccard(clean, reply)
            if similarity > REPEAT_JACCARD_THRESHOLD:
                return clean, similarity
    return None, 0.0


def repeat_guard_text(quoted: str) -> str:
    """复读兜底提示语（唯一一份）。真机下一轮注入，评测当场带反例重生成。"""
    return (
        f"【严禁重复】你刚才说过「{quoted}」，这句已作废，绝不能再重复它或它的变体。"
        "用一句与之前任何一句都不同的全新措辞回应对方；对方已回答过的问题直接推进下一件事。"
    )


# ── brain-led 第 1 步：共用的回合准备段（1.3/1.7/1.9）────────────────────

# 快到时限的判定余量（与真机 R-10 的 WRAPUP_MARGIN_S 同值，40 秒）
TIME_LOW_MARGIN_S = 40.0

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
) -> tuple[str | None, str | None]:
    """开关打开时的回合准备段（真机与统一函数共用）：通话情况 + 状态准则。

    返回 (situation, guideline)，调用方各自放到自己的注入点（真机 chat_ctx
    原位换新 / 统一侧 core.turn_situation、core.turn_guideline）。开关关着
    返回 (None, None)，一切照旧。
    """
    from services.conversation.context import render_situation_message
    from services.conversation.rules import brain_led_enabled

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
    situation = render_situation_message(
        core,
        remaining_seconds=remaining_seconds,
        limit_seconds=limit_seconds,
        just_now=just_now,
    )
    guideline = guideline_message_for(getattr(core, "call_task", None), state, played_text=played_text)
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
    record: dict = {"interrupted_tagged": False, "robotic_hits": [], "soft_cut": False}
    if mark_history:
        record["interrupted_tagged"] = mark_interrupted_history(core, interruption_streak)
    if not reply:
        return reply, record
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
    reply, hangup, regenerated = await _maybe_regenerate_repeat(
        core, brain, directive, snapshot, reply
    )
    if regenerated:
        outcome.events.append({"step": "repeat_regenerated"})
    outcome.regenerated = reply != original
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
    """
    outcome = TurnOutcome()

    # ── 1. 回合决策（仅 decoupled 提供 policy）──
    # 调用方已传入归一决策（plan）时，即使是空话轮也要落地（drive_turn 收口前
    # 对空文本同样跑过 plan_turn 并同步状态）；没有预计算时仍要求有话轮文本。
    if policy is not None and (user_text or plan is not None):
        plan = plan or plan_turn(policy, user_text)
        outcome.action, outcome.decision, outcome.plan = plan.action, plan.decision, plan
        if plan.action == "skip":
            outcome.skipped = True
            return outcome
        if plan.action == "canned":
            core.note_agent_turn(plan.decision.canned_reply)
            outcome.reply = plan.decision.canned_reply
            outcome.should_hangup = plan.decision.should_hangup
            if plan.decision.should_hangup and getattr(core, "ledger", None) is not None:
                # 三级连喂第 3 级的固定句挂断：账本记挂断原因（原 drive_turn 落地逻辑）。
                from services.task.schemas import HangupReason

                core.ledger.hangup_reason = HangupReason.TECHNICAL_ERROR
            return outcome
        core.interruption_directive = plan.decision.interruption_directive

    # ── FR-011 处理三：上一句被打断 → 先打「只播到一半」标记，主脑本轮就能看到 ──
    if interruption_streak >= 1:
        outcome.interrupted_marked = mark_interrupted_history(core, interruption_streak)
        if outcome.interrupted_marked:
            outcome.events.append({"step": "interrupted_tag"})

    # ── brain-led 准备段（1.3/1.7/1.9）：通话情况 + 状态准则，写在本轮 core 上 ──
    # 真机 llm_node 用同一个 prepare 函数拼出逐字相同的消息后注入 chat_ctx。
    if policy is not None:
        time_low = remaining_seconds is not None and remaining_seconds < TIME_LOW_MARGIN_S
        limit_seconds = getattr(
            getattr(getattr(core, "call_task", None), "guardrails", None),
            "max_duration_seconds", None,
        )
        situation, guideline = prepare_brain_led_messages(
            core, policy=policy, time_low=time_low,
            remaining_seconds=remaining_seconds, limit_seconds=limit_seconds,
        )
        core.turn_situation, core.turn_guideline = situation, guideline

    # ── 2. 记账与主脑调用 ──
    if mode == "concurrent":
        directive = directive if directive is not None else core.next_directive(remaining_seconds=remaining_seconds)
        reply_task = asyncio.create_task(brain.reply(core, directive, None))
        t_extract = time.monotonic()
        extract_task = asyncio.create_task(core.extract_and_reduce())
        t_reply = time.monotonic()
        reply, hangup = await reply_task
        outcome.llm_ms = round((time.monotonic() - t_reply) * 1000, 1)
        first = getattr(brain, "last_first_token_seconds", None)
        outcome.first_token_ms = round(first * 1000, 1) if first is not None else None
        await extract_task
        outcome.extract_ms = round((time.monotonic() - t_extract) * 1000, 1)
        core.note_agent_turn(reply)
        # ── 3. 回复后处理（FR-011：打断标记 / 去机器腔 / 被打断短句 / 复读重生成）──
        if postprocess:
            reply, hangup_after = await _apply_postprocess(
                core, brain, directive, None, reply,
                interruption_streak=interruption_streak, outcome=outcome,
            )
            if hangup_after is not None:
                hangup = hangup_after
        outcome.reply, outcome.hangup = reply, hangup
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
    core.note_agent_turn(reply)
    # ── FR-011：非并发路径同样走后处理（文字演练/桥/离线评测与真机口径一致）──
    if postprocess:
        reply, hangup_after = await _apply_postprocess(
            core, brain, directive, snapshot, reply,
            interruption_streak=interruption_streak, outcome=outcome,
        )
        if hangup_after is not None:
            hangup = hangup_after
    outcome.reply, outcome.hangup = reply, hangup
    return outcome
