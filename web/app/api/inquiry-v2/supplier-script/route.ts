import { supplierScript } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** POST /api/inquiry-v2/supplier-script — demo lines for the "AI 自动对打" switch. */
export async function POST(req: Request) {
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
    const out = await supplierScript({ task });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "supplier_script_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
