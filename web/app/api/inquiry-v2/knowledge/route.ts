import {
  kbBaseDelete,
  kbBaseSave,
  kbItemAddDoc,
  kbItemAddQa,
  kbItemDelete,
  kbList,
  kbSearch,
  promptTemplatesDelete,
  promptTemplatesList,
  promptTemplatesSave,
} from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** GET /api/inquiry-v2/knowledge — List KBs/items, search KB, or list prompt templates. */
export async function GET(req: Request) {
  const url = new URL(req.url);
  const view = url.searchParams.get("view") ?? "list";

  try {
    if (view === "search") {
      const query = url.searchParams.get("q") ?? "";
      const kbId = url.searchParams.get("kb_id") ?? undefined;
      return Response.json(await kbSearch({ query, kb_id: kbId }));
    }
    if (view === "templates") {
      const category = url.searchParams.get("category") ?? undefined;
      return Response.json(await promptTemplatesList({ category }));
    }
    const kbId = url.searchParams.get("kb_id") ?? undefined;
    const [kbOut, tplOut] = await Promise.all([
      kbList(kbId ? { kb_id: kbId } : undefined),
      promptTemplatesList(),
    ]);
    return Response.json({
      ok: true,
      bases: kbOut.bases,
      items: kbOut.items,
      templates: tplOut.templates,
    });
  } catch (err) {
    return Response.json(
      { ok: false, error: "knowledge_load_failed", detail: String(err) },
      { status: 502 },
    );
  }
}

/** POST /api/inquiry-v2/knowledge — Save/delete KB, QA, doc chunks, or prompt templates. */
export async function POST(req: Request) {
  let body: Record<string, unknown>;
  try {
    body = (await req.json()) as Record<string, unknown>;
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }

  const action = String(body.action ?? "").trim();

  try {
    if (action === "base_save") {
      return Response.json(
        await kbBaseSave({
          kb_id: body.kb_id ? String(body.kb_id) : undefined,
          name: String(body.name ?? ""),
          description: String(body.description ?? ""),
        }),
      );
    }
    if (action === "base_delete") {
      return Response.json(await kbBaseDelete({ kb_id: String(body.kb_id ?? "") }));
    }
    if (action === "add_qa") {
      return Response.json(
        await kbItemAddQa({
          kb_id: String(body.kb_id ?? ""),
          question: String(body.question ?? ""),
          answer: String(body.answer ?? ""),
        }),
      );
    }
    if (action === "add_doc") {
      return Response.json(
        await kbItemAddDoc({
          kb_id: String(body.kb_id ?? ""),
          title: String(body.title ?? ""),
          content: String(body.content ?? ""),
        }),
      );
    }
    if (action === "item_delete") {
      return Response.json(await kbItemDelete({ item_id: String(body.item_id ?? "") }));
    }
    if (action === "template_save") {
      return Response.json(
        await promptTemplatesSave({
          template_id: body.template_id ? String(body.template_id) : undefined,
          name: String(body.name ?? ""),
          category: String(body.category ?? "outbound"),
          description: String(body.description ?? ""),
          content: String(body.content ?? ""),
        }),
      );
    }
    if (action === "template_delete") {
      return Response.json(
        await promptTemplatesDelete({ template_id: String(body.template_id ?? "") }),
      );
    }

    return Response.json({ ok: false, error: `unknown_action:${action}` }, { status: 400 });
  } catch (err) {
    return Response.json(
      { ok: false, error: "knowledge_action_failed", detail: String(err) },
      { status: 400 },
    );
  }
}
