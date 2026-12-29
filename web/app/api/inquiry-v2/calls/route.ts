import { stat } from "node:fs/promises";
import path from "node:path";
import { NextRequest, NextResponse } from "next/server";

import { authenticate, db, DURATION_SQL, initDB, UserError } from "@/lib/consultation";
import { extractCallSummary, resolveEventPayload } from "@/lib/inquiry-v2/call-archive";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const DEFAULT_MONITOR_DIR = "/var/spool/asterisk/monitor";

function monitorDir(): string {
  return process.env.ASTERISK_MONITOR_DIR || DEFAULT_MONITOR_DIR;
}

async function recordingInfo(callId: string): Promise<{ available: boolean; size: number | null; url: string | null }> {
  const filePath = path.join(monitorDir(), `${callId}.wav`);
  try {
    const info = await stat(filePath);
    if (info.isFile() && info.size > 44) {
      return {
        available: true,
        size: info.size,
        url: `/api/inquiry-v2/calls/${encodeURIComponent(callId)}/recording`,
      };
    }
  } catch {
    // Recording may not exist yet or process may lack read permission.
  }
  return { available: false, size: null, url: null };
}

function extractSummary(
  template: unknown,
  resultPayload: unknown,
  opts?: {
    sessionReason?: string | null;
    callResultSeq?: number | string | null;
    qaRetryEvent?: unknown;
    qaRetrySeq?: number | string | null;
  },
) {
  return extractCallSummary(template, resultPayload, opts);
}

/**
 * GET /api/inquiry-v2/calls?limit=50
 * Lists recent real-phone sessions with recording availability, message count,
 * and structured summary fields for the /consult-v2/calls workbench.
 */
export async function GET(req: NextRequest) {
  try {
    await initDB();
    await authenticate(req);

    const rawLimit = Number(req.nextUrl.searchParams.get("limit") || "50");
    const limit = Number.isFinite(rawLimit) ? Math.min(Math.max(Math.trunc(rawLimit), 1), 200) : 50;

    const rows = (
      await db.query(
        `SELECT s.id, s.title, s.mode, s.status, s.voice_state, s.phone_number,
                s.reason, s.created_at, s.ended_at, s.template, ${DURATION_SQL},
                (SELECT count(*)::int FROM consult_messages m WHERE m.session_id = s.id) AS message_count,
                (SELECT e.payload FROM consult_events e
                  WHERE e.session_id = s.id AND e.kind = 'voice.v2_call_result'
                  ORDER BY e.seq DESC LIMIT 1) AS call_result_event,
                (SELECT e.seq FROM consult_events e
                  WHERE e.session_id = s.id AND e.kind = 'voice.v2_call_result'
                  ORDER BY e.seq DESC LIMIT 1) AS call_result_seq,
                (SELECT e.payload FROM consult_events e
                  WHERE e.session_id = s.id AND e.kind = 'voice.qa_retry_completed'
                  ORDER BY e.seq DESC LIMIT 1) AS qa_retry_event,
                (SELECT e.seq FROM consult_events e
                  WHERE e.session_id = s.id AND e.kind = 'voice.qa_retry_completed'
                  ORDER BY e.seq DESC LIMIT 1) AS qa_retry_seq
         FROM consult_sessions s
         WHERE s.mode = 'phone'
         ORDER BY s.created_at DESC
         LIMIT $1`,
        [limit],
      )
    ).rows;

    const calls = await Promise.all(
      rows.map(async (row) => {
        const recording = await recordingInfo(row.id);
        const resolvedResultEvent = await resolveEventPayload(row.call_result_event);
        const resolvedQaRetryEvent = await resolveEventPayload(row.qa_retry_event);
        const summary = extractSummary(row.template, resolvedResultEvent, {
          sessionReason: (row.reason ?? null) as string | null,
          callResultSeq: row.call_result_seq,
          qaRetryEvent: resolvedQaRetryEvent,
          qaRetrySeq: row.qa_retry_seq,
        });
        return {
          id: row.id as string,
          title: String(row.title || ""),
          status: String(row.status || ""),
          voice_state: (row.voice_state ?? null) as string | null,
          phone_number: (row.phone_number ?? null) as string | null,
          reason: (row.reason ?? null) as string | null,
          created_at: row.created_at instanceof Date ? row.created_at.toISOString() : String(row.created_at || ""),
          ended_at:
            row.ended_at == null
              ? null
              : row.ended_at instanceof Date
                ? row.ended_at.toISOString()
                : String(row.ended_at),
          duration_ms:
            row.duration_ms == null || Number.isNaN(Number(row.duration_ms))
              ? null
              : Number(row.duration_ms),
          message_count: Number(row.message_count || 0),
          agent_id: summary.agent_id,
          qa_grade: summary.qa_grade,
          recording,
          summary,
        };
      }),
    );

    return NextResponse.json(
      { ok: true, calls },
      { headers: { "Cache-Control": "no-store" } },
    );
  } catch (err) {
    if (err instanceof UserError) {
      return NextResponse.json({ ok: false, error: err.message }, { status: err.status });
    }
    return NextResponse.json(
      { ok: false, error: "calls_list_failed", detail: String(err) },
      { status: 503 },
    );
  }
}
