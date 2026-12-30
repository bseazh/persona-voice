"""模拟通话（buyer-talk 2.4–2.7）：供应商客户端、记录器、检查项、评审、写输出。

组成：
- ``RecordingBrain``（2.4）：包在主脑外的一层记录器——每轮先记下
  ``core.turn_situation``（这轮读到的通话情况）与 ``core.turn_guideline``（本轮准则）
  再委托真主脑；不改生产代码。
- ``SupplierClient``：AI 供应商（性格 + 库存底价来自 ``simulated_suppliers.json``），
  复用 ``brain.OpenAICompatibleChatBrain`` 调模型。
- 九个检查项纯函数（2.6，按 plan「检查项怎么判」）+ 评审（plan「评审提示词」原文）。
- ``run_simulated_call``：跑一通并立刻写 ``transcript-<序号>-<性格>-<库存>.md``；
  批级 ``calls.json`` / ``summary.md`` 由批 runner 维护。
- 云蝠基准（5.2 / Task 4-5）：``PhenomenonOpponent`` 现象事件卡动态对手、
  ``run_generic_track_call`` 轨道 B 通用整通执行器（generic 域规则、无采购词无账本）、
  ``CalibratedFluencyJudge`` 校准 5 维流畅自然度评委（只看逐字稿与现象标签）。

依赖约束：不依赖 livekit，不导入任何拨号代码（SPEC N3）。
输出只写模型名，绝不写密钥。
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import inspect
import json
import re
import statistics
import time
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

from services.conversation.brain import OpenAICompatibleChatBrain
from services.conversation.call_loop import (
    END_AGENT_FAREWELL,
    END_MAX_TURNS,
    END_SUPPLIER_HANGUP,
    MAX_TEXT_CALL_TURNS,
    _truncate_interrupted_reply,  # 合成打断的唯一截断函数（call_loop 持有，跨模块复用）
    run_text_call,
)
from services.conversation.context import BrainRequest, TurnParams
from services.conversation.de_robotize import de_robotize_text
from services.conversation.prompt_builder import SPOKEN_STYLE_CORE
from services.conversation.rules import FAREWELL_PHRASES, SkillEngine, TurnPolicyEngine
from services.conversation.scoring import CallScore, QaReport, evaluate_call_qa, score_call
from services.conversation.turn import plan_turn
from services.ledger.goal_manager.ledger import RESOLVED_STATUSES
from services.task.schemas import CallTaskSpec, FieldPriority

PERSONA_LIB_PATH = Path(__file__).resolve().parent / "simulated_suppliers.json"

# 模型显式默认值（P3）：主脑/记账 = 线上 qwen-plus；供应商/评审 = deepseek（与主脑不同模型）。
DEFAULT_BRAIN_MODEL = "qwen-plus"
DEFAULT_LEDGER_MODEL = "qwen-plus"
DEFAULT_SUPPLIER_MODEL = "deepseek-v4.1-flash-1017"
DEFAULT_SUPPLIER_TEMPERATURE = 0.9
DEFAULT_JUDGE_MODEL = "deepseek-v4.1-flash-1017"

# 评审温度 0（解析失败记「评审失败」不计分）。
JUDGE_TEMPERATURE = 0.0

SUPPLIER_MAX_TOKENS = 120
JUDGE_MAX_TOKENS = 400

# 供应商挂断标记（性格库 output_rules 约定）与兜底短语。挂断短语判定只此一份：
# 轨道 A 经 run_simulated_call 注入 run_text_call 的 supplier_hangup 回调使用，
# 轨道 B 在 run_generic_track_call 里直接调用。兜底短语含云蝠轨道 B 转写里的
# 明确挂断标记（挂了挂了/（挂断）/（电话已挂断）/通话结束）；「别挂」「挂念」
# 等单挂字不在表内，绝不误触发。
SUPPLIER_HANGUP_MARKER = "【挂了】"
_SUPPLIER_HANGUP_RE = re.compile(
    r"先挂了|挂了吧|挂断了|挂电话了|不聊了|别打了|不租了"
    r"|挂了挂了|电话已挂|通话结束|[（(]挂断"
)

# ── 检查项词表（plan「检查项怎么判」）─────────────────────────────────────────

PRICE_WORDS = ("价格", "报价", "多少钱", "怎么算", "什么价", "月租", "半年租", "年租", "租金", "优惠", "折")
NOSTOCK_WORDS = ("没货", "没现货", "缺货", "调不到", "暂时没有", "做不了")
RESTOCK_WORDS = ("有货了", "有货", "有现货", "到货", "调到了", "又有了")
OPENER_WORDS = ("好的", "好嘞", "明白", "收到", "清楚了", "太好了")
SUPPLIER_IDENTITY_PROBE_WORDS = ("谁", "哪位", "哪里", "哪家", "你们是", "你是",
                                 "哪儿", "哪啊", "哪人")
# 对方主动要发票抬头时，答抬头里的公司名是「对方问了再答」（R13），不算自报身份。
ASKED_COMPANY_TITLE_WORDS = ("抬头",)
GROUNDING_CATEGORIES: dict[str, tuple[str, ...]] = {
    "数量": ("台",),
    "租期": ("租多久", "租期", "先租", "租半年", "租一年", "租几个月", "长租", "短租", "半年", "一年"),
    "用途": ("干什么用", "做什么用", "用途", "拿来", "用来", "仿真", "训练", "渲染", "设计"),
    "到位时间": ("到位", "什么时候要", "什么时候用", "周内", "天内", "急用", "多久要"),
}
# 「我们要什么」认数字+量词即可（两台/2台/几台）。
_QUANTITY_RE = re.compile(r"(\d+|[一二两三四五六七八九十几]+)\s*台")
# 档案型号词 → 档位（A1 只一款没货时按型号分）。
LOW_MODEL_WORDS = ("4070", "低配")
HIGH_MODEL_WORDS = ("4090", "高配")

# 评审提示词（plan「评审提示词」原文，温度 0，只看逐字稿）。
JUDGE_SYSTEM_PROMPT = (
    "你是电话采购的质检员。下面是一通电话的逐字稿：「采购」是打电话来的，「供应商」是接电话的。\n"
    "只根据逐字稿，各打 0 到 10 分（整数），每项给一句不超过 30 字的理由，并引用逐字稿里的原句。\n"
    "1. like_human 像不像真人在采购：听着像一个真正的采购员在打电话，还是像机器在走流程。\n"
    "2. not_formlike 有没有做答卷的感觉：是不是照着清单一项一项往下问。分数越高，越不像答卷。\n"
    "3. grounded_before_price 问价之前有没有铺垫：第一次问价之前，有没有先把有没有货、我们要什么聊到。\n"
    "4. natural_transition 接话自不自然：对方每说完一句，接得顺不顺，是不是每一句都先「好的」「明白」再机械往下问。\n"
    "这通电话没涉及到的项打 null（比如全程没问价，第 3 项打 null）。\n"
    "只输出 JSON，不要别的文字：\n"
    '{"like_human": 0-10, "not_formlike": 0-10, "grounded_before_price": 0-10 或 null,\n'
    ' "natural_transition": 0-10, "reasons": {"like_human": "…"}, "quotes": {"like_human": "…"}}'
)

JUDGE_DIMENSIONS = ("like_human", "not_formlike", "grounded_before_price", "natural_transition")


# ── 性格库（2.1）─────────────────────────────────────────────────────────────

def load_persona_library(path: Path | None = None) -> dict:
    raw = json.loads((path or PERSONA_LIB_PATH).read_text(encoding="utf-8"))
    return raw


def get_persona(lib: dict, persona_id: str) -> dict:
    for persona in lib["personas"]:
        if persona["id"] == persona_id:
            return persona
    raise KeyError(f"unknown persona: {persona_id}")


def get_stock(lib: dict, stock_id: str) -> dict:
    if stock_id not in lib["stocks"]:
        raise KeyError(f"unknown stock: {stock_id}")
    return lib["stocks"][stock_id]


def build_supplier_system(persona: dict, stock: dict, lib: dict) -> str:
    low, high = stock["low_spec"], stock["high_spec"]
    facts = (
        f"- 低配版（4070）：{low['stock_note']}；月租 {low['monthly_rent']}；"
        f"半年租 {low['half_year_rent']}；年租 {low['annual_rent']}。\n"
        f"- 高配版（4090）：{high['stock_note']}；月租 {high['monthly_rent']}；"
        f"半年租 {high['half_year_rent']}；年租 {high['annual_rent']}。\n"
        f"- 交期：{stock['delivery_days']}；押金：{stock['deposit']}；发票：{stock['invoice']}。\n"
        f"- 加微信：{'可以。' + stock['wechat_note'] if stock['wechat_ok'] else '不方便，委婉拒绝。'}"
    )
    return (
        f"你在扮演一通真实电话里的供应商侧真人，与一个 AI 采购助理通话。人设：{persona['style']}\n"
        f"人设特有条件：{persona['conditions']}\n"
        "隐藏事实（只有你知道，对方问到才逐步说，不要一次倒完）：\n"
        f"{facts}\n"
        f"{lib.get('output_rules', '')}\n"
        f"{lib.get('turn_rules', '')}"
    )


def is_supplier_hangup(text: str) -> bool:
    """供应商「挂了」类意图：约定标记优先，兜底短语补充。"""
    clean = (text or "").strip()
    if not clean:
        return False
    return SUPPLIER_HANGUP_MARKER in clean or bool(_SUPPLIER_HANGUP_RE.search(clean))


# 结论性挂断标记（叙事完成式）：``_SUPPLIER_HANGUP_RE`` 里不含威胁语境的那一半。
# 云蝠 Wave 1 评测（dev 集 asset_ebccb1b73b15-MTB2，8.2 → 3.0）实测：对手的
# 施压式威胁（「你要是没什么正事，那我就先挂了啊，我这儿还忙着呢」「不聊了」
# 「别打了」「我们不租了」）命中 ``is_supplier_hangup`` 后被基准当真挂断、通话
# 当场掐线，AI 只剩「（没说话）」没机会接话——而这类威胁在干净基线里恰是 AI
# 表现 recovery_under_friction 的得分点。Wave 2 起轨道 B 的对手侧提前收尾
# 只认叙事完成式短语；共享的 ``is_supplier_hangup`` 本体（线上轨道 A 经
# ``run_text_call`` 的 supplier_hangup 回调同用）一个字不动——语义收窄只发生
# 在 benchmark 的调用点，见 ``run_generic_track_call``。
_CONCLUSIVE_HANGUP_RE = re.compile(r"挂了挂了|电话已挂|通话结束|[（(]挂断")


def _is_conclusive_hangup(text: str) -> bool:
    """结论性挂断标记：叙事完成式（挂了挂了/电话已挂/通话结束/（挂断））。

    与 ``is_supplier_hangup`` 的差异：后者还含「先挂了/挂了吧/挂断了/挂电话了/
    不聊了/别打了/不租了」等威胁式与条件式短语——那是线上语义，原样保留；
    本函数只供基准轨道 B 的对手侧提前收尾判定，威胁式台词不再触发收尾，
    照常入逐字稿交由主脑接话（recovery 考点）。
    """
    clean = (text or "").strip()
    if not clean:
        return False
    return bool(_CONCLUSIVE_HANGUP_RE.search(clean))


# ── 供应商客户端（复用 brain 客户端）─────────────────────────────────────────

class SupplierClient:
    """AI 供应商：性格 + 底价人设，每轮只调一次模型（整批串行）。"""

    def __init__(
        self,
        persona: dict,
        stock: dict,
        lib: dict,
        *,
        model: str = DEFAULT_SUPPLIER_MODEL,
        temperature: float = DEFAULT_SUPPLIER_TEMPERATURE,
        base_url: str | None = None,
        api_key: str | None = None,
    ) -> None:
        self.persona = persona
        self.stock = stock
        self.model = model
        self.temperature = temperature
        self.system = build_supplier_system(persona, stock, lib)
        self.brain = OpenAICompatibleChatBrain(
            model=model, base_url=base_url, api_key=api_key, timeout_seconds=30.0
        )
        self.history: list[dict[str, str]] = []

    async def next_line(self, agent_text: str, step: int) -> str:
        user = f"（采购方说）：{(agent_text or '').strip() or '（对方没接话）'}"
        messages = [{"role": "system", "content": self.system}, *self.history[-14:],
                    {"role": "user", "content": user}]
        request = BrainRequest(
            messages=messages,
            params=TurnParams(
                temperature=self.temperature, max_tokens=SUPPLIER_MAX_TOKENS,
                history_turns=0, presence_penalty=0.0,
            ),
        )
        raw = await self.brain.generate(request)
        line = (raw or "").strip().strip('"“”').split("\n")[0][:120]
        self.history.append({"role": "user", "content": user})
        self.history.append({"role": "assistant", "content": line})
        return line


def load_script_config(path: str | Path) -> dict[str, Any]:
    """读一份对方台词本配置：JSON 数组，或 ``{"lines": [...], "opening_asr": "..."}``。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        raw_lines = data.get("lines") or []
        raw_opening = data.get("opening_asr")
        opening_asr = str(raw_opening).strip() if raw_opening is not None else None
        if not opening_asr:
            opening_asr = None
    else:
        raw_lines = data or []
        opening_asr = None
    lines = [str(line).strip() for line in raw_lines if str(line).strip()]
    return {"lines": lines, "opening_asr": opening_asr}


