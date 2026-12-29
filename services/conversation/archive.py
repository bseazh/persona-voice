"""通话归档：超大内容落文件、挂断时写一条归档事件（FR-008 / FR-009）。

约定（与 `web/lib/inquiry-v2/call-archive.ts` 一一对应）：

- 单条事件 payload 超过 ``SPILL_LIMIT`` 字节时，整份 payload 写进
  ``data/event-spill/<event_id>.json``，事件里只留 ``{"spilled": true, "ref": ...}``。
  表里只存引用，事件不再被整条拒收。
- 单条逐字稿文本超过 ``TEXT_LIMIT`` 字时，正文写进 ``<event_id>-text.txt``，
  事件里留 ``text_ref``。
- 挂断时 ``finalize`` 写一条 ``call_archive`` 事件，带录音位置；录音文件名约定为
  ``<通话编号>.wav``，由 Asterisk 拨号计划（`scripts/render-asterisk-allowlist.py`）写盘。
- 所有引用都只用文件名，不含路径；读取方固定在一个目录里解析，避免任意路径读取。
"""
from __future__ import annotations

import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any, Iterable

# 与 consult-agent 的 20KB 上限留出余量：留够 JSON 包装与并发字段。
SPILL_LIMIT = 18_000
# 与 consult-agent 的单条逐字稿上限一致。
TEXT_LIMIT = 8_000
NOT_IMPLEMENTED = "尚未实现"

ROOT = Path(__file__).resolve().parents[2]


def spill_dir() -> Path:
    """溢出内容目录；与 TS 侧同名环境变量，默认都在项目的 data/ 下。"""
    configured = os.getenv("INQUIRY_EVENT_SPILL_DIR")
    return Path(configured) if configured else ROOT / "data" / "event-spill"


def monitor_dir() -> Path:
    """Asterisk 录音目录；本机没有这个目录也不影响生成归档事件。"""
    return Path(os.getenv("ASTERISK_MONITOR_DIR", "/var/spool/asterisk/monitor"))


def recording_name(consultation_id: str | None) -> str | None:
    """录音文件名：`<通话编号>.wav`。没有通话编号时为空（自由对话不归档录音）。"""
    if not consultation_id:
        return None
    return f"{consultation_id}.wav"


def recording_of(consultation_id: str | None) -> dict[str, str] | None:
    name = recording_name(consultation_id)
    if name is None:
        return None
    return {"file": name, "path": str(monitor_dir() / name)}


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".pending")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def oversized(payload: Any) -> bool:
    """按字符数判断，与 consult-agent 的 `JSON.stringify(payload).length` 同口径。"""
    return len(json.dumps(payload, ensure_ascii=False)) > SPILL_LIMIT


def spill_payload(event_id: str, payload: Any) -> dict[str, Any]:
    """把整份 payload 写进文件，返回事件里要留的引用。"""
    path = spill_dir() / f"{event_id}.json"
    text = json.dumps(payload, ensure_ascii=False)
    _write_atomic(path, text)
    return {"spilled": True, "ref": path.name, "bytes": len(text.encode("utf-8"))}


def spill_text(event_id: str, text: str) -> str:
    """把超长正文写进文件，返回正文引用文件名。"""
    path = spill_dir() / f"{event_id}-text.txt"
    _write_atomic(path, text)
    return path.name


