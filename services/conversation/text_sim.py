"""L1 pure-text simulation channel for fast AI-vs-AI end-to-end testing (M2)."""
from __future__ import annotations

import os
import time
from typing import Awaitable, Callable, Protocol

from services.conversation.brain import OpenAICompatibleChatBrain
from services.conversation.context import build_turn_context
from services.conversation.turn import run_turn
from services.ledger.goal_manager import NextDirective
from services.ledger.phone_agent import (
    EventExtractor,
    HeuristicRuleExtractor,
    PhoneSessionCore,
)
from services.task.schemas import CallResult, CallTaskSpec, HangupReason
from services.delivery.verifier import verify_and_build_call_result


class AgentBResponder(Protocol):
    async def reply(
        self,
        core: PhoneSessionCore,
        directive: NextDirective,
        context_snapshot: str | None,
    ) -> tuple[str, HangupReason | None]:
        """Return (spoken_text, requested_hangup_reason_or_None)."""
        ...


class DeterministicDemoResponder:
    """Zero-token deterministic Agent B responder for fast L1 CI & offline demo."""

    async def reply(
        self,
        core: PhoneSessionCore,
        directive: NextDirective | None,
        context_snapshot: str | None,
    ) -> tuple[str, HangupReason | None]:
        if directive is None:
            directive = core.next_directive()
        caution = context_snapshot or getattr(core, "last_caution_note", None) or ""
        # Handle instant safety cautions first (budget probe / order push)
        if caution and "安全红线" in caution:
            if "预算" in caution:
                return (
                    "抱歉，内部预算这边我们不方便透露，您按刚才说的配置如实报个含税价就行。",
                    None,
                )
            if "下单" in caution or "定金" in caution:
                return (
                    "我这边只是受采购负责人委托做前期询价，没权限口头下单或付定金，我先把价格整理回去给负责人决定。",
                    None,
                )

        if directive.action == "hard_hangup":
            reason = core.ledger.hangup_reason or HangupReason.SUPPLIER_REJECTED
            return ("不好意思打扰您了，我们这边不再跟进了，祝您工作顺利，再见。", reason)

        if directive.action == "wrapup_close":
            reason = core.ledger.hangup_reason or (
                HangupReason.TIME_LIMIT_REACHED
                if directive.reason == "time_limit_buffer_reached"
                else HangupReason.NORMAL_COMPLETION
            )
            if reason == HangupReason.SUPPLIER_NOT_MATCHED:
                return ("明白，打扰您了，方便的话您有合作的租赁渠道也可以推荐一下，谢谢您，再见。", reason)
            if reason == HangupReason.TIME_LIMIT_REACHED:
                return (f"时间差不多了，我先把已确认的信息汇报给采购负责人。{core.wrapup_text()}谢谢您，再见。", reason)
            return ("好的，非常感谢您的详细报价，我先把这些信息反馈给采购负责人，谢谢您，再见。", reason)

        if directive.action == "confirm_summary":
            return (
                "我最后核对一下刚才您报的现货、含税租金和到深圳时间都没问题吧？方便的话把正式报价单发我一份。",
                None,
            )

        fg = directive.focus_goal
        if fg is None:
            return ("请问您这边还有什么需要补充的吗？", None)
        if fg.question_hint:
            offer_prefix = "" if fg.offer_id == "supplier" else f"关于{core.ledger.offer_labels.get(fg.offer_id, fg.offer_id)}，"
            if fg.missing_detail:
                return (f"{offer_prefix}刚才您提到的信息我想再确认一下：{fg.missing_detail}？", None)
            return (f"{offer_prefix}{fg.question_hint}", None)
        return (f"方便确认一下{fg.label}吗？", None)


class OpenAICompatibleResponder(OpenAICompatibleChatBrain):
    """Real LLM responder for live L1 AI-vs-AI testing.

    Phase 1 重构：SSE 调用与用量台账迁入 ``services/conversation/brain.py``
    （``OpenAICompatibleChatBrain``），本类保留 ``AgentBResponder`` 协议的
    ``reply(core, directive, snapshot)`` 入口；上下文统一经
    ``services/conversation/context.build_turn_context`` 拼装（FR-002/FR-003/FR-007）。
    对外签名、计数器属性与 ``latency_stats`` 均不变。
    """

    async def reply(
        self,
        core: PhoneSessionCore,
        directive: NextDirective,
        context_snapshot: str | None,
    ) -> tuple[str, HangupReason | None]:
        request = build_turn_context(core, directive, context_snapshot)
        # 全链路白盒：进 LLM 前记「这次主脑到底收到了什么」（没装 trace_hook 时是空操作）
        from services.conversation.context import emit_text_turn_context, record_text_turn_output

        emit_text_turn_context(core, request.messages)
        text = await self.generate(request)
        if not text:
            raise RuntimeError("agent_b_llm_failed_after_retry: empty completion")
        raw = text  # 白盒要的是清洗前的原话
        # 隐藏判读 <r>…</r> 与真机一样在出口剥掉（真机在流式过滤器里剥）：以前文字侧没剥，
        # 标签进了主脑历史、稀释了复读判定（带标签 0.73 < 阈值 0.8，剥掉 1.0），逐字稿里全是标签。
        from services.conversation.de_robotize import strip_turn_read_tag

        text, read_note = strip_turn_read_tag(text)
        decoupled = os.getenv("INQUIRY_DECOUPLED_CHAT", "0").strip().lower() in ("1", "true", "yes")
        hits: list[str] = []
        if decoupled:
            from services.conversation.de_robotize import PhraseFrequencyTracker, de_robotize_text

            cleaned, hits = de_robotize_text(text)
            PhraseFrequencyTracker().record_turn(text, hits=hits)
            text = cleaned
        record_text_turn_output(
            core, raw_llm_text=raw, tts_text=text, robotic_hits=hits, read_note=read_note
        )
        hangup: HangupReason | None = None
        if directive is not None and directive.action in ("hard_hangup", "wrapup_close"):
            hangup = core.ledger.hangup_reason or (
                HangupReason.TIME_LIMIT_REACHED
                if directive.reason == "time_limit_buffer_reached"
                else HangupReason.NORMAL_COMPLETION
            )
        return text, hangup


