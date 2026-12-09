"""Stateful turn-by-turn live session engine for the stateless Next.js routes (M4-T4.2).

Each API turn receives the JSON ``state`` returned by the previous call, rebuilds the
dialogue brain (``PhoneSessionCore`` + ledger + hybrid extractor anchors), advances one
supplier turn, and returns the new ``state`` alongside the agent reply and goal state.
``mode="live"`` runs the real qwen responder + extractor (thinking disabled); ``mode=
"offline"`` runs the deterministic 0-token pair for CI/selftest.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from services.inquiry.goal_manager import GoalLedger, NextDirective, can_end_call, select_next
from services.inquiry.phone_agent import (
    HeuristicRuleExtractor,
    OpenAICompatibleExtractor,
    PhoneSessionCore,
)
from services.inquiry.schemas import CallResult, CallTaskSpec, GoalEvent, HangupReason
from services.inquiry.verifier import verify_and_build_call_result

from services.inquiry.phone_agent.de_robotize import char_bigram_jaccard
from .text_sim import DeterministicDemoResponder, OpenAICompatibleResponder

DEFAULT_LIVE_MODEL = "deepseek-v4.1-flash-1017"


class LiveSessionState(BaseModel):
    """JSON-roundtrippable snapshot of one in-flight call (Next.js passes it back)."""

    call_task: dict[str, Any]
    ledger: dict[str, Any]
    turns: list[list[str]] = Field(default_factory=list)
    transcript: list[dict[str, Any]] = Field(default_factory=list)
    turn_id: int = 0
    started_at: float = 0.0
    mode: Literal["live", "offline"] = "live"
    # Hybrid grounding cross-turn anchors (offer_id, field_id, dimension_key) -> event,
    # persisted so verbatim-rule recalibration survives stateless roundtrips.
    extractor_anchor_history: list[dict[str, Any]] = Field(default_factory=list)
    budget_probe_count: int = 0
    order_push_count: int = 0
    last_caution_note: str | None = None
    hello_streak: int = 0
    interruption_streak: int = 0

    def to_json(self) -> str:
        return self.model_dump_json()

    @classmethod
    def from_json(cls, raw: str) -> "LiveSessionState":
        return cls.model_validate(json.loads(raw))


def _default_live_model() -> str:
    return os.getenv("INQUIRY_L1_LIVE_MODEL", DEFAULT_LIVE_MODEL)


def interruption_streak_text(streak: int) -> bool:
    """R9：被打断 ≥1 次即需要恢复提示（qwen-plus 实测需要显式引导）。"""
    return streak >= 1


def _default_chat_model() -> str:
    """R9：聊天主脑模型与真机链路（agent.py LLM_MODEL）对齐。

    后台记账提取器仍走快模型（_default_live_model），主脑优先
    INQUIRY_CHAT_MODEL → LLM_MODEL → qwen-plus。
    """
    return os.getenv("INQUIRY_CHAT_MODEL") or os.getenv("LLM_MODEL") or "qwen-plus"


def _build_extractor(state: LiveSessionState):
    if state.mode == "live":
        extractor = OpenAICompatibleExtractor(model=_default_live_model())
        # Restore cross-turn verbatim anchors from the previous state.
        # Anchors are GoalEvent objects in-memory (event_extractor reads .value/.evidence),
        # so the persisted dicts must be validated back into the schema type.
        for item in state.extractor_anchor_history:
            key = (item["offer_id"], item["field_id"], item.get("dimension_key"))
            extractor._rule_anchor_history[key] = GoalEvent.model_validate(item["event"])
        return extractor
    return HeuristicRuleExtractor()


def _build_responder(state: LiveSessionState):
    if state.mode == "live":
        # R9：主脑与真机链路同模型（qwen-plus）；记账提取器保持快模型。
        return OpenAICompatibleResponder(model=_default_chat_model())
    return DeterministicDemoResponder()


def _restore_core(state: LiveSessionState) -> PhoneSessionCore:
    call_task = CallTaskSpec.model_validate(state.call_task)
    core = PhoneSessionCore(call_task, extractor=_build_extractor(state))
    core.ledger = GoalLedger.model_validate(state.ledger)
    core.turns = [(r, t) for r, t in state.turns]
    core.transcript = [dict(t) for t in state.transcript]
    core.turn_id = state.turn_id
    core.budget_probe_count = state.budget_probe_count
    core.order_push_count = state.order_push_count
    core.last_caution_note = state.last_caution_note
    return core


def _persist_core(state: LiveSessionState, core: PhoneSessionCore) -> LiveSessionState:
    data = state.model_dump()
    data["call_task"] = core.call_task.model_dump()
    data["ledger"] = core.ledger.model_dump()
    data["turns"] = [[r, t] for r, t in core.turns]
    data["transcript"] = core.transcript
    data["turn_id"] = core.turn_id
    data["budget_probe_count"] = core.budget_probe_count
    data["order_push_count"] = core.order_push_count
    data["last_caution_note"] = core.last_caution_note
    extractor = core.extractor
    if hasattr(extractor, "_rule_anchor_history"):
        data["extractor_anchor_history"] = [
            {"offer_id": k[0], "field_id": k[1], "dimension_key": k[2], "event": ev.model_dump()}
            for k, ev in extractor._rule_anchor_history.items()
        ]
    return LiveSessionState.model_validate(data)


def _goal_state(core: PhoneSessionCore, directive: NextDirective) -> dict[str, Any]:
    done, total = core.ledger.progress_counts()
    return {
        "business_match": core.ledger.business_match,
        "progress": {"done": done, "total": total},
        "alternative_offer_ids": list(core.ledger.alternative_offer_ids),
        "focus_goal": (
            {"offer_id": directive.focus_goal.offer_id, "field_id": directive.focus_goal.field_id,
             "label": directive.focus_goal.label}
            if directive.focus_goal is not None
            else None
        ),
        "directive_action": directive.action,
    }


def _offline_opening(core: PhoneSessionCore) -> str:
    directive = select_next(core.ledger, remaining_seconds=600)
    focus = directive.focus_goal.label if directive.focus_goal else "合作意向"
    return f"您好，想跟贵司了解一下{focus}的情况，方便说下吗？"


async def start_live_session(
    call_task: CallTaskSpec, mode: Literal["live", "offline"] = "live"
) -> dict[str, Any]:
    """Create a session, produce the agent opening turn, return the initial state."""
    state = LiveSessionState(
        call_task=call_task.model_dump(),
        ledger=GoalLedger.from_call_task(call_task).model_dump(),
        started_at=time.time(),
        mode=mode,
    )
    core = _restore_core(state)
    if mode == "live":
        directive = core.next_directive(remaining_seconds=600)
        snap = core.pop_context_injection(remaining_seconds=600, force=True)
        responder = _build_responder(state)
        reply, _ = await responder.reply(core, directive, snap)
        opening = reply
    else:
        opening = _offline_opening(core)
    core.note_agent_turn(opening)
    state = _persist_core(state, core)
    directive = core.next_directive(remaining_seconds=600)
    return {
        "state": state.model_dump(),
        "opening_text": opening,
        "directive": {"action": directive.action, "tier": directive.tier},
        "goal_state": _goal_state(core, directive),
    }


async def step_live_session(
    state: LiveSessionState,
    supplier_text: str,
    remaining_seconds: float | None = None,
) -> dict[str, Any]:
    """Advance one supplier turn: instant guardrails -> (live) extraction -> reply."""
    if state.started_at <= 0:
        raise ValueError("live session not started; call start_live_session first")
    core = _restore_core(state)
    remaining = (
        remaining_seconds
        if remaining_seconds is not None
        else max(1.0, state.call_task.get("guardrails", {}).get("max_duration_seconds", 600) - (time.time() - state.started_at))
    )
    signal = core.apply_instant_turn(supplier_text, remaining_seconds=remaining)
    guardrails_triggered = bool(signal.budget_probed or signal.order_pushed or signal.instant_events)
    hangup_reason = core.ledger.hangup_reason.value if core.ledger.hangup_reason else None

    extract_ms: float | None = None
    # 第一轮精简改造：≤4 字且无数字的纯口癖（喂/嗯/好/行）没有可记账事实，跳过 LLM 提取。
    from services.inquiry.phone_agent.turn_policy import (
        TurnPolicyEngine,
        format_turn_text_with_interruption,
        should_skip_extraction,
    )
    skip_extract = should_skip_extraction(supplier_text)
    decoupled = os.getenv("INQUIRY_DECOUPLED_CHAT", "0").strip().lower() in ("1", "true", "yes")

    # 代码级回合控制器：三级连喂阶梯 + 打断 1 补 2 让（不靠 Prompt 赌模型自觉）
    if decoupled:
        # R9：开场句与真机链路对齐——供应商短名从 CallTaskSpec 动态提取（零硬编码）。
        from services.inquiry.phone_agent.prompt_builder import _brief_supplier
        _supplier_short = _brief_supplier(core.call_task.supplier.name)
        policy = TurnPolicyEngine(
            supplier_short=_supplier_short,
            opening_line=f"喂您好，是{_supplier_short}那边吧？" if _supplier_short else "",
        )
        policy.hello_streak = state.hello_streak
        # 已开场判定：本轮之前 transcript 里已有 agent 轮（开场白/上一轮回复），
        # 则对方再「喂」应走三级连喂阶梯，而不是重新播 opening_line。
        if any(r == "agent" for r, _ in core.turns[:-1]):
            policy.mark_opening_delivered()
        # 若调用方把上一轮 AI 消息标了打断（或以省略号/破折号硬截断），计入打断连击
        last_agent = next((t for r, t in reversed(core.turns[:-1]) if r == "agent"), "")
        if "（被打断" in last_agent:
            policy.interruption_streak = state.interruption_streak + 1
            # 确保历史文本显式带上打断标记供主脑识别截断位置
            for idx in range(len(core.turns) - 2, -1, -1):
                if core.turns[idx][0] == "agent":
                    core.turns[idx] = (
                        "agent",
                        format_turn_text_with_interruption(core.turns[idx][1], interrupted=True),
                    )
                    break
        else:
            policy.interruption_streak = 0

        decision = policy.evaluate_user_turn(supplier_text)
        state.hello_streak = decision.hello_streak
        state.interruption_streak = policy.interruption_streak
        if decision.skip_turn:
            # R9：与 consultation_voice.py 100% 对齐——已开场后纯「嗯/啊/呃」思考口癖
            # 静默跳过本轮（0ms LLM、空回复），等待对方继续说完。
            state = _persist_core(state, core)
            directive = core.next_directive(remaining_seconds=remaining)
            allowed_done, _ = _can_finish(core)
            return {
                "state": state.model_dump(),
                "agent_reply": "",
                "skipped_turn": True,
                "directive": {"action": directive.action, "tier": directive.tier},
                "goal_state": _goal_state(core, directive),
                "hangup_reason": hangup_reason,
                "can_finish": allowed_done,
                "guardrails_triggered": guardrails_triggered,
                "extract_latency_ms": 0.0,
                "llm_latency_ms": 0.0,
                "llm_first_token_ms": 0.0,
                "usage": {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0},
            }
        if interruption_streak_text(policy.interruption_streak):
            # R9：上轮被打断、对方让继续 → 恢复指令（换更简短措辞补完或推进），
            # 防止主脑换措辞重复同一问题（R9 基线 judge 最大扣分项）。
            core.interruption_directive = (
                "（你上一句被打断，对方让你继续——用更简短的不同措辞把后半句补完，或推进下一件事；"
                "绝不能换个说法重复你刚才已经问过的问题）"
            )
        if decision.canned_reply is not None:
            core.note_agent_turn(decision.canned_reply)
            if decision.should_hangup:
                hangup_reason = HangupReason.TECHNICAL_ERROR.value
                core.ledger.hangup_reason = HangupReason.TECHNICAL_ERROR
            state = _persist_core(state, core)
            directive = core.next_directive(remaining_seconds=remaining)
            allowed_done, _ = _can_finish(core)
            return {
                "state": state.model_dump(),
                "agent_reply": decision.canned_reply,
                "directive": {"action": directive.action, "tier": directive.tier},
                "goal_state": _goal_state(core, directive),
                "hangup_reason": hangup_reason,
                "can_finish": allowed_done or decision.should_hangup,
                "guardrails_triggered": guardrails_triggered,
                "extract_latency_ms": 0.0,
                "llm_latency_ms": 0.0,
                "llm_first_token_ms": 0.0,
                "usage": {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0},
            }
        core.interruption_directive = decision.interruption_directive  # type: ignore[attr-defined]
    snap: str | None = None
    directive = core.next_directive(remaining_seconds=remaining)
    agent_reply, hangup = None, None
    # R9：hard_hangup/wrapup_close 轮不再静默——返回通用礼貌告别语
    #（对齐真机 controller 的 wrapup 告别行为；通用礼貌语，非业务台词样本）。
    if state.mode != "offline" and directive.action in ("hard_hangup", "wrapup_close"):
        core.note_agent_turn("不好意思打扰您了，祝您工作顺利，再见。")
        if core.ledger.hangup_reason is None:
            core.ledger.hangup_reason = HangupReason.SUPPLIER_REJECTED
        state = _persist_core(state, core)
        allowed_done, _ = _can_finish(core)
        return {
            "state": state.model_dump(),
            "agent_reply": "不好意思打扰您了，祝您工作顺利，再见。",
            "directive": {"action": directive.action, "tier": directive.tier},
            "goal_state": _goal_state(core, directive),
            "hangup_reason": core.ledger.hangup_reason.value,
            "can_finish": allowed_done,
            "guardrails_triggered": guardrails_triggered,
            "extract_latency_ms": 0.0,
            "llm_latency_ms": 0.0,
            "llm_first_token_ms": 0.0,
            "usage": {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0},
        }
    llm_ms: float | None = None
    llm_first_token_ms: float | None = None
    responder = None
    need_reply = directive.action not in ("hard_hangup", "wrapup_close") or state.mode == "offline"
    if decoupled and need_reply and not skip_extract:
        # 第一轮精简改造：两脑并发——主脑不依赖本轮提取结果（它看到的是上一轮为止的
        # 账本事实 + 本轮原话），reply 与 extract 同时在途，砍掉串行等待。
        responder = _build_responder(state)
        reply_task = asyncio.create_task(responder.reply(core, directive, snap))
        t_extract = time.monotonic()
        extract_task = asyncio.create_task(core.extract_and_reduce())
        t_reply = time.monotonic()
        agent_reply, hangup = await reply_task
        llm_ms = round((time.monotonic() - t_reply) * 1000, 1)
        first = getattr(responder, "last_first_token_seconds", None)
        llm_first_token_ms = round(first * 1000, 1) if first is not None else None
        await extract_task
        extract_ms = round((time.monotonic() - t_extract) * 1000, 1)
        core.note_agent_turn(agent_reply)
        # R9：刚被打断后的一轮必须短——真机里对方刚抢过话，长句必然再次
        # 被掐（听感灾难）。软截断到第一处句末停顿，超 24 字硬截补标点。
        if state.interruption_streak >= 1 and agent_reply:
            _stop = re.search(r"[，。！？；,]", agent_reply)
            _cut = _stop.end() if _stop and _stop.end() <= 26 else 24
            if len(agent_reply) > _cut:
                _t = agent_reply[:_cut].rstrip("， 、—-")
                agent_reply = _t + ("？" if _t.endswith(("吗", "呢", "吧")) else "。")
        # R9：逐字复读兜底——新回复与之前 AI 消息（剥打断标记，最多看两条）
        # 高度重合（>0.80）时，带显式反例重生成一次（qwen-plus 换措辞执行力
        # 实测不足，代码级兜底；被腰斩的残句也要参与比较）。
        prev_agents = [
            t.replace("（被打断，后半句对方没听到）", "").strip()
            for r, t in reversed(core.turns[:-1]) if r == "agent"
        ][:2]
        is_repeat = any(
            char_bigram_jaccard(prev, agent_reply) > 0.80
            for prev in prev_agents if prev
        )
        if agent_reply and is_repeat:
            quoted = prev_agents[0][:60] if prev_agents else agent_reply[:60]
            core.interruption_directive = (
                f"【严禁重复】你刚才说过「{quoted}」，这句已作废，绝不能再重复它或它的变体。"
                "用一句与之前任何一句都不同的全新措辞回应对方最新这句话；"
                "对方已回答过的问题直接推进下一件事。"
            )
            agent_reply, hangup = await responder.reply(core, directive, snap)
            core.interruption_directive = None
            core.turns.pop()  # 撤销复读轮，只保留新回复
            core.note_agent_turn(agent_reply)
    else:
        # Both modes extract: live uses the qwen extractor, offline the deterministic
        # 0-token verbatim-rule extractor (same pipeline as the L1 offline suite).
        if not skip_extract:
            t_extract = time.monotonic()
            await core.extract_and_reduce()
            extract_ms = round((time.monotonic() - t_extract) * 1000, 1)
        snap = core.pop_context_injection(remaining_seconds=remaining)
        directive = core.next_directive(remaining_seconds=remaining)
        if need_reply:
            t_reply = time.monotonic()
            responder = _build_responder(state)
            agent_reply, hangup = await responder.reply(core, directive, snap)
            llm_ms = round((time.monotonic() - t_reply) * 1000, 1)
            first = getattr(responder, "last_first_token_seconds", None)
            llm_first_token_ms = round(first * 1000, 1) if first is not None else None
            core.note_agent_turn(agent_reply)
    if hangup is not None:
        hangup_reason = core.ledger.hangup_reason.value if core.ledger.hangup_reason else hangup.value

    state = _persist_core(state, core)
    directive = core.next_directive(remaining_seconds=remaining)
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
        "state": state.model_dump(),
        "agent_reply": agent_reply or "",
        "directive": {"action": directive.action, "tier": directive.tier},
        "goal_state": _goal_state(core, directive),
        "hangup_reason": hangup_reason,
        "can_finish": allowed_done,
        "guardrails_triggered": guardrails_triggered,
        "extract_latency_ms": extract_ms,
        "llm_latency_ms": llm_ms,
        "llm_first_token_ms": llm_first_token_ms,
        "usage": usage,
    }


def _can_finish(core: PhoneSessionCore) -> tuple[bool, str]:
    reason = core.ledger.hangup_reason or HangupReason.NORMAL_COMPLETION
    return can_end_call(core.ledger, reason)


async def finish_live_session(state: LiveSessionState) -> dict[str, Any]:
    """Verify the accumulated ledger and build the final grounded CallResult."""
    core = _restore_core(state)
    result: CallResult = verify_and_build_call_result(
        core.ledger,
        core.transcript,
        channel="l2_web_voice",
        duration_seconds=max(0.0, time.time() - state.started_at),
    )
    directive = core.next_directive(remaining_seconds=1)
    return {
        "call_result": result.model_dump(),
        "goal_state": _goal_state(core, directive),
    }
