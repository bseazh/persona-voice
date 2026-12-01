import { feedbackAnalyze } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * POST /api/inquiry-v2/feedback/analyze — analyze completed supplier call results
 * (and optional dynamically spawned goals) to surface cross-call market feedback cards.
 */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { spec, results, dynamic_goals } = (body ?? {}) as {
    spec?: unknown;
    results?: unknown;
    dynamic_goals?: unknown;
  };
  if (typeof spec !== "object" || spec === null) {
    return Response.json({ ok: false, error: "spec_required" }, { status: 400 });
  }
  if (!Array.isArray(results)) {
    return Response.json({ ok: false, error: "results_array_required" }, { status: 400 });
  }
  try {
    const out = await feedbackAnalyze({
      spec,
      results,
      dynamic_goals: Array.isArray(dynamic_goals) ? dynamic_goals : undefined,
    });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "feedback_analyze_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
