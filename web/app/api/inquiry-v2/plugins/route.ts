import {
  pluginsList,
  pluginsSave,
  pluginsTest,
  type PluginConfigRecord,
} from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** GET /api/inquiry-v2/plugins — List persisted Webhook / Client / MCP plugin configs. */
export async function GET(req: Request) {
  const url = new URL(req.url);
  const kind = url.searchParams.get("kind") ?? undefined;
  try {
    const out = await pluginsList(kind ? { kind } : undefined);
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "plugins_list_failed", detail: String(err) },
      { status: 502 },
    );
  }
}

/** POST /api/inquiry-v2/plugins — Save plugin config or execute safe zero-network mock test. */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }

  const payload = (body ?? {}) as Record<string, unknown>;
  const action = payload.action;
  const plugin = payload.plugin as PluginConfigRecord | undefined;

  if (!plugin || typeof plugin !== "object") {
    return Response.json({ ok: false, error: "plugin_required" }, { status: 400 });
  }

  if (action === "test") {
    const sampleInput = payload.sample_input as Record<string, unknown> | undefined;
    try {
      const out = await pluginsTest({ plugin, sample_input: sampleInput });
      return Response.json(out);
    } catch (err) {
      return Response.json(
        { ok: false, error: "plugins_test_failed", detail: String(err) },
        { status: 400 },
      );
    }
  }

  if (action === "save" || action === undefined) {
    try {
      const out = await pluginsSave({ plugin });
      return Response.json(out);
    } catch (err) {
      return Response.json(
        { ok: false, error: "plugins_save_failed", detail: String(err) },
        { status: 400 },
      );
    }
  }

  return Response.json({ ok: false, error: "invalid_action" }, { status: 400 });
}
