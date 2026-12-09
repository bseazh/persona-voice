import { NextRequest, NextResponse } from "next/server";

import { authenticate, db, DURATION_SQL, initDB, UserError } from "@/lib/consultation";
import { buildCallArchive, resolveEventPayload, type ArchiveEvent } from "@/lib/inquiry-v2/call-archive";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const UUID_RE = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

/**
 * GET /api/inquiry-v2/calls/[callId] — 一个通话编号查全六类记录（FR-009）：
 * 头信息、配置快照、逐轮记录、逐字稿、录音位置、结果。
 *
 * 事件 payload 与超长逐字稿可能已落文件（`services/conversation/archive.py`），
 * 这里按引用读回原文再拼装，调用方拿到的是一份完整档案。
 */
export async function GET(
  req: NextRequest,
  context: { params: Promise<{ callId: string }> },
) {
  try {
    await initDB();
    await authenticate(req);

    const { callId } = await context.params;
    const id = decodeURIComponent(callId || "").trim();
    if (!UUID_RE.test(id)) throw new UserError("无效的通话编号", 400);

    const row = (
      await db.query(`SELECT s.*, ${DURATION_SQL} FROM consult_sessions s WHERE s.id=$1`, [id])
    ).rows[0];
    if (!row) throw new UserError("未找到该通话记录", 404);

    const messages = (
      await db.query(
        "SELECT id,role,text,interrupted,created_at FROM consult_messages WHERE session_id=$1 ORDER BY created_at,id",
        [id],
      )
    ).rows;

    const rawEvents = (
      await db.query(
        "SELECT seq,kind,payload,turn_id,created_at FROM consult_events WHERE session_id=$1 ORDER BY seq",
        [id],
      )
    ).rows;

    const events: ArchiveEvent[] = [];
    for (const rowEvent of rawEvents) {
      events.push({ ...rowEvent, payload: await resolveEventPayload(rowEvent.payload) });
    }

    const latest = (kind: string): Record<string, unknown> | null => {
      for (let i = events.length - 1; i >= 0; i -= 1) {
        if (events[i].kind === kind) return (events[i].payload as Record<string, unknown>) ?? null;
      }
      return null;
    };

    const archive = buildCallArchive({
      session: row,
      messages,
      events,
      config: latest("voice.benchmark_config"),
      archive: latest("voice.call_archive"),
      result: latest("voice.v2_call_result"),
    });

    return NextResponse.json(archive, { headers: { "Cache-Control": "no-store" } });
  } catch (err) {
    if (err instanceof UserError) {
      return NextResponse.json({ ok: false, error: err.message }, { status: err.status });
    }
    return NextResponse.json(
      { ok: false, error: "call_archive_failed", detail: String(err) },
      { status: 503 },
    );
  }
}
