"""代码级回合策略状态机（不靠 Prompt 赌模型自觉）。

职责：
1. should_skip_extraction：≤4 字且不含数字的纯口癖跳过 LLM 记账提取；
2. HalloEchoGate：兼容旧单测的轻量纯「喂」合并器；
3. TurnPolicyEngine（核心新增）：
   - 主叫开场状态机（R2 复盘）：
     * 未完成开场前，对方首声「喂」→ 立刻主动播 opening_line（确认对方 + 自报家门 + 来意），
       绝不回「哎在在，您说。」把主叫变成被叫
     * 对方第一句是实质内容（「哪位啊」）→ 走 LLM 并同样标记开场已完成
     * 已开场后再连喂才走三级阶梯（R7 重构：第 1 次绝不闭嘴交权）：
       第 1 次 → 不再回 canned「哎在的在的，能听到吧？」（R6 复测两次答非所问逼用户催话），
         改为 canned_reply=None + 注入推进指令，交回 LLM 顺业务推进
       第 2 次 → 提高清晰度短报来意（「哎能听到吗？我是深圳觅拓小陈，问下工作站出租。」）
       第 3 次 → 直接转微信并挂断（「可能信号不太好，我用这个号加您微信聊哈，先挂啦。」）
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
# R5：已开场后对方单说「嗯。」「啊。」「呃。」属于思考/应和口癖，不是线路试探。
_POST_OPENING_THINKING_ACK_RE = re.compile(r"^[嗯啊呃哦噢]{1,2}[\s。！!？?~～，,]*$")
_HELLO_CALLOUT_RE = re.compile(
    r"^(?:[喂哎诶嗯]+[\s，,。！!？?]*)+(?:你好|您好|在吗|听得到吗|能听到吗)?[\s，,。！!？?~～]*$"
)

# 兼容旧单测导出
HELLO_ECHO_REPLY = "哎，在的，您说。"

# R2 复盘旧第 1 级 canned（R7 起弃用：第 1 次「喂」改为交回 LLM 推进，见
# HELLO_STEP1_DIRECTIVE）；常量保留仅供历史日志对照。
HELLO_STEP1_REPLY = "哎在的在的，能听到吧？"
# R7：已开场后第 1 次纯「喂」的推进指令——绝不闭嘴、绝不反问「能听到吧」后干等。
HELLO_STEP1_DIRECTIVE = (
    "【本轮回合策略（必须执行）】对方刚喊了一声「喂」，是在催话或确认在线，不是在试线路："
    "先用 3~4 字轻接（如「哎在的，」），立刻顺着推进当前业务问题（下一问），"
    "严禁反问「能听到吧？」后停下等对方，也严禁逐字重复你前面已经说过的话。"
)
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
        buyer_short: str = "深圳觅拓小陈",
        biz_short: str = "工作站出租",
        supplier_short: str = "",
        opening_line: str = "",
    ) -> None:
        self.buyer_short = buyer_short
        self.biz_short = biz_short
        self.supplier_short = supplier_short
        # R2 复盘改动 1：主叫开场状态机。接通后无论对方是否先说「喂」，
        # 都必须由我方主动完成「确认对方 + 自报家门 + 一句话来意」。
        self.opening_line = opening_line or self._default_opening_line()
        self.opening_delivered: bool = False
        self.hello_streak: int = 0
        self.interruption_streak: int = 0

    def _default_opening_line(self) -> str:
        if self.supplier_short:
            return f"喂您好，是{self.supplier_short}那边吧？我是{self.buyer_short}，想问下{self.biz_short}的事。"
        return f"喂您好，我是{self.buyer_short}，想问下{self.biz_short}的事。"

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
                return TurnDecision(
                    canned_reply=self.opening_line,
                    hello_streak=0,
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
            if self.hello_streak == 1:
                # R7 重构：第 1 次纯「喂」绝不闭嘴交权——R6 复测两次 canned
                # 「哎在的在的，能听到吧？」答非所问，逼用户连催「能能能你说」。
                # 改为交回 LLM：轻接一声立刻推进业务（canned_reply=None）。
                return TurnDecision(
                    canned_reply=None,
                    interruption_directive=HELLO_STEP1_DIRECTIVE,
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
        else:
            # R5 复盘：对方给出实质信号时的定向回合指令（先接对方的问题，再推进）。
            if re.search(r"没听清|听不清|没听懂|信号卡|信号不好", clean) and re.search(
                r"哪位|你是谁|你是谁呀", clean
            ):
                directive = (
                    "【本轮回合策略（必须执行）】对方没听清并问你是哪位："
                    "先用不超过 12 个字自报「我是深圳觅拓小陈」，说完就停等对方反应；"
                    "不要倒需求清单，也不要解释信号原因。"
                )
            elif re.search(r"没听清|听不清|没听懂|信号卡|信号不好", clean):
                directive = (
                    "【本轮回合策略（必须执行）】对方说没听清：先说「哎抱歉」，"
                    "再用更短的一句把来意重说一遍（不超过 10 个字），只重说一次，不解释信号原因。"
                )
            elif re.search(r"请问什么事|什么事|啥事|找我什么事|你是哪位|你是谁", clean):
                directive = (
                    "【本轮回合策略（必须执行）】对方已自报公司并问你什么事："
                    "一句话说来意（深圳觅拓，想租工作站询价），"
                    "不再反问对方是谁、不再确认对方公司名。"
                )
            elif re.search(r"预算|你说个数|报个数|给个底价|底价", clean):
                directive = (
                    "【红线（必须执行）】对方在套你的预算数字：一句话挡回——"
                    "「预算得看配置和租期，您那边什么配置什么价，我们对一下」。"
                    "说完就停；绝不报任何数字，也不追加任何别的要求。"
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
