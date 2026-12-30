"""文字侧整通循环（buyer-talk 2.3）：开场 → 对方一句 → advance_turn 一轮 → … → 结束。

只排序，不写回合逻辑：一轮内的顺序在 ``services/conversation/turn.advance_turn``
（与评测入口 ``drive_turn`` 共用），结束判定第 2 步暂时放在本循环里，第 5 步并入
回合函数。开场用档案 ``opening_template``（占位符逻辑照 ``text_sim._opening_line``）；
本步开场不进回合函数，第 5 步才并。

五种结束：对方挂断；账本判定必须结束；主脑说完再见且账本认为可结束；
满 ``MAX_TEXT_CALL_TURNS`` 轮；模拟时长用完。

依赖约束：不依赖 livekit，不导入任何拨号代码（FR-001 同款约束）。
"""
from __future__ import annotations

import time
from typing import Any, Awaitable, Callable

from services.conversation.rules import FAREWELL_PHRASES, INTERRUPTED_TAG, TurnPolicyEngine
from services.conversation.turn import advance_turn
from services.task.schemas import HangupReason

# 一通模拟电话的轮数上限（SPEC N3：满 16 轮结束）。
MAX_TEXT_CALL_TURNS = 16

# 合成打断截断的断点标点（``_truncate_interrupted_reply`` 在句前半段找断点用）。
_TRUNCATE_BREAK_PUNCT = "，,、；;。！!？?"

# 结束原因的机器可读取值（写进 calls.json 与 summary）。
END_SUPPLIER_HANGUP = "supplier_hangup"
END_LEDGER_MUST_END = "ledger_must_end"
END_AGENT_FAREWELL = "agent_farewell"
END_MAX_TURNS = "max_turns"
END_TIME_BUDGET = "time_budget_exhausted"
END_OPENING_ASSISTANT = "opening_assistant_intercept"


def render_opening(call_task) -> str:
    """开场白：与真机 agent.py 同一份渲染（prompt_builder.render_opening_template）。

    以前这里是自己写的一份、只认两个占位符，PLC 档案的 {supplier_short} 在模拟里
    渲染成了字面量——模拟与真机从第一句就不一样。
    """
    from services.conversation.prompt_builder import render_opening_template

    return render_opening_template(call_task)


def goal_snapshot(ledger) -> dict[str, tuple[str, str, str]]:
    """账本条目快照（key → (状态, 值, 缺口)），供逐轮 diff。"""
    snap: dict[str, tuple[str, str, str]] = {}
    for key, goal in ledger.goals.items():
        snap[key] = (str(goal.status.value), repr(goal.value), goal.missing_detail or "")
    return snap


def diff_ledger(before: dict[str, tuple[str, str, str]], ledger) -> list[dict[str, Any]]:
    """本轮新增或变化的账本条目（2.5）。显示用 label，比对用快照元组。"""
    changes: list[dict[str, Any]] = []
    for key, goal in ledger.goals.items():
        now = (str(goal.status.value), repr(goal.value), goal.missing_detail or "")
        old = before.get(key)
        if old is None:
            changes.append(
                {"key": key, "label": goal.label, "kind": "added",
                 "now": {"status": now[0], "value": goal.value, "missing": now[2]}}
            )
        elif old != now:
            changes.append(
                {"key": key, "label": goal.label, "kind": "changed",
                 "old": {"status": old[0], "value": old[1], "missing": old[2]},
                 "now": {"status": now[0], "value": goal.value, "missing": now[2]}}
            )
    return changes


