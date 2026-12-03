#!/usr/bin/env python3
"""Persistent warm TTS worker (JSON-lines over stdin/stdout) to eliminate cold Python/dashscope startup.

Supports:
  1. MiniMax t2a_v2 when MINIMAX_API_KEY is configured (voice = MINIMAX_VOICE_ID or MINIMAX_VOICE or 'moss')
  2. DashScope Qwen TTS (24kHz WAV) with a pre-initialized dashscope.Client kept warm across turns.
"""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import time
import urllib.request
import wave

_DASHSCOPE_CLIENT = None


def _get_dashscope_client():
    global _DASHSCOPE_CLIENT
    if _DASHSCOPE_CLIENT is None:
        import dashscope

        key = os.getenv("DASHSCOPE_TTS_API_KEY") or os.getenv("DASHSCOPE_API_KEY") or ""
        if not key:
            raise RuntimeError("dashscope_tts_key_missing")
        workspace = os.getenv("DASHSCOPE_TTS_WORKSPACE") or os.getenv("DASHSCOPE_WORKSPACE") or None
        _DASHSCOPE_CLIENT = dashscope.Client(
            api_key=key,
            workspace=workspace,
            region="cn-beijing",
            timeout=25,
        )
    return _DASHSCOPE_CLIENT


def _spoken(text: str) -> str:
    """TTS-only spoken-form rewrite (e.g. RTX 4070 -> 四零七零); never alters subtitles."""
    try:
        from pathlib import Path

        root = Path(__file__).resolve().parents[4]
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from services.inquiry.phone_agent.tts_normalize import normalize_for_tts

        return normalize_for_tts(text)
    except Exception:
        return text


def _build_voice_setting(speed, voice_id_override, vol, pitch, emotion_override) -> dict:
    voice_id = (
        voice_id_override.strip()
        or os.getenv("MINIMAX_VOICE_ID")
        or os.getenv("MINIMAX_VOICE")
        or "Chinese (Mandarin)_Southern_Young_Man"
    )
    voice_setting = {
        "voice_id": voice_id,
        "speed": max(0.5, min(2.0, float(speed))),
        "vol": max(0.5, min(2.0, float(vol))),
        "pitch": max(-12, min(12, int(pitch))),
    }
    emotion = (emotion_override or os.getenv("MINIMAX_TTS_EMOTION", "")).strip()
    if emotion:
        voice_setting["emotion"] = emotion
    return voice_setting


class _BidiClient:
    """P1-2：复用 MiniMax t2a_v2_bidi 长连接（与真机 minimax_tts.py 同协议、continuous_sound）。

    同一组声学参数复用同一条连接（task_continue + task_flush），参数变化才重建；
    任何异常由调用方回退到 REST，保证网页调试不会因 bidi 故障中断。
    """

    URL = os.getenv("MINIMAX_TTS_WS_URL", "wss://api.minimax.cn/ws/v1/t2a_v2_bidi")

    def __init__(self) -> None:
        self._ws = None
        self._key = None

    def _close(self) -> None:
        if self._ws is not None:
            try:
                self._ws.close()
            except Exception:
                pass
        self._ws = None
        self._key = None

    def _open(self, voice_setting: dict) -> None:
        from websockets.sync.client import connect

        self._close()
        ws = connect(
            self.URL,
            additional_headers={"Authorization": f"Bearer {os.getenv('MINIMAX_API_KEY', '')}"},
            proxy=None,
            open_timeout=10,
            close_timeout=1,
        )
        json.loads(ws.recv(timeout=10))  # connected_success
        ws.send(json.dumps({
            "event": "task_start",
            "model": os.getenv("MINIMAX_TTS_MODEL", "speech-2.8-hd"),
            "continuous_sound": True,
            "voice_setting": voice_setting,
            "audio_setting": {"sample_rate": 24000, "bitrate": 128000, "format": "mp3", "channel": 1},
            "language_boost": os.getenv("MINIMAX_TTS_LANG_BOOST", "auto"),
        }))
        while True:
            ev = json.loads(ws.recv(timeout=10))
            code = (ev.get("base_resp") or {}).get("status_code")
            if code not in (0, None):
                ws.close()
                raise RuntimeError(f"bidi task_start error {code}")
            if ev.get("event") == "task_started":
                break
        self._ws = ws
        self._key = json.dumps(voice_setting, sort_keys=True)

    def synth(self, text: str, voice_setting: dict) -> bytes:
        key = json.dumps(voice_setting, sort_keys=True)
        if self._ws is None or self._key != key:
            self._open(voice_setting)
        try:
            self._ws.send(json.dumps({"event": "task_continue", "text": text}))
            self._ws.send(json.dumps({"event": "task_flush"}))
            audio = bytearray()
            while True:
                ev = json.loads(self._ws.recv(timeout=20))
                code = (ev.get("base_resp") or {}).get("status_code")
                if code not in (0, None):
                    raise RuntimeError(f"bidi error {code}")
                name = ev.get("event", "")
                if name == "task_continued":
                    chunk = (ev.get("data") or {}).get("audio") or ""
                    if chunk:
                        audio.extend(bytes.fromhex(chunk))
                elif name == "task_flushed":
                    break
                elif name == "task_finished":
                    self._close()
                    break
            if not audio:
                raise RuntimeError("bidi empty audio")
            return bytes(audio)
        except Exception:
            self._close()
            raise


