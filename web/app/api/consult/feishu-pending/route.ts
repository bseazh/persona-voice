import { NextRequest, NextResponse } from "next/server";

import {
  authenticate,
  db,
  DURATION_SQL,
  exportMarkdown,
  feishuSyncMap,
  initDB,
  sessionSummary,
  sessionTemplate,
} from "@/lib/consultation";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * 给同步脚本用：还没写进飞书的、已出回传的询价电话，连同两份文件的正文。
 * 阶段 6.3 从旧 [...path] 路由原样迁出，行为不变。
 */
export async function GET(req: NextRequest) {
  try {
    await initDB();
    await authenticate(req);
    const sync = await feishuSyncMap();
    const all = req.nextUrl.searchParams.get("all") === "1";
    const rows = await db.query(
      `SELECT s.id,s.template,s.report,s.status,s.report_status,s.mode,s.phone_number,s.created_at,s.ended_at,s.reason,${DURATION_SQL} FROM consult_sessions s WHERE s.status='closed' AND s.report_status='ready' ORDER BY s.created_at ASC LIMIT 300`,
    );
    const calls: unknown[] = [];
    for (const r of rows.rows) {
      const tpl = sessionTemplate(r.template);
      if (tpl.kind !== "inquiry" || (!all && sync[r.id])) continue;
      calls.push({
        ...sessionSummary(r, sync),
        reason: r.reason,
        phone_number: r.phone_number || (r.template as { task?: { phone?: string } })?.task?.phone || "",
        report: r.report,
        transcript_md: await exportMarkdown(r.id, "transcript"),
        report_md: await exportMarkdown(r.id, "report"),
      });
    }
    return NextResponse.json({ calls }, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return NextResponse.json({ error: "服务暂不可用" }, { status: 503 });
  }
}
