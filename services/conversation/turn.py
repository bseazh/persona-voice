"""Phase 1 公共底座：统一回合函数（FR-001，D-001 三层中的前两层）。

- ``plan_turn``：回合决策（纯逻辑，不碰音频、不碰网络、不碰日志）——
  对 ``TurnPolicyEngine`` 的决策结果做 skip/canned/directive/llm 四类归一，
  真机 llm_node 与评测 run_turn 共用同一份映射。
- ``run_turn``：回合执行——决策落地（跳过/固定句/指令注入）、调用主脑、
  记账并发或串行、回复后处理（被打断后短句软截断、逐字复读重生成）、
  记录轨迹（note_agent_turn）。旧循环（live_session / text_sim）内部改为
  调用本函数，对外签名不变（FR-004）。

音频层（垫音、合成、打断）不在此处——留在真机 LiveKit 入口。
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Any

from services.conversation.rules import TurnDecision, TurnPolicyEngine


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
    plan: TurnPlan | None = field(default=None, repr=False)


# R9：刚被打断后的一轮必须短——真机里对方刚抢过话，长句必然再次被掐。
_POST_INTERRUPT_CUT_STOP_RE = re.compile(r"[，。！？；,]")
_POST_INTERRUPT_CUT_MAX = 24
_POST_INTERRUPT_CUT_SOFT_END = 26
# R9：逐字复读兜底相似度阈值（char bigram Jaccard）。
REPEAT_JACCARD_THRESHOLD = 0.80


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


async def _maybe_regenerate_repeat(core, brain, directive, snapshot, reply: str) -> tuple[str, bool]:
    """逐字复读兜底：新回复与最近两条 AI 消息高度重合时，带显式反例重生成一次。"""
    from services.inquiry.phone_agent.de_robotize import char_bigram_jaccard

    prev_agents = [strip_interrupt_tag(t) for r, t in reversed(core.turns[:-1]) if r == "agent"][:2]
    is_repeat = any(
        char_bigram_jaccard(prev, reply) > REPEAT_JACCARD_THRESHOLD
        for prev in prev_agents
        if prev
    )
    if not (reply and is_repeat):
        return reply, None
    quoted = prev_agents[0][:60] if prev_agents else reply[:60]
    core.interruption_directive = (
        f"【严禁重复】你刚才说过「{quoted}」，这句已作废，绝不能再重复它或它的变体。"
        "用一句与之前任何一句都不同的全新措辞回应对方最新这句话；"
        "对方已回答过的问题直接推进下一件事。"
    )
    try:
        new_reply, hangup = await brain.reply(core, directive, snapshot)
    finally:
        core.interruption_directive = None
    core.turns.pop()  # 撤销复读轮，只保留新回复
    core.note_agent_turn(new_reply)
    return new_reply, hangup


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
) -> TurnOutcome:
    """统一回合执行：决策 → 记账 → 主脑 → 回复后处理 → 轨迹记录。

    mode='concurrent'（decoupled 主路径）：主脑与记账脑并发，主脑只看到
    上一轮为止的账本事实 + 本轮原话；回复后处理照常。
    mode='sequential'：先记账再回复（文字演练与非 decoupled / 跳过提取轮）。
    """
    outcome = TurnOutcome()

    # ── 1. 回合决策（仅 decoupled 提供 policy）──
    if policy is not None and user_text:
        plan = plan_turn(policy, user_text)
        outcome.action, outcome.decision, outcome.plan = plan.action, plan.decision, plan
        if plan.action == "skip":
            outcome.skipped = True
            return outcome
        if plan.action == "canned":
            core.note_agent_turn(plan.decision.canned_reply)
            outcome.reply = plan.decision.canned_reply
            outcome.should_hangup = plan.decision.should_hangup
            return outcome
        core.interruption_directive = plan.decision.interruption_directive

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
        # ── 3. 回复后处理（被打断短句 + 逐字复读重生成）──
        if postprocess:
            original_reply = reply
            reply = _soft_cut_after_interrupt(reply, interruption_streak)
            reply, hangup_regenerated = await _maybe_regenerate_repeat(
                core, brain, directive, None, reply
            )
            if hangup_regenerated is not None:
                hangup = hangup_regenerated
            outcome.regenerated = reply != original_reply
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
    outcome.reply, outcome.hangup = reply, hangup
    return outcome
