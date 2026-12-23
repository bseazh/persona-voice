"""一通电话的唯一权威状态（CallState）与不可变接通配置（CallSettings）。

- ``CallSettings.from_env()``：接通时一次性读取所有回合相关环境变量，回合逻辑禁止裸读 ``os.getenv``。
- ``CallState``：所有影响主脑本轮决策与上下文的运行态字段统一收归此处（一种事实一个字段）：
  opening_delivered / hello_streak / interruption_streak / pending_trigger /
  silent_due / thinking_due / time_low_due / filler_count / repeat_guard /
  pending_attention / last_disposition / canned_played_this_turn /
  ending_requested / end_deadline。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from services.conversation.rules import (
    BACKCHANNEL_MAX_CHARS,
    BARGE_IN_GUARD_S,
    HISTORY_MAX_ITEMS,
    OPENING_LEAD_SILENCE_S,
    TEXT_FILLER_TIMEOUT_S,
    VAD_TIMEOUT_S,
)


def _env_flag(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes")


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class CallSettings:
    """接通时读一次、整通不变的配置（回合代码禁止直接读 os.getenv）。"""

    brain_led: bool = True
    decoupled: bool = True
    brain_led_audio: bool = True
    audio_watchdog: bool = True
    timeout_filler: bool = True
    timeout_filler_s: float = TEXT_FILLER_TIMEOUT_S
    history_max_items: int = HISTORY_MAX_ITEMS
    # <r> 隐藏判读标签开关：默认关闭（省 ~70ms 延迟并杜绝只吐 <r> 空正文；4 槽位白盒已完整记录决策），
    # 如需开启可设 VOICE_TURN_READ_TAG=1。
    enable_turn_read_tag: bool = False
    opening_lead_silence_s: float = OPENING_LEAD_SILENCE_S
    barge_in_guard_s: float = BARGE_IN_GUARD_S
    backchannel_max_chars: int = BACKCHANNEL_MAX_CHARS
    vad_timeout_s: float = VAD_TIMEOUT_S

    @classmethod
    def from_env(cls) -> "CallSettings":
        return cls(
            brain_led=True,
            decoupled=True,
            brain_led_audio=_env_flag("VOICE_BRAIN_LED_AUDIO", "1"),
            audio_watchdog=_env_flag("VOICE_AUDIO_WATCHDOG", "1"),
            timeout_filler=_env_flag("VOICE_TIMEOUT_FILLER", "1"),
            timeout_filler_s=_env_float("VOICE_TIMEOUT_FILLER_S", TEXT_FILLER_TIMEOUT_S),
            history_max_items=_env_int("VOICE_HISTORY_MAX_ITEMS", HISTORY_MAX_ITEMS),
            enable_turn_read_tag=_env_flag("VOICE_TURN_READ_TAG", "0"),
            opening_lead_silence_s=_env_float("VOICE_OPENING_LEAD_SILENCE_S", OPENING_LEAD_SILENCE_S),
            barge_in_guard_s=_env_float("VOICE_BARGE_IN_GUARD_S", BARGE_IN_GUARD_S),
            backchannel_max_chars=_env_int("VOICE_BACKCHANNEL_MAX_CHARS", BACKCHANNEL_MAX_CHARS),
            vad_timeout_s=_env_float("VOICE_VAD_TIMEOUT_S", VAD_TIMEOUT_S),
        )


@dataclass
class CallState:
    """一通电话里会影响「主脑这一轮怎么说」的唯一权威状态容器。"""

    settings: CallSettings = field(default_factory=CallSettings.from_env)
    opening_delivered: bool = False
    hello_streak: int = 0
    interruption_streak: int = 0
    # 代码为什么请主脑开口：silent / thinking / giveup / time_limit / operator_end，用完即清
    pending_trigger: str | None = None
    silent_due: bool = False
    thinking_due: bool = False
    time_low_due: bool = False
    ending_requested: bool = False
    end_deadline: float | None = None
    filler_count: int = 0
    repeat_guard: str | None = None
    pending_attention: str | None = None
    last_disposition: str | None = None
    canned_played_this_turn: bool = False

    def take_pending_trigger(self) -> str | None:
        trigger = self.pending_trigger
        self.pending_trigger = None
        return trigger

    def take_repeat_guard(self) -> str | None:
        """单次消费复读反例（Slot 4 · LineEvent）：读出即清空，只对下一轮生效。"""
        guard = self.repeat_guard
        self.repeat_guard = None
        return guard

    def take_pending_attention(self) -> str | None:
        """单次消费技能注意力提醒（Slot 4 · LineEvent）：读出即清空，只对当轮生效。"""
        note = self.pending_attention
        self.pending_attention = None
        return note

    def consume_watchdog_due(self) -> tuple[bool, bool]:
        """单次消费静音/思考看门狗标志，返回 (silent_due, thinking_due)。"""
        s, t = self.silent_due, self.thinking_due
        self.silent_due = False
        self.thinking_due = False
        return s, t
