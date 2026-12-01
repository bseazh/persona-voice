import { plan } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * POST /api/inquiry-v2/plan — compile the inquiry spec into isolated CallTaskSpecs.
 * Response contains NO internal budget/scoring (physically stripped by the M0 contract).
 */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { result, spec, suppliers } = (body ?? {}) as {
    result?: unknown;
    spec?: unknown;
    suppliers?: unknown;
  };
  if (typeof result !== "object" && typeof spec !== "object") {
    return Response.json({ ok: false, error: "result_or_spec_required" }, { status: 400 });
  }
  try {
    const out = await plan({
      result,
      spec,
      suppliers: Array.isArray(suppliers) ? suppliers : undefined,
    });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "plan_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
