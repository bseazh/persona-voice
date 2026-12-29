"""静音看门狗：双方都不出声时到点主动出声（brain-led 第 2 步 / 2.4）。

纯计时逻辑、不依赖 LiveKit、时钟可注入——离线可单测。VoiceController 负责
把真实事件喂进来（谁在说/被打断/收尾/挂断）并按 poll() 的指示出声。

两个计时，都从「主脑不在说、对方也不在说」起算（spec D5）：
- 刚被打断、对方没接着说：``resume_s``（默认 1.5s）主脑接着说（带 on=silent 准则）；
- 主脑问完、对方在想：``filler_s``（默认 6s）垫一声 → ``check_s``（默认 8s）问
  「还在吗」→ 之后每 ``recheck_every_s`` 再问一次；问满 ``max_checks`` 次没人应
  → ``giveup``（按对方可能不在收尾）。

清零规则：任何一方开口、主脑开口、开始收尾、挂断，所有计时立刻清零。
「问还在吗」整通最多 ``max_checks`` 次（回给提出人第 3 条：问句算一次、
整通累计两次）；垫音不计次（它和问句合起来算一次开口）。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class WatchdogConfig:
    resume_s: float = 1.5
    filler_s: float = 6.0
    check_s: float = 8.0
    recheck_every_s: float = 8.0
    max_checks: int = 2
    dictation_hold_s: float = 14.0


class SilenceWatchdog:
    """poll() 返回本轮该做的动作；None = 不出声。

    动作：``resume``（刚被打断后接话）/ ``filler``（垫一声）/
    ``check``（轻声确认）/ ``giveup``（按对方不在收尾）。
    """

    def __init__(self, config: WatchdogConfig | None = None) -> None:
        self.config = config or WatchdogConfig()
        self.ai_speaking = False
        self.ai_thinking = False
        self.user_speaking = False
        self.silence_since: float | None = None
        self._pending_interrupt = False
        self._since_interrupted = False
        self._cycle_step = 0  # 0 待垫音/待接话 → 1 已垫音/已接话 → 2 已问第1次 → 3 已问第2次
        self._last_check_at: float | None = None
        self.checks_total = 0
        self.dictation_hold = False
        self.wrapup_started = False
        self.closed = False

    def set_dictation_hold(self, active: bool) -> None:
        """报号听写保护模式：拉长静默等待至 dictation_hold_s（12–15s）并抑制中途垫音/抢话。"""
        self.dictation_hold = bool(active)

    # ── 事件输入 ─────────────────────────────────────────────────────────

    def note_ai_speaking(self, speaking: bool, now: float | None = None) -> None:
        self._note_speaking("ai", bool(speaking), now)

    def note_ai_thinking(self, thinking: bool, now: float | None = None) -> None:
        """主脑生成中（llm_node 运行中）暂停看门狗计时，防止思考超 1.5s 误触发续说。"""
        self.ai_thinking = bool(thinking)
        if self.ai_thinking:
            self.silence_since = None
            self._cycle_step = 0
            self._last_check_at = None
        elif not self.ai_speaking and not self.user_speaking:
            self.silence_since = time.monotonic() if now is None else now
            self._cycle_step = 0
            self._last_check_at = None

    def note_user_speaking(self, speaking: bool, now: float | None = None) -> None:
        self._note_speaking("user", bool(speaking), now)

    def _note_speaking(self, who: str, speaking: bool, now: float | None = None) -> None:
        """开口即清零所有计时；双方都停下时，静默从「停止说话的事件时刻」起算。"""
        if who == "ai":
            self.ai_speaking = speaking
        else:
            self.user_speaking = speaking
        if speaking:
            self.silence_since = None
            self._cycle_step = 0
            self._last_check_at = None
        elif not self.ai_speaking and not self.user_speaking:
            # 这一方停了、对方也不在说 → 静默从此刻起算。
            self.silence_since = time.monotonic() if now is None else now
            self._since_interrupted = self._pending_interrupt
            self._pending_interrupt = False
            self._cycle_step = 0
            self._last_check_at = None

    def note_interrupted(self, now: float | None = None) -> None:
        """真机被打断（voice.turn_interrupted）→ 下一段静默按「刚被打断」处理。"""
        self._pending_interrupt = True

    def note_wrapup(self, now: float | None = None) -> None:
        self.wrapup_started = True

    def note_closed(self, now: float | None = None) -> None:
        self.closed = True

    def reset_call_counters(self) -> None:
        """新的一通电话：整通累计计数清零。"""
        self.checks_total = 0

    # ── 计时判定 ─────────────────────────────────────────────────────────

    def poll(self, now: float | None = None) -> str | None:
        now = time.monotonic() if now is None else now
        if self.closed or self.wrapup_started:
            return None
        if self.ai_speaking or self.ai_thinking or self.user_speaking or self.silence_since is None:
            return None
        elapsed = now - self.silence_since
        cfg = self.config
        # 报号听写保护模式：收齐 11 位号前抑制早期 resume/filler/check，等满 dictation_hold_s 再轻声确认。
        if self.dictation_hold:
            if self._cycle_step < 2:
                if elapsed < cfg.dictation_hold_s:
                    return None
                if self.checks_total >= cfg.max_checks:
                    self._cycle_step = 3
                    self._last_check_at = now
                    return None
                self._cycle_step = 2
                self._last_check_at = now
                self.checks_total += 1
                return "check"
        # 刚被打断：先给 1.5s 接话（只发一次；主脑开口后整体清零）。
        if self._since_interrupted and self._cycle_step == 0 and elapsed >= cfg.resume_s:
            self._cycle_step = 1
            return "resume"
        # 对方在想：垫一声 → 问还在吗（整通最多 max_checks 次）→ 没人应收尾。
        if self._cycle_step == 0 and elapsed >= cfg.filler_s:
            self._cycle_step = 1
            return "filler"
        if self._cycle_step == 1 and elapsed >= cfg.check_s:
            if self.checks_total >= cfg.max_checks:
                # 整通问句已达上限（回给提出人第 3 条）：不再问，进入等待收尾。
                self._cycle_step = 3
                self._last_check_at = now
                return None
            self._cycle_step = 2
            self._last_check_at = now
            self.checks_total += 1
            return "check"
        if self._cycle_step == 2 and self._last_check_at is not None \
                and now - self._last_check_at >= cfg.recheck_every_s:
            self._cycle_step = 3
            self._last_check_at = now
            self.checks_total += 1
            return "check"
        if self._cycle_step == 3 and self._last_check_at is not None \
                and now - self._last_check_at >= cfg.recheck_every_s:
            return "giveup"
        return None
