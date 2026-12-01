import { NextRequest } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const DASHSCOPE_ASR_DEFAULT_URL =
  "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation";

const HOTWORD_RULES: Array<[RegExp, string]> = [
  [/四零七零|4070显卡|rtx\s*4070/gi, "RTX 4070"],
  [/四零九零|4090显卡|rtx\s*4090/gi, "RTX 4090"],
  [/五零八零|5080显卡|rtx\s*5080/gi, "RTX 5080"],
  [/七点六八[梯tT]|7\.68\s*[梯tT][bB]?/g, "7.68TB"],
  [/一百二十八[gG吉]|128\s*吉/g, "128GB"],
  [/一万四千九百k|14900\s*k/gi, "i9-14900K"],
  [/ddr\s*5[\s-]*5600/gi, "DDR5-5600"],
];

function normalizeAsrText(raw: string): { text: string; fixes: string[] } {
  let text = (raw || "").trim();
  const fixes: string[] = [];
  for (const [re, rep] of HOTWORD_RULES) {
    if (re.test(text)) {
      text = text.replace(re, rep);
      fixes.push(rep);
    }
  }
  return { text, fixes };
}

/**
 * POST /api/inquiry-v2/voice/asr
 * Direct Node.js fetch to DashScope ASR (zero Python spawn, zero ffmpeg when client sends 16k WAV).
 */
export async function POST(req: NextRequest) {
  const started = performance.now();
  let body: { audio_base64?: string };
  try {
    body = (await req.json()) as { audio_base64?: string };
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const audioBase64 = body?.audio_base64;
  if (!audioBase64 || typeof audioBase64 !== "string") {
    return Response.json({ ok: false, error: "audio_base64_required" }, { status: 400 });
  }
  const apiKey = process.env.DASHSCOPE_API_KEY || "";
  if (!apiKey) {
    return Response.json({ ok: false, error: "dashscope_api_key_missing" }, { status: 500 });
  }

  const url = process.env.QWEN_ASR_URL || DASHSCOPE_ASR_DEFAULT_URL;
  const model = process.env.QWEN_ASR_MODEL || "qwen-audio-3.1-asr-flash";
  const dataUrl = `data:audio/wav;base64,${audioBase64}`;

  try {
    const resp = await fetch(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "Content-Type": "application/json",
        "X-DashScope-SSE": "disable",
      },
      body: JSON.stringify({
        model,
        input: {
          messages: [
            {
              role: "user",
              content: [{ type: "input_audio", input_audio: { data: dataUrl } }],
            },
          ],
        },
        parameters: { format: "wav", sample_rate: "16000" },
      }),
    });

    if (!resp.ok) {
      const detail = await resp.text().catch(() => "");
      return Response.json(
        { ok: false, error: `qwen_asr_status_${resp.status}`, detail: detail.slice(0, 200) },
        { status: 502 },
      );
    }

    const payload = (await resp.json()) as {
      text?: string;
      output?: { text?: string; choices?: Array<{ message?: { content?: Array<{ text?: string }> } }> };
    };
    const rawText =
      payload.text ||
      payload.output?.text ||
      payload.output?.choices?.[0]?.message?.content?.[0]?.text ||
      "";
    const { text, fixes } = normalizeAsrText(rawText);

    return Response.json({
      ok: true,
      text,
      raw_text: rawText,
      hotword_fixes: fixes,
      asr_latency_ms: Math.round((performance.now() - started) * 10) / 10,
    });
  } catch (err) {
    return Response.json(
      { ok: false, error: "asr_request_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
