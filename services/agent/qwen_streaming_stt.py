"""Duplex Qwen ASR using the official DashScope websocket SDK."""
import asyncio
import contextlib
from dataclasses import dataclass
import logging
import math
import os
import time
from typing import Mapping, Sequence

import dashscope
from livekit import rtc
from livekit.agents import APIConnectionError, DEFAULT_API_CONNECT_OPTIONS, stt

try:
    from .qwen_stt import QwenSTT
    from .preflight import StablePreflight, preflight_enabled
except ImportError:
    from qwen_stt import QwenSTT
    from preflight import StablePreflight, preflight_enabled

logger = logging.getLogger(__name__)

_SUPPORTED_ASR_PROVIDERS = ("qwen", "tencent_8k", "funasr", "mock")
_PROVIDER_SAMPLE_RATES = {
    "qwen": 16000,
    "tencent_8k": 8000,
    "funasr": 16000,
    "mock": 16000,
}


def _normalize_hotwords(hotwords: Sequence[str] | None, *, max_words: int = 100) -> tuple[str, ...]:
    if not hotwords:
        return ()
    limit = max(0, int(max_words))
    result: list[str] = []
    seen: set[str] = set()
    for item in hotwords:
        if len(result) >= limit:
            break
        if not isinstance(item, str):
            continue
        token = item.strip()
        if len(token) < 2:
            continue
        key = token.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(token)
    return tuple(result)


@dataclass
class AsrAdapterInfo:
    """Resolved ASR adapter metadata with hotwords and latency tracking."""

    requested_provider: str
    effective_provider: str
    sample_rate: int
    hotwords: tuple[str, ...]
    fallback_used: bool
    fallback_reason: str | None = None
    last_latency_ms: float | None = None

    def record_latency_ms(self, latency_ms: float) -> float | None:
        if isinstance(latency_ms, bool) or not isinstance(latency_ms, (int, float)):
            return None
        value = float(latency_ms)
        if not math.isfinite(value) or value < 0.0:
            return None
        self.last_latency_ms = value
        return value


def create_asr_adapter(
    provider: str,
    *,
    hotwords: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
) -> AsrAdapterInfo:
    """Build an ASR adapter descriptor with graceful fallback to ``mock`` when unconfigured."""
    requested = str(provider or "").strip().lower()
    source_env = os.environ if env is None else env
    cleaned_hotwords = _normalize_hotwords(hotwords, max_words=100)

    def _has_env(*keys: str) -> bool:
        return any(str(source_env.get(k, "")).strip() for k in keys)

    if requested not in _SUPPORTED_ASR_PROVIDERS:
        return AsrAdapterInfo(
            requested_provider=requested,
            effective_provider="mock",
            sample_rate=16000,
            hotwords=cleaned_hotwords,
            fallback_used=True,
            fallback_reason="unsupported_provider",
        )

    sample_rate = _PROVIDER_SAMPLE_RATES[requested]
    if requested == "mock":
        return AsrAdapterInfo(
            requested_provider=requested,
            effective_provider="mock",
            sample_rate=sample_rate,
            hotwords=cleaned_hotwords,
            fallback_used=False,
        )

    if requested == "qwen":
        if not _has_env("DASHSCOPE_API_KEY", "QWEN_ASR_API_KEY"):
            return AsrAdapterInfo(
                requested_provider=requested,
                effective_provider="mock",
                sample_rate=sample_rate,
                hotwords=cleaned_hotwords,
                fallback_used=True,
                fallback_reason="missing_credentials",
            )
    elif requested == "tencent_8k":
        has_cloud_pair = _has_env("TENCENTCLOUD_SECRET_ID") and _has_env("TENCENTCLOUD_SECRET_KEY")
        has_asr_pair = _has_env("TENCENT_ASR_SECRET_ID") and _has_env("TENCENT_ASR_SECRET_KEY")
        if not (has_cloud_pair or has_asr_pair):
            return AsrAdapterInfo(
                requested_provider=requested,
                effective_provider="mock",
                sample_rate=sample_rate,
                hotwords=cleaned_hotwords,
                fallback_used=True,
                fallback_reason="missing_credentials",
            )
    elif requested == "funasr":
        if not _has_env("FUNASR_ENDPOINT", "FUNASR_WS_URL"):
            return AsrAdapterInfo(
                requested_provider=requested,
                effective_provider="mock",
                sample_rate=sample_rate,
                hotwords=cleaned_hotwords,
                fallback_used=True,
                fallback_reason="missing_endpoint",
            )

    return AsrAdapterInfo(
        requested_provider=requested,
        effective_provider=requested,
        sample_rate=sample_rate,
        hotwords=cleaned_hotwords,
        fallback_used=False,
    )


