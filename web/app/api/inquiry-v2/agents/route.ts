import {
  DriverError,
  agentGroupsSave,
  agentsCloneTemplate,
  agentsList,
  agentsSave,
  type AgentRecordOut,
} from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

function mapDriverError(err: unknown, fallbackCode: string): Response {
  if (err instanceof DriverError) {
    const detail = err.detail ?? err.message;
    if (detail.includes("agent_not_found")) {
      return Response.json({ ok: false, error: "agent_not_found", detail }, { status: 404 });
    }
    if (detail.includes("opening_template_required")) {
      return Response.json(
        { ok: false, error: "opening_template_required", detail },
        { status: 400 },
      );
    }
    if (detail.startsWith("ValueError:")) {
      return Response.json({ ok: false, error: "validation_error", detail }, { status: 400 });
    }
    return Response.json({ ok: false, error: fallbackCode, detail }, { status: 502 });
  }
  return Response.json({ ok: false, error: fallbackCode, detail: String(err) }, { status: 502 });
}

/** GET /api/inquiry-v2/agents — List first-class agents, groups, and profile summaries. */
export async function GET(req: Request) {
  const url = new URL(req.url);
  const group_id = url.searchParams.get("group_id") ?? undefined;
  const status = url.searchParams.get("status") ?? undefined;
  const direction = url.searchParams.get("direction") ?? undefined;
  const search = url.searchParams.get("search") ?? undefined;

  try {
    const out = await agentsList({ group_id, status, direction, search });
    return Response.json(out);
  } catch (err) {
    return mapDriverError(err, "agents_list_failed");
  }
}

/** POST /api/inquiry-v2/agents — Clone template, create from request, save agent, or save group. */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }

  const payload = (body ?? {}) as Record<string, unknown>;
  const action = typeof payload.action === "string" ? payload.action.trim() : "";

  try {
    if (action === "group_save") {
      const name = typeof payload.name === "string" ? payload.name.trim() : "";
      if (!name) {
        return Response.json({ ok: false, error: "group_name_required" }, { status: 400 });
      }
      const out = await agentGroupsSave({
        group_id: typeof payload.group_id === "string" ? payload.group_id : undefined,
        name,
        description: typeof payload.description === "string" ? payload.description : undefined,
        sort_order: typeof payload.sort_order === "number" ? payload.sort_order : undefined,
      });
      return Response.json(out);
    }

    if (action === "clone" || (!action && typeof payload.profile_id === "string")) {
      const profileId =
        typeof payload.profile_id === "string" ? payload.profile_id.trim() : "";
      if (!profileId) {
        return Response.json({ ok: false, error: "profile_id_required" }, { status: 400 });
      }
      const out = await agentsCloneTemplate({
        profile_id: profileId,
        name: typeof payload.name === "string" ? payload.name : undefined,
        group_id: typeof payload.group_id === "string" ? payload.group_id : undefined,
        direction:
          payload.direction === "inbound" || payload.direction === "outbound"
            ? payload.direction
            : undefined,
      });
      return Response.json(out);
    }

    if (
      action === "from_request" ||
      (!action && typeof payload.request === "string" && !payload.agent)
    ) {
      const requestText = typeof payload.request === "string" ? payload.request.trim() : "";
      const name = typeof payload.name === "string" ? payload.name.trim() : undefined;
      if (!requestText && !name) {
        return Response.json({ ok: false, error: "request_or_name_required" }, { status: 400 });
      }
      const out = await agentsSave({
        request: requestText,
        name,
        direction:
          payload.direction === "inbound" || payload.direction === "outbound"
            ? payload.direction
            : undefined,
        group_id: typeof payload.group_id === "string" ? payload.group_id : undefined,
      });
      return Response.json(out);
    }

    if (action === "save" || (!action && payload.agent && typeof payload.agent === "object")) {
      const agent = payload.agent as Partial<AgentRecordOut> | undefined;
      if (!agent || typeof agent !== "object") {
        return Response.json({ ok: false, error: "agent_payload_required" }, { status: 400 });
      }
      const out = await agentsSave({ agent });
      return Response.json(out);
    }

    return Response.json({ ok: false, error: "unsupported_action" }, { status: 400 });
  } catch (err) {
    return mapDriverError(err, "agents_post_failed");
  }
}
