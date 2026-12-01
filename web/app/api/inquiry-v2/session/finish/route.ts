import { sessionFinish } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** POST /api/inquiry-v2/session/finish — verify the ledger and build the CallResult. */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { state, persist, task_id, session_id } = (body ?? {}) as {
    state?: unknown;
    persist?: unknown;
    task_id?: unknown;
    session_id?: unknown;
  };
  if (typeof state !== "object" || state === null) {
    return Response.json({ ok: false, error: "state_required" }, { status: 400 });
  }
  try {
    const out = await sessionFinish({
      state,
      persist: persist === true,
      task_id: typeof task_id === "string" && task_id ? task_id : undefined,
      session_id: typeof session_id === "string" && session_id ? session_id : undefined,
    });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "session_finish_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