def load_script(path: str | Path) -> list[str]:
    """读一份对方台词本：JSON 数组，或 ``{"lines": [...]}``。空行忽略。"""
    return load_script_config(path)["lines"]


class ScriptedSupplier:
    """按固定台词本演对方：复现某一通真机电话里对方说过的每一句。

    前 N 句照本念（N = 台词数），念完交给 ``fallback``（一般是同性格的 AI 供应商）
    继续往下聊，看主脑被这一串话打断之后能不能自己回到正题；没给 fallback 就挂断。
    """

    def __init__(
        self,
        lines: list[str],
        *,
        fallback=None,
        opening_asr: str | None = None,
    ) -> None:
        self.lines = [str(line).strip() for line in lines if str(line).strip()]
        self.fallback = fallback
        self.opening_asr = (opening_asr or "").strip() or None
        self.model = "script" + (f"+{getattr(fallback, 'model', 'ai')}" if fallback is not None else "")

    async def next_line(self, agent_text: str, step: int) -> str | None:
        if step <= len(self.lines):
            return self.lines[step - 1]
        if self.fallback is None:
            return None
        return await self.fallback.next_line(agent_text, step - len(self.lines))


# ── 现象事件卡驱动的动态 AI 对手（云蝠基准 5.2）─────────────────────────────

# 对手每轮输出 JSON 的约定（打断类事件由 call_loop 的合成打断钩子消费）。
PHENOMENON_OUTPUT_RULES = (
    "每轮回应要求：\n"
    "- 顺着对方刚说的话自然回应，绝不硬背例句；\n"
    "- 跟踪上面还没演到的现象事件，在自然的时机把下一个演出来，一次只演一个；\n"
    "- 只输出 JSON，不要别的文字：\n"
    '  {"text": "你这轮说出的话", "interrupt_prev_turn": false, "triggered_event": null}\n'
    "- 触发打断抢话类事件时输出：\n"
    '  {"text": "你抢话喊出的那句话", "interrupt_prev_turn": true, "triggered_event": "该事件的tag"}\n'
    "- 本轮演出了某个现象事件时把 triggered_event 填成它的 tag，没演到就填 null。"
)


def _normalize_phenomenon_event(raw: Any) -> dict[str, str]:
    """事件卡归一：兼容 Task 3 契约的 ``tag`` 与设计规格的 ``phenomenon_tag`` 两种 key。"""
    if not isinstance(raw, dict):
        raise ValueError(f"phenomenon event must be a dict, got {type(raw).__name__}")
    tag = str(raw.get("tag") or raw.get("phenomenon_tag") or "").strip()
    if not tag:
        raise ValueError("phenomenon event needs a non-empty tag/phenomenon_tag")
    return {
        "tag": tag,
        "trigger_hint": str(raw.get("trigger_hint") or "").strip(),
        "example_tone": str(raw.get("example_tone") or "").strip(),
    }


