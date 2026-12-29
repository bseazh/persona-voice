import { NextRequest, NextResponse } from "next/server";

import { authenticate, db, initDB, UserError } from "@/lib/consultation";
import { resolveEventPayload } from "@/lib/inquiry-v2/call-archive";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const UUID_RE = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

/**
 * GET /api/inquiry-v2/phone/status?session_id=<uuid>
 * Returns live call state, transcript messages, latest V2 GoalState, and final CallResult.
 */
export async function GET(req: NextRequest) {
  try {
    await initDB();
    await authenticate(req);

    const sessionId = req.nextUrl.searchParams.get("session_id") || "";
    if (!UUID_RE.test(sessionId)) {
      throw new UserError("无效的 session_id", 400);
    }

    const row = (
      await db.query(
        "SELECT id, title, status, voice_state, phone_number, phone_state, reason, created_at, ended_at FROM consult_sessions WHERE id=$1 AND mode='phone'",
        [sessionId],
      )
    ).rows[0];
    if (!row) {
      throw new UserError("未找到该通话记录", 404);
    }

    const msgRows = (
      await db.query(
        "SELECT id, role, text, interrupted, created_at FROM consult_messages WHERE session_id=$1 ORDER BY created_at ASC",
        [sessionId],
      )
    ).rows;

    const goalEv = (
      await db.query(
        "SELECT payload FROM consult_events WHERE session_id=$1 AND kind='voice.goal_manager_updated' ORDER BY seq DESC LIMIT 1",
        [sessionId],
      )
    ).rows[0];

    const resultEv = (
      await db.query(
        "SELECT payload FROM consult_events WHERE session_id=$1 AND kind='voice.v2_call_result' ORDER BY seq DESC LIMIT 1",
        [sessionId],
      )
    ).rows[0];

    const transcript = msgRows.map((m, idx) => ({
      turn_id: idx + 1,
      speaker: m.role === "user" ? "supplier" : "agent",
      text: m.text,
      interrupted: Boolean(m.interrupted),
    }));

    const messages = transcript.map((t, idx) => ({
      id: msgRows[idx]?.id != null ? String(msgRows[idx].id) : String(t.turn_id),
      role: t.speaker === "supplier" ? "user" : "assistant",
      text: t.text,
      interrupted: t.interrupted,
    }));

    const events: Array<{ kind: string; payload: Record<string, unknown> }> = [];
    if (goalEv?.payload && typeof goalEv.payload === "object") {
      events.push({
        kind: "goal_manager_updated",
        payload: goalEv.payload as Record<string, unknown>,
      });
    }
    if (resultEv?.payload && typeof resultEv.payload === "object") {
      events.push({
        kind: "v2_call_result",
        payload: resultEv.payload as Record<string, unknown>,
      });
    }

    const callResultPayload = resultEv?.payload
      ? await resolveEventPayload<{ call_result?: Record<string, unknown> }>(resultEv.payload)
      : null;
    const callResult = callResultPayload?.call_result
      ? { ...callResultPayload.call_result, transcript }
      : null;

    return NextResponse.json(
      {
        ok: true,
        session_id: row.id,
        status: row.status,
        voice_state: row.voice_state,
        phone_state: row.phone_state,
        phone_number: row.phone_number,
        reason: row.reason,
        transcript,
        messages,
        events,
        goal_state: goalEv?.payload ?? null,
        call_result: callResult,
      },
      { headers: { "Cache-Control": "no-store" } },
    );
  } catch (err) {
    if (err instanceof UserError) {
      return NextResponse.json({ ok: false, error: err.message }, { status: err.status });
    }
    return NextResponse.json(
      { ok: false, error: "phone_status_failed", detail: String(err) },
      { status: 503 },
    );
  }
}
