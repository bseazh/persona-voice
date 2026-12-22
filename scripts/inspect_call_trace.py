#!/usr/bin/env python3
"""全链路白盒回放：一通电话，一轮一卡，「喂了什么 → 吐了什么 → 为什么这么说」。

数据来源（按优先级）：
1. PG consult_events（DSN 取 --dsn 或 CONSULTATION_DATABASE_URL），按通话编号拉全部事件；
2. --events-file <json>：一份 [{seq,kind,turn_id,payload}] 数组（离线复盘 / 测试用）。

每张卡的内容来自两类快照事件（services/agent/consultation_voice.py 每轮写）：
- voice.turn_context_snapshot：进 LLM 前——对方原话、回合策略、回合模式、本轮注入的
  【通话情况】【本轮准则】全文、其他 system 消息、发给主脑的消息条数与最近 4 条轮廓、
  生成前账本认为还缺什么；
- voice.turn_output_snapshot：出 LLM 后——主脑原话、清洗后送 TTS 的文本、后处理命中、
  隐藏判读、是否给下一轮留了复读反例。
再把 turn_played_summary（实际播出）、turn_latency、goal_manager_updated（账本滞后多久才更新）
按 turn_seq / turn_id 贴到同一张卡上。拼装规则只有一份：services/conversation/archive.py。

用法：
    python scripts/inspect_call_trace.py <session_id>                   # PG（读环境变量 DSN）
    python scripts/inspect_call_trace.py <session_id> --dsn postgresql://...
    python scripts/inspect_call_trace.py <session_id> --events-file dump.json
    python scripts/inspect_call_trace.py <session_id> --static-head     # 连静态头全文一起打印
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.conversation.archive import build_turn_trace, render_turn_trace, trace_events  # noqa: E402

EVENT_KINDS = (
    "'voice.turn_context_snapshot'", "'voice.turn_output_snapshot'",
    "'voice.turn_policy_decision'", "'voice.turn_played_summary'", "'voice.turn_latency'",
    "'voice.goal_manager_updated'", "'voice.v2_extract_latency'",
)


def events_from_pg(session_id: str, dsn: str) -> list[dict]:
    import psycopg2

    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT seq, kind, turn_id, payload FROM consult_events "
                f"WHERE session_id=%s AND kind IN ({', '.join(EVENT_KINDS)}) ORDER BY seq",
                (session_id,),
            )
            return [
                {"seq": seq, "kind": kind, "turn_id": turn_id,
                 "payload": payload if isinstance(payload, dict) else json.loads(payload or "{}")}
                for seq, kind, turn_id, payload in cur.fetchall()
            ]
    finally:
        conn.close()


def events_from_file(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("events", data) if isinstance(data, dict) else data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="一通电话的白盒逐轮账单")
    parser.add_argument("session_id", help="通话编号（consult_sessions.id）")
    parser.add_argument("--dsn", help="PG DSN；缺省读 CONSULTATION_DATABASE_URL")
    parser.add_argument("--events-file", type=Path, help="离线事件数组 JSON（跳过 PG）")
    parser.add_argument("--static-head", action="store_true", help="打印首轮记录的静态头全文")
    parser.add_argument("--json", action="store_true", help="输出卡片 JSON 而不是文本")
    args = parser.parse_args(argv)

    if args.events_file:
        events = events_from_file(args.events_file)
    else:
        dsn = args.dsn or os.getenv("CONSULTATION_DATABASE_URL")
        if not dsn:
            sys.stderr.write("需要 --dsn / CONSULTATION_DATABASE_URL，或 --events-file\n")
            return 2
        try:
            events = events_from_pg(args.session_id, dsn)
        except ImportError:
            sys.stderr.write("psycopg2 不可用，请用 --events-file\n")
            return 2

    picked = trace_events(events)
    if not any(e["kind"] == "voice.turn_context_snapshot" for e in picked):
        sys.stderr.write(
            f"通话 {args.session_id} 没有 turn_context_snapshot 事件"
            "（发生在白盒监控上线前，或该通没走到主脑）。\n"
        )
    cards = build_turn_trace(picked)
    if args.json:
        print(json.dumps(cards, ensure_ascii=False, indent=2))
    else:
        print(f"通话 {args.session_id} · 事件 {len(picked)} 条 · 回合 {len(cards)} 个")
        print(render_turn_trace(cards, static_head=args.static_head))
    return 0 if cards else 1


if __name__ == "__main__":
    raise SystemExit(main())
