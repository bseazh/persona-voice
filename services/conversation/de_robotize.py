"""0ms 机器人腔实时口语替换 + 跨通话口头禅频次统计（去 AI 味双保险）。

设计原则：
1. 通话热路径绝不二次调用 LLM 重写（避免 +500ms 时延），只做 <0.1ms 确定性口语替换；
2. 每次命中机器人腔词表或重复句首口头禅时，异步/落盘统计到 data/phrase-freq.json，
   用于离线复盘与 30 题难场景回归集打分。
"""
from __future__ import annotations

from collections.abc import Sequence
import json
import os
from pathlib import Path
import re
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FREQ_PATH = ROOT / "data" / "phrase-freq.json"

# (pattern, replacement, tag_name) —— 按先后顺序执行，保证自然口语且不破坏原意
ROBOTIC_RULES: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"您好[，,\s]*请问这边是"), "喂您好，是", "请问这边是"),
    (re.compile(r"请问这边是"), "是", "请问这边是"),
    (re.compile(r"请问你们这边是"), "是", "请问你们这边是"),
    (re.compile(r"我这边是"), "我是", "我这边是"),
    (re.compile(r"请问贵司|贵司|贵公司"), "你们", "贵司"),
    (re.compile(r"对应款"), "替换型号", "对应款"),
    (re.compile(r"不过先问一句[，,\s]*"), "", "不过先问一句"),
    (re.compile(r"[，,\s]*先不打扰您了[。！!，,\s]*"), "，", "先不打扰您了"),
    (re.compile(r"真人跟您沟通"), "语音选型助手跟您初筛", "真人跟您沟通"),
    (re.compile(r"(?:稍后)?用这个号加您(?:微信)?"), "让我同事用工作微信加您", "用这个号加您"),
    (re.compile(r"请问还有什么可以帮您[的吗？?。！!]*"), "", "客服反问腔"),
    (re.compile(r"好[的]?[，,\s]*我记一下[。，,\s]*"), "行，", "好我记一下"),
    (re.compile(r"烦请告知"), "麻烦说下", "烦请告知"),
    (re.compile(r"烦请您|烦请"), "麻烦", "烦请"),
    (re.compile(r"针对([^，。！？]{1,12})[，,]"), r"\1这块，", "针对"),
    (re.compile(r"以便进行后续|以便后续"), "方便后面", "以便后续"),
    (re.compile(r"请问您是否方便|请问现在方便"), "现在方便", "请问是否方便"),
    (re.compile(r"智能询价助手"), "采购小陈", "自爆机器头衔"),
)

# 云蝠基准 Task 1 领域拆分：上表里的采购业务专属规则（替换文案会注入
# 「替换型号 / 语音选型助手 / 工作微信 / 采购小陈」等采购业务词）。
# 判定键是规则标签；GENERIC / PROCUREMENT 从 ROBOTIC_RULES 按标签派生，
# 各自保持原相对顺序，ROBOTIC_RULES 本体的顺序与内容一个字都不动
# （默认 procurement 路径的替换次序与 hits 顺序因此与拆分前完全一致）。
PROCUREMENT_RULE_TAGS: frozenset[str] = frozenset(
    {"对应款", "真人跟您沟通", "用这个号加您", "自爆机器头衔"}
)
PROCUREMENT_ROBOTIC_RULES: tuple[tuple[re.Pattern[str], str, str], ...] = tuple(
    rule for rule in ROBOTIC_RULES if rule[2] in PROCUREMENT_RULE_TAGS
)

# 云蝠 Wave 1（Task 3）通用层专属清洗规则：只追加进 GENERIC_ROBOTIC_RULES，
# ROBOTIC_RULES 本体与 procurement 默认清洗路径一个字都不动。
# 1) 舞台说明括号剥离：中英文括号内是纯舞台动作词（停顿/笑/思考/沉默/挂断标记、
#    pause/laughs 等）时整段剥除；（含税）/（深圳）/(4070) 等业务括号不受影响。
_STAGE_DIRECTION_RE = re.compile(
    r"[（(]\s*(?:"
    r"停顿(?:片刻|一下|几秒|两秒|三秒)?|顿了顿|停一下"
    r"|沉默(?:片刻|一下|几秒|两秒|三秒)?|沉思|思考(?:片刻|一下|中)?|想了想|想一想|思索"
    r"|轻笑|微笑|苦笑|笑了笑|叹气|叹了口气|笑"
    r"|电话挂断|电话已挂断|电话已挂|通话已结束|通话结束|挂断电话|挂了电话|挂电话|挂断|电话挂了"
    r"|pauses?|pausing|laughs?|laughing|chuckles?|smiles?|sighs?|thinks?|thinking"
    r"|silence|clears? throat"
    r")\s*[）)]",
    re.IGNORECASE,
)
# 2) 换行规整：句末标点后的换行并入为空格，其余换行规整为自然逗号（TTS 不吃 \n）。
_NEWLINE_RE = re.compile(r"[ \t]*\r?\n+[ \t]*")
_SENTENCE_END_CHARS = "。！？；!?;."


