#!/usr/bin/env python3
"""台词本回放硬指标脚本（tracka-hangup-fix Task 2，评分改为硬指标为主）。

读 ``sim_call.py`` 产出的 ``calls.json``（一通一行结构化字段：``opening`` /
``end_reason`` / ``turn_count`` / ``turns``，每轮 ``supplier_text`` /
``agent_reply``，**没有** ``transcript`` 字段，逐字稿从 ``turns`` 拼），
按可数的硬指标给每通打分，输出一张 markdown 表。

硬指标（对应 V2 dev 集核实的几种病）：
- 沉默收尾：末轮 AI 是空串（``call_loop`` 挂断跳过主脑时写的 ``""``）
  或含「没说话」——「先挂了啊 → AI 沉默」病灶。
- 原样复读：AI 非开场轮里，与之前任一 AI 轮去标点去空白后完全相同的轮数
  （「低配2台。」和「低配2台」算同一次复读）。
- 超长轮：AI 轮超过 35 字（``spoken_base`` 的 ≤35 字口径）。
- 结尾雷同：连续两个 AI 轮去标点后公共结尾 ≥3 字（「我等您」式口头禅）。
- 整段复述：AI 轮出现 ≥3 个数字且数字集合与上一句对方台词相同（对账式复述）。
- 舞台说明：AI 轮含「（」/「系统」/「通话结束」/「静默」（系统叙事漏出）。
- 只剩标点：AI 轮去掉标点和空白后为空（空回复只剩「。」）。

用法（开发机）::

    .venv-agent/bin/python scripts/sim_replay_metrics.py data/sim-calls/<run>/before/*/
    .venv-agent/bin/python scripts/sim_replay_metrics.py data/sim-calls/<run>/before/*/ --out docs/reports/<report>/before-metrics.md

每个目录读一份 ``calls.json``，台词本名取目录名；所有目录合成一张表打到
stdout，``--out`` 同时写文件。
"""
from __future__ import annotations

import argparse
import json
import re
import string
import sys
from pathlib import Path

# 去标点口径：ASCII 标点 + 全角标点。「原样复读」「只剩标点」「结尾雷同」共用。
_PUNCT_CHARS = frozenset(
    string.punctuation + "。，、；：？！…—·（）【】《》「」『』“”‘’〈〉〔〕"
)

# 舞台说明 / 系统叙事漏出的标记词（计划 Task 2 Interfaces 块口径）。
_STAGE_MARKERS = ("（", "系统", "通话结束", "静默")

# 结尾雷同的最小公共结尾字数（去标点后）。计划正文写「结尾 6 字」，但其自带
# 测试样例（「周四四点半，我等您」/「名额留好了，我等您」）去标点后的公共
# 结尾只有 3 字（「我等您」）；按样例为准取 ≥3，这也是 V2 台词里口头禅
# 结尾的病灶颗粒度。见 tests/inquiry/test_sim_replay_metrics.py。
TAIL_REPEAT_MIN_CHARS = 3

# 超长轮阈值（spoken_base.md 的「一轮 ≤35 字」口径）。
OVERLONG_MAX_CHARS = 35


def _normalized(text: str) -> str:
    """去标点、去空白后的正文，用于复读 / 只剩标点 / 结尾雷同的比较。"""
    return "".join(ch for ch in text if ch not in _PUNCT_CHARS and not ch.isspace())


def _common_suffix_len(a: str, b: str) -> int:
    """两段文本的公共结尾长度（逐字符从尾往头比）。"""
    n = 0
    for x, y in zip(reversed(a), reversed(b)):
        if x != y:
            break
        n += 1
    return n


def parse_call(call: dict) -> list[tuple[str, str]]:
    """把一通 call 还原成对话序列：开场 AI，之后每轮对方一句、AI 一句。

    批 runner 对模型调用失败的通会写入没有 ``opening`` / ``end_reason`` 的
    失败记录（``turns`` 为空）：这类记录没有开场轮，别凭空造一个空 AI 轮，
    否则失败行会假出「沉默收尾 = 1」。
    """
    turns: list[tuple[str, str]] = []
    if "opening" in call:
        turns.append(("ai", call["opening"]))
    for record in call.get("turns", []):
        turns.append(("supplier", record.get("supplier_text", "")))
        turns.append(("ai", record.get("agent_reply", "")))
    return turns


def count_silent_end(turns: list[tuple[str, str]]) -> int:
    """末轮 AI 是空串或含「没说话」返回 1，否则 0（含「没说话」是兼容
    transcript-*.md 里人工粘贴的场景）。"""
    ai_texts = [text for kind, text in turns if kind == "ai"]
    if not ai_texts:
        return 0
    last = ai_texts[-1]
    return 1 if last == "" or "没说话" in last else 0


def count_verbatim_repeats(turns: list[tuple[str, str]]) -> int:
    """AI 非开场轮里，与之前任一 AI 轮去标点去空白后完全相同的轮数。

    第 2、3 次出现同一句都算复读（开场轮只进参照集、不计数）；空正文
    （只剩标点的轮）不参与匹配，归「只剩标点」管。
    """
    seen: set[str] = set()
    counted = 0
    is_opening = True
    for kind, text in turns:
        if kind != "ai":
            continue
        norm = _normalized(text)
        if is_opening:
            is_opening = False
            seen.add(norm)
            continue
        if norm and norm in seen:
            counted += 1
        seen.add(norm)
    return counted


