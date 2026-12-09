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
    from services.inquiry.goal_manager.snapshot import render_chat_brain_facts

    facts = render_chat_brain_facts(ledger, call_task, caution_note=caution_note)
    if not facts:
        return None
    return f"当前已确认事实（只读背景，不要念字段名）：\n{facts}"


def build_turn_context(
    core,
    directive=None,
    context_snapshot: str | None = None,
    params: TurnParams | None = None,
) -> BrainRequest:
    """拼出这一轮给主脑的完整上下文（FR-007：上下文只拼一份）。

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
    if decoupled:
        from services.inquiry.phone_agent.prompt_builder import build_chat_brain_prompt

        sys_prompt = build_chat_brain_prompt(core.call_task)
    else:
        sys_prompt = core.system_prompt

    messages: list[dict[str, str]] = [{"role": "system", "content": sys_prompt}]
    for role, text in core.turns[-params.history_turns:]:
        messages.append({"role": "assistant" if role == "agent" else "user", "content": text})

    if not decoupled and context_snapshot:
        messages.append({"role": "system", "content": context_snapshot})
    elif decoupled:
        facts = render_facts_message(core.ledger, core.call_task, caution_note=core.last_caution_note)
        if facts:
            messages.append({"role": "system", "content": facts})

    interruption_directive = getattr(core, "interruption_directive", None)
    if interruption_directive:
        messages.append({"role": "system", "content": interruption_directive})

    return BrainRequest(messages=messages, params=params)


def chat_context_signature(request: BrainRequest) -> list[tuple[str, str]]:
    """测试用：把 BrainRequest 折叠成 (role, content) 列表，便于跨入口比对。"""
    return [(m.get("role", ""), m.get("content", "")) for m in request.messages]


def assert_same_context(left: BrainRequest, right: BrainRequest) -> bool:
    """FR-007 验收辅助：同一段对话历史，两处入口拼出的上下文必须相同。"""
    return chat_context_signature(left) == chat_context_signature(right)


def _unused(*_args: Any) -> None:  # pragma: no cover
    """占位：保持模块在无 ledger/call_task 的场景可导入。"""
