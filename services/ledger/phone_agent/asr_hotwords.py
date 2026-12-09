"""Rental-domain ASR hotwords and transcript normalization (T2.1).

Two layers, both brain-domain owned:

1. ``ASR_HOTWORDS`` — the vocabulary to feed an ASR engine's hotword/vocabulary
   parameter (e.g. dashscope ``phrase_id``).  Wiring it into the streaming ASR
   request lives in ``services/agent/qwen_streaming_stt.py`` (Main domain); we
   export the canonical list so the wiring is a one-line change on their side.

2. ``normalize_asr_text`` — post-transcript replacement table applied at the
   single user-utterance entry point (``PhoneSessionCore.apply_instant_turn``),
   so L1 text / L2 WebRTC / L3 SIP all share it.  It repairs the colloquial
   renderings streaming ASR produces for workstation-rental jargon
   (e.g. "四零七零" -> "4070"), 0-token and deterministic.
"""
from __future__ import annotations

import re

# Canonical rental jargon for the ASR engine hotword/vocabulary parameter.
ASR_HOTWORDS: tuple[str, ...] = (
    "4070",
    "4080",
    "4090",
    "5080",
    "7.68TB",
    "DDR5-5600",
    "含税",
    "未税",
    "押金",
    "专票",
    "一个月多少钱",
    "整机租赁",
    # M9-A · 工作站租赁品牌 / 平台 / 术语
    "联想",
    "浪潮",
    "华为",
    "华三",
    "H3C",
    "戴尔",
    "惠普",
    "易点云",
    "一点云",
    "A6000",
    "Xeon",
    "至强",
    "ECC",
    "工作站",
    "低配版",
    "高配版",
    "月租",
    "半年租",
    "年租",
    "现货",
    "供货时间",
    "上门售后",
)

# Ordered colloquial -> canonical replacement rules (applied top to bottom).
# Each rule enumerates the observed ASR renderings explicitly instead of a
# fuzzy numeric pattern, to avoid rewriting unrelated digit strings.
_NORMALIZATION_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    # GPU models: spaced digits, mixed digit/Chinese-numeral colloquial forms
    (re.compile(r"[4四]\s*[零〇0]\s*[7七]\s*[零〇0]"), "4070"),
    (re.compile(r"[4四]\s*[零〇0]\s*[8八]\s*[零〇0]"), "4080"),
    (re.compile(r"[4四]\s*[零〇0]\s*[9九]\s*[零〇0]"), "4090"),
    (re.compile(r"[5五]\s*[零〇0]\s*[8八]\s*[零〇0]"), "5080"),
    # Capacity: 七点六八T / 7点68t / 7.68 tb -> 7.68TB
    (re.compile(r"[7七]\s*(?:[点.]\s*[6六]\s*[8八])\s*[tT](?:[bB])?"), "7.68TB"),
    # Memory: ddr5 5600 / DDR五五六零零 -> DDR5-5600
    (re.compile(r"[dD][dD][rR]\s*[五5]\s*[-—]?\s*(?:5\s*6\s*0\s*0|[五六][\s零〇0]*[六六][\s零〇0]*[零〇0][\s零〇0]*[零〇0])"), "DDR5-5600"),
    # Common ASR homophones in this domain
    (re.compile(r"转票|妆票"), "专票"),
    (re.compile(r"压金|押沉"), "押金"),
    # M9-A · 品牌 / 平台 / 硬件同音纠偏（8kHz 电话高频错字）。
    # 「华山」在询价语境下不会出现（名山不入通话），独立词整词替换安全。
    (re.compile(r"朗潮|浪朝"), "浪潮"),
    (re.compile(r"带尔|代尔"), "戴尔"),
    (re.compile(r"会普|惠谱"), "惠普"),
    (re.compile(r"华山|滑三"), "华三"),
    (re.compile(r"志强"), "至强"),
    (re.compile(r"月组"), "月租"),
    # A6000：「a 6000 / A六千 / a六000」→ 规范大写型号。要求 a/A 紧邻数字或「六千」，
    # 前面不是字母数字，避免误伤普通数字串（如「6000 元」不受影响）。
    (re.compile(r"(?<![A-Za-z0-9])[aA]\s*[6六]\s*(?:[0零〇]{3}|千)"), "A6000"),
    # Xeon 志强混写 -> 至强（中文口径统一）
    (re.compile(r"[xX]eon"), "至强"),
    # Colloquial rent amounts spoken as Chinese numerals, only rewritten when
    # directly followed by a rent unit so unrelated numbers stay untouched (M5 A19).
    (re.compile(r"一\s*千\s*一(?=每?\s*个?\s*月|块|元)"), "1100"),
    (re.compile(r"一\s*千\s*二(?=每?\s*个?\s*月|块|元)"), "1200"),
    (re.compile(r"九\s*百\s*五(?=每?\s*个?\s*月|块|元)"), "950"),
)


def normalize_asr_text(text: str) -> str:
    """Repair colloquial ASR renderings of rental jargon; passthrough otherwise."""
    if not text:
        return text
    out = text
    for pattern, replacement in _NORMALIZATION_RULES:
        out = pattern.sub(replacement, out)
    return out
