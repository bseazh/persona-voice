"""Zero-deploy lightweight web voice bridge (M4-T4.2).

Browser MediaRecorder audio -> qwen ASR (+ hotword normalization) -> live session
turn -> MiniMax ``moss`` TTS (24kHz, speed 1.2) -> base64 audio for ``<audio>``.
Every helper records its segment latency so ``voice_turn`` can report ASR/LLM/TTS
breakdowns for the O4 latency budget.
"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import time
from typing import Any

import aiohttp

from services.inquiry.phone_agent.asr_hotwords import (
    _NORMALIZATION_RULES,
    normalize_asr_text,
)
from services.inquiry.channels.live_session import (
    LiveSessionState,
    step_live_session,
)

DASHSCOPE_ASR_DEFAULT_URL = (
    "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
)
MINIMAX_T2A_URL = "https://api.minimax.chat/v1/t2a_v2"
# MiniMax t2a_v2 voice_setting.speed valid range; out-of-range env values fall back
# to the built-in default so a bad .env line can never break the voice room.
MINIMAX_TTS_SPEED_DEFAULT = 1.2
MINIMAX_TTS_SPEED_MIN = 0.5
MINIMAX_TTS_SPEED_MAX = 2.0


def resolve_minimax_voice_id() -> str:
    """M7: ``MINIMAX_VOICE`` is accepted as an alias of ``MINIMAX_VOICE_ID``;
    the original ``MINIMAX_VOICE_ID`` keeps priority when both are set."""
    return (
        os.getenv("MINIMAX_VOICE_ID", "").strip()
        or os.getenv("MINIMAX_VOICE", "").strip()
        or "moss"
    )


def resolve_minimax_tts_speed() -> float:
    """M7: optional ``MINIMAX_TTS_SPEED`` (float); defaults to the spec value 1.2
    when unset or unparsable, and clamps to MiniMax's [0.5, 2.0] speed range."""
    raw = os.getenv("MINIMAX_TTS_SPEED", "").strip()
    if not raw:
        return MINIMAX_TTS_SPEED_DEFAULT
    try:
        speed = float(raw)
    except ValueError:
        return MINIMAX_TTS_SPEED_DEFAULT
    return min(max(speed, MINIMAX_TTS_SPEED_MIN), MINIMAX_TTS_SPEED_MAX)


def _to_wav_16k_mono(audio_bytes: bytes, mime_type: str) -> tuple[bytes, str]:
    """Return (wav_bytes, note). Non-WAV/browser formats go through ffmpeg if present."""
    mime = (mime_type or "").lower()
    is_wav = "wav" in mime or audio_bytes[:4] == b"RIFF"
    if is_wav:
        return audio_bytes, "wav_passthrough"
    if shutil.which("ffmpeg") is None:
        raise RuntimeError(
            f"unsupported browser audio {mime!r}: ffmpeg unavailable to convert to 16k WAV"
        )
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error",
         "-i", "pipe:0", "-f", "wav", "-ar", "16000", "-ac", "1", "pipe:1"],
        input=audio_bytes, capture_output=True, timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg conversion failed: {proc.stderr.decode(errors='ignore')[:200]}")
    return proc.stdout, "ffmpeg_16k_mono"


async def transcribe_web_audio(
    audio_bytes: bytes, mime_type: str = "audio/webm"
) -> dict[str, Any]:
    """qwen ASR -> rental-jargon normalization; returns raw/fixed text + fix list."""
    started = time.monotonic()
    wav_bytes, convert_note = _to_wav_16k_mono(audio_bytes, mime_type)
    url = os.getenv("QWEN_ASR_URL", DASHSCOPE_ASR_DEFAULT_URL)
    key = os.environ.get("DASHSCOPE_API_KEY", "")
    if not key:
        raise RuntimeError("dashscope_api_key_missing (QWEN ASR)")
    data_url = "data:audio/wav;base64," + base64.b64encode(wav_bytes).decode()
    body = {
        "model": os.getenv("QWEN_ASR_MODEL", "qwen-audio-3.1-asr-flash"),
        "input": {"messages": [{"role": "user", "content": [
            {"type": "input_audio", "input_audio": {"data": data_url}}]}]},
        "parameters": {"format": "wav", "sample_rate": "16000"},
    }
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
        async with http.post(
            url, json=body,
            headers={"Authorization": f"Bearer {key}", "X-DashScope-SSE": "disable"},
        ) as resp:
            if resp.status != 200:
                raise RuntimeError(f"qwen_asr_status_{resp.status}")
            payload = await resp.json()
    raw_text = payload.get("text") or payload.get("output", {}).get("text") or ""
    fixed_text = normalize_asr_text(raw_text)
    hotword_fixes: list[dict[str, str]] = []
    for pattern, replacement in _NORMALIZATION_RULES:
        _, n = pattern.subn(replacement, raw_text)
        if n:
            hotword_fixes.append({"pattern": pattern.pattern, "replacement": replacement})
    return {
        "text": fixed_text,
        "raw_text": raw_text,
        "hotword_fixes": hotword_fixes,
        "asr_latency_ms": round((time.monotonic() - started) * 1000, 1),
        "convert_note": convert_note,
    }


