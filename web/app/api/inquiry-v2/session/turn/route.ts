import { sessionTurn } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** POST /api/inquiry-v2/session/turn — one supplier text turn on a stateless bridge. */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { state, supplier_text, remaining_seconds, persist, task_id, session_id } = (body ?? {}) as {
    state?: unknown;
    supplier_text?: unknown;
    remaining_seconds?: unknown;
    persist?: unknown;
    task_id?: unknown;
    session_id?: unknown;
  };
  if (typeof state !== "object" || state === null) {
    return Response.json({ ok: false, error: "state_required" }, { status: 400 });
  }
  if (typeof supplier_text !== "string" || !supplier_text.trim()) {
    return Response.json({ ok: false, error: "supplier_text_required" }, { status: 400 });
  }
  if (supplier_text.length > 4000) {
    return Response.json({ ok: false, error: "supplier_text_too_long" }, { status: 400 });
  }
  const remaining =
    typeof remaining_seconds === "number" && Number.isFinite(remaining_seconds)
      ? remaining_seconds
      : undefined;
  try {
    const out = await sessionTurn({
      state,
      supplier_text: supplier_text.trim(),
      remaining_seconds: remaining,
      persist: persist === true,
      task_id: typeof task_id === "string" && task_id ? task_id : undefined,
      session_id: typeof session_id === "string" && session_id ? session_id : undefined,
    });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "session_turn_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