def finalize(
    journal: Any,
    *,
    reason: str,
    duration_seconds: float | None = None,
    tts_chars_total: int | None = None,
    tts_cost_cny_est: float | None = None,
    supplier_phone: str | None = None,
    supplier_facts: dict[str, Any] | None = None,
    supplier_summary: str = "",
    supplier_disposition: str = "",
    memory_db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """挂断时写一条归档事件（带录音位置）并按需落盘供应商跨通记忆。journal 为空时什么都不做。"""
    if journal is None:
        return None
    # 挂断可能经多条路径触发（正常结束 / 对端断开 / 进程退出）：归档只写一次。
    if getattr(journal, "archived", False):
        return None
    journal.archived = True
    consultation_id = getattr(journal, "consultation_id", None)
    payload: dict[str, Any] = {
        "consultation_id": consultation_id,
        "reason": reason,
        "recording": recording_of(consultation_id),
        "at": time.time(),
    }
    if duration_seconds is not None:
        payload["duration_seconds"] = round(max(0.0, duration_seconds), 1)
    if tts_chars_total is not None:
        payload["tts_chars_total"] = tts_chars_total
    if tts_cost_cny_est is not None:
        payload["tts_cost_cny_est"] = tts_cost_cny_est
    journal.emit("call_archive", payload)
    phone = (supplier_phone or "").strip()
    if phone:
        try:
            from services.conversation import supplier_memory

            supplier_memory.record(
                phone,
                call_id=str(consultation_id or reason),
                facts=supplier_facts,
                summary=supplier_summary,
                disposition=supplier_disposition,
                db_path=memory_db_path,
            )
        except Exception:
            pass
    return payload


# ── 全链路白盒回放：按轮把「喂了什么 → 吐了什么 → 为什么」拼成一张卡 ─────────────
# 事件 kind 带 voice. 前缀（入库时 route.ts 统一加）。拼装规则（Python CLI 与
# web/lib/inquiry-v2/call-archive.ts 的 buildTurnTrace 必须一致，两边各有一份同夹具测试）：
#   1. turn_context_snapshot 开一张卡（kind=llm；policy_action 是 canned / skip 时——文字侧
#      没调主脑的轮——kind 就用它们），turn_seq 为主键；
#   2. turn_output_snapshot 填同一 turn_seq 的 output，其 turn_id 是回合函数结束后
#      读到的 core.turn_id（已含本轮对方发言），拿它去对账本事件；
#   3. turn_policy_decision 里 action 为 canned / skip 的轮没有快照，单开一张卡；
#   4. turn_played_summary / turn_latency 按 seq 顺序贴到最近一张「有 output 或 canned」
#      且还没贴过的卡上（真机一轮只跑一个主脑调用，顺序可靠）；
#   5. goal_manager_updated / v2_extract_latency 按 payload.turn_id == card.turn_id 贴。
#      （隐藏判读 turn_read 已并进 output 快照的 read_note，不单独贴。）
#   6. output 快照里的 goal_after（文字侧：记账在回合内完成，账本结果直接落在同一张卡）
#      原样放进 card.goal_after；final=False 的 output 是被复读守卫丢弃的那次调用。
_TRACE_KINDS = frozenset({
    "voice.turn_context_snapshot", "voice.turn_output_snapshot",
    "voice.turn_policy_decision", "voice.turn_played_summary", "voice.turn_latency",
    "voice.goal_manager_updated", "voice.v2_extract_latency",
})
_SPILL_REF_RE = re.compile(r"^[0-9a-f-]{36}\.json$")


def resolve_payload(payload: Any) -> Any:
    """事件 payload 若是落盘引用（{spilled, ref}），读回原文；否则原样返回。"""
    if isinstance(payload, dict) and payload.get("spilled"):
        ref = payload.get("ref")
        if isinstance(ref, str) and _SPILL_REF_RE.fullmatch(ref):
            try:
                return json.loads((spill_dir() / ref).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return payload
    return payload


def trace_events(events: Iterable[dict]) -> list[dict]:
    """从一通电话的全部事件里挑出回放要用的，按 seq 排好、payload 读回。"""
    picked = []
    for event in events:
        kind = event.get("kind") or ""
        if kind in _TRACE_KINDS:
            picked.append({
                "seq": event.get("seq"),
                "kind": kind,
                "turn_id": event.get("turn_id"),
                "payload": resolve_payload(event.get("payload")) or {},
            })
    picked.sort(key=lambda e: (e["seq"] is None, e["seq"] or 0))
    return picked


def _finite_non_negative(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return float(value)


def _extract_asr_latency_ms(payload: Any) -> float | None:
    """从延迟事件中提取 asr_latency_ms（与 TS call-archive.ts 同口径）。"""
    if not isinstance(payload, dict):
        return None
    direct_ms = _finite_non_negative(payload.get("asr_latency_ms"))
    if direct_ms is None:
        direct_ms = _finite_non_negative(payload.get("asr_ms"))
    if direct_ms is not None:
        return round(direct_ms, 1)

    metrics = payload.get("metrics")
    if isinstance(metrics, dict):
        metric_ms = _finite_non_negative(metrics.get("asr_latency_ms"))
        if metric_ms is None:
            metric_ms = _finite_non_negative(metrics.get("asr_ms"))
        if metric_ms is not None:
            return round(metric_ms, 1)
        metric_delay_s = _finite_non_negative(metrics.get("transcription_delay"))
        if metric_delay_s is not None:
            return round(metric_delay_s * 1000.0, 1)

    delay_s = _finite_non_negative(payload.get("transcription_delay"))
    if delay_s is not None:
        return round(delay_s * 1000.0, 1)
    return None


def _estimate_cost_cny(chars: int, unit_price_per_1k_chars: float = 0.03) -> float:
    if isinstance(chars, bool) or not isinstance(chars, (int, float)):
        return 0.0
    if isinstance(unit_price_per_1k_chars, bool) or not isinstance(
        unit_price_per_1k_chars, (int, float)
    ):
        return 0.0
    if not math.isfinite(chars) or not math.isfinite(unit_price_per_1k_chars):
        return 0.0
    if chars <= 0 or unit_price_per_1k_chars <= 0:
        return 0.0
    return round((chars / 1000.0) * unit_price_per_1k_chars, 6)


def summarize_call_telemetry(
    events: Iterable[dict],
    *,
    unit_price_per_1k_chars: float = 0.03,
) -> dict[str, Any]:
    """汇总整通遥测：tts_chars_total、tts_cost_cny_est 与每轮 asr_latency_ms。

    字段名与 `web/lib/inquiry-v2/call-archive.ts` 对齐。
    """
    event_list = list(events)
    tts_chars_total = 0
    explicit_chars: int | None = None
    explicit_cost: float | None = None

    for event in event_list:
        kind = event.get("kind") or ""
        payload = resolve_payload(event.get("payload")) or {}
        if not isinstance(payload, dict):
            continue
        if kind == "voice.turn_output_snapshot":
            if payload.get("final") is False:
                continue
            tts_text = payload.get("tts_text")
            if isinstance(tts_text, str):
                tts_chars_total += len(tts_text)
        elif kind == "voice.call_cost":
            raw_chars = _finite_non_negative(payload.get("tts_chars_total"))
            if raw_chars is not None:
                explicit_chars = int(raw_chars)
            raw_cost = _finite_non_negative(payload.get("tts_cost_cny_est"))
            if raw_cost is None and isinstance(payload.get("cost_ledger"), dict):
                raw_cost = _finite_non_negative(payload["cost_ledger"].get("tts_cost_cny_est"))
            if raw_cost is not None:
                explicit_cost = raw_cost

    if explicit_chars is not None:
        tts_chars_total = explicit_chars
    tts_cost_cny_est = (
        explicit_cost
        if explicit_cost is not None
        else _estimate_cost_cny(tts_chars_total, unit_price_per_1k_chars)
    )

    turn_asr_latency_ms: list[dict[str, Any]] = []
    for card in build_turn_trace(event_list):
        if card.get("asr_latency_ms") is not None:
            turn_asr_latency_ms.append({
                "turn_seq": card.get("turn_seq"),
                "turn_id": card.get("turn_id"),
                "asr_latency_ms": card["asr_latency_ms"],
            })

    return {
        "tts_chars_total": tts_chars_total,
        "tts_cost_cny_est": tts_cost_cny_est,
        "turn_asr_latency_ms": turn_asr_latency_ms,
    }


def build_turn_trace(events: Iterable[dict]) -> list[dict]:
    """把事件流拼成「一轮一卡」。返回的卡片按发生顺序排列，字段见模块顶部的拼装规则。"""
    cards: list[dict] = []
    by_seq: dict[int, dict] = {}

    def _latest(pred) -> dict | None:
        for card in reversed(cards):
            if pred(card):
                return card
        return None

    for event in trace_events(events):
        kind, payload = event["kind"], event["payload"]
        if kind == "voice.turn_context_snapshot":
            action = payload.get("policy_action")
            card = {
                "kind": action if action in ("canned", "skip") else "llm",
                "seq": [event["seq"], event["seq"]],
                "turn_seq": payload.get("turn_seq"),
                "turn_id": payload.get("turn_id"),
                "user_message_id": payload.get("user_message_id"),
                "entry": payload.get("entry"),
                "user_text": payload.get("user_text") or "",
                "policy_action": payload.get("policy_action"),
                "policy_reason": payload.get("policy_reason"),
                "turn_mode": payload.get("turn_mode"),
                "turn_mode_reason": payload.get("turn_mode_reason"),
                "state": payload.get("state"),
                "repeat_guard_fired": bool(payload.get("repeat_guard_fired")),
                "context": payload.get("chat_ctx"),
                "goal_before": payload.get("goal_before"),
                "ledger_turn_id": payload.get("ledger_turn_id"),
                "output": None, "played": None, "latency": None, "ledger_after": None,
                "goal_after": None,
            }
            cards.append(card)
            if isinstance(payload.get("turn_seq"), int):
                by_seq[payload["turn_seq"]] = card
        elif kind == "voice.turn_output_snapshot":
            card = by_seq.get(payload.get("turn_seq")) if isinstance(payload.get("turn_seq"), int) else None
            if card is None:
                continue
            card["output"] = payload
            if payload.get("goal_after"):
                card["goal_after"] = payload.get("goal_after")
            card["turn_id"] = payload.get("turn_id", card["turn_id"])
            card["seq"][1] = event["seq"]
        elif kind == "voice.turn_policy_decision":
            if payload.get("action") not in ("canned", "skip"):
                continue
            card = {
                "kind": payload["action"], "seq": [event["seq"], event["seq"]],
                "turn_seq": None, "turn_id": event.get("turn_id"),
                "user_message_id": None, "entry": None,
                "user_text": payload.get("user_text") or "",
                "policy_action": payload.get("action"), "policy_reason": payload.get("reason"),
                "turn_mode": None, "turn_mode_reason": None, "state": None,
                "repeat_guard_fired": False, "context": None, "goal_before": None,
                "ledger_turn_id": None, "output": None, "played": None, "latency": None,
                "ledger_after": None, "goal_after": None,
            }
            cards.append(card)
        elif kind == "voice.turn_played_summary":
            card = _latest(lambda c: c["played"] is None and (c["output"] is not None or c["kind"] == "canned"))
            if card is not None:
                card["played"] = payload
                card["seq"][1] = event["seq"]
        elif kind == "voice.turn_latency":
            card = _latest(lambda c: c["latency"] is None and c["output"] is not None)
            if card is not None:
                card["latency"] = payload
                asr_ms = _extract_asr_latency_ms(payload)
                if asr_ms is not None:
                    card["asr_latency_ms"] = asr_ms
                card["seq"][1] = event["seq"]
        elif kind in ("voice.goal_manager_updated", "voice.v2_extract_latency"):
            turn_id = payload.get("turn_id")
            card = _latest(lambda c: c["turn_id"] == turn_id and c["output"] is not None
                           and (c["ledger_after"] is None or kind not in c["ledger_after"]))
            if card is not None:
                slot = card["ledger_after"] or {}
                card["ledger_after"] = slot
                if "goals" in payload:
                    slot["goals"] = payload.get("goals")
                    slot["done"], slot["total"] = payload.get("done"), payload.get("total")
                    slot["seq"] = event["seq"]
                else:
                    slot.update(extract_latency=payload.get("extract_latency"),
                                turn_to_extract_done=payload.get("turn_to_extract_done"),
                                events_applied=payload.get("events_applied"))
    return cards


def _clip(text: Any, limit: int = 60) -> str:
    text = "" if text is None else str(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _body(text: Any) -> str:
    """去掉【…】标题行，只留正文（标题在卡片行首已经打印）。"""
    text = "" if text is None else str(text)
    return text.split("\n", 1)[1] if "\n" in text else text


def render_turn_trace(
    cards: list[dict],
    *,
    static_head: bool = False,
    telemetry: dict[str, Any] | None = None,
) -> str:
    """把一轮一卡渲染成纯文本（CLI 输出；不依赖终端宽度）。"""
    if not cards:
        return "（没有可回放的回合：这通电话没有 turn_context_snapshot 事件，或发生在白盒监控上线前）"
    out: list[str] = []
    n = 0
    for card in cards:
        if card["kind"] == "skip":
            continue
        n += 1
        ctx, outp, played, latency = card["context"], card["output"], card["played"], card["latency"]
        title = f"━━━━ 第 {n} 轮 · {card['kind']}"
        if card["kind"] == "llm":
            title += f" · turn_seq={card['turn_seq']} · turn_id={card['turn_id']} · entry={card['entry']}"
        out.append(title + " ━━━━")
        out.append(f"对方      ：{_clip(card['user_text'], 120)}")
        if card["policy_action"]:
            out.append(f"回合策略  ：{card['policy_action']} / {card['policy_reason']}")
        if card["kind"] == "canned":
            fixed = (card.get("output") or {}).get("tts_text")
            if played or fixed:
                out.append(f"固定句播出：{_clip((played or {}).get('actual_played_text') or fixed, 120)}"
                           + ("（被打断）" if (played or {}).get("interrupted") else ""))
            out.append("")
            continue
        mode = card["turn_mode"] or "（按上下文推进）"
        out.append(f"回合模式  ：{mode} / {card['turn_mode_reason'] or '—'}"
                   + (f"   状态准则={card['state']}" if card.get("state") else ""))
        if card["repeat_guard_fired"]:
            out.append("复读守卫  ：本轮开头注入了上一轮的反例")
        goal = card.get("goal_before") or {}
        if goal:
            out.append(
                f"账本(前)  ：还缺 {len(goal.get('missing', []))} 项：{'；'.join(_clip(x, 24) for x in goal.get('missing', [])) or '—'}"
                f" ｜ 已记 {len(goal.get('confirmed', []))} 项 ｜ 账本记到第 {card.get('ledger_turn_id')} 句"
            )
        if ctx:
            recent = " / ".join(f"{r['role']} {r['chars']}字" for r in ctx.get("last4", []))
            out.append(f"上下文    ：共 {ctx.get('n_items')} 条（system {ctx.get('n_system')}）"
                       f"｜静态头 {ctx.get('static_head_chars')} 字 #{ctx.get('static_head_sha1')}｜最近：{recent}")
            if static_head and ctx.get("static_head"):
                out.append("  ┌ 静态头（整通不变，只在首轮记录）")
                out.extend("  │ " + line for line in ctx["static_head"].splitlines())
                out.append("  └")
            out.append("  【通话情况】" + (_body(ctx.get("situation")) if ctx.get("situation") else "（无）"))
            out.append("  【本轮准则】" + (_body(ctx.get("guideline")) if ctx.get("guideline") else "（无）"))
            for other in ctx.get("other_system", []):
                out.append(f"  其他 system：{other.get('text')}")
        if not outp:
            out.append("主脑      ：（没有 output 快照：生成被取消或进程中断）")
            out.append("")
            continue
        if outp.get("final") is False:
            out.append("结果      ：这次输出与前面说过的话重复，已被复读守卫丢弃，下面一张卡是重新生成的")
        out.append(f"主脑原话  ：{_clip(outp.get('raw_llm_text'), 200)}")
        if outp.get("read_note"):
            out.append(f"隐藏判读  ：{outp['read_note']}")
        out.append(f"送 TTS    ：{_clip(outp.get('tts_text'), 200)}")
        hits = "、".join(outp.get("robotic_hits") or []) or "无"
        timing = f"主脑 {outp.get('elapsed_ms')}ms" if outp.get("elapsed_ms") is not None else ""
        if outp.get("extract_ms") is not None:
            timing += f" ｜ 记账 {outp['extract_ms']}ms"
        timing = timing.strip(" ｜") or "用时未单列"
        out.append(f"后处理    ：命中 {hits} ｜ {timing}"
                   + (" ｜ 被取消" if outp.get("cancelled") else ""))
        if outp.get("repeat_guard_next"):
            out.append(f"复读守卫→下轮：{_clip(outp['repeat_guard_next'], 80)}")
        if played:
            out.append(f"实际播出  ：{_clip(played.get('actual_played_text'), 200)}"
                       + ("（被打断）" if played.get("interrupted") else "")
                       + (f"  垫音「{played.get('filler_text')}」" if played.get("filler_text") else ""))
        if latency:
            parts = [
                f"{k} {latency[k]}s"
                for k in ("e2e_latency", "llm_node_ttft", "tts_node_ttfb")
                if latency.get(k) is not None
            ]
            if card.get("asr_latency_ms") is not None:
                parts.append(f"asr_latency_ms {card['asr_latency_ms']}ms")
            out.append("时延      ：" + " / ".join(parts))
        after = card.get("goal_after") or {}
        if after:
            out.append(f"账本(后)  ：已记 {len(after.get('confirmed', []))} 项："
                       f"{'；'.join(_clip(x, 24) for x in after.get('confirmed', [])) or '—'}"
                       f" ｜ 还缺 {len(after.get('missing', []))} 项："
                       f"{'；'.join(_clip(x, 24) for x in after.get('missing', [])) or '—'}")
        ledger = card.get("ledger_after") or {}
        if ledger.get("goals"):
            changed = [g for g in ledger["goals"] if g.get("status") == "answered"]
            out.append(f"账本(后)  ：+{ledger.get('extract_latency') or 0:.2f}s 提取，已答 {ledger.get('done')}/{ledger.get('total')}"
                       + ("：" + "；".join(f"{g.get('label')}={g.get('value')}" for g in changed[:4]) if changed else ""))
        out.append("")
    if telemetry:
        out.append(
            f"整通成本  ：tts_chars_total={telemetry.get('tts_chars_total', 0)}"
            f" ｜ tts_cost_cny_est={telemetry.get('tts_cost_cny_est', 0.0)}"
        )
    return "\n".join(out)
