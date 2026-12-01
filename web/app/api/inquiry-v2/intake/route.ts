import { intake } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * POST /api/inquiry-v2/intake — natural-language requirement -> spec + clarifications.
 * mode defaults to "live" (dynamic compile; 0-token on profile hit, LLM on miss);
 * the offline selftest passes mode="offline" for the deterministic 0-token regression.
 */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { request, profile_id, mode, edited_fields } = (body ?? {}) as {
    request?: unknown;
    profile_id?: unknown;
    mode?: unknown;
    edited_fields?: unknown;
  };
  if (typeof request !== "string" || !request.trim()) {
    return Response.json({ ok: false, error: "request_required" }, { status: 400 });
  }
  if (request.length > 2000) {
    return Response.json({ ok: false, error: "request_too_long" }, { status: 400 });
  }
  const effectiveMode = typeof mode === "string" && mode ? mode : "live";
  if (effectiveMode !== "live" && effectiveMode !== "offline") {
    return Response.json({ ok: false, error: "mode_must_be_live_or_offline" }, { status: 400 });
  }
  const validEditedFields =
    Array.isArray(edited_fields) || (typeof edited_fields === "object" && edited_fields !== null)
      ? (edited_fields as Record<string, unknown> | unknown[])
      : undefined;
  try {
    const out = await intake({
      request: request.trim(),
      profile_id: typeof profile_id === "string" && profile_id ? profile_id : undefined,
      mode: effectiveMode,
      edited_fields: validEditedFields,
    });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "intake_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
