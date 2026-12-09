"""Wait-for-Hello 开场窗口：接通后先给对方窗口期说「喂」，避免与对方第一声撞车。

纯逻辑、可单测：agent.py 把 user_state_changed 事件喂给 HelloGate，
接通后 await gate.callee_spoke_first(timeout) 决定是 AI 先开口还是让框架自然回应对方的「喂」。

Phase 1（FR-006）：窗口阈值统一从规则清单读取（R-13）。历史上本模块兜底默认
（2.0s）与 agent.py 实际默认（1.2s）漂移，现统一为 WAIT_FOR_HELLO_WINDOW_S=1.2。
"""
from __future__ import annotations

import asyncio
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.conversation.rules import WAIT_FOR_HELLO_WINDOW_S  # noqa: E402

DEFAULT_WINDOW_SECONDS = WAIT_FOR_HELLO_WINDOW_S


class HelloGate:
    def __init__(self) -> None:
        self._started = asyncio.Event()

    def on_user_state(self, new_state: str) -> None:
        if new_state == "speaking":
            self._started.set()

    @property
    def spoke(self) -> bool:
        return self._started.is_set()

    async def callee_spoke_first(self, timeout: float = DEFAULT_WINDOW_SECONDS) -> bool:
        """True = 对方在窗口内先开口（AI 不要抢着说，交给框架自然回应）；False = 对方沉默，AI 主动开场。"""
        if self._started.is_set():
            return True
        try:
            await asyncio.wait_for(self._started.wait(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            return False
