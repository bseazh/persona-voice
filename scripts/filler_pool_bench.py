#!/usr/bin/env python3
"""R5 微垫音音频池 10 轮模拟压测（必须在服务器跑：需要 MiniMax 渲染 + 网络位置）。

每轮复刻 consultation_voice.tts_node 的竞态核心（shield + delay 超时 → 0ms 垫音帧
→ 正文首帧无缝续播），覆盖 price/long/general 三档与连续同档防连重。

输出（JSON + Markdown 表格行）：
- 每轮：路由档位、触发词、first_audio_ms（听感首声）、body_ttfb_ms（正文首包）、
  filler→body 间隙、双垫词撞车率（正文句首叹词剥离后仍以叹词开头 = 撞车）
- 尾音裁切前后时长对比
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "services" / "agent"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")
os_env = __import__("os").environ
os_env.setdefault("INQUIRY_DECOUPLED_CHAT", "1")

import aiohttp  # noqa: E402
from livekit import rtc  # noqa: E402

from filler_audio import FILLER_SPECS, FillerAudioPool, trim_trailing_silence  # noqa: E402
from minimax_tts import MinimaxTTS  # noqa: E402
from consultation_voice import strip_leading_filler  # noqa: E402

TURNS = [  # (supplier_text, 模拟正文首段, 模拟 body 首帧时延 s)
    ("4070 和 4090 月租多少钱？", "哦好，两档都有现货，月租一千起。", 0.9),
    ("哎，你好你好。", "哎您好，我是觅拓采购的小陈，您说。", 0.35),
    ("我们公司是做跨境电商的，仓库在龙岗这边，需要长期租用设备。", "嗯嗯，电商仓对机器要求高，我们能配。", 0.25),
    ("含税报价多少？", "哦，报含税一千二一个月。", 1.1),
    ("行。", "行，那我先问配置。", 0.15),
    ("我们计划先租半年，效果好续租一年，两周内要到位。", "嗯嗯，半年可以，两周内能发货。", 0.8),
    ("押金怎么算？", "哦，押一付一，退机器全退。", 1.3),
    ("嗯，可以。", "嗯，那先确认台数。", 0.2),
    ("发票需要 13% 增值税专票，送货到南山科技园。", "嗯嗯，专票能开，南山当天送到。", 0.6),
    ("月租一万一万四这样的口径吗？", "哦对，一万一万四就按这个口径对。", 0.75),
]

FILLER_LEAD_RE = __import__("re").compile(r"^[哎哦嗯那呃欸嘿呀啊噢行好]{1,2}[\s，,、]*")


async def make_body_stream(delay_s: float, frames: list[rtc.AudioFrame]):
    await asyncio.sleep(delay_s)
    for f in frames:
        yield f


async def run_turn(pool: FillerAudioPool, idx: int, user_text: str, body_text: str, delay_s: float) -> dict:
    started = time.monotonic()
    picked = pool.pick(user_text)
    filler_id = filler_text = ""
    filler_frames: list[rtc.AudioFrame] = []
    first_audio_ms = None
    filler_end_ms = None
    if picked is not None:
        filler_id, filler_text, filler_frames = picked
        first_audio_ms = round((time.monotonic() - started) * 1000, 1)
        filler_end_ms = first_audio_ms + len(filler_frames) * 20  # 20ms/帧
    body = make_body_stream(delay_s, [rtc.AudioFrame(b"\x00\x01" * 320, 16000, 1, 160)] * 10)
    ait = body.__aiter__()
    first_body_ms = None
    try:
        first = await asyncio.wait_for(asyncio.shield(ait.__anext__()), timeout=max(0.05, delay_s))
        first_body_ms = round((time.monotonic() - started) * 1000, 1)
    except (asyncio.TimeoutError, StopAsyncIteration):
        first = None
        first_body_ms = round((time.monotonic() - started) * 1000, 1)
    stripped = strip_leading_filler(body_text)
    double_filler_hit = bool(stripped) and bool(FILLER_LEAD_RE.match(stripped)) and picked is not None
    gap_ms = None
    if first_audio_ms is not None and first_body_ms is not None:
        gap_ms = round(max(0.0, first_body_ms - (filler_end_ms or 0)), 1)
    return {
        "turn": idx,
        "user_text": user_text[:22],
        "filler_id": filler_id or "-",
        "first_audio_ms": first_audio_ms,
        "body_ttfb_ms": first_body_ms,
        "gap_ms": gap_ms,
        "double_filler_hit": double_filler_hit,
        "_sample": body_text[:14],
    }


async def main(turns: int) -> dict:
    tts = MinimaxTTS()
    pool = FillerAudioPool(tts, cache_dir=Path(ROOT / "data" / "filler-cache"))
    pool.start()
    for _ in range(120):
        if pool.ready_count >= len(FILLER_SPECS) * 2 or pool._task is None or pool._task.done():
            break
        await asyncio.sleep(0.5)
    # 尾音裁切前后对比：逐 clip 渲染原始 PCM 对比 trim 时长
    raw_vs_trim = []
    for fid, txt in [x for specs in FILLER_SPECS.values() for x in specs]:
        pcm = await __import__("opening_audio").render_pcm(tts, txt)
        raw_ms = len(pcm) // 2 * 1000 // 16000
        trimmed = trim_trailing_silence(pcm, 16000)
        trim_ms = len(trimmed) // 2 * 1000 // 16000
        raw_vs_trim.append({"id": fid, "raw_ms": raw_ms, "trim_ms": trim_ms})
    rows = []
    for i in range(min(turns, len(TURNS))):
        user_text, body_text, delay = TURNS[i]
        rows.append(await run_turn(pool, i + 1, user_text, body_text, delay))
    double_hits = sum(1 for r in rows if r["double_filler_hit"])
    first_audio = [r["first_audio_ms"] for r in rows if r["first_audio_ms"] is not None]
    gaps = [r["gap_ms"] for r in rows if r["gap_ms"] is not None]
    return {
        "rows": rows,
        "raw_vs_trim": raw_vs_trim,
        "double_filler_hits": double_hits,
        "first_audio_p50": statistics.median(first_audio) if first_audio else None,
        "gaps_max": max(gaps) if gaps else None,
    }


def main_sync() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--turns", type=int, default=10)
    args = parser.parse_args()
    result = asyncio.run(main(args.turns))
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main_sync()
