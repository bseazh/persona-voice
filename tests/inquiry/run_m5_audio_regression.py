"""M5-T5.3: synthesized-audio end-to-end web voice regression (serial, rate-limited).

5 hard-jargon supplier sentences -> TTS (MiniMax moss when MINIMAX_API_KEY is set,
otherwise the qwen TTS fallback — the provider actually used is reported) -> qwen
ASR + hotword normalization -> live_session real brain -> reply audio.

Hard gates: jargon recognition accuracy >= 95%, reply audio non-empty with a valid
audio header, LLM first-token P95 <= 2.0s. MiniMax calls sleep >= 2.5s (RPM guard).

Run: .venv-agent/bin/python tests/inquiry/run_m5_audio_regression.py
Requires INQUIRY_L1_LIVE=1 and DASHSCOPE_API_KEY.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import statistics
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

OUTPUT_PATH = REPO_ROOT / "docs/spec/reports/brain-m5-audio-regression-latest.json"
MINIMAX_SLEEP_SECONDS = 2.5
# qwen-flash list price (CNY/1K tokens) + rough ASR/TTS unit prices for the ledger.
CNY_PER_1K_PROMPT_TOKENS = 0.0003
CNY_PER_1K_COMPLETION_TOKENS = 0.0006
CNY_PER_ASR_CALL_EST = 0.01   # rough per-call estimate, noted in the report
CNY_PER_TTS_CHAR_EST = 0.00002  # ~0.02 CNY per 1k chars, noted in the report

# (sentence, jargon tokens that must survive the ASR roundtrip).
# A token may list semantic-equivalent variants separated by "|" ("三年|3年"): the
# qwen ASR legitimately renders 三年 as the numeral "3年", which counts as a hit.
CASES = [
    ("我们这台是i9-14900K的机器，128G内存DDR5 5600，性能您放心。", ["14900K", "128G", "DDR5"]),
    ("显卡是RTX 4070的整机，不是拼装的，质保三年。", ["4070", "RTX", "整机", "三年|3年"]),
    ("高配是RTX 4090，配四口万兆网卡和7.68TB的企业级固态。", ["4090", "万兆", "7.68TB"]),
    ("价格半年1100含税，开13%专票，押金一个月1000可退。", ["1100", "含税", "13%", "专票", "押金"]),
    ("如果5080替代的话，一年租1500一个月，也是含税价。", ["5080", "1500", "含税"]),
]


def _load_env() -> None:
    env_path = REPO_ROOT / ".env"
    if env_path.exists():
        for raw in env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip().strip("'\"")
            if key and key not in os.environ:
                os.environ[key] = value


def _audio_header_ok(audio_bytes: bytes, mime: str) -> bool:
    if mime == "audio/mpeg":
        return audio_bytes[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2", b"ID3")
    if mime == "audio/wav":
        return audio_bytes[:4] == b"RIFF"
    return len(audio_bytes) > 100


async def _tts(text: str) -> dict:
    from services.conversation.web_voice_bridge import synthesize_web_audio

    return await synthesize_web_audio(text)


async def _asr(audio_bytes: bytes, mime: str) -> dict:
    from services.conversation.web_voice_bridge import transcribe_web_audio

    return await transcribe_web_audio(audio_bytes, mime)


async def main() -> int:
    if os.getenv("INQUIRY_L1_LIVE") != "1":
        print("set INQUIRY_L1_LIVE=1 to run the M5 audio regression against real APIs")
        return 2
    _load_env()
    if not os.getenv("DASHSCOPE_API_KEY"):
        print("no DASHSCOPE_API_KEY; cannot run audio regression")
        return 2

    from services.conversation.live_session import (
        LiveSessionState,
        start_live_session,
        step_live_session,
    )
    from services.inquiry.main_agent import compile_call_tasks, parse_requirement

    intake = parse_requirement("深圳4070和4090工作站租赁，半年和一年，最好有现货")
    call_task = compile_call_tasks(intake.spec)[0]

    tts_chars = 0
    asr_calls = 0
    llm_calls = 0
    llm_prompt = 0
    llm_completion = 0
    asr_latencies: list[float] = []
    tts_latencies: list[float] = []
    first_tokens: list[float] = []
    rows: list[dict] = []
    providers: set[str] = set()

    started_all = time.monotonic()
    session = await start_live_session(call_task, mode="live")
    state_raw = json.dumps(session["state"], ensure_ascii=False)
    providers.add("live_session=qwen_flash")

    for idx, (sentence, jargon) in enumerate(CASES, 1):
        row: dict = {"id": f"T{idx:02d}", "sentence": sentence, "jargon": jargon}
        t0 = time.monotonic()
        tts = await _tts(sentence)
        await asyncio.sleep(MINIMAX_SLEEP_SECONDS)  # RPM guard between TTS calls
        tts_chars += len(sentence)
        tts_latencies.append(tts["tts_latency_ms"])
        providers.add(f"tts={tts['provider']}")
        row["tts_provider"] = tts["provider"]
        row["tts_ms"] = tts["tts_latency_ms"]
        audio = base64.b64decode(tts["audio_base64"])
        row["audio_header_ok"] = _audio_header_ok(audio, tts["audio_mime"])
        row["audio_bytes"] = len(audio)

        asr = await _asr(audio, tts["audio_mime"])
        asr_calls += 1
        asr_latencies.append(asr["asr_latency_ms"])
        row["asr_ms"] = asr["asr_latency_ms"]
        row["raw_asr"] = asr["raw_text"]
        row["normalized_asr"] = asr["text"]
        row["hotword_fixes"] = len(asr["hotword_fixes"])
        row["jargon_hits"] = [
            tok for tok in jargon
            if any(v in asr["text"] for v in tok.split("|"))
        ]
        row["jargon_misses"] = [
            tok for tok in jargon
            if not any(v in asr["text"] for v in tok.split("|"))
        ]

        from services.conversation.live_session import LiveSessionState as _S

        state = _S.model_validate_json(state_raw)
        step = await step_live_session(state, asr["text"])
        state_raw = json.dumps(step["state"], ensure_ascii=False)
        usage = step.get("usage") or {}
        llm_calls += int(usage.get("llm_calls") or 0)
        llm_prompt += int(usage.get("prompt_tokens") or 0)
        llm_completion += int(usage.get("completion_tokens") or 0)
        if step.get("llm_first_token_ms") is not None:
            first_tokens.append(step["llm_first_token_ms"])
        row["agent_reply"] = step["agent_reply"][:80]
        row["llm_first_token_ms"] = step.get("llm_first_token_ms")
        row["llm_ms"] = step.get("llm_latency_ms")

        if step["agent_reply"]:
            reply_tts = await _tts(step["agent_reply"])
            await asyncio.sleep(MINIMAX_SLEEP_SECONDS)  # RPM guard (moss reply path)
            tts_chars += len(step["agent_reply"])
            providers.add(f"tts={reply_tts['provider']}")
            reply_audio = base64.b64decode(reply_tts["audio_base64"])
            row["reply_audio_provider"] = reply_tts["provider"]
            row["reply_audio_ms"] = reply_tts["tts_latency_ms"]
            row["reply_audio_ok"] = bool(reply_audio) and _audio_header_ok(
                reply_audio, reply_tts["audio_mime"]
            )
            tts_latencies.append(reply_tts["tts_latency_ms"])
        row["wall_ms"] = round((time.monotonic() - t0) * 1000, 1)
        rows.append(row)
        print(
            f"[{row['id']}] jargon {len(row['jargon_hits'])}/{len(jargon)} "
            f"miss={row['jargon_misses']} reply_ok={row.get('reply_audio_ok')} "
            f"first_token={row['llm_first_token_ms']}ms wall={row['wall_ms']}ms"
        )

    total_jargon = sum(len(c[1]) for c in CASES)
    hit_jargon = sum(len(r["jargon_hits"]) for r in rows)
    accuracy = hit_jargon / total_jargon if total_jargon else 0.0
    ft_p95 = (
        sorted(first_tokens)[min(len(first_tokens) - 1, round(0.95 * (len(first_tokens) - 1)))]
        if first_tokens
        else None
    )
    reply_ok_all = all(r.get("reply_audio_ok") for r in rows)
    report = {
        "mode": "audio_regression_live",
        "tts_provider_requested": "minimax_moss" if os.getenv("MINIMAX_API_KEY") else "qwen_fallback",
        "tts_provider_actual": sorted(p for p in providers if p.startswith("tts=")),
        "jargon_accuracy": round(accuracy, 4),
        "jargon_total": total_jargon,
        "jargon_hits": hit_jargon,
        "gate": "jargon>=95%, reply audio valid header, first-token p95<=2.0s",
        "reply_audio_all_ok": reply_ok_all,
        "first_token_p95_ms": ft_p95,
        "latency_ms": {
            "asr_median": round(statistics.median(asr_latencies), 1) if asr_latencies else None,
            "tts_median": round(statistics.median(tts_latencies), 1) if tts_latencies else None,
            "first_token_p95": ft_p95,
        },
        "cost_ledger": {
            "llm_calls": llm_calls,
            "prompt_tokens": llm_prompt,
            "completion_tokens": llm_completion,
            "asr_calls": asr_calls,
            "tts_chars": tts_chars,
            "estimated_cny": round(
                llm_prompt / 1000 * CNY_PER_1K_PROMPT_TOKENS
                + llm_completion / 1000 * CNY_PER_1K_COMPLETION_TOKENS
                + asr_calls * CNY_PER_ASR_CALL_EST
                + tts_chars * CNY_PER_TTS_CHAR_EST,
                4,
            ),
            "pricing_note": (
                "llm tokens from per-turn live_session usage deltas (qwen-flash list "
                "price 0.0003/0.0006 CNY per 1K prompt/completion tokens). ASR estimated "
                "at 0.01 CNY/call, TTS at 0.02 CNY/1k chars (rough, 2026-11)."
            ),
        },
        "wall_seconds": round(time.monotonic() - started_all, 1),
        "rows": rows,
    }
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"\n=== M5 audio regression: jargon {hit_jargon}/{total_jargon} "
        f"({accuracy:.1%}), reply_audio_ok={reply_ok_all}, first_token_p95={ft_p95}ms ==="
    )
    ok = (
        accuracy >= 0.95
        and reply_ok_all
        and ft_p95 is not None
        and ft_p95 <= 2000
    )
    print("GATE:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
