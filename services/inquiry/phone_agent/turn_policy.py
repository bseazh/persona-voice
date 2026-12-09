"""代码级回合策略状态机（R8 大减法：只管物理边界，话轮语义 100% 交给主脑）。

职责：
1. should_skip_extraction：≤4 字且不含数字的纯口癖跳过 LLM 记账提取；
2. HalloEchoGate：兼容旧单测的轻量纯「喂」合并器；
3. TurnPolicyEngine：
   - 主叫开场状态机：
     * 未完成开场前，对方首声「喂」→ 立刻主动播 opening_line（确认对方 + 自报家门 + 来意），
       绝不回「哎在在，您说。」把主叫变成被叫
     * 对方第一句是实质内容（「哪位啊」）→ 走 LLM 并同样标记开场已完成
     * 已开场后再连喂只管物理边界（R9 迭代：极短轻应——R8 实测交主脑自由
       接话会逐字重播开场白触发一票否决）：
       第 1 次 → 轻应「哎，在的。」
       第 2 次 → 轻应「哎，听得到，您说。」+ 提音量
       第 3 次 → 判定线路故障：转微信安全挂断
   - 打断截半与让话控制（极简）：
     * 历史里所有 interrupted=True 的 AI 消息显式追加「（被打断，后半句对方没听到）」
     * 连续被打断 ≥2 次 → 仅一句极轻提示（简短回应让对方先说完）；≤1 次不注入任何指令
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import time

_BACKCHANNEL_RE = re.compile(r"^[喂嗯啊哦嘿欸诶哈呀呃]{1,4}[\s。！!？?~～，,]*$")
# R5：已开场后对方单说「嗯。」「啊。」「呃。」属于思考/应和口癖，不是线路试探。
_POST_OPENING_THINKING_ACK_RE = re.compile(r"^[嗯啊呃哦噢]{1,2}[\s。！!？?~～，,]*$")
_HELLO_CALLOUT_RE = re.compile(
    r"^(?:[喂哎诶嗯]+[\s，,。！!？?]*)+(?:你好|您好|在吗|听得到吗|能听到吗)?[\s，,。！!？?~～]*$"
)

# 兼容旧单测导出
HELLO_ECHO_REPLY = "哎，在的，您说。"

# R9 迭代：第 1/2 次纯「喂」的极短物理轻应（无业务内容的电话气口，非台词样本）。
# R8 实测（R9 基线 67.42）交主脑自由发挥会逐字重播开场白触发逐字复读否决。
HELLO_STEP1_REPLY = "哎，在的。"
HELLO_STEP2_REPLY = "哎，听得到，您说。"
HELLO_STEP3_WECHAT_HANGUP = "可能信号不太好，我用这个号加您微信聊哈，先挂啦。"
INTERRUPTED_TAG = "（被打断，后半句对方没听到）"


def is_pure_backchannel(text: str) -> bool:
    """纯口癖：只有喂/嗯/啊类单字堆叠（≤4 字）加标点，无其他内容。"""
    return bool(_BACKCHANNEL_RE.match((text or "").strip()))


def is_post_opening_thinking_ack(text: str) -> bool:
    """已开场后纯思考/应和单字（「嗯。」「啊。」「呃。」），不含「喂」或问候词。"""
    t = (text or "").strip()
    if not t:
        return False
    return bool(_POST_OPENING_THINKING_ACK_RE.match(t))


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
    skip_turn: bool = False          # True 时静默跳过本轮（如已开场后对方只说「嗯。」）
    should_hangup: bool = False      # 播完后是否立即挂断（第 3 次喂转微信）
    boost_volume: bool = False       # 是否建议提高音量（第 2 次喂）
    interruption_directive: str | None = None  # 注入给 LLM 的打断恢复/让话指令
    hello_streak: int = 0
    interruption_streak: int = 0


class TurnPolicyEngine:
    """把「三级连喂阶梯」与「打断 1 补 2 让」写死在代码里的回合控制器。"""

    def __init__(
        self,
        *,
        buyer_short: str = "",
        biz_short: str = "",
        supplier_short: str = "",
        opening_line: str = "",
    ) -> None:
        self.buyer_short = buyer_short
        self.biz_short = biz_short
        self.supplier_short = supplier_short
        # R2 复盘改动 1：主叫开场状态机。接通后无论对方是否先说「喂」，
        # 都必须由我方主动完成「确认对方 + 自报家门 + 一句话来意」。
        # R8：零硬编码人设——buyer_short 由外部从 CallTaskSpec.buyer_identity 注入。
        self.opening_line = opening_line or self._default_opening_line()
        self.opening_delivered: bool = False
        self.hello_streak: int = 0
        self.interruption_streak: int = 0

    def _default_opening_line(self) -> str:
        if self.supplier_short and self.buyer_short:
            return f"喂您好，是{self.supplier_short}那边吧？我是{self.buyer_short}，想问下{self.biz_short or '业务'}的事。"
        if self.supplier_short:
            return f"喂您好，是{self.supplier_short}那边吧？您好，想跟您咨询下业务。"
        return "您好，想跟您咨询下业务。"

    def mark_opening_delivered(self) -> None:
        """开场音频已由 agent.py 预缓存直播时（callee 未先开口），在此标记完成。"""
        self.opening_delivered = True

    def note_assistant_outcome(self, *, interrupted: bool) -> None:
        """每次 AI 播报结束时记录是否被中途打断。"""
        if interrupted:
            self.interruption_streak += 1
        else:
            self.interruption_streak = 0

    def evaluate_user_turn(self, user_text: str) -> TurnDecision:
        """根据用户最新一句话与当前打断计数，返回确定性回合策略。"""
        clean = (user_text or "").strip()

        # R2 复盘改动 1：未完成开场前，任何首声都不回「哎在在，您说。」——
        # 对方先说「喂」→ 立刻主动完成开场（0ms 固定句，不走 LLM）；
        # 对方第一句是实质内容（「哪位啊」「什么事」）→ 走 LLM 正常回复，
        # 但同样视为开场已完成（LLM 按提示词跳步自报家门）。
        if not self.opening_delivered:
            self.opening_delivered = True
            if is_hello_probe(clean):
                # R9：首声喂播开场也计入连喂计数（hello_streak=1）——否则对方
                # 连续喊喂永远累计不到 3 次，线路故障保护形同虚设。
                self.hello_streak = 1
                return TurnDecision(
                    canned_reply=self.opening_line,
                    hello_streak=1,
                    interruption_streak=self.interruption_streak,
                )

        # R5 修复：已开场后对方只说一声「嗯。」「啊。」「呃。」属于思考/听讲口癖，
        # 不应误触发「哎在的在的，能听到吧？」打断对方，静默等待对方说完即可。
        if is_post_opening_thinking_ack(clean):
            self.hello_streak = 0
            return TurnDecision(
                skip_turn=True,
                hello_streak=0,
                interruption_streak=self.interruption_streak,
            )

        if is_hello_probe(clean):
            self.hello_streak += 1
            # R9 迭代：第 1/2 次纯「喂」改用极短物理轻应——R8 基线实测交主脑
            # 自由接话会逐字重播完整开场白（逐字复读一票否决）；3~6 字轻应
            # 无业务内容、每次措辞不同，既不冷场也不复读。
            if self.hello_streak == 1:
                return TurnDecision(
                    canned_reply=HELLO_STEP1_REPLY,
                    hello_streak=1,
                    interruption_streak=self.interruption_streak,
                )
            if self.hello_streak == 2:
                return TurnDecision(
                    canned_reply=HELLO_STEP2_REPLY,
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

        # 对方说了实质内容：清零连喂计数。R8 大减法——删除 R5/R7 的整段场景化
        # 强指令（没听清/套预算/自报公司等），LiveKit 历史里已有实际播出文本，
        # 高智商主脑天然看得懂；仅连续 ≥2 次被打断时给一句极轻提示。
        self.hello_streak = 0
        directive: str | None = None
        if self.interruption_streak >= 2:
            directive = "（提示：刚才连续两次话音重叠，本轮请简短回应并让对方先说完）"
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
