#!/usr/bin/env python3
"""通话对话度量脚本（brain-led-dialogue 第 0 步 / 0.4，plan A1）。

输入一份通话档案 JSON（`GET /api/inquiry-v2/calls/<通话编号>` 的返回值），
输出下面几行数。能从事件和逐字稿用规则算的不调模型；要判断意思的两项
（光问不接、问不下去还追问）用裁判模型，加 ``--judge`` 才跑。

度量项（对应 plan 0.4 / spec D9）：
- 对方催问率：对方话里催问、反问的轮数 ÷ 对方总轮数（规则，正则词表）。
- 被打断后原句重说：数 ``voice.postprocess_repeat_detected`` 事件。
- 被打断后双向静默：从 ``voice.turn_interrupted`` 起，还原谁在说、谁没说，
  双方都不出声超过阈值的有几段。不能拿逐字稿表算：主脑的逐字稿行要等
  这句话结束才写入，会把「正在说话」算成空白。
  时间基线：只用带 ``payload.at``（发生时刻）的事件——``speech_created`` /
  ``speech_done``（主脑出声边界）、``asr_vad_boundary``（对方出声边界）、
  ``turn_interrupted``（锚点）。``voice.state`` 的 payload 没有 at，只在
  档案完全没有 speech 事件时退化使用（按入库时刻，阈值附近有误差，会标注）。
  已知限制：开场轮（note_turn 之前）的事件 turn_id 为空，档案接口不返回，
  开场窗口内的静默不计入。
- 开关状态：读 ``config.prompt_version``（voice.benchmark_config），改前改后能分开算。
- 光问不接、问不下去还追问：裁判模型标（``--judge``）；前者只出数，不设门槛。

用法（开发机）::

    .venv-agent/bin/python scripts/eval_dialogue_metrics.py --archive /tmp/call-<通话编号>.json
    .venv-agent/bin/python scripts/eval_dialogue_metrics.py --archive a.json --archive b.json --judge
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ── 事件与档案的取数约定 ────────────────────────────────────────────────

# 档案里事件 kind 带 voice. 前缀（consult_events.kind）。
KIND_TURN_INTERRUPTED = "voice.turn_interrupted"
KIND_REPEAT_DETECTED = "voice.postprocess_repeat_detected"
KIND_STATE = "voice.state"
KIND_VAD_BOUNDARY = "voice.asr_vad_boundary"
KIND_SPEECH_CREATED = "voice.speech_created"
KIND_SPEECH_DONE = "voice.speech_done"

# agent_state_changed 的新状态：speaking=主脑在出声，其余（listening/thinking/…）=不在出声。
AI_SPEAKING_STATE = "speaking"


def _event_time(event: dict[str, Any]) -> float | None:
    """事件时刻（epoch 秒）：优先 payload.at，回退 created_at（ISO）。"""
    payload = event.get("payload") or {}
    if isinstance(payload, dict):
        at = payload.get("at")
        if isinstance(at, (int, float)):
            return float(at)
    created = event.get("created_at")
    if isinstance(created, str) and created:
        try:
            from datetime import datetime, timezone

            return datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def flatten_events(archive: dict[str, Any]) -> list[dict[str, Any]]:
    """档案 turns[].events 摊平成带 turn_id 的事件列表，按时刻排序。

    时刻缺失的事件排最后但仍保留（度量的主体事件都带 payload.at）。
    """
    flat: list[dict[str, Any]] = []
    for bucket in archive.get("turns") or []:
        turn_id = bucket.get("turn_id")
        for event in bucket.get("events") or []:
            flat.append({
                "kind": event.get("kind") or "",
                "payload": event.get("payload") or {},
                "created_at": event.get("created_at"),
                "turn_id": turn_id,
            })
    flat.sort(key=lambda e: (_event_time(e) is None, _event_time(e) or 0.0))
    return flat


# ── 对方催问率（规则） ─────────────────────────────────────────────────

# 催问/反问词表（规则可调；来自 intent 证据里的真实对方话轮：
# 「你刚才说什么」「你是哪里啊」「那你要做什么」「你还有什么事吗」）。
URGE_PATTERNS = (
    "你刚才说什么", "你说什么", "说什么呢", "什么意思", "没听清", "听不懂",
    "再说一遍", "再说一次", "你到底", "怎么又", "你怎么又", "还有什么事",
    "还有事吗", "你还有事", "你烦不烦", "别打了", "啰嗦",
)
COUNTERQ_PATTERNS = (
    "你是哪位", "你是谁", "你哪里", "你是哪里", "哪位", "你是做什么", "你是干什么的",
    "做什么的", "干什么用", "干什么用", "你要做什么", "你想做什么", "你要干什么",
    "你想干什么", "你们是做什么", "你哪里啊", "你是干啥",
)


def _norm_dialog(text: str) -> str:
    return re.sub(r"[\s，。！？,.!?、~～…]", "", text or "")


def supplier_urgent_stats(transcript: list[dict[str, Any]]) -> dict[str, Any]:
    """对方催问率。transcript 用档案的逐字稿（speaker: supplier|agent）。"""
    turns = [
        str(row.get("text") or "")
        for row in transcript
        if row.get("speaker") == "supplier" and _norm_dialog(str(row.get("text") or ""))
    ]
    matched: list[dict[str, Any]] = []
    for text in turns:
        norm = _norm_dialog(text)
        hits = [p for p in URGE_PATTERNS + COUNTERQ_PATTERNS if p in norm]
        if hits:
            matched.append({"text": text[:60], "patterns": hits})
    total = len(turns)
    urgent = len(matched)
    rate = round(urgent / total, 4) if total else 0.0
    return {"supplier_turns": total, "urgent_turns": urgent, "rate": rate, "matched": matched}


# ── 被打断后原句重说 / 开关状态 ────────────────────────────────────────


def count_repeat_events(events: list[dict[str, Any]]) -> int:
    return sum(1 for e in events if e.get("kind") == KIND_REPEAT_DETECTED)


def prompt_version_of(archive: dict[str, Any]) -> str | None:
    config = archive.get("config")
    if isinstance(config, dict):
        version = config.get("prompt_version")
        if isinstance(version, str) and version:
            return version
    return None


# ── 被打断后双向静默（规则，事件还原） ────────────────────────────────


def _speaking_boundaries(events: list[dict[str, Any]]) -> tuple[list[tuple[float, str, bool]], bool]:
    """[(时刻, 谁, 是否开始出声)]，全部用带 payload.at 的事件，单一时间基线。

    谁：'agent'（speech_created / speech_done；档案完全没有 speech 事件时
    退化用 voice.state，返回值第二项标 approximate=True，时刻是入库时刻）
    或 'supplier'（asr_vad_boundary）。
    """
    out: list[tuple[float, str, bool]] = []
    has_speech_events = False
    for event in events:
        at = _event_time(event)
        if at is None:
            continue
        payload = event.get("payload") or {}
        if not isinstance(payload, dict):
            continue
        kind = event.get("kind")
        if kind == KIND_SPEECH_CREATED:
            has_speech_events = True
            out.append((at, "agent", True))
        elif kind == KIND_SPEECH_DONE:
            has_speech_events = True
            out.append((at, "agent", False))
        elif kind == KIND_VAD_BOUNDARY:
            speaking = payload.get("speaking")
            if isinstance(speaking, bool):
                out.append((at, "supplier", speaking))
    if has_speech_events:
        out.sort(key=lambda item: item[0])
        return out, False
    # 退化路径：voice.state 没有 payload.at，时刻取入库时刻（created_at），
    # 与 at 类事件混用会在阈值附近有误差，因此只在完全没有 speech 事件时才用。
    for event in events:
        at = _event_time(event)
        if at is None:
            continue
        payload = event.get("payload") or {}
        if event.get("kind") == KIND_STATE and isinstance(payload, dict):
            state = payload.get("state")
            if isinstance(state, str) and state:
                out.append((at, "agent", state == AI_SPEAKING_STATE))
    out.sort(key=lambda item: item[0])
    return out, True


def double_silence_segments(
    events: list[dict[str, Any]], threshold_s: float = 2.0,
) -> dict[str, Any]:
    """被打断后双方都不出声超过阈值（默认 2 秒）的段。

    从每个 ``voice.turn_interrupted`` 起看：跳过打断方（对方）还在出声的时间，
    从「两边都不出声」的第一刻起计时，到任何一方重新出声为止。
    同一段物理静默里落的第二次打断不重复开窗（合并到第一段）。
    到档案结束都没人出声的段记为 unclosed，不计入超阈段数但单独报告。
    """
    boundaries, approximate = _speaking_boundaries(events)
    interrupts = [
        {"at": _event_time(e), "turn_id": e.get("turn_id")}
        for e in events
        if e.get("kind") == KIND_TURN_INTERRUPTED and _event_time(e) is not None
    ]
    interrupts.sort(key=lambda item: item["at"] or 0.0)

    segments: list[dict[str, Any]] = []
    unclosed: list[dict[str, Any]] = []
    last_window: dict[str, Any] | None = None  # 最近一段静默区间 {"start", "end"|None}
    for interrupt in interrupts:
        t0 = float(interrupt["at"] or 0.0)
        # 同一段物理静默里落的第二次打断：落在最近静默区间（未闭合算到结尾）内
        # 就不开新窗，避免同一段静默被重复计数。
        if (
            last_window is not None
            and last_window["start"] <= t0
            and (last_window["end"] is None or t0 <= last_window["end"])
        ):
            continue
        agent_speaking = False
        supplier_speaking = False
        for at, who, starts in boundaries:
            if at >= t0:
                break
            if who == "agent":
                agent_speaking = starts
            else:
                supplier_speaking = starts
        both_silent_since: float | None = None
        if not agent_speaking and not supplier_speaking:
            both_silent_since = t0
        gap: float | None = None
        resumed_by: str | None = None
        last_agent = agent_speaking
        last_supplier = supplier_speaking
        for at, who, starts in boundaries:
            if at <= t0:
                continue
            if who == "agent":
                if starts == last_agent:
                    continue
                last_agent = starts
            else:
                if starts == last_supplier:
                    continue
                last_supplier = starts
            both_silent_now = not last_agent and not last_supplier
            if both_silent_since is None:
                if both_silent_now:
                    both_silent_since = at
                continue
            if not both_silent_now:
                gap = at - both_silent_since
                resumed_by = who
                break
        if gap is not None:
            last_window = {"start": both_silent_since, "end": both_silent_since + gap}
            if gap > threshold_s:
                segments.append({
                    "turn_id": interrupt.get("turn_id"), "gap_s": round(gap, 2),
                    "resumed_by": resumed_by,
                })
        elif both_silent_since is not None:
            # 静默一直开到档案结束（unclosed）。
            last_window = {"start": both_silent_since, "end": None}
            unclosed.append({"turn_id": interrupt.get("turn_id"), "silent_since": both_silent_since})
        else:
            last_window = None
    max_gap = max((seg["gap_s"] for seg in segments), default=0.0)
    return {
        "interrupted_turns": len(interrupts),
        "threshold_s": threshold_s,
        "segments": segments,
        "unclosed": unclosed,
        "count": len(segments),
        "max_gap_s": max_gap,
        "approximate_timeline": approximate,
    }


# ── 裁判模型的两项（--judge 才跑） ─────────────────────────────────────

JUDGE_ONLY_QUESTION_SYSTEM = (
    "你在标注一通采购询价电话里 AI（采购方）的每一句话。"
    "判断这条回复是不是「光问不接」：只有提问、没有先接对方上一句的话"
    "（顺口回应、回答对方的问题、或接对方给的信息都算接）。"
    "只输出 JSON：{\"only_question\": true/false}。"
)

JUDGE_DEAD_END_SYSTEM = (
    "你在标注一通采购询价电话。判断：供应商明确说没货/做不了/不想继续之后，"
    "AI 是否又追问了价格、租金、配置或货期（确认一句或收尾不算追问）。"
    "只输出 JSON：{\"kept_asking\": true/false, \"evidence\": \"引用原话不超过50字\"}。"
)


async def _judge_json(system: str, user: str, *, max_tokens: int = 120) -> dict[str, Any] | None:
    """调裁判模型返回 JSON；失败重试一次，仍失败返回 None（调用方标「裁判不可用」）。"""
    from services.ledger.phone_agent.event_extractor import resolve_llm_endpoint

    base_url, api_key, model = resolve_llm_endpoint(
        model=os.getenv("INQUIRY_CHAT_MODEL") or os.getenv("LLM_MODEL") or "qwen-plus",
    )
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.0, "max_tokens": max_tokens, "stream": False,
    }
    headers = {"Authorization": "Bearer " + api_key, "Content-Type": "application/json"}
    import aiohttp

    last_error: Exception | str | None = None
    for _ in range(2):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    base_url.rstrip("/") + "/chat/completions", json=body,
                    headers=headers, timeout=aiohttp.ClientTimeout(total=60),
                ) as resp:
                    data = await resp.json()
            content = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
            match = re.search(r"\{.*\}", content, re.S)
            if match:
                return json.loads(match.group(0))
            # 返回里没有 JSON：不能静默当 None，要留原因线索。
            last_error = f"judge返回无JSON: {content[:120]!r}"
        except Exception as err:  # noqa: BLE001 — 评测脚本容忍单次失败
            last_error = err
    print(f"[judge-unavailable] {last_error}", file=sys.stderr)
    return None


async def judge_only_question_rate(transcript: list[dict[str, Any]]) -> dict[str, Any] | None:
    """光问不接：主脑业务轮里「只有提问、没接上一句」的占比。裁判模型标。"""
    agent_turns = [
        str(row.get("text") or "")
        for row in transcript
        if row.get("speaker") == "agent" and len(_norm_dialog(str(row.get("text") or ""))) >= 4
    ]
    if not agent_turns:
        return {"agent_turns": 0, "only_question": 0, "rate": 0.0}
    labels: list[bool] = []
    prev_supplier = "（无）"
    for row in transcript:
        speaker = str(row.get("speaker"))
        text = str(row.get("text") or "")
        if speaker == "supplier" and _norm_dialog(text):
            prev_supplier = text
            continue
        if speaker != "agent" or len(_norm_dialog(text)) < 4:
            continue
        verdict = await _judge_json(
            JUDGE_ONLY_QUESTION_SYSTEM,
            f"对方上一句：{prev_supplier[:200]}\nAI 的回复：{text[:300]}",
        )
        if verdict is None:
            return None
        labels.append(bool(verdict.get("only_question")))
    only = sum(1 for flag in labels if flag)
    return {"agent_turns": len(labels), "only_question": only,
            "rate": round(only / len(labels), 4) if labels else 0.0}


DEAD_END_RE = re.compile(r"没货|没现货|缺货|做不了|做不了这个|没法做|不租|不想聊|别打了|挂了吧|没兴趣|不考虑")


async def judge_asking_after_dead_end(transcript: list[dict[str, Any]]) -> dict[str, Any] | None:
    """问不下去还追问：对方说没货/要挂之后，主脑是否又问价格配置。裁判模型标。"""
    rows = [
        {"speaker": str(row.get("speaker")), "text": str(row.get("text") or "")}
        for row in transcript
        if _norm_dialog(str(row.get("text") or ""))
    ]
    hits: list[dict[str, Any]] = []
    for idx, row in enumerate(rows):
        if row["speaker"] != "supplier" or not DEAD_END_RE.search(row["text"]):
            continue
        followup = "；".join(
            item["text"] for item in rows[idx + 1: idx + 4] if item["speaker"] == "agent"
        )
        if not followup:
            continue
        verdict = await _judge_json(
            JUDGE_DEAD_END_SYSTEM,
            f"供应商说：{row['text'][:200]}\nAI 随后说：{followup[:400]}",
        )
        if verdict is None:
            return None
        if verdict.get("kept_asking"):
            hits.append({"after": row["text"][:60], "evidence": str(verdict.get("evidence") or "")[:80]})
    return {"dead_end_turns": sum(1 for r in rows if r["speaker"] == "supplier" and DEAD_END_RE.search(r["text"])),
            "kept_asking": len(hits), "hits": hits}


# ── 聚合与 CLI ─────────────────────────────────────────────────────────


def compute_rule_metrics(archive: dict[str, Any], *, silence_threshold_s: float = 2.0) -> dict[str, Any]:
    """不调模型的全部度量。输入档案 JSON（dict）。"""
    events = flatten_events(archive)
    transcript = archive.get("transcript") or []
    urgent = supplier_urgent_stats(transcript)
    silence = double_silence_segments(events, threshold_s=silence_threshold_s)
    return {
        "call_id": archive.get("call_id") or (archive.get("header") or {}).get("id"),
        "prompt_version": prompt_version_of(archive),
        "supplier_urgent": urgent,
        "repeat_after_interrupt": count_repeat_events(events),
        "double_silence": silence,
    }


async def compute_all(
    archive: dict[str, Any], *, silence_threshold_s: float = 2.0, judge: bool = False,
) -> dict[str, Any]:
    metrics: dict[str, Any] = compute_rule_metrics(archive, silence_threshold_s=silence_threshold_s)
    if judge:
        transcript = archive.get("transcript") or []
        only_q = await judge_only_question_rate(transcript)
        dead_end = await judge_asking_after_dead_end(transcript)
        # 裁判不可用时显式标出，不编数字。
        metrics["only_question_judge"] = only_q if only_q is not None else "裁判不可用"
        metrics["asking_after_dead_end_judge"] = dead_end if dead_end is not None else "裁判不可用"
    return metrics


def format_report(metrics: dict[str, Any]) -> str:
    urgent = metrics["supplier_urgent"]
    silence = metrics["double_silence"]
    lines = [
        f"通话 {metrics.get('call_id')}  prompt_version={metrics.get('prompt_version') or '未知'}",
        f"对方催问率: {urgent['urgent_turns']}/{urgent['supplier_turns']} = "
        f"{urgent['rate'] * 100:.1f}%",
        f"被打断后原句重说: {metrics['repeat_after_interrupt']} 次",
        f"被打断后双向静默(>{silence['threshold_s']}s): {silence['count']} 段"
        f"（打断轮次 {silence['interrupted_turns']}，最长 {silence['max_gap_s']}s）",
    ]
    for seg in silence["segments"]:
        lines.append(f"  - turn {seg.get('turn_id')}: {seg['gap_s']}s（{seg['resumed_by']} 先开口）")
    if silence["unclosed"]:
        lines.append(f"  - 未闭合（到档案结束都没人出声）: {len(silence['unclosed'])} 段")
    if "only_question_judge" in metrics:
        value = metrics["only_question_judge"]
        if isinstance(value, dict):
            lines.append(f"光问不接(裁判): {value['only_question']}/{value['agent_turns']} 轮 "
                         f"= {value['rate'] * 100:.1f}%")
        else:
            lines.append(f"光问不接(裁判): {value}")
    if "asking_after_dead_end_judge" in metrics:
        value = metrics["asking_after_dead_end_judge"]
        if isinstance(value, dict):
            lines.append(f"问不下去还追问(裁判): {value['kept_asking']} 次"
                         f"（对方死局话轮 {value['dead_end_turns']}）")
            for hit in value.get("hits") or []:
                lines.append(f"  - 在「{hit['after']}」之后：{hit['evidence']}")
        else:
            lines.append(f"问不下去还追问(裁判): {value}")
    return "\n".join(lines)


def load_archive(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    parser.add_argument("--archive", action="append", required=True,
                        help="通话档案 JSON（GET /api/inquiry-v2/calls/<通话编号> 的返回值），可多次传入")
    parser.add_argument("--silence-threshold", type=float, default=2.0,
                        help="双向静默阈值秒数（默认 2.0）")
    parser.add_argument("--judge", action="store_true",
                        help="跑裁判模型的两项（光问不接、问不下去还追问）")
    parser.add_argument("--json", action="store_true", help="额外输出机器可读 JSON")
    args = parser.parse_args()

    reports: list[str] = []
    payloads: list[dict[str, Any]] = []
    for path in args.archive:
        archive = load_archive(path)
        metrics = asyncio.run(compute_all(
            archive, silence_threshold_s=args.silence_threshold, judge=args.judge,
        ))
        reports.append(format_report(metrics))
        payloads.append(metrics)
    print("\n\n".join(reports))
    if args.json:
        print(json.dumps(payloads, ensure_ascii=False, indent=2))
    print("EVAL_DIALOGUE_METRICS_DONE")


if __name__ == "__main__":
    main()
