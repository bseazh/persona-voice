"""Wait-for-Hello 开场窗口：接通后先给对方 2 秒说「喂」，避免与对方第一声撞车。

纯逻辑、可单测：agent.py 把 user_state_changed 事件喂给 HelloGate，
接通后 await gate.callee_spoke_first(timeout) 决定是 AI 先开口还是让框架自然回应对方的「喂」。
"""
from __future__ import annotations

import asyncio

DEFAULT_WINDOW_SECONDS = 2.0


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
