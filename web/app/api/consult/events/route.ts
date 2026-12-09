import { NextRequest, NextResponse } from "next/server";

import { authenticate, db, initDB } from "@/lib/consultation";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * 阶段 6.3：旧工作台下线后，/api/consult 只保留还有消费方的两个只读端点：
 *  - events：scripts/dial-v2-selftest.py（runbook 自测拨号）读通话事件时间线；
 *  - 其余旧工作台能力（登录已迁 /api/inquiry-v2/login，任务卡/大纲/报告/演练等）已删除。
 */

export async function GET(req: NextRequest) {
  try {
    await initDB();
    await authenticate(req);
    const id = req.nextUrl.searchParams.get("id") || "";
    if (!/^[0-9a-f-]{36}$/.test(id))
      return NextResponse.json({ error: "会话编号无效" }, { status: 400 });
    const rows = await db.query(
      "SELECT seq,kind,payload,created_at FROM consult_events WHERE session_id=$1 ORDER BY seq",
      [id],
    );
    return NextResponse.json(rows.rows, {
      headers: { "Cache-Control": "no-store" },
    });
  } catch {
    return NextResponse.json({ error: "服务暂不可用" }, { status: 503 });
  }
}
