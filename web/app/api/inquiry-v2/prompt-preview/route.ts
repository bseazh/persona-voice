import type { NextRequest } from "next/server";
import { authenticate } from "@/lib/consultation";
import { promptPreview } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/**
 * POST /api/inquiry-v2/prompt-preview — buyer-talk 4.10（B8）。
 * 配置台预览改由电话用的同一份 Python 代码渲染（build_chat_brain_prompt），
 * 本接口只转发 task 给 driver 的 0-token `prompt-preview` 命令，不调模型、不花钱。
 * 需要 /consult 登录 cookie（与同级接口一致）。
 */
export async function POST(req: NextRequest) {
  await authenticate(req);
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { task } = (body ?? {}) as { task?: unknown };
  if (typeof task !== "object" || task === null) {
    return Response.json({ ok: false, error: "task_required" }, { status: 400 });
  }
  try {
    const out = await promptPreview({ task });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "prompt_preview_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