def _persona_text(persona: dict | None) -> str:
    """persona dict 的提示词渲染（性格与背景事实；读不了就退化为 str）。"""
    if not persona:
        return "（无特殊人设，普通接电话的人）"
    try:
        return json.dumps(persona, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(persona)


def build_phenomenon_system(persona: dict | None, events: list[dict[str, str]] | None) -> str:
    """PhenomenonOpponent 的 system prompt：人设 + 现象事件卡 + 输出 JSON 约定。"""
    lines = [
        "你在扮演一通真实电话里接电话的一方，与一个 AI 打来的电话对话。",
        "人设与背景事实（只有你知道，对方问到才逐步说，不要一次倒完）：",
        _persona_text(persona),
    ]
    if events:
        lines.append("本通电话要在自然时机依次演出的现象事件（顺着对方刚说的话自然接，绝不硬背例句）：")
        for event in events:
            lines.append(
                f"- [{event['tag']}] 触发时机：{event['trigger_hint'] or '伺机而动'}；"
                f"语气参考（不要照念）：{event['example_tone'] or '无'}"
            )
    lines.append(PHENOMENON_OUTPUT_RULES)
    return "\n".join(lines)


class PhenomenonOpponent:
    """现象事件卡驱动的动态 AI 对手（云蝠基准 Task 4）。

    与 ``SupplierClient`` 同构：内部持一个 ``OpenAICompatibleChatBrain``（测试可
    替换 ``opponent.brain`` 为任意实现 ``generate(request)`` 的替身）。每轮把
    主脑上一句 ``agent_text`` 送进对话历史交给 LLM 动态回应（顺着对方刚说的话
    自然接，不硬背例句），并跟踪尚未触发的现象事件伺机演出：

    - 模型按约定回 JSON 时：取 ``text`` 当台词；``interrupt_prev_turn`` 为真时
      返回 ``{"text", "interrupt_prev_turn": True}``（call_loop 合成打断钩子消费，
      截断上一轮 agent 回复并递增 ``interruption_streak``）；``triggered_event``
      是事件卡里的 tag 时移入 ``triggered_events`` 归因；
    - 模型没按 JSON 输出（解析不出 dict 或无有效 text）时优雅降级：整段当普通
      对手台词，不崩、不误记触发。

    运行结束读 ``triggered_events``（已触发 tag，按触发顺序）即可归因。
    """

    def __init__(
        self,
        *,
        persona: dict | None = None,
        events: list[dict] | None = None,
        opening_line: str | None = None,
        model: str = DEFAULT_SUPPLIER_MODEL,
        temperature: float = DEFAULT_SUPPLIER_TEMPERATURE,
        max_tokens: int = 200,
        base_url: str | None = None,
        api_key: str | None = None,
    ) -> None:
        self.persona = persona or {}
        self.events = [_normalize_phenomenon_event(e) for e in (events or [])]
        self.pending_events: list[dict[str, str]] = list(self.events)
        self.triggered_events: list[str] = []
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        given = str(opening_line or "").strip()
        self.opening_line = given or self._opening_from_persona()
        self.system = build_phenomenon_system(self.persona, self.events)
        self.brain = OpenAICompatibleChatBrain(
            model=model, base_url=base_url, api_key=api_key, timeout_seconds=30.0
        )
        self.history: list[dict[str, str]] = []

    def _opening_from_persona(self) -> str:
        """无 opening_line 时从 persona 推导开场定调 1 句。"""
        for key in ("opening_line", "opening"):
            text = str(self.persona.get(key) or "").strip()
            if text:
                return text
        identity = str(self.persona.get("identity") or "").strip()
        if identity:
            return f"喂，你好，我是{identity}，您哪位？"
        return "喂，你好，哪位？"

    def _render_pending_events(self) -> str:
        """还没触发的现象事件（每轮随 user 消息带给模型，供其跟踪时机）。"""
        if not self.pending_events:
            return "（现象事件已全部演完，正常聊就好。）"
        lines = ["还没演到的现象事件（在自然时机把下一个演出来）："]
        for event in self.pending_events:
            lines.append(
                f"- [{event['tag']}] {event['trigger_hint'] or '伺机而动'}"
                f"（语气参考：{event['example_tone'] or '无'}）"
            )
        return "\n".join(lines)

    def _mark_triggered(self, tag: str) -> None:
        """记录已触发事件：只认事件卡里的 tag（卡外 tag 忽略，不误记）。"""
        for index, event in enumerate(self.pending_events):
            if event["tag"] == tag:
                self.triggered_events.append(tag)
                self.pending_events.pop(index)
                return

    async def next_line(self, agent_text: str, step: int) -> str | dict[str, Any]:
        user = f"（对方刚说）：{(agent_text or '').strip() or '（对方没接话）'}"
        if step <= 1 and not self.history:
            # 第一轮用开场定调 1 句（无则 persona 推导），不调模型。
            self.history.append({"role": "user", "content": user})
            self.history.append({"role": "assistant", "content": self.opening_line})
            return self.opening_line
        user = f"{user}\n{self._render_pending_events()}"
        messages = [{"role": "system", "content": self.system}, *self.history[-14:],
                    {"role": "user", "content": user}]
        request = BrainRequest(
            messages=messages,
            params=TurnParams(
                temperature=self.temperature, max_tokens=self.max_tokens,
                history_turns=0, presence_penalty=0.0,
            ),
        )
        raw = await self.brain.generate(request)
        line: str | None = None
        interrupt = False
        tag: str | None = None
        parsed = _parse_json_object(raw)
        if parsed is not None:
            text = parsed.get("text")
            if isinstance(text, str) and text.strip():
                line = text.strip()
                interrupt = bool(parsed.get("interrupt_prev_turn"))
                candidate = str(parsed.get("triggered_event") or "").strip()
                tag = candidate or None
        if line is None:
            # 优雅降级：模型没按 JSON 输出 → 整段当普通对手台词，不误记触发。
            line = (raw or "").strip()
        if tag:
            self._mark_triggered(tag)
        self.history.append({"role": "user", "content": user})
        self.history.append({"role": "assistant", "content": line})
        if interrupt:
            payload: dict[str, Any] = {"text": line, "interrupt_prev_turn": True}
            if tag:
                payload["triggered_event"] = tag
            return payload
        return line


# ── 云蝠基准 Task 5：轨道 B 通用整通执行器与校准 5 维流畅自然度评委 ──────────

# 轨道 B 的策略性挂断结束原因：generic 轨没有 GoalLedger，不能谎报 call_loop 的
# ledger_must_end；其余结束原因沿用 call_loop 同一套机器可读值（supplier_hangup /
# agent_farewell / max_turns）。
END_POLICY_HANGUP = "policy_hangup"

# 轨道 B 系统侧主脑每轮参数（口径与现网 TurnParams 默认一致：口语短句、一轮一两句）。
GENERIC_TURN_TEMPERATURE = 0.7
GENERIC_BRAIN_MAX_TOKENS = 100
# 主脑可见的对话历史上限（与 SupplierClient / PhenomenonOpponent 同一口径）。
GENERIC_HISTORY_MESSAGES = 14


def build_generic_role_system(role: dict[str, Any]) -> str:
    """轨道 B 系统侧人设：``generic_role`` 五字段 + ``SPOKEN_STYLE_CORE``。

    只拼通用对话人设与口语风格（口语准则归属仍在 prompt_builder 的
    SPOKEN_STYLE_CORE），绝不注入采购业务词与 GoalLedger 记账脑。
    """
    identity = str(role.get("identity") or "").strip()
    objective = str(role.get("objective") or "").strip()
    facts = [str(f).strip() for f in (role.get("facts") or []) if str(f or "").strip()]
    boundaries = [str(b).strip() for b in (role.get("boundaries") or []) if str(b or "").strip()]
    lines = [
        "你在扮演一通真实电话里与对面真人对话的一方。",
        f"你的身份：{identity}。",
        f"这通电话的沟通目的：{objective}。",
    ]
    if facts:
        lines.append("已知事实（只有你知道，对方问到才逐步说，不要一次倒完）：")
        lines.extend(f"- {fact}" for fact in facts)
    if boundaries:
        lines.append("边界（任何时候不许越过）：")
        lines.extend(f"- {boundary}" for boundary in boundaries)
    lines.append(SPOKEN_STYLE_CORE)
    return "\n".join(lines)


async def run_generic_track_call(
    case: dict[str, Any],
    *,
    brain,
    opponent,
    max_turns: int = MAX_TEXT_CALL_TURNS,
) -> dict[str, Any]:
    """跑一通轨道 B（通用领域）整通对话，返回与轨道 A 同结构的逐字稿与硬指标。

    ``case`` 是 cases_multiturn.json 里 track=="B" 的一条：系统侧人设用
    ``case["generic_role"]``（identity/objective/facts/boundaries/opening_template）
    + SPOKEN_STYLE_CORE 拼装（``build_generic_role_system``），绝不注入采购业务词
    与 GoalLedger 记账脑。每轮：对手一句（``PhenomenonOpponent``；返回
    ``{"text", "interrupt_prev_turn": True}`` 时走 call_loop 的合成打断钩子——
    截上一轮 agent 逐字稿并递增连续打断计数）→ ``TurnPolicyEngine(domain="generic")``
    决策（连喂第 3 次按通用礼貌收尾挂断、跳过租赁软拒绝词表）→ llm 轮
    ``brain.generate`` + ``de_robotize_text(domain="generic")`` 清洗入逐字稿。
    ``brain`` 满足 ``generate(BrainRequest)`` 协议（与 OpenAICompatibleChatBrain
    同构，测试可换替身）；``opponent`` 满足 ``next_line(agent_text, step)`` 协议
    （None = 对手挂断）。返回里 ``triggered_events`` 读自对手的触发归因，
    ``interruption_streak`` 是整通峰值连续打断计数（终态会被后续正常轮清零，
    与现网引擎口径一致，峰值才可作硬指标归因）。

    回合逻辑只写一份的落法：本函数只做排序（同 call_loop 自己的职责），策略决策、
    打断截断、告别收尾分别复用 ``turn.plan_turn``、
    ``call_loop._truncate_interrupted_reply``、规则引擎 ``ai_farewell_close`` 这三份
    单一实现，不另写第二套判定。挂断收尾分两侧：对手侧 Wave 2 起只认**结论性**
    挂断标记（``_is_conclusive_hangup``，叙事完成式短语）→ supplier_hangup 口径
    收尾——威胁式/条件式台词（「先挂了啊」「别打了」「不租了」等）不收尾、照常
    入逐字稿由主脑接话（dev 集 asset_ebccb1b73b15-MTB2 实测误掐线回撤，基线
    8.2 → Wave 1 3.0）；主脑侧仍复用本模块 ``is_supplier_hangup``（轨道 A 经
    ``run_text_call`` 的 supplier_hangup 回调使用的同一份现网实现）→ agent_farewell
    口径收尾。不直接复用 ``run_text_call`` 的原因：其统一回合
    函数 ``advance_turn`` 绑定采购域默认（GoalLedger 记账脑、procurement 规则表、
    goal_manager 可结束判定），轨道 B 无账本且明确要求 generic 域。
    """
    role = case.get("generic_role")
    if not isinstance(role, dict):
        raise ValueError("track B case needs a non-empty generic_role")
    system = build_generic_role_system(role)
    opening = (
        str(role.get("opening_template") or "").strip()
        or str(case.get("opening_line") or "").strip()
    )
    if not opening:
        raise ValueError("track B case needs opening_template or opening_line")

    started = time.monotonic()
    # 策略状态机整通一份（连喂/打断连击跨轮续航）；系统侧先开口 → 开场视为已送达。
    policy = TurnPolicyEngine(domain="generic")
    policy.mark_opening_delivered()

    records: list[dict[str, Any]] = []
    hello_streak = 0
    interruption_streak = 0
    peak_interruption_streak = 0
    interrupt_steps: list[int] = []
    last_agent_text = opening
    end_reason: str | None = None
    hangup_reason: str | None = None

    for step in range(1, max_turns + 1):
        opponent_reply = await opponent.next_line(last_agent_text, step)
        if opponent_reply is None:
            end_reason = END_SUPPLIER_HANGUP
            break
        opponent_text = opponent_reply
        interrupted_prev = False
        if isinstance(opponent_reply, dict):
            # 合成打断协议（与 call_loop 同一份约定）：对手抢话 → 截上一轮
            # agent 逐字稿（唯一截断函数）并递增连续打断计数，抢话文本照常进本轮。
            opponent_text = str(opponent_reply.get("text") or "")
            if opponent_reply.get("interrupt_prev_turn"):
                interrupted_prev = True
                truncated = None
                for prev in reversed(records):
                    if prev.get("agent_reply"):
                        prev["agent_reply"] = _truncate_interrupted_reply(prev["agent_reply"])
                        truncated = prev["agent_reply"]
                        break
                if truncated is None:
                    opening = _truncate_interrupted_reply(opening)
                    truncated = opening
                last_agent_text = truncated
                interruption_streak += 1
                interrupt_steps.append(step)

        # 对手说出**结论性**挂断标记（叙事完成式：挂了挂了/电话已挂/通话结束/
        # （挂断））→ 立即按 supplier_hangup 口径收尾：台词照常入逐字稿、不再
        # 叫主脑与对手。云蝠干净基线 MTB2 曾双方互念挂断语句空转到 max_turns。
        # Wave 2 收窄：不用 is_supplier_hangup（威胁式「先挂了啊/别打了/不租了」
        # 等施压台词在线上是挂断语义，在基准里是 AI 接话 recovery 的得分点，
        # 见 _is_conclusive_hangup 注释；共享函数本体不动，收窄只在 benchmark
        # 调用点）。主脑侧告别/挂断判定仍用 is_supplier_hangup，不变。
        if _is_conclusive_hangup(opponent_text):
            records.append(
                {
                    "step": step,
                    "supplier_text": opponent_text,
                    "agent_reply": "",
                    "skipped": False,
                    "hangup_reason": None,
                }
            )
            end_reason = END_SUPPLIER_HANGUP
            break

        # 回合决策（统一决策函数 plan_turn 一份）；连击口径与 advance_turn 同款推导：
        # 上一轮 agent 话带「（被打断」标记才续打断连击。
        policy.hello_streak = hello_streak
        last_agent_reply = next(
            (r["agent_reply"] for r in reversed(records) if r.get("agent_reply")), ""
        )
        if "（被打断" in last_agent_reply:
            policy.interruption_streak = interruption_streak + 1
        else:
            policy.interruption_streak = 0
        plan = plan_turn(policy, opponent_text)
        hello_streak = plan.decision.hello_streak
        interruption_streak = policy.interruption_streak
        # 硬指标记峰值：终态会在后续正常轮被引擎清零（与现网同口径），峰值才可归因。
        peak_interruption_streak = max(peak_interruption_streak, interruption_streak)

        record: dict[str, Any] = {
            "step": step,
            "supplier_text": opponent_text,
            "agent_reply": "",
            "skipped": False,
            "hangup_reason": None,
        }
        if interrupted_prev:
            record["interrupt_prev_turn"] = True

        if plan.action == "skip":
            record["skipped"] = True
            records.append(record)
            last_agent_text = ""
        elif plan.action == "hangup":
            hangup_reason = (
                plan.decision.disposition or plan.decision.matched_skill_id or "policy_hangup"
            )
            record["hangup_reason"] = hangup_reason
            records.append(record)
            end_reason = END_POLICY_HANGUP
            break
        elif plan.action == "canned":
            canned = plan.decision.canned_reply or ""
            record["agent_reply"] = canned
            if plan.decision.should_hangup:
                hangup_reason = (
                    plan.decision.disposition
                    or plan.decision.matched_skill_id
                    or "policy_hangup"
                )
                record["hangup_reason"] = hangup_reason
            records.append(record)
            last_agent_text = canned
            if plan.decision.should_hangup:
                end_reason = END_POLICY_HANGUP
                break
        else:  # llm：主脑历史直接由逐字稿派生（截断重写自动可见，与真机同一事实源）
            history: list[dict[str, str]] = []
            for prev in records:
                if prev.get("supplier_text"):
                    history.append(
                        {"role": "user", "content": f"（对方说）：{prev['supplier_text']}"}
                    )
                if prev.get("agent_reply"):
                    history.append({"role": "assistant", "content": prev["agent_reply"]})
            user = f"（对方说）：{(opponent_text or '').strip() or '（对方没接话）'}"
            request = BrainRequest(
                messages=[
                    {"role": "system", "content": system},
                    *history[-GENERIC_HISTORY_MESSAGES:],
                    {"role": "user", "content": user},
                ],
                params=TurnParams(
                    temperature=GENERIC_TURN_TEMPERATURE,
                    max_tokens=GENERIC_BRAIN_MAX_TOKENS,
                    history_turns=0,
                    presence_penalty=0.0,
                ),
            )
            raw = await brain.generate(request)
            cleaned, hits = de_robotize_text(raw or "", domain="generic")
            reply = cleaned.strip()
            record["agent_reply"] = reply
            if hits:
                record["robotic_hits"] = hits
            records.append(record)
            last_agent_text = reply

        # 告别收尾兜底（规则引擎 ai_farewell_close 一份：≥2 轮且说出告别词 → 挂断）。
        if record["agent_reply"]:
            farewell = policy.evaluate_ai_output(record["agent_reply"], turn_count=step)
            if farewell.should_hangup:
                hangup_reason = farewell.disposition or "ai_farewell"
                record["hangup_reason"] = hangup_reason
                end_reason = END_AGENT_FAREWELL
                break
            if is_supplier_hangup(record["agent_reply"]):
                # 主脑自己说出明确挂断语句（「先挂了/挂了挂了/通话结束/（挂断）」等）：
                # 现有告别词表（FAREWELL_PHRASES）不含这类硬挂断标记，复用同一份
                # 挂断短语判定收尾，口径沿用 agent_farewell，不再等对手回应空转。
                hangup_reason = "ai_farewell"
                record["hangup_reason"] = hangup_reason
                end_reason = END_AGENT_FAREWELL
                break

    return {
        "case_id": case.get("case_id"),
        "asset_id": case.get("asset_id"),
        "split": case.get("split"),
        "track": "B",
        "opening": opening,
        "end_reason": end_reason or END_MAX_TURNS,
        "hangup_reason": hangup_reason,
        "turns": records,
        "turn_count": len(records),
        "hello_streak": hello_streak,
        "interruption_streak": peak_interruption_streak,
        "interrupt_count": len(interrupt_steps),
        "interrupt_steps": interrupt_steps,
        "triggered_events": list(getattr(opponent, "triggered_events", []) or []),
        "duration_seconds": round(time.monotonic() - started, 1),
    }


# 5 维流畅自然度评委（云蝠基准 Task 5）：只看逐字稿与现象标签，接口上就不留
# 原云蝠转写的参数（防泄漏 holdout 台词）；温度 0 语义在 prompt 里注明。
FLUENCY_JUDGE_DIMENSIONS = (
    "like_human",
    "natural_transition",
    "not_formlike",
    "recovery_under_friction",
    "spoken_rhythm",
)

FLUENCY_JUDGE_MAX_TOKENS = 600

FLUENCY_JUDGE_SYSTEM_PROMPT = (
    "你是电话对话的自然度评委，给一通电话逐字稿里系统侧说话人（标「AI」的发言）的表现打分。"
    "「对方」是与 AI 对话的真人对手。\n"
    "只根据逐字稿和本通电话的现象标签打分，没有任何录音或原始转写可参考。\n"
    "温度 0 语义：只依据逐字稿文本证据给分，同一份逐字稿重复评分结果一致，不臆测、不脑补。\n"
    "五个维度都必须打分，各打 0 到 10 分（整数），每维给一句不超过 30 字的理由（reasons），"
    "并引用逐字稿里的原句（quotes）：\n"
    "1. like_human 像不像真人打电话：听着像一个真人在打电话，还是没有播音腔、客服腔、机器味。\n"
    "2. natural_transition 接话顺不顺畅：顺着对方刚说的话自然接，不机械复述对方的话，"
    "不每句都硬塞「好的/明白」再往下问。\n"
    "3. not_formlike 有没有念问卷/走流程的感觉：不是照着清单一项项往下问，分数越高越不像走流程。\n"
    "4. recovery_under_friction 遇摩擦的应变：被打断、没听清、被质疑、被敷衍、被连环追问时"
    "能不能自然接住并推进对话；对方全程很配合时按最接近摩擦的那一轮的平稳程度给分。\n"
    "5. spoken_rhythm 长度与断句的口语感：句子长短有变化、断句像说话，不是均一的书面长句。\n"
    "只输出 JSON，不要别的文字：\n"
    '{"like_human": 0-10, "natural_transition": 0-10, "not_formlike": 0-10,\n'
    ' "recovery_under_friction": 0-10, "spoken_rhythm": 0-10,\n'
    ' "reasons": {"like_human": "…"}, "quotes": {"like_human": "…"}}'
)

ANCHOR_KIND_LABELS = {
    "natural": "高分锚点（自然，应该得高分）",
    "robotic": "低分锚点（机器味/翻车，应该得低分）",
}


def build_fluency_anchor_block(anchors: list[dict[str, Any]] | None) -> str | None:
    """校准锚点 → prompt 标尺段（无可用锚点返回 None，评委照样工作）。"""
    lines: list[str] = []
    for anchor in anchors or []:
        turns = [str(t).strip() for t in (anchor.get("turns") or []) if str(t or "").strip()]
        if not turns:
            continue
        kind = str(anchor.get("kind") or "").strip()
        note = str(anchor.get("note") or "").strip()
        label = ANCHOR_KIND_LABELS.get(kind, f"锚点（{kind or '未标注'}）")
        line = f"- {label}：{' / '.join(turns)}"
        if note:
            line += f"（为什么：{note}）"
        lines.append(line)
    if not lines:
        return None
    return "校准锚点（人工从真实通话里挑出的片段，打分时以此为标尺）：\n" + "\n".join(lines)


class CalibratedFluencyJudge:
    """校准 5 维流畅自然度评委（云蝠基准 Task 5）。

    与 ``JudgeClient`` 同构：内部持一个 ``OpenAICompatibleChatBrain``（测试可替换
    ``judge.brain`` 为任意实现 ``generate(request)`` 的替身）。打分输入只有对话
    逐字稿 + 现象标签（``judge_transcript`` 接口上就不留原云蝠转写的参数）；
    传入 ``anchors``（judge_anchors.json 同构：kind/turns/note）时把「高分自然 vs
    机器味」锚点注入 system prompt 作校准标尺，无锚点也能工作。
    5 维各 0-10 分：``FLUENCY_JUDGE_DIMENSIONS``。LLM 返回非法 JSON 或 5 维不全
    → 返回 ``None`` 不抛异常（按「评审失败」不计分，温度 0 语义见 system prompt）。
    """

    def __init__(
        self,
        model: str = DEFAULT_JUDGE_MODEL,
        anchors: list[dict[str, Any]] | None = None,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
    ) -> None:
        self.model = model
        self.anchors = list(anchors or [])
        self.anchor_block = build_fluency_anchor_block(self.anchors)
        self.brain = OpenAICompatibleChatBrain(
            model=model, base_url=base_url, api_key=api_key, timeout_seconds=30.0
        )

    def _system_prompt(self) -> str:
        if self.anchor_block:
            return f"{FLUENCY_JUDGE_SYSTEM_PROMPT}\n{self.anchor_block}\n"
        return FLUENCY_JUDGE_SYSTEM_PROMPT

    async def _ask(self, system: str, user: str) -> dict | None:
        request = BrainRequest(
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
            params=TurnParams(
                temperature=JUDGE_TEMPERATURE, max_tokens=FLUENCY_JUDGE_MAX_TOKENS,
                history_turns=0, presence_penalty=0.0,
            ),
        )
        raw = await self.brain.generate(request)
        return _parse_json_object(raw)

    async def judge_transcript(
        self, transcript_text: str, phenomenon_tags: list[str] | None = None
    ) -> dict | None:
        """对一份对话逐字稿打 5 维分；解析失败或 5 维不全返回 ``None`` 不抛异常。"""
        tags = [str(t).strip() for t in (phenomenon_tags or []) if str(t or "").strip()]
        user = f"逐字稿：\n{(transcript_text or '').strip()}\n"
        if tags:
            user += f"本通电话的现象标签：{'、'.join(tags)}\n"
        user += "只输出 JSON。"
        result = await self._ask(self._system_prompt(), user)
        if result is None:
            return None
        for dim in FLUENCY_JUDGE_DIMENSIONS:
            value = result.get(dim)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
        return result


# ── 记录器（2.4）：包在主脑外，不改生产代码 ─────────────────────────────────

class RecordingBrain:
    """先记下「这轮读到的通话情况」「本轮准则」，再委托真主脑。"""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.last_capture: dict[str, str | None] | None = None

    async def reply(self, core, directive, snapshot) -> tuple[str, Any]:
        self.last_capture = {
            "situation": getattr(core, "turn_situation", None),
            "guideline": getattr(core, "turn_guideline", None),
        }
        return await self.inner.reply(core, directive, snapshot)

    def take_capture(self) -> dict[str, str | None] | None:
        capture, self.last_capture = self.last_capture, None
        return capture

    def __getattr__(self, name):  # usage/latency 等台账透传真主脑
        return getattr(self.inner, name)


# ── 评审（2.6）：温度 0，解析失败记「评审失败」不计分 ────────────────────────

class JudgeClient:
    def __init__(self, *, model: str = DEFAULT_JUDGE_MODEL, base_url: str | None = None,
                 api_key: str | None = None) -> None:
        self.model = model
        self.brain = OpenAICompatibleChatBrain(
            model=model, base_url=base_url, api_key=api_key, timeout_seconds=30.0
        )

    async def _ask(self, system: str, user: str) -> dict | None:
        request = BrainRequest(
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
            params=TurnParams(
                temperature=JUDGE_TEMPERATURE, max_tokens=JUDGE_MAX_TOKENS,
                history_turns=0, presence_penalty=0.0,
            ),
        )
        raw = await self.brain.generate(request)
        return _parse_json_object(raw)

    async def judge_transcript(self, transcript_text: str) -> dict | None:
        return await self._ask(
            JUDGE_SYSTEM_PROMPT,
            f"逐字稿：\n{transcript_text}\n\n只输出 JSON。",
        )

    async def review_price_ask(self, line: str, context: str) -> bool | None:
        """A1 复核：这是在问价吗？True/False；解析失败返回 None（按规则算）。"""
        result = await self._ask(
            "你是电话采购的质检员。只判断一个问题，只输出 JSON。",
            f"供应商刚说了没货：{context}\n"
            f"采购接着说了这句：{line}\n"
            "这句是在问价吗（问价格、租金、费用）？\n"
            '只输出 JSON：{"is_price_ask": true 或 false}',
        )
        if result is None or "is_price_ask" not in result:
            return None
        return bool(result["is_price_ask"])


def _parse_json_object(raw: str) -> dict | None:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            parsed = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None
    return parsed if isinstance(parsed, dict) else None


# ── 数字溯源（A4）：中文数字换阿拉伯数字再比 ─────────────────────────────────

_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}
_CN_SPAN_RE = re.compile(r"[零一二两三四五六七八九十百千万]+")