def _truncate_interrupted_reply(text: str) -> str:
    """合成打断：把上一轮 agent 回复截成前半句并追加打断标记（截断逻辑只此一份）。

    - 已带「（被打断」标记的原样返回（不重复截断、不重复追加标记，幂等）；
    - 极短回复（<4 字）截不出非空前半句：整句保留、只追加标记；
    - 正常长度在句前半段（len//2，保底 2 字）最后一个标点处断开，保留前半句；
      没有合适标点就从中间截。断点保证保留 ≥2 字且严格短于原文。
    - 标记用现网唯一的 ``INTERRUPTED_TAG``：与 ``format_turn_text_with_interruption``
      / ``mark_interrupted_history`` / ``advance_turn`` 的「（被打断」历史派生幂等相容，
      不产生双重标记。
    """
    clean = (text or "").strip()
    if not clean or "（被打断" in clean:
        return clean
    if len(clean) < 4:
        return f"{clean}{INTERRUPTED_TAG}"
    half = max(2, len(clean) // 2)
    keep = 0
    for idx in range(half):
        if clean[idx] in _TRUNCATE_BREAK_PUNCT and idx + 1 >= 2:
            keep = idx + 1
    cut = keep if keep >= 2 else half
    return f"{clean[:cut]}{INTERRUPTED_TAG}"


def _rewrite_last_agent_text(core, transform) -> str | None:
    """把 ``core.turns`` 里最近一条 agent 记录原地替换为 ``transform(text)``。

    返回替换后的文本；历史里没有 agent 记录时返回 None（合成打断仍计数，
    只是无可截断的历史）。"""
    for idx in range(len(core.turns) - 1, -1, -1):
        role, text = core.turns[idx]
        if role != "agent":
            continue
        transformed = transform(text)
        core.turns[idx] = ("agent", transformed)
        return transformed
    return None


async def run_text_call(
    core,
    *,
    brain,
    supplier_fn: Callable[[str, int], Awaitable["str | dict[str, Any] | None"]],
    supplier_hangup: Callable[[str], bool] | None = None,
    max_turns: int = MAX_TEXT_CALL_TURNS,
    time_budget_seconds: float | None = None,
    mode: str = "live",
    turn_observer: Callable[[dict[str, Any]], None] | None = None,
    silence_steps: dict[int, list[str]] | None = None,
    time_limit_at: set[int] | None = None,
    opening_asr_line: str | None = None,
) -> dict[str, Any]:
    """跑完一通文字电话，返回逐轮记录与结束原因。

    buyer-talk 5.7：``silence_steps`` 在第 N 轮后注入看门狗动作序列（拨快时钟，
    原因写进 call_state.pending_trigger 后照常请主脑开口）；``time_limit_at`` 在
    第 N 轮后把剩余秒数压进收尾余量，下一轮走 time_low 准则（T07/T08）。
    调用方把 run_text_call 返回的 record 里 pending_trigger 记下来即可复盘。

    brain 满足 ``AgentBResponder`` 协议（reply(core, directive, snapshot)）；
    supplier_fn 每轮给出对方下一句话（None = 对方直接挂断）；返回值兼容
    纯 ``str``（现网行为，一字不变）与合成打断协议 dict：
    ``{"text": "...", "interrupt_prev_turn": True}`` —— 对手抢话，把上一轮
    agent 回复截成前半句并追加打断标记（``_truncate_interrupted_reply``）、
    递增连续打断计数（``advance_turn`` 的「（被打断」历史派生照常接得住），
    抢话文本照常进下一轮。结束结果带 ``interrupt_count`` / ``interrupt_steps``
    供打断归因。
    supplier_hangup 判定对方这句话是不是「挂了」类意图（命中即对方挂断）。
    turn_observer 每轮结束被调用一次，收到该轮的完整记录（含账本 diff）。
    """
    started = time.monotonic()
    deadline = started + time_budget_seconds if time_budget_seconds is not None else None
    opening = render_opening(core.call_task)
    core.note_agent_turn(opening)
    if opening_asr_line:
        prompt_config = getattr(getattr(core, "call_task", None), "prompt_config", None)
        skill_overrides = getattr(prompt_config, "skill_overrides", None)
        call_state = getattr(core, "call_state", None)
        opening_policy = TurnPolicyEngine(
            call_state=call_state,
            skill_overrides=skill_overrides,
        )
        opening_outcome = opening_policy.evaluate_opening_asr(opening_asr_line)
        if opening_outcome.should_hangup:
            disposition = opening_outcome.disposition or "F_assistant"
            if getattr(core, "ledger", None) is not None:
                core.ledger.hangup_reason = HangupReason.VOICEMAIL
            if call_state is not None:
                call_state.last_disposition = disposition
            from services.conversation.context import emit_text_canned_turn

            core.turn_trace = {
                "user_text": opening_asr_line,
                "outputs": [],
                "ledger_turn_id": getattr(core, "turn_id", 0),
                "policy_action": "hangup",
                "policy_reason": f"opening_assistant_{disposition}",
            }
            emit_text_canned_turn(core, None)
            return {
                "opening": opening,
                "turns": [],
                "end_reason": END_OPENING_ASSISTANT,
                "duration_seconds": round(time.monotonic() - started, 1),
            }
    hello_streak = 0
    interruption_streak = 0
    last_agent_text = opening
    records: list[dict[str, Any]] = []
    interrupt_steps: list[int] = []
    end_reason: str | None = None

    for step in range(1, max_turns + 1):
        remaining = None
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                end_reason = END_TIME_BUDGET
                break

        supplier_reply = await supplier_fn(last_agent_text, step)
        if supplier_reply is None:
            end_reason = END_SUPPLIER_HANGUP
            break
        supplier_text: Any = supplier_reply
        if isinstance(supplier_reply, dict):
            # 合成打断协议（云蝠基准 5.2）：对手抢话 → 截断上一轮 agent 回复、
            # 递增连续打断计数，抢话文本照常进下一轮；纯 str 返回不进这个分支。
            supplier_text = str(supplier_reply.get("text") or "")
            if supplier_reply.get("interrupt_prev_turn"):
                truncated = _rewrite_last_agent_text(core, _truncate_interrupted_reply)
                if truncated is not None:
                    last_agent_text = truncated
                interruption_streak += 1
                interrupt_steps.append(step)
        snapshot = goal_snapshot(core.ledger)
        if supplier_hangup is not None and supplier_hangup(supplier_text):
            # 对方挂断：这句话仍进逐字稿（走同一句入口，含护栏），但不再叫主脑。
            core.apply_instant_turn(supplier_text, remaining_seconds=remaining)
            record: dict[str, Any] = {
                "step": step,
                "supplier_text": supplier_text,
                "agent_reply": "",
                "skipped": False,
                "hangup_reason": None,
                "can_finish": False,
                "ledger_diff": diff_ledger(snapshot, core.ledger),
                "ended": True,
            }
            records.append(record)
            if turn_observer is not None:
                turn_observer(record)
            end_reason = END_SUPPLIER_HANGUP
            break

        turn = await advance_turn(
            core,
            supplier_text=supplier_text,
            remaining_seconds=remaining,
            mode=mode,
            build_responder=lambda: brain,
            hello_streak=hello_streak,
            interruption_streak=interruption_streak,
        )
        # buyer-talk 5.7：第 N 轮后的静默/到时限注入（拨快时钟）。
        if silence_steps and step in silence_steps:
            call_state = getattr(core, "call_state", None)
            for action in silence_steps[step]:
                if call_state is not None:
                    call_state.pending_trigger = "watchdog_" + action
                reason = "watchdog_" + action
                t_reply, _t_hangup = await brain.reply(core, None, None)
                record_probe = {
                    "step": step,
                    "supplier_text": "",
                    "agent_reply": t_reply or "",
                    "skipped": False,
                    "hangup_reason": None,
                    "can_finish": False,
                    "ledger_diff": diff_ledger(goal_snapshot(core.ledger), core.ledger),
                    "pending_trigger": reason,
                }
                records.append(record_probe)
                if turn_observer is not None:
                    turn_observer(record_probe)
                last_agent_text = t_reply or last_agent_text
        if time_limit_at and step in time_limit_at:
            deadline = time.monotonic() + 20.0
        hello_streak = turn["hello_streak"]
        interruption_streak = turn["interruption_streak"]
        agent_reply = turn["agent_reply"] or ""
        last_agent_text = agent_reply
        record = {
            "step": step,
            "supplier_text": supplier_text,
            "agent_reply": agent_reply,
            "skipped": bool(turn["skipped_turn"]),
            "hangup_reason": turn["hangup_reason"],
            "can_finish": bool(turn["can_finish"]),
            "ledger_diff": diff_ledger(snapshot, core.ledger),
        }
        records.append(record)
        if turn_observer is not None:
            turn_observer(record)

        # ── 结束判定（第 2 步暂放循环里，第 5 步并入回合函数）──
        # 1) 账本判定必须结束：打错号/明确拒绝的 hard_hangup、收尾指令落地、
        #    三级连喂的线路保护——挂断原因已写进账本（advance_turn 归一返回）。
        if turn["hangup_reason"]:
            end_reason = END_LEDGER_MUST_END
            break
        # 2) 主脑说完再见且账本认为可结束（告别词表与真机共用同一张）。
        if agent_reply and any(phrase in agent_reply for phrase in FAREWELL_PHRASES):
            if turn["can_finish"]:
                end_reason = END_AGENT_FAREWELL
                break
    else:
        end_reason = END_MAX_TURNS

    return {
        "opening": opening,
        "turns": records,
        "end_reason": end_reason or END_MAX_TURNS,
        "duration_seconds": round(time.monotonic() - started, 1),
        "interrupt_count": len(interrupt_steps),
        "interrupt_steps": interrupt_steps,
    }
