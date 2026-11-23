import { NextRequest, NextResponse } from "next/server";
import { createHash, randomUUID, timingSafeEqual } from "node:crypto";
import {
  db,
  initDB,
  template,
  routeSpeechSettings,
  generateReport,
  speechReady,
  voiceRoute,
} from "@/lib/consultation";
import { phoneRequest } from "@/lib/phone";
import { procurementId, procurementInstructions, procurementOutlineInstructions } from "@/lib/procurement";
import { inquiryId, inquiryInstructions } from "@/lib/inquiry";
export const runtime = "nodejs";
export const dynamic = "force-dynamic";
let initialized: Promise<void> | undefined;
const digest = (s: string) => createHash("sha256").update(s).digest();
async function phoneRemaining(id: string) {
  // Follow the configured call cap (Asterisk/console raise to 600s); the
  // agent applies its own -40s wrapup margin on top of this deadline.
  const maxS = Number(process.env.MAX_CALL_DURATION_SECONDS || 600);
  const r = await db.query(`SELECT GREATEST(0,$1-EXTRACT(EPOCH FROM (now()-COALESCE(
    (SELECT to_timestamp((payload->>'at')::double precision) FROM consult_events
     WHERE session_id=s.id AND kind='phone.state' AND payload->>'state'='connected'
     ORDER BY seq LIMIT 1),s.created_at)))) AS remaining
    FROM consult_sessions s WHERE s.id=$2`,[maxS, id]);
  return Number(r.rows[0]?.remaining || 0);
}
export async function POST(req: NextRequest) {
  const secret = process.env.CONSULTATION_AGENT_SECRET || "";
  if (
    secret.length < 32 ||
    !timingSafeEqual(
      digest(req.headers.get("authorization") || ""),
      digest("Bearer " + secret),
    )
  )
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  try {
    try {
      await (initialized ??= initDB());
    } catch (e) {
      initialized = undefined;
      throw e;
    }
    const b = await req.json();
    if (
      typeof b.room !== "string" ||
      !/^(consult-[0-9a-f-]{36}|sim-ai-[\w-]{1,120})$/.test(b.room)
    )
      throw Error("room");
    if (b.action === "open") {
      if (b.room.startsWith("sim-ai-")) {
        if (b.consultation_id) {
          if (!/^[0-9a-f-]{36}$/.test(b.consultation_id))
            throw Error("call_id");
          const linked = await db.query(
            "UPDATE consult_sessions SET room_name=$1 WHERE id=$2 AND mode='phone' AND status='active' AND (room_name IS NULL OR room_name=$1) RETURNING id",
            [b.room, b.consultation_id],
          );
          if (!linked.rowCount) throw Error("call_unavailable");
        } else
          await db.query(
            "INSERT INTO consult_sessions(id,title,template,mode,room_name,voice_state) VALUES($1,$2,$3,'phone',$4,'connecting') ON CONFLICT(room_name) WHERE room_name IS NOT NULL DO NOTHING",
            [randomUUID(), "电话自由对话", JSON.stringify(template), b.room],
          );
      }
      const found = await db.query(
        "UPDATE consult_sessions SET voice_state='active' WHERE room_name=$1 AND status='active' AND mode IN ('voice','phone') RETURNING id,title,mode,voice_route,template",
        [b.room],
      );
      if (!found.rowCount)
        return NextResponse.json(
          { error: "Session unavailable" },
          { status: 409 },
        );
      const speech = await routeSpeechSettings(voiceRoute(found.rows[0].voice_route), true);
      if (
        (found.rows[0].voice_route !== "baidu-realtime" && !speech.key) ||
        !speechReady(speech, voiceRoute(found.rows[0].voice_route))
      )
        return NextResponse.json(
          { error: "Speech not ready" },
          { status: 409 },
        );
      return NextResponse.json(
        {
          ...found.rows[0],
          phone_remaining_seconds: found.rows[0].mode === 'phone' ? await phoneRemaining(found.rows[0].id) : null,
          business_instructions: found.rows[0].template?.id === procurementId
            ? procurementInstructions(found.rows[0].template.project) +
              (found.rows[0].template?.outline
                ? "\n\n" + procurementOutlineInstructions(found.rows[0].template.outline)
                : "") +
              (found.rows[0].template?.brief
                ? "\n\n今日通话要点（本次通话围绕这些要点提问与沟通）：\n" + found.rows[0].template.brief
                : "")
            : found.rows[0].template?.id === inquiryId
            ? inquiryInstructions(found.rows[0].template.task) +
              (found.rows[0].template?.outline
                ? "\n\n" + procurementOutlineInstructions(found.rows[0].template.outline)
                : "")
            : null,
          question_outline: found.rows[0].template?.outline ?? null,
          speech: { key: speech.key, stt_key: speech.stt_key, workspace: speech.workspace, voice: speech.voice },
        },
        { headers: { "Cache-Control": "no-store" } },
      );
    }
    const found = await db.query(
      "SELECT id,status,voice_state,mode FROM consult_sessions WHERE room_name=$1",
      [b.room],
    );
    if (!found.rowCount)
      return NextResponse.json({ error: "Not found" }, { status: 404 });
    const s = found.rows[0];
    if (b.action === "release") {
      if (s.mode !== "phone") return NextResponse.json({ phone: false, requested: false });
      await phoneRequest("hangup", { request_id: s.id });
      const call = await phoneRequest("call?id=" + s.id);
      return NextResponse.json({ phone: true, requested: true,
        channel_closed: ["ended", "failed"].includes(call.state),
        handset_confirmed: false });
    }
    if (b.action === "heartbeat")
      return NextResponse.json({
        ending: s.voice_state === "ending",
        closed: s.status === "closed",
        phone_remaining_seconds: s.mode === 'phone' ? await phoneRemaining(s.id) : null,
      });
    if (!/^[0-9a-f-]{36}$/.test(b.event_id)) throw Error("event_id");
    const client = await db.connect();
    try {
      await client.query("BEGIN");
      const payload =
        b.payload && typeof b.payload === "object" ? b.payload : {};
      if (JSON.stringify(payload).length > 20000) throw Error("payload");
      const accepted = await client.query(
        "INSERT INTO consult_events(session_id,kind,payload,event_id) VALUES($1,$2,$3,$4) ON CONFLICT(event_id) WHERE event_id IS NOT NULL DO NOTHING RETURNING seq",
        [
          s.id,
          "voice." + String(b.action).slice(0, 60),
          JSON.stringify(payload),
          b.event_id,
        ],
      );
      if (accepted.rowCount) {
        if (b.action === "message") {
          if (
            !["user", "assistant"].includes(payload.role) ||
            typeof payload.text !== "string" ||
            payload.text.length > 8000
          )
            throw Error("message");
          const hash = createHash("sha256")
            .update(b.room + ":" + String(payload.id))
            .digest("hex")
            .slice(0, 32);
          const id = [
            hash.slice(0, 8),
            hash.slice(8, 12),
            hash.slice(12, 16),
            hash.slice(16, 20),
            hash.slice(20),
          ].join("-");
          await client.query(
            "INSERT INTO consult_messages(id,session_id,role,text,interrupted) VALUES($1,$2,$3,$4,$5) ON CONFLICT(id) DO UPDATE SET text=$4,interrupted=$5",
            [id, s.id, payload.role, payload.text, !!payload.interrupted],
          );
        }
        if (b.action === "ending")
          await client.query(
            "UPDATE consult_sessions SET voice_state='ending' WHERE id=$1 AND status='active'",
            [s.id],
          );
        if (b.action === "closed")
          await client.query(
            "UPDATE consult_sessions SET status='closed',voice_state='ended',ended_at=COALESCE(ended_at,now()),reason=COALESCE(reason,$2) WHERE id=$1",
            [
              s.id,
              String(payload.reason || "voice_disconnected").slice(0, 120),
            ],
          );
      }
      await client.query("COMMIT");
    } catch (e) {
      await client.query("ROLLBACK");
      throw e;
    } finally {
      client.release();
    }
    if (b.action === "closed") await generateReport(s.id).catch(() => {});
    return NextResponse.json({ ok: true, id: s.id });
  } catch {
    return NextResponse.json(
      { error: "Voice event unavailable" },
      { status: 503 },
    );
  }
}
