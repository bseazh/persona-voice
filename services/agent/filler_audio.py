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
import re
import time
from pathlib import Path
from typing import Any, Callable

from livekit import rtc

from opening_audio import (
    CACHE_VERSION,
    engine_voice_signature,
    load_wav,
    pcm_to_frames,
    render_pcm,
    save_wav,
)

ROOT = Path(__file__).resolve().parents[2]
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
        val = float(os.getenv("VOICE_AUDIO_FILLER_DELAY_S", "0.18"))
    except ValueError:
        return 0.18
    return max(0.05, min(2.0, val))


def filler_cache_dir() -> Path:
    return Path(os.getenv("FILLER_AUDIO_CACHE_DIR") or DEFAULT_FILLER_CACHE_DIR)


def classify_filler_category(user_text: str) -> str:
    """Route callee utterance to ``price`` / ``long`` / ``general``."""
    clean = (user_text or "").strip()
    if _PRICE_HINT_RE.search(clean):
        return "price"
    if len(clean) >= 10:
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
