import { stat } from "node:fs/promises";
import path from "node:path";
import { NextRequest, NextResponse } from "next/server";

import { authenticate, db, DURATION_SQL, initDB, UserError } from "@/lib/consultation";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const DEFAULT_MONITOR_DIR = "/var/spool/asterisk/monitor";

function monitorDir(): string {
  return process.env.ASTERISK_MONITOR_DIR || DEFAULT_MONITOR_DIR;
}

async function recordingInfo(callId: string): Promise<{ available: boolean; size: number | null; url: string | null }> {
  const filePath = path.join(monitorDir(), `${callId}.wav`);
  try {
    const info = await stat(filePath);
    if (info.isFile() && info.size > 44) {
      return {
        available: true,
        size: info.size,
        url: `/api/inquiry-v2/calls/${encodeURIComponent(callId)}/recording`,
      };
    }
  } catch {
    // Recording may not exist yet or process may lack read permission.
  }
  return { available: false, size: null, url: null };
}

function extractSummary(template: unknown, resultPayload: unknown): {
  profile_id: string | null;
  supplier_name: string | null;
  recommended_model: string | null;
  price: string | null;
  stock: string | null;
  invoice: string | null;
  contact: string | null;
  outcome: string | null;
  hangup_reason: string | null;
} {
  const tpl = (template || {}) as {
    call_task_spec?: {
      profile_id?: unknown;
      supplier?: { name?: unknown };
    };
  };
  const profileId =
    typeof tpl.call_task_spec?.profile_id === "string" ? tpl.call_task_spec.profile_id : null;
  const supplierName =
    typeof tpl.call_task_spec?.supplier?.name === "string"
      ? tpl.call_task_spec.supplier.name
      : null;

  const cr = ((resultPayload as { call_result?: Record<string, unknown> } | null)?.call_result ||
    null) as {
    call_outcome?: unknown;
    hangup_reason?: unknown;
    offers?: Array<Record<string, unknown>>;
    unresolved_goals?: Array<Record<string, unknown>>;
    raw_fields?: Record<string, unknown>;
    notes?: unknown;
  } | null;

  const firstOffer = Array.isArray(cr?.offers) && cr.offers.length > 0 ? cr.offers[0] : null;
  const offerNotes = firstOffer?.notes && typeof firstOffer.notes === "object"
    ? (firstOffer.notes as Record<string, unknown>)
    : null;

  const pickStr = (...candidates: unknown[]): string | null => {
    for (const c of candidates) {
      if (typeof c === "string" && c.trim()) return c.trim();
      if (typeof c === "number" && Number.isFinite(c)) return String(c);
      if (typeof c === "boolean") return c ? "是" : "否";
    }
    return null;
  };

  return {
    profile_id: profileId,
    supplier_name: supplierName,
    recommended_model: pickStr(
      firstOffer?.recommended_model,
      firstOffer?.model,
      offerNotes?.recommended_model,
      firstOffer?.label,
    ),
    price: pickStr(
      firstOffer?.unit_price,
      firstOffer?.price,
      firstOffer?.monthly_rent,
      offerNotes?.unit_price,
    ),
    stock: pickStr(
      firstOffer?.stock_status,
      firstOffer?.stock,
      offerNotes?.stock_status,
    ),
    invoice: pickStr(
      firstOffer?.invoice_support,
      offerNotes?.invoice_support,
      firstOffer?.invoice,
    ),
    contact: pickStr(
      offerNotes?.written_quote_contact,
      firstOffer?.contact,
    ),
    outcome: pickStr(cr?.call_outcome),
    hangup_reason: pickStr(cr?.hangup_reason),
  };
}

/**
 * GET /api/inquiry-v2/calls?limit=50
 * Lists recent real-phone sessions with recording availability, message count,
 * and structured summary fields for the /consult-v2/calls workbench.
 */
export async function GET(req: NextRequest) {
  try {
    await initDB();
    await authenticate(req);

    const rawLimit = Number(req.nextUrl.searchParams.get("limit") || "50");
    const limit = Number.isFinite(rawLimit) ? Math.min(Math.max(Math.trunc(rawLimit), 1), 200) : 50;

    const rows = (
      await db.query(
        `SELECT s.id, s.title, s.mode, s.status, s.voice_state, s.phone_number,
                s.reason, s.created_at, s.ended_at, s.template, ${DURATION_SQL},
                (SELECT count(*)::int FROM consult_messages m WHERE m.session_id = s.id) AS message_count,
                (SELECT e.payload FROM consult_events e
                  WHERE e.session_id = s.id AND e.kind = 'voice.v2_call_result'
                  ORDER BY e.seq DESC LIMIT 1) AS call_result_event
         FROM consult_sessions s
         WHERE s.mode = 'phone'
         ORDER BY s.created_at DESC
         LIMIT $1`,
        [limit],
      )
    ).rows;

    const calls = await Promise.all(
      rows.map(async (row) => {
        const recording = await recordingInfo(row.id);
        const summary = extractSummary(row.template, row.call_result_event);
        return {
          id: row.id as string,
          title: String(row.title || ""),
          status: String(row.status || ""),
          voice_state: (row.voice_state ?? null) as string | null,
          phone_number: (row.phone_number ?? null) as string | null,
          reason: (row.reason ?? null) as string | null,
          created_at: row.created_at instanceof Date ? row.created_at.toISOString() : String(row.created_at || ""),
          ended_at:
            row.ended_at == null
              ? null
              : row.ended_at instanceof Date
                ? row.ended_at.toISOString()
                : String(row.ended_at),
          duration_ms:
            row.duration_ms == null || Number.isNaN(Number(row.duration_ms))
              ? null
              : Number(row.duration_ms),
          message_count: Number(row.message_count || 0),
          recording,
          summary,
        };
      }),
    );

    return NextResponse.json(
      { ok: true, calls },
      { headers: { "Cache-Control": "no-store" } },
    );
  } catch (err) {
    if (err instanceof UserError) {
      return NextResponse.json({ ok: false, error: err.message }, { status: err.status });
    }
    return NextResponse.json(
      { ok: false, error: "calls_list_failed", detail: String(err) },
      { status: 503 },
    );
  }
}
