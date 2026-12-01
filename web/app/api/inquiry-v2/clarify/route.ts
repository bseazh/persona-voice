import { clarify } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** POST /api/inquiry-v2/clarify — merge one round of clarification answers into the intake. */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const { result, answers, follow_up_text, edited_fields } = (body ?? {}) as {
    result?: unknown;
    answers?: unknown;
    follow_up_text?: unknown;
    edited_fields?: unknown;
  };
  if (typeof result !== "object" || result === null) {
    return Response.json({ ok: false, error: "result_required" }, { status: 400 });
  }
  if (typeof answers !== "object" || answers === null) {
    return Response.json({ ok: false, error: "answers_required" }, { status: 400 });
  }
  const normalizedAnswers: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(answers as Record<string, unknown>)) {
    if (Array.isArray(v)) {
      normalizedAnswers[k] = v.map((item) => (typeof item === "number" ? item : String(item)));
    } else if (typeof v === "number" || typeof v === "boolean") {
      normalizedAnswers[k] = v;
    } else if (v !== undefined && v !== null) {
      normalizedAnswers[k] = String(v);
    }
  }
  const validEditedFields =
    Array.isArray(edited_fields) || (typeof edited_fields === "object" && edited_fields !== null)
      ? (edited_fields as Record<string, unknown> | unknown[])
      : undefined;
  try {
    const out = await clarify({
      result,
      answers: normalizedAnswers,
      follow_up_text: typeof follow_up_text === "string" ? follow_up_text : undefined,
      edited_fields: validEditedFields,
    });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "clarify_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
