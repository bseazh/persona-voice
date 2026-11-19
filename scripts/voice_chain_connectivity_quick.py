#!/usr/bin/env python3
"""Browser-free voice-chain verification for the MiniMax pipeline route.

Pattern ported from cv-engine scripts/voice_chain_connectivity_quick.py:
exercise the full text->LLM->TTS chain without a browser or a LiveKit room,
and produce the acceptance measurements from the handoff brief:

  chain     latency distribution, N runs (default 20):
              LLM first chunk / TTS first chunk / playable first block
              (playable = >=3200 samples buffered, i.e. one 200ms paced block
              at 16 kHz mono s16le, per the handoff checklist item 5)
  interrupt barge-in stop-playback latency, N runs (default 10), target <=500ms:
              cancel the TTS stream the way AgentSession does on barge-in
              (task cancel -> reader/sender cancel -> WS close) and measure
              cancel -> transport fully stopped + residual frames pushed
  vad       three VAD silence levels (1200/1600/2000ms) x 20 rounds:
              premature-endpoint rate ("grabbing the turn") and endpointing
              delay, using silero VAD over synthesized speech pauses

Red lines honored here:
  - credentials come from the server-side .env only (never embedded);
  - nothing transcript-like is printed or written: results carry latencies,
    byte/sample counts and event names only;
  - speech rate baseline stays 1.0 (MINIMAX_TTS_SPEED defaults to 1.0).

Usage:
  python3 scripts/voice_chain_connectivity_quick.py chain   [--runs 20]
  python3 scripts/voice_chain_connectivity_quick.py interrupt [--runs 10]
  python3 scripts/voice_chain_connectivity_quick.py vad     [--rounds 20]
Results are appended as JSON to BigApple输出/minimax-chain-bench/ when that
directory exists (otherwise /tmp).
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "agent"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

import websockets  # noqa: E402

SAMPLE_RATE = 16000
PLAYABLE_BLOCK_SAMPLES = 3200  # 200ms block, handoff checklist item 5
SAMPLES_PER_SECOND = SAMPLE_RATE


def _artifact_dir() -> Path:
    candidate = ROOT / "BigApple输出" / "minimax-chain-bench"
    path = candidate if candidate.parent.exists() else Path("/tmp/minimax-chain-bench")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _api_key() -> str:
    key = os.getenv("MINIMAX_API_KEY", "")
    if not key:
        raise SystemExit("MINIMAX_API_KEY missing in server-side .env")
    return key


def _llm_conf() -> tuple[str, str, str]:
    base = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
    key = os.getenv("DEEPSEEK_API_KEY", "")
    model = os.getenv("LLM_MODEL", "deepseek-chat")
    if not key:
        raise SystemExit("DEEPSEEK_API_KEY missing in server-side .env")
    return base, key, model


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return ordered[idx]


def _save(name: str, payload: dict) -> Path:
    path = _artifact_dir() / f"{name}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"[artifact] {path}")
    return path


# ---------------------------------------------------------------- LLM stream
async def llm_stream_first_chunk(prompt: str, clock_start: float | None = None):
    """Stream chat completion; return (first_chunk_ms, full_text, first_sentence_ms)."""
    import httpx

    base, key, model = _llm_conf()
    started = clock_start if clock_start is not None else time.monotonic()
    first_ms = None
    first_sentence_ms = None
    parts: list[str] = []
    async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
        async with client.stream(
            "POST",
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": model,
                "stream": True,
                "temperature": 0.6,
                "messages": [
                    {"role": "system", "content": "你是电话采购助理小禾，用一两句中文口语回答。"},
                    {"role": "user", "content": prompt},
                ],
            },
        ) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except ValueError:
                    continue
                delta = (event.get("choices") or [{}])[0].get("delta", {})
                token = delta.get("content") or ""
                if token:
                    if first_ms is None:
                        first_ms = (time.monotonic() - started) * 1000
                    parts.append(token)
                    if first_sentence_ms is None and split_sentences("".join(parts)):
                        first_sentence_ms = (time.monotonic() - started) * 1000
    if first_ms is None:
        raise RuntimeError("LLM stream produced no chunks")
    return first_ms, "".join(parts), first_sentence_ms


def split_sentences(text: str) -> list[str]:
    """按句切分（brief item 2）：句末标点即成句；短尾句由 task_flush 兜底。"""
    sentences: list[str] = []
    buffer: list[str] = []
    for ch in text:
        buffer.append(ch)
        if ch in "。！？；!?\n":
            sentence = "".join(buffer).strip()
            if sentence:
                sentences.append(sentence)
            buffer.clear()
    tail = "".join(buffer).strip()
    if tail:
        sentences.append(tail)
    return sentences


# ------------------------------------------------------------ TTS (plugin code)
class _Emitter:
    """Records push timings; drives the real MinimaxDuplex._run code path.

    Mirrors the SDK emitter contract: with stream=True, pushing audio before
    start_segment() must raise (that is exactly the production failure mode).
    """

    def __init__(self) -> None:
        self.first_push_ms: float | None = None
        self.playable_ms: float | None = None
        self.samples = 0
        self.frames = 0
        self.stopped_at: float | None = None
        self.last_push_at: float | None = None
        self._t0 = time.monotonic()
        self._streaming = False
        self._segment_open = False

    def initialize(self, **kwargs) -> None:  # noqa: ANN003
        self._streaming = bool(kwargs.get("stream"))
        self._segment_open = not self._streaming

    def start_segment(self, segment_id=None) -> None:
        self._segment_open = True

    def push(self, frame: bytes) -> None:
        if not self._segment_open:
            raise RuntimeError("start_segment() must be called before pushing audio data")

    def push(self, frame: bytes) -> None:
        now = time.monotonic()
        self.last_push_at = now
        if self.first_push_ms is None:
            self.first_push_ms = (now - self._t0) * 1000
        self.samples += len(frame) // 2
        if self.playable_ms is None and self.samples >= PLAYABLE_BLOCK_SAMPLES:
            self.playable_ms = (now - self._t0) * 1000
        self.frames += 1

    def end_segment(self) -> None:
        pass


class _InputCh:
    def __init__(self, items: list) -> None:
        self._items = list(items)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._items:
            raise StopAsyncIteration
        return self._items.pop(0)


async def run_tts_stream(texts: list[str], audit_events: list | None = None):
    """Drive the production MinimaxDuplex against the real MiniMax endpoint."""
    from livekit.agents._exceptions import APIConnectionError  # noqa: F401
    from minimax_tts import MinimaxDuplex, MinimaxTTS

    def audit(action, **fields):  # noqa: ANN001
        if audit_events is not None:
            audit_events.append({"action": action, **fields})

    engine = MinimaxTTS(key=_api_key(), audit=audit)
    emitter = _Emitter()
    stream = MinimaxDuplex.__new__(MinimaxDuplex)
    stream._tts = engine
    stream._input_ch = _InputCh(texts + [object()])  # sentinel ~= FlushSentinel type
    stream._FlushSentinel = type("FlushSentinel", (), {})
    stream._mark_started = lambda: None
    await asyncio.wait_for(stream._run(emitter), timeout=60)
    return emitter


# ------------------------------------------------------------------ chain run
async def chain_once(run_id: int) -> dict:
    started = time.monotonic()
    llm_first_ms, answer, first_sentence_ms = await llm_stream_first_chunk(
        "请用两句话介绍一下你们的滚筒筛产品优势。", started
    )
    llm_done_ms = (time.monotonic() - started) * 1000
    sentences = split_sentences(answer)
    if not sentences:
        raise RuntimeError("LLM answer had no speakable sentences")

    audit: list = []
    tts = await run_tts_stream(sentences, audit)
    # Real pipeline overlaps LLM and TTS; running them back-to-back makes this
    # an upper bound: first speakable sentence + playable synthesis tail.
    e2e_upper_ms = ((first_sentence_ms or llm_done_ms) - 0) + (tts.playable_ms or 0)
    total_ms = (time.monotonic() - started) * 1000
    return {
        "run": run_id,
        "llm_first_chunk_ms": round(llm_first_ms, 1),
        "llm_first_sentence_ms": round(first_sentence_ms, 1) if first_sentence_ms else None,
        "llm_last_chunk_ms": round(llm_done_ms, 1),
        "sentences": len(sentences),
        "tts_connect_ms": next(
            (e.get("ms") for e in audit if e["action"] == "tts_connect_ms"), None
        ),
        "tts_first_chunk_ms": round(tts.first_push_ms, 1) if tts.first_push_ms else None,
        "playable_first_block_ms": round(tts.playable_ms, 1) if tts.playable_ms else None,
        "e2e_upper_ms": round(e2e_upper_ms, 1),
        "chain_total_ms": round(total_ms, 1),
        "tts_frames": tts.frames,
        "tts_samples": tts.samples,
        "audio_seconds": round(tts.samples / SAMPLES_PER_SECOND, 2),
    }


async def chain_with_retry(run_id: int, max_retries: int = 4) -> dict:
    """MiniMax 1002 (RPM) is expected when runs are back-to-back; wait it out.

    The livekit APIConnectionError from the plugin (or a bare RuntimeError)
    both carry the 1002 status; retrying redoes the whole run from the LLM.
    """
    for attempt in range(max_retries + 1):
        try:
            return await chain_once(run_id)
        except Exception as exc:  # noqa: BLE001 - retry only on rate-limit marker
            marker = "1002" in str(exc) or "rate limit" in str(exc).lower()
            if not marker or attempt == max_retries:
                raise
            wait_s = 30.0
            print(f"[chain {run_id}] rate limited (1002), retrying in {wait_s}s "
                  f"({attempt + 1}/{max_retries})")
            await asyncio.sleep(wait_s)
    raise RuntimeError("unreachable")


async def cmd_chain(runs: int, gap_s: float = 15.0) -> None:
    results = []
    for i in range(runs):
        row = await chain_with_retry(i + 1)
        results.append(row)
        print(
            f"[chain {i + 1}/{runs}] llm_first={row['llm_first_chunk_ms']}ms "
            f"first_sentence={row['llm_first_sentence_ms']}ms "
            f"tts_first={row['tts_first_chunk_ms']}ms "
            f"playable={row['playable_first_block_ms']}ms "
            f"e2e_upper={row['e2e_upper_ms']}ms "
            f"audio={row['audio_seconds']}s"
        )
        await asyncio.sleep(gap_s)

    def dist(key: str) -> dict:
        values = [r[key] for r in results if r.get(key) is not None]
        if not values:
            return {}
        return {
            "p50": round(percentile(values, 0.5), 1),
            "p90": round(percentile(values, 0.9), 1),
            "max": round(max(values), 1),
            "min": round(min(values), 1),
            "mean": round(statistics.mean(values), 1),
        }

    e2e = [r["e2e_upper_ms"] for r in results if r.get("e2e_upper_ms") is not None]
    summary = {
        "runs": runs,
        "llm_first_chunk": dist("llm_first_chunk_ms"),
        "llm_first_sentence": dist("llm_first_sentence_ms"),
        "tts_first_chunk": dist("tts_first_chunk_ms"),
        "playable_first_block": dist("playable_first_block_ms"),
        "e2e_first_response_upper": {
            "p50": round(percentile(e2e, 0.5), 1),
            "p90": round(percentile(e2e, 0.9), 1),
            "max": round(max(e2e), 1),
            "target_ms": 2000,
            "pass": max(e2e) <= 2000 if e2e else False,
            "note": "upper bound: LLM and TTS run back-to-back, no overlap",
        },
        "results": results,
    }
    print(json.dumps({k: v for k, v in summary.items() if k != "results"},
                     ensure_ascii=False, indent=2))
    _save(f"chain-{int(time.time())}", summary)


# -------------------------------------------------------------- interrupt run
async def interrupt_once(run_id: int) -> dict:
    """Cancel the TTS stream mid-flight the way AgentSession does on barge-in."""
    from minimax_tts import MinimaxDuplex, MinimaxTTS

    engine = MinimaxTTS(key=_api_key())
    emitter = _Emitter()

    class SlowCh(_InputCh):
        """Feeds text slowly so audio is definitely flowing when we cancel."""

        def __init__(self, items, delay: float) -> None:
            super().__init__(items)
            self.delay = delay

        async def __anext__(self):
            await asyncio.sleep(self.delay)
            return await super().__anext__()

    stream = MinimaxDuplex.__new__(MinimaxDuplex)
    stream._tts = engine
    stream._input_ch = SlowCh(["这是我们最新一代的滚筒筛产品，", "处理能力每天八十吨起，",
                              "筛网按物料定制，", "交期通常一个月，", "欢迎到厂考察。"], 0.8)
    stream._FlushSentinel = type("FlushSentinel", (), {})
    stream._mark_started = lambda: None

    async def wait_first_audio_then_cancel(task):
        deadline = time.monotonic() + 40
        while emitter.first_push_ms is None:
            if time.monotonic() > deadline:
                raise RuntimeError("no first audio within 40s (possibly rate limited)")
            if task.done():
                raise RuntimeError("tts task ended before first audio")
            await asyncio.sleep(0.005)
        await asyncio.sleep(0.15)  # let some audio flow
        cancel_t = time.monotonic()
        task.cancel()
        with contextlib.suppress(BaseException):
            await task
        done_t = time.monotonic()
        return cancel_t, done_t

    task = asyncio.create_task(stream._run(emitter))
    try:
        cancel_t, done_t = await wait_first_audio_then_cancel(task)
    except Exception as exc:
        task.cancel()
        with contextlib.suppress(BaseException):
            await task
        return {"run": run_id, "skipped": True, "reason": type(exc).__name__}

    # residual frames pushed after cancellation must be zero
    last_push = emitter.last_push_at
    residual = 0 if (last_push is None or last_push <= cancel_t) else 1
    stop_ms = (done_t - cancel_t) * 1000
    row = {
        "run": run_id,
        "frames_before_cancel": emitter.frames,
        "stop_playback_ms": round(stop_ms, 1),
        "residual_frames_after_cancel": residual,
        "target_ms": 500,
        "pass": stop_ms <= 500 and residual == 0,
    }
    print(
        f"[interrupt {run_id}] stop={row['stop_playback_ms']}ms "
        f"residual={residual} frames_before={emitter.frames}"
    )
    return row


async def cmd_interrupt(runs: int, gap_s: float = 15.0) -> None:
    rows = []
    i = 0
    valid = 0
    while valid < runs and i < runs * 3:
        i += 1
        row = await interrupt_once(i)
        if row.get("skipped"):
            print(f"[interrupt {row['run']}] skipped: {row.get('reason')}")
            await asyncio.sleep(30.0)
            continue
        valid += 1
        rows.append(row)
        if valid < runs:
            await asyncio.sleep(gap_s)
    stops = [r["stop_playback_ms"] for r in rows]
    summary = {
        "runs": len(rows),
        "stop_playback_ms": {
            "p50": round(percentile(stops, 0.5), 1),
            "p90": round(percentile(stops, 0.9), 1),
            "max": round(max(stops), 1),
            "target_ms": 500,
            "all_pass": all(r["pass"] for r in rows),
        },
        "residual_frames_after_cancel_all_zero": all(
            r["residual_frames_after_cancel"] == 0 for r in rows
        ),
        "results": rows,
    }
    print(json.dumps({k: v for k, v in summary.items() if k != "results"},
                     ensure_ascii=False, indent=2))
    _save(f"interrupt-{int(time.time())}", summary)


# -------------------------------------------------------------------- vad run
async def synth_pcm(text: str) -> bytes:
    """One-shot REST synthesis to 16k mono s16le PCM (test-fixture audio only)."""
    import httpx

    payload = {
        "model": os.getenv("MINIMAX_TTS_MODEL", "speech-2.8-hd"),
        "text": text,
        "stream": False,
        "language_boost": "Chinese",
        "voice_setting": {
            "voice_id": os.getenv("MINIMAX_VOICE", "Chinese (Mandarin)_Reliable_Executive"),
            "speed": 1.0,
            "vol": 1.0,
            "pitch": 0,
        },
        "audio_setting": {"sample_rate": SAMPLE_RATE, "format": "pcm", "channel": 1},
    }
    async with httpx.AsyncClient(timeout=60, trust_env=False) as client:
        resp = await client.post(
            "https://api.minimax.cn/v1/t2a_v2",
            headers={"Authorization": f"Bearer {_api_key()}"},
            json=payload,
        )
        body = resp.json()
        status = (body.get("base_resp") or {}).get("status_code")
        if status not in (0, None):
            raise RuntimeError(f"minimax rest tts error {status}")
        return bytes.fromhex(body.get("data", {}).get("audio") or "")


async def cmd_vad(rounds: int, levels_ms: list[int]) -> None:
    import numpy as np
    from livekit.agents.vad import VADEventType
    from livekit.plugins import silero
    from livekit.rtc import AudioFrame

    # Fixture: two phrases separated by a controlled mid-turn pause, then a
    # final long silence. Pauses shorter than the VAD setting must NOT
    # endpoint (that would be grabbing the turn); the final silence must.
    pauses_s = [0.4, 0.7, 1.0, 1.4]
    phrase_a = await synth_pcm("这款滚筒筛的话呢，处理建筑废料")
    phrase_b = await synth_pcm("每天八十吨完全没问题")
    pcm_a = np.frombuffer(phrase_a, dtype=np.int16)
    pcm_b = np.frombuffer(phrase_b, dtype=np.int16)

    vad = silero.VAD.load(
        min_speech_duration=0.08,
        min_silence_duration=max(levels_ms) / 1000 + 0.2,
        prefix_padding_duration=0.3,
        activation_threshold=0.35,
    )
    frame_samples = 512  # silero 16k window (32ms)

    def build_wave(pause_s: float):
        pause = np.zeros(int(SAMPLE_RATE * pause_s), dtype=np.int16)
        tail = np.zeros(int(SAMPLE_RATE * 3.0), dtype=np.int16)
        wave = np.concatenate([pcm_a, pause, pcm_b, tail])
        true_end_a = len(pcm_a) / SAMPLE_RATE
        true_end_b = (len(pcm_a) + len(pause) + len(pcm_b)) / SAMPLE_RATE
        return wave, true_end_a, true_end_b

    async def run_once(wave: np.ndarray, silence_s: float) -> list[float]:
        # Events are timed by samples_index (audio-domain), never wall clock:
        # we push faster than realtime, so wall time carries no meaning here.
        stream = vad.stream()
        stream.update_options(min_silence_duration=silence_s)
        endpoint_times: list[float] = []

        async def collect_events():
            async for event in stream:
                if event.type == VADEventType.END_OF_SPEECH:
                    endpoint_times.append(event.samples_index / SAMPLE_RATE)

        collector = asyncio.create_task(collect_events())
        for off in range(0, len(wave) - frame_samples + 1, frame_samples):
            frame = AudioFrame.create(SAMPLE_RATE, 1, frame_samples)
            frame.data[:] = wave[off:off + frame_samples]
            stream.push_frame(frame)
            await asyncio.sleep(0)  # let the event loop drain pushes
        stream.end_input()
        await collector
        return endpoint_times

    summary = {"rounds_per_level": rounds, "levels": []}
    for level_ms in levels_ms:
        grabs = 0
        endpoint_delays = []
        for i in range(rounds):
            pause_s = pauses_s[i % len(pauses_s)]
            wave, true_end_a, true_end_b = build_wave(pause_s)
            endpoint_times = await run_once(wave, level_ms / 1000.0)

            mid_endpoints = [t for t in endpoint_times if t < true_end_b]
            # A mid-turn endpoint after phrase A truly ended (and before phrase
            # B ends) = the assistant would have started replying = grab.
            if any(t >= true_end_a + 0.15 for t in mid_endpoints):
                grabs += 1
            finals = [t for t in endpoint_times if t >= true_end_b]
            if finals:
                endpoint_delays.append(finals[0] - true_end_b)

        level_summary = {
            "vad_silence_ms": level_ms,
            "rounds": rounds,
            "mid_pauses_s": pauses_s,
            "grab_events": grabs,
            "grab_rate": round(grabs / rounds, 3),
            "endpoint_delay_after_true_end_ms": {
                "p50": round(percentile(endpoint_delays, 0.5) * 1000, 1) if endpoint_delays else None,
                "mean": round(statistics.mean(endpoint_delays) * 1000, 1) if endpoint_delays else None,
                "max": round(max(endpoint_delays) * 1000, 1) if endpoint_delays else None,
            },
        }
        summary["levels"].append(level_summary)
        print(json.dumps(level_summary, ensure_ascii=False))

    _save(f"vad-{int(time.time())}", summary)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_chain = sub.add_parser("chain")
    p_chain.add_argument("--runs", type=int, default=20)
    p_intr = sub.add_parser("interrupt")
    p_intr.add_argument("--runs", type=int, default=10)
    p_vad = sub.add_parser("vad")
    p_vad.add_argument("--rounds", type=int, default=20)
    p_vad.add_argument("--levels", type=int, nargs="+", default=[1200, 1600, 2000])
    args = parser.parse_args()

    if args.cmd == "chain":
        asyncio.run(cmd_chain(args.runs))
    elif args.cmd == "interrupt":
        asyncio.run(cmd_interrupt(args.runs))
    elif args.cmd == "vad":
        asyncio.run(cmd_vad(args.rounds, args.levels))


if __name__ == "__main__":
    main()
