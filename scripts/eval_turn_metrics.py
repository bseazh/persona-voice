#!/usr/bin/env python3
"""四类痛点指标脚本（Phase 0 / 0.1，FR-005）。

从回合轨迹计算四类指标，形成可比较的基线：
- 复读与机器腔：重复提问轮数占比；含机器腔表达回复轮数占比
- 被打断：被打断轮数占比；被打断后丢弃的音频时长
- 开场与接话：首字时延与端到端时延的中位数与 95 分位
- 记错漏记：已确认字段与标准答案一致率

两条路径：
1. 纯函数 ``compute_metrics(records)``：输入与 eval_hard_scenarios 同构的轨迹
   记录列表，输出指标 dict。零网络、可单测，是脚本与 Phase 2 评测共用的聚合器。
2. CLI：默认驱动 30 题评测场（复用 eval_hard_scenarios 的场景与 run_one；
   Phase 2 起该入口经 drive_turn 直接调用统一 run_turn），
   把每题结果映射成轨迹记录后聚合，打印 EVAL_METRICS_DONE。

阶段 0 的记录是参考数字；阶段 2 起脚本产出的是统一回合函数的基线。
"""
from __future__ import annotations

import asyncio
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def percentile(values: list[float], p: float) -> float:
    """索引法百分位（与 eval_hard_scenarios 的 P50/P95 口径一致）；忽略 None；空集返回 0.0。"""
    clean = sorted(v for v in values if isinstance(v, (int, float)))
    if not clean:
        return 0.0
    if p >= 100:
        return float(clean[-1])
    idx = min(len(clean) - 1, int(len(clean) * p / 100.0))
    return float(clean[idx])


def _rate(flags: list[bool]) -> float:
    return round(sum(1 for f in flags if f) / len(flags), 4) if flags else 0.0


def compute_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    """聚合四类指标。每条记录字段见模块文档；缺失按 0 / None 处理。"""
    total = len(records)
    repeated = [bool(r.get("repeated", False)) for r in records]
    robotic = [int(r.get("robotic_hits", 0) or 0) > 0 for r in records]
    interrupted = [bool(r.get("interrupted", False)) for r in records]
    discarded = [float(r.get("discarded_audio_ms", 0.0) or 0.0) for r in records]
    ttfts = [r.get("ttft_ms") for r in records]
    e2es = [r.get("e2e_ms") for r in records]
    fields = [r.get("field_correct") for r in records]
    checked = [bool(f) for f in fields if f is not None]

    discarded_total = round(sum(discarded), 1)
    return {
        "total_turns": total,
        # 复读与机器腔
        "repetition_rate": _rate(repeated),
        "robotic_rate": _rate(robotic),
        # 被打断
        "interruption_rate": _rate(interrupted),
        "discarded_audio_ms_total": discarded_total,
        "discarded_audio_ms_mean": round(discarded_total / total, 1) if total else 0.0,
        # 开场与接话
        "ttft_p50_ms": round(percentile(ttfts, 50), 1),
        "ttft_p95_ms": round(percentile(ttfts, 95), 1),
        "e2e_p50_ms": round(percentile(e2es, 50), 1),
        "e2e_p95_ms": round(percentile(e2es, 95), 1),
        # 记错漏记
        "field_checked": len(checked),
        "field_accuracy": round(sum(checked) / len(checked), 4) if checked else 0.0,
    }


def _result_to_record(result: dict[str, Any]) -> dict[str, Any]:
    """把 eval_hard_scenarios.run_one 的一题结果映射成轨迹记录。

    30 题评测场没有真实的「丢弃音频时长」和「账本字段标准答案」，这两项
    留空（0 / None），由阶段 2 接入带标准答案的剧本后补齐。
    """
    ttft = result.get("ttft_ms")
    llm_ms = result.get("llm_ms")
    wall_ms = result.get("wall_ms")
    e2e = wall_ms if isinstance(wall_ms, (int, float)) else llm_ms
    return {
        "repeated": bool(result.get("jaccard", 0.0) and result["jaccard"] >= 0.80),
        "robotic_hits": len(result.get("robotic_hits", []) or []),
        "interrupted": False,  # 30 题评测场单轮驱动，无真实打断事件
        "discarded_audio_ms": 0.0,
        "ttft_ms": ttft if isinstance(ttft, (int, float)) else None,
        "e2e_ms": e2e if isinstance(e2e, (int, float)) else None,
        "field_correct": None,  # 阶段 2 接入标准答案剧本后补齐
    }


async def _collect_from_hard_scenarios() -> list[dict[str, Any]]:
    """复用现有 30 题评测场，逐题驱动并映射为轨迹记录。"""
    from scripts.eval_hard_scenarios import SCENARIOS, run_one

    sem = asyncio.Semaphore(5)
    results = await asyncio.gather(*(run_one(sem, s) for s in SCENARIOS))
    return [_result_to_record(r) for r in results]


def format_report(metrics: dict[str, Any]) -> str:
    """把指标渲染成可读的基线片段。"""
    lines = [
        "| 指标组 | 指标 | 值 |",
        "|---|---|---:|",
        f"| 复读与机器腔 | 重复提问轮数占比 | {metrics['repetition_rate']:.0%} |",
        f"| 复读与机器腔 | 含机器腔表达回复占比 | {metrics['robotic_rate']:.0%} |",
        f"| 被打断 | 被打断轮数占比 | {metrics['interruption_rate']:.0%} |",
        f"| 被打断 | 被打断后丢弃音频均值 | {metrics['discarded_audio_ms_mean']:.0f} ms |",
        f"| 开场与接话 | 首字时延 P50 / P95 | {metrics['ttft_p50_ms']:.0f} / {metrics['ttft_p95_ms']:.0f} ms |",
        f"| 开场与接话 | 端到端时延 P50 / P95 | {metrics['e2e_p50_ms']:.0f} / {metrics['e2e_p95_ms']:.0f} ms |",
        f"| 记错漏记 | 字段一致率（已核对 {metrics['field_checked']} 项） | {metrics['field_accuracy']:.0%} |",
    ]
    return "\n".join(lines)


async def main() -> None:
    records = await _collect_from_hard_scenarios()
    metrics = compute_metrics(records)
    print(
        "EVAL_METRICS_DONE "
        f"turns={metrics['total_turns']} "
        f"repetition={metrics['repetition_rate']} robotic={metrics['robotic_rate']} "
        f"interruption={metrics['interruption_rate']} "
        f"ttft_p50={metrics['ttft_p50_ms']}ms ttft_p95={metrics['ttft_p95_ms']}ms "
        f"e2e_p50={metrics['e2e_p50_ms']}ms e2e_p95={metrics['e2e_p95_ms']}ms "
        f"field_accuracy={metrics['field_accuracy']}"
    )
    print(format_report(metrics))


if __name__ == "__main__":
    asyncio.run(main())
