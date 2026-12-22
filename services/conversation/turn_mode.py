"""P2 + 真人化改造 · 对话反应/微信收尾/目标推进分离与代码级提及预算（0ms 纯函数）。

设计目标：
- ``respond_only``（纯回应模式）：对方反问身份（「哪里？」「哪位？」）、质疑是不是机器人、
  追问细节/编号、抱怨复读、喊「喂/能听到吗」时，不注入 Goal 缺项清单，首句 ≤10 字直答并停顿。
- ``wechat_handoff``（转微信收尾模式）：对方说「加微信吧 / 你先加我微信吧 / 发资料给我」时，
  立即停止追问产品问题（不注入任何未答产品 Goal），按 BuyerFacts.wechat_mode 核对微信号并单句收尾。
- ``advance_goal``（推进模式）：正常注入 Goal 缺项清单，顺畅推进。
- ``DialogueBudget``（0ms 提及预算）：追踪我方/对方公司名、对标型号提及次数（上限 1），
  「我这边 / 想问下 / 请问」累计次数（上限各 2），以及上一轮句首语气词（禁连续复用），
  仅在触发时输出 ≤1 行紧凑禁令。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Literal

from services.conversation.de_robotize import strip_turn_read_tag

TurnMode = Literal["respond_only", "wechat_handoff", "advance_goal"]

# 明确要求加微信 / 发资料转线下沟通的信号：优先切 wechat_handoff，禁止再追问产品。
_WECHAT_HANDOFF_RE = re.compile(
    r"(先加微信|加个微信|加我微信|加你微信|加微信|发微信|微信聊|微信发我|发我微信|发资料给我|拉个微信|拉微信|留个微信)"
)

# 直接质疑是不是 AI / 机器人：走诚实简短披露 + 引导留微信。
_ROBOT_CHECK_RE = re.compile(
    r"(是不是.{0,4}(?:AI|ai|机器人|自动|录音)|你(?:这边)?是(?:机器人|AI|ai)吗|机器人吗|人工智能吗)"
)

# 明确催推进 / 给出业务答复的信号判定为 advance_goal。
_ADVANCE_CUE_RE = re.compile(
    r"(然后呢|往下说|继续说|还有吗|还有什么|说重点|你问吧|您问吧|直接问|"
    r"有对应款|有替代|有现货|没现货|没有现货|开专票|能开票|可以开|没问题|"
    r"含税|不含税|多少钱|报价|交期|工作日|现货|型号|系列|"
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
    r"(^哪里[？?！!。，,\s]*$|你们(?:这边)?是哪里|哪里的|哪家|哪位|是谁|哪个公司|什么公司|哪家公司|"
    r"你贵姓|怎么称呼|打错|几多号|什么号|什么编号|哪个号|多少号|什么意思|你说什么|没听清)"
)
_SHORT_HELLO_RE = re.compile(r"^[喂哎诶嗯啊哦哈呀呃\s，,。！!？?~～]{1,8}$")

_TRACKED_PHRASES: tuple[str, ...] = ("我这边", "想问下", "请问")
_PHRASE_LIMIT = 2
_LEADING_OPENERS: tuple[str, ...] = (
    "好的，那",
    "好的那",
    "哎呀",
    "好的",
    "嗯嗯",
    "哎",
    "嗯",
    "啊",
    "哦",
    "行",
    "诶",
)


@dataclass(frozen=True)
class TurnModeDecision:
    mode: TurnMode
    reason: str


@dataclass(frozen=True)
class DialogueBudget:
    """通话级 0ms 表达预算快照。"""

    mentioned_buyer: bool = False
    mentioned_supplier: bool = False
    mentioned_model: bool = False
    phrase_counts: dict[str, int] = field(default_factory=dict)
    last_opener: str | None = None

    def render_hint(self) -> str:
        """压缩为 ≤1 行的紧凑禁令；无任何触发项时返回空串（零上下文膨胀）。"""
        parts: list[str] = []
        mentioned_entities: list[str] = []
        if self.mentioned_buyer or self.mentioned_supplier:
            mentioned_entities.append("公司名")
        if self.mentioned_model:
            mentioned_entities.append("型号全称")
        if mentioned_entities:
            parts.append(f"已提过{'与'.join(mentioned_entities)}，改用「我们/咱们/这款」勿再重复全称")

        exhausted = [p for p in _TRACKED_PHRASES if self.phrase_counts.get(p, 0) >= _PHRASE_LIMIT]
        if exhausted:
            parts.append("禁用已用满词：" + "/".join(exhausted))

        if self.last_opener:
            parts.append(f"本轮句首禁「{self.last_opener}」")

        if not parts:
            return ""
        return "【表达约束】" + "；".join(parts) + "。"


def _short_buyer_name(identity: str) -> str:
    clean = re.sub(r"[（(][^）)]*[）)]", "", (identity or "")).strip()
    for suffix in (
        "机器人科技有限公司",
        "信息科技有限公司",
        "电子科技有限公司",
        "网络科技有限公司",
        "科技有限公司",
        "有限责任公司",
        "股份有限公司",
        "有限公司",
        "公司",
    ):
        if clean.endswith(suffix) and len(clean) > len(suffix) + 1:
            clean = clean[: -len(suffix)]
            break
    if clean.startswith("深圳市") and len(clean) > 4:
        clean = "深圳" + clean[3:]
    return clean


def _model_keywords(call_task: Any) -> list[str]:
    keys: list[str] = []
    if call_task is None:
        return keys
    for subj in getattr(call_task, "subjects", None) or []:
        for ref in getattr(subj, "reference_models", None) or []:
            if isinstance(ref, str) and len(ref.strip()) >= 4:
                keys.append(ref.strip())
                # 也提取纯型号段（如 "S7-1200"）
                m = re.search(r"[A-Za-z][A-Za-z0-9\-]{3,}", ref)
                if m:
                    keys.append(m.group(0))
        req = getattr(subj, "requirements", None) or {}
        if isinstance(req, dict):
            bm = req.get("benchmark_brand")
            if isinstance(bm, str) and len(bm.strip()) >= 4:
                keys.append(bm.strip())
    return list(dict.fromkeys(keys))


def _extract_leading_opener(text: str) -> str | None:
    clean = (text or "").lstrip(" \t\r\n，,。！？!?~～")
    if not clean:
        return None
    for opener in _LEADING_OPENERS:
        if clean.startswith(opener):
            after = clean[len(opener) :]
            # 仅当语气词后紧跟标点、空白或结束时算句首语气词（避免误伤「行业」「行动」「好不好」）
            if not after or after[0] in "，,。！？!?、 \t":
                return opener
    return None


def compute_dialogue_budget(core: Any) -> DialogueBudget:
    """0ms 扫描 core.turns 历史 agent 轮次，计算提及预算与上一轮句首语气词。"""
    turns = getattr(core, "turns", None) or []
    agent_texts: list[str] = []
    for role, raw in turns:
        if role != "agent":
            continue
        cleaned, _ = strip_turn_read_tag(raw or "")
        cleaned = cleaned.replace("（被打断，后半句对方没听到）", "").strip()
        if cleaned:
            agent_texts.append(cleaned)

    if not agent_texts:
        return DialogueBudget()

    call_task = getattr(core, "call_task", None)
    buyer_short = _short_buyer_name(getattr(call_task, "buyer_identity", "") or "") if call_task else ""
    supplier_name = getattr(getattr(call_task, "supplier", None), "name", "") or ""
    from services.conversation.prompt_builder import _brief_supplier

    supplier_short = _brief_supplier(supplier_name) if supplier_name else ""
    models = _model_keywords(call_task)

    joined = "\n".join(agent_texts)
    mentioned_buyer = bool(buyer_short and len(buyer_short) >= 2 and buyer_short in joined)
    mentioned_supplier = bool(supplier_short and len(supplier_short) >= 2 and supplier_short in joined)
    mentioned_model = any(mk.lower() in joined.lower() for mk in models)
    phrase_counts = {p: joined.count(p) for p in _TRACKED_PHRASES}
    last_opener = _extract_leading_opener(agent_texts[-1])

    return DialogueBudget(
        mentioned_buyer=mentioned_buyer,
        mentioned_supplier=mentioned_supplier,
        mentioned_model=mentioned_model,
        phrase_counts=phrase_counts,
        last_opener=last_opener,
    )


def classify_turn_mode(user_text: str | None) -> TurnModeDecision:
    """将对方本轮发言归类为纯回应（respond_only）、转微信收尾（wechat_handoff）或目标推进（advance_goal）。"""
    clean = (user_text or "").strip()
    if not clean:
        return TurnModeDecision(mode="advance_goal", reason="no_user_text")

    if _HEAR_FAIL_RE.search(clean):
        return TurnModeDecision(mode="respond_only", reason="callee_did_not_hear")

    if _SIGNAL_OR_REPEAT_RE.search(clean):
        return TurnModeDecision(mode="respond_only", reason="signal_or_repeat_complaint")

    if _WECHAT_HANDOFF_RE.search(clean):
        return TurnModeDecision(mode="wechat_handoff", reason="callee_requested_wechat")

    if _ROBOT_CHECK_RE.search(clean):
        return TurnModeDecision(mode="respond_only", reason="robot_identity_check")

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


def respond_only_message(
    reason: str,
    *,
    call_task: Any = None,
    budget_hint: str = "",
) -> str:
    """纯回应模式下的极简提示（替代 Goal 缺项清单注入）。"""
    facts = getattr(call_task, "buyer_facts", None)
    surname = (getattr(facts, "caller_surname", "") or "").strip() if facts is not None else ""
    buyer_short = _short_buyer_name(getattr(call_task, "buyer_identity", "") or "") if call_task else ""

    if reason == "robot_identity_check":
        company = buyer_short or "我们公司"
        body = (
            f"【通话情况】\n"
            f"本轮模式：纯回应 · 对方质疑是不是机器人。"
            f"严禁自称真人或否认！简短坦诚回应「我是{company}的语音选型助手，帮同事先电话初筛下，方便留个微信让我们同事发您需求清单吗？」，不纠缠。"
        )
    elif reason == "identity_or_side_question":
        if buyer_short:
            buyer_label = buyer_short if buyer_short.endswith("的") else f"{buyer_short}的"
            who = f"「{buyer_label}{('，姓' + surname) if surname else ''}」"
        else:
            who = f"「姓{surname}」" if surname else "简短报出我方公司名与姓氏"
        body = (
            f"【通话情况】\n"
            f"本轮模式：纯回应 · 对方在问我方身份。"
            f"第一句≤10字直答{who}，说完立刻停下等对方反应；绝不反问对方是不是贵司，也不要追问业务问题。"
        )
    else:
        reason_zh = {
            "callee_did_not_hear": "对方没听清你刚才的话——用一句话简短清楚重说你上一句的核心意思，绝不要反问对方再说一遍",
            "signal_or_repeat_complaint": "对方反馈信号或觉得重复",
            "short_hello_or_ack": "对方在确认听得到",
            "short_question": "对方正在反问",
        }.get(reason, "对方正在插话互动")
        body = (
            f"【通话情况】\n"
            f"本轮模式：纯回应 · {reason_zh}。"
            "只用一句简短大白话直接回应对方刚说的话，说完就停，不要追问其他业务问题。"
        )
    return f"{body}\n{budget_hint}" if budget_hint else body


def wechat_handoff_message(call_task: Any = None, *, budget_hint: str = "") -> str:
    """转微信收尾模式：不注入任何产品 Goal，禁止继续追问产品问题。"""
    facts = getattr(call_task, "buyer_facts", None)
    surname = (getattr(facts, "caller_surname", "") or "").strip() if facts is not None else ""
    wechat_mode = getattr(facts, "wechat_mode", "ask_callee_for_colleague") if facts is not None else "ask_callee_for_colleague"
    remark = (getattr(facts, "wechat_remark", "") or "").strip() if facts is not None else ""
    eta = (getattr(facts, "followup_eta", "") or "").strip() if facts is not None else "5分钟内"

    if wechat_mode == "caller_same_number":
        action = "确认对方方便后，告知用当前号码加微信，单句礼貌道别并调用 finish_consultation 结束。"
    else:
        surname_part = f"我姓{surname}，" if surname else ""
        remark_part = f"，备注「{remark}」" if remark else ""
        action = (
            f"先确认对方当前手机号是否同微信（或问微信号），并告知「{surname_part}{eta}让我同事用工作微信加您{remark_part}，麻烦通过一下」。"
            "严禁说「用这个号加您」或「资料和报价咱们微信聊」，单句礼貌道别并调用 finish_consultation 结束。"
        )

    body = (
        "【通话情况】\n"
        f"本轮模式：转微信收尾 · 对方已提出加微信。立即停止追问任何产品问题，{action}"
    )
    return f"{body}\n{budget_hint}" if budget_hint else body
