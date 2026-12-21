"""双通道 DTMF 发键器：支持 LiveKit RFC 4733 与带内双音多频（ITU-T Q.23 Inband PCM）。

设计原则：
- 通过环境变量 ``VOICE_DTMF_MODE`` 选择 ``rfc4733``（默认）或 ``inband``；
- 严禁同时双发（防止运营商收到重复按键如 ``2`` 变 ``22``）；
- 纯标准库实现 ITU-T Q.23 双音多频波形合成，零额外依赖。
"""
from __future__ import annotations

import asyncio
import math
import os
import struct
from typing import Any

from services.conversation.ivr import VALID_DTMF_RE, normalize_digits

# ITU-T Q.23 标准 DTMF 频点表 (低频行 Hz, 高频列 Hz)
DTMF_FREQS: dict[str, tuple[float, float]] = {
    "1": (697.0, 1209.0), "2": (697.0, 1336.0), "3": (697.0, 1477.0),
    "4": (770.0, 1209.0), "5": (770.0, 1336.0), "6": (770.0, 1477.0),
    "7": (852.0, 1209.0), "8": (852.0, 1336.0), "9": (852.0, 1477.0),
    "*": (941.0, 1209.0), "0": (941.0, 1336.0), "#": (941.0, 1477.0),
}

# RFC 4733 事件码
DTMF_RFC4733_CODES: dict[str, int] = {
    "0": 0, "1": 1, "2": 2, "3": 3, "4": 4,
    "5": 5, "6": 6, "7": 7, "8": 8, "9": 9,
    "*": 10, "#": 11,
}


def resolve_dtmf_mode(mode: str | None = None) -> str:
    """解析发键模式：仅允许 rfc4733 或 inband，默认 rfc4733。"""
    val = (mode or os.getenv("VOICE_DTMF_MODE", "rfc4733")).strip().lower()
    return "inband" if val == "inband" else "rfc4733"


def synthesize_dtmf_pcm(
    raw_digits: str,
    *,
    sample_rate: int = 16000,
    tone_ms: int = 160,
    gap_ms: int = 120,
    amplitude: float = 0.35,
) -> bytes:
    """合成 ITU-T Q.23 16-bit signed mono PCM 双音多频音频字节流。"""
    digits = normalize_digits(raw_digits)
    if not VALID_DTMF_RE.fullmatch(digits):
        raise ValueError(f"invalid DTMF digits: {raw_digits!r}")

    tone_samples = int(sample_rate * tone_ms / 1000)
    gap_samples = int(sample_rate * gap_ms / 1000)
    fade_samples = min(int(sample_rate * 0.005), tone_samples // 4)  # 5ms 淡入淡出防爆音
    scale = max(0.05, min(0.85, float(amplitude))) * 32767.0 * 0.5
    silence = b"\x00\x00" * gap_samples

    chunks: list[bytes] = []
    for idx, ch in enumerate(digits):
        f_low, f_high = DTMF_FREQS[ch]
        buf = bytearray(tone_samples * 2)
        for n in range(tone_samples):
            t = n / sample_rate
            env = 1.0
            if fade_samples > 0:
                if n < fade_samples:
                    env = n / fade_samples
                elif n >= tone_samples - fade_samples:
                    env = (tone_samples - 1 - n) / fade_samples
            val = (math.sin(2.0 * math.pi * f_low * t) + math.sin(2.0 * math.pi * f_high * t)) * scale * env
            sample = max(-32767, min(32767, int(round(val))))
            struct.pack_into("<h", buf, n * 2, sample)
        chunks.append(bytes(buf))
        if idx < len(digits) - 1:
            chunks.append(silence)
    return b"".join(chunks)


async def send_dtmf_digits(
    room: Any,
    raw_digits: str,
    *,
    mode: str | None = None,
    inter_digit_delay_s: float = 0.25,
) -> dict[str, Any]:
    """通过 LiveKit 房间发送 DTMF 按键（rfc4733 或 inband 二选一）。"""
    digits = normalize_digits(raw_digits)
    if not VALID_DTMF_RE.fullmatch(digits):
        raise ValueError(f"invalid DTMF digits: {raw_digits!r}")

    chosen = resolve_dtmf_mode(mode)
    participant = getattr(room, "local_participant", None)
    if participant is None:
        return {"ok": False, "mode": chosen, "digits": digits, "error": "no_local_participant"}

    if chosen == "rfc4733":
        for idx, ch in enumerate(digits):
            code = DTMF_RFC4733_CODES[ch]
            await participant.publish_dtmf(code=code, digit=ch)
            if idx < len(digits) - 1:
                await asyncio.sleep(inter_digit_delay_s)
        return {"ok": True, "mode": "rfc4733", "digits": digits}

    # inband：按 20ms 帧推送 16kHz PCM 到独立音频轨（播完即反发布）
    from livekit import rtc

    sample_rate = 16000
    pcm = synthesize_dtmf_pcm(digits, sample_rate=sample_rate)
    source = rtc.AudioSource(sample_rate, 1)
    track = rtc.LocalAudioTrack.create_audio_track("dtmf-inband", source)
    pub = await participant.publish_track(track)
    try:
        await asyncio.sleep(0.08)  # 等待对端订阅音轨就绪
        frame_samples = sample_rate // 50  # 20ms = 320 samples
        frame_bytes = frame_samples * 2
        for offset in range(0, len(pcm), frame_bytes):
            chunk = pcm[offset : offset + frame_bytes]
            if len(chunk) < frame_bytes:
                chunk = chunk + b"\x00" * (frame_bytes - len(chunk))
            frame = rtc.AudioFrame(
                data=chunk,
                sample_rate=sample_rate,
                num_channels=1,
                samples_per_channel=frame_samples,
            )
            await source.capture_frame(frame)
        await asyncio.sleep(0.12)
    finally:
        sid = getattr(pub, "sid", None)
        if sid:
            try:
                await participant.unpublish_track(sid)
            except Exception:
                pass
    return {"ok": True, "mode": "inband", "digits": digits, "pcm_bytes": len(pcm)}
