/**
 * Pure TypeScript helpers for CCGPT S2 Workbench UI (/consult-v2/workbench/*).
 * Zero React/Next/DOM imports so node:test runs directly.
 */

export const OUTCOME_14_META: ReadonlyArray<{ key: string; label: string; tone: "success" | "warning" | "danger" | "muted" }> = [
  { key: "waiting", label: "等待呼叫", tone: "muted" },
  { key: "connected", label: "呼叫成功", tone: "success" },
  { key: "carrier_blocked", label: "运营商拦截", tone: "danger" },
  { key: "rejected", label: "拒接", tone: "warning" },
  { key: "no_answer", label: "无应答", tone: "warning" },
  { key: "empty_number", label: "空号", tone: "danger" },
  { key: "powered_off", label: "关机", tone: "muted" },
  { key: "suspended", label: "停机", tone: "danger" },
  { key: "busy", label: "占线", tone: "warning" },
  { key: "incoming_restricted", label: "呼入限制", tone: "danger" },
  { key: "overdue", label: "欠费", tone: "danger" },
  { key: "blacklist", label: "黑名单", tone: "danger" },
  { key: "user_blocked", label: "用户屏蔽", tone: "danger" },
  { key: "assistant", label: "小助理", tone: "warning" },
];

export interface Outcome14Row {
  key: string;
  label: string;
  tone: "success" | "warning" | "danger" | "muted";
  count: number;
  rateLabel: string;
}

export function buildOutcomeMatrix14(
  stats: { total_calls?: number; outcomes?: Record<string, number> } | null | undefined,
): Outcome14Row[] {
  const rawTotal = Number(stats?.total_calls ?? 0);
  const total = Number.isFinite(rawTotal) && rawTotal > 0 ? rawTotal : 0;
  const outcomes = stats?.outcomes ?? {};

  return OUTCOME_14_META.map((meta) => {
    const rawCount = Number(outcomes[meta.key] ?? 0);
    const count = Number.isFinite(rawCount) && rawCount > 0 ? Math.trunc(rawCount) : 0;
    const pct = total > 0 ? (count / total) * 100 : 0;
    return {
      key: meta.key,
      label: meta.label,
      tone: meta.tone,
      count,
      rateLabel: `${pct.toFixed(1)}%`,
    };
  });
}

export interface CampaignDraftValidationInput {
  name: string;
  agent_id: string;
  agentStatus?: "draft" | "published";
  startImmediately?: boolean;
}

export function validateCampaignDraft(
  input: CampaignDraftValidationInput,
): { ok: true } | { ok: false; error: string } {
  if (!(input.name ?? "").trim()) {
    return { ok: false, error: "campaign_name_required" };
  }
  if (!(input.agent_id ?? "").trim()) {
    return { ok: false, error: "agent_id_required" };
  }
  if (input.startImmediately && input.agentStatus !== "published") {
    return { ok: false, error: "agent_not_published" };
  }
  return { ok: true };
}

function parseHhmmToMinutes(hhmm: string): number {
  const match = /^(\d{1,2}):(\d{2})$/.exec(hhmm.trim());
  if (!match) {
    throw new Error(`Invalid time format: ${hhmm}`);
  }
  const hh = Number(match[1]);
  const mm = Number(match[2]);
  if (hh < 0 || hh > 23 || mm < 0 || mm > 59) {
    throw new Error(`Time out of range: ${hhmm}`);
  }
  return hh * 60 + mm;
}

export function normalizeCallTimeWindows(raw: string): string[] {
  const parts = (raw ?? "")
    .split(/[,，\n]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  const out: string[] = [];
  for (const part of parts) {
    const segs = part.split("-");
    if (segs.length !== 2) {
      throw new Error(`Invalid window: ${part}`);
    }
    const startMin = parseHhmmToMinutes(segs[0]);
    const endMin = parseHhmmToMinutes(segs[1]);
    if (startMin >= endMin) {
      throw new Error(`Window start must be before end: ${part}`);
    }
    const fmt = (m: number) =>
      `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
    out.push(`${fmt(startMin)}-${fmt(endMin)}`);
  }
  return out;
}