_BIDI = _BidiClient()


def _synth_minimax(
    text: str,
    speed: float,
    *,
    voice_id_override: str = "",
    vol: float = 1.0,
    pitch: int = 0,
    emotion_override: str = "",
) -> tuple[str, str, str]:
    text = _spoken(text)
    voice_setting = _build_voice_setting(speed, voice_id_override, vol, pitch, emotion_override)
    if os.getenv("MINIMAX_TTS_DAEMON_BIDI", "1").strip().lower() not in ("0", "false", "no"):
        try:
            audio = _BIDI.synth(text, voice_setting)
            return base64.b64encode(audio).decode("ascii"), "audio/mpeg", "minimax_moss"
        except Exception as err:  # fall back to REST, never break the page
            sys.stderr.write(f"tts_daemon bidi fallback to REST: {str(err)[:160]}\n")
            sys.stderr.flush()
    api_key = os.getenv("MINIMAX_API_KEY", "")
    group_id = os.getenv("MINIMAX_GROUP_ID", "")
    url = f"https://api.minimax.chat/v1/t2a_v2?GroupId={group_id}" if group_id else "https://api.minimax.chat/v1/t2a_v2"
    payload = json.dumps(
        {
            "model": os.getenv("MINIMAX_TTS_MODEL", "speech-2.8-hd"),
            "text": text,
            "stream": False,
            "continuous_sound": True,
            "voice_setting": voice_setting,
            "audio_setting": {"sample_rate": 24000, "bitrate": 128000, "format": "mp3", "channel": 1},
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("base_resp", {}).get("status_code", 0) != 0:
        raise RuntimeError(f"minimax_tts_error: {str(data)[:160]}")
    audio_bytes = bytes.fromhex(data["data"]["audio"])
    return base64.b64encode(audio_bytes).decode("ascii"), "audio/mpeg", "minimax_moss"


def _synth_qwen(text: str) -> tuple[str, str, str]:
    client = _get_dashscope_client()
    session = client.audio.tts.connect(
        model=os.getenv("QWEN_TTS_MODEL", "qwen-audio-3.1-tts-flash"),
        voice=os.getenv("QWEN_TTS_VOICE", "longanhuan_v3.1"),
        format="pcm",
        sample_rate=24000,
        timeout=25,
    )
    session.__enter__()
    try:
        session.send_text(text)
        session.stop()
        pcm = bytearray()
        for chunk in session.audio_chunks():
            pcm.extend(chunk)
    finally:
        session.close()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(bytes(pcm))
    return base64.b64encode(buf.getvalue()).decode("ascii"), "audio/wav", "qwen_warm_24k"


def main() -> None:
    # Pre-warm DashScope client on startup if MiniMax key is absent
    if not os.getenv("MINIMAX_API_KEY"):
        try:
            _get_dashscope_client()
        except Exception:
            pass

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req_id = ""
        started = time.monotonic()
        try:
            req = json.loads(line)
            req_id = str(req.get("id", ""))
            text = str(req.get("text", "")).strip()
            speed = float(req.get("speed") or os.getenv("MINIMAX_TTS_SPEED", "1.0"))
            voice_id_override = str(req.get("voice_id") or "")
            vol = float(req.get("vol") if req.get("vol") is not None else os.getenv("MINIMAX_TTS_VOL", "1.0"))
            pitch = int(req.get("pitch") if req.get("pitch") is not None else 0)
            emotion_override = str(req.get("emotion") or "")
            if not text:
                raise ValueError("text_required")
            if os.getenv("MINIMAX_API_KEY"):
                b64, mime, provider = _synth_minimax(
                    text,
                    speed,
                    voice_id_override=voice_id_override,
                    vol=vol,
                    pitch=pitch,
                    emotion_override=emotion_override,
                )
            else:
                b64, mime, provider = _synth_qwen(text)
            out = {
                "id": req_id,
                "ok": True,
                "audio_base64": b64,
                "audio_mime": mime,
                "provider": provider,
                "tts_latency_ms": round((time.monotonic() - started) * 1000, 1),
            }
        except Exception as err:
            out = {
                "id": req_id,
                "ok": False,
                "error": str(err)[:240],
                "tts_latency_ms": round((time.monotonic() - started) * 1000, 1),
            }
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
