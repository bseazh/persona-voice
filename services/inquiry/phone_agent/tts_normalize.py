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

# Fixed GPU model vocabulary → digit-by-digit spoken form.
_MODEL_SPOKEN: dict[str, str] = {
    "4090": "四零九零",
    "4080": "四零八零",
    "4070": "四零七零",
    "5090": "五零九零",
    "5080": "五零八零",
}

# GPU model token: optional RTX/GTX prefix + the model code, not preceded by
# rent/price context within 4 chars (double guard; amounts never collide with
# the fixed vocabulary anyway).
_MODEL_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:RTX\s?|GTX\s?)?(4090|4080|4070|5090|5080)(?![0-9])"
)

# Rent/price context lookbehind: a digit directly priced is never a model code.
_PRICE_CONTEXT_RE = re.compile(r"(?:租|价|元|块|月租|半年租|年租|租金)[^\d]{0,4}$")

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
)


def normalize_for_tts(text: str) -> str:
    """Spoken-form rewrite for TTS input only; passthrough on empty/untouched."""
    if not text:
        return text
    out = text

    def _sub_model(match: re.Match[str]) -> str:
        # Double guard: skip when digits sit in a price context (…租 1100 / 1950 元).
        prefix = out[max(0, match.start() - 6) : match.start()]
        if _PRICE_CONTEXT_RE.search(prefix):
            return match.group(0)
        return _MODEL_SPOKEN[match.group(1)]

    out = _MODEL_RE.sub(_sub_model, out)

    for code, spoken in _LETTER_MODEL.items():
        out = re.sub(rf"(?<![A-Za-z0-9]){code}(?![0-9])", spoken, out)

    for pattern, replacement in _UNIT_RULES:
        out = pattern.sub(replacement, out)
    return out
