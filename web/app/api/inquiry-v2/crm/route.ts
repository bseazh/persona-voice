import {
  crmBlacklistToggle,
  crmFilterList,
  crmFilterRun,
  crmFilterSave,
  crmFollowLogs,
  crmImport,
  crmList,
  crmPushToCampaign,
  crmReport,
  crmStageUpdate,
  dashboardKpi,
  kbCandidateReview,
  kbCandidatesList,
  outreachSendTest,
  redialList,
} from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** GET /api/inquiry-v2/crm — Fetch CRM leads, redial queue, outreach logs, KB candidates, or dashboard KPIs. */
export async function GET(req: Request) {
  const url = new URL(req.url);
  const view = url.searchParams.get("view") ?? "overview";

  try {
    if (view === "kpi") {
      const dir = url.searchParams.get("direction") === "inbound" ? "inbound" : "outbound";
      const out = await dashboardKpi({ direction: dir });
      return Response.json(out);
    }

    if (view === "report") {
      return Response.json(await crmReport());
    }
    if (view === "filters") {
      return Response.json(await crmFilterList());
    }
    if (view === "follow_logs") {
      const phone = url.searchParams.get("phone") ?? "";
      return Response.json(await crmFollowLogs({ phone }));
    }

    const grade = url.searchParams.get("grade") ?? undefined;
    const tag = url.searchParams.get("tag") ?? undefined;
    const search = url.searchParams.get("search") ?? undefined;

    const [crmOut, redialOut, kbOut] = await Promise.all([
      crmList({ grade, tag, search }),
      redialList(),
      kbCandidatesList(),
    ]);

    return Response.json({
      ok: true,
      leads: crmOut.leads,
      blacklist: crmOut.blacklist,
      outreach_logs: crmOut.outreach_logs,
      redial_jobs: redialOut.jobs,
      kb_candidates: kbOut.candidates,
    });
  } catch (err) {
    return Response.json(
      { ok: false, error: "crm_load_failed", detail: String(err) },
      { status: 502 },
    );
  }
}

/** POST /api/inquiry-v2/crm — Actions: import | blacklist_toggle | outreach_test | kb_review. */
export async function POST(req: Request) {
  let body: Record<string, unknown>;
  try {
    body = (await req.json()) as Record<string, unknown>;
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }

  const action = String(body.action ?? "").trim();

  try {
    if (action === "filter_run") {
      return Response.json(
        await crmFilterRun({
          spec: (body.spec ?? undefined) as never,
          filter_id: body.filter_id ? String(body.filter_id) : undefined,
        }),
      );
    }
    if (action === "filter_save") {
      return Response.json(
        await crmFilterSave({ name: String(body.name ?? ""), spec: (body.spec ?? {}) as never }),
      );
    }
    if (action === "stage_update") {
      return Response.json(
        await crmStageUpdate({
          phone: String(body.phone ?? ""),
          to_stage: String(body.to_stage ?? ""),
          owner: String(body.owner ?? ""),
          note: String(body.note ?? ""),
        }),
      );
    }
    if (action === "push_to_campaign") {
      const phones = Array.isArray(body.phones) ? body.phones.map(String) : [];
      return Response.json(
        await crmPushToCampaign({ campaign_id: String(body.campaign_id ?? ""), phones }),
      );
    }
    if (action === "import") {
      const rows = Array.isArray(body.rows) ? (body.rows as Array<Record<string, unknown>>) : [];
      if (rows.length === 0) {
        return Response.json({ ok: false, error: "rows_required" }, { status: 400 });
      }
      return Response.json(await crmImport({ rows }));
    }

    if (action === "blacklist_toggle") {
      const phone = String(body.phone ?? "").trim();
      if (!phone) {
        return Response.json({ ok: false, error: "phone_required" }, { status: 400 });
      }
      return Response.json(
        await crmBlacklistToggle({
          phone,
          blocked: Boolean(body.blocked),
          reason: String(body.reason ?? ""),
        }),
      );
    }

    if (action === "outreach_test") {
      const event = String(body.event ?? "A_intent").trim();
      const payload = (body.payload ?? {}) as Record<string, unknown>;
      return Response.json(await outreachSendTest({ event, payload }));
    }

    if (action === "kb_review") {
      const candidateId = String(body.candidate_id ?? "").trim();
      const reviewAction = body.review_action === "approve" ? "approve" : body.review_action === "reject" ? "reject" : null;
      if (!candidateId || !reviewAction) {
        return Response.json({ ok: false, error: "candidate_id_and_review_action_required" }, { status: 400 });
      }
      return Response.json(await kbCandidateReview({ candidate_id: candidateId, action: reviewAction }));
    }

    return Response.json({ ok: false, error: `unknown_action:${action}` }, { status: 400 });
  } catch (err) {
    return Response.json(
      { ok: false, error: "crm_action_failed", detail: String(err) },
      { status: 400 },
    );
  }
}
