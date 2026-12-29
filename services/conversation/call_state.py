"""一通电话的唯一权威状态（CallState）与不可变接通配置（CallSettings）。

- ``CallSettings.from_env()``：接通时一次性读取所有回合相关环境变量，回合逻辑禁止裸读 ``os.getenv``。
- ``CallState``：所有影响主脑本轮决策与上下文的运行态字段统一收归此处（一种事实一个字段）：
  opening_delivered / hello_streak / interruption_streak / pending_trigger /
  silent_due / thinking_due / time_low_due / filler_count / repeat_guard /
  pending_attention / last_disposition / canned_played_this_turn /
  ending_requested / end_deadline。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Literal

from services.conversation.rules import (
    BACKCHANNEL_MAX_CHARS,
    BARGE_IN_GUARD_S,
    HISTORY_MAX_ITEMS,
    OPENING_LEAD_SILENCE_S,
    TEXT_FILLER_TIMEOUT_S,
    VAD_TIMEOUT_S,
)


def _env_flag(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes")


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class CallSettings:
    """接通时读一次、整通不变的配置（回合代码禁止直接读 os.getenv）。"""

    brain_led: bool = True
    decoupled: bool = True
    brain_led_audio: bool = True
    audio_watchdog: bool = True
    timeout_filler: bool = True
    timeout_filler_s: float = TEXT_FILLER_TIMEOUT_S
    history_max_items: int = HISTORY_MAX_ITEMS
    # <r> 隐藏判读标签开关：默认关闭（省 ~70ms 延迟并杜绝只吐 <r> 空正文；4 槽位白盒已完整记录决策），
    # 如需开启可设 VOICE_TURN_READ_TAG=1。
    enable_turn_read_tag: bool = False
    opening_lead_silence_s: float = OPENING_LEAD_SILENCE_S
    barge_in_guard_s: float = BARGE_IN_GUARD_S
    backchannel_max_chars: int = BACKCHANNEL_MAX_CHARS
    vad_timeout_s: float = VAD_TIMEOUT_S
    backchannel_enabled: bool = False

    @classmethod
    def from_env(cls) -> "CallSettings":
        return cls(
            brain_led=True,
            decoupled=True,
            brain_led_audio=_env_flag("VOICE_BRAIN_LED_AUDIO", "1"),
            audio_watchdog=_env_flag("VOICE_AUDIO_WATCHDOG", "1"),
            timeout_filler=_env_flag("VOICE_TIMEOUT_FILLER", "1"),
            timeout_filler_s=_env_float("VOICE_TIMEOUT_FILLER_S", TEXT_FILLER_TIMEOUT_S),
            history_max_items=_env_int("VOICE_HISTORY_MAX_ITEMS", HISTORY_MAX_ITEMS),
            enable_turn_read_tag=_env_flag("VOICE_TURN_READ_TAG", "0"),
            opening_lead_silence_s=_env_float("VOICE_OPENING_LEAD_SILENCE_S", OPENING_LEAD_SILENCE_S),
            barge_in_guard_s=_env_float("VOICE_BARGE_IN_GUARD_S", BARGE_IN_GUARD_S),
            backchannel_max_chars=_env_int("VOICE_BACKCHANNEL_MAX_CHARS", BACKCHANNEL_MAX_CHARS),
            vad_timeout_s=_env_float("VOICE_VAD_TIMEOUT_S", VAD_TIMEOUT_S),
            backchannel_enabled=_env_flag("VOICE_BACKCHANNEL_ENABLED", "0"),
        )


_FEMALE_MARKERS: tuple[str, ...] = ("女士", "小姐", "太太", "阿姨", "姐")
_MALE_MARKERS: tuple[str, ...] = ("先生", "大哥", "叔", "哥")
_SELF_INTRO_RE = re.compile(
    r"(?:叫我|我是|我叫)\s*([\u4e00-\u9fff]{1,2}(?:女士|小姐|太太|阿姨|先生|大哥))"
)

_CN_DIGIT_MAP: dict[str, str] = {
    "零": "0",
    "〇": "0",
    "一": "1",
    "幺": "1",
    "二": "2",
    "三": "3",
    "四": "4",
    "五": "5",
    "六": "6",
    "七": "7",
    "八": "8",
    "九": "9",
}
_CN_DIGIT_RUN_RE = re.compile(r"[零〇一幺二三四五六七八九]{2,}")
_NON_PHONE_UNIT_RE = re.compile(r"^\s*(?:块|元|万|千|百|台|个|月|年|天|周|小时|核|G|g|T|t|W|w|寸|米|%|折)")
_PHONE_CONTEXT_CUES: tuple[str, ...] = (
    "手机",
    "电话",
    "微信",
    "号码",
    "尾号",
    "加我",
    "记一下",
    "记下",
    "联系",
    "同号",
)
_DIGIT_GROUP_RE = re.compile(r"\d+(?:[\s\-—–,，、]+\d+)*")


def _normalize_spoken_phone_digits(text: str) -> str:
    return _CN_DIGIT_RUN_RE.sub(
        lambda m: "".join(_CN_DIGIT_MAP[ch] for ch in m.group(0)),
        text or "",
    )


def _extract_phone_digit_segments(text: str, *, continuing: bool) -> list[str]:
    """提取可能属于手机号报号的连续数字段，排除金额/数量/显卡型号等非号码数字。"""
    normalized = _normalize_spoken_phone_digits(text)
    has_phone_cue = any(cue in normalized for cue in _PHONE_CONTEXT_CUES)
    segments: list[str] = []
    for match in _DIGIT_GROUP_RE.finditer(normalized):
        raw_group = match.group(0)
        digits = re.sub(r"\D+", "", raw_group)
        if not digits:
            continue
        trailing = normalized[match.end() : match.end() + 4]
        if _NON_PHONE_UNIT_RE.match(trailing):
            continue
        if continuing:
            segments.append(digits)
        else:
            # 起始段必须以 1 开头且至少 3 位（如 180 / 13800 / 18077356789）；
            # 若整句较短纯报号或带有手机/微信语境则接纳。
            if digits.startswith("1") and len(digits) >= 3:
                non_digit_chars = re.sub(r"[\d\s\-—–,，、。！!？?]+", "", normalized)
                if has_phone_cue or len(non_digit_chars) <= 6 or len(digits) >= 7:
                    segments.append(digits)
    return segments


@dataclass(frozen=True)
class CallerProfile:
    """对方称呼与性别画像（高置信度才注入上下文，低置信度留空）。"""

    gender: Literal["male", "female", "unknown"] = "unknown"
    confidence: float = 0.0
    title_hint: str = ""


def _classify_title_gender(title: str) -> Literal["male", "female", "unknown"]:
    if any(marker in title for marker in _FEMALE_MARKERS):
        return "female"
    if any(marker in title for marker in _MALE_MARKERS):
        return "male"
    return "unknown"


def infer_caller_profile(lines: list[str], *, explicit_hint: str | None = None) -> CallerProfile:
    """根据显式称呼或自报家门推断 CallerProfile；模糊输入一律返回 unknown。"""
    if explicit_hint is not None:
        hint = explicit_hint.strip()
        if not hint:
            return CallerProfile()
        gender = _classify_title_gender(hint)
        confidence = 0.95 if gender != "unknown" else 0.5
        return CallerProfile(gender=gender, confidence=confidence, title_hint=hint)

    for line in lines:
        if not line:
            continue
        match = _SELF_INTRO_RE.search(line)
        if not match:
            continue
        title = match.group(1).strip()
        gender = _classify_title_gender(title)
        if gender != "unknown":
            return CallerProfile(gender=gender, confidence=0.9, title_hint=title)

    return CallerProfile()


@dataclass
class CallState:
    """一通电话里会影响「主脑这一轮怎么说」的唯一权威状态容器。"""

    settings: CallSettings = field(default_factory=CallSettings.from_env)
    opening_delivered: bool = False
    hello_streak: int = 0
    interruption_streak: int = 0
    # 代码为什么请主脑开口：silent / thinking / giveup / time_limit / operator_end，用完即清
    pending_trigger: str | None = None
    silent_due: bool = False
    thinking_due: bool = False
    time_low_due: bool = False
    ending_requested: bool = False
    end_deadline: float | None = None
    filler_count: int = 0
    repeat_guard: str | None = None
    pending_attention: str | None = None
    last_disposition: str | None = None
    canned_played_this_turn: bool = False
    caller_profile: CallerProfile = field(default_factory=CallerProfile)
    backchannel_count: int = 0
    tts_chars_total: int = 0
    tts_cost_cny_est: float = 0.0
    phone_digit_buffer: str = ""
    incomplete_phone: bool = False
    phone_digits_missing: int = 0
    phone_digits_completed: str = ""

    def update_phone_digits(self, user_text: str) -> bool:
        """跨轮累计对方分段报出的 11 位手机号，返回当前是否处于未报完状态。"""
        continuing = bool(self.phone_digit_buffer)
        segments = _extract_phone_digit_segments(user_text, continuing=continuing)
        if not segments:
            return self.incomplete_phone

        joined = "".join(segments)
        if continuing:
            if len(joined) >= 11 and joined.startswith("1"):
                buf = joined
            else:
                buf = self.phone_digit_buffer + joined
        else:
            buf = joined

        if buf.startswith("1"):
            if len(buf) < 11:
                self.phone_digit_buffer = buf
                self.incomplete_phone = True
                self.phone_digits_missing = 11 - len(buf)
            else:
                self.phone_digits_completed = buf[:11]
                self.phone_digit_buffer = ""
                self.incomplete_phone = False
                self.phone_digits_missing = 0
        return self.incomplete_phone

    def take_pending_trigger(self) -> str | None:
        trigger = self.pending_trigger
        self.pending_trigger = None
        return trigger

    def take_repeat_guard(self) -> str | None:
        """单次消费复读反例（Slot 4 · LineEvent）：读出即清空，只对下一轮生效。"""
        guard = self.repeat_guard
        self.repeat_guard = None
        return guard

    def take_pending_attention(self) -> str | None:
        """单次消费技能注意力提醒（Slot 4 · LineEvent）：读出即清空，只对当轮生效。"""
        note = self.pending_attention
        self.pending_attention = None
        return note

    def consume_watchdog_due(self) -> tuple[bool, bool]:
        """单次消费静音/思考看门狗标志，返回 (silent_due, thinking_due)。"""
        s, t = self.silent_due, self.thinking_due
        self.silent_due = False
        self.thinking_due = False
        return s, t
