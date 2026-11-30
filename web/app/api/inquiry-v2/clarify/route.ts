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
  const { result, answers, follow_up_text } = (body ?? {}) as {
    result?: unknown;
    answers?: unknown;
    follow_up_text?: unknown;
  };
  if (typeof result !== "object" || result === null) {
    return Response.json({ ok: false, error: "result_required" }, { status: 400 });
  }
  if (typeof answers !== "object" || answers === null) {
    return Response.json({ ok: false, error: "answers_required" }, { status: 400 });
  }
  try {
    const out = await clarify({
      result,
      answers: Object.fromEntries(
        Object.entries(answers as Record<string, unknown>).map(([k, v]) => [k, String(v)]),
      ),
      follow_up_text: typeof follow_up_text === "string" ? follow_up_text : undefined,
    });
    return Response.json(out);
  } catch (err) {
    return Response.json(
      { ok: false, error: "clarify_failed", detail: String(err) },
      { status: 502 },
    );
  }
}
