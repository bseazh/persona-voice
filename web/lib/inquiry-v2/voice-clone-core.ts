/**
 * MiniMax Voice Cloning core helpers (upload audio -> create cloned voice_id).
 * Kept in lib/ so route tests can run without Next.js runtime dependencies.
 */

const MINIMAX_API_BASE = "https://api.minimax.cn";
const MAX_CLONE_AUDIO_BYTES = 20 * 1024 * 1024; // 20 MB

export interface CloneVoiceInput {
  agentId: string;
  file: Blob | null | undefined;
  fileName?: string;
  voiceId?: string;
  previewText?: string;
  apiKey?: string;
  fetchFn?: typeof fetch;
}

export interface CloneVoiceResult {
  status: number;
  body: Record<string, unknown>;
}

export function buildClonedVoiceId(agentId: string): string {
  const safe = String(agentId ?? "")
    .replace(/[^a-zA-Z0-9_-]/g, "")
    .slice(0, 18);
  const rand = crypto.randomUUID().replace(/-/g, "").slice(0, 8);
  return `pv_clone_${safe || "agent"}_${rand}`;
}

export async function cloneVoiceWithMinimax(
  input: CloneVoiceInput,
): Promise<CloneVoiceResult> {
  const agentId = String(input.agentId ?? "").trim();
  if (!agentId) {
    return { status: 400, body: { ok: false, error: "agent_id_required" } };
  }
  const file = input.file;
  if (!file || typeof file.size !== "number" || file.size <= 0) {
    return { status: 400, body: { ok: false, error: "audio_file_required" } };
  }
  if (file.size > MAX_CLONE_AUDIO_BYTES) {
    return { status: 400, body: { ok: false, error: "audio_file_too_large" } };
  }

  const apiKey = String(input.apiKey ?? "").trim();
  if (!apiKey) {
    return {
      status: 503,
      body: {
        ok: false,
        error: "minimax_not_configured",
        detail: "请配置 MINIMAX_API_KEY 以启用 MiniMax 声音克隆",
      },
    };
  }

  const fetchFn = input.fetchFn ?? fetch;
  const rawVoiceId = String(input.voiceId ?? "").trim();
  const voiceId = rawVoiceId && /^[a-zA-Z][a-zA-Z0-9_-]{7,}$/.test(rawVoiceId)
    ? rawVoiceId
    : buildClonedVoiceId(agentId);

  // Step 1: Upload audio sample to MiniMax Files API (purpose = voice_clone)
  const uploadForm = new FormData();
  uploadForm.append("purpose", "voice_clone");
  uploadForm.append("file", file, input.fileName || "voice_sample.wav");

  let uploadJson: Record<string, unknown>;
  try {
    const uploadRes = await fetchFn(`${MINIMAX_API_BASE}/v1/files/upload`, {
      method: "POST",
      headers: { Authorization: `Bearer ${apiKey}` },
      body: uploadForm,
    });
    uploadJson = (await uploadRes.json()) as Record<string, unknown>;
    const baseResp = (uploadJson?.base_resp ?? {}) as Record<string, unknown>;
    if (!uploadRes.ok || (typeof baseResp.status_code === "number" && baseResp.status_code !== 0)) {
      return {
        status: 502,
        body: {
          ok: false,
          error: "minimax_upload_failed",
          detail: String(baseResp.status_msg ?? `HTTP ${uploadRes.status}`),
        },
      };
    }
  } catch (err) {
    return {
      status: 502,
      body: { ok: false, error: "minimax_upload_failed", detail: String(err) },
    };
  }

  const fileObj = (uploadJson?.file ?? {}) as Record<string, unknown>;
  const fileId = fileObj.file_id;
  if (fileId === undefined || fileId === null || String(fileId).trim() === "") {
    return {
      status: 502,
      body: { ok: false, error: "minimax_upload_failed", detail: "missing file_id" },
    };
  }

  // Step 2: Clone voice with uploaded file_id
  const clonePayload: Record<string, unknown> = {
    file_id: fileId,
    voice_id: voiceId,
  };
  const previewText = String(input.previewText ?? "").trim();
  if (previewText) {
    clonePayload.text = previewText;
    clonePayload.model = "speech-02-hd";
  }

  try {
    const cloneRes = await fetchFn(`${MINIMAX_API_BASE}/v1/voice_clone`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(clonePayload),
    });
    const cloneJson = (await cloneRes.json()) as Record<string, unknown>;
    const baseResp = (cloneJson?.base_resp ?? {}) as Record<string, unknown>;
    if (!cloneRes.ok || (typeof baseResp.status_code === "number" && baseResp.status_code !== 0)) {
      return {
        status: 502,
        body: {
          ok: false,
          error: "minimax_clone_failed",
          detail: String(baseResp.status_msg ?? `HTTP ${cloneRes.status}`),
        },
      };
    }
    return {
      status: 200,
      body: {
        ok: true,
        voice_id: voiceId,
        file_id: String(fileId),
        demo_audio: typeof cloneJson?.demo_audio === "string" ? cloneJson.demo_audio : null,
      },
    };
  } catch (err) {
    return {
      status: 502,
      body: { ok: false, error: "minimax_clone_failed", detail: String(err) },
    };
  }
}
