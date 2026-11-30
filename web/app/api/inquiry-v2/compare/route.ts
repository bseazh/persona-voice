import { compare } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** POST /api/inquiry-v2/compare — 60/40 ranking over accumulated CallResults. */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { spec, results } = (body ?? {}) as { spec?: unknown; results?: unknown };
  if (typeof spec !== "object" || spec === null) {
    return Response.json({ ok: false, error: "spec_required" }, { status: 400 });
  }
  if (!Array.isArray(results) || results.length === 0) {
    return Response.json({ ok: false, error: "results_required" }, { status: 400 });
  }
  if (results.length > 50) {
    return Response.json({ ok: false, error: "too_many_results" }, { status: 400 });
  }
  try {
    const out = await compare({ spec, results });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "compare_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
