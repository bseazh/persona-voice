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
  let body: { text?: string; speed?: number };
  try {
    body = (await req.json()) as { text?: string; speed?: number };
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const text = (body?.text || "").trim();
  if (!text) {
    return Response.json({ ok: false, error: "text_required" }, { status: 400 });
  }
  const speed = typeof body.speed === "number" && body.speed >= 0.7 && body.speed <= 1.8 ? body.speed : 1.2;
  try {
    const out = await warmSynthesize(text, speed);
    if (!out.ok) {
      return Response.json(out, { status: 502 });
    }
    return Response.json(out);
  } catch (err) {
    return Response.json({ ok: false, error: "tts_failed", detail: String(err) }, { status: 502 });
  }
}
