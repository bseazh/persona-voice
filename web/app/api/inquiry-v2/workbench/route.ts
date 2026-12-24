import {
  callTimeSave,
  campaignsList,
  campaignsSave,
  campaignsStatus,
  qaTemplatesList,
  qaTemplatesSave,
  riskRulesList,
  riskRulesSave,
  workbenchStats,
} from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** GET /api/inquiry-v2/workbench — Campaigns, 14-outcome stats, risk rules, call time & QA templates. */
export async function GET(req: Request) {
  const url = new URL(req.url);
  const granularityParam = url.searchParams.get("granularity") ?? "day";
  const granularity =
    granularityParam === "month" || granularityParam === "year" ? granularityParam : "day";
  const includeTest = url.searchParams.get("include_test") !== "false";

  try {
    const [campOut, statsOut, riskOut, qaOut] = await Promise.all([
      campaignsList(),
      workbenchStats({ granularity, include_test: includeTest }),
      riskRulesList(),
      qaTemplatesList(),
    ]);
    return Response.json({
      ok: true,
      campaigns: campOut.campaigns,
      groups: campOut.groups,
      stats: statsOut.stats,
      risk_rules: riskOut.rules,
      call_time: riskOut.call_time,
      qa_templates: qaOut.templates,
    });
  } catch (err) {
    return Response.json(
      { ok: false, error: "workbench_load_failed", detail: String(err) },
      { status: 502 },
    );
  }
}

/** POST /api/inquiry-v2/workbench — Dispatch S2 workbench mutations by action. */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const payload = (body ?? {}) as Record<string, unknown>;
  const action = String(payload.action || "").trim();

  try {
    if (action === "campaign_save") {
      return Response.json(
        await campaignsSave({
          campaign: payload.campaign as never,
          group: payload.group as never,
        }),
      );
    }
    if (action === "campaign_status") {
      const campaignId = String(payload.campaign_id || "").trim();
      const status = String(payload.status || "").trim() as
        | "draft"
        | "running"
        | "paused"
        | "completed";
      if (!campaignId || !status) {
        return Response.json(
          { ok: false, error: "campaign_id_and_status_required" },
          { status: 400 },
        );
      }
      const res = await campaignsStatus({ campaign_id: campaignId, status });
      return Response.json(res, { status: res.started ? 200 : 400 });
    }
    if (action === "risk_save") {
      return Response.json(await riskRulesSave({ rule: payload.rule as never }));
    }
    if (action === "call_time_save") {
      return Response.json(await callTimeSave({ rule: payload.rule as never }));
    }
    if (action === "qa_template_save") {
      return Response.json(await qaTemplatesSave({ template: payload.template as never }));
    }
  } catch (err) {
    return Response.json(
      { ok: false, error: "workbench_action_failed", detail: String(err) },
      { status: 400 },
    );
  }

  return Response.json({ ok: false, error: "invalid_action" }, { status: 400 });
}
