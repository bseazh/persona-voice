#!/usr/bin/env python
"""Pre-render the fixed opening line into the opening-audio cache (M9-G task 3).

Run on the server after deploy so the FIRST real call already gets the 0 ms
cached opening (later calls with an edited opening self-render during ring
time and fall back to live TTS once).

    .venv-agent/bin/python scripts/precache-opening-audio.py            # profile opening
    .venv-agent/bin/python scripts/precache-opening-audio.py --text "你好，请问…"
    .venv-agent/bin/python scripts/precache-opening-audio.py --asr      # + ASR pronunciation check
    .venv-agent/bin/python scripts/precache-opening-audio.py --list     # show cache entries

Needs MINIMAX_API_KEY (+ voice/model/speed env) in .env — the same values the
agent reads, so the WAV matches live synthesis bit-for-bit in voice params.
`--asr` additionally needs a DashScope key (DASHSCOPE_API_KEY) for QwenSTT.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "agent"))
os.environ.setdefault("OPENING_AUDIO_CACHE", "1")

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from minimax_tts import MinimaxTTS  # noqa: E402
from opening_audio import OpeningAudio, cache_dir, load_wav, pcm_to_frames  # noqa: E402


def _profile_opening(path: Path, supplier: str | None) -> str | None:
    raw = json.loads(path.read_text(encoding="utf-8"))
    template = ((raw.get("prompt_config") or {}).get("opening_template") or "").strip()
    if not template:
        return None
    if "{supplier_name}" in template and not supplier:
        return None  # per-supplier openings are rendered at call time, not pre-cached
    return template.replace("{supplier_name}", supplier or "").replace(
        "{buyer_identity}", raw.get("buyer_identity") or ""
    )


async def _asr_check(pcm: bytes, sample_rate: int) -> str | None:
    """Transcribe the cached WAV with Qwen batch ASR (pronunciation evidence)."""
    try:
        from livekit import rtc
        from qwen_stt import QwenSTT
    except Exception as exc:  # pragma: no cover - optional diagnostic
        print(f"  [asr] unavailable: {type(exc).__name__}")
        return None
    frames = pcm_to_frames(pcm, sample_rate)
    combined = rtc.combine_audio_frames(frames)
    resampler = rtc.AudioResampler(combined.sample_rate, 16000, num_channels=1)
    out = resampler.push(combined) + resampler.flush()
    try:
        event = await QwenSTT().recognize(buffer=list(out), language="zh")
    except Exception as exc:
        print(f"  [asr] failed: {type(exc).__name__}")
        return None
    return (event.alternatives[0].text if event.alternatives else "") or ""


async def _run(args: argparse.Namespace) -> int:
    texts: list[str] = list(args.text)
    if not texts and not args.list:
        opening = _profile_opening(Path(args.profile), args.supplier)
        if opening:
            texts.append(opening)
    if args.list or not texts:
        directory = cache_dir()
        entries = sorted(directory.glob("*.wav")) if directory.exists() else []
        print(f"cache dir: {directory} ({len(entries)} entr{'y' if len(entries) == 1 else 'ies'})")
        for entry in entries:
            try:
                with wave.open(str(entry), "rb") as src:
                    seconds = src.getnframes() / src.getframerate()
                    print(f"  {entry.name}  {seconds:.2f}s  {src.getframerate()}Hz")
            except Exception as exc:
                print(f"  {entry.name}  (unreadable: {type(exc).__name__})")
        return 0

    tts = MinimaxTTS(key=os.getenv("MINIMAX_API_KEY") or None)
    if not tts.api_key:
        print("MINIMAX_API_KEY missing in .env", file=sys.stderr)
        return 2
    failures = 0
    for text in texts:
        opening = OpeningAudio(tts, text)
        if not opening.enabled:
            print("opening cache disabled or text empty", file=sys.stderr)
            return 2
        opening.start()
        frames = await opening.frames(timeout=90)
        if frames is None:
            print(f"[FAIL] {text}  source={opening.source}")
            failures += 1
            continue
        count = len([f async for f in frames])
        path = cache_dir() / f"{opening._key}.wav"  # noqa: SLF001 - diagnostic script
        print(f"[OK] source={opening.source} frames={count} → {path}")
        print(f"     text: {text}")
        if args.asr:
            pcm = load_wav(path, opening._sample_rate)  # noqa: SLF001
            heard = await _asr_check(pcm, opening._sample_rate) if pcm else None
            print(f"     heard: {heard if heard is not None else '(n/a)'}")
            if heard:
                bad = [w for w in ("四千零七十", "四千零八十", "四千零九十", "三千零九十") if w in heard]
                if bad:
                    failures += 1
                    print(f"     [FAIL] wrong reading detected: {bad}")
    await tts.aclose()
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--text", action="append", default=[], help="opening text to render (repeatable)")
    parser.add_argument("--profile", default=str(ROOT / "services/inquiry/profiles/workstation_rental_dual.json"))
    parser.add_argument("--supplier", help="substitute {supplier_name} for per-supplier openings")
    parser.add_argument("--asr", action="store_true", help="transcribe the result with Qwen ASR")
    parser.add_argument("--list", action="store_true", help="only list cache entries")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
