#!/usr/bin/env python3
"""P1-1b: turn_latency 汇总报告。

数据源（按优先级）：
1. PG consult_events 表 kind='voice.turn_latency'（生产真实落库；DSN 取
   --dsn 或 CONSULTATION_DATABASE_URL）；
2. data/voice-outbox/*.json 里 action=turn_latency 的记录（outbox 是发后即
   删的瞬态队列，通常只在积压时才有文件）。

输出 e2e_latency / llm_node_ttft / tts_node_ttfb 的样本数与 P50/P95（秒）。
数字 only，不含任何转写文本。

用法：
    python scripts/latency_report.py               # PG（读环境变量 DSN），无则回退文件
    python scripts/latency_report.py --files       # 强制读文件
    python scripts/latency_report.py --dsn postgresql://...
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

METRICS = ("e2e_latency", "llm_node_ttft", "tts_node_ttfb")


def percentile(sorted_values: list[float], p: int) -> float | None:
    if not sorted_values:
        return None
    idx = min(len(sorted_values) - 1, max(0, round(p / 100 * len(sorted_values)) - 1))
    return sorted_values[idx]


def payloads_from_pg(dsn: str):
    import psycopg2

    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT payload FROM consult_events WHERE kind='voice.turn_latency' ORDER BY seq"
            )
            for (payload,) in cur.fetchall():
                yield payload if isinstance(payload, dict) else json.loads(payload)
    finally:
        conn.close()


def payloads_from_files(root: Path):
    for path in sorted(root.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if record.get("action") == "turn_latency":
            yield record.get("payload") or {}


def main() -> None:
    argv = sys.argv[1:]
    force_files = "--files" in argv
    dsn = None
    if "--dsn" in argv:
        dsn = argv[argv.index("--dsn") + 1]
    dsn = dsn or os.getenv("CONSULTATION_DATABASE_URL", "")
    paths = [a for a in argv if not a.startswith("--") and a not in (dsn or "")]
    root = Path(paths[0]) if paths else Path("data/voice-outbox")

    source = "files"
    payloads = []
    if not force_files and dsn:
        try:
            payloads = list(payloads_from_pg(dsn))
            source = f"pg consult_events ({len(payloads)} rows)"
        except ImportError:
            sys.stderr.write("psycopg2 不可用，回退到文件模式\n")
        except Exception as err:
            sys.stderr.write(f"PG 读取失败（{str(err)[:80]}），回退到文件模式\n")
    if source == "files":
        payloads = list(payloads_from_files(root))

    samples: dict[str, list[float]] = {key: [] for key in METRICS}
    for payload in payloads:
        for key in METRICS:
            value = payload.get(key)
            if isinstance(value, (int, float)):
                samples[key].append(float(value))

    fmt = lambda v: f"{v:.3f}" if v is not None else "—"
    print(f"# turn_latency 汇总（数据源：{source}）\n")
    print("| 指标 | 样本数 | P50(s) | P95(s) |")
    print("|---|---|---|---|")
    for key in METRICS:
        values = sorted(samples[key])
        print(f"| {key} | {len(values)} | {fmt(percentile(values, 50))} | {fmt(percentile(values, 95))} |")
    if not any(samples.values()):
        print("\n（没有样本：先跑几通语音演练，或检查数据源）", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
