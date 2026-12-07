#!/usr/bin/env python
"""R4 LLM TTFT benchmark: current model vs candidates, 8 turns each, pick best P95.

Run ON the server (network locality matters):
    .venv-agent/bin/python scripts/llm_ttft_bench.py --models m1,m2 [--turns 8]

Measures time-to-first-stream-chunk with the real chat-brain prompt size and
enable_thinking=false (mirrors the production extra_body), so numbers transfer.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def load_env() -> None:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip())


SYSTEM_PROMPT = (
    "你是深圳觅拓机器人采购这边的采购专员小陈，这通电话是你主动打给「优易电脑租赁」的。"
    "目标（弹性分层）：保底拿 3 件事——①4070、4090能不能租 ②大概月租区间和现货 ③加微信发正式配置单。"
    "【电话口语规则】每轮 1~2 句，一句不超过 20 个字，一轮最多只问 1 个问题，说完立刻停。"
    "说打电话的口语：禁说「请问这边是…吗」「我这边是」「贵司」。"
    "【通话三拍节奏（逐个发问，不贪多）】第 1 拍即开场三步；第 2 拍切入核心需求 + 第 1 问；"
    "第 3 拍起：拿到现货→再问月租/押金区间→拿到区间立刻提加微信发配置单；每轮只推进 1 问。"
    "我方真实情况：低配 2 台 + 高配 1 台；计划先租半年；2 周内到位；机器人仿真与 AI 模型训练；"
    "低配 i7/i9 或至强 + 64G 内存 + 2TB 固态；高配至强/线程撕裂者 + 128G 内存 + 4TB 固态；"
    "送货深圳南山，需要 13% 增值税专票；不承诺下单付款、不透露预算。"
) * 2  # ~1200+ chars, mirrors real chat-brain prompt size

USER_TURNS = [
    "喂。",
    "嗯，是的，你说。",
    "4070 有现机，4090 要调货两天。",
    "嗯，没有货。",
    "嗯，是的，能租。",
    "呃，1万3。",
    "嗯，是的，单台一个月。",
    "呃，1万6。",
]


async def ttft_once(client: httpx.AsyncClient, url: str, headers: dict, model: str, user_text: str) -> tuple[float, str | None]:
    body = {
        "model": model,
        "stream": True,
        "temperature": 0.8,
        "max_tokens": 80,
        "enable_thinking": False,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_text},
        ],
    }
    start = time.monotonic()
    first_chunk_at: float | None = None
    err: str | None = None
    try:
        async with client.stream("POST", url, json=body, headers=headers, timeout=20) as resp:
            if resp.status_code != 200:
                raw = (await resp.aread()).decode("utf-8", "replace")[:200]
                return float("inf"), f"HTTP {resp.status_code}: {raw}"
            async for line in resp.aiter_lines():
                if first_chunk_at is None and line.startswith("data:") and line != "data: [DONE]":
                    first_chunk_at = time.monotonic() - start
                if line == "data: [DONE]":
                    break
    except Exception as exc:  # noqa: BLE001
        return float("inf"), f"{type(exc).__name__}: {exc}"
    return (first_chunk_at if first_chunk_at is not None else float("inf")), err


async def bench_model(client: httpx.AsyncClient, url: str, headers: dict, model: str, turns: int) -> dict:
    ttfts: list[float] = []
    errors: list[str] = []
    for i in range(turns):
        ttft, err = await ttft_once(client, url, headers, model, USER_TURNS[i % len(USER_TURNS)])
        if err:
            errors.append(err)
        ttfts.append(ttft)
        await asyncio.sleep(0.3)
    ok = [t for t in ttfts if t != float("inf")]
    return {
        "model": model,
        "ttfts": [round(t, 3) for t in ttfts],
        "p50": round(statistics.median(ok), 3) if ok else None,
        "p95": round(sorted(ok)[max(0, int(len(ok) * 0.95) - 1)], 3) if ok else None,
        "errors": errors[:2],
    }


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", default="deepseek-v4.1-flash-1017,qwen-flash,qwen-turbo")
    parser.add_argument("--turns", type=int, default=8)
    args = parser.parse_args()
    load_env()
    base = os.environ["DEEPSEEK_BASE_URL"].rstrip("/")
    url = f"{base}/chat/completions"
    headers = {"Authorization": f"Bearer {os.environ['DEEPSEEK_API_KEY']}"}
    results = []
    async with httpx.AsyncClient() as client:
        for model in args.models.split(","):
            model = model.strip()
            res = await bench_model(client, url, headers, model, args.turns)
            results.append(res)
            print(json.dumps(res, ensure_ascii=False))
    ok_results = [r for r in results if r["p95"] is not None]
    if ok_results:
        best = min(ok_results, key=lambda r: r["p95"])
        print(f"BEST_P95: {best['model']} ({best['p95']}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
