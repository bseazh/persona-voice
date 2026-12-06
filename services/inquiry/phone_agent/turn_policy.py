"""代码级回合策略状态机（不靠 Prompt 赌模型自觉）。

职责：
1. should_skip_extraction：≤4 字且不含数字的纯口癖跳过 LLM 记账提取；
2. HalloEchoGate：兼容旧单测的轻量纯「喂」合并器；
3. TurnPolicyEngine（核心新增）：
   - 三级连喂阶梯：
     * 第 1 次纯「喂 / 哎你好」呼应 → 回「哎在在，您说。」并停下，不推进自我介绍
     * 第 2 次纯「喂」 → 提高清晰度短报来意（「哎听得到吗？我是深圳觅拓小陈，问下工作站出租。」）
     * 第 3 次纯「喂」 → 直接转微信并挂断（「可能信号不太好，我用这个号加您微信聊哈，先挂啦。」）
   - 打断截半与让话控制：
     * 历史里所有 interrupted=True 的 AI 消息显式追加「（被打断，后半句对方没听到）」
     * 连续被打断 1 次 → 注入「只补刚才没说完的那半句，绝不从头重说」
     * 连续被打断 ≥2 次 → 注入「本轮必须让话：只回≤10字短句，等对方讲完」
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import time

_BACKCHANNEL_RE = re.compile(r"^[喂嗯啊哦嘿欸诶哈呀呃]{1,4}[\s。！!？?~～，,]*$")
_HELLO_CALLOUT_RE = re.compile(
    r"^(?:[喂哎诶嗯]+[\s，,。！!？?]*)+(?:你好|您好|在吗|听得到吗|能听到吗)?[\s，,。！!？?~～]*$"
)

# 兼容旧单测导出
HELLO_ECHO_REPLY = "哎，在的，您说。"

HELLO_STEP1_REPLY = "哎在在，您说。"
HELLO_STEP3_WECHAT_HANGUP = "可能信号不太好，我用这个号加您微信聊哈，先挂啦。"
INTERRUPTED_TAG = "（被打断，后半句对方没听到）"


def is_pure_backchannel(text: str) -> bool:
    """纯口癖：只有喂/嗯/啊类单字堆叠（≤4 字）加标点，无其他内容。"""
    return bool(_BACKCHANNEL_RE.match((text or "").strip()))


def is_hello_probe(text: str) -> bool:
    """对方在试探线路/呼应（「喂」「喂你好」「喂能听到吗」），不含实质业务问答。"""
    t = (text or "").strip()
    if not t or len(t) > 10:
        return False
    return bool(_BACKCHANNEL_RE.match(t) or _HELLO_CALLOUT_RE.match(t))


def should_skip_extraction(text: str) -> bool:
    """≤4 字且不含数字 → 本轮没有任何可记账的事实，跳过 LLM 提取。"""
    t = (text or "").strip()
    return bool(t) and len(t) <= 4 and not any(ch.isdigit() for ch in t)


class HalloEchoGate:
    """兼容旧单测的轻量「喂喂喂」合并器。"""

    def __init__(self, quiet_window_s: float = 60.0, clock=time.monotonic):
        self._quiet = quiet_window_s
        self._clock = clock
        self._last_echo: float | None = None
        self._streak = 0

    def on_turn(self, text: str) -> str | None:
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


@dataclass
class TurnDecision:
    """代码级回合决策结果。"""

    canned_reply: str | None = None  # 非 None 时直接播报该句，跳过 LLM
    should_hangup: bool = False      # 播完后是否立即挂断（第 3 次喂转微信）
    boost_volume: bool = False       # 是否建议提高音量（第 2 次喂）
    interruption_directive: str | None = None  # 注入给 LLM 的打断恢复/让话指令
    hello_streak: int = 0
    interruption_streak: int = 0


class TurnPolicyEngine:
    """把「三级连喂阶梯」与「打断 1 补 2 让」写死在代码里的回合控制器。"""

    def __init__(self, *, buyer_short: str = "深圳觅拓小陈", biz_short: str = "工作站出租") -> None:
        self.buyer_short = buyer_short
        self.biz_short = biz_short
        self.hello_streak: int = 0
        self.interruption_streak: int = 0

    def note_assistant_outcome(self, *, interrupted: bool) -> None:
        """每次 AI 播报结束时记录是否被中途打断。"""
        if interrupted:
            self.interruption_streak += 1
        else:
            self.interruption_streak = 0

    def evaluate_user_turn(self, user_text: str) -> TurnDecision:
        """根据用户最新一句话与当前打断计数，返回确定性回合策略。"""
        clean = (user_text or "").strip()
        if is_hello_probe(clean):
            self.hello_streak += 1
            if self.hello_streak == 1:
                return TurnDecision(
                    canned_reply=HELLO_STEP1_REPLY,
                    hello_streak=1,
                    interruption_streak=self.interruption_streak,
                )
            if self.hello_streak == 2:
                return TurnDecision(
                    canned_reply=f"哎听得到吗？我是{self.buyer_short}，问下{self.biz_short}。",
                    boost_volume=True,
                    hello_streak=2,
                    interruption_streak=self.interruption_streak,
                )
            return TurnDecision(
                canned_reply=HELLO_STEP3_WECHAT_HANGUP,
                should_hangup=True,
                hello_streak=self.hello_streak,
                interruption_streak=self.interruption_streak,
            )

        # 对方说了实质内容：清零连喂计数，检查上一轮 AI 是否被打断
        self.hello_streak = 0
        directive: str | None = None
        if self.interruption_streak == 1:
            directive = (
                "【本轮回合策略（必须执行）】你上一句说到一半被打断了（见历史末尾标注）："
                "先用两三个字接住对方刚说的话，再只补完你刚才没说完的那半句，严禁把整句话从头重说一遍。"
            )
        elif self.interruption_streak >= 2:
            directive = (
                "【本轮回合策略（必须执行）】你已连续两次被对方打断，本轮必须让话："
                "只顺着对方回一句不超过 10 个字的短应答，立刻停下等对方把话说完，严禁推进新问题。"
            )
        return TurnDecision(
            interruption_directive=directive,
            hello_streak=0,
            interruption_streak=self.interruption_streak,
        )


def format_turn_text_with_interruption(text: str, *, interrupted: bool) -> str:
    """给截断的 assistant 历史消息追加显式打断标记，避免 LLM 误以为对方听完了整句。"""
    clean = (text or "").strip()
    if not clean:
        return clean
    if interrupted and INTERRUPTED_TAG not in clean:
        return f"{clean}{INTERRUPTED_TAG}"
    return clean
