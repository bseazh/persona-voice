import { NextRequest, NextResponse } from "next/server";

import { authenticate, initDB, UserError } from "@/lib/consultation";
import { phoneReadiness } from "@/lib/phone";
import { parseV2Whitelist } from "@/lib/inquiry-v2/phone-guardrails";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * GET /api/inquiry-v2/phone/readiness
 * Requires existing /consult admin cookie. Reports live SIM gateway & Asterisk readiness.
 */
export async function GET(req: NextRequest) {
  try {
    await initDB();
    await authenticate(req);
    const readiness = await phoneReadiness("pipeline-minimax");
    return NextResponse.json(
      {
        ok: true,
        whitelist: parseV2Whitelist(process.env.INQUIRY_V2_PHONE_WHITELIST),
        ...readiness,
      },
      { headers: { "Cache-Control": "no-store" } },
    );
  } catch (err) {
    if (err instanceof UserError) {
      return NextResponse.json({ ok: false, error: err.message }, { status: err.status });
    }
    return NextResponse.json(
      { ok: false, error: "phone_readiness_unavailable", detail: String(err) },
      { status: 503 },
    );
  }
}
