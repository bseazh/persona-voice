import {
  DriverError,
  agentsDelete,
  agentsGet,
  agentsPublish,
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

/** GET /api/inquiry-v2/agents/[agentId] — Fetch single first-class agent (404 if missing). */
export async function GET(
  _req: Request,
  context: { params: Promise<{ agentId: string }> },
) {
  const { agentId } = await context.params;
  if (!agentId) {
    return Response.json({ ok: false, error: "agent_id_required" }, { status: 400 });
  }

  try {
    const out = await agentsGet({ agent_id: agentId });
    return Response.json(out);
  } catch (err) {
    return mapDriverError(err, "agent_get_failed");
  }
}

async function handleUpdate(
  req: Request,
  context: { params: Promise<{ agentId: string }> },
) {
  const { agentId } = await context.params;
  if (!agentId) {
    return Response.json({ ok: false, error: "agent_id_required" }, { status: 400 });
  }

  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }

  const payload = (body ?? {}) as Record<string, unknown>;
  const action = typeof payload.action === "string" ? payload.action.trim() : "";

  try {
    if (action === "publish") {
      const out = await agentsPublish({ agent_id: agentId });
      return Response.json(out);
    }

    const rawAgent =
      payload.agent && typeof payload.agent === "object"
        ? (payload.agent as Partial<AgentRecordOut>)
        : (payload as Partial<AgentRecordOut>);
    const out = await agentsSave({
      agent: { ...rawAgent, agent_id: agentId },
    });
    return Response.json(out);
  } catch (err) {
    return mapDriverError(err, "agent_update_failed");
  }
}

/** PUT /api/inquiry-v2/agents/[agentId] — Update or publish agent. */
export async function PUT(
  req: Request,
  context: { params: Promise<{ agentId: string }> },
) {
  return handleUpdate(req, context);
}

/** PATCH /api/inquiry-v2/agents/[agentId] — Partially update or publish agent. */
export async function PATCH(
  req: Request,
  context: { params: Promise<{ agentId: string }> },
) {
  return handleUpdate(req, context);
}

/** DELETE /api/inquiry-v2/agents/[agentId] — Delete agent (404 if not found). */
export async function DELETE(
  _req: Request,
  context: { params: Promise<{ agentId: string }> },
) {
  const { agentId } = await context.params;
  if (!agentId) {
    return Response.json({ ok: false, error: "agent_id_required" }, { status: 400 });
  }

  try {
    const out = await agentsDelete({ agent_id: agentId });
    if (!out.deleted) {
      return Response.json({ ok: false, error: "agent_not_found" }, { status: 404 });
    }
    return Response.json(out);
  } catch (err) {
    return mapDriverError(err, "agent_delete_failed");
  }
}
