"""TTS spoken-form normalization (M9-D task 3).

ONLY for text handed to speech synthesis — subtitles, transcripts and ledger
extraction must keep the original clean text. Pure & deterministic:

- GPU model codes are spoken digit-by-digit the way Chinese users say them
  ("RTX 4090" → "四零九零"), ONLY for the fixed GPU model vocabulary, so rent
  amounts like 1100 / 1950 / 2100 / 300 are never touched;
- English units / brand codes get natural spoken forms (TB→T, DDR5→DDR五, H3C→华三).
"""
from __future__ import annotations

import re

_DIGIT_ZH = str.maketrans("0123456789", "零一二三四五六七八九")

# 11 位手机号（支持 13712345678 / 137-1234-5678 / 137 1234 5678），按位念中文（「一三七…」）。
_FULL_MOBILE_RE = re.compile(
    r"(?<![A-Za-z0-9])(1[3-9]\d)[\s\-]?(\d{4})[\s\-]?(\d{4})(?![0-9])"
)
# 号码语境下的 3~10 位分段号（如「号码 137」「手机号1807735」），排除紧跟金额/数量单位。
_PHONE_CONTEXT_SEG_RE = re.compile(
    r"((?:手机号?|电话|号码|微信(?:号)?|联系(?:方式|电话)?|座机|分机)[是为：:\s]{0,3})(\d{3,10})(?![0-9])"
)
_NON_PHONE_UNIT_RE = re.compile(r"^\s*(?:元|块|人民币|RMB|台|个|月|年|天|小时|分钟|秒|G|GB|T|TB)", re.IGNORECASE)

# 屏蔽手机号（主脑会写 138****5678）→ 可见段逐位念、星号绝不进 TTS（2026-12-31）。
_MASKED_MOBILE_RE = re.compile(r"(?<![A-Za-z0-9])(1[3-9]\d)\*{2,4}(\d{3,4})(?![0-9])")

# 型号编号：字母开头段-数字（D-1200 / S7-1200 / BKT-D-1200）→ 数字逐位念（2026-12-31）。
# 纯数字开头（日期 2024-12-31）与裸数量（1200mm）不匹配，留给 TTS 自然读数。
_MODEL_CODE_HYPHEN_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9]{0,5})\s*-\s*(\d{2,6})(?![0-9])"
)

# Fixed GPU & workstation model vocabulary → digit-by-digit spoken form.
_MODEL_SPOKEN: dict[str, str] = {
    "5090": "五零九零",
    "5080": "五零八零",
    "5070": "五零七零",
    "4090": "四零九零",
    "4080": "四零八零",
    "4070": "四零七零",
    "4060": "四零六零",
    "3090": "三零九零",
    "3080": "三零八零",
    "3070": "三零七零",
    "3060": "三零六零",
    "3680": "三六八零",
    "5860": "五八六零",
    "7960": "七九六零",
}

# GPU model token: optional RTX/GTX prefix + the model code.
_MODEL_CODES = "|".join(_MODEL_SPOKEN)
_MODEL_RE = re.compile(
    rf"(?<![A-Za-z0-9])((?:RTX|GTX)\s?)?({_MODEL_CODES})(?![0-9])",
    re.IGNORECASE,
)

# Strict price-context guards for standalone GPU numbers (when no RTX/GTX prefix):
# - suffix starts with currency/billing unit ("4090元", "4070 块", "4080/月")
# - prefix ends with an explicit price label (NOT the bare verb "租", which
#   appears in "想租几台带 4070 和 4090 的" and previously caused 4070 to be skipped).
_PRICE_SUFFIX_RE = re.compile(r"^\s*(?:元|块|人民币|RMB|/月|一个月|一月)", re.IGNORECASE)
_PRICE_PREFIX_RE = re.compile(
    r"(?:月租|半年租|年租|租金|报价|单价|价格|总价|押金|费用|人民币|￥|¥)[是为约大概左右：:\s]{0,3}$"
)
_GPU_SUFFIX_RE = re.compile(r"^\s*(?:的|显卡|工作站|单卡|双卡|机器|低配|高配|级|和|或)")

_LETTER_MODEL: dict[str, str] = {
    "A6000": "A六千",
    "A100": "A一百",
    "H100": "H一百",
}

_UNIT_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(\d)\s*TB\b"), r"\1T"),
    (re.compile(r"(\d)\s*GB\b"), r"\1G"),
    (re.compile(r"\bDDR5\b"), "DDR五"),
    (re.compile(r"\bH3C\b"), "华三"),
    (re.compile(r"\bXeon\b", re.IGNORECASE), "至强"),
    # 兜底清洗任何残留英文拟声括号标签（如 (emm)/（emm）），防止被逐字母拼读成 e-m-m
    (re.compile(r"[（(]\s*(?:emm|um|uh|breath|chuckle|laughs|sighs)\s*[）)]", re.IGNORECASE), "嗯，"),
)


def normalize_for_tts(text: str) -> str:
    """Spoken-form rewrite for TTS input only; passthrough on empty/untouched."""
    if not text:
        return text
    out = text

    out = _FULL_MOBILE_RE.sub(
        lambda m: (m.group(1) + m.group(2) + m.group(3)).translate(_DIGIT_ZH),
        out,
    )

    def _sub_phone_seg(match: re.Match[str]) -> str:
        suffix = out[match.end() : match.end() + 6]
        if _NON_PHONE_UNIT_RE.search(suffix):
            return match.group(0)
        return match.group(1) + match.group(2).translate(_DIGIT_ZH)

    out = _PHONE_CONTEXT_SEG_RE.sub(_sub_phone_seg, out)

    out = _MASKED_MOBILE_RE.sub(
        lambda m: m.group(1).translate(_DIGIT_ZH) + "，" + m.group(2).translate(_DIGIT_ZH),
        out,
    )

    # 型号编号的数字逐位念：放在手机号/价格规则之后，字母段原样留给 TTS 拼读。
    out = _MODEL_CODE_HYPHEN_RE.sub(
        lambda m: m.group(1) + m.group(2).translate(_DIGIT_ZH),
        out,
    )

    def _sub_model(match: re.Match[str]) -> str:
        brand_prefix = match.group(1)
        code = match.group(2)
        if not brand_prefix:
            suffix = out[match.end() : match.end() + 6]
            if _PRICE_SUFFIX_RE.search(suffix):
                return match.group(0)
            prefix = out[max(0, match.start() - 8) : match.start()]
            if _PRICE_PREFIX_RE.search(prefix) and not _GPU_SUFFIX_RE.search(suffix):
                return match.group(0)
        return _MODEL_SPOKEN[code]

    out = _MODEL_RE.sub(_sub_model, out)

    for code, spoken in _LETTER_MODEL.items():
        out = re.sub(rf"(?<![A-Za-z0-9]){code}(?![0-9])", spoken, out)

    for pattern, replacement in _UNIT_RULES:
        out = pattern.sub(replacement, out)
    return out
