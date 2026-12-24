import {
  evalBoundaryStep,
  evalCompare,
  evalRunsList,
  evalScriptsList,
  type EvalBoundaryEvent,
  type EvalBoundaryState,
  type EvalPromptVariantInput,
} from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const BOUNDARY_EVENTS = new Set<EvalBoundaryEvent>(["no_response", "noise", "hangup"]);

/** GET /api/inquiry-v2/eval — List built-in simulation scripts and saved eval runs. */
export async function GET(req: Request) {
  const url = new URL(req.url);
  const limitParam = Number(url.searchParams.get("limit") ?? 50);
  const offsetParam = Number(url.searchParams.get("offset") ?? 0);
  const limit = Number.isFinite(limitParam) && limitParam > 0 ? Math.min(200, Math.floor(limitParam)) : 50;
  const offset = Number.isFinite(offsetParam) && offsetParam >= 0 ? Math.floor(offsetParam) : 0;

  try {
    const [scriptsOut, runsOut] = await Promise.all([
      evalScriptsList(),
      evalRunsList({ limit, offset }),
    ]);
    return Response.json({
      ok: true,
      scripts: scriptsOut.scripts,
      runs: runsOut.runs,
    });
  } catch (err) {
    return Response.json(
      { ok: false, error: "eval_list_failed", detail: String(err) },
      { status: 502 },
    );
  }
}

/** POST /api/inquiry-v2/eval — Dispatch action="compare" (<=6x6 matrix) or action="boundary". */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const payload = (body ?? {}) as Record<string, unknown>;
  const action = payload.action;

  if (action === "compare") {
    const { prompts, models, script_turns, script_name, save } = payload;
    if (!Array.isArray(prompts) || prompts.length === 0) {
      return Response.json({ ok: false, error: "prompts_required" }, { status: 400 });
    }
    if (prompts.length > 6) {
      return Response.json({ ok: false, error: "prompts_exceed_max_6" }, { status: 400 });
    }
    if (!Array.isArray(models) || models.length === 0) {
      return Response.json({ ok: false, error: "models_required" }, { status: 400 });
    }
    if (models.length > 6) {
      return Response.json({ ok: false, error: "models_exceed_max_6" }, { status: 400 });
    }
    if (script_turns !== undefined && !Array.isArray(script_turns)) {
      return Response.json({ ok: false, error: "invalid_script_turns" }, { status: 400 });
    }
    if (script_name !== undefined && typeof script_name !== "string") {
      return Response.json({ ok: false, error: "invalid_script_name" }, { status: 400 });
    }
    try {
      const out = await evalCompare({
        prompts: prompts as EvalPromptVariantInput[],
        models: models.map((m) => String(m)),
        script_turns: script_turns as Array<string | Record<string, unknown>> | undefined,
        script_name: typeof script_name === "string" ? script_name : undefined,
        save: Boolean(save),
      });
      return Response.json(out);
    } catch (err) {
      return Response.json(
        { ok: false, error: "eval_compare_failed", detail: String(err) },
        { status: 502 },
      );
    }
  }

  if (action === "boundary") {
    const { event, state } = payload;
    if (typeof event !== "string" || !BOUNDARY_EVENTS.has(event as EvalBoundaryEvent)) {
      return Response.json({ ok: false, error: "invalid_boundary_event" }, { status: 400 });
    }
    if (
      state !== undefined &&
      (typeof state !== "object" || state === null || Array.isArray(state))
    ) {
      return Response.json({ ok: false, error: "invalid_boundary_state" }, { status: 400 });
    }
    try {
      const out = await evalBoundaryStep({
        event: event as EvalBoundaryEvent,
        state: state as Partial<EvalBoundaryState> | undefined,
      });
      return Response.json(out);
    } catch (err) {
      return Response.json(
        { ok: false, error: "eval_boundary_failed", detail: String(err) },
        { status: 502 },
      );
    }
  }

  return Response.json({ ok: false, error: "invalid_action" }, { status: 400 });
}
