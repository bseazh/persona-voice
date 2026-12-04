"""话轮入口的轻量口癖过滤（第一轮精简改造）。

只做两件事，全部不进 LLM：
- should_skip_extraction：≤4 字且不含数字的纯口癖（喂/嗯/好/行）跳过本轮 LLM 提取；
- HalloEchoGate：连续纯「喂」合并处理——第一次放行给主脑自然接（主脑会说「哎，在的」），
  之后短时间内的重复「喂」直接回固定短句，不再让主脑生成「线路诊断」话术。
"""
from __future__ import annotations

import re
import time

_BACKCHANNEL_RE = re.compile(r"^[喂嗯啊哦嘿欸诶哈呀呃]{1,4}[\s。！!？?~～，,]*$")

# 连续「喂」的固定短回应：一次确认，随后衔接主话题（由主脑按账本事实继续）。
HELLO_ECHO_REPLY = "哎，在的，您说。"


def is_pure_backchannel(text: str) -> bool:
    """纯口癖：只有喂/嗯/啊类单字堆叠（≤4 字）加标点，无其他内容。"""
    return bool(_BACKCHANNEL_RE.match((text or "").strip()))


def should_skip_extraction(text: str) -> bool:
    """≤4 字且不含数字 → 本轮没有任何可记账的事实，跳过 LLM 提取。"""
    t = (text or "").strip()
    return bool(t) and len(t) <= 4 and not any(ch.isdigit() for ch in t)


class HalloEchoGate:
    """「喂喂喂」连击合并器：quiet_window 内的重复纯「喂」只回固定短句。

    - 第一次纯「喂」：返回 None，放行给聊天主脑自然接（它自己会说「哎，在的」）。
    - quiet_window 内的后续纯「喂」：返回 HELLO_ECHO_REPLY，调用方直接播报，不进 LLM。
    - 一旦对方说了实质内容（非纯口癖），计数清零。
    """

    def __init__(self, quiet_window_s: float = 60.0, clock=time.monotonic):
        self._quiet = quiet_window_s
        self._clock = clock
        self._last_echo: float | None = None
        self._streak = 0

    def on_turn(self, text: str) -> str | None:
        """返回 None = 正常走主脑；返回字符串 = 用该短回应，跳过 LLM。"""
        if is_pure_backchannel(text):
            self._streak += 1
            now = self._clock()
            if self._streak > 1 and self._last_echo is not None and now - self._last_echo < self._quiet:
                self._last_echo = now
                return HELLO_ECHO_REPLY
            self._last_echo = now
            return None
        self._streak = 0
        self._last_echo = None
        return None
