import {
  badcaseScriptsApply,
  badcaseScriptsDiagnose,
  badcaseScriptsExport,
  badcaseScriptsList,
  badcaseScriptsRollback,
  badcaseScriptsRun,
  badcaseScriptsSave,
  badcaseScriptsSingle,
  type DriverError,
  type EvalRunResultOut,
  type TriageSuggestionOut,
} from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** GET /api/inquiry-v2/eval-scripts — 台词本清单 / 单条 / ?format=json 下载。 */
export async function GET(req: Request) {
  const params = (req as { nextUrl?: URL }).nextUrl?.searchParams
    ?? new URL(req.url).searchParams;
  const dbPath = params.get("db_path") ?? undefined;
  const scriptId = params.get("script_id") ?? undefined;
  const agentId = params.get("agent_id") ?? undefined;
  const format = params.get("format") ?? undefined;
  const limitRaw = Number(params.get("limit") ?? 50);
  // 上限夹紧 1..200（SQLite 里负数 limit 等于不限量，绝不透传）。
  const limit = Number.isFinite(limitRaw)
    ? Math.min(200, Math.max(1, Math.trunc(limitRaw)))
    : 50;

  try {
    if (scriptId) {
      if (format === "json") {
        const out = await badcaseScriptsExport({ script_id: scriptId, db_path: dbPath });
        // script_id 由我们生成（badcase-…），下载文件名仍做一层白名单净化。
        const filename = scriptId.replace(/[^A-Za-z0-9._-]/g, "_") || "script";
        const body = JSON.stringify(out.script_json, null, 2);
        return new Response(body, {
          status: 200,
          headers: {
            "content-type": "application/json; charset=utf-8",
            "content-disposition": `attachment; filename="${filename}.json"`,
          },
        });
      }
      const out = await badcaseScriptsSingle({ script_id: scriptId, db_path: dbPath });
      return Response.json({ ok: true, script: out.script });
    }
    const out = await badcaseScriptsList({ db_path: dbPath, agent_id: agentId, limit });
    return Response.json({ ok: true, scripts: out.scripts });
  } catch (err) {
    const detail = err instanceof Error ? String((err as DriverError).detail ?? err.message) : String(err);
    if (detail.includes("script_not_found") || detail.includes("not found")) {
      return Response.json({ ok: false, error: "script_not_found", detail }, { status: 404 });
    }
    return Response.json(
      { ok: false, error: "eval_scripts_load_failed", detail },
      { status: 502 },
    );
  }
}

/** POST /api/inquiry-v2/eval-scripts — save | extract | run | diagnose | apply | rollback。 */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const payload = (body ?? {}) as Record<string, unknown>;
  const action = String(payload.action ?? "").trim();
  const dbPath = typeof payload.db_path === "string" ? payload.db_path : undefined;

  // ---- 入参校验（客户端错误直接 400，不打到桥） ----
  if (!action) {
    return Response.json({ ok: false, error: "action_required" }, { status: 400 });
  }
  if (action === "save" && (typeof payload.script !== "object" || payload.script === null)) {
    return Response.json({ ok: false, error: "script_required" }, { status: 400 });
  }
  if (action === "extract") {
    if (!payload.session_id) {
      return Response.json({ ok: false, error: "session_id_required" }, { status: 400 });
    }
    if (!Array.isArray(payload.transcript)) {
      return Response.json({ ok: false, error: "transcript_required" }, { status: 400 });
    }
    if (!payload.title) {
      return Response.json({ ok: false, error: "title_required" }, { status: 400 });
    }
  }
  if ((action === "run" || action === "diagnose") && !payload.script_id) {
    return Response.json({ ok: false, error: "script_id_required" }, { status: 400 });
  }
  if (action === "diagnose" && !Array.isArray(payload.trace_turns)) {
    return Response.json({ ok: false, error: "trace_turns_required" }, { status: 400 });
  }
  if (action === "apply") {
    if (!payload.agent_id) {
      return Response.json({ ok: false, error: "agent_id_required" }, { status: 400 });
    }
    if (typeof payload.suggestion !== "object" || payload.suggestion === null) {
      return Response.json({ ok: false, error: "suggestion_required" }, { status: 400 });
    }
  }
  if (action === "rollback") {
    if (!payload.agent_id) {
      return Response.json({ ok: false, error: "agent_id_required" }, { status: 400 });
    }
    if (!payload.version_id) {
      return Response.json({ ok: false, error: "version_id_required" }, { status: 400 });
    }
  }

  try {
    switch (action) {
      case "save": {
        const out = await badcaseScriptsSave({
          db_path: dbPath,
          script: payload.script as Record<string, unknown>,
        });
        return Response.json(out);
      }
      case "extract": {
        const out = await badcaseScriptsSave({
          db_path: dbPath,
          session_id: String(payload.session_id),
          transcript: payload.transcript as Array<Record<string, unknown>>,
          title: String(payload.title),
          agent_id: payload.agent_id ? String(payload.agent_id) : undefined,
          expectations:
            (payload.expectations as Record<string, unknown> | undefined) ?? undefined,
        });
        return Response.json(out);
      }
      case "run": {
        const out = await badcaseScriptsRun({
          script_id: String(payload.script_id),
          db_path: dbPath,
          run_result: payload.run_result as EvalRunResultOut | undefined,
          execute: payload.execute === true,
        });
        return Response.json(out);
      }
      case "diagnose": {
        const out = await badcaseScriptsDiagnose({
          script_id: String(payload.script_id),
          trace_turns: payload.trace_turns as Array<Record<string, unknown>>,
          use_llm: payload.use_llm === true,
          db_path: dbPath,
        });
        return Response.json(out);
      }
      case "apply": {
        const out = await badcaseScriptsApply({
          agent_id: String(payload.agent_id),
          suggestion: payload.suggestion as TriageSuggestionOut,
          run_regression: payload.run_regression === true,
          db_path: dbPath,
        });
        return Response.json(out);
      }
      case "rollback": {
        const out = await badcaseScriptsRollback({
          agent_id: String(payload.agent_id),
          version_id: String(payload.version_id),
          db_path: dbPath,
        });
        return Response.json(out);
      }
      default:
        return Response.json({ ok: false, error: "unknown_action", detail: action }, { status: 400 });
    }
  } catch (err) {
    const detail =
      err instanceof Error ? String((err as DriverError).detail ?? err.message) : String(err);
    if (action === "apply") {
      // 分诊采纳的所有拒绝（桶 C/D、守卫违例、agent 不存在）都归 400 apply_rejected，
      // 桶名放进 detail/bucket 供前端机器可读地展示。
      const bucketRaw = (payload.suggestion as { bucket?: unknown } | undefined)?.bucket;
      const bucket = ["A", "B", "C", "D"].includes(String(bucketRaw))
        ? String(bucketRaw)
        : undefined;
      return Response.json(
        { ok: false, error: "apply_rejected", detail, ...(bucket ? { bucket } : {}) },
        { status: 400 },
      );
    }
    if (detail.includes("script_not_found") || detail.includes("not found")) {
      return Response.json({ ok: false, error: "script_not_found", detail }, { status: 404 });
    }
    return Response.json(
      { ok: false, error: `eval_scripts_${action}_failed`, detail },
      { status: 502 },
    );
  }
}
