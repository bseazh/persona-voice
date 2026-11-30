import { publishFeishu } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * POST /api/inquiry-v2/publish-feishu — one-click write-through to the bitable.
 * Without LARK_* credentials the engine degrades to a dry-run (records collected,
 * nothing written), so the button stays demonstrable on machines without keys.
 */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { spec, results, ranked_rows } = (body ?? {}) as {
    spec?: unknown;
    results?: unknown;
    ranked_rows?: unknown;
  };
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
    const out = await publishFeishu({
      spec,
      results,
      ranked_rows: Array.isArray(ranked_rows) ? ranked_rows : undefined,
    });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "publish_feishu_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
