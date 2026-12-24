import {
  intentionsDelete,
  intentionsList,
  intentionsSave,
  type IntentionTagOut,
} from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** GET /api/inquiry-v2/intentions — List personal/public A-F intention tag groups. */
export async function GET(req: Request) {
  const url = new URL(req.url);
  const scope = url.searchParams.get("scope") ?? undefined;
  try {
    return Response.json(await intentionsList(scope ? { scope } : undefined));
  } catch (err) {
    return Response.json(
      { ok: false, error: "intentions_load_failed", detail: String(err) },
      { status: 502 },
    );
  }
}

/** POST /api/inquiry-v2/intentions — Save or delete an intention tag group (default protected). */
export async function POST(req: Request) {
  let body: Record<string, unknown>;
  try {
    body = (await req.json()) as Record<string, unknown>;
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }

  const action = String(body.action ?? "save").trim();
  try {
    if (action === "delete") {
      return Response.json(await intentionsDelete({ group_id: String(body.group_id ?? "") }));
    }
    if (action === "save") {
      return Response.json(
        await intentionsSave({
          group_id: body.group_id ? String(body.group_id) : undefined,
          name: String(body.name ?? ""),
          scope: body.scope === "personal" ? "personal" : "public",
          fallback_grade: String(body.fallback_grade ?? "C"),
          tags: Array.isArray(body.tags) ? (body.tags as IntentionTagOut[]) : undefined,
        }),
      );
    }
    return Response.json({ ok: false, error: `unknown_action:${action}` }, { status: 400 });
  } catch (err) {
    return Response.json(
      { ok: false, error: "intentions_action_failed", detail: String(err) },
      { status: 400 },
    );
  }
}