async def synthesize_web_audio(text: str) -> dict[str, Any]:
    """MiniMax t2a_v2, fixed moss / 24kHz / speed 1.2 (spec); falls back to qwen TTS
    (24kHz wav) when MINIMAX_API_KEY is absent so the web roundtrip stays testable."""
    started = time.monotonic()
    minimax_key = os.getenv("MINIMAX_API_KEY", "")
    if minimax_key:
        group_id = os.getenv("MINIMAX_GROUP_ID", "")
        url = f"{MINIMAX_T2A_URL}?GroupId={group_id}" if group_id else MINIMAX_T2A_URL
        body = {
            "model": os.getenv("MINIMAX_TTS_MODEL", "speech-02-turbo"),
            "text": text,
            "stream": False,
            "voice_setting": {
                "voice_id": resolve_minimax_voice_id(),
                "speed": resolve_minimax_tts_speed(),
                "vol": 1.0,
                "pitch": 0,
            },
            "audio_setting": {"sample_rate": 24000, "bitrate": 128000, "format": "mp3", "channel": 1},
        }
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
            async with http.post(
                url, json=body, headers={"Authorization": f"Bearer {minimax_key}"}
            ) as resp:
                payload = await resp.json()
                if resp.status != 200 or payload.get("base_resp", {}).get("status_code", 0) != 0:
                    raise RuntimeError(f"minimax_tts_error: {str(payload)[:200]}")
        audio = bytes.fromhex(payload["data"]["audio"])
        return {
            "audio_base64": base64.b64encode(audio).decode(),
            "audio_mime": "audio/mpeg",
            "provider": "minimax_moss",
            "tts_latency_ms": round((time.monotonic() - started) * 1000, 1),
        }
    return await _synthesize_qwen_fallback(text, started)


async def _synthesize_qwen_fallback(text: str, started: float) -> dict[str, Any]:
    import io
    import wave

    import dashscope

    key = os.environ.get("DASHSCOPE_API_KEY", "")
    if not key:
        raise RuntimeError("minimax_api_key_missing and no dashscope fallback key")
    client = dashscope.Client(
        api_key=key, workspace=os.environ.get("DASHSCOPE_TTS_WORKSPACE") or None,
        region="cn-beijing", timeout=30,
    )
    session = client.audio.tts.connect(
        model=os.getenv("QWEN_TTS_MODEL", "qwen-audio-3.1-tts-flash"),
        voice=os.getenv("QWEN_TTS_VOICE", "longanhuan_v3.1"),
        format="pcm", sample_rate=24000, timeout=30,
    )
    session.__enter__()
    session.send_text(text)
    session.stop()
    pcm = bytearray()
    for chunk in session.audio_chunks():
        pcm.extend(chunk)
    session.close()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(bytes(pcm))
    return {
        "audio_base64": base64.b64encode(buf.getvalue()).decode(),
        "audio_mime": "audio/wav",
        "provider": "qwen_fallback",
        "tts_latency_ms": round((time.monotonic() - started) * 1000, 1),
    }


async def voice_turn(
    state: LiveSessionState, audio_bytes: bytes, mime_type: str = "audio/webm"
) -> dict[str, Any]:
    """One-shot listen -> think/bookkeep -> speak roundtrip with segment latencies."""
    asr = await transcribe_web_audio(audio_bytes, mime_type)
    step = await step_live_session(state, asr["text"])
    tts: dict[str, Any] = {}
    if step["agent_reply"]:
        tts = await synthesize_web_audio(step["agent_reply"])
    return {
        "transcript_text": asr["text"],
        "raw_asr_text": asr["raw_text"],
        "hotword_fixes": asr["hotword_fixes"],
        "agent_reply": step["agent_reply"],
        "audio_base64": tts.get("audio_base64"),
        "audio_mime": tts.get("audio_mime"),
        "tts_provider": tts.get("provider"),
        "state": step["state"],
        "goal_state": step["goal_state"],
        "hangup_reason": step["hangup_reason"],
        "can_finish": step["can_finish"],
        "guardrails_triggered": step["guardrails_triggered"],
        "latency_ms": {
            "asr": asr["asr_latency_ms"],
            "llm": step.get("llm_latency_ms"),
            "llm_first_token": step.get("llm_first_token_ms"),
            "extract": step.get("extract_latency_ms"),
            "tts": tts.get("tts_latency_ms"),
        },
    }