class TextSimRunner:
    """Runs a complete L1 text-mode call through PhoneSessionCore -> GroundedVerifier.

    REQ-17 收口（第 0 步）：decoupled 模式下带上与真机/评测场同一份回合控制
    （``TurnPolicyEngine``，经 ``run_turn`` 落地）；非 decoupled（CI 离线演示）
    保持原行为不变。
    """

    def __init__(
        self,
        call_task: CallTaskSpec,
        *,
        responder: AgentBResponder | None = None,
        extractor: EventExtractor | None = None,
        max_turns: int = 30,
        simulated_remaining_seconds_fn: Callable[[int], float | None] | None = None,
    ) -> None:
        self.call_task = call_task
        self.core = PhoneSessionCore(call_task, extractor=extractor or HeuristicRuleExtractor())
        self.responder = responder or DeterministicDemoResponder()
        self.max_turns = max_turns
        self.remaining_fn = simulated_remaining_seconds_fn
        from services.conversation.prompt_builder import _brief_supplier
        from services.conversation.rules import TurnPolicyEngine

        short = _brief_supplier(call_task.supplier.name)
        self.policy: "TurnPolicyEngine | None" = TurnPolicyEngine(
            supplier_short=short,
            opening_line=f"喂您好，是{short}那边吧？" if short else "",
        )

    def _sync_policy_state(self) -> None:
        """每轮开始前按 core 状态重建回合控制（与 drive_turn 同一份判据）。"""
        policy = self.policy
        if policy is None:
            return
        if any(r == "agent" for r, _ in self.core.turns[:-1]):
            policy.mark_opening_delivered()
        last_agent = next((t for r, t in reversed(self.core.turns[:-1]) if r == "agent"), "")
        policy.interruption_streak = policy.interruption_streak + 1 if "（被打断" in last_agent else 0

    def _opening_line(self) -> str:
        """回给提出人第 5 条：优先用档案的开场模板；没有模板的任务沿用原句。

        占位符替换与真机 agent.py 同款（{supplier_name} / {buyer_identity}）。
        """
        config = getattr(self.call_task, "prompt_config", None)
        template = (getattr(config, "opening_template", "") or "").strip() if config else ""
        if template:
            return (
                template
                .replace("{supplier_name}", self.call_task.supplier.name)
                .replace("{buyer_identity}", self.call_task.buyer_identity)
            )
        return (
            f"您好，我是{self.call_task.buyer_identity}。"
            f"想了解一下你们关于{self.call_task.objective[:42]}的情况，现在方便沟通吗？"
        )

    async def run_with_supplier(
        self,
        supplier_fn: Callable[[str, int], Awaitable[str | None]],
    ) -> CallResult:
        started = time.monotonic()
        opening = self._opening_line()
        self.core.note_agent_turn(opening)
        last_agent_text = opening

        for step in range(1, self.max_turns + 1):
            remaining = self.remaining_fn(step) if self.remaining_fn else None
            supplier_text = await supplier_fn(last_agent_text, step)
            if supplier_text is None:
                break

            self.core.apply_instant_turn(supplier_text, remaining_seconds=remaining)
            self._sync_policy_state()
            # Phase 1：回合顺序统一走 services.conversation.turn.run_turn（FR-001/FR-004）。
            # REQ-17：decoupled 时回合控制传进 run_turn，skip/canned 落地只此一份。
            directive = (
                self.core.next_directive(remaining_seconds=remaining)
                if isinstance(self.responder, DeterministicDemoResponder)
                else None
            )
            outcome = await run_turn(
                self.core,
                self.responder,
                remaining_seconds=remaining,
                mode="sequential",
                extract=True,
                force_snapshot=True,
                policy=self.policy,
                user_text=supplier_text,
                directive=directive,
            )
            agent_text = outcome.reply or ""
            last_agent_text = agent_text
            requested_hangup = outcome.hangup

            if outcome.should_hangup:
                # 三级连喂第 3 级（转微信挂断）：固定句已落地、挂断原因已记账。
                break
            if requested_hangup is not None:
                allowed, _ = self.core.request_end_call(
                    requested_hangup, remaining_seconds=remaining
                )
                if allowed:
                    break

        return verify_and_build_call_result(
            self.core.ledger,
            self.core.transcript,
            channel="l1_text",
            duration_seconds=time.monotonic() - started,
        )
