#!/usr/bin/env python3
"""R9 报告图表生成：2 张高清 2x PNG（9 大分类前后对比 + 7 维能力 + 典型对抗赛逐轮拆解）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti TC", "Arial Unicode MS", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

ROOT = Path(__file__).resolve().parents[1]
BASELINE = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data/call-replays/r9_arena_results_baseline.json"
FINAL = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "data/call-replays/r9_arena_results.json"
OUTDIR = ROOT / "docs/current/charts"
OUTDIR.mkdir(parents=True, exist_ok=True)
DPI2X = 200  # 2x 高清


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _category_means(data: dict) -> dict[str, float]:
    by: dict[str, list[float]] = {}
    for r in data["results"]:
        by.setdefault(r["category"], []).append(r["score"])
    return {k: round(sum(v) / len(v), 1) for k, v in sorted(by.items())}


def _dim_means(data: dict) -> dict[str, float]:
    dims = ["D1", "D2", "D3", "D4", "J1", "J2", "J3"]
    out = {}
    for d in dims:
        vals = []
        for r in data["results"]:
            dd = r.get("D") or {}
            jd = r.get("judge_detail") or {}
            if d in dd:
                vals.append(float(dd[d]))
            elif d in jd:
                vals.append(float(jd[d]))
        out[d] = round(sum(vals) / len(vals), 1) if vals else 0.0
    return out


def chart1() -> Path:
    base, final = _load(BASELINE), _load(FINAL)
    cb, cf = _category_means(base), _category_means(final)
    cats = sorted(set(cb) | set(cf))
    x = np.arange(len(cats))
    w = 0.38
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(19, 7.5))
    b1 = ax1.bar(x - w / 2, [cb.get(c, 0) for c in cats], w, label="调优前基线", color="#c0504d")
    b2 = ax1.bar(x + w / 2, [cf.get(c, 0) for c in cats], w, label="调优后最终", color="#4f81bd")
    for rect in list(b1) + list(b2):
        h = rect.get_height()
        ax1.annotate(f"{h:.1f}", (rect.get_x() + rect.get_width() / 2, h), ha="center", va="bottom", fontsize=10)
    ax1.set_xticks(x)
    ax1.set_xticklabels([c.replace("（", "\n（") for c in cats], fontsize=10)
    ax1.set_ylim(0, 100)
    ax1.axhline(90, color="green", ls="--", lw=1, label="门禁 90 分")
    ax1.axhline(80, color="orange", ls=":", lw=1, label="及格 80 分")
    ax1.set_ylabel("分类均分 / 100")
    ax1.set_title("9 大极端场景分类得分：基线 vs 调优后", fontsize=14, weight="bold")
    ax1.legend(fontsize=10)

    db, df = _dim_means(base), _dim_means(final)
    dims = list(df)
    labels = {"D1": "D1 TTFT/垫音", "D2": "D2 短句单问", "D3": "D3 抗复读",
              "D4": "D4 红线纯净", "J1": "J1 口语自然度", "J2": "J2 打断承接", "J3": "J3 推进收尾"}
    xx = np.arange(len(dims))
    b3 = ax2.bar(xx - w / 2, [db.get(d, 0) for d in dims], w, label="调优前基线", color="#c0504d")
    b4 = ax2.bar(xx + w / 2, [df.get(d, 0) for d in dims], w, label="调优后最终", color="#4f81bd")
    full = {"D1": 10, "D2": 10, "D3": 10, "D4": 10, "J1": 20, "J2": 20, "J3": 20}
    for rect, d in zip(list(b3) + list(b4), [d for _ in range(2) for d in dims]):
        h = rect.get_height()
        ax2.annotate(f"{h:.1f}/{full[d]}", (rect.get_x() + rect.get_width() / 2, h), ha="center",
                     va="bottom", fontsize=9)
    ax2.set_xticks(xx)
    ax2.set_xticklabels([labels[d] for d in dims], fontsize=10)
    ax2.set_ylabel("维度均分 / 满分")
    ax2.set_title("7 维评分细项：基线 vs 调优后", fontsize=14, weight="bold")
    ax2.legend(fontsize=10)
    gb, gf = base["gate"], final["gate"]
    fig.suptitle(
        f"R9 端到端对抗评测：均分 {gb['overall_mean']}→{gf['overall_mean']} · "
        f"通过率 {gb['pass_rate']}%→{gf['pass_rate']}% · 红线否决 {gb['veto_count']}→{gf['veto_count']}",
        fontsize=15, weight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    out = OUTDIR / "r9_chart1_categories_and_dims.png"
    fig.savefig(out, dpi=DPI2X)
    plt.close(fig)
    return out


def chart2() -> Path:
    final = _load(FINAL)
    matches = [r for r in final["results"] if r["id"].startswith("M") and "-" in r["id"]]
    if not matches:
        matches = [r for r in final["results"] if r["category"] == "⑨自主对抗"]
    match = max(matches, key=lambda r: (len(r.get("meta", [])), r["score"])) if matches else None
    fig, (ax_top, ax_bot) = plt.subplots(2, 1, figsize=(17, 10),
                                         gridspec_kw={"height_ratios": [1.45, 1]})
    ax_top.axis("off")
    if match:
        meta = match.get("meta") or []
        lines = [f"典型 6 轮强打断自主对抗赛实录 —— {match['id']}「{match['persona']}」（得分 {match['score']}/100，"
                 f"规则 {match['rule']} + Judge {match['judge']}，否决={match['veto']}）"]
        for m in meta:
            if m.get("kind") == "cut":
                lines.append(f"  ⚡ [系统腰斩] AI 上一句被截为「{m['sliced']}」")
            elif m.get("role") == "opp":
                lines.append(f"  对方：{m['text']}")
            else:
                ttft = f"（TTFT {m['ttft_ms']:.0f}ms）" if m.get("ttft_ms") else ""
                lines.append(f"  AI：{m['text'] or '（静默跳过）'} {ttft}")
        ax_top.text(0.01, 0.99, "\n".join(lines), va="top", ha="left", fontsize=10.5, family="monospace",
                    wrap=True)
        ai_turns = [m for m in meta if m.get("role") == "ai" and m.get("turn", 0) > 0]
        turns = [m["turn"] for m in ai_turns]
        ttfts = [m.get("ttft_ms") or 0 for m in ai_turns]
        ax_bot.bar([t - 0.18 for t in turns], ttfts, 0.36, color="#4f81bd", label="每轮 TTFT(ms)")
        ax_bot.axhline(650, color="green", ls="--", lw=1, label="满分线 650ms")
        ax_bot.set_xticks(turns)
        ax_bot.set_xlabel("对抗轮次（第 2、4 轮 AI 上一句被系统腰斩）")
        ax_bot.set_ylabel("LLM 首字延迟 ms")
        ax_bot.set_title("逐轮 TTFT 拆解", fontsize=13, weight="bold")
        ax_bot.legend()
    fig.tight_layout()
    out = OUTDIR / "r9_chart2_adversarial_match.png"
    fig.savefig(out, dpi=DPI2X)
    plt.close(fig)
    return out


if __name__ == "__main__":
    print("chart1 →", chart1())
    print("chart2 →", chart2())
