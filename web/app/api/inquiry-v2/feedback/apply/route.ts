import { feedbackApply } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * POST /api/inquiry-v2/feedback/apply — apply accepted cross-call feedback suggestions,
 * bump task_revision + 1, persist revision audit to SQLite Checkpointer, and optionally
 * recompile remaining suppliers' CallTaskSpecs.
 */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { spec, accepted_ids, suggestions, remaining_suppliers, title, persist } = (body ?? {}) as {
    spec?: unknown;
    accepted_ids?: unknown;
    suggestions?: unknown;
    remaining_suppliers?: unknown;
    title?: unknown;
    persist?: unknown;
  };
  if (typeof spec !== "object" || spec === null) {
    return Response.json({ ok: false, error: "spec_required" }, { status: 400 });
  }
  if (!Array.isArray(accepted_ids)) {
    return Response.json({ ok: false, error: "accepted_ids_array_required" }, { status: 400 });
  }
  if (!Array.isArray(suggestions)) {
    return Response.json({ ok: false, error: "suggestions_array_required" }, { status: 400 });
  }
  try {
    const out = await feedbackApply({
      spec,
      accepted_ids: accepted_ids.map((id) => String(id)),
      suggestions,
      remaining_suppliers: Array.isArray(remaining_suppliers) ? remaining_suppliers : undefined,
      title: typeof title === "string" && title.trim() ? title.trim() : undefined,
      persist: typeof persist === "boolean" ? persist : true,
    });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "feedback_apply_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
