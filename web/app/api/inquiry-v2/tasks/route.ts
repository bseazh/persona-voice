import { tasksList, tasksSave } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * GET /api/inquiry-v2/tasks — list saved inquiry tasks from SQLite Checkpointer.
 */
export async function GET(req: Request) {
  const url = new URL(req.url);
  const limitParam = Number(url.searchParams.get("limit") ?? 50);
  const offsetParam = Number(url.searchParams.get("offset") ?? 0);
  const limit = Number.isFinite(limitParam) && limitParam > 0 ? Math.min(200, Math.floor(limitParam)) : 50;
  const offset = Number.isFinite(offsetParam) && offsetParam >= 0 ? Math.floor(offsetParam) : 0;
  try {
    const out = await tasksList({ limit, offset });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "tasks_list_failed", detail: String(err) },
      { status: 502 },
    );
  }
}

/**
 * POST /api/inquiry-v2/tasks — create or update an InquiryTaskSpec (and optional supplier session)
 * in the zero-config SQLite Checkpointer.
 */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { spec, title, change_summary, session } = (body ?? {}) as {
    spec?: unknown;
    title?: unknown;
    change_summary?: unknown;
    session?: unknown;
  };
  const hasSpec = typeof spec === "object" && spec !== null;
  const hasSession = typeof session === "object" && session !== null;
  if (!hasSpec && !hasSession) {
    return Response.json({ ok: false, error: "spec_or_session_required" }, { status: 400 });
  }
  try {
    const out = await tasksSave({
      spec: hasSpec ? spec : undefined,
      title: typeof title === "string" && title.trim() ? title.trim() : undefined,
      change_summary:
        typeof change_summary === "string" && change_summary.trim()
          ? change_summary.trim()
          : undefined,
      session: hasSession
        ? (session as {
            session_id?: string;
            task_id?: string;
            supplier_id: string;
            status?: string;
            state?: unknown;
            result?: unknown;
          })
        : undefined,
    });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "tasks_save_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
