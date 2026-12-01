import { sessionStart } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * POST /api/inquiry-v2/session/start — open one live call session.
 * Accepts a full CallTaskSpec (`task`) or `spec` + `supplier` to compile on demand.
 * mode defaults to "live"; the offline selftest path passes mode="offline".
 */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { task, spec, supplier, mode, persist, task_id, session_id } = (body ?? {}) as {
    task?: unknown;
    spec?: unknown;
    supplier?: unknown;
    mode?: unknown;
    persist?: unknown;
    task_id?: unknown;
    session_id?: unknown;
  };
  const hasTask = typeof task === "object" && task !== null;
  const hasSpec = typeof spec === "object" && spec !== null;
  const hasSupplier =
    typeof supplier === "object" && supplier !== null ? true : typeof supplier === "string";
  if (!hasTask && !(hasSpec && hasSupplier)) {
    return Response.json(
      { ok: false, error: "task_or_spec_and_supplier_required" },
      { status: 400 },
    );
  }
  const effectiveMode = typeof mode === "string" && mode ? mode : "live";
  if (effectiveMode !== "live" && effectiveMode !== "offline") {
    return Response.json({ ok: false, error: "mode_must_be_live_or_offline" }, { status: 400 });
  }
  try {
    const out = await sessionStart({
      task: hasTask ? task : undefined,
      spec: hasSpec ? spec : undefined,
      supplier: supplier ?? undefined,
      mode: effectiveMode,
      persist: persist === true,
      task_id: typeof task_id === "string" && task_id ? task_id : undefined,
      session_id: typeof session_id === "string" && session_id ? session_id : undefined,
    });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "session_start_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
