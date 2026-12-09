import { NextRequest, NextResponse } from "next/server";

import { authenticate, checkOrigin, db, hash, UserError } from "@/lib/consultation";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const json = (data: unknown, status = 200) =>
  NextResponse.json(data, { status, headers: { "Cache-Control": "no-store" } });

function failure(e: unknown) {
  const userErr = e instanceof UserError;
  return json(
    { error: userErr ? e.message : "服务暂不可用，请稍后重试" },
    userErr ? e.status : 503,
  );
}

/** POST /api/inquiry-v2/login/logout → 注销当前会话（删 consult_auth 记录并清 cookie）。 */
export async function POST(req: NextRequest) {
  try {
    checkOrigin(req);
    await authenticate(req);
    await db.query("DELETE FROM consult_auth WHERE token_hash=$1", [
      hash(req.cookies.get("consultation_session")?.value || ""),
    ]);
    const r = json({ ok: true });
    r.cookies.delete("consultation_session");
    return r;
  } catch (e) {
    return failure(e);
  }
}
