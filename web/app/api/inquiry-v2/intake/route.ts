import { intake } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** POST /api/inquiry-v2/intake — natural-language requirement -> spec + clarifications (offline). */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { request, profile_id } = (body ?? {}) as { request?: unknown; profile_id?: unknown };
  if (typeof request !== "string" || !request.trim()) {
    return Response.json({ ok: false, error: "request_required" }, { status: 400 });
  }
  if (request.length > 2000) {
    return Response.json({ ok: false, error: "request_too_long" }, { status: 400 });
  }
  try {
    const out = await intake({
      request: request.trim(),
      profile_id: typeof profile_id === "string" && profile_id ? profile_id : undefined,
    });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "intake_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
