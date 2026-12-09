import { NextRequest } from "next/server";

import { authenticate, UserError } from "@/lib/consultation";
import { taskQueueNext } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * GET /api/inquiry-v2/queue/next?task_id=<任务编号>
 * FR-014 · 服务端任务队列：返回这一单「下一家待拨打的供应商」。
 * 优先 SQLite 会话队列（pending -> callback），名单里还没排进
 * SQLite 的供应商从 spec 名单推导。页面刷新后进度以这里为准。
 */
export async function GET(req: NextRequest) {
  const url = new URL(req.url);
  const taskId = (url.searchParams.get("task_id") || "").trim();
  if (!taskId) {
    return Response.json({ ok: false, error: "task_id_required" }, { status: 400 });
  }
  try {
    await authenticate(req);
    const out = await taskQueueNext({ task_id: taskId });
    return Response.json(out, { headers: { "Cache-Control": "no-store" } });
  } catch (err) {
    if (err instanceof UserError) {
      return Response.json({ ok: false, error: err.message }, { status: err.status });
    }
    return Response.json(
      { ok: false, error: "queue_next_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
