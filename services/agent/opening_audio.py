"""Pre-rendered opening audio: 0 ms TTFB + stable pronunciation (M9-G task 3).

The fixed opening line (``session.say(v2_opening, allow_interruptions=False)``)
used to go through live MiniMax synthesis on every call: first-audio latency
(~0.5-0.9 s) plus provider-side prosody variance. This module renders the SAME
spoken text through the SAME voice / model / speed once, caches it as a 16-bit
mono WAV keyed by hash(text + voice params), and replays it as an
``AsyncIterable[rtc.AudioFrame]`` via ``session.say(text, audio=...)``.

- disk cache hit → frames available instantly, no TTS connection at all
- miss           → render starts at job entry (during ring time) through an
                   ISOLATED bidi session (never the per-call shared TTS
                   session), awaited right before the opening with a short
                   timeout; on timeout the caller falls back to live
                   ``session.say(text)`` while the render keeps filling the
                   cache for the next call
- env ``OPENING_AUDIO_CACHE=0`` disables the layer (A/B against live TTS)
- env ``OPENING_AUDIO_CACHE_DIR`` overrides the cache directory

Only audio is cached; the opening TEXT still goes through ``add_to_chat_ctx``
so the LLM sees it in history exactly as before.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
import time
import wave
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from livekit import rtc

from minimax_tts import SharedSession, _spoken

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.conversation.rules import OPENING_LEAD_SILENCE_S  # noqa: E402

CACHE_VERSION = 1
FRAME_MS = 20
DEFAULT_CACHE_DIR = ROOT / "data" / "opening-cache"
MAX_LEAD_SILENCE_S = 3.0


def _parse_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None
    return None


def resolve_opening_lead_silence_s(
    skill_overrides: dict[str, dict[str, Any]] | None = None,
    default_s: float | None = None,
) -> float:
    """Resolve opening lead silence seconds, clamped to [0.0, 3.0].

    Precedence:
      1. skill_overrides["opening"]["lead_silence_s"]
      2. skill_overrides["opening_lead_silence_s"]
      3. default_s (explicit caller override)
      4. env VOICE_OPENING_LEAD_SILENCE_S
      5. OPENING_LEAD_SILENCE_S (0.8s)
    """
    resolved: float | None = None
    if isinstance(skill_overrides, dict):
        opening_cfg = skill_overrides.get("opening")
        if isinstance(opening_cfg, dict):
            resolved = _parse_float(opening_cfg.get("lead_silence_s"))
        if resolved is None:
            raw_top = skill_overrides.get("opening_lead_silence_s")
            if isinstance(raw_top, dict):
                resolved = _parse_float(raw_top.get("lead_silence_s"))
            else:
                resolved = _parse_float(raw_top)
    if resolved is None:
        resolved = _parse_float(default_s)
    if resolved is None:
        resolved = _parse_float(os.getenv("VOICE_OPENING_LEAD_SILENCE_S"))
    if resolved is None:
        resolved = float(OPENING_LEAD_SILENCE_S)
    return max(0.0, min(MAX_LEAD_SILENCE_S, resolved))


def prepend_lead_silence(pcm: bytes, sample_rate: int, lead_silence_s: float) -> bytes:
    """Prepend 16-bit mono zero PCM silence before voiced opening audio."""
    if sample_rate <= 0 or lead_silence_s <= 0.0:
        return pcm
    silent_samples = int(round(sample_rate * max(0.0, lead_silence_s)))
    if silent_samples <= 0:
        return pcm
    return (b"\x00" * (silent_samples * 2)) + pcm


def cache_enabled() -> bool:
    return os.getenv("OPENING_AUDIO_CACHE", "1").strip().lower() not in ("0", "false", "off", "no")


def cache_dir() -> Path:
    return Path(os.getenv("OPENING_AUDIO_CACHE_DIR") or DEFAULT_CACHE_DIR)


def engine_voice_signature(tts) -> dict[str, Any]:
    """Every TTS parameter that changes the audio; a change invalidates the cache."""
    def _get(name: str) -> Any:
        try:
            return getattr(tts, name)
        except Exception:
            return None

    return {
        "v": CACHE_VERSION,
        "provider": _get("provider"),
        "model": _get("model"),
        "voice": _get("tts_voice") or _get("voice"),
        "speed": _get("speech_rate"),
        "sample_rate": _get("sample_rate") or _get("pcm_sample_rate"),
        "language_boost": _get("language_boost"),
        "volume": _get("volume"),
        "pitch": _get("pitch"),
    }


def opening_cache_key(tts, text: str) -> tuple[str, str]:
    """(cache key, spoken text). Keyed on the TTS-normalized text + voice params."""
    spoken = _spoken(text)
    payload = json.dumps(
        {"sig": engine_voice_signature(tts), "text": spoken},
        ensure_ascii=False, sort_keys=True,
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:32], spoken


def wav_path(key: str) -> Path:
    return cache_dir() / f"{key}.wav"


def save_wav(path: Path, pcm: bytes, sample_rate: int) -> None:
    """Atomic write so a crash mid-render never leaves a half WAV that loads."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with wave.open(str(tmp), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(sample_rate)
        out.writeframes(pcm)
    os.replace(tmp, path)


