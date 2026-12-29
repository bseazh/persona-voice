import { event, initDB } from "@/lib/consultation";
import { qaAnalyze, type IntentGrade } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const VALID_GRADES = new Set(["A", "B", "C", "D", "E", "F"]);
const UUID_RE = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

/** POST /api/inquiry-v2/qa — Customer-only A-F QA report + 5-dimension radar CallScore. */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const {
    call_id,
    session_id,
    turns,
    duration_s,
    pre_disposition,
    extraction_schema,
    default_grade,
    result,
    save,
  } = (body ?? {}) as {
    call_id?: unknown;
    session_id?: unknown;
    turns?: unknown;
    duration_s?: unknown;
    pre_disposition?: unknown;
    extraction_schema?: unknown;
    default_grade?: unknown;
    result?: unknown;
    save?: unknown;
  };

  if (typeof call_id !== "string" || !call_id.trim()) {
    return Response.json({ ok: false, error: "call_id_required" }, { status: 400 });
  }
  if (!Array.isArray(turns)) {
    return Response.json({ ok: false, error: "turns_required" }, { status: 400 });
  }
  if (typeof duration_s !== "number" || !Number.isFinite(duration_s) || duration_s < 0) {
    return Response.json({ ok: false, error: "duration_s_required" }, { status: 400 });
  }
  if (
    pre_disposition !== undefined &&
    pre_disposition !== null &&
    typeof pre_disposition !== "string"
  ) {
    return Response.json({ ok: false, error: "invalid_pre_disposition" }, { status: 400 });
  }
  if (
    extraction_schema !== undefined &&
    extraction_schema !== null &&
    (typeof extraction_schema !== "object" || Array.isArray(extraction_schema))
  ) {
    return Response.json({ ok: false, error: "invalid_extraction_schema" }, { status: 400 });
  }
  if (
    default_grade !== undefined &&
    (typeof default_grade !== "string" || !VALID_GRADES.has(default_grade.toUpperCase()))
  ) {
    return Response.json({ ok: false, error: "invalid_default_grade" }, { status: 400 });
  }
  if (
    result !== undefined &&
    (typeof result !== "object" || result === null || Array.isArray(result))
  ) {
    return Response.json({ ok: false, error: "invalid_result" }, { status: 400 });
  }

  try {
    const out = await qaAnalyze({
      call_id: call_id.trim(),
      turns: turns as Array<Record<string, unknown>>,
      duration_s,
      pre_disposition: (pre_disposition as string | null | undefined) ?? undefined,
      extraction_schema:
        (extraction_schema as Record<string, string> | null | undefined) ?? undefined,
      default_grade:
        typeof default_grade === "string"
          ? (default_grade.toUpperCase() as IntentGrade)
          : undefined,
      result: (result as Record<string, unknown> | undefined) ?? undefined,
      save: Boolean(save),
    });

    const targetSessionId =
      typeof session_id === "string" && session_id.trim()
        ? session_id.trim()
        : Boolean(save) && UUID_RE.test(call_id.trim())
          ? call_id.trim()
          : null;
    if (out?.ok && targetSessionId) {
      try {
        await initDB();
        await event(targetSessionId, "voice.qa_retry_completed", {
          qa_status: "completed",
          qa_report: out.qa_report ?? null,
          score: out.score ?? null,
        });
      } catch {
        // Missing/unreachable PG in offline tests must never break QA responses.
      }
    }

    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "qa_analyze_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
