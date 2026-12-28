import { NextRequest, NextResponse } from "next/server";

import { authenticate, db, event, initDB, UserError } from "@/lib/consultation";
import { phoneRequest } from "@/lib/phone";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const UUID_RE = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

/**
 * POST /api/inquiry-v2/phone/hangup
 * Immediately terminates an active V2 real phone call via services/phone-console.
 */
export async function POST(req: NextRequest) {
  try {
    await initDB();
    await authenticate(req);

    const body = (await req.json().catch(() => ({}))) as { session_id?: string };
    const sessionId = String(body.session_id || "");
    if (!UUID_RE.test(sessionId)) {
      throw new UserError("无效的 session_id", 400);
    }

    await db.query(
      "UPDATE consult_sessions SET voice_state='ending', reason='operator_hangup' WHERE id=$1 AND mode='phone' AND status='active'",
      [sessionId],
    );
    await event(sessionId, "operator_hangup", { engine: "v2", reason: "operator_hangup" });
    const result = await phoneRequest("hangup", { request_id: sessionId });
    await event(sessionId, "phone.hangup_requested", { engine: "v2" });

    return NextResponse.json({ ok: true, session_id: sessionId, result });
  } catch (err) {
    if (err instanceof UserError) {
      return NextResponse.json({ ok: false, error: err.message }, { status: err.status });
    }
    return NextResponse.json(
      { ok: false, error: "phone_hangup_failed", detail: String(err) },
      { status: 503 },
    );
  }
}
