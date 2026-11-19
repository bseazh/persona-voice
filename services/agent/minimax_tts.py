"""MiniMax bidi streaming TTS (t2a_v2_bidi) for the pipeline voice route.

Ported from the production-verified chain in cv-engine
(inference/plugins/tts/minimax_tts_plugin.py): LLM text chunks go out over a
bidirectional WebSocket at any granularity, the server buffers sentences and
streams hex PCM back. First audio block lands in 0.5-0.9s in production —
REST round-trips are strictly forbidden on this route.

Interruption (barge-in) contract with livekit-agents: AgentSession cancels
this stream's task, which cancels the reader/sender tasks and closes the
WebSocket — no further frames are pushed after cancellation (cancel + clear
queue + clear buffer; the SDK owns the room-side buffer clear).

Rate limits (1002 RPM) are retried once inside the same turn, but only when
no audio frame has been pushed yet — restarting audible speech is worse than
failing the turn.

Latency audit events (elapsed ms, no text content): tts_connect_ms,
tts_stream_done, tts_interrupted_ms, tts_rate_limited_retry. Speech rate
defaults to 1.0 (baseline; do not raise for the phone route).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid

import websockets
from livekit.agents import APIConnectionError, DEFAULT_API_CONNECT_OPTIONS, tts

logger = logging.getLogger("minimax-tts")

DEFAULT_BIDI_WS_URL = "wss://api.minimax.cn/ws/v1/t2a_v2_bidi"
DEFAULT_MODEL = "speech-2.8-hd"

_BACKPRESSURE_STATUS = 2205  # soft: too much queued text, keep the session
_RATE_LIMIT_STATUS = 1002    # RPM exhausted: retryable before first frame
_RATE_LIMIT_BACKOFF_S = 6.0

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


def _rate_limit() -> float:
    raw = os.getenv("MINIMAX_TTS_SPEED", "1.0")
    try:
        value = float(raw)
    except ValueError:
        return 1.0
    return max(0.5, min(2.0, value))


class _RateLimited(Exception):
    pass


class _CountingEmitter:
    """Delegates to the SDK emitter while tracking whether audio was pushed."""

    def __init__(self, inner) -> None:  # noqa: ANN001
        self._inner = inner
        self.pushed = 0

    def initialize(self, **kwargs) -> None:  # noqa: ANN003
        self._inner.initialize(**kwargs)

    def start_segment(self, segment_id=None) -> None:
        self._inner.start_segment(segment_id=segment_id)

    def push(self, frame: bytes) -> None:
        self.pushed += 1
        self._inner.push(frame)

    def end_segment(self) -> None:
        self._inner.end_segment()


class MinimaxTTS(tts.TTS):
    """Streaming TTS via the MiniMax bidi WebSocket protocol."""

    def __init__(self, *, audit=None, key=None) -> None:
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=True),
            sample_rate=16000,
            num_channels=1,
        )
        self.audit = audit
        # Credentials stay server-side: env var or the dial-injected key only.
        self.api_key = key or os.getenv("MINIMAX_API_KEY", "")
        self.ws_url = os.getenv("MINIMAX_TTS_WS_URL", DEFAULT_BIDI_WS_URL)
        self.tts_voice = os.getenv("MINIMAX_VOICE", "Chinese (Mandarin)_Reliable_Executive")
        self.pcm_sample_rate = int(os.getenv("MINIMAX_TTS_SAMPLE_RATE", "16000"))
        self.speech_rate = _rate_limit()
        self.volume = 1.0
        self.pitch = 0
        self.language_boost = os.getenv("MINIMAX_TTS_LANG_BOOST", "auto")
        self.connect_timeout = 10.0
        self.start_timeout = 15.0
        # Bound the close handshake so barge-in cancels finish fast instead of
        # stalling in the websockets default 10s close_timeout.
        self.close_timeout = float(os.getenv("MINIMAX_TTS_CLOSE_TIMEOUT", "0.5"))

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
        return MinimaxChunked(tts=self, input_text=text, conn_options=conn_options)

    def stream(self, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return MinimaxDuplex(tts=self, conn_options=conn_options)

    def _voice_setting(self) -> dict:
        # speed stays at the configured baseline (1.0 unless explicitly set).
        return {
            "voice_id": self.tts_voice,
            "speed": self.speech_rate,
            "vol": self.volume,
            "pitch": self.pitch,
        }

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
            "voice_setting": self._voice_setting(),
            "audio_setting": {
                "sample_rate": self.pcm_sample_rate,
                "format": "pcm",
                "channel": 1,
            },
            "language_boost": self.language_boost,
        }


class MinimaxDuplex(tts.SynthesizeStream):
    """LLM-token-fed streaming synthesis; one bidi WS per attempt (per turn)."""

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

        attempt = 0
        while True:
            attempt += 1
            counting = _CountingEmitter(output_emitter)
            try:
                await self._pump(engine, counting)
                return
            except _RateLimited:
                if counting.pushed or attempt >= 2:
                    raise APIConnectionError(
                        f"minimax tts rate limited after {counting.pushed} frames"
                    ) from None
                # Nothing audible yet — safe to restart the turn once.
                engine._emit("tts_rate_limited_retry",
                             backoff_s=_RATE_LIMIT_BACKOFF_S, attempt=attempt)
                await asyncio.sleep(_RATE_LIMIT_BACKOFF_S)
            except asyncio.CancelledError:
                # Barge-in: stop producing frames immediately; the SDK clears
                # the playback buffer. Audit the stop from our side.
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

    async def _pump(self, engine, emitter) -> None:
        """One WebSocket session: task_start -> task_continue* -> task_finish."""
        headers = {"Authorization": f"Bearer {engine._api_key()}"}
        ws = None
        reader = None
        sender = None
        started_at = time.monotonic()
        first_chunk_ms = None
        total_bytes = 0
        audio_q: asyncio.Queue = asyncio.Queue()
        started = asyncio.Event()

        async def read_ws():  # noqa: E501
            nonlocal total_bytes, first_chunk_ms
            try:
                while True:
                    raw = await ws.recv()
                    if isinstance(raw, bytes):
                        continue
                    event = json.loads(raw)
                    status = (event.get("base_resp") or {}).get("status_code")
                    if status == _BACKPRESSURE_STATUS:
                        logger.warning("minimax tts backpressure (2205); continuing")
                        continue
                    if status == _RATE_LIMIT_STATUS:
                        raise _RateLimited(
                            f"minimax tts error {status}: "
                            f"{(event.get('base_resp') or {}).get('status_msg')}"
                        )
                    if status not in (0, None):
                        raise RuntimeError(
                            f"minimax tts error {status}: "
                            f"{(event.get('base_resp') or {}).get('status_msg')}"
                        )
                    name = event.get("event", "")
                    if name == "task_started":
                        started.set()
                    elif name == "task_continued":
                        audio_hex = (event.get("data") or {}).get("audio") or ""
                        if audio_hex:
                            pcm = bytes.fromhex(audio_hex)
                            total_bytes += len(pcm)
                            if first_chunk_ms is None:
                                first_chunk_ms = (time.monotonic() - started_at) * 1000
                            await audio_q.put(pcm)
                    elif name == "task_finished":
                        await audio_q.put(None)
                        return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await audio_q.put(exc)

        async def send_text():
            await asyncio.wait_for(started.wait(), timeout=engine.start_timeout)
            async for item in self._input_ch:
                if isinstance(item, self._FlushSentinel):
                    # Flush buffered text now without ending the session.
                    await ws.send(json.dumps({"event": "task_flush"}))
                    continue
                if not item or not str(item).strip():
                    continue
                await ws.send(json.dumps({"event": "task_continue", "text": str(item)}))
            await ws.send(json.dumps({"event": "task_finish"}))

        try:
            connect_started = time.monotonic()
            ws = await _connect(engine.ws_url, headers, engine.connect_timeout,
                                engine.close_timeout)
            engine._emit("tts_connect_ms",
                         ms=round((time.monotonic() - connect_started) * 1000, 1))
            # The server greets with connected_success; the reader consumes it,
            # so task_start can go out immediately (WS ordering).
            await ws.send(json.dumps(engine._task_start_payload()))
            self._mark_started()
            reader = asyncio.create_task(read_ws())
            sender = asyncio.create_task(send_text())

            while True:
                item = await audio_q.get()
                if item is None:
                    break
                if isinstance(item, Exception):
                    raise item
                emitter.push(item)
            emitter.end_segment()
            engine._emit(
                "tts_stream_done",
                first_chunk_ms=round(first_chunk_ms, 1) if first_chunk_ms else None,
                bytes=total_bytes,
                frames=emitter.pushed,
            )
        finally:
            for task in (reader, sender):
                if task is not None and not task.done():
                    task.cancel()
            for task in (reader, sender):
                if task is not None:
                    await asyncio.gather(task, return_exceptions=True)
            if ws is not None:
                _close_in_background(ws)


class MinimaxChunked(tts.ChunkedStream):
    """Single-text synthesis (non-streaming fallback, same bidi transport)."""

    async def _run(self, output_emitter) -> None:
        engine = self._tts
        headers = {"Authorization": f"Bearer {engine._api_key()}"}
        output_emitter.initialize(request_id=uuid.uuid4().hex,
                                  sample_rate=engine.pcm_sample_rate,
                                  num_channels=1, mime_type="audio/pcm",
                                  frame_size_ms=20)
        ws = await _connect(engine.ws_url, headers, engine.connect_timeout,
                            engine.close_timeout)
        reader = None
        try:
            await ws.send(json.dumps(engine._task_start_payload()))
            queue: asyncio.Queue = asyncio.Queue()

            async def read_ws():
                try:
                    while True:
                        raw = await ws.recv()
                        if isinstance(raw, bytes):
                            continue
                        event = json.loads(raw)
                        status = (event.get("base_resp") or {}).get("status_code")
                        if status == _BACKPRESSURE_STATUS:
                            continue
                        if status == _RATE_LIMIT_STATUS:
                            raise _RateLimited(f"minimax tts error {status}: rate limit")
                        if status not in (0, None):
                            raise RuntimeError(f"minimax tts error {status}")
                        name = event.get("event", "")
                        if name == "task_continued":
                            audio_hex = (event.get("data") or {}).get("audio") or ""
                            if audio_hex:
                                await queue.put(bytes.fromhex(audio_hex))
                        elif name == "task_finished":
                            await queue.put(None)
                            return
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    await queue.put(exc)

            reader = asyncio.create_task(read_ws())
            await ws.send(json.dumps({"event": "task_continue", "text": self._input_text}))
            await ws.send(json.dumps({"event": "task_finish"}))
            while True:
                item = await queue.get()
                if item is None:
                    break
                if isinstance(item, Exception):
                    raise item
                output_emitter.push(item)
        except asyncio.CancelledError:
            raise
        except APIConnectionError:
            raise
        except Exception as exc:
            raise APIConnectionError(
                f"minimax tts synthesis failed ({type(exc).__name__})"
            ) from exc
        finally:
            if reader is not None and not reader.done():
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)
            _close_in_background(ws)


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
