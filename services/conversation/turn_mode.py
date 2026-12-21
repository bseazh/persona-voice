"""P2 · 对话反应与目标推进分离（0ms 纯函数，无 LLM / 无 LiveKit 依赖）。

设计目标：
- 当对方在反问我方身份、追问细节/编号、质疑复读、喊「喂/能听到吗」时，
  判为 ``respond_only``（纯回应模式）：本轮上下文**不注入** Goal 缺项清单，
  模型只需简短自然地回应对方当下这句话，说完就停——从结构上杜绝
  「答完对方问题又条件反射把上一个未答目标粘回句尾」。
- 当对方给出业务信息或催推进（「有的」「880一台」「然后呢」「您说」）时，
  判为 ``advance_goal``（推进模式）：正常注入 Goal 缺项清单，顺畅推进。
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Literal

TurnMode = Literal["respond_only", "advance_goal"]

# 明确催推进 / 给出业务答复的信号优先判定为 advance_goal。
_ADVANCE_CUE_RE = re.compile(
    r"(然后呢|往下说|继续说|还有吗|还有什么|说重点|你问吧|您问吧|直接问|"
    r"有对应款|有替代|有现货|没现货|没有现货|开专票|能开票|可以开|没问题|"
    r"含税|不含税|多少钱|报价|交期|工作日|现货|发微信|加微信|型号|系列|"
    r"\d{2,})"
)

# 纯回应信号：对方在确认信号、抱怨复读、问我方是谁/哪家、追问编号/参数。
_HEAR_FAIL_RE = re.compile(
    r"(没听清|听不清|听不见|没听到|再说一遍|刚说啥|刚才说什么|刚才说啥|什么什么)"
)
_SIGNAL_OR_REPEAT_RE = re.compile(
    r"(能听到吗|听得到吗|信号|卡了|卡顿|断断续续|怎么.{0,6}重复|"
    r"来来回回|刚说过|说过一遍|问过)"
)
_IDENTITY_OR_SIDE_Q_RE = re.compile(
    r"(哪位|是谁|哪个公司|什么公司|哪家公司|你贵姓|怎么称呼|打错|"
    r"几多号|什么号|什么编号|哪个号|多少号|什么意思|你说什么|没听清|"
    r"是不是.{0,4}(?:AI|ai|机器人|自动|录音))"
)
_SHORT_HELLO_RE = re.compile(r"^[喂哎诶嗯啊哦哈呀呃\s，,。！!？?~～]{1,8}$")


@dataclass(frozen=True)
class TurnModeDecision:
    mode: TurnMode
    reason: str


def classify_turn_mode(user_text: str | None) -> TurnModeDecision:
    """将对方本轮发言归类为纯回应（respond_only）或目标推进（advance_goal）。"""
    clean = (user_text or "").strip()
    if not clean:
        return TurnModeDecision(mode="advance_goal", reason="no_user_text")

    if _HEAR_FAIL_RE.search(clean):
        return TurnModeDecision(mode="respond_only", reason="callee_did_not_hear")

    if _SIGNAL_OR_REPEAT_RE.search(clean):
        return TurnModeDecision(mode="respond_only", reason="signal_or_repeat_complaint")

    if _SHORT_HELLO_RE.fullmatch(clean):
        return TurnModeDecision(mode="respond_only", reason="short_hello_or_ack")

    if _IDENTITY_OR_SIDE_Q_RE.search(clean) and not _ADVANCE_CUE_RE.search(clean):
        return TurnModeDecision(mode="respond_only", reason="identity_or_side_question")

    if _ADVANCE_CUE_RE.search(clean):
        return TurnModeDecision(mode="advance_goal", reason="business_answer_or_continue")

    # 兜底：对方抛出简短反问句且无业务答复关键词时，先回应不硬推。
    if clean.endswith(("？", "?")) and len(clean) <= 18:
        return TurnModeDecision(mode="respond_only", reason="short_question")

    return TurnModeDecision(mode="advance_goal", reason="default_advance")


def respond_only_message(reason: str) -> str:
    """纯回应模式下的极简 1 行提示（替代 Goal 缺项清单注入）。"""
    reason_zh = {
        "callee_did_not_hear": "对方没听清你刚才的话——用一句话简短清楚重说你上一句的核心意思，绝不要反问对方再说一遍",
        "signal_or_repeat_complaint": "对方反馈信号或觉得重复",
        "short_hello_or_ack": "对方在确认听得到",
        "identity_or_side_question": "对方在问我方身份或细节",
        "short_question": "对方正在反问",
    }.get(reason, "对方正在插话互动")
    return (
        f"【通话情况】\n"
        f"本轮模式：纯回应 · {reason_zh}。"
        "只用一句简短大白话直接回应对方刚说的话，说完就停，不要追问其他业务问题。"
    )