def _normalize_newline(match: re.Match[str]) -> str:
    prev = match.string[match.start() - 1] if match.start() > 0 else ""
    return " " if prev in _SENTENCE_END_CHARS else "，"


# Wave 1 通用专属规则（替换值允许是函数，故元素类型放宽为 Any）。
WAVE1_GENERIC_ONLY_RULES: tuple[tuple[re.Pattern[str], Any, str], ...] = (
    (_STAGE_DIRECTION_RE, "", "舞台说明括号"),
    (_NEWLINE_RE, _normalize_newline, "换行规整"),
)
GENERIC_ROBOTIC_RULES: tuple[tuple[re.Pattern[str], Any, str], ...] = tuple(
    rule for rule in ROBOTIC_RULES if rule[2] not in PROCUREMENT_RULE_TAGS
) + WAVE1_GENERIC_ONLY_RULES

# 仅检测不盲目硬替的书面腔词（用于回归打分与跨通频次告警）
DETECT_ONLY_WORDS: tuple[str, ...] = (
    "首先",
    "其次",
    "此外",
    "综上所述",
    "总之",
    "进行确认",
    "相关事宜",
    "祝您生活愉快",
)


_WECHAT_ID_IN_CONTEXT_RE = re.compile(
    r"((?:微信号?|wx|WX|WeChat)\s*(?:是|为|叫|:|：)?\s*)([A-Za-z][A-Za-z0-9_\-]{4,24})"
)
_FABRICATED_PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d[\s\-]?\d{4}[\s\-]?\d{4})(?!\d)")
_HARDWARE_MODEL_RE = re.compile(
    r"^(?:RTX|GTX|A100|H100|H800|L40S?|FX\d|S7-\d|PLC|CPU|GPU|RAM|SSD|DDR\d|PCIe)",
    re.IGNORECASE,
)


def guard_fabricated_contact(
    text: str,
    *,
    colleague_wechat_id: str = "",
    allowed_numbers: Sequence[str] | None = None,
) -> tuple[str, list[str]]:
    """当未配置 colleague_wechat_id 时，0ms 拦截并剥离主脑编造的微信号与 11 位手机号。"""
    if not text or (colleague_wechat_id or "").strip():
        return text, []

    out = text
    hits: list[str] = []
    allowed = {
        re.sub(r"\D+", "", str(num))
        for num in (allowed_numbers or ())
        if num and re.sub(r"\D+", "", str(num))
    }

    def _replace_wechat_id(match: re.Match[str]) -> str:
        token = match.group(2)
        if _HARDWARE_MODEL_RE.match(token):
            return match.group(0)
        if "fabricated_wechat_id" not in hits:
            hits.append("fabricated_wechat_id")
        return "微信"

    out = _WECHAT_ID_IN_CONTEXT_RE.sub(_replace_wechat_id, out)

    def _replace_phone(match: re.Match[str]) -> str:
        digits = re.sub(r"\D+", "", match.group(1))
        if digits in allowed:
            return match.group(0)
        if "fabricated_phone_number" not in hits:
            hits.append("fabricated_phone_number")
        return ""

    out = _FABRICATED_PHONE_RE.sub(_replace_phone, out)
    if hits:
        out = re.sub(r"\s{2,}", " ", out)
        out = re.sub(r"[，,]{2,}", "，", out).strip()
    return out, hits


DEFAULT_CLEAN_MODE = "minimal"


