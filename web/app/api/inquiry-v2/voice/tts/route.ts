import { NextRequest } from "next/server";

import { warmSynthesize } from "@/lib/inquiry-v2/voice-tts-worker";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * GET /api/inquiry-v2/voice/tts — report active TTS provider & voice config
 * (minimax_moss when MINIMAX_API_KEY is present, otherwise qwen_warm_24k).
 */
export async function GET() {
  const hasMinimaxKey = Boolean(process.env.MINIMAX_API_KEY?.trim());
  const minimaxVoice = (
    process.env.MINIMAX_VOICE_ID ||
    process.env.MINIMAX_VOICE ||
    ""
  ).trim();
  const provider = hasMinimaxKey ? "minimax_moss" : "qwen_warm_24k";
  const voice = hasMinimaxKey
    ? minimaxVoice || "moss"
    : (process.env.QWEN_TTS_VOICE || "longanhuan_v3.1").trim();
  return Response.json({
    ok: true,
    provider,
    voice,
    minimax_configured: hasMinimaxKey,
  });
}

/**
 * POST /api/inquiry-v2/voice/tts — fast persistent-daemon TTS synthesis.
 */
export async function POST(req: NextRequest) {
  let body: {
    text?: string;
    speed?: number;
    voice_id?: string;
    vol?: number;
    pitch?: number;
    emotion?: string;
  };
  try {
    body = (await req.json()) as typeof body;
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const text = (body?.text || "").trim();
  if (!text) {
    return Response.json({ ok: false, error: "text_required" }, { status: 400 });
  }
  const speed = typeof body.speed === "number" && body.speed >= 0.5 && body.speed <= 2.0 ? body.speed : 1.0;
  const vol = typeof body.vol === "number" && body.vol >= 0.5 && body.vol <= 2.0 ? body.vol : undefined;
  const pitch = typeof body.pitch === "number" && body.pitch >= -12 && body.pitch <= 12 ? Math.round(body.pitch) : undefined;
  const voice_id = typeof body.voice_id === "string" && body.voice_id.trim() ? body.voice_id.trim().slice(0, 120) : undefined;
  const emotion = typeof body.emotion === "string" && body.emotion.trim() ? body.emotion.trim().slice(0, 32) : undefined;
  try {
    const out = await warmSynthesize(text, speed, { voice_id, vol, pitch, emotion });
    if (!out.ok) {
      return Response.json(out, { status: 502 });
    }
    return Response.json(out);
  } catch (err) {
    return Response.json({ ok: false, error: "tts_failed", detail: String(err) }, { status: 502 });
  }
}
