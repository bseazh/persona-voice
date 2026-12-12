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
import os
from typing import Any

from services.conversation.rules import HISTORY_MAX_ITEMS


def is_decoupled_chat() -> bool:
    return os.getenv("INQUIRY_DECOUPLED_CHAT", "0").strip().lower() in ("1", "true", "yes")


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


def render_facts_message(ledger, call_task, caution_note: str | None = None) -> str | None:
    """「当前已确认事实」system 消息（真机 chat_brain_facts_message 与演练共用）。"""
    from services.ledger.goal_manager.snapshot import render_chat_brain_facts

    facts = render_chat_brain_facts(ledger, call_task, caution_note=caution_note)
    if not facts:
        return None
    return f"当前已确认事实（只读背景，不要念字段名）：\n{facts}"


def render_situation_message(
    core,
    *,
    remaining_seconds: float | None = None,
    limit_seconds: float | None = None,
    just_now: str | None = None,
) -> str | None:
    """brain-led 开关打开时的「通话情况」system 消息（spec D4，1.4）。"""
    from services.conversation.rules import brain_led_enabled
    from services.ledger.goal_manager.snapshot import render_call_situation

    if not brain_led_enabled():
        return None
    situation = render_call_situation(
        core.ledger, core.call_task,
        caution_note=getattr(core, "last_caution_note", None),
        remaining_seconds=remaining_seconds,
        limit_seconds=limit_seconds,
        just_now=just_now,
    )
    if not situation:
        return None
    return f"【通话情况】\n{situation}"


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
    """每轮变的 system 消息（顺序即真机注入顺序）。

    开关关着：事实快照（当前已确认事实）→ 打断指令。
    开关打开（brain-led 1.3）：「通话情况」→「本轮准则」（由共用准备段写在
    core.turn_situation / core.turn_guideline 上）→ 打断指令（复读重生成的
    反例仍走这条通路，N5 复读兜底保留）。
    整通不变的 system 提示词见 ``build_static_system_prompt``。
    """
    from services.conversation.rules import brain_led_enabled

    messages: list[str] = []
    if brain_led_enabled():
        situation = getattr(core, "turn_situation", None) or render_situation_message(core)
        if situation:
            messages.append(situation)
        guideline = getattr(core, "turn_guideline", None)
        if guideline:
            messages.append(guideline)
    else:
        facts = render_facts_message(core.ledger, core.call_task, caution_note=core.last_caution_note)
        if facts:
            messages.append(facts)
    if interruption_directive:
        messages.append(interruption_message(interruption_directive))
    return messages


def build_static_system_prompt(core, decoupled: bool) -> str:
    """整通不变的 system 提示词（decoupled：档案渲染；单脑：core 自带）。"""
    if decoupled:
        from services.conversation.prompt_builder import build_chat_brain_prompt

        return build_chat_brain_prompt(core.call_task)
    return core.system_prompt


def build_turn_context(
    core,
    directive=None,
    context_snapshot: str | None = None,
    params: TurnParams | None = None,
) -> BrainRequest:
    """拼出这一轮给主脑的完整上下文（FR-007：上下文只拼一份）。

    输入分两块：整通不变（system 提示词，``build_static_system_prompt``）
    与每轮变（历史 + system 消息，``build_turn_system_messages``）。

    core 是 PhoneSessionCore（提供 system_prompt / turns / ledger / call_task /
    last_caution_note / interruption_directive）。directive 仅用于签名兼容，
    快照本身不含建议焦点（两脑分离）。
    """
    params = params or TurnParams()
    decoupled = is_decoupled_chat()
    # FR-003 只统一温度/最大长度/历史窗口三项；presence_penalty 保留旧语义
    # （decoupled 0.5 防复读，单脑 0.0），避免超出授权的行为变化。
    if not decoupled:
        params.presence_penalty = 0.0
    sys_prompt = build_static_system_prompt(core, decoupled)

    messages: list[dict[str, str]] = [{"role": "system", "content": sys_prompt}]
    for role, text in core.turns[-params.history_turns:]:
        messages.append({"role": "assistant" if role == "agent" else "user", "content": text})

    if not decoupled and context_snapshot:
        messages.append({"role": "system", "content": context_snapshot})
    elif decoupled:
        interruption_directive = getattr(core, "interruption_directive", None)
        for content in build_turn_system_messages(
            core, interruption_directive=interruption_directive
        ):
            messages.append({"role": "system", "content": content})
    if not decoupled:
        # 非 decoupled：让话指令在快照之后无条件追加（复读重生成的反例就经它
        # 送达），与收口前一致，不能因为有没有快照而丢失。
        interruption_directive = getattr(core, "interruption_directive", None)
        if interruption_directive:
            messages.append({"role": "system", "content": interruption_message(interruption_directive)})

    return BrainRequest(messages=messages, params=params)


def chat_context_signature(request: BrainRequest) -> list[tuple[str, str]]:
    """测试用：把 BrainRequest 折叠成 (role, content) 列表，便于跨入口比对。"""
    return [(m.get("role", ""), m.get("content", "")) for m in request.messages]


def assert_same_context(left: BrainRequest, right: BrainRequest) -> bool:
    """FR-007 验收辅助：同一段对话历史，两处入口拼出的上下文必须相同。"""
    return chat_context_signature(left) == chat_context_signature(right)


def _unused(*_args: Any) -> None:  # pragma: no cover
    """占位：保持模块在无 ledger/call_task 的场景可导入。"""
