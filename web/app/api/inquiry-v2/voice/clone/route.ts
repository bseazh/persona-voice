import { cloneVoiceWithMinimax } from "@/lib/inquiry-v2/voice-clone-core";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(req: Request) {
  let form: FormData;
  try {
    form = await req.formData();
  } catch {
    return Response.json({ ok: false, error: "invalid_multipart_body" }, { status: 400 });
  }

  const agentId = String(form.get("agent_id") ?? "").trim();
  const voiceId = String(form.get("voice_id") ?? "").trim();
  const previewText = String(form.get("preview_text") ?? "").trim();
  const rawFile = form.get("file");
  const file = rawFile instanceof Blob ? rawFile : null;
  const fileName =
    rawFile && typeof (rawFile as File).name === "string" && (rawFile as File).name
      ? (rawFile as File).name
      : "voice_sample.wav";

  const result = await cloneVoiceWithMinimax({
    agentId,
    file,
    fileName,
    voiceId: voiceId || undefined,
    previewText: previewText || undefined,
    apiKey: process.env.MINIMAX_API_KEY,
  });

  return Response.json(result.body, { status: result.status });
}
