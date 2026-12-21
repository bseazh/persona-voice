import { NextResponse } from "next/server";

import { runDriver } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

type ProfileEntry = {
  profile_id: string;
  label: string;
  spec: Record<string, unknown>;
};

/**
 * GET /api/inquiry-v2/profiles
 * Returns all backend inquiry profiles from services/task/profiles/*.json
 * so the frontend never drifts from the real GoalManager/CallTaskSpec source.
 */
export async function GET() {
  try {
    const out = await runDriver<{ ok: boolean; profiles: ProfileEntry[] }>("profiles", {});
    return NextResponse.json(
      { ok: true, profiles: Array.isArray(out.profiles) ? out.profiles : [] },
      { headers: { "Cache-Control": "no-store" } },
    );
  } catch (err) {
    return NextResponse.json(
      { ok: false, error: "profiles_load_failed", detail: String(err) },
      { status: 503 },
    );
  }
}
