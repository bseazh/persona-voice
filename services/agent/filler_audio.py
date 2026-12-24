"""0ms pre-cached PCM vocal filler pool (R5).

Reuses the exact same MiniMax voice/speed/volume signature and isolated
``SharedSession`` renderer as ``opening_audio.py`` so every filler clip
(``哦。`` / ``嗯嗯。`` / ``嗯。`` / ``哎。``) plays in 0ms from memory with
zero timbre discontinuity.

Routing categories:
- ``price``   : callee mentioned digits or price/quote keywords → ["哦。"]
- ``long``    : callee spoke ≥10 chars → ["嗯嗯。"]
- ``general`` : default light transition → ["嗯。", "哎。"]

Anti-repeat guarantee:
- Tracks ``last_filler_id`` so two consecutive turns never play the same clip.
- Controlled by ``VOICE_AUDIO_FILLER`` (default ``1``; set ``0`` to disable)
  and ``VOICE_AUDIO_FILLER_DELAY_S`` (default ``0.18`` seconds).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable

try:
    from livekit import rtc  # type: ignore
except ImportError:  # pragma: no cover - allows pure-Python SkillAudioVariantPool usage in CI
    rtc = None  # type: ignore

try:
    from opening_audio import (
        CACHE_VERSION,
        engine_voice_signature,
        load_wav,
        pcm_to_frames,
        render_pcm,
        save_wav,
    )
except ImportError:
    try:
        from .opening_audio import (  # type: ignore
            CACHE_VERSION,
            engine_voice_signature,
            load_wav,
            pcm_to_frames,
            render_pcm,
            save_wav,
        )
    except ImportError:  # pragma: no cover - allows pure-Python SkillAudioVariantPool import
        CACHE_VERSION = ""  # type: ignore
        engine_voice_signature = None  # type: ignore
        load_wav = None  # type: ignore
        pcm_to_frames = None  # type: ignore
        render_pcm = None  # type: ignore
        save_wav = None  # type: ignore

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Phase 1（FR-006）：垫音阈值统一从规则清单读取（R-11/R-12）。
from services.conversation.rules import (  # noqa: E402
    AUDIO_FILLER_DELAY_S,
    AUDIO_FILLER_LONG_MIN_CHARS,
    AUDIO_FILLER_MAX_MS,
)

DEFAULT_FILLER_CACHE_DIR = ROOT / "data" / "filler-cache"

DEFAULT_FILLER_CACHE_DIR = ROOT / "data" / "filler-cache"

# 纯中文极短自然过渡词（0.25–0.40s）；严禁英文 emmm 或冗长「我看看啊」。
FILLER_SPECS: dict[str, list[tuple[str, str]]] = {
    "price": [("price_oh", "哦。")],
    "long": [("long_enen", "嗯嗯。")],
    "general": [("gen_en", "嗯。"), ("gen_ai", "哎。")],
}

_PRICE_HINT_RE = re.compile(r"[\d一二两三四五六七八九十百千万]|块|元|押金|月租|租金|含税|报价|价位")


def filler_enabled() -> bool:
    return os.getenv("VOICE_AUDIO_FILLER", "1").strip().lower() not in ("0", "false", "off", "no")


def filler_delay_seconds() -> float:
    try:
        val = float(os.getenv("VOICE_AUDIO_FILLER_DELAY_S", str(AUDIO_FILLER_DELAY_S)))
    except ValueError:
        return AUDIO_FILLER_DELAY_S
    return max(0.05, min(2.0, val))


def filler_cache_dir() -> Path:
    return Path(os.getenv("FILLER_AUDIO_CACHE_DIR") or DEFAULT_FILLER_CACHE_DIR)


def trim_trailing_silence(pcm: bytes, sample_rate: int, *, tail_ratio: float = 0.12, keep_tail_ms: int = 120) -> bytes:
    """裁掉 TTS 渲染的尾部静音/鼻音拖尾（10ms 窗 + 相对峰值阈值）。

    「嗯。」类鼻音拖尾能量是渐变的，绝对阈值裁不动（实测 1671ms 没法裁）；
    改用相对峰值：阈值 = max(120, 全局峰值 × tail_ratio)，从尾部倒扫最后一个
    超阈窗，保留 keep_tail_ms 余量。
    """
    width = 2  # int16
    total = len(pcm) // width
    if total == 0 or sample_rate <= 0:
        return pcm
    win = max(1, sample_rate // 100)  # 10ms
    peaks: list[int] = []
    for start in range(0, total, win):
        seg = pcm[start * width:(start + win) * width]
        peak = 0
        for off in range(0, len(seg) - 1, 2):
            v = int.from_bytes(seg[off:off + 2], "little", signed=True)
            if abs(v) > peak:
                peak = abs(v)
        peaks.append(peak)
    global_peak = max(peaks) if peaks else 0
    threshold = max(120, int(global_peak * tail_ratio))
    last_active_end = -1
    for idx in range(len(peaks) - 1, -1, -1):
        if peaks[idx] > threshold:
            last_active_end = min(total, (idx + 1) * win)
            break
    if last_active_end <= 0:
        return pcm  # 全静音（异常渲染）：原样返回，交由上层兜底
    keep = min(total, last_active_end + int(sample_rate * keep_tail_ms / 1000))
    return cap_duration(pcm[:keep * width], sample_rate)


def cap_duration(pcm: bytes, sample_rate: int, *, max_ms: int | None = None, fade_ms: int = 20) -> bytes:
    """硬上限截断（鼻音长尾裁不动时兜底）+ 尾部 20ms 线性淡出防爆音。"""
    max_ms = max_ms if max_ms is not None else int(os.getenv("FILLER_AUDIO_MAX_MS", str(AUDIO_FILLER_MAX_MS)))
    width = 2
    max_samples = int(sample_rate * max_ms / 1000)
    total = len(pcm) // width
    if total <= max_samples:
        return pcm
    out = bytearray(pcm[:max_samples * width])
    fade = max(1, int(sample_rate * fade_ms / 1000))
    for i in range(max(0, max_samples - fade), max_samples):
        factor = 1 - (i - (max_samples - fade)) / max(1, fade)
        v = int.from_bytes(out[i * width:i * width + 2], "little", signed=True)
        v = int(v * factor)
        out[i * width:i * width + 2] = max(-32768, min(32767, v)).to_bytes(2, "little", signed=True)
    return bytes(out)


def classify_filler_category(user_text: str) -> str:
    """Route callee utterance to ``price`` / ``long`` / ``general``."""
    clean = (user_text or "").strip()
    if _PRICE_HINT_RE.search(clean):
        return "price"
    if len(clean) >= AUDIO_FILLER_LONG_MIN_CHARS:
        return "long"
    return "general"


def filler_cache_key(tts, filler_id: str, text: str) -> str:
    payload = json.dumps(
        {"v": CACHE_VERSION, "sig": engine_voice_signature(tts), "id": filler_id, "text": text},
        ensure_ascii=False,
        sort_keys=True,
    )
    return f"{filler_id}_{hashlib.sha1(payload.encode('utf-8')).hexdigest()[:16]}"


class FillerAudioPool:
    """Pre-warmed in-memory PCM vocal filler pool with semantic routing & anti-repeat."""

    def __init__(
        self,
        tts,
        *,
        audit: Callable[[str, dict[str, Any]], None] | None = None,
        cache_dir: Path | None = None,
    ) -> None:
        self._tts = tts
        self._audit = audit
        self._cache_dir = cache_dir or filler_cache_dir()
        self.enabled = tts is not None and filler_enabled()
        self._sample_rate = int(engine_voice_signature(tts)["sample_rate"] or 0) if self.enabled else 0
        if self._sample_rate <= 0:
            self.enabled = False
        self._clips: dict[str, tuple[str, list[rtc.AudioFrame]]] = {}
        self._task: asyncio.Task[None] | None = None
        self._last_filler_id: str | None = None

    def start(self) -> None:
        """Kick off background disk-load / TTS-render for all filler clips."""
        if not self.enabled or self._task is not None:
            return
        self._task = asyncio.create_task(self._prepare_all())

    async def _prepare_one(self, filler_id: str, text: str) -> str:
        key = filler_cache_key(self._tts, filler_id, text)
        path = self._cache_dir / f"{key}.wav"
        pcm = load_wav(path, self._sample_rate)
        source = "disk"
        if pcm is None:
            pcm = await render_pcm(self._tts, text)
            source = "rendered"
            try:
                save_wav(path, pcm, self._sample_rate)
            except OSError:
                pass
        pcm = trim_trailing_silence(pcm, self._sample_rate)  # R5 审查修复：裁尾静音
        pcm = cap_duration(pcm, self._sample_rate)  # R5 审查修复：420ms 硬顶（鼻音长尾相对阈值裁不动）
        self._clips[filler_id] = (text, pcm_to_frames(pcm, self._sample_rate))
        return source

    async def _prepare_all(self) -> None:
        started = time.monotonic()
        sources: dict[str, str] = {}
        items = [(fid, txt) for specs in FILLER_SPECS.values() for fid, txt in specs]
        for filler_id, text in items:
            try:
                sources[filler_id] = await self._prepare_one(filler_id, text)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                sources[filler_id] = f"failed:{type(exc).__name__}"
        if self._audit is not None:
            try:
                self._audit("filler_audio_pool", {
                    "ready_count": len(self._clips),
                    "total": len(items),
                    "sources": sources,
                    "prepare_ms": round((time.monotonic() - started) * 1000, 1),
                })
            except Exception:
                pass

    @property
    def ready_count(self) -> int:
        return len(self._clips)

    def pick(self, user_text: str) -> tuple[str, str, list[rtc.AudioFrame]] | None:
        """Return ``(filler_id, text, frames)`` or None if disabled/not ready.

        Never repeats ``self._last_filler_id`` on consecutive calls when any
        alternative clip is ready.
        """
        if not self.enabled or not self._clips:
            return None
        category = classify_filler_category(user_text)
        preferred = [fid for fid, _ in FILLER_SPECS.get(category, []) if fid in self._clips]
        fallback = [
            fid
            for cat in ("general", "price", "long")
            if cat != category
            for fid, _ in FILLER_SPECS.get(cat, [])
            if fid in self._clips
        ]
        ordered = preferred + fallback
        chosen_id = next((fid for fid in ordered if fid != self._last_filler_id), None)
        if chosen_id is None and ordered:
            chosen_id = ordered[0]
        if chosen_id is None:
            return None
        self._last_filler_id = chosen_id
        text, frames = self._clips[chosen_id]
        return chosen_id, text, list(frames)


class SkillAudioVariantPool:
    """Per-skill pre/post audio variant pool capped at 100 entries with anti-repeat."""

    def __init__(
        self,
        variants: list[str],
        *,
        max_variants: int = 100,
    ) -> None:
        limit = max(1, min(100, int(max_variants)))
        cleaned = [str(v).strip() for v in (variants or []) if str(v).strip()]
        self.variants: list[str] = cleaned[:limit]
        self._last_item: str | None = None
        self._rng = random.Random()

    def pick_next(self) -> str | None:
        """Pick one audio variant; never repeats adjacent items when len >= 2."""
        if not self.variants:
            return None
        if len(self.variants) == 1:
            self._last_item = self.variants[0]
            return self.variants[0]
        candidates = [v for v in self.variants if v != self._last_item]
        if not candidates:
            candidates = self.variants
        chosen = self._rng.choice(candidates)
        self._last_item = chosen
        return chosen