class QwenStreamingSTT(QwenSTT):
    def __init__(self, *, audit=None, hotwords=None, **kwargs):
        super().__init__(**kwargs)
        self.audit = audit
        # W1 Day 4：领域热词（编译规格提取）经 _normalize_hotwords(max_words=100)
        # 钳制后挂在适配器上；脏/超长清单绝不打断 STT 启动，无规格会话为空元组、
        # 行为与不带该参数时一致。
        self.hotwords = _normalize_hotwords(hotwords, max_words=100)
        self._preflights = set()
        self._speaking = None
        self._active_stream = None
        self._capabilities = stt.STTCapabilities(streaming=True, interim_results=True)

    def stream(self, *, language=None, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return QwenStream(stt=self, conn_options=conn_options, sample_rate=16000)

    def set_user_speaking(self, speaking):
        self._speaking = speaking
        for preflight in tuple(self._preflights):
            preflight.set_speaking(speaking)
        if not speaking:
            # VAD just declared the utterance over: force the ASR final now
            # (~0.3s) instead of racing it against the turn decision (~0.9s).
            # A stray flush with no open session is ignored by QwenStream.
            stream = self._active_stream
            if stream is not None:
                try:
                    stream.flush()
                except Exception:
                    logger.warning('asr_flush_on_vad_end_failed', exc_info=True)
        if self.audit:
            self.audit('asr_vad_boundary', {'at': time.time(), 'speaking': speaking})


class QwenStream(stt.RecognizeStream):
    async def _run(self):
        client = dashscope.Client(api_key=self._stt.key,
                                 workspace=self._stt.workspace,
                                 region='cn-beijing', timeout=120)
        model = os.getenv('QWEN_STREAMING_ASR_MODEL', 'qwen-audio-3.1-asr-flash-streaming')

        def emit_preflight(event):
            self._event_ch.send_nowait(stt.SpeechEvent(
                type=stt.SpeechEventType.PREFLIGHT_TRANSCRIPT,
                request_id=event.request_id, alternatives=event.alternatives))
            if self._stt.audit:
                self._stt.audit('asr_preflight', {'at': time.time(), 'characters': len(event.alternatives[0].text),
                    'request_id': event.request_id, 'provisional': True})

        # Per-turn session with a forced flush: passive sentence-end detection
        # took ~1.5-1.9s after speech stop on real calls; session.stop() flushes
        # the final in ~0.3s (measured 2026-11-19). The new session for the next
        # turn opens lazily on its first audio frame, hiding the handshake while
        # the user is still speaking.
        self._stt._active_stream = self
        try:
            await self._run_turns(client, model, emit_preflight)
        finally:
            if self._stt._active_stream is self:
                self._stt._active_stream = None
            await asyncio.to_thread(client.close)

    async def _run_turns(self, client, model, emit_preflight):
        async for item in self._input_ch:
            if not isinstance(item, rtc.AudioFrame):
                continue
            recognize_kwargs = {
                'model': model,
                'format': 'pcm',
                'sample_rate': 16000,
                'timeout': 120,
            }
            if self._stt.hotwords:
                recognize_kwargs['hotwords'] = list(self._stt.hotwords)
            try:
                session = client.audio.asr.recognize(**recognize_kwargs)
            except TypeError:
                recognize_kwargs.pop('hotwords', None)
                session = client.audio.asr.recognize(**recognize_kwargs)
            await asyncio.to_thread(session.start)
            preflight = StablePreflight(emit_preflight)
            self._stt._preflights.add(preflight)
            if self._stt._speaking is True:
                preflight.set_speaking(True)
            results = session.results()
            speaking = False
            final_seen = asyncio.Event()
            pump_error = None

            async def pump():
                nonlocal speaking, pump_error
                try:
                    while True:
                        result = await asyncio.to_thread(next, results, None)
                        if result is None:
                            return
                        sentence = result.get_sentence() or {}
                        text = sentence.get('text', '').strip()
                        if not text:
                            continue
                        self._mark_provider_progress()
                        if not speaking:
                            self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.START_OF_SPEECH))
                            speaking = True
                        final = result.is_sentence_end()
                        event = stt.SpeechEvent(
                            type=stt.SpeechEventType.FINAL_TRANSCRIPT if final else stt.SpeechEventType.INTERIM_TRANSCRIPT,
                            request_id=session.request_id or '',
                            alternatives=[stt.SpeechData(language='zh', text=text,
                                start_time=(sentence.get('begin_time') or 0) / 1000,
                                end_time=(sentence.get('end_time') or 0) / 1000)])
                        if final:
                            preflight.final()
                        self._event_ch.send_nowait(event)
                        if not final and preflight_enabled():
                            preflight.update(text, event)
                        if final:
                            if self._stt.audit:
                                self._stt.audit('asr_final', {'at': time.time(), 'characters': len(text),
                                    'request_id': session.request_id or '', 'provisional': False, 'forced': True})
                            self._event_ch.send_nowait(stt.SpeechEvent(type=stt.SpeechEventType.END_OF_SPEECH))
                            speaking = False
                            final_seen.set()
                            return
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    pump_error = error

            pump_task = asyncio.create_task(pump())
            try:
                await asyncio.to_thread(session.send_audio_frame, bytes(item.data))
                turn_open = True
                async for item in self._input_ch:
                    if isinstance(item, rtc.AudioFrame):
                        await asyncio.to_thread(session.send_audio_frame, bytes(item.data))
                        continue
                    # Turn flush boundary: force the final now instead of
                    # waiting for the server's passive sentence detection.
                    await asyncio.to_thread(session.stop)
                    turn_open = False
                    break
                if turn_open:
                    await asyncio.to_thread(session.stop)
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(final_seen.wait(), timeout=2.0)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                # SDK exceptions may contain request payloads; expose only their class.
                raise APIConnectionError(f'Qwen streaming ASR failed ({type(error).__name__})') from None
            finally:
                if pump_error is not None:
                    raise APIConnectionError('Qwen streaming ASR failed (PumpError)') from None
                pump_task.cancel()
                await asyncio.gather(pump_task, return_exceptions=True)
                preflight.close()
                self._stt._preflights.discard(preflight)
                await asyncio.to_thread(session.close)