def count_overlong(turns: list[tuple[str, str]]) -> int:
    """AI 轮超过 35 字的轮数（spoken_base 的 ≤35 字口径）。"""
    return sum(1 for kind, text in turns if kind == "ai" and len(text) > OVERLONG_MAX_CHARS)


def count_tail_repeat(turns: list[tuple[str, str]]) -> int:
    """连续两个 AI 轮结尾雷同的次数（去标点后公共结尾 ≥3 字）。"""
    tails = [_normalized(text) for kind, text in turns if kind == "ai"]
    return sum(
        1
        for prev, cur in zip(tails, tails[1:])
        if _common_suffix_len(prev, cur) >= TAIL_REPEAT_MIN_CHARS
    )


def count_full_recap(turns: list[tuple[str, str]]) -> int:
    """AI 轮整段复述对方报价的轮数：出现 ≥3 个数字且数字集合与上一句
    对方台词相同（两个数字的轻确认不算）。"""
    prev_supplier = ""
    counted = 0
    for kind, text in turns:
        if kind == "supplier":
            prev_supplier = text
            continue
        nums = re.findall(r"\d+", text)
        if len(nums) >= 3 and set(nums) == set(re.findall(r"\d+", prev_supplier)):
            counted += 1
    return counted


def count_stage_direction(turns: list[tuple[str, str]]) -> int:
    """AI 轮含「（」或「系统」或「通话结束」或「静默」的轮数。"""
    return sum(
        1
        for kind, text in turns
        if kind == "ai" and any(marker in text for marker in _STAGE_MARKERS)
    )


def count_punct_only(turns: list[tuple[str, str]]) -> int:
    """AI 轮去掉标点和空白后为空的轮数（空回复只剩「。」；call_loop 挂断
    跳主脑写的空串也归这类）。"""
    return sum(1 for kind, text in turns if kind == "ai" and not _normalized(text))


def metrics_for_call(call: dict) -> dict[str, int | str]:
    """一通 call 的全部硬指标 + ``turn_count`` / ``end_reason``。"""
    turns = parse_call(call)
    return {
        "silent_end": count_silent_end(turns),
        "verbatim_repeats": count_verbatim_repeats(turns),
        "overlong": count_overlong(turns),
        "tail_repeat": count_tail_repeat(turns),
        "full_recap": count_full_recap(turns),
        "stage_direction": count_stage_direction(turns),
        "punct_only": count_punct_only(turns),
        "turn_count": call.get("turn_count", 0),
        # 失败的通没有 end_reason，退回 status（failed），表里能看出是坏行。
        "end_reason": call.get("end_reason") or call.get("status", ""),
    }


_TABLE_COLUMNS: list[tuple[str, str]] = [
    ("台词本", "name"),
    ("结束", "end_reason"),
    ("轮数", "turn_count"),
    ("沉默收尾", "silent_end"),
    ("原样复读", "verbatim_repeats"),
    (">35字", "overlong"),
    ("结尾雷同", "tail_repeat"),
    ("整段复述", "full_recap"),
    ("舞台说明", "stage_direction"),
    ("只剩标点", "punct_only"),
]


def render_table(rows: list[dict], title: str) -> str:
    """把指标行渲染成 markdown 表（列见 ``_TABLE_COLUMNS``）。"""
    header = "| " + " | ".join(name for name, _ in _TABLE_COLUMNS) + " |"
    divider = "|" + "|".join([" --- "] * len(_TABLE_COLUMNS)) + "|"
    body = [
        "| " + " | ".join(str(row.get(key, "")) for _, key in _TABLE_COLUMNS) + " |"
        for row in rows
    ]
    return "\n".join([f"# {title}", "", header, divider, *body]) + "\n"


def load_rows(dirs: list[Path]) -> list[dict]:
    """每个目录读 ``calls.json``，一通一行；台词本名取目录名。"""
    rows: list[dict] = []
    for directory in dirs:
        calls_path = directory / "calls.json"
        if not calls_path.is_file():
            raise SystemExit(f"[sim_replay_metrics] 找不到 {calls_path}")
        entries = json.loads(calls_path.read_text(encoding="utf-8"))
        for call in entries:
            row = metrics_for_call(call)
            row["name"] = directory.name
            rows.append(row)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="读 sim_call.py 产出的 calls.json，算台词本回放硬指标并输出 markdown 表"
    )
    parser.add_argument("dirs", nargs="+", type=Path, help="含 calls.json 的回放目录（一个台词本一个目录）")
    parser.add_argument("--out", type=Path, default=None, help="同时把 markdown 表写到这个 .md 文件")
    args = parser.parse_args(argv)

    rows = load_rows(args.dirs)
    table = render_table(rows, title="台词本回放硬指标")
    print(table, end="")
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(table, encoding="utf-8")
        print(f"[sim_replay_metrics] 已写入 {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
