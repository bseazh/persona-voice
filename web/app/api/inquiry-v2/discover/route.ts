import { discover } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * POST /api/inquiry-v2/discover — M5 supplier sourcing for the roster.
 * Real SerpApi pipeline when SERPAPI_API_KEY is present; otherwise the
 * deterministic first-round seed list keeps the workbench usable offline.
 */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { spec } = (body ?? {}) as { spec?: unknown };
  if (typeof spec !== "object" || spec === null) {
    return Response.json({ ok: false, error: "spec_required" }, { status: 400 });
  }
  try {
    const out = await discover({ spec });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "discover_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
