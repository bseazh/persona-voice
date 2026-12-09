import { NextRequest, NextResponse } from "next/server";
import { createHash, randomUUID, timingSafeEqual } from "node:crypto";
import {
  db,
  initDB,
  sessionTemplate,
  routeSpeechSettings,
  speechReady,
  voiceRoute,
} from "@/lib/consultation";
import { phoneRequest } from "@/lib/phone";
import { freeChatInstructions, instructions, type CallTemplate } from "@/lib/templates";
import { outlineInstructions } from "@/lib/outline";
import { readMessageText, resolveEventPayload } from "@/lib/inquiry-v2/call-archive";
import { taskResultSave } from "@/lib/inquiry-v2/driver-client";
import { extractCallResultPayload } from "@/lib/inquiry-v2/task-queue";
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
            [randomUUID(), "电话自由对话", JSON.stringify({ id: "free-chat-v1" }), b.room],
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
      if (!speech.key || !speechReady(speech, voiceRoute(found.rows[0].voice_route)))
        return NextResponse.json(
          { error: "Speech not ready" },
          { status: 409 },
        );
      return NextResponse.json(
        {
          ...found.rows[0],
          phone_remaining_seconds: found.rows[0].mode === 'phone' ? await phoneRemaining(found.rows[0].id) : null,
          business_instructions: (() => {
            const tpl = sessionTemplate(found.rows[0].template);
            if (tpl.kind !== "inquiry") return freeChatInstructions();
            return instructions(tpl.task || {}, tpl as CallTemplate) + (tpl.outline ? "\n\n" + outlineInstructions(tpl.outline) : "");
          })(),
          question_outline: sessionTemplate(found.rows[0].template).outline ?? null,
          call_task_spec:
            (found.rows[0].template as { call_task_spec?: unknown } | null)?.call_task_spec ?? null,
          speech: { key: speech.key, stt_key: speech.stt_key, workspace: speech.workspace, voice: speech.voice, speech_rate: speech.speechRate },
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
    let eventPayload: Record<string, unknown> = {};
    try {
      await client.query("BEGIN");
      const payload =
        b.payload && typeof b.payload === "object" ? b.payload : {};
      eventPayload = payload;
      // FR-009：超过 20KB 的 payload 由 Agent 落文件，只回传引用；不再整条拒收。
      const spilled =
        payload.spilled === true &&
        typeof payload.ref === "string" &&
        /^[0-9a-f-]{36}\.json$/.test(payload.ref);
      if (!spilled && JSON.stringify(payload).length > 20000) throw Error("payload");
      // FR-008：事件顶层带轮次编号，索引列同步写入。
      const turnId = Number.isInteger(b.turn_id) ? b.turn_id : null;
      const accepted = await client.query(
        "INSERT INTO consult_events(session_id,kind,payload,event_id,turn_id) VALUES($1,$2,$3,$4,$5) ON CONFLICT(event_id) WHERE event_id IS NOT NULL DO NOTHING RETURNING seq",
        [
          s.id,
          "voice." + String(b.action).slice(0, 60),
          JSON.stringify(payload),
          b.event_id,
          turnId,
        ],
      );
      if (accepted.rowCount) {
        if (b.action === "message") {
          // FR-009：超长正文落文件后只带 text_ref，这里读回原文再入库。
          const textRef =
            typeof payload.text_ref === "string" &&
            /^[0-9a-f-]{36}-text\.txt$/.test(payload.text_ref)
              ? payload.text_ref
              : null;
          const text = textRef ? await readMessageText(payload) : payload.text;
          if (
            !["user", "assistant"].includes(payload.role) ||
            typeof text !== "string" ||
            !text ||
            (text.length > 8000 && !textRef)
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
            [id, s.id, payload.role, text, !!payload.interrupted],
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
    // FR-016：新工作台的通话不再运行旧工作台的报告生成（旧报告属旧六步工作台，
    // 阶段 6.2 停用；通话结果归档走下方 v2_call_result 分支写 SQLite）。
    // FR-014：真机通话结束，服务端自动把通话结果写进 SQLite 供应商会话表，
    // 页面不再负责转存。归档失败不影响事件管道（事件本身已落 PostgreSQL，可事后重放）。
    if (b.action === "v2_call_result") {
      try {
        const callResult = await extractCallResultPayload(
          eventPayload,
          async (ref) => await resolveEventPayload({ spilled: true, ref }),
        );
        if (callResult) {
          await taskResultSave({ call_result: callResult, call_id: s.id });
        }
      } catch {
        // 结果自动归档是尽力而为；失败不阻塞事件回执。
      }
    }
    return NextResponse.json({ ok: true, id: s.id });
  } catch {
    return NextResponse.json(
      { error: "Voice event unavailable" },
      { status: 503 },
    );
  }
}
