"""buyer-talk 5.2/5.3：一通电话的通话状态与接通时定好的设置（M2/M3）。

- `CallState`：同一个事实只有一个字段（plan「回合函数合并后长什么样」的表）。
  存在已有的通话会话对象上（`PhoneSessionCore.call_state`），不新建表。
- `CallSettings.from_env()`：全仓库唯一读回合相关环境变量的地方；接通时调一次。
  旧路（`llm_node_legacy` 与 legacy 文字入口）在过渡期仍按今天的行为自己读——
  第 7 步删旧路时一并删掉那些读取点。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Literal

EngineName = Literal["unified", "legacy"]


def _env_flag(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes")


@dataclass
class CallSettings:
    """接通时读一次、整通不变的设置（M3：回合代码不再读环境变量）。"""

    engine: EngineName = "unified"
    brain_led: bool = True
    decoupled: bool = True
    brain_led_audio: bool = True
    audio_watchdog: bool = True
    timeout_filler: bool = True
    timeout_filler_s: float = 1.0
    history_max_items: int = 20

    @classmethod
    def from_env(cls) -> "CallSettings":
        engine = os.getenv("VOICE_TURN_ENGINE", "unified").strip().lower()
        if engine not in ("unified", "legacy"):
            engine = "unified"
        try:
            timeout_filler_s = float(os.getenv("VOICE_TIMEOUT_FILLER_S", "1.0"))
        except ValueError:
            timeout_filler_s = 1.0
        try:
            history_max_items = int(os.getenv("VOICE_HISTORY_MAX_ITEMS", "20"))
        except ValueError:
            history_max_items = 20
        return cls(
            engine=engine,  # type: ignore[arg-type]
            brain_led=_env_flag("VOICE_BRAIN_LED", "1"),
            decoupled=_env_flag("INQUIRY_DECOUPLED_CHAT", "1"),
            brain_led_audio=_env_flag("VOICE_BRAIN_LED_AUDIO", "1"),
            audio_watchdog=_env_flag("VOICE_AUDIO_WATCHDOG", "1"),
            timeout_filler=not _env_flag("VOICE_TIMEOUT_FILLER"),
            timeout_filler_s=timeout_filler_s,
            history_max_items=history_max_items,
        )


@dataclass
class CallState:
    """一通电话里会影响「主脑这一轮怎么说」的状态——一种事实一个字段（M2）。"""

    settings: CallSettings = field(default_factory=CallSettings.from_env)
    opening_delivered: bool = False
    hello_streak: int = 0
    interruption_streak: int = 0
    # 代码为什么请主脑开口：silent / thinking / giveup / time_limit / operator_end，用完即清
    pending_trigger: str | None = None
    ending_requested: bool = False
    end_deadline: float | None = None
    filler_count: int = 0
    repeat_guard: str | None = None

    def take_pending_trigger(self) -> str | None:
        trigger = self.pending_trigger
        self.pending_trigger = None
        return trigger
