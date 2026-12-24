import {
  skillsCatalog,
  skillsList,
  skillsSave,
  type SkillGroupRecord,
  type SkillItemRecord,
} from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** GET /api/inquiry-v2/skills — Load 22x34 catalog, 8 defaults, and persisted groups/items. */
export async function GET(req: Request) {
  const url = new URL(req.url);
  const groupId = url.searchParams.get("group_id") ?? undefined;

  try {
    const [catalogOut, listOut] = await Promise.all([
      skillsCatalog(),
      skillsList(groupId ? { group_id: groupId } : undefined),
    ]);
    return Response.json({
      ok: true,
      catalog: catalogOut.catalog,
      default_skills: catalogOut.default_skills,
      groups: listOut.groups,
      items: listOut.items,
    });
  } catch (err) {
    return Response.json(
      { ok: false, error: "skills_load_failed", detail: String(err) },
      { status: 502 },
    );
  }
}

/** POST /api/inquiry-v2/skills — Persist a skill group and/or validated skill item. */
export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }

  const payload = (body ?? {}) as Record<string, unknown>;
  const group = payload.group as (Partial<SkillGroupRecord> & { group_id: string }) | undefined;
  const item = payload.item as SkillItemRecord | undefined;

  if (!group && !item) {
    return Response.json({ ok: false, error: "group_or_item_required" }, { status: 400 });
  }

  try {
    const saved = await skillsSave({ group, item });
    return Response.json(saved);
  } catch (err) {
    return Response.json(
      { ok: false, error: "skills_save_failed", detail: String(err) },
      { status: 400 },
    );
  }
}