def load_wav(path: Path, sample_rate: int) -> bytes | None:
    """PCM16 mono bytes, or None when missing / wrong format / empty."""
    try:
        with wave.open(str(path), "rb") as src:
            if src.getnchannels() != 1 or src.getsampwidth() != 2 or src.getframerate() != sample_rate:
                return None
            pcm = src.readframes(src.getnframes())
    except (OSError, EOFError, wave.Error):
        return None
    return pcm if pcm else None


def pcm_to_frames(pcm: bytes, sample_rate: int, frame_ms: int = FRAME_MS) -> list[rtc.AudioFrame]:
    samples_per_channel = max(1, int(sample_rate * frame_ms / 1000))
    bytes_per_frame = samples_per_channel * 2
    frames: list[rtc.AudioFrame] = []
    for offset in range(0, len(pcm), bytes_per_frame):
        chunk = pcm[offset : offset + bytes_per_frame]
        if len(chunk) % 2:
            chunk = chunk[:-1]
        if not chunk:
            break
        frames.append(rtc.AudioFrame(
            data=chunk, sample_rate=sample_rate, num_channels=1,
            samples_per_channel=len(chunk) // 2,
        ))
    return frames


async def frames_iterator(frames: list[rtc.AudioFrame]) -> AsyncIterator[rtc.AudioFrame]:
    for frame in frames:
        yield frame


class _Collector:
    """SharedSession sink that accumulates raw PCM bytes."""

    def __init__(self) -> None:
        self.chunks: list[bytes] = []

    def push(self, frame: bytes) -> None:
        self.chunks.append(frame)

    @property
    def pcm(self) -> bytes:
        return b"".join(self.chunks)


async def render_pcm(tts, spoken: str) -> bytes:
    """Synthesize once through an isolated SharedSession (own WS, own task_start)."""
    session = SharedSession(tts)
    sink = _Collector()
    try:
        await session.ensure()
        session.set_sink(sink)
        await session.continue_text(spoken)
        await session.flush()
        pcm = sink.pcm
        if not pcm:
            raise RuntimeError("opening_render_empty")
        return pcm
    finally:
        await session.finish()


class OpeningAudio:
    """Start early (ring time), await late (right before ``session.say``)."""

    def __init__(
        self,
        tts,
        text: str,
        *,
        audit: Callable[[str, dict[str, Any]], None] | None = None,
        lead_silence_s: float | None = None,
    ) -> None:
        self._audit = audit
        self.enabled = tts is not None and bool((text or "").strip()) and cache_enabled()
        self._tts = tts
        self._key, self._spoken = opening_cache_key(tts, text) if self.enabled else ("", "")
        self._sample_rate = int(engine_voice_signature(tts)["sample_rate"] or 0) if self.enabled else 0
        self._lead_silence_s = resolve_opening_lead_silence_s(default_s=lead_silence_s)
        if self._sample_rate <= 0:
            self.enabled = False
        self._frames: list[rtc.AudioFrame] | None = None
        self._task: asyncio.Task[None] | None = None
        self.source: str | None = None  # "disk" | "rendered" | "failed" | "none"

    def start(self) -> None:
        """Kick off cache load / rendering. Idempotent; no-op when disabled."""
        if not self.enabled or self._task is not None:
            return
        self._task = asyncio.create_task(self._prepare())

    async def _prepare(self) -> None:
        started = time.monotonic()
        path = wav_path(self._key)
        pcm: bytes | None
        try:
            pcm = load_wav(path, self._sample_rate)
            source = "disk"
            if pcm is None:
                pcm = await render_pcm(self._tts, self._spoken)
                source = "rendered"
                try:
                    save_wav(path, pcm, self._sample_rate)
                except OSError:
                    pass  # cache dir unwritable: still usable in memory
            padded = prepend_lead_silence(pcm, self._sample_rate, self._lead_silence_s)
            self._frames = pcm_to_frames(padded, self._sample_rate)
            self.source = source
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._frames = None
            self.source = "failed"
            self._emit({"source": "failed", "error_type": type(exc).__name__})
            return
        self._emit({
            "source": source,
            "prepare_ms": round((time.monotonic() - started) * 1000, 1),
            "duration_s": round(len(pcm) / 2 / self._sample_rate, 2),
            "lead_silence_s": round(self._lead_silence_s, 3),
        })

    def _emit(self, payload: dict[str, Any]) -> None:
        if self._audit is None:
            return
        try:
            self._audit("opening_audio", payload)  # numbers / enum only, never text
        except Exception:
            pass

    @property
    def ready(self) -> bool:
        return self._frames is not None

    async def frames(self, timeout: float = 1.0) -> AsyncIterator[rtc.AudioFrame] | None:
        """Cached frames now; else wait up to ``timeout``. None → use live TTS.

        The render task is shielded: a timeout must NOT cancel it, it keeps
        filling the disk cache for the next call.
        """
        if not self.enabled:
            return None
        if self._frames is None and self._task is not None:
            try:
                await asyncio.wait_for(asyncio.shield(self._task), timeout)
            except (asyncio.TimeoutError, Exception):
                pass
        if not self._frames:
            return None
        return frames_iterator(list(self._frames))
