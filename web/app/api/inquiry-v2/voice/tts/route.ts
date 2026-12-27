import { NextRequest } from "next/server";

import { openingPreview } from "@/lib/inquiry-v2/driver-client";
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
 * W1 Day 1 开场白一键试听：`{ opening_template, variables?, ... }` 先走唯一渲染入口
 * （bridge `opening-preview`，0-token 确定性）；`preview_only === true` 直接返回
 * `{ ok, rendered_text }`（零 TTS 延迟、路由测试确定性），否则照常合成并附 rendered_text。
 */
export async function POST(req: NextRequest) {
  let body: {
    text?: string;
    opening_template?: string;
    variables?: Record<string, string>;
    preview_only?: boolean;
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
  const openingTemplate = (body?.opening_template || "").trim();
  if (!text && !openingTemplate) {
    return Response.json({ ok: false, error: "text_required" }, { status: 400 });
  }
  const speed = typeof body.speed === "number" && body.speed >= 0.5 && body.speed <= 2.0 ? body.speed : 1.0;
  const vol = typeof body.vol === "number" && body.vol >= 0.5 && body.vol <= 2.0 ? body.vol : undefined;
  const pitch = typeof body.pitch === "number" && body.pitch >= -12 && body.pitch <= 12 ? Math.round(body.pitch) : undefined;
  const voice_id = typeof body.voice_id === "string" && body.voice_id.trim() ? body.voice_id.trim().slice(0, 120) : undefined;
  const emotion = typeof body.emotion === "string" && body.emotion.trim() ? body.emotion.trim().slice(0, 32) : undefined;

  if (!text && openingTemplate) {
    let rendered: string;
    try {
      const preview = await openingPreview({
        opening_template: openingTemplate,
        variables: body.variables ?? {},
      });
      rendered = preview.rendered_text;
    } catch (err) {
      return Response.json(
        { ok: false, error: "opening_preview_failed", detail: String(err) },
        { status: 502 },
      );
    }
    if (body.preview_only === true) {
      return Response.json({ ok: true, rendered_text: rendered });
    }
    try {
      const out = await warmSynthesize(rendered, speed, { voice_id, vol, pitch, emotion });
      if (!out.ok) {
        return Response.json({ ...out, rendered_text: rendered }, { status: 502 });
      }
      return Response.json({ ...out, rendered_text: rendered });
    } catch (err) {
      return Response.json({ ok: false, error: "tts_failed", detail: String(err) }, { status: 502 });
    }
  }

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
