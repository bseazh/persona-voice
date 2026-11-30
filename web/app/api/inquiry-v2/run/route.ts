import { run } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const maxDuration = 120;

/**
 * POST /api/inquiry-v2/run — execute the L1 offline simulation for every compiled call
 * task (0-token deterministic responder), then verify + rank with the 60/40 engine.
 * L2/L3 real dialing is intentionally out of scope for this route.
 */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { result, spec } = (body ?? {}) as { result?: unknown; spec?: unknown };
  if (typeof result !== "object" && typeof spec !== "object") {
    return Response.json({ ok: false, error: "result_or_spec_required" }, { status: 400 });
  }
  try {
    const out = await run({ result, spec });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "run_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
