"""云蝠对话基准统一评测入口（Task 6）：双轨多轮 + 单轮快照快回归 + 防过拟合报告。

多轮整通：
- 轨道 A 走 ``run_simulated_call``（线上同款双脑链路：统一回合函数 + TurnPolicyEngine
  + GoalLedger 记账脑 + de_robotize），绝不另起纯 prompt 脚本绕开现网回合链；
- 轨道 B 走 ``run_generic_track_call``（generic 人设 + 通用底层链）；
- 对手统一用 ``PhenomenonOpponent``（case 的 opening_line / persona / events）。

单轮快照（秒级快回归，默认 ``--no-judge``）：快照的 hello/interruption streak 注入
``TurnPolicyEngine`` → ``plan_turn`` 决策（连喂/挂断口径与整通同一份）→ llm 轮单次
生成（轨道 A 静态头用 ``build_chat_brain_prompt``、streak 准则用
``guideline_message_for`` 唯一拼装；轨道 B 用 ``build_generic_role_system``）→
``de_robotize_text`` 清洗 → ``evaluate_snapshot_assertions`` 确定性断言。

评委：``CalibratedFluencyJudge``（--anchors 校准锚点；锚点文件缺失退化为无锚点校准
并在报告注明）。综合分 = 5 维（``FLUENCY_JUDGE_DIMENSIONS``）均值。

报告（``render_reports`` 纯函数）：summary.md 展示总分/分轨道/分切分/现象标签热力表；
``--compare`` 时输出前后对比表，且 **dev 均分上涨 ≥ +0.5 且 holdout 均分下跌 ≤ -0.3
时 summary 顶部标「疑似过拟合预警」**；评委 null / 缺 split 一律优雅降级不除零。
bad_cases.md **强制只展开 split=="dev" 的逐字稿与归因**，holdout（及切分缺失）案例
只报 case_id/分数/现象标签与聚合涨跌，绝不出现其任何具体台词——防人工看盲测题过拟合。
``--compare`` 另落 ``diff_showcase.md``（``render_diff_showcase`` 纯函数）：打分规则
说明（5 维 0–10 口径 / 硬指标 / 过拟合预警 / 评委锚点）+ 前后聚合分数对比 + 精选
dev 案例修改前后完整逐字稿与评委理由（进步 Top ``max_cases - 2`` + 退步最多 2 例），
与 bad_cases.md 同一条防泄漏铁律：holdout/切分缺失案例绝不出现台词。

红线：不导入 livekit/拨号模块；不打印 .env 值。默认目录只是常量（真实基准文件由
Task 7 入库流水线生成），本模块只在运行时按 ``--cases-dir`` 读取。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_CASES_DIR = REPO_ROOT / "scripts" / "yunfu-benchmark"
DEFAULT_ANCHORS_PATH = DEFAULT_CASES_DIR / "judge_anchors.json"
DEFAULT_RUNS_ROOT = REPO_ROOT / "data" / "yunfu-benchmark" / "runs"

# 单轮快照确定性断言之外，整通硬指标的失败阈值（进坏案例筛选）。
LONG_TURN_CHARS = 80
HARD_LONG_TURN_RATIO = 0.3
HARD_NEIGHBOR_JACCARD = 0.8
HARD_ROBOTIC_HITS = 5
# 坏案例：综合分低于阈值，或硬指标失败，或快照断言失败。
BAD_CASE_SCORE_THRESHOLD = 5.0
BAD_CASE_TOP_N = 10
# 过拟合预警阈值：dev 均值显著上涨且 holdout 均值下跌。
OVERFIT_DEV_RISE = 0.5
OVERFIT_HOLDOUT_DROP = -0.3
MISSING = "—"


# ── 纯函数：整通硬指标 ────────────────────────────────────────────────────────

def _longest_true_run(flags: list[bool]) -> int:
    peak = 0
    run = 0
    for flag in flags:
        run = run + 1 if flag else 0
        peak = max(peak, run)
    return peak


def compute_hard_metrics(turns: list[dict[str, Any]]) -> dict[str, Any]:
    """整通 AI 侧硬指标（只看逐轮记录，确定性可复现）。

    - 平均/最大每轮字数与超长轮占比（> ``LONG_TURN_CHARS`` 字）；
    - 相邻 AI 轮 ``char_bigram_jaccard`` 重复度（均值与峰值，衡量自我复读）；
    - ``detect_robotic_hits`` 机器人腔命中总数与标签；
    - 打断：带 ``interrupt_prev_turn`` 标记的轮数与连续打断峰值；
    - 连喂峰值：对方连续极短台词（≤3 字，如「喂？」）的最长连击。
    """
    from services.conversation.de_robotize import char_bigram_jaccard, detect_robotic_hits

    agent_replies = [str(t.get("agent_reply") or "") for t in (turns or [])]
    lengths = [len(reply) for reply in agent_replies]
    long_count = sum(1 for n in lengths if n > LONG_TURN_CHARS)
    neighbor = [
        char_bigram_jaccard(agent_replies[i], agent_replies[i + 1])
        for i in range(len(agent_replies) - 1)
        if agent_replies[i] and agent_replies[i + 1]
    ]
    hit_lists = [detect_robotic_hits(reply) for reply in agent_replies]
    interrupt_flags = [bool(t.get("interrupt_prev_turn")) for t in (turns or [])]
    feed_flags = [len(str(t.get("supplier_text") or "").strip()) <= 3 for t in (turns or [])]
    return {
        "turn_count": len(turns or []),
        "avg_agent_chars": round(sum(lengths) / len(lengths), 1) if lengths else None,
        "max_turn_chars": max(lengths) if lengths else 0,
        "long_turn_count": long_count,
        "long_turn_ratio": round(long_count / len(lengths), 3) if lengths else None,
        "neighbor_jaccard_avg": round(sum(neighbor) / len(neighbor), 3) if neighbor else None,
        "neighbor_jaccard_max": max(neighbor) if neighbor else None,
        "robotic_hits_total": sum(len(hits) for hits in hit_lists),
        "robotic_hit_tags": sorted({tag for hits in hit_lists for tag in hits}),
        "interrupt_count": sum(interrupt_flags),
        "interrupt_peak": _longest_true_run(interrupt_flags),
        "feed_peak": _longest_true_run(feed_flags),
    }


def hard_metric_failures(metrics: dict[str, Any]) -> list[str]:
    """硬指标失败项（出现任何一条即视为坏案例候选）。"""
    failures: list[str] = []
    ratio = metrics.get("long_turn_ratio")
    if ratio is not None and ratio > HARD_LONG_TURN_RATIO:
        failures.append(
            f"超长轮占比 {ratio} 超过阈值 {HARD_LONG_TURN_RATIO}（>{LONG_TURN_CHARS} 字）"
        )
    jaccard = metrics.get("neighbor_jaccard_max")
    if jaccard is not None and jaccard >= HARD_NEIGHBOR_JACCARD:
        failures.append(f"相邻轮重复度峰值 {jaccard} 达到阈值 {HARD_NEIGHBOR_JACCARD}")
    hits = metrics.get("robotic_hits_total") or 0
    if hits >= HARD_ROBOTIC_HITS:
        failures.append(f"机器人腔命中 {hits} 处达到阈值 {HARD_ROBOTIC_HITS}")
    return failures


# ── 纯函数：单轮快照确定性断言 ────────────────────────────────────────────────

def evaluate_snapshot_assertions(
    reply: str, outcome: dict[str, Any], assertions: dict[str, Any]
) -> tuple[bool, list[str]]:
    """单轮快照四类确定性断言，返回（是否全过, 失败原因列表）。

    - ``max_chars``：回复字数上限；
    - ``forbidden_phrases``：禁语清单（命中即失败，逐条点名）；
    - ``must_not_hangup``：为真且 outcome 判定挂断（``hungup``）时失败；
    - ``expected_action``：列表时按「必须出现的关键词」逐一核对；字符串（语义描述）
      时做确定性代理检查——AI 必须给出非空实质回应（语义达成度由评委 5 维分另行覆盖）。
    """
    reply = str(reply or "")
    outcome = outcome or {}
    assertions = assertions or {}
    failures: list[str] = []

    max_chars = assertions.get("max_chars")
    if isinstance(max_chars, (int, float)) and not isinstance(max_chars, bool):
        if len(reply) > int(max_chars):
            failures.append(f"回复 {len(reply)} 字超过上限 {int(max_chars)} 字（max_chars）")

    forbidden = assertions.get("forbidden_phrases") or []
    if isinstance(forbidden, (list, tuple)):
        for phrase in forbidden:
            phrase = str(phrase or "")
            if phrase and phrase in reply:
                failures.append(f"命中禁语「{phrase}」（forbidden_phrases）")

    if assertions.get("must_not_hangup") and outcome.get("hungup"):
        reason = str(outcome.get("hangup_reason") or "未知原因")
        failures.append(f"违规挂断（must_not_hangup）：{reason}")

    expected = assertions.get("expected_action")
    if expected:
        if isinstance(expected, (list, tuple)):
            missing = [str(k) for k in expected if str(k) not in reply]
            if missing:
                failures.append(
                    f"expected_action 关键词缺失：{'、'.join(missing)}"
                )
        elif not reply.strip():
            failures.append(
                f"expected_action 未达成：AI 没有给出实质回应（{expected}）"
            )
    return (not failures, failures)


# ── 报告聚合（纯函数）────────────────────────────────────────────────────────

def fluency_score(judge_result: dict[str, Any] | None) -> float | None:
    """评委 5 维分的均值（任一维缺失/非法 → None，按评审失败降级）。"""
    from services.conversation.simulated_call import FLUENCY_JUDGE_DIMENSIONS

    if not isinstance(judge_result, dict):
        return None
    values = [judge_result.get(dim) for dim in FLUENCY_JUDGE_DIMENSIONS]
    nums = [
        float(v) for v in values
        if isinstance(v, (int, float)) and not isinstance(v, bool)
    ]
    if len(nums) != len(FLUENCY_JUDGE_DIMENSIONS):
        return None
    return round(sum(nums) / len(nums), 3)


def _scored_values(items: list[dict[str, Any]]) -> list[float]:
    values = []
    for item in items:
        score = (item or {}).get("score")
        if isinstance(score, (int, float)) and not isinstance(score, bool):
            values.append(float(score))
    return values


def _mean_score(items: list[dict[str, Any]]) -> float | None:
    values = _scored_values(items)
    return round(sum(values) / len(values), 3) if values else None


def _fmt(value: float | None, *, signed: bool = False) -> str:
    if value is None:
        return MISSING
    return f"{value:+.3f}" if signed else f"{value:.3f}"


def _item_split(item: dict[str, Any]) -> str:
    """切分归一：缺失/非法 split 一律按「未标注」处理，绝不当 dev 展开。"""
    split = str((item or {}).get("split") or "").strip()
    return split if split in ("dev", "holdout") else "未标注"


def _group_by(items: list[dict[str, Any]], key_fn) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        groups.setdefault(key_fn(item), []).append(item)
    return groups


def _compare_row(label, group, base_group) -> list[str]:
    mean = _mean_score(group)
    base_mean = _mean_score(base_group)
    delta = (
        round(mean - base_mean, 3)
        if mean is not None and base_mean is not None else None
    )
    return [
        label,
        str(len(group)),
        str(len(_scored_values(group))),
        _fmt(mean),
        _fmt(base_mean),
        _fmt(delta, signed=True),
    ]


def _overfit_warning(
    items: list[dict[str, Any]], base_items: list[dict[str, Any]]
) -> str | None:
    """dev 均值显著上涨且 holdout 均值下跌 → 预警；任一侧缺失则不判定（不误报）。"""
    if not base_items:
        return None
    by_split = _group_by(items, _item_split)
    base_by_split = _group_by(base_items, _item_split)
    cur_dev = _mean_score(by_split.get("dev", []))
    base_dev = _mean_score(base_by_split.get("dev", []))
    cur_hold = _mean_score(by_split.get("holdout", []))
    base_hold = _mean_score(base_by_split.get("holdout", []))
    if None in (cur_dev, base_dev, cur_hold, base_hold):
        return None
    dev_delta = round(cur_dev - base_dev, 3)
    hold_delta = round(cur_hold - base_hold, 3)
    if dev_delta >= OVERFIT_DEV_RISE and hold_delta <= OVERFIT_HOLDOUT_DROP:
        return (
            f"> **疑似过拟合预警：dev 均分 {_fmt(dev_delta, signed=True)}"
            f"（{_fmt(base_dev)} → {_fmt(cur_dev)}，涨幅 ≥ +{OVERFIT_DEV_RISE:.1f}），"
            f"holdout 均分 {_fmt(hold_delta, signed=True)}"
            f"（{_fmt(base_hold)} → {_fmt(cur_hold)}，跌幅 ≤ {OVERFIT_HOLDOUT_DROP:.1f}）"
            "——改动疑似只在开发集起效，先别上线。**"
        )
    return None


def _render_summary(
    results: dict[str, Any], items: list[dict[str, Any]], base_items: list[dict[str, Any]]
) -> str:
    lines: list[str] = []
    warning = _overfit_warning(items, base_items)
    if warning:
        lines.append(warning)
        lines.append("")
    lines.append("# 云蝠对话基准评测报告")
    lines.append(f"- 生成时间：{results.get('generated_at') or MISSING}")
    lines.append(f"- 评委锚点：{results.get('anchors_note') or MISSING}")
    lines.append(
        f"- 案例构成：整通 {sum(1 for i in items if i.get('kind') == 'multiturn')} 通"
        f" / 单轮快照 {sum(1 for i in items if i.get('kind') == 'snapshot')} 条"
    )
    lines.append("")

    # 总分（5 维均值）。
    overall = _mean_score(items)
    overall_base = _mean_score(base_items)
    overall_delta = (
        round(overall - overall_base, 3)
        if overall is not None and overall_base is not None else None
    )
    lines.append("## 总分（5 维均值）")
    lines.append(
        f"- 总分：{_fmt(overall)}"
        f"（案例 {len(items)}，评委计分 {len(_scored_values(items))}，"
        f"低于 {BAD_CASE_SCORE_THRESHOLD} 视为坏案例）"
    )
    if base_items:
        lines.append(f"- 基线总分：{_fmt(overall_base)}，Δ {_fmt(overall_delta, signed=True)}")
    lines.append("")

    # 分轨道 / 分切分（--compare 时带前后对比列）。
    has_base = bool(base_items)
    header = (
        "| 组 | 案例 | 计分 | 均分 | 基线均分 | Δ |" if has_base
        else "| 组 | 案例 | 计分 | 均分 |"
    )

    def _row_cells(label, group, base_group) -> list[str]:
        row = _compare_row(label, group, base_group)
        return row if has_base else row[:4]

    lines.append("## 分轨道")
    lines.append(header)
    lines.append("|---" * (6 if has_base else 4) + "|")
    by_track = _group_by(items, lambda i: str(i.get("track") or "?"))
    base_by_track = _group_by(base_items, lambda i: str(i.get("track") or "?"))
    lines.append("| " + " | ".join(_row_cells("总体", items, base_items)) + " |")
    for track in sorted(by_track):
        lines.append("| " + " | ".join(_row_cells(
            f"Track {track}", by_track[track], base_by_track.get(track, []))) + " |")
    lines.append("")

    lines.append("## 分切分")
    lines.append(header)
    lines.append("|---" * (6 if has_base else 4) + "|")
    by_split = _group_by(items, _item_split)
    base_by_split = _group_by(base_items, _item_split)
    for split in ("dev", "holdout", "未标注"):
        if split in by_split:
            lines.append("| " + " | ".join(_row_cells(
                split, by_split[split], base_by_split.get(split, []))) + " |")
    lines.append("")

    # 现象标签热力表。
    lines.append("## 现象标签热力表（均分越低越要看）")
    if has_base:
        lines.append("| 现象标签 | 案例 | 计分 | 均分 | 基线均分 | Δ |")
        lines.append("|---|---|---|---|---|---|")
    else:
        lines.append("| 现象标签 | 案例 | 计分 | 均分 |")
        lines.append("|---|---|---|---|")
    tag_counter = Counter(
        tag for item in items for tag in (item.get("phenomenon_tags") or [])
    )
    for tag, _count in sorted(tag_counter.items(), key=lambda kv: (-kv[1], kv[0])):
        group = [i for i in items if tag in (i.get("phenomenon_tags") or [])]
        base_group = [
            i for i in base_items if tag in (i.get("phenomenon_tags") or [])
        ]
        row = _compare_row(tag, group, base_group)
        if not has_base:
            row = row[:4]
        lines.append("| " + " | ".join(row) + " |")
    if not tag_counter:
        lines.append("|（无现象标签）| 0 | 0 | — |" + ("—|—|" if has_base else ""))
    lines.append("")

    # 单轮快照断言通过率。
    snapshots = [i for i in items if i.get("kind") == "snapshot"]
    if snapshots:
        passed = sum(1 for i in snapshots if i.get("assertion_pass") is True)
        rate = round(passed / len(snapshots), 3) if snapshots else None
        lines.append("## 单轮快照断言")
        lines.append(
            f"- 断言通过率：{passed}/{len(snapshots)}"
            f"（{_fmt(round(rate * 100, 1)) if rate is not None else MISSING}%）"
        )
        lines.append("")

    # 硬指标失败概览。
    hard_failed = [i for i in items if i.get("hard_failures")]
    lines.append("## 硬指标失败")
    if hard_failed:
        names = "、".join(str(i.get("case_id")) for i in hard_failed[:5])
        more = f"（等共 {len(hard_failed)} 例）" if len(hard_failed) > 5 else ""
        lines.append(f"- 失败 {len(hard_failed)} 例：{names}{more}")
    else:
        lines.append("- 无")
    return "\n".join(lines).rstrip() + "\n"


def _bad_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """坏案例筛选：综合分低于阈值，或硬指标失败，或快照断言失败。"""

    def _is_bad(item: dict[str, Any]) -> bool:
        score = item.get("score")
        if isinstance(score, (int, float)) and not isinstance(score, bool):
            if score < BAD_CASE_SCORE_THRESHOLD:
                return True
        return bool(item.get("hard_failures") or item.get("assertion_failures"))

    def _sort_key(item: dict[str, Any]) -> tuple[int, float, str]:
        score = item.get("score")
        if isinstance(score, (int, float)) and not isinstance(score, bool):
            return (0, float(score), str(item.get("case_id")))
        return (1, 0.0, str(item.get("case_id")))

    return sorted((i for i in items if _is_bad(i)), key=_sort_key)[:BAD_CASE_TOP_N]


def _failure_reasons(item: dict[str, Any]) -> str:
    reasons = [
        *(str(r) for r in (item.get("hard_failures") or [])),
        *(str(r) for r in (item.get("assertion_failures") or [])),
    ]
    if reasons:
        return "；".join(reasons)
    score = item.get("score")
    if isinstance(score, (int, float)):
        return f"综合分 {score} 低于阈值 {BAD_CASE_SCORE_THRESHOLD}"
    return "综合分缺失（评审失败），因失败项入选"


def _render_bad_cases(
    items: list[dict[str, Any]], base_items: list[dict[str, Any]]
) -> str:
    """坏案例报告。**防泄漏铁律：只展开 split=="dev" 的逐字稿与归因**；
    holdout（含切分缺失）案例只报 case_id/分数/现象标签与聚合涨跌，绝不出现任何具体台词。"""
    bad = _bad_items(items)
    lines: list[str] = ["# 坏案例报告", ""]
    lines.append(
        "> 防盲测泄漏：只展开 split=dev 案例的逐字稿与归因；holdout 与切分缺失案例"
        "只报 case_id/分数/现象标签聚合涨跌，不出现任何具体台词。"
    )
    lines.append("")
    if not bad:
        lines.append(
            f"没有低于 {BAD_CASE_SCORE_THRESHOLD} 分或硬指标/断言失败的案例。"
        )
        return "\n".join(lines) + "\n"

    dev_bad = [i for i in bad if _item_split(i) == "dev"]
    rest_bad = [i for i in bad if _item_split(i) != "dev"]

    lines.append(f"## dev 坏案例（{len(dev_bad)} 例，逐字稿与归因全展开）")
    lines.append("")
    for item in dev_bad:
        score = item.get("score")
        score_text = _fmt(float(score)) if isinstance(score, (int, float)) \
            and not isinstance(score, bool) else MISSING
        lines.append(
            f"### {item.get('case_id')}"
            f"（Track {item.get('track') or '?'} · dev · 均分 {score_text}）"
        )
        tags = "、".join(str(t) for t in (item.get("phenomenon_tags") or [])) or "无"
        lines.append(f"- 现象标签：{tags}")
        lines.append(f"- 失败项：{_failure_reasons(item)}")
        if item.get("end_reason"):
            lines.append(f"- 结束原因：{item['end_reason']}")
        lines.append("- 逐字稿：")
        lines.append("```text")
        lines.append(str(item.get("transcript") or "（逐字稿缺失）"))
        lines.append("```")
        lines.append("")
    if not dev_bad:
        lines.append("（本轮没有 dev 集坏案例。）")
        lines.append("")

    lines.append(f"## holdout / 未标注坏案例（{len(rest_bad)} 例，防泄漏聚合视图）")
    by_split = _group_by(rest_bad, _item_split)
    base_by_split = _group_by(base_items, _item_split)
    for split in ("holdout", "未标注"):
        group = by_split.get(split, [])
        if not group:
            continue
        lines.append("")
        mean = _mean_score(group)
        base_group = base_by_split.get(split, [])
        base_mean = _mean_score(base_group)
        delta = (
            round(mean - base_mean, 3)
            if mean is not None and base_mean is not None else None
        )
        head = f"### {split}（{len(group)} 例，均分 {_fmt(mean)}"
        if base_items:
            head += f"，较基线 {_fmt(delta, signed=True)}（{_fmt(base_mean)} → {_fmt(mean)}）"
        lines.append(head + "）")
        lines.append("")
        lines.append("| case_id | 轨道 | 均分 | 现象标签 | 失败项数（硬指标/断言） |")
        lines.append("|---|---|---|---|---|")
        for item in group:
            tags = "、".join(str(t) for t in (item.get("phenomenon_tags") or [])) or "无"
            score = item.get("score")
            score_text = _fmt(float(score)) if isinstance(score, (int, float)) \
                and not isinstance(score, bool) else MISSING
            fail_counts = (
                f"{len(item.get('hard_failures') or [])}/"
                f"{len(item.get('assertion_failures') or [])}"
            )
            lines.append(
                f"| {item.get('case_id')} | {item.get('track') or '?'} "
                f"| {score_text} | {tags} | {fail_counts} |"
            )
    if not rest_bad:
        lines.append("")
        lines.append("（本轮没有 holdout / 未标注坏案例。）")
    return "\n".join(lines).rstrip() + "\n"


def _align_baseline_items(
    items: list[dict[str, Any]], base_items: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """子集对比同口径对齐：若两侧存在共同 case_id，仅按交集计算基线均值与过拟合预警。"""
    if not items or not base_items:
        return base_items
    cur_ids = {str(i.get("case_id")) for i in items if i.get("case_id")}
    if not cur_ids:
        return base_items
    matched = [b for b in base_items if str(b.get("case_id")) in cur_ids]
    return matched if matched else base_items


def render_reports(
    results: dict[str, Any], *, baseline: dict[str, Any] | None = None
) -> tuple[str, str]:
    """从评测结果渲染 (summary_md, bad_cases_md)。

    ``results`` / ``baseline`` 都是 results.json 同构（``{"items": [...]}``）。
    评委 null 分、缺失 split、空 baseline 一律优雅降级：均值缺了显示占位符、
    预警缺一侧就判定不了，绝不除零崩溃。
    """
    items = list((results or {}).get("items") or [])
    base_items = _align_baseline_items(items, list((baseline or {}).get("items") or []))
    summary_md = _render_summary(results or {}, items, base_items)
    bad_cases_md = _render_bad_cases(items, base_items)
    return summary_md, bad_cases_md


# ── diff_showcase（纯函数）：--compare 的 Leader 汇报级前后对比档 ─────────────

# 5 维流畅自然度的人类可读定义（维度名以 FLUENCY_JUDGE_DIMENSIONS 为准）。
_FLUENCY_DIM_DESCRIPTIONS: dict[str, str] = {
    "like_human": "像真人：语气与措辞贴近真人对接，没有客服腔、翻译腔与背稿感",
    "natural_transition": "过渡自然：顺着对方上一轮的话头推进，不硬转话题、不无视对方发言",
    "not_formlike": "不像表单：不逐项念清单式内容，没有书面公文腔与括号舞台说明",
    "recovery_under_friction": "受挫恢复：被质疑、打断或推脱（如催加微信）时不硬顶复读，能自然缓冲接住",
    "spoken_rhythm": "口语节奏：短句为主、长短有变化、断句自然，不连珠炮也不机械停顿",
}


def _score_value(item: dict[str, Any]) -> float | None:
    """单案例综合分；评委 null / 非法类型一律按缺失（None）降级。"""
    score = (item or {}).get("score")
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        return float(score)
    return None


def _judge_notes(judge: Any) -> str:
    """评委 5 维分与理由一行化；评委缺失 / 维度缺失优雅降级，不崩溃。"""
    from services.conversation.simulated_call import FLUENCY_JUDGE_DIMENSIONS

    if not isinstance(judge, dict):
        return "评委分缺失（评审失败）"
    reasons = judge.get("reasons") if isinstance(judge.get("reasons"), dict) else {}
    parts: list[str] = []
    for dim in FLUENCY_JUDGE_DIMENSIONS:
        value = judge.get(dim)
        value_text = (
            _fmt(float(value))
            if isinstance(value, (int, float)) and not isinstance(value, bool)
            else MISSING
        )
        reason = str((reasons or {}).get(dim) or "").strip()
        parts.append(
            f"{dim} {value_text}/10：{reason}" if reason else f"{dim} {value_text}/10"
        )
    return "；".join(parts)


def _rubric_lines() -> list[str]:
    """5 维打分口径逐条说明（维度名以评委同一份常量为准）。"""
    from services.conversation.simulated_call import FLUENCY_JUDGE_DIMENSIONS

    return [
        f"- `{dim}`（0–10 分）：{_FLUENCY_DIM_DESCRIPTIONS.get(dim, '定义见评委提示词')}"
        for dim in FLUENCY_JUDGE_DIMENSIONS
    ]


def _select_showcase_pairs(
    items: list[dict[str, Any]],
    base_items: list[dict[str, Any]],
    max_cases: int,
) -> tuple[list[tuple[float, dict[str, Any], dict[str, Any]]],
           list[tuple[float, dict[str, Any], dict[str, Any]]], int]:
    """按 case_id 精确配对，挑选 dev 前后对比案例。

    **防盲测泄漏铁律**：只有当前与基线两侧 split 都是 dev 的配对才允许展开逐字稿
    （``_item_split`` 把缺失/非法 split 归为「未标注」，天然挡住）；holdout 案例只进
    聚合分数表，绝不展开台词或评委理由。任一侧评委分缺失（None）的配对跳过并计数，
    如实披露。返回（进步对 Δ 降序、退步对 Δ 升序、因缺分跳过的 dev 配对数）；
    进步取 Top ``max_cases - 2``、退步最多 2 例。
    """
    base_index: dict[Any, dict[str, Any]] = {}
    for item in base_items:
        cid = item.get("case_id")
        if cid is not None and cid not in base_index:
            base_index[cid] = item
    improved: list[tuple[float, dict[str, Any], dict[str, Any]]] = []
    regressed: list[tuple[float, dict[str, Any], dict[str, Any]]] = []
    skipped_missing_score = 0
    seen: set[Any] = set()
    for cur in items:
        cid = cur.get("case_id")
        if cid is None or cid in seen:
            continue
        seen.add(cid)
        base = base_index.get(cid)
        if base is None:
            continue
        if _item_split(cur) != "dev" or _item_split(base) != "dev":
            continue
        cur_score = _score_value(cur)
        base_score = _score_value(base)
        if cur_score is None or base_score is None:
            skipped_missing_score += 1
            continue
        delta = round(cur_score - base_score, 3)
        if delta > 0:
            improved.append((delta, cur, base))
        elif delta < 0:
            regressed.append((delta, cur, base))
    improved.sort(key=lambda p: (-p[0], str(p[1].get("case_id"))))
    regressed.sort(key=lambda p: (p[0], str(p[1].get("case_id"))))
    return improved[: max(0, max_cases - 2)], regressed[:2], skipped_missing_score


def _render_showcase_case(
    delta: float, cur: dict[str, Any], base: dict[str, Any], *, improved: bool
) -> list[str]:
    """单个 dev 配对案例的修改前后完整逐字稿与评委理由。"""
    label = "进步" if improved else "退步"
    track = str(cur.get("track") or "?")
    tags = "、".join(str(t) for t in (cur.get("phenomenon_tags") or [])) or "无"
    cur_score = _score_value(cur)
    base_score = _score_value(base)
    return [
        f"### 【{label}】{cur.get('case_id')}"
        f"（Track {track} · dev：{_fmt(base_score)} → {_fmt(cur_score)}，"
        f"Δ {_fmt(delta, signed=True)}）",
        f"- 现象标签：{tags}",
        f"- 修改前得分 {_fmt(base_score)}，评委理由：{_judge_notes(base.get('judge'))}",
        "```text",
        str(base.get("transcript") or "（逐字稿缺失）"),
        "```",
        f"- 修改后得分 {_fmt(cur_score)}，评委理由：{_judge_notes(cur.get('judge'))}",
        "```text",
        str(cur.get("transcript") or "（逐字稿缺失）"),
        "```",
        "",
    ]


def render_diff_showcase(
    results: dict[str, Any], baseline: dict[str, Any], *, max_cases: int = 8
) -> str:
    """从当前与基线 results.json 渲染 diff_showcase.md（Leader 汇报级，纯函数）。

    结构：打分规则说明（5 维 0–10 口径 / 低分坏案例阈值 / 硬指标 / 过拟合预警 /
    评委锚点机制）→ 前后整体分数对比（总分 / 分轨 / 分切分）→ 现象标签涨跌 →
    精选 dev 案例修改前后完整逐字稿对比（进步 Top ``max_cases - 2`` + 退步最多 2 例，
    按分数提升幅度降序）。case_id 精确配对；任一侧缺失 / 评委 None 分优雅降级
    （跳过并如实披露数量），不崩溃。

    **防盲测泄漏铁律**：逐字稿与评委理由只展开当前与基线两侧 split 都是 dev 的配对；
    holdout 与切分缺失案例只进聚合分数表，绝不出现任何台词。
    """
    items = list((results or {}).get("items") or [])
    base_items = _align_baseline_items(items, list((baseline or {}).get("items") or []))
    lines: list[str] = [
        "# 云蝠基准调优前后对比（diff_showcase）",
        "",
        "> 防盲测泄漏：本档逐字稿与评委理由只来自 split=dev 配对案例；",
        "> holdout 与切分缺失案例只进下面的聚合分数表，绝不出现任何台词。",
        "",
        "## 打分规则说明",
        "",
        "### 5 维流畅自然度（每维 0–10 分，综合分 = 5 维均值）",
        *_rubric_lines(),
        "",
        "### 阈值与硬指标口径（整通 AI 侧，确定性可复现）",
        f"- 低分坏案例阈值：综合分 < {BAD_CASE_SCORE_THRESHOLD}，或有任一硬指标/快照断言失败。",
        f"- 超长轮：单轮 AI 发言 > {LONG_TURN_CHARS} 字记为超长轮，超长轮占比 > "
        f"{HARD_LONG_TURN_RATIO} 判失败（同时关注平均每轮字数）。",
        f"- 相邻轮重复度：相邻 AI 轮字级 bigram jaccard 峰值 ≥ {HARD_NEIGHBOR_JACCARD} 判自我复读。",
        f"- 机器人腔命中：全通机器人腔标签命中 ≥ {HARD_ROBOTIC_HITS} 处判失败。",
        "",
        "### 过拟合预警规则",
        f"- dev 均分较基线涨幅 ≥ +{OVERFIT_DEV_RISE:.1f} 且 holdout 均分 Δ ≤ "
        f"{OVERFIT_HOLDOUT_DROP:.1f} 时，summary.md 顶部标红「疑似过拟合预警」——"
        "改动疑似只在开发集起效，先别上线。",
        "",
        "### 评委校准锚点",
        "- 评委打分前用真实云蝠好/坏片段人工冻结为校准锚点（judge_anchors.json，"
        "--anchors 注入）统一 0–10 打分口径；锚点缺失时退化为无锚点校准并在 summary 注明。",
        "",
    ]

    # 前后整体分数对比（总分 / 分轨 / 分切分；holdout 只在此聚合出现）。
    lines.append("## 前后整体分数对比")
    lines.append("")
    lines.append("| 组 | 基线均分 | 当前均分 | Δ |")
    lines.append("|---|---|---|---|")

    def _row(label: str, group: list[dict[str, Any]], base_group: list[dict[str, Any]]) -> None:
        cur_mean = _mean_score(group)
        base_mean = _mean_score(base_group)
        delta = (
            round(cur_mean - base_mean, 3)
            if cur_mean is not None and base_mean is not None else None
        )
        lines.append(
            f"| {label} | {_fmt(base_mean)} | {_fmt(cur_mean)} | {_fmt(delta, signed=True)} |"
        )

    by_track = _group_by(items, lambda i: str(i.get("track") or "?"))
    base_by_track = _group_by(base_items, lambda i: str(i.get("track") or "?"))
    by_split = _group_by(items, _item_split)
    base_by_split = _group_by(base_items, _item_split)
    _row("总分", items, base_items)
    for track, group in sorted(by_track.items()):
        _row(f"Track {track}", group, base_by_track.get(track, []))
    for split in ("dev", "holdout", "未标注"):
        if split in by_split:
            _row(split, by_split[split], base_by_split.get(split, []))
    lines.append("")

    # 现象标签涨跌表。
    lines.append("### 现象标签涨跌")
    lines.append("")
    lines.append("| 现象标签 | 基线均分 | 当前均分 | Δ |")
    lines.append("|---|---|---|---|")
    tag_counter = Counter(
        tag for item in items for tag in (item.get("phenomenon_tags") or [])
    )
    base_tag_counter = Counter(
        tag for item in base_items for tag in (item.get("phenomenon_tags") or [])
    )
    all_tags = sorted(
        set(tag_counter) | set(base_tag_counter),
        key=lambda t: (-tag_counter.get(t, 0), -base_tag_counter.get(t, 0), str(t)),
    )
    for tag in all_tags:
        group = [i for i in items if tag in (i.get("phenomenon_tags") or [])]
        base_group = [i for i in base_items if tag in (i.get("phenomenon_tags") or [])]
        cur_mean = _mean_score(group)
        base_mean = _mean_score(base_group)
        delta = (
            round(cur_mean - base_mean, 3)
            if cur_mean is not None and base_mean is not None else None
        )
        lines.append(
            f"| {tag} | {_fmt(base_mean)} | {_fmt(cur_mean)} | {_fmt(delta, signed=True)} |"
        )
    if not all_tags:
        lines.append("|（无现象标签）| — | — | — |")
    lines.append("")

    # 精选 dev 案例前后完整逐字稿对比（进步降序 + 退步，绝不展开 holdout）。
    lines.append("## 精选 dev 案例前后逐字稿对比")
    lines.append("")
    improved, regressed, skipped = _select_showcase_pairs(items, base_items, max_cases)
    if not improved and not regressed:
        lines.append("（当前与基线没有可配对且分数有变化的 dev 案例，跳过逐字稿对比。）")
        lines.append("")
    for delta, cur, base in improved:
        lines.extend(_render_showcase_case(delta, cur, base, improved=True))
    for delta, cur, base in regressed:
        lines.extend(_render_showcase_case(delta, cur, base, improved=False))
    if skipped:
        lines.append(f"（另有 {skipped} 个 dev 配对案例因评委分缺失未入选逐字稿对比。）")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ── 运行时编排 ────────────────────────────────────────────────────────────────

def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_anchors(path: Path) -> tuple[list[dict[str, Any]] | None, str]:
    """读评委校准锚点；文件缺失/为空时退化为无锚点校准并返回注明文案。"""
    if not path.exists():
        return None, f"无（锚点文件缺失：{path}，评委退化为无锚点校准）"
    data = _load_json(path)
    raw = data.get("anchors") if isinstance(data, dict) else data
    anchors = [a for a in (raw or []) if isinstance(a, dict)]
    if not anchors:
        return None, f"无（锚点文件为空：{path}，评委退化为无锚点校准）"
    return anchors, f"{len(anchors)} 条（{path.name}）"


def render_multiturn_transcript(opening: str, turns: list[dict[str, Any]]) -> str:
    """整通逐字稿（报告展开用；也是评委的唯一输入来源）。"""
    lines = [f"AI（开场）：{opening or ''}"]
    for record in turns or []:
        lines.append(f"对方：{record.get('supplier_text') or '（静默）'}")
        lines.append(f"AI：{record.get('agent_reply') or '（没说话）'}")
    return "\n".join(lines)


def render_snapshot_transcript(snapshot: dict[str, Any], reply: str) -> str:
    """单轮快照逐字稿（历史 + 本轮输入 + AI 回复）。"""
    lines = []
    for turn in snapshot.get("history") or []:
        role = "AI" if turn.get("role") == "agent" else "对方"
        lines.append(f"{role}：{turn.get('text') or ''}")
    lines.append(f"对方：{snapshot.get('user_input') or ''}")
    lines.append(f"AI：{reply or '（没说话）'}")
    return "\n".join(lines)


def _track_a_supplier_stock_facts() -> str:
    """复用模拟通话性格库的现货底牌，给轨道 A 动态供应商对手提供可报价事实。"""
    from services.conversation.simulated_call import load_persona_library

    stock = load_persona_library()["stocks"]["in"]
    low, high = stock["low_spec"], stock["high_spec"]
    return (
        f"4070 低配：{low['stock_note']}，月租 {low['monthly_rent']}，半年租 {low['half_year_rent']}，年租 {low['annual_rent']}；"
        f"4090 高配：{high['stock_note']}，月租 {high['monthly_rent']}，半年租 {high['half_year_rent']}，年租 {high['annual_rent']}；"
        f"交付：{stock['delivery_days']}；押金：{stock['deposit']}；发票：{stock['invoice']}；"
        f"微信：{stock['wechat_note']}。"
    )


def _phenomenon_opponent(case: dict[str, Any]):
    """case → PhenomenonOpponent（轨道 A 强制注入供应商角色边界与现货底牌，防买方/卖方反转）。"""
    from services.conversation.simulated_call import PhenomenonOpponent

    raw_persona = case.get("opponent_persona")
    if isinstance(raw_persona, dict):
        persona = dict(raw_persona)
    else:
        persona = {"identity": str(raw_persona or "普通接电话的人")}
    if str(case.get("track") or "").upper() == "A":
        persona.setdefault(
            "role_boundary",
            "你是接电话的塔式工作站租赁供应商（优易电脑租赁，卖方/出租方），打电话来的是向你询价的采购方（买家）。"
            "你有下面这些现货与月租底牌，对方问价时按你的性格正常报或谈条件，绝不要把自己当采购方去反问对方报价。",
        )
        persona.setdefault("facts", _track_a_supplier_stock_facts())
    return PhenomenonOpponent(
        opening_line=case.get("opening_line"),
        persona=persona,
        events=case.get("events") or [],
    )


async def run_track_a_case(
    case: dict[str, Any],
    *,
    out_dir: Path,
    seq: int,
    judge,
    do_judge: bool,
    max_turns: int,
) -> dict[str, Any]:
    """轨道 A：线上同款双脑链路（run_simulated_call），评委另行按 5 维口径打分。"""
    from services.conversation.simulated_call import (
        hard_check_failures,
        run_simulated_call,
    )

    opponent = _phenomenon_opponent(case)
    # persona_id/stock_id 只作 trace 文件名与元数据占位（对手由 PhenomenonOpponent
    # 扮演，性格库人设不参与本轮对话）。
    call = await run_simulated_call(
        persona_id="a1", stock_id="in", seq=seq, out_dir=out_dir,
        supplier=opponent, judge=None, do_judge=False, max_turns=max_turns,
    )
    metrics = compute_hard_metrics(call["turns"])
    failures = hard_metric_failures(metrics) + [
        f"sim硬检查:{v}" for v in hard_check_failures(call)
    ]
    judge_result = None
    if do_judge and judge is not None:
        judge_result = await judge.judge_transcript(
            render_multiturn_transcript(call["opening"], call["turns"]),
            phenomenon_tags=case.get("phenomenon_tags") or [],
        )
    return {
        "case_id": case.get("case_id"),
        "asset_id": case.get("asset_id"),
        "kind": "multiturn",
        "track": "A",
        "split": case.get("split"),
        "phenomenon_tags": case.get("phenomenon_tags") or [],
        "profile_id": case.get("profile_id"),
        "opening": call["opening"],
        "end_reason": call.get("end_reason"),
        "turn_count": call.get("turn_count"),
        "duration_seconds": call.get("duration_seconds"),
        "turns": call["turns"],
        "hard_metrics": metrics,
        "hard_failures": failures,
        "assertion_failures": [],
        "triggered_events": list(getattr(opponent, "triggered_events", []) or []),
        "judge": judge_result,
        "score": fluency_score(judge_result),
        "transcript": render_multiturn_transcript(call["opening"], call["turns"]),
        "trace_path": call.get("trace_path"),
        "transcript_path": call.get("transcript_path"),
    }


async def run_track_b_case(
    case: dict[str, Any], *, brain, judge, do_judge: bool, max_turns: int
) -> dict[str, Any]:
    """轨道 B：通用底层链（run_generic_track_call）。"""
    from services.conversation.simulated_call import run_generic_track_call

    opponent = _phenomenon_opponent(case)
    result = await run_generic_track_call(
        case, brain=brain, opponent=opponent, max_turns=max_turns
    )
    metrics = compute_hard_metrics(result["turns"])
    judge_result = None
    if do_judge and judge is not None:
        judge_result = await judge.judge_transcript(
            render_multiturn_transcript(result["opening"], result["turns"]),
            phenomenon_tags=case.get("phenomenon_tags") or [],
        )
    return {
        "case_id": case.get("case_id"),
        "asset_id": case.get("asset_id"),
        "kind": "multiturn",
        "track": "B",
        "split": result.get("split") or case.get("split"),
        "phenomenon_tags": case.get("phenomenon_tags") or [],
        "opening": result["opening"],
        "end_reason": result.get("end_reason"),
        "turn_count": result.get("turn_count"),
        "duration_seconds": result.get("duration_seconds"),
        "turns": result["turns"],
        "hard_metrics": metrics,
        "hard_failures": hard_metric_failures(metrics),
        "assertion_failures": [],
        "triggered_events": result.get("triggered_events") or [],
        "judge": judge_result,
        "score": fluency_score(judge_result),
        "transcript": render_multiturn_transcript(result["opening"], result["turns"]),
    }


def _snapshot_policy_and_system(
    snapshot: dict[str, Any], parent: dict[str, Any] | None
) -> tuple[str, str, Any, Any]:
    """快照 → (domain, system_prompt, policy, call_task)：决策与提示词都复用现有唯一拼装。"""
    from services.conversation.prompt_builder import build_chat_brain_prompt
    from services.conversation.rules import TurnPolicyEngine
    from services.conversation.simulated_call import build_generic_role_system
    from services.task.main_agent import compile_call_tasks, load_profile

    parent = parent or {}
    track = snapshot.get("track")
    if track == "B":
        role = parent.get("generic_role")
        if not isinstance(role, dict):
            raise ValueError(
                f"快照 {snapshot.get('snapshot_id')} 找不到同 asset 的轨道 B 父案例"
                " generic_role（快照人设从父案例派生）"
            )
        return "generic", build_generic_role_system(role), TurnPolicyEngine(domain="generic"), None
    profile_id = parent.get("profile_id")
    if not profile_id:
        raise ValueError(
            f"快照 {snapshot.get('snapshot_id')} 找不到同 asset 的轨道 A 父案例 profile_id"
        )
    task = compile_call_tasks(load_profile(profile_id))[0]
    return (
        "procurement",
        build_chat_brain_prompt(task),
        TurnPolicyEngine(supplier_short=task.supplier.name),
        task,
    )


async def run_snapshot_case(
    snapshot: dict[str, Any], parent: dict[str, Any] | None, *, brain, judge, do_judge: bool
) -> dict[str, Any]:
    """单轮快照：streak 注入 → plan_turn 决策 → llm 轮单次生成 → 确定性断言。

    streak 注入口径与整通同一份（TurnPolicyEngine + plan_turn）；轨道 A 的
    interruption 准则用 ``guideline_message_for``（唯一拼装）注入。
    """
    from services.conversation.context import BrainRequest, TurnParams
    from services.conversation.de_robotize import de_robotize_text
    from services.conversation.turn import (
        active_guideline_state,
        guideline_message_for,
        plan_turn,
        strip_interrupt_tag,
    )

    domain, system, policy, call_task = _snapshot_policy_and_system(snapshot, parent)
    # 快照是通话中段的一瞬：开场必已送达，然后按快照注入连喂/打断连击状态。
    policy.mark_opening_delivered()
    policy.hello_streak = int(snapshot.get("hello_streak") or 0)
    policy.interruption_streak = int(snapshot.get("interruption_streak") or 0)

    user_input = str(snapshot.get("user_input") or "")
    plan = plan_turn(policy, user_input)
    hungup = bool(getattr(plan.decision, "should_hangup", False)) or plan.action == "hangup"
    reply = ""
    hits: list[str] = []
    if plan.action == "canned":
        reply = str(getattr(plan.decision, "canned_reply", "") or "")
    elif plan.action == "llm":
        messages = [{"role": "system", "content": system}]
        for turn in snapshot.get("history") or []:
            role = "assistant" if turn.get("role") == "agent" else "user"
            messages.append({"role": role, "content": str(turn.get("text") or "")})
        if domain == "procurement":
            last_agent = next(
                (
                    str(t.get("text") or "")
                    for t in reversed(snapshot.get("history") or [])
                    if t.get("role") == "agent"
                ),
                "",
            )
            guideline = guideline_message_for(
                call_task, active_guideline_state(policy),
                played_text=strip_interrupt_tag(last_agent),
            )
            if guideline:
                messages.append({"role": "system", "content": guideline})
        messages.append({"role": "user", "content": user_input})
        raw = await brain.generate(BrainRequest(messages=messages, params=TurnParams()))
        reply, hits = de_robotize_text(raw or "", domain=domain)
        reply = reply.strip()
    # skip / hangup 轮：reply 保持空串（断言按 outcome 判定）。

    outcome = {
        "action": plan.action,
        "hungup": hungup,
        "hangup_reason": getattr(plan.decision, "disposition", None),
        "robotic_hits": hits,
        "hello_streak": policy.hello_streak,
        "interruption_streak": policy.interruption_streak,
    }
    ok, failures = evaluate_snapshot_assertions(
        reply, outcome, snapshot.get("assertions") or {}
    )
    judge_result = None
    if do_judge and judge is not None:
        tag = snapshot.get("phenomenon_tag")
        judge_result = await judge.judge_transcript(
            render_snapshot_transcript(snapshot, reply),
            phenomenon_tags=[str(tag)] if tag else [],
        )
    return {
        "case_id": snapshot.get("snapshot_id"),
        "snapshot_id": snapshot.get("snapshot_id"),
        "asset_id": snapshot.get("asset_id"),
        "kind": "snapshot",
        "track": snapshot.get("track"),
        "split": snapshot.get("split"),
        "phenomenon_tags": (
            [str(snapshot["phenomenon_tag"])] if snapshot.get("phenomenon_tag") else []
        ),
        "reply": reply,
        "outcome": outcome,
        "assertion_pass": ok,
        "assertion_failures": failures,
        "hard_failures": [],
        "judge": judge_result,
        "score": fluency_score(judge_result),
        "transcript": render_snapshot_transcript(snapshot, reply),
        "history": snapshot.get("history") or [],
    }


def _error_item(source: dict[str, Any], kind: str, exc: Exception) -> dict[str, Any]:
    """单案例失败隔离：记错误继续跑，评委分按缺失降级，绝不拖垮整批。"""
    return {
        "case_id": source.get("case_id") or source.get("snapshot_id"),
        "asset_id": source.get("asset_id"),
        "kind": kind,
        "track": source.get("track"),
        "split": source.get("split"),
        "phenomenon_tags": source.get("phenomenon_tags") or (
            [str(source["phenomenon_tag"])] if source.get("phenomenon_tag") else []
        ),
        "status": "error",
        "error": f"{type(exc).__name__}: {exc}",
        "score": None,
        "hard_failures": [],
        "assertion_failures": [],
        "transcript": "",
    }


def _filter_cases(cases: list[dict[str, Any]], split: str, track: str) -> list[dict[str, Any]]:
    def _keep(case: dict[str, Any]) -> bool:
        if split != "all" and case.get("split") != split:
            return False
        if track != "all" and case.get("track") != track:
            return False
        return True

    return [c for c in (cases or []) if isinstance(c, dict) and _keep(c)]


async def run_eval(args: argparse.Namespace, out_dir: Path) -> dict[str, Any]:
    """跑完整评测，返回 results.json 同构 dict（调用方负责落盘）。"""
    from services.conversation.brain import OpenAICompatibleChatBrain
    from services.conversation.simulated_call import (
        DEFAULT_BRAIN_MODEL,
        DEFAULT_JUDGE_MODEL,
        CalibratedFluencyJudge,
    )

    need_multiturn = args.mode in ("all", "multiturn")
    need_snapshots = args.mode in ("all", "snapshots")
    cases_dir = Path(args.cases_dir)

    multiturn_cases: list[dict[str, Any]] = []
    snapshots: list[dict[str, Any]] = []
    if need_multiturn:
        data = _load_json(cases_dir / "cases_multiturn.json")
        raw = data.get("cases") if isinstance(data, dict) else data
        multiturn_cases = _filter_cases(list(raw or []), args.split, args.track)
    if need_snapshots:
        data = _load_json(cases_dir / "cases_snapshots.json")
        raw = data.get("snapshots") if isinstance(data, dict) else data
        snapshots = _filter_cases(list(raw or []), args.split, args.track)

    # 评委开关：默认多轮开、单轮快照关（秒级快回归）；显式 --judge/--no-judge 覆盖两者。
    do_judge_multi = bool(args.judge) if args.judge is not None else True
    do_judge_snap = bool(args.judge) if args.judge is not None else False
    want_judge = (do_judge_multi and need_multiturn and multiturn_cases) or (
        do_judge_snap and need_snapshots and snapshots
    )
    judge = None
    anchors_note = "未启用评委（--no-judge）"
    if want_judge:
        anchors, anchors_note = _load_anchors(Path(args.anchors))
        judge = CalibratedFluencyJudge(DEFAULT_JUDGE_MODEL, anchors=anchors)

    track_b_brain = OpenAICompatibleChatBrain(model=DEFAULT_BRAIN_MODEL)
    snapshot_brain = OpenAICompatibleChatBrain(model=DEFAULT_BRAIN_MODEL)

    items: list[dict[str, Any]] = []
    calls_dir = out_dir / "calls"
    for index, case in enumerate(multiturn_cases, start=1):
        try:
            if case.get("track") == "B":
                item = await run_track_b_case(
                    case, brain=track_b_brain, judge=judge,
                    do_judge=do_judge_multi, max_turns=args.max_turns,
                )
            else:
                item = await run_track_a_case(
                    case, out_dir=calls_dir, seq=index, judge=judge,
                    do_judge=do_judge_multi, max_turns=args.max_turns,
                )
        except Exception as exc:  # noqa: BLE001 — 单案例失败隔离，继续跑下一通
            item = _error_item(case, "multiturn", exc)
        items.append(item)

    parent_index = {
        (c.get("asset_id"), c.get("track")): c for c in multiturn_cases
    }
    for snapshot in snapshots:
        try:
            parent = parent_index.get((snapshot.get("asset_id"), snapshot.get("track")))
            item = await run_snapshot_case(
                snapshot, parent, brain=snapshot_brain,
                judge=judge, do_judge=do_judge_snap,
            )
        except Exception as exc:  # noqa: BLE001
            item = _error_item(snapshot, "snapshot", exc)
        items.append(item)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": args.mode,
        "split": args.split,
        "track": args.track,
        "max_turns": args.max_turns,
        "cases_dir": str(cases_dir),
        "anchors_note": anchors_note,
        "items": items,
    }


def _console_summary(results: dict[str, Any]) -> str:
    """结束打印：总分 / 分轨道 / 分切分 / Top 坏案例现象分布。"""
    items = list(results.get("items") or [])
    lines = ["== 云蝠基准评测完成 =="]
    lines.append(
        f"总分（5 维均值）: {_fmt(_mean_score(items))}"
        f"（计分 {len(_scored_values(items))}/{len(items)}）"
    )
    for track, group in sorted(_group_by(items, lambda i: str(i.get("track") or "?")).items()):
        lines.append(f"Track {track} 均分: {_fmt(_mean_score(group))}（{len(group)} 例）")
    for split, group in sorted(_group_by(items, _item_split).items()):
        lines.append(f"{split} 均分: {_fmt(_mean_score(group))}（{len(group)} 例）")
    bad = _bad_items(items)
    tag_counter = Counter(
        tag for item in bad for tag in (item.get("phenomenon_tags") or [])
    )
    dist = ", ".join(f"{tag}×{n}" for tag, n in tag_counter.most_common()) or "无"
    lines.append(f"Top 坏案例现象分布（{len(bad)} 例）: {dist}")
    return "\n".join(lines)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="云蝠对话基准统一评测：双轨多轮 + 单轮快照快回归 + 防过拟合报告"
    )
    parser.add_argument("--mode", choices=("all", "multiturn", "snapshots"), default="all")
    parser.add_argument("--split", choices=("all", "dev", "holdout"), default="all")
    parser.add_argument("--track", choices=("all", "A", "B"), default="all")
    parser.add_argument(
        "--judge", action=argparse.BooleanOptionalAction, default=None,
        help="评委开关；默认多轮开、单轮快照关（秒级快回归）",
    )
    parser.add_argument("--anchors", default=str(DEFAULT_ANCHORS_PATH))
    parser.add_argument(
        "--compare", default=None, help="基线 run 目录（内含 results.json），输出前后对比与过拟合预警"
    )
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--max-turns", type=int, default=16)
    parser.add_argument(
        "--cases-dir", default=str(DEFAULT_CASES_DIR),
        help="案例目录（含 cases_multiturn.json / cases_snapshots.json）",
    )
    return parser.parse_args(argv)


_PROTECTED_SWITCHES = {"INQUIRY_DECOUPLED_CHAT", "VOICE_BRAIN_LED"}


def _load_env_skip_protected(env_path: Path) -> None:
    """加载本地 .env 的 Key 等配置；两个回合开关跳过（运行时已显式设）。"""
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().strip("'\"")
        if key in _PROTECTED_SWITCHES:
            continue
        os.environ.setdefault(key, value.strip().strip("'\""))


def _prepare_runtime_env() -> None:
    """CLI 进程内、任何 services 导入之前调用（P4 惯例，与 sim_call.py 同款）。

    设线上回合开关（INQUIRY_DECOUPLED_CHAT/VOICE_BRAIN_LED，不读本机 .env 的这两
    个开关）并装载 .env 的 Key（setdefault，绝不打印）。**绝不能挪到模块导入期**：
    tests/inquiry 的运行时测试会在测试进程中 import 本模块，导入期翻转回合开关会
    污染同进程后续测试（曾致全量门禁 test_voice_post_call_qa 顺序性失败）。
    """
    os.environ["INQUIRY_DECOUPLED_CHAT"] = "1"
    os.environ["VOICE_BRAIN_LED"] = "1"
    _load_env_skip_protected(REPO_ROOT / ".env")


def main(argv: list[str] | None = None) -> int:
    _prepare_runtime_env()
    args = _parse_args(argv)
    out_dir = (
        Path(args.out_dir) if args.out_dir
        else DEFAULT_RUNS_ROOT / datetime.now().strftime("%Y%m%d-%H%M%S")
    )
    results = asyncio.run(run_eval(args, out_dir))

    baseline_results: dict[str, Any] | None = None
    if args.compare:
        baseline_results = _load_json(Path(args.compare) / "results.json")
    summary_md, bad_cases_md = render_reports(results, baseline=baseline_results)
    diff_md = (
        render_diff_showcase(results, baseline_results)
        if baseline_results is not None else None
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "summary.md").write_text(summary_md, encoding="utf-8")
    (out_dir / "bad_cases.md").write_text(bad_cases_md, encoding="utf-8")
    if diff_md is not None:
        (out_dir / "diff_showcase.md").write_text(diff_md, encoding="utf-8")

    print(_console_summary(results))
    report_files = "results.json / summary.md / bad_cases.md"
    if diff_md is not None:
        report_files += " / diff_showcase.md"
    print(f"报告目录: {out_dir}（{report_files}）")
    if baseline_results is not None:
        print(
            f"对比基线: {args.compare}"
            "（对比表已并入 summary.md，dev 前后逐字稿精选见 diff_showcase.md）"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