def de_robotize_text(
    text: str,
    *,
    colleague_wechat_id: str | None = None,
    allowed_numbers: Sequence[str] | None = None,
    domain: str = "procurement",
    clean_mode: str | None = None,
) -> tuple[str, list[str]]:
    """0ms 纯净输出兜底，返回 (清洗后文本, 命中的标签列表)。

    2026-12-30 架构演进（热插拔 Markdown 底座替代旧口癖正则，见 docs/archive/legacy-robotic-regex-rules.md）：
    - 默认 ``clean_mode="minimal"``（可通过 ``VOICE_CLEAN_MODE`` 覆盖）：
      **零字词/口癖硬替换**，仅剥离括号舞台说明（如（停顿））与多余换行（WAVE1_GENERIC_ONLY_RULES），
      并保留 ``guard_fabricated_contact`` 防编造号码安全锁；
    - ``clean_mode="none"``：纯零正则模式，仅保留 ``guard_fabricated_contact``；
    - ``clean_mode="full"`` / ``"legacy"``：仅作历史归档兼容开关，不再默认启用。
    """
    if not text:
        return text, []
    mode = (clean_mode or os.getenv("VOICE_CLEAN_MODE") or DEFAULT_CLEAN_MODE).strip().lower()
    out = text
    hits: list[str] = []
    replaced = False
    if mode != "none":
        if mode == "minimal":
            active_rules = WAVE1_GENERIC_ONLY_RULES
        else:
            active_rules = GENERIC_ROBOTIC_RULES if domain == "generic" else ROBOTIC_RULES
        for pattern, repl, tag in active_rules:
            if pattern.search(out):
                out = pattern.sub(repl, out)
                hits.append(tag)
                replaced = True
        for word in DETECT_ONLY_WORDS:
            if word in out:
                hits.append(word)
    if colleague_wechat_id is not None:
        out, contact_hits = guard_fabricated_contact(
            out,
            colleague_wechat_id=colleague_wechat_id,
            allowed_numbers=allowed_numbers,
        )
        if contact_hits:
            hits.extend(contact_hits)
            replaced = True
    # 仅在发生机器腔替换时清理可能留下的多余/句首标点，避免流式单 chunk 里的自然逗号停顿被误剥离
    if replaced:
        out = re.sub(r"[，,]{2,}", "，", out)
        out = re.sub(r"^[，,]+", "", out).strip()
    return out, hits


# 流式替换用的触发词：这些字符串是机器人腔规则的开头，跨 chunk 截断时需暂扣尾巴。
_STREAM_TRIGGERS: tuple[str, ...] = (
    "您好，请问这边是",
    "请问这边是",
    "请问你们这边是",
    "我这边是",
    "请问还有什么可以帮您",
    "好我记一下",
    "烦请",
    "针对",
    "以便",
    "智能询价助手",
)

# 2-3 字高频禁词或红线短语：允许从 1 字精确前缀暂扣，彻底消除跨 chunk 漏网（如「贵|司」「对|应款」「真|人跟您沟通」）。
_SHORT_STREAM_TRIGGERS: tuple[tuple[str, int], ...] = (
    ("贵司", 1),
    ("贵公司", 1),
    ("请问贵司", 2),
    ("对应款", 1),
    ("不过先问一句", 1),
    ("先不打扰您了", 1),
    ("真人跟您沟通", 1),
    ("用这个号加您", 1),
    ("稍后用这个号加您", 1),
)


def holdback_length(text: str) -> int:
    """流式安全刷新点：返回需要暂扣的尾部长度（最长触发词前缀）。

    只在尾部可能被截断成半条机器人腔规则时暂扣，其余情况返回 0——不引入额外时延。
    普通长规则暂扣长度 ≥4 的前缀（避免「您好」等普通词被黏连）；
    对「贵司 / 对应款 / 真人跟您沟通 / 用这个号加您」等高频禁词按精确最小前缀暂扣。
    """
    best = 0
    for trigger in _STREAM_TRIGGERS:
        for k in range(4, len(trigger)):
            if text.endswith(trigger[:k]):
                best = max(best, k)
    for trigger, min_k in _SHORT_STREAM_TRIGGERS:
        for k in range(min_k, len(trigger)):
            if text.endswith(trigger[:k]):
                best = max(best, k)
    return best


def detect_robotic_hits(text: str) -> list[str]:
    """只检测不修改（用于评估原始 LLM 输出的机器人腔命中数）。"""
    if not text:
        return []
    hits: list[str] = []
    for pattern, _, tag in ROBOTIC_RULES:
        if pattern.search(text):
            hits.append(tag)
    for word in DETECT_ONLY_WORDS:
        if word in text:
            hits.append(word)
    return hits


def char_bigram_jaccard(a: str, b: str) -> float:
    """相邻两轮 AI 回复的字符二元组重合度（衡量自我复读）。"""
    clean_a = re.sub(r"\s+|[^\w\u4e00-\u9fff]", "", a or "")
    clean_b = re.sub(r"\s+|[^\w\u4e00-\u9fff]", "", b or "")
    if len(clean_a) < 2 or len(clean_b) < 2:
        return 0.0
    set_a = {clean_a[i : i + 2] for i in range(len(clean_a) - 1)}
    set_b = {clean_b[i : i + 2] for i in range(len(clean_b) - 1)}
    union = set_a | set_b
    return round(len(set_a & set_b) / len(union), 3) if union else 0.0


