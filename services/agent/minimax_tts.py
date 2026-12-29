"""MiniMax bidi streaming TTS (t2a_v2_bidi) for the pipeline voice route.

Ported from the production-verified chain in cv-engine
(inference/plugins/tts/minimax_tts_plugin.py): LLM text chunks go out over a
bidirectional WebSocket at any granularity, the server buffers sentences and
streams hex PCM back. First audio block lands in 0.5-0.9s in production —
REST round-trips are strictly forbidden on this route.

Session architecture (2026-11-19): ONE bidi WebSocket + one synthesis session
per CALL, shared by all reply turns. Per-turn connections hit the account's
~5-6 connections/minute 1002 RPM ceiling mid-conversation and killed calls.
The bidi protocol's task_flush exists exactly for this: flush the tail at the
end of each reply WITHOUT ending the session; task_cancel stops generation on
barge-in; task_finish runs once when the call ends.

Interruption (barge-in) contract with livekit-agents: AgentSession cancels
this stream's task; we task_cancel the shared session (generation stops, no
further frames for the dead reply) and the SDK clears the playback buffer.

Latency audit events (elapsed ms, no text content): tts_connect_ms,
tts_stream_done, tts_interrupted_ms. Speech rate defaults to 1.0 (baseline;
do not raise for the phone route).
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import logging
import math
import os
import time
import uuid

import re

import websockets
from livekit.agents import APIConnectionError, DEFAULT_API_CONNECT_OPTIONS, tts

logger = logging.getLogger("minimax-tts")

# The CN API guide prescribes client-side per-sentence sends; each
# task_continue event counts toward the account RPM ceiling (~5/min on this
# key). Strategy: flush the FIRST sentence immediately (first-audio latency
# unchanged), then send everything else as ONE chunk at reply end — 2 events
# per turn, ~3/min at conversational pace, under the ceiling.
_SENTENCE_SPLIT = re.compile(r"[。！？!?\n]")
_TAIL_FLUSH_CHARS = 220

DEFAULT_BIDI_WS_URL = "wss://api.minimax.cn/ws/v1/t2a_v2_bidi"
DEFAULT_MODEL = "speech-2.8-hd"
DYNAMIC_SOUND_TAGS_EXTRA_LATENCY_MS = 150
DEFAULT_TTS_UNIT_PRICE_PER_1K_CHARS = 0.03


@dataclass(frozen=True)
class TtsOptions:
    """TTS 可选增强开关（默认全关以保最低首音延迟）。"""

    numeric_normalization: bool = False
    dynamic_sound_tags: bool = False

    @property
    def estimated_extra_latency_ms(self) -> int:
        return DYNAMIC_SOUND_TAGS_EXTRA_LATENCY_MS if self.dynamic_sound_tags else 0


def estimate_tts_cost_cny(
    chars: int,
    *,
    unit_price_per_1k_chars: float = DEFAULT_TTS_UNIT_PRICE_PER_1K_CHARS,
) -> float:
    """按字符数估算 TTS 费用（人民币）；异常或非正输入一律安全返回 0.0。"""
    if isinstance(chars, bool) or not isinstance(chars, (int, float)):
        return 0.0
    if isinstance(unit_price_per_1k_chars, bool) or not isinstance(
        unit_price_per_1k_chars, (int, float)
    ):
        return 0.0
    if not math.isfinite(chars) or not math.isfinite(unit_price_per_1k_chars):
        return 0.0
    if chars <= 0 or unit_price_per_1k_chars <= 0:
        return 0.0
    return round((chars / 1000.0) * unit_price_per_1k_chars, 6)

_BACKPRESSURE_STATUS = 2205  # soft: too much queued text, keep the session
_RATE_LIMIT_STATUS = 1002    # RPM: soft per-event, resend after backoff
_SEND_RETRY_MAX = 6
_SEND_RETRY_BACKOFF_S = 2.0
_START_RETRY_MAX = 4

# ---- task_continue send policies (RPM mitigation) --------------------------
# Every task_continue event counts toward the account RPM ceiling (~5/min on
# the current key). The CN API guide prescribes per-sentence client sends, so
# the floor is one event per sentence; the policies differ in how the rest of
# a reply is batched:
#   sentence  default — leading first sentence immediately (first-audio
#             latency), everything else as ONE chunk at stream end. 2
#             events/turn, ~2-3/min at conversational pace.
#   debounce  leading first sentence, then trailing-edge debounce: emit the
#             buffer after DEBOUNCE_MS with no new tokens, or when it grows
#             past MAX_PENDING_CHARS (maxWait bound). Adapts batch size to
#             reply length; 2-6 events/turn.
#   throttle  leading first sentence, then fixed-rate: at most one event per
#             THROTTLE_MS. Predictable event budget: duration/interval.
# All modes guarantee a trailing flush at stream end and reuse the shared
# session (one WS per call). Mode/config via env, no code change per switch.
_SEND_MODES = ("sentence", "debounce", "throttle")
_DEFAULT_DEBOUNCE_MS = 700
_DEFAULT_THROTTLE_MS = 2500
_DEFAULT_MAX_PENDING_CHARS = 400
_FIRST_SENTENCE_MIN_CHARS = 4


def _send_mode() -> str:
    mode = os.getenv("MINIMAX_TTS_SEND_MODE", "sentence").strip().lower()
    if mode not in _SEND_MODES:
        raise ValueError(f"MINIMAX_TTS_SEND_MODE must be one of {_SEND_MODES}")
    return mode


def _env_ms(name: str, default: int) -> int:
    try:
        return max(150, int(os.getenv(name, str(default))))
    except ValueError:
        return default


class _SendPolicy:
    """Decides when buffered LLM text becomes a task_continue event."""

    def __init__(self) -> None:
        self.mode = _send_mode()
        self.debounce_ms = _env_ms("MINIMAX_TTS_DEBOUNCE_MS", _DEFAULT_DEBOUNCE_MS)
        self.throttle_ms = _env_ms("MINIMAX_TTS_THROTTLE_MS", _DEFAULT_THROTTLE_MS)
        self.max_pending_chars = _env_ms("MINIMAX_TTS_MAX_PENDING_CHARS",
                                         _DEFAULT_MAX_PENDING_CHARS)
        self.first_flush_done = False
        self._next_allowed_at = 0.0

    def leading_sentence_ready(self, batch: str) -> bool:
        """Leading edge: the first sentence is sent as soon as it is complete."""
        return (not self.first_flush_done and len(batch) >= _FIRST_SENTENCE_MIN_CHARS
                and bool(_SENTENCE_SPLIT.search(batch)))

    def wait_seconds(self, pending: str) -> float | None:
        """Seconds until the policy wants the pending buffer sent (trailing
        edge / rate gate); None = wait for the next token indefinitely."""
        if self.mode == "sentence" or not pending:
            return None
        now = time.monotonic()
        if self.mode == "debounce":
            return 0.01  # trailing edge fires right after the loop wakes
        if self.mode == "throttle":
            return max(0.05, self._next_allowed_at - now)
        return None

    def on_token(self) -> None:
        if self.mode == "debounce":
            pass  # trailing timer recomputed by wait_seconds

    def throttle_ready(self, pending: str) -> bool:
        if self.mode != "throttle":
            return False
        now = time.monotonic()
        if now < self._next_allowed_at:
            return False
        self._next_allowed_at = now + self.throttle_ms / 1000
        return bool(pending.strip())

    def overflow(self, pending: str) -> bool:
        return len(pending) >= self.max_pending_chars


def _rate_limit() -> float:
    raw = os.getenv("MINIMAX_TTS_SPEED", "1.0")
    try:
        value = float(raw)
    except ValueError:
        return 1.0
    return max(0.5, min(2.0, value))


class _CountingEmitter:
    """Delegates to the SDK emitter while tracking whether audio was pushed."""

    def __init__(self, inner) -> None:  # noqa: ANN001
        self._inner = inner
        self.pushed = 0
        self.bytes = 0

    def initialize(self, **kwargs) -> None:  # noqa: ANN003
        self._inner.initialize(**kwargs)

    def start_segment(self, segment_id=None) -> None:
        self._inner.start_segment(segment_id=segment_id)

    def push(self, frame: bytes) -> None:
        self.pushed += 1
        self.bytes += len(frame)
        self._inner.push(frame)

    def end_segment(self) -> None:
        self._inner.end_segment()


class _SuppressTimeout:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return isinstance(exc, asyncio.TimeoutError)


class SharedSession:
    """One bidi WS + one synthesis session per call, reused across turns.

    Serialized by the SDK's reply flow (one reply at a time). Audio frames
    from the server are routed to the sink registered by the active reply.
    """

    def __init__(self, engine: "MinimaxTTS") -> None:  # noqa: ANN001
        self._engine = engine
        self._ws = None
        self._reader = None
        self._started = asyncio.Event()
        self._flushed = asyncio.Event()
        self._canceled = asyncio.Event()
        self._dead = None  # exception that killed the session
        self._rate_limited = False
        self._sink = None
        self._lock = asyncio.Lock()

    @property
    def open(self) -> bool:
        return self._ws is not None and self._dead is None

    async def ensure(self) -> None:
        async with self._lock:
            if self.open:
                return
            if self._ws is not None:  # replace a dead session
                await self._teardown_ws()
            headers = {"Authorization": f"Bearer {self._engine._api_key()}"}
            connect_started = time.monotonic()
            self._ws = await _connect(self._engine.ws_url, headers,
                                      self._engine.connect_timeout,
                                      self._engine.close_timeout)
            self._engine._emit("tts_connect_ms",
                               ms=round((time.monotonic() - connect_started) * 1000, 1))
            self._started = asyncio.Event()
            self._flushed = asyncio.Event()
            self._canceled = asyncio.Event()
            self._dead = None
            self._rate_limited = False
            self._reader = asyncio.create_task(self._read_ws())
            # The server greets with connected_success; the reader consumes it,
            # so task_start can go out immediately (WS ordering). A 1002 on
            # task_start is retried through the rate-limit window instead of
            # failing the turn (a fresh connection also costs quota).
            for attempt in range(_START_RETRY_MAX + 1):
                self._started.clear()
                if self._rate_limited:
                    self._rate_limited = False
                    await asyncio.sleep(_SEND_RETRY_BACKOFF_S * (attempt + 1) * 2)
                await self._ws.send(json.dumps(self._engine._task_start_payload()))
                try:
                    await asyncio.wait_for(self._started.wait(), timeout=6)
                    return
                except asyncio.TimeoutError:
                    if attempt == _START_RETRY_MAX:
                        raise
                    if not self._rate_limited and self._dead is not None:
                        raise

    async def _read_ws(self) -> None:
        try:
            while True:
                raw = await self._ws.recv()
                if isinstance(raw, bytes):
                    continue
                event = json.loads(raw)
                status = (event.get("base_resp") or {}).get("status_code")
                if status == _BACKPRESSURE_STATUS:
                    logger.warning("minimax tts backpressure (2205); continuing")
                    continue
                if status == _RATE_LIMIT_STATUS:
                    # Soft failure: docs only guarantee the session stays open
                    # for 2205, but empirically 1002 events do not close the
                    # WS either. Flag it; continue_text backs off and resends.
                    # Only a closed transport (recv raising below) is fatal.
                    logger.warning("minimax tts rate limited (1002); backoff+resend")
                    self._rate_limited = True
                    continue
                if status not in (0, None):
                    self._dead = RuntimeError(
                        f"minimax tts error {status}: "
                        f"{(event.get('base_resp') or {}).get('status_msg')}"
                    )
                    return
                name = event.get("event", "")
                if name == "task_started":
                    self._started.set()
                elif name == "task_continued":
                    audio_hex = (event.get("data") or {}).get("audio") or ""
                    if audio_hex and self._sink is not None:
                        self._sink.push(bytes.fromhex(audio_hex))
                elif name == "task_flushed":
                    self._flushed.set()
                elif name == "task_canceled":
                    self._canceled.set()
                elif name == "task_finished":
                    await self._teardown_ws()
                    return
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self._dead is None:
                self._dead = exc

    async def _teardown_ws(self) -> None:
        if self._reader is not None and not self._reader.done():
            self._reader.cancel()
            await asyncio.gather(self._reader, return_exceptions=True)
        self._reader = None
        if self._ws is not None:
            _close_in_background(self._ws)
            self._ws = None

    def set_sink(self, sink) -> None:  # noqa: ANN001
        self._sink = sink

    async def continue_text(self, text: str) -> None:
        """Send one batch of text; backoff+resend the SAME text on 1002.

        The 1002 event does not close the session (verified against real API
        and docs); killing it here is what aborted calls mid-conversation.
        """
        # Normalize after sentence/chunk batching so split LLM tokens like
        # ["RTX ", "40", "70"] are rewritten together before synthesis.
        text = _spoken(text)
        for attempt in range(_SEND_RETRY_MAX + 1):
            if self._dead is not None or self._ws is None:
                await self.ensure()
            if self._rate_limited:
                self._rate_limited = False
                self._engine._emit("tts_rate_limit_backoff_s",
                                   s=round(_SEND_RETRY_BACKOFF_S * (attempt + 1), 1))
                await asyncio.sleep(_SEND_RETRY_BACKOFF_S * (attempt + 1))
            try:
                await self._ws.send(json.dumps({"event": "task_continue", "text": text}))
            except asyncio.CancelledError:
                raise
            except Exception:
                if attempt == _SEND_RETRY_MAX:
                    raise APIConnectionError("minimax tts task_continue failed") from None
                await asyncio.sleep(_SEND_RETRY_BACKOFF_S * (attempt + 1))
                await self.ensure()
                continue
            await asyncio.sleep(0.25)  # let a 1002 reply for THIS chunk arrive
            if self._rate_limited:
                continue  # resend the same text after backoff
            return
        raise APIConnectionError("minimax tts task_continue rate limited") from None

    async def flush(self, resend_text: str | None = None) -> None:
        """Push buffered text out now; the session stays open for the next turn.

        After a 1002 the server sometimes closes the WS with code 1000; text
        sent on the dead socket is lost. Reopen, resend the pending chunk and
        re-flush instead of failing the turn (a raise here ends the call).
        """
        if self._ws is None:
            if resend_text:
                await self.ensure()
                await self.continue_text(resend_text)
            return
        self._flushed = asyncio.Event()
        try:
            await self._ws.send(json.dumps({"event": "task_flush"}))
        except asyncio.CancelledError:
            raise
        except Exception:
            await self.ensure()
            if resend_text:
                await self.continue_text(resend_text)
            self._flushed = asyncio.Event()
            await self._ws.send(json.dumps({"event": "task_flush"}))
        with _SuppressTimeout():
            await asyncio.wait_for(self._flushed.wait(), timeout=3.0)

    async def cancel(self) -> None:
        """Stop generating the current (barge-in'd) turn; session stays open."""
        if self._ws is None:
            return
        self._canceled = asyncio.Event()
        try:
            await self._ws.send(json.dumps({"event": "task_cancel"}))
            with _SuppressTimeout():
                await asyncio.wait_for(self._canceled.wait(), timeout=2.0)
        except (asyncio.CancelledError, websockets.ConnectionClosed):
            pass

    async def finish(self) -> None:
        """Call teardown: flush everything and close (server ends the session)."""
        async with self._lock:
            if self._ws is None:
                return
            try:
                await self._ws.send(json.dumps({"event": "task_finish"}))
            except Exception:
                pass
            await self._teardown_ws()




def _spoken(text: str) -> str:
    """M9-D: TTS-only spoken-form rewrite (GPU codes digit-by-digit etc.).

    Lazy import keeps this module loadable without the inquiry package on path;
    subtitles/transcripts/ledger keep the ORIGINAL text — audio only.
    """
    if not text:
        return text
    try:
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from services.conversation.tts_normalize import normalize_for_tts

        return normalize_for_tts(text)
    except Exception:
        return text


class MinimaxTTS(tts.TTS):
    """Streaming TTS via the MiniMax bidi WebSocket protocol (shared session)."""

    def __init__(
        self,
        *,
        audit=None,
        key=None,
        tts_voice: str | None = None,
        speech_rate: float | None = None,
    ) -> None:
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=True),
            sample_rate=16000,
            num_channels=1,
        )
        self.audit = audit
        # Credentials stay server-side: env var or the dial-injected key only.
        self.api_key = key or os.getenv("MINIMAX_API_KEY", "")
        self.ws_url = os.getenv("MINIMAX_TTS_WS_URL", DEFAULT_BIDI_WS_URL)
        explicit_voice = str(tts_voice or "").strip()
        if explicit_voice.lower() == "default":
            explicit_voice = ""
        self.tts_voice = (
            explicit_voice
            or os.getenv("MINIMAX_VOICE_ID")
            or os.getenv("MINIMAX_VOICE")
            or "Chinese (Mandarin)_Southern_Young_Man"
        )
        self.pcm_sample_rate = int(os.getenv("MINIMAX_TTS_SAMPLE_RATE", "16000"))
        resolved_rate: float | None = None
        if speech_rate is not None and not isinstance(speech_rate, bool):
            try:
                parsed_rate = float(speech_rate)
            except (TypeError, ValueError):
                parsed_rate = float("nan")
            if math.isfinite(parsed_rate):
                resolved_rate = max(0.5, min(2.0, parsed_rate))
        self.speech_rate = resolved_rate if resolved_rate is not None else _rate_limit()
        self.volume = 1.0
        try:
            self.volume = max(0.5, min(2.0, float(os.getenv("MINIMAX_TTS_VOL", "1.0"))))
        except ValueError:
            self.volume = 1.0
        self.emotion = os.getenv("MINIMAX_TTS_EMOTION", "").strip()
        self.pitch = 0
        self.language_boost = os.getenv("MINIMAX_TTS_LANG_BOOST", "auto")
        self.connect_timeout = 10.0
        self.start_timeout = 15.0
        # Bound the close handshake so barge-in cancels finish fast instead of
        # stalling in the websockets default 10s close_timeout.
        self.close_timeout = float(os.getenv("MINIMAX_TTS_CLOSE_TIMEOUT", "0.5"))
        self._session = SharedSession(self)

    def _api_key(self) -> str:
        if not self.api_key:
            raise APIConnectionError("minimax tts api key missing")
        return self.api_key

    @property
    def model(self):
        return os.getenv("MINIMAX_TTS_MODEL", DEFAULT_MODEL)

    @property
    def sample_rate(self):
        return self.pcm_sample_rate

    @property
    def provider(self):
        return "MiniMax"

    def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return MinimaxChunked(tts=self, input_text=_spoken(text), conn_options=conn_options)

    def stream(self, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return MinimaxDuplex(tts=self, conn_options=conn_options)

    async def aclose(self) -> None:
        await self._session.finish()

    def _voice_setting(self) -> dict:
        # speed stays at the configured baseline (1.0 unless explicitly set).
        setting = {
            "voice_id": self.tts_voice,
            "speed": self.speech_rate,
            "vol": self.volume,
            "pitch": self.pitch,
        }
        if self.emotion:
            setting["emotion"] = self.emotion
        return setting

    def _emit(self, event: str, **fields) -> None:
        if self.audit is None:
            return
        try:
            self.audit(event, payload=fields)
        except Exception:  # audit must never break the audio path
            logger.warning("minimax tts audit emit failed", exc_info=True)

    def _task_start_payload(self) -> dict:
        return {
            "event": "task_start",
            "model": self.model,
            "continuous_sound": True,
            "voice_setting": self._voice_setting(),
            "audio_setting": {
                "sample_rate": self.pcm_sample_rate,
                "format": "pcm",
                "channel": 1,
            },
            "language_boost": self.language_boost,
        }


# Barge-in must not wait on the WS close handshake: close in the background
# (bounded by close_timeout) while the stream returns immediately. Keep strong
# references so the runtime does not garbage-collect pending close tasks.
_PENDING_CLOSES: set[asyncio.Task] = set()


async def _close_quietly(ws) -> None:
    try:
        await ws.close()
    except Exception:
        pass


def _close_in_background(ws) -> None:
    task = asyncio.create_task(_close_quietly(ws))
    _PENDING_CLOSES.add(task)
    task.add_done_callback(_PENDING_CLOSES.discard)


class MinimaxDuplex(tts.SynthesizeStream):
    """One reply turn: text goes to the shared session, tail flushed at end."""

    def push_text(self, text: str) -> None:
        # Keep raw tokens intact until batched into sentences inside
        # SharedSession.continue_text(), so split tokens ("RTX " + "40" + "70")
        # are normalized together without leaving stray prefixes behind.
        super().push_text(text)

    async def _run(self, output_emitter) -> None:
        engine = self._tts
        started = time.monotonic()
        output_emitter.initialize(request_id=uuid.uuid4().hex,
                                  sample_rate=engine.pcm_sample_rate,
                                  num_channels=1, mime_type="audio/pcm",
                                  frame_size_ms=20, stream=True)
        # stream=True emitters raise "start_segment() must be called before
        # pushing audio data" — one segment per turn, matching QwenDuplex.
        output_emitter.start_segment(segment_id=uuid.uuid4().hex)

        counting = _CountingEmitter(output_emitter)
        try:
            session = engine._session
            await session.ensure()
            session.set_sink(counting)

            policy = _SendPolicy()
            sent_any = False
            batch = ""
            last_chunk = None
            get_task = None  # pending __anext__() reused across policy timeouts
            ended = False
            try:
                while not ended:
                    wait_s = policy.wait_seconds(batch)
                    if get_task is None or get_task.done():
                        get_task = asyncio.ensure_future(self._input_ch.__anext__())
                    try:
                        item = await asyncio.wait_for(
                            asyncio.shield(get_task),
                            timeout=wait_s if wait_s is not None else None)
                    except asyncio.TimeoutError:
                        item = None  # policy timer fired (trailing edge / gate)
                    except StopAsyncIteration:
                        ended = True  # reply stream is over; tail flush below
                        item = None
                    get_task = None if get_task.done() else get_task

                    if item is None:
                        if ended:
                            break
                        # Trailing edge or throttle gate: emit what we have.
                        if batch.strip() and (policy.mode == "debounce"
                                              or policy.throttle_ready(batch)):
                            await session.continue_text(batch)
                            last_chunk, batch = batch, ""
                            sent_any = True
                        continue
                    if isinstance(item, self._FlushSentinel):
                        if batch.strip():
                            await session.continue_text(batch)
                            last_chunk, batch = batch, ""
                            sent_any = True
                        await session.flush(resend_text=last_chunk)
                        last_chunk = None
                        continue
                    if not item or not str(item).strip():
                        continue
                    batch += str(item)
                    if policy.leading_sentence_ready(batch):
                        # First sentence goes out alone: first-audio latency is
                        # what the ≤2s target measures. The server splits
                        # sentences internally, so audio pacing is unaffected.
                        await session.continue_text(batch)
                        last_chunk, batch = batch, ""
                        policy.first_flush_done = True
                        sent_any = True
                    elif policy.overflow(batch):
                        # maxWait bound: never let the buffer grow unbounded
                        # waiting for the debounce window.
                        await session.continue_text(batch)
                        last_chunk, batch = batch, ""
                        sent_any = True
                    elif policy.throttle_ready(batch):
                        await session.continue_text(batch)
                        last_chunk, batch = batch, ""
                        sent_any = True
            finally:
                if get_task is not None:
                    get_task.cancel()
                    await asyncio.gather(get_task, return_exceptions=True)
            if batch.strip():
                await session.continue_text(batch)
                last_chunk, batch = batch, ""
                sent_any = True
            if sent_any:
                # Flush the reply tail now; the session stays open for the
                # next reply (task_finish only happens at call teardown).
                await session.flush(resend_text=last_chunk)
            self._mark_started()
            # Give the flushed tail a beat to drain into this segment (the
            # SDK paces turns, so overlap with the next reply is rare).
            await asyncio.sleep(0.4)
            output_emitter.end_segment()
            engine._emit(
                "tts_stream_done",
                frames=counting.pushed,
                bytes=counting.bytes,
            )
        except asyncio.CancelledError:
            # Barge-in: stop generating immediately; the SDK clears the
            # playback buffer. Cancel the shared session's active turn so the
            # server stops synthesis for the dead reply.
            with _SuppressTimeout():
                await asyncio.wait_for(
                    asyncio.shield(engine._session.cancel()), timeout=1.5)
            engine._emit(
                "tts_interrupted_ms",
                ms=round((time.monotonic() - started) * 1000, 1),
                frames=counting.pushed,
            )
            raise
        except APIConnectionError:
            raise
        except Exception as exc:
            # Cause preserved as type name (protocol/transport), never transcript.
            raise APIConnectionError(
                f"minimax tts stream failed ({type(exc).__name__})"
            ) from exc


class MinimaxChunked(tts.ChunkedStream):
    """Single-text synthesis (non-streaming fallback, shared session)."""

    async def _run(self, output_emitter) -> None:
        engine = self._tts
        output_emitter.initialize(request_id=uuid.uuid4().hex,
                                  sample_rate=engine.pcm_sample_rate,
                                  num_channels=1, mime_type="audio/pcm",
                                  frame_size_ms=20)
        counting = _CountingEmitter(output_emitter)
        session = engine._session
        try:
            await session.ensure()
            session.set_sink(counting)
            await session.continue_text(self._input_text)
            await session.flush()
            await asyncio.sleep(0.4)
        except asyncio.CancelledError:
            raise
        except APIConnectionError:
            raise
        except Exception as exc:
            raise APIConnectionError(
                f"minimax tts synthesis failed ({type(exc).__name__})"
            ) from exc


async def _connect(url: str, headers: dict, timeout: float,
                   close_timeout: float = 0.5):
    """Connect with brief backoff; rapid successive connects occasionally reset."""
    last_exc = None
    for attempt in range(3):
        try:
            try:
                # proxy=None: never route the domestic MiniMax endpoint through
                # a local proxy from env (cv-engine lesson: hijacked handshakes).
                return await asyncio.wait_for(
                    websockets.connect(url, additional_headers=headers, proxy=None,
                                       close_timeout=close_timeout),
                    timeout,
                )
            except TypeError:  # websockets < 14: no proxy/additional_headers kwarg
                return await asyncio.wait_for(
                    websockets.connect(url, extra_headers=headers), timeout
                )
        except (OSError, asyncio.TimeoutError, websockets.WebSocketException) as exc:
            last_exc = exc
            if attempt == 2:
                break
            await asyncio.sleep(0.6 * (attempt + 1))
    raise APIConnectionError(f"minimax tts connect failed: {type(last_exc).__name__}") from None
