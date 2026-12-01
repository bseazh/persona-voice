import { tasksLoad } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * GET /api/inquiry-v2/tasks/[taskId] — restore one task + all supplier_sessions + revisions
 * from SQLite Checkpointer for seamless page-refresh recovery and voice-studio sync.
 */
export async function GET(
  _req: Request,
  context: { params: Promise<{ taskId: string }> },
) {
  const { taskId } = await context.params;
  const cleanId = decodeURIComponent(taskId || "").trim();
  if (!cleanId) {
    return Response.json({ ok: false, error: "task_id_required" }, { status: 400 });
  }
  try {
    const out = await tasksLoad({ task_id: cleanId });
    if (!out.found) {
      return Response.json({ ok: false, error: "task_not_found", task_id: cleanId }, { status: 404 });
    }
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "tasks_load_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
