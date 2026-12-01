import { sessionVoiceTurn } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * POST /api/inquiry-v2/session/voice-turn — browser audio -> ASR -> turn -> TTS.
 * Body: { state, audio_base64, mime_type? } (MediaRecorder blob, base64-wrapped;
 * non-WAV audio needs ffmpeg on the host for the 16k mono conversion).
 */
const MAX_AUDIO_BASE64 = 12 * 1024 * 1024; // ~9 MB raw audio ceiling

export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { state, audio_base64, mime_type, persist, task_id, session_id } = (body ?? {}) as {
    state?: unknown;
    audio_base64?: unknown;
    mime_type?: unknown;
    persist?: unknown;
    task_id?: unknown;
    session_id?: unknown;
  };
  if (typeof state !== "object" || state === null) {
    return Response.json({ ok: false, error: "state_required" }, { status: 400 });
  }
  if (typeof audio_base64 !== "string" || !audio_base64) {
    return Response.json({ ok: false, error: "audio_base64_required" }, { status: 400 });
  }
  if (audio_base64.length > MAX_AUDIO_BASE64) {
    return Response.json({ ok: false, error: "audio_too_large" }, { status: 413 });
  }
  try {
    const out = await sessionVoiceTurn({
      state,
      audio_base64,
      mime_type: typeof mime_type === "string" && mime_type ? mime_type : "audio/webm",
      persist: persist === true,
      task_id: typeof task_id === "string" && task_id ? task_id : undefined,
      session_id: typeof session_id === "string" && session_id ? session_id : undefined,
    });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "voice_turn_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