class PhraseFrequencyTracker:
    """跨通话统计高频机器人腔与固定句首口头禅（落盘 JSON）。"""

    def __init__(self, path: Path = DEFAULT_FREQ_PATH) -> None:
        self.path = path

    def _load(self) -> dict[str, Any]:
        try:
            if not self.path.exists():
                return {"total_turns": 0, "robotic_hits": {}, "openers_4char": {}}
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return {"total_turns": 0, "robotic_hits": {}, "openers_4char": {}}

    def record_turn(self, raw_text: str, hits: list[str] | None = None) -> None:
        clean = re.sub(r"^\s+", "", raw_text or "")
        if not clean:
            return
        data = self._load()
        data["total_turns"] = int(data.get("total_turns", 0)) + 1
        found = hits if hits is not None else detect_robotic_hits(clean)
        rh = data.setdefault("robotic_hits", {})
        for h in found:
            rh[h] = int(rh.get(h, 0)) + 1
        opener = re.sub(r"[^\w\u4e00-\u9fff]", "", clean)[:4]
        if len(opener) >= 3:
            op = data.setdefault("openers_4char", {})
            op[opener] = int(op.get(opener, 0)) + 1
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass


# ─────────────────────────────────────────────────────────────────────────────
# 单轮隐藏判读 `<r>...</r>` 流式剥离与防泄露清洗（原 stream_filter.py 并入本文件，
# 统一作为「输出流清洗」单模块，真机与文字评测共用）
# ─────────────────────────────────────────────────────────────────────────────

_READ_OPEN_TAG = "<r>"
_READ_CLOSE_TAG = "</r>"
MAX_READ_TAG_CHARS = 60
_FULL_READ_TAG_RE = re.compile(r"<r>(.*?)</r>", re.DOTALL)
_STRAY_READ_TAG_RE = re.compile(r"</?r>")


class TurnReadStreamFilter:
    """逐 chunk 流式剥离句首 `<r>...</r>` 隐藏判读段的状态机（0ms 首字直通 + 超长熔断）。"""

    def __init__(self, *, max_tag_chars: int = MAX_READ_TAG_CHARS) -> None:
        self.max_tag_chars = max_tag_chars
        self._state: str = "INIT"  # INIT | IN_TAG | PASSTHROUGH
        self._buf: str = ""
        self.read_note: str | None = None
        self.aborted: bool = False

    def feed(self, chunk: str) -> str:
        if not chunk:
            return ""
        if self._state == "PASSTHROUGH":
            return _STRAY_READ_TAG_RE.sub("", chunk)

        self._buf += chunk

        if self._state == "INIT":
            stripped = self._buf.lstrip()
            if not stripped:
                return ""
            if stripped.startswith(_READ_OPEN_TAG):
                self._state = "IN_TAG"
                self._buf = stripped[len(_READ_OPEN_TAG) :]
            elif _READ_OPEN_TAG.startswith(stripped):
                return ""
            else:
                out = _STRAY_READ_TAG_RE.sub("", self._buf)
                self._buf = ""
                self._state = "PASSTHROUGH"
                return out

        close_idx = self._buf.find(_READ_CLOSE_TAG)
        if close_idx != -1:
            note = self._buf[:close_idx].strip()
            self.read_note = note or None
            rest = self._buf[close_idx + len(_READ_CLOSE_TAG) :].lstrip(" \t\r\n")
            self._buf = ""
            self._state = "PASSTHROUGH"
            return _STRAY_READ_TAG_RE.sub("", rest)

        if len(self._buf) > self.max_tag_chars:
            self.aborted = True
            self.read_note = self._buf[: self.max_tag_chars].strip() or None
            self._buf = ""
            self._state = "PASSTHROUGH"
            return ""

        return ""

    def flush(self) -> str:
        if self._state == "INIT":
            out = _STRAY_READ_TAG_RE.sub("", self._buf)
            self._buf = ""
            self._state = "PASSTHROUGH"
            return out
        if self._state == "IN_TAG":
            if self._buf.strip() and self.read_note is None:
                self.read_note = self._buf.strip()[: self.max_tag_chars]
            self.aborted = True
            self._buf = ""
            self._state = "PASSTHROUGH"
            return ""
        return ""


def strip_turn_read_tag(text: str) -> tuple[str, str | None]:
    """整句剥离 `<r>...</r>` 隐藏判读段，返回 `(清洗后正文, read_note)`。"""
    if not text:
        return text, None
    flt = TurnReadStreamFilter()
    cleaned = flt.feed(text) + flt.flush()
    read_note = flt.read_note
    if "<r>" in cleaned or "</r>" in cleaned:
        m = _FULL_READ_TAG_RE.search(cleaned)
        if m and read_note is None:
            read_note = m.group(1).strip() or None
        cleaned = _FULL_READ_TAG_RE.sub("", cleaned)
        cleaned = _STRAY_READ_TAG_RE.sub("", cleaned)
    return cleaned.strip(), read_note