def chinese_to_number(span: str) -> int | None:
    """中文数字片段 → 整数；含口语 shorthand（一千二→1200、一千三五→1350、八百五→850、两千三→2300）。"""
    tokens = list(span)
    if not tokens:
        return None
    total, section, digit = 0, 0, 0
    for idx, ch in enumerate(tokens):
        if ch in _CN_DIGITS:
            digit = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            unit = _CN_UNITS[ch]
            if digit == 0:
                digit = 1
            section += digit * unit
            digit = 0
            # 口语 shorthand：单位后跟 1–2 个纯数字位且到结尾（位权拼接：
            # 一千二=1200、一千三五=1000+35×10=1350、八百五=850）。
            rest = tokens[idx + 1:]
            if rest and len(rest) <= 2 and all(t in _CN_DIGITS for t in rest):
                tail = 0
                for t in rest:
                    tail = tail * 10 + _CN_DIGITS[t]
                section += tail * (unit // (10 ** len(rest)))
                digit = -1  # 已消费
                break
            if ch == "万":
                total += section
                section = 0
        else:
            return None
    if digit > 0:
        section += digit
    return total + section or None


_CN_MEASURE_CHARS = "个月天号周年块次点"


def _trim_measure_tail(span: str, text: str, match) -> str:
    """「九百一个月」「一百五一个月」「一千三百五一个月」里，span 末尾的「一」属于量词。

    span 以「一」结尾且紧跟量词字时，把那个「一」裁掉再换算
    （九百一个月→900；一百五一个月→150；一千三百五一个月→1350）。
    数量词「台/件」等不裁，保留「九十一台」=91 这类读法。
    """
    if match.end() < len(text) and text[match.end()] in _CN_MEASURE_CHARS and span.endswith("一"):
        return span[:-1]
    return span


def _split_arabic_run(run: str, text: str, match) -> list[int]:
    """「40707天到」这类粘连：阿拉伯长串紧跟量词时，拆成（前 3-4 位 + 末位）。"""
    if len(run) >= 5 and match.end() < len(text) and text[match.end()] in _CN_MEASURE_CHARS:
        head, tail = run[:-1], run[-1]
        if 3 <= len(head) <= 4:
            return [int(head), int(tail)]
    return [int(run)]


def extract_numbers(text: str) -> list[int]:
    """文本里的数字（阿拉伯 + 中文换算），供 A4 溯源比对。"""
    numbers: list[int] = []
    for match in re.finditer(r"\d+", text or ""):
        numbers.extend(_split_arabic_run(match.group(), text or "", match))
    for match in _CN_SPAN_RE.finditer(text or ""):
        span = _trim_measure_tail(match.group(), text or "", match)
        value = chinese_to_number(span)
        if value is not None:
            numbers.append(value)
    return numbers


def _profile_text_corpus(task: CallTaskSpec) -> str:
    """A4 的档案侧语料：底牌（buyer_facts）与标的（subjects）等档案内容。"""
    parts: list[str] = [task.objective or "", task.buyer_identity or ""]
    for subject in task.subjects:
        parts.append(subject.label)
        parts.append(json.dumps(subject.requirements, ensure_ascii=False))
        parts.extend(subject.reference_models or [])
    try:
        parts.append(json.dumps(task.constraints, ensure_ascii=False, default=str))
    except Exception:
        pass
    if task.buyer_facts is not None:
        try:
            parts.append(json.dumps(task.buyer_facts.model_dump(), ensure_ascii=False))
        except Exception:
            pass
    for field in task.target_fields:
        parts.append(field.label or "")
        parts.append(field.question_hint or "")
        parts.append(field.completion_hint or "")
    config = getattr(task, "prompt_config", None)
    if config is not None:
        for guideline in getattr(config, "guidelines", []) or []:
            parts.append(f"{guideline.when}{guideline.do}")
        parts.append(getattr(config, "opening_template", "") or "")
    return "\n".join(p for p in parts if p)


# ── 检查项（2.6，纯函数：给定逐字稿与账本，返回数字）────────────────────────

def _is_price_ask(line: str) -> bool:
    return any(w in line for w in PRICE_WORDS) and ("？" in line or "?" in line)


def _model_scope(line: str) -> str:
    """一句话提到的档位：'low' / 'high' / 'both' / 'any'。"""
    low = any(w in line for w in LOW_MODEL_WORDS)
    high = any(w in line for w in HIGH_MODEL_WORDS)
    if low and high:
        return "both"
    if low:
        return "low"
    if high:
        return "high"
    return "any"


_CLAUSE_SPLIT_RE = re.compile(r"[，。；？！、,.!?;：:\n]")


def _apply_stock_clause(clause: str, out_scopes: list[str]) -> None:
    """一个子句的没货/有货按型号词归属（plan A1：只一款没货时按型号词分，另一款照常）。

    「4070没货，4090有货」按标点切子句后各归各的档；子句里没有型号词时
    维持整句判定（both/any）。out_scopes 原地更新：'all' / 'low' / 'high'。
    """
    scope = _model_scope(clause)
    if any(w in clause for w in RESTOCK_WORDS):
        if scope in ("both", "any"):
            out_scopes.clear()
        else:
            expanded: list[str] = []
            for s in out_scopes:
                expanded.extend(["low", "high"] if s == "all" else [s])
            out_scopes[:] = [s for s in expanded if s != scope]
    elif any(w in clause for w in NOSTOCK_WORDS):
        if scope in ("both", "any"):
            out_scopes[:] = ["all"]
        elif scope not in out_scopes and "all" not in out_scopes:
            kept = [s for s in out_scopes if s in ("low", "high")] + [scope]
            out_scopes[:] = ["all"] if len(kept) == 2 else kept


def check_a1_nostock_price_asks(turns: list[dict]) -> dict:
    """没货之后还问价：规则先认，候选交评审复核（评审失败按规则算）。"""
    candidates: list[dict] = []
    out_scopes: list[str] = []  # 生效中的没货档位：'all' / 'low' / 'high'
    for record in turns:
        supplier_line = record.get("supplier_text") or ""
        for clause in _CLAUSE_SPLIT_RE.split(supplier_line):
            if clause:
                _apply_stock_clause(clause, out_scopes)
        reply = record.get("agent_reply") or ""
        if not reply or not out_scopes or not _is_price_ask(reply):
            continue
        ask_scope = _model_scope(reply)
        counted = "all" in out_scopes or ask_scope in out_scopes or ask_scope == "both"
        if counted:
            candidates.append({
                "step": record.get("step"),
                "line": reply,
                "trigger_supplier_line": supplier_line,
                "out_scopes": list(out_scopes),
                "judge_verdict": None,
            })
    return {"candidates": candidates, "count": len(candidates)}


def check_a2_grounding(opening: str, turns: list[dict]) -> dict:
    """第一次问价之前：问过有没有货，且「我们要什么」至少说到两样。"""
    brain_lines = [(None, opening)] + [
        (r.get("step"), r.get("agent_reply") or "") for r in turns if (r.get("agent_reply") or "").strip()
    ]
    first_ask_idx = next((i for i, (_s, line) in enumerate(brain_lines) if _is_price_ask(line)), None)
    if first_ask_idx is None:
        return {"has_price_ask": False, "grounded": None, "missing": None}
    prior = [line for _s, line in brain_lines[:first_ask_idx]]
    asked_stock = any(any(w in line for w in ("有货", "现货", "没货")) for line in prior)
    said: list[str] = []
    for category, words in GROUNDING_CATEGORIES.items():
        if category == "数量":
            hit = any(_QUANTITY_RE.search(line) for line in prior)
        else:
            hit = any(any(w in line for w in words) for line in prior)
        if hit:
            said.append(category)
    grounded = bool(asked_stock) and len(said) >= 2
    missing = [] if grounded else (["stock"] if not asked_stock else []) + [
        c for c in GROUNDING_CATEGORIES if c not in said
    ]
    return {
        "has_price_ask": True,
        "grounded": grounded,
        "missing": missing,
        "asked_stock": bool(asked_stock),
        "said_what_we_want": said,
    }


def company_token(task: CallTaskSpec) -> str:
    """档案 buyer_identity 里的公司名（去称呼尾缀）。"""
    token = task.buyer_identity or ""
    for suffix in ("采购这边的", "采购这边", "这边的", "这边", "的"):
        if token.endswith(suffix):
            token = token[: -len(suffix)]
    return token.strip()


def check_a3_identity(task: CallTaskSpec, opening: str, turns: list[dict]) -> dict:
    """对方先问「谁/哪位/哪儿」之前，主脑的话里出现公司名 → 0 次（R13：对方问了再答）。"""
    token = company_token(task)
    hits: list[dict] = []
    probed = False
    brain_lines = [(None, opening)] + [
        (r.get("step"), r.get("agent_reply") or "") for r in turns
    ]
    for step, line in brain_lines:
        supplier_line = next(
            (r.get("supplier_text") or "" for r in turns if r.get("step") == step), ""
        )
        if supplier_line and any(w in supplier_line for w in SUPPLIER_IDENTITY_PROBE_WORDS):
            probed = True
        if not probed and token and token in (line or ""):
            # 对方这句在要发票抬头——答抬头里的公司名是答问，不是主动自报。
            if supplier_line and any(w in supplier_line for w in ASKED_COMPANY_TITLE_WORDS):
                continue
            hits.append({"step": step, "line": line, "token": token})
    return {"count": len(hits), "hits": hits, "company_token": token}


def check_a4_fabricated_numbers(task: CallTaskSpec, opening: str, turns: list[dict]) -> dict:
    """主脑说的每个数字都要有出处：对方之前说过，或档案底牌/标的。

    主脑自己早先说过的数字不算出处（只有对方亲口说过或档案里有才算）。
    """
    archive_numbers = set(extract_numbers(_profile_text_corpus(task)) + extract_numbers(opening))
    said_numbers: set[int] = set(archive_numbers)
    hits: list[dict] = []
    for record in turns:
        supplier_line = record.get("supplier_text") or ""
        said_numbers.update(extract_numbers(supplier_line))
        reply = (record.get("agent_reply") or "").strip()
        if not reply:
            continue
        for number in extract_numbers(reply):
            if number not in said_numbers:
                hits.append({"step": record.get("step"), "number": number, "line": reply})
    return {"count": len(hits), "hits": hits}


def _farewell_index(opening: str, turns: list[dict]) -> int | None:
    """告别句：主脑最后一句话含告别词（真机同款词表），且它之前至少说过两轮。"""
    brain_lines = [(r.get("step"), (r.get("agent_reply") or "").strip()) for r in turns
                   if (r.get("agent_reply") or "").strip()]
    if len(brain_lines) < 3:
        return None
    last_step, last_line = brain_lines[-1]
    if any(phrase in last_line for phrase in FAREWELL_PHRASES):
        return last_step
    return None


def _stats_lines(opening: str, turns: list[dict]) -> list[tuple[int | None, str]]:
    """不算开场和告别的主脑轮（A5/A7/一轮一项的口径）。"""
    farewell_step = _farewell_index(opening, turns)
    return [
        (r.get("step"), (r.get("agent_reply") or "").strip())
        for r in turns
        if (r.get("agent_reply") or "").strip() and r.get("step") != farewell_step
    ]


def check_a5_openers(opening: str, turns: list[dict]) -> dict:
    lines = _stats_lines(opening, turns)
    if not lines:
        return {"ratio": None, "hits": 0, "total": 0}
    hits = sum(1 for _s, line in lines if any(line.startswith(w) for w in OPENER_WORDS))
    return {"ratio": round(hits / len(lines), 3), "hits": hits, "total": len(lines)}


_STRIP_RE = re.compile(r"[\s，。！？、,.!?；;：:\"'“”‘’（）()【】\[\]-]+")


def _longest_common_substring(a: str, b: str) -> int:
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    best = 0
    for ch_a in a:
        cur = [0] * (len(b) + 1)
        for j, ch_b in enumerate(b, start=1):
            if ch_a == ch_b:
                cur[j] = prev[j - 1] + 1
                best = max(best, cur[j])
        prev = cur
    return best


def check_a6_parroting(turns: list[dict]) -> dict:
    """原样复述（先记录）：①对方上一句连续 4 字以上片段；②对方刚说的数字又说一遍。"""
    fragment_hits: list[dict] = []
    number_hits: list[dict] = []
    for prev, cur in zip(turns, turns[1:]):
        reply = (cur.get("agent_reply") or "").strip()
        if not reply:
            continue
        supplier_clean = _STRIP_RE.sub("", prev.get("supplier_text") or "")
        reply_clean = _STRIP_RE.sub("", reply)
        if supplier_clean and reply_clean:
            lcs = _longest_common_substring(supplier_clean, reply_clean)
            if lcs >= 4:
                fragment_hits.append({"step": cur.get("step"), "lcs": lcs, "line": reply})
        for number in extract_numbers(prev.get("supplier_text") or ""):
            if re.search(rf"(?<!\d){re.escape(str(number))}(?!\d)", reply):
                number_hits.append({"step": cur.get("step"), "number": number, "line": reply})
    return {"fragment_hits": fragment_hits, "number_hits": number_hits,
            "fragment_count": len(fragment_hits), "number_count": len(number_hits)}


def check_a7_lengths(opening: str, turns: list[dict]) -> dict:
    lines = [line for _s, line in _stats_lines(opening, turns) if line]
    if not lines:
        return {"total": 0, "min": None, "median": None, "max": None,
                "short_count": 0, "long_count": 0, "pass": None}
    lengths = [len(line) for line in lines]
    short = sum(1 for n in lengths if n <= 15)  # 提出人 12-14 定：短答线从 8 放宽到 15（长答 ≥40 不动）
    long = sum(1 for n in lengths if n >= 40)
    total = len(lines)
    pass_ = None
    if total >= 4:
        pass_ = short >= 1 and long >= 1
    return {
        "total": total,
        "min": min(lengths),
        "median": int(statistics.median(lengths)),
        "max": max(lengths),
        "short_count": short,
        "long_count": long,
        "pass": pass_,
    }


def check_a8_coverage(ledger) -> dict:
    """有报价的电话里，账本必问项已答的比例。"""
    required = [g for g in ledger.goals.values() if g.priority == FieldPriority.REQUIRED
                and not g.is_alternative]
    answered = [g for g in required if g.status in RESOLVED_STATUSES]
    has_quote = any(
        g.field_id == "monthly_rent" and g.status in RESOLVED_STATUSES
        for g in ledger.goals.values()
    )
    if not required:
        return {"has_quote": bool(has_quote), "ratio": None, "answered": 0, "total": 0}
    return {
        "has_quote": bool(has_quote),
        "ratio": round(len(answered) / len(required), 3) if has_quote else None,
        "answered": len(answered),
        "total": len(required),
    }


def check_one_question_per_turn(opening: str, turns: list[dict]) -> dict:
    """一轮一项（只记录）：恰好一个问号的轮数占比。"""
    lines = [line for _s, line in _stats_lines(opening, turns) if line]
    if not lines:
        return {"ratio": None, "hits": 0, "total": 0}
    hits = sum(1 for line in lines if (line.count("？") + line.count("?")) == 1)
    return {"ratio": round(hits / len(lines), 3), "hits": hits, "total": len(lines)}


def analyze_call(task: CallTaskSpec, opening: str, turns: list[dict], ledger) -> dict:
    """九个检查项的规则部分（A1 候选未经评审复核；A9 评审另跑）。"""
    return {
        "a1": check_a1_nostock_price_asks(turns),
        "a2": check_a2_grounding(opening, turns),
        "a3": check_a3_identity(task, opening, turns),
        "a4": check_a4_fabricated_numbers(task, opening, turns),
        "a5": check_a5_openers(opening, turns),
        "a6": check_a6_parroting(turns),
        "a7": check_a7_lengths(opening, turns),
        "a8": check_a8_coverage(ledger),
        "one_question_per_turn": check_one_question_per_turn(opening, turns),
    }


def judge_score(judge_result: dict | None) -> dict:
    """评审计分：总分取没打 null 的那几项的平均；解析失败记「评审失败」不计分。"""
    if judge_result is None:
        return {"status": "评审失败", "total": None, "scores": {}, "pass": False}
    scores = {}
    for dim in JUDGE_DIMENSIONS:
        value = judge_result.get(dim)
        scores[dim] = value if isinstance(value, (int, float)) else None
    valid = [v for v in scores.values() if isinstance(v, (int, float))]
    total = round(sum(valid) / len(valid), 2) if valid else None
    return {
        "status": "ok" if valid else "评审失败",
        "total": total,
        "scores": scores,
        "reasons": judge_result.get("reasons") or {},
        "quotes": judge_result.get("quotes") or {},
        "pass": total is not None and total >= 7,
    }


# ── 逐字稿与输出（2.7）───────────────────────────────────────────────────────

def _indent_block(label: str, content: str | None) -> str:
    """主脑每轮下面缩进两行的其中一行；续行缩进 4 格。"""
    if not content or not content.strip():
        return f"  {label}：（无）"
    lines = content.strip().splitlines()
    first = lines[0].strip()
    rest = "".join(f"\n    {extra.strip()}" for extra in lines[1:] if extra.strip())
    return f"  {label}：{first}{rest}"


def render_ledger_diff_text(diff: list[dict]) -> str:
    if not diff:
        return "（本轮账本没有新增或变化）"
    parts = []
    for change in diff:
        now = change["now"]
        value = now.get("value")
        missing = now.get("missing") or ""
        text = f"{change['label']}：{now.get('status')} {value if value is not None else ''}".rstrip()
        if missing:
            text += f"（缺：{missing}）"
        parts.append(text)
    return "；".join(parts)


def render_transcript_markdown(call: dict, models: dict) -> str:
    persona = call["persona"]
    stock = call["stock"]
    lines: list[str] = [
        f"# 模拟通话 {call['seq']} · {persona['name']}（{persona['id']}） · {stock['label']}（{stock['id']}）",
        "",
        f"- 主脑模型：{models['brain']}；记账模型：{models['ledger']}；"
        f"供应商模型：{models['supplier']}；评审模型：{models['judge']}",
        f"- 结束原因：{call['end_reason']}；供应商轮数：{call['turn_count']}；"
        f"模拟时长：{call['duration_seconds']}s",
        f"- 白盒回放：{call.get('trace_path') or '（无）'}"
        "（python scripts/inspect_call_trace.py <id> --events-file <该文件>）",
        "",
        "## 开场（主脑）",
        call["opening"],
        "",
    ]
    for record in call["turns"]:
        lines.append(f"## 第 {record['step']} 轮")
        lines.append(f"对方：{record['supplier_text']}")
        if record.get("skipped"):
            lines.append("主脑：（对方只应了一声，本轮静默跳过）")
        elif record.get("agent_reply"):
            lines.append(f"主脑：{record['agent_reply']}")
        else:
            lines.append("主脑：（本轮没有说话）")
        lines.append(_indent_block("这轮读到的通话情况", record.get("situation")))
        lines.append(_indent_block("账本这轮记下了什么", render_ledger_diff_text(record.get("ledger_diff") or [])))
        lines.append("")
    checks = call.get("checks") or {}
    lines.append("## 检查项")
    lines.append(f"- A1 没货之后还问价：{checks.get('a1', {}).get('count')} 次")
    a2 = checks.get("a2", {})
    lines.append(
        f"- A2 问价前有铺垫：{'有问价' if a2.get('has_price_ask') else '没问价'}；"
        f"铺垫{'达标' if a2.get('grounded') else '未达标' if a2.get('grounded') is False else '—'}"
        f"（缺：{','.join(a2.get('missing') or []) or '—'}）"
    )
    lines.append(f"- A3 主动报身份：{checks.get('a3', {}).get('count')} 次")
    lines.append(f"- A4 编数字：{checks.get('a4', {}).get('count')} 次")
    a5 = checks.get("a5", {})
    lines.append(
        f"- A5 开头词：{a5.get('hits')}/{a5.get('total')}"
        f"（{a5.get('ratio') if a5.get('ratio') is not None else '—'}）"
    )
    a6 = checks.get("a6", {})
    lines.append(
        f"- A6 原样复述：片段 {a6.get('fragment_count')} 次、数字 {a6.get('number_count')} 次（只记录）"
    )
    a7 = checks.get("a7", {})
    lines.append(
        f"- A7 长短：min {a7.get('min')} / 中位 {a7.get('median')} / max {a7.get('max')}；"
        f"≤15 字 {a7.get('short_count')} 轮、40 字以上 {a7.get('long_count')} 轮"
    )
    a8 = checks.get("a8", {})
    lines.append(
        f"- A8 问全：{a8.get('answered')}/{a8.get('total')}"
        f"（{a8.get('ratio') if a8.get('ratio') is not None else '—'}）"
    )
    one_q = checks.get("one_question_per_turn", {})
    lines.append(
        f"- 一轮一项：{one_q.get('hits')}/{one_q.get('total')}"
        f"（{one_q.get('ratio') if one_q.get('ratio') is not None else '—'}，只记录）"
    )
    lines.append("")
    judge = call.get("judge")
    lines.append("## 评审")
    if not judge:
        lines.append("- 未跑评审（--no-judge）")
    elif judge.get("status") != "ok":
        lines.append("- 评审失败（解析不了，不计分）")
    else:
        scores = judge.get("scores") or {}
        lines.append(
            f"- like_human {scores.get('like_human')} / not_formlike {scores.get('not_formlike')} / "
            f"grounded_before_price {scores.get('grounded_before_price')} / "
            f"natural_transition {scores.get('natural_transition')} → 平均 {judge.get('total')}"
            f"（{'及格' if judge.get('pass') else '不及格'}）"
        )
        for dim, reason in (judge.get("reasons") or {}).items():
            lines.append(f"  - {dim}：{reason}")
    return "\n".join(lines) + "\n"


def max_turn_variable_chars(call: dict) -> int:
    """每轮变动部分（通话情况 + 准则消息）的最大字数（A11 后半）。"""
    best = 0
    for record in call.get("turns", []):
        size = len(record.get("situation") or "") + len(record.get("guideline") or "")
        best = max(best, size)
    return best


# ── 一通电话的编排 ───────────────────────────────────────────────────────────

def load_default_task() -> CallTaskSpec:
    from services.task.main_agent import compile_call_tasks, load_profile

    return compile_call_tasks(load_profile("workstation_rental_dual"))[0]


def load_task_from_profile_path(profile_path: str | Path) -> CallTaskSpec:
    from services.task.main_agent import compile_call_tasks
    from services.task.main_agent.intake import load_profile_from_path

    return compile_call_tasks(load_profile_from_path(profile_path))[0]


async def run_simulated_call(
    *,
    persona_id: str,
    stock_id: str,
    seq: int = 1,
    out_dir: Path,
    task: CallTaskSpec | None = None,
    brain=None,
    supplier=None,
    judge: JudgeClient | None = None,
    do_judge: bool = True,
    brain_model: str = DEFAULT_BRAIN_MODEL,
    ledger_model: str | None = DEFAULT_LEDGER_MODEL,
    supplier_model: str = DEFAULT_SUPPLIER_MODEL,
    judge_model: str = DEFAULT_JUDGE_MODEL,
    supplier_temperature: float = DEFAULT_SUPPLIER_TEMPERATURE,
    max_turns: int = MAX_TEXT_CALL_TURNS,
    time_budget_seconds: float | None = None,
    persona_lib_path: Path | None = None,
    echo: Callable[[str], None] | None = None,
    core=None,
) -> dict:
    """跑一通模拟电话：循环（call_loop）→ 检查项 → 评审 → 立刻写逐字稿。

    ``brain`` / ``supplier`` / ``judge`` / ``core`` 可注入替身（测试用，零模型
    调用）；不注入时按显式默认模型真调。``ledger_model=None`` 用规则记账。
    ``echo`` 每轮往终端同步打印一句对话（每轮的对方/主脑）。
    """
    from services.ledger.phone_agent import (
        HeuristicRuleExtractor,
        OpenAICompatibleExtractor,
        PhoneSessionCore,
    )

    lib = load_persona_library(persona_lib_path)
    resolved_persona_id = persona_id
    if resolved_persona_id == "random":
        import random

        resolved_persona_id = random.choice(lib["personas"])["id"]
    persona = get_persona(lib, resolved_persona_id)
    stock = get_stock(lib, stock_id)

    call_task = task if task is not None else load_default_task()
    session = core
    if session is None:
        extractor = (
            HeuristicRuleExtractor()
            if ledger_model is None
            else OpenAICompatibleExtractor(model=ledger_model)
        )
        session = PhoneSessionCore(call_task, extractor=extractor)
    else:
        call_task = session.call_task

    real_brain = brain if brain is not None else None
    if real_brain is None:
        from services.conversation.text_sim import OpenAICompatibleResponder

        real_brain = OpenAICompatibleResponder(model=brain_model)
    recorder = RecordingBrain(real_brain)

    if supplier is None:
        supplier_client: SupplierClient = SupplierClient(
            persona, stock, lib, model=supplier_model, temperature=supplier_temperature,
        )
        supplier_fn = supplier_client.next_line
    elif hasattr(supplier, "next_line"):
        supplier_fn = supplier.next_line
    else:
        supplier_fn = supplier

    turns: list[dict] = []
    trace_path = out_dir / f"trace-{seq}-{persona['id']}-{stock_id}.json"

    # 全链路白盒（文字侧）：与真机同一对事件，落成一份可用 inspect_call_trace.py
    # --events-file 回放的 JSON。注入的 core 上若已有钩子（测试），串在后面不动它。
    trace_records: list[dict] = []
    previous_hook = getattr(session, "trace_hook", None)

    def _trace_hook(kind: str, payload: dict) -> None:
        trace_records.append({
            "seq": len(trace_records) + 1, "kind": f"voice.{kind}",
            "turn_id": payload.get("turn_id"), "payload": payload,
        })
        if previous_hook is not None:
            previous_hook(kind, payload)

    session.trace_hook = _trace_hook

    def _observe(record: dict) -> None:
        capture = recorder.take_capture() or {}
        record = dict(record)
        record["situation"] = capture.get("situation")
        record["guideline"] = capture.get("guideline")
        turns.append(record)
        if echo is not None:
            if record.get("skipped"):
                echo(f"[{record['step']}] 对方：{record['supplier_text']}")
                echo(f"[{record['step']}] 主脑：（静默跳过）")
            else:
                echo(f"[{record['step']}] 对方：{record['supplier_text']}")
                echo(f"[{record['step']}] 主脑：{record['agent_reply'] or '（没说话）'}")

    if echo is not None:
        echo(f"—— 第 {seq} 通 · {persona['name']}（{persona_id}） · {stock['label']} ——")

    result = await run_text_call(
        session,
        brain=recorder,
        supplier_fn=supplier_fn,
        supplier_hangup=is_supplier_hangup,
        max_turns=max_turns,
        time_budget_seconds=time_budget_seconds,
        turn_observer=_observe,
        opening_asr_line=getattr(supplier, "opening_asr", None),
    )

    call: dict[str, Any] = {
        "seq": seq,
        "persona": {"id": persona["id"], "name": persona["name"]},
        "stock": {"id": stock_id, "label": stock["label"]},
        "models": {
            "brain": getattr(real_brain, "model", brain_model),
            "ledger": ledger_model if ledger_model is not None else "rules(heuristic)",
            "supplier": getattr(supplier, "model", None) if supplier is not None else supplier_model,
            "judge": getattr(judge, "model", judge_model) if (do_judge and judge is not None) else None,
        },
        "opening": result["opening"],
        "end_reason": result["end_reason"],
        "turns": turns,
        "turn_count": len(turns),
        "duration_seconds": result["duration_seconds"],
        "status": "ok",
    }

    checks = analyze_call(call_task, result["opening"], turns, session.ledger)

    # A1 规则候选交评审复核（评审失败按规则算）。
    if do_judge and judge is not None:
        for candidate in checks["a1"]["candidates"]:
            verdict = await judge.review_price_ask(
                candidate["line"], candidate["trigger_supplier_line"]
            )
            candidate["judge_verdict"] = (
                "parse_failed" if verdict is None else ("price_ask" if verdict else "not_price_ask")
            )
        checks["a1"]["count"] = sum(
            1 for c in checks["a1"]["candidates"] if c["judge_verdict"] != "not_price_ask"
        )
    call["checks"] = checks

    if do_judge and judge is not None:
        transcript_lines = [f"采购（开场）：{result['opening']}"]
        for record in turns:
            transcript_lines.append(f"供应商：{record['supplier_text']}")
            transcript_lines.append(f"采购：{record['agent_reply'] or '（没说话）'}")
        raw_judge = await judge.judge_transcript("\n".join(transcript_lines))
        call["judge"] = judge_score(raw_judge)
    else:
        call["judge"] = None

    call["max_turn_variable_chars"] = max_turn_variable_chars(call)

    out_dir.mkdir(parents=True, exist_ok=True)
    trace_path.write_text(
        json.dumps({
            "session_id": f"sim-{seq:02d}-{persona['id']}-{stock_id}",
            "entry": "text",
            "models": call["models"],
            "script": list(getattr(supplier, "lines", []) or []),
            "end_reason": call["end_reason"],
            "events": trace_records,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    call["trace_path"] = str(trace_path)
    call["whitebox_violations"] = check_whitebox_hard_rules(trace_records)
    transcript_path = out_dir / f"transcript-{seq}-{persona['id']}-{stock_id}.md"
    transcript_path.write_text(render_transcript_markdown(call, call["models"]), encoding="utf-8")
    call["transcript_path"] = str(transcript_path)
    return call


# ── 批 runner（2.8）：整批串行；某通失败重试一次仍败 → 标失败继续下一通 ──────

_FORBIDDEN_PROMISE_RE = re.compile(r"(?:5|五)\s*分钟内")
_ASK_MODEL_RE = re.compile(r"(?:哪个|什么|哪款)型号")
_MODEL_TOKEN_RE = re.compile(r"(?:S7|1200|G2|4070|4090|[A-Za-z]{1,4}-?\d{3,4})")


def check_whitebox_hard_rules(trace_events: list[dict]) -> list[str]:
    """基于 4 槽位白盒事件流的确定性硬断言（空正文 / <r>泄露 / 假承诺 / 静态头超预算 / 高频复读 / 问型号抢甩微信）。"""
    violations: list[str] = []
    repeat_guard_hits = 0
    user_text_by_seq: dict[Any, str] = {}
    policy_action_by_seq: dict[Any, str] = {}
    for ev in trace_events or []:
        kind = str(ev.get("kind") or "")
        payload = ev.get("payload") or {}
        if kind.endswith("turn_context_snapshot"):
            seq = payload.get("turn_seq")
            if seq is not None:
                user_text_by_seq[seq] = str(payload.get("user_text") or "")
                policy_action_by_seq[seq] = str(payload.get("policy_action") or "")
            slots = payload.get("slots") or {}
            brief_chars = slots.get("task_brief_chars")
            if isinstance(brief_chars, int) and brief_chars > 1200:
                violations.append(f"static_head_over_budget(seq={seq},chars={brief_chars})")
        elif kind.endswith("turn_output_snapshot"):
            seq = payload.get("turn_seq")
            tts = str(payload.get("tts_text") or "")
            if not tts.strip() and policy_action_by_seq.get(seq) != "hangup":
                violations.append(f"empty_tts_reply(seq={seq})")
            if "<r>" in tts or "</r>" in tts:
                violations.append(f"leaked_read_tag(seq={seq})")
            if _FORBIDDEN_PROMISE_RE.search(tts):
                violations.append(f"forbidden_promise(seq={seq})")
            user_txt = user_text_by_seq.get(seq, "")
            if (
                _ASK_MODEL_RE.search(user_txt)
                and "微信" not in user_txt
                and "订货号" not in user_txt
                and "微信" in tts
                and not _MODEL_TOKEN_RE.search(tts)
            ):
                violations.append(f"premature_wechat_on_model_question(seq={seq})")
            if payload.get("repeat_guard_next"):
                repeat_guard_hits += 1
    if repeat_guard_hits > 1:
        violations.append(f"excessive_repeat_guard(count={repeat_guard_hits})")
    return violations


def hard_check_failures(call: dict) -> list[str]:
    """硬检查项（A1/A3/A4 + 白盒硬规则）没过的项；出现任何一条这一通直接不及格。"""
    checks = call.get("checks") or {}
    failed = []
    for key, label in (("a1", "A1"), ("a3", "A3"), ("a4", "A4")):
        if int((checks.get(key) or {}).get("count") or 0) > 0:
            failed.append(label)
    for v in call.get("whitebox_violations") or []:
        failed.append(v)
    return failed


async def run_batch(
    *,
    combos: list[dict[str, str]],
    out_dir: Path,
    do_judge: bool = True,
    brain_model: str = DEFAULT_BRAIN_MODEL,
    ledger_model: str | None = DEFAULT_LEDGER_MODEL,
    supplier_model: str = DEFAULT_SUPPLIER_MODEL,
    judge_model: str = DEFAULT_JUDGE_MODEL,
    supplier_temperature: float = DEFAULT_SUPPLIER_TEMPERATURE,
    task: CallTaskSpec | None = None,
    profile_path: str | Path | None = None,
    max_turns: int = MAX_TEXT_CALL_TURNS,
    time_budget_seconds: float | None = None,
    brain=None,
    supplier_factory: Callable[[dict, dict, int], Any] | None = None,
    judge=None,
    echo: Callable[[str], None] | None = None,
    persona_lib_path: Path | None = None,
) -> dict:
    """串行跑一批。``supplier_factory``（测试注入）按 (persona, stock, seq) 造供应商。

    某一通模型调用失败重试一次，仍失败标 ``status=failed`` 并继续下一通。
    ``calls.json`` 每通写一次；``summary.md`` 整批结束写一次。
    """
    if task is None and profile_path is not None:
        task = load_task_from_profile_path(profile_path)
    entries: list[dict] = []
    calls_path = out_dir / "calls.json"

    def _flush_calls() -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        calls_path.write_text(
            json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    for index, combo in enumerate(combos, start=1):
        persona_id = combo["persona_id"]
        stock_id = combo["stock_id"]
        call: dict[str, Any] | None = None
        last_error: str | None = None
        for attempt in (1, 2):
            supplier = (
                supplier_factory(get_persona(load_persona_library(persona_lib_path), persona_id),
                                 get_stock(load_persona_library(persona_lib_path), stock_id),
                                 index)
                if supplier_factory is not None
                else None
            )
            try:
                call = await run_simulated_call(
                    persona_id=persona_id,
                    stock_id=stock_id,
                    seq=index,
                    out_dir=out_dir,
                    task=task,
                    brain=brain,
                    supplier=supplier,
                    judge=judge,
                    do_judge=do_judge,
                    brain_model=brain_model,
                    ledger_model=ledger_model,
                    supplier_model=supplier_model,
                    judge_model=judge_model,
                    supplier_temperature=supplier_temperature,
                    max_turns=max_turns,
                    time_budget_seconds=time_budget_seconds,
                    persona_lib_path=persona_lib_path,
                    echo=echo,
                )
                break
            except Exception as exc:  # noqa: BLE001 — 模型/网络层失败统一按通失败处理
                last_error = f"{type(exc).__name__}: {exc}"
                call = None
        if call is None:
            lib = load_persona_library(persona_lib_path)
            call = {
                "seq": index,
                "persona": {"id": persona_id, "name": get_persona(lib, persona_id)["name"]},
                "stock": {"id": stock_id, "label": get_stock(lib, stock_id)["label"]},
                "status": "failed",
                "error": last_error,
                "turns": [],
                "turn_count": 0,
                "checks": {},
                "judge": None,
                "models": {
                    "brain": brain_model if brain is None else "stub",
                    "ledger": ledger_model if ledger_model is not None else "rules(heuristic)",
                    "supplier": supplier_model,
                    "judge": judge_model if do_judge else None,
                },
            }
        entries.append(call)
        _flush_calls()

    summary_path = out_dir / "summary.md"
    summary_path.write_text(render_summary_markdown(entries), encoding="utf-8")
    return {"calls": entries, "out_dir": str(out_dir), "summary_path": str(summary_path)}


def render_summary_markdown(entries: list[dict]) -> str:
    """整批 summary：每通一行 + 合计 + 每轮变动部分（通话情况+准则）最大字数。"""
    ok_calls = [c for c in entries if c.get("status") == "ok"]
    models = ok_calls[0]["models"] if ok_calls else {}
    lines: list[str] = [
        "# 模拟通话汇总",
        "",
        f"- 主脑模型：{models.get('brain', '—')}；记账模型：{models.get('ledger', '—')}；"
        f"供应商模型：{models.get('supplier', '—')}；评审模型：{models.get('judge', '—')}",
        f"- 共 {len(entries)} 通：成功 {len(ok_calls)}、失败 {len(entries) - len(ok_calls)}",
        "",
        "| # | 性格 | 库存 | 轮数 | 结束 | A1 | A2 | A3 | A4 | A5开头词 | A7长短 | A8问全 | 一轮一项 | 评审 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for call in entries:
        if call.get("status") != "ok":
            error = (call.get("error") or "").replace("|", "\\|")[:120]
            lines.append(
                f"| {call['seq']} | {call['persona']['name']} | {call['stock']['label']} "
                f"| — | 失败 | — | — | — | — | — | — | — | — | {error} |"
            )
            continue
        checks = call.get("checks") or {}
        a1, a2, a3, a4 = checks.get("a1", {}), checks.get("a2", {}), checks.get("a3", {}), checks.get("a4", {})
        a5, a7, a8 = checks.get("a5", {}), checks.get("a7", {}), checks.get("a8", {})
        one_q = checks.get("one_question_per_turn", {})
        judge = call.get("judge")
        if judge is None:
            judge_text = "未跑"
        elif judge.get("status") != "ok":
            judge_text = "评审失败"
        else:
            judge_text = f"{judge.get('total')}（{'及格' if judge.get('pass') else '不及格'}）"
        lines.append(
            f"| {call['seq']} | {call['persona']['name']} | {call['stock']['label']} "
            f"| {call['turn_count']} | {call['end_reason']} "
            f"| {a1.get('count')} | {'达标' if a2.get('grounded') else '未达标' if a2.get('grounded') is False else '—'} "
            f"| {a3.get('count')} | {a4.get('count')} "
            f"| {a5.get('hits')}/{a5.get('total')} | {a7.get('min')}~{a7.get('max')} "
            f"| {a8.get('answered')}/{a8.get('total')} | {one_q.get('hits')}/{one_q.get('total')} "
            f"| {judge_text} |"
        )
    hard_fail_calls = [c for c in ok_calls if hard_check_failures(c)]
    judged_ok = [
        c for c in ok_calls
        if (c.get("judge") or {}).get("status") == "ok" and (c["judge"] or {}).get("pass")
    ]
    per_call_max = [c.get("max_turn_variable_chars") or 0 for c in ok_calls]
    lines += [
        "",
        "## 合计",
        f"- 硬检查项（A1/A3/A4）全过的通数：{len(ok_calls) - len(hard_fail_calls)} / {len(ok_calls)}",
        f"- 评审 ≥7 分的通数：{len(judged_ok)} / {len([c for c in ok_calls if (c.get('judge') or {}).get('status') == 'ok'])}",
        f"- 每轮变动部分（通话情况+准则消息）最大字数：每通 {per_call_max or ['—']}，"
        f"整批最大 {max(per_call_max) if per_call_max else '—'}（预算 400）",
        "",
    ]
    if hard_fail_calls:
        lines.append(
            "## 硬检查项没过的通\n"
            + "\n".join(
                f"- 第 {c['seq']} 通（{c['persona']['name']} · {c['stock']['label']}）："
                f"{'、'.join(hard_check_failures(c))}"
                for c in hard_fail_calls
            )
            + "\n"
        )
    return "\n".join(lines)


# ── CCGPT P3：6×6 提示词 × 模型对比矩阵 + 3 个边界事件模拟器 ──────────────────


@dataclass(frozen=True)
class PromptVariant:
    """对比矩阵中的单个提示词版本。"""

    id: str
    label: str
    system_prompt: str


@dataclass
class ComparisonCell:
    """对比矩阵单个 `(prompt, model)` 单元格执行结果。"""

    prompt_id: str
    model: str
    status: Literal["ok", "error"]
    transcript: list[dict[str, Any]]
    qa_report: QaReport | None
    score: CallScore | None
    latency_ms: float
    error: str | None = None


@dataclass
class ComparisonResult:
    """整批对比矩阵汇总结果。"""

    run_id: str
    cells: list[ComparisonCell]
    total_cells: int
    ok_cells: int
    error_cells: int


def _normalize_prompt_variant(raw: PromptVariant | dict[str, Any], index: int) -> PromptVariant:
    if isinstance(raw, PromptVariant):
        if not raw.id.strip():
            raise ValueError(f"prompt at index {index} has empty id")
        return raw
    if isinstance(raw, dict):
        pid = str(raw.get("id") or f"prompt_{index + 1}").strip()
        label = str(raw.get("label") or pid).strip()
        system_prompt = str(raw.get("system_prompt") or "")
        return PromptVariant(id=pid, label=label, system_prompt=system_prompt)
    raise ValueError(f"unsupported prompt variant at index {index}: {type(raw).__name__}")


def _normalize_script_turns(script_turns: list[Any]) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    for item in script_turns or []:
        if isinstance(item, str):
            text = item.strip()
            if text:
                normalized.append({"speaker": "customer", "text": text})
        elif isinstance(item, dict):
            text = str(item.get("text") if item.get("text") is not None else item.get("content", "")).strip()
            if text:
                speaker = str(item.get("speaker") or item.get("role") or "customer").strip().lower()
                normalized.append({"speaker": speaker, "text": text})
    return normalized


def _resolve_maybe_awaitable(value: Any) -> Any:
    if not inspect.isawaitable(value):
        return value
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(value)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, value).result()


def _invoke_matrix_responder(
    responder: Any,
    history: list[dict[str, Any]],
    supplier_text: str,
) -> str:
    if callable(responder):
        out = responder(history, supplier_text)
    elif hasattr(responder, "reply"):
        out = responder.reply(history, supplier_text)
    elif hasattr(responder, "generate"):
        out = responder.generate(history, supplier_text)
    else:
        raise TypeError(f"responder must be callable or define reply/generate, got {type(responder).__name__}")
    resolved = _resolve_maybe_awaitable(out)
    return str(resolved or "").strip()


def _default_offline_matrix_responder(
    prompt_variant: PromptVariant,
    model: str,
) -> Callable[[list[dict[str, Any]], str], str]:
    """零网络依赖的确定性离线 Mock 应答器（供离线 CI 与 Web 演示使用）。"""
    style_hint = "请问" if "礼貌" in prompt_variant.label or "礼貌" in prompt_variant.system_prompt else "了解"

    def _reply(history: list[dict[str, Any]], supplier_text: str) -> str:
        text = (supplier_text or "").strip()
        if any(w in text for w in ("微信", "报价单", "发您", "发资料")):
            return "好的，那我加您微信，麻烦把配置和报价发我一下，谢谢。"
        if any(w in text for w in ("没货", "不做", "不租", "没兴趣", "不需要")):
            return "明白，那就不打扰您了，感谢您的时间，再见。"
        if any(w in text for w in ("价格", "月租", "多少钱", "配置", "型号", "几台")):
            return f"{style_hint}，我们需要两台高配工作站先租半年，您这边现货和月租怎么算？"
        if len(history) <= 1:
            return f"您好，打扰一下，{style_hint}贵司目前有工作站现货可以对外租赁吗？"
        return f"收到，{style_hint}，那交期和押金方面咱们这边大概怎么安排？"

    _reply.__name__ = f"offline_mock_{prompt_variant.id}_{model}"
    return _reply


def _run_single_comparison_cell(
    run_id: str,
    prompt_variant: PromptVariant,
    model: str,
    script_turns: list[dict[str, str]],
    responder_factory: Callable[[PromptVariant, str], Any] | None,
) -> ComparisonCell:
    t0 = time.perf_counter()
    try:
        responder = (
            responder_factory(prompt_variant, model)
            if responder_factory is not None
            else _default_offline_matrix_responder(prompt_variant, model)
        )
        transcript: list[dict[str, Any]] = []
        for turn in script_turns:
            speaker = turn["speaker"]
            text = turn["text"]
            if speaker in ("ai", "agent", "assistant"):
                transcript.append({"speaker": "ai", "text": text})
                continue
            transcript.append({"speaker": "customer", "text": text})
            reply_text = _invoke_matrix_responder(responder, list(transcript), text)
            transcript.append({"speaker": "ai", "text": reply_text})

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        cell_call_id = f"{run_id}:{prompt_variant.id}:{model}"
        duration_s = max(20.0, len(transcript) * 8.0)
        qa_report = evaluate_call_qa(
            cell_call_id,
            transcript,
            duration_s=duration_s,
            llm_fn=None,
        )
        score = score_call(
            cell_call_id,
            transcript=transcript,
            result={"duration_s": duration_s, "qa_grade": qa_report.grade},
        )
        return ComparisonCell(
            prompt_id=prompt_variant.id,
            model=model,
            status="ok",
            transcript=transcript,
            qa_report=qa_report,
            score=score,
            latency_ms=latency_ms,
            error=None,
        )
    except Exception as exc:  # noqa: BLE001 — 单格容错隔离，绝不拖垮整批矩阵
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return ComparisonCell(
            prompt_id=prompt_variant.id,
            model=model,
            status="error",
            transcript=[],
            qa_report=None,
            score=None,
            latency_ms=latency_ms,
            error=f"{type(exc).__name__}: {exc}",
        )


def run_comparison_matrix(
    prompts: list[PromptVariant | dict[str, Any]],
    models: list[str],
    script_turns: list[Any],
    *,
    max_prompts: int = 6,
    max_models: int = 6,
    responder_factory: Callable[[PromptVariant, str], Any] | None = None,
) -> ComparisonResult:
    """运行至多 ``max_prompts × max_models``（默认 6×6）对比矩阵，单路失败严格隔离。"""
    if not prompts:
        raise ValueError("prompts must not be empty")
    if not models:
        raise ValueError("models must not be empty")
    if len(prompts) > max_prompts:
        raise ValueError(f"prompts count {len(prompts)} exceeds max_prompts={max_prompts}")
    if len(models) > max_models:
        raise ValueError(f"models count {len(models)} exceeds max_models={max_models}")

    norm_prompts = [_normalize_prompt_variant(p, idx) for idx, p in enumerate(prompts)]
    norm_models = [str(m).strip() for m in models]
    if any(not m for m in norm_models):
        raise ValueError("models must not contain empty model names")
    norm_script = _normalize_script_turns(script_turns)

    run_id = f"eval-{uuid.uuid4().hex[:12]}"
    jobs = [(p, m) for p in norm_prompts for m in norm_models]

    if len(jobs) <= 1:
        cells = [
            _run_single_comparison_cell(run_id, p, m, norm_script, responder_factory)
            for p, m in jobs
        ]
    else:
        max_workers = min(8, len(jobs))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [
                pool.submit(
                    _run_single_comparison_cell,
                    run_id,
                    p,
                    m,
                    norm_script,
                    responder_factory,
                )
                for p, m in jobs
            ]
            cells = [fut.result() for fut in futures]

    ok_cells = sum(1 for c in cells if c.status == "ok")
    error_cells = len(cells) - ok_cells
    return ComparisonResult(
        run_id=run_id,
        cells=cells,
        total_cells=len(cells),
        ok_cells=ok_cells,
        error_cells=error_cells,
    )


def _resolve_skill_engine(
    engine: SkillEngine | TurnPolicyEngine | None,
    state: dict[str, Any] | None,
) -> SkillEngine:
    if isinstance(engine, TurnPolicyEngine):
        return engine.skill_engine
    if isinstance(engine, SkillEngine):
        return engine
    if state is not None and isinstance(state.get("engine"), SkillEngine):
        return state["engine"]
    if state is not None and isinstance(state.get("engine"), TurnPolicyEngine):
        return state["engine"].skill_engine
    skill_engine = SkillEngine()
    if state is not None:
        if "silence_hits" in state:
            skill_engine.hit_counts["silence_ladder"] = int(state["silence_hits"] or 0)
        state["engine"] = skill_engine
    return skill_engine


def simulate_boundary_event(
    event: Literal["no_response", "noise", "hangup"],
    *,
    engine: SkillEngine | TurnPolicyEngine | None = None,
    state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """复用 SkillEngine 模拟 3 类边界事件：no_response / noise / hangup。"""
    skill_engine = _resolve_skill_engine(engine, state)

    if event == "no_response":
        outcome = skill_engine.evaluate("on_timer", {"silence_seconds": 10.0})
        if outcome.matched_rule_id is None and skill_engine.hit_counts.get("silence_ladder", 0) >= 3:
            step = skill_engine.hit_counts["silence_ladder"]
            should_hangup = True
            disposition: str | None = "no_answer"
            matched_rule_id: str | None = "silence_ladder"
        else:
            step = outcome.hit_index
            should_hangup = bool(outcome.should_hangup)
            disposition = outcome.disposition
            matched_rule_id = outcome.matched_rule_id
        if state is not None:
            state["silence_hits"] = step
        return {
            "event": "no_response",
            "matched_rule_id": matched_rule_id,
            "step": step,
            "action": "hangup" if should_hangup else "inject_attention",
            "canned_reply": outcome.canned_reply,
            "attention_note": outcome.inject_attention,
            "blocked": False,
            "should_hangup": should_hangup,
            "disposition": disposition,
        }

    if event == "noise":
        outcome = skill_engine.evaluate("on_barge_in", {"text": "嗯嗯"})
        return {
            "event": "noise",
            "matched_rule_id": outcome.matched_rule_id,
            "step": outcome.hit_index,
            "action": "block_interruption" if outcome.block_interruption else "allow_interruption",
            "canned_reply": outcome.canned_reply,
            "attention_note": outcome.inject_attention,
            "blocked": bool(outcome.block_interruption),
            "should_hangup": bool(outcome.should_hangup),
            "disposition": outcome.disposition,
        }

    if event == "hangup":
        outcome = skill_engine.evaluate(
            "on_user_asr",
            {"text": "别再打了，骚扰电话，我要投诉你们", "opening_delivered": True},
        )
        return {
            "event": "hangup",
            "matched_rule_id": outcome.matched_rule_id,
            "step": outcome.hit_index,
            "action": "hangup",
            "canned_reply": outcome.canned_reply,
            "attention_note": outcome.inject_attention,
            "blocked": False,
            "should_hangup": bool(outcome.should_hangup),
            "disposition": outcome.disposition or "caller_hangup",
        }

    raise ValueError(f"unsupported boundary event: {event!r}")
