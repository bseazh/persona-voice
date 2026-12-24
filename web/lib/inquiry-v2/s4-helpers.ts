/**
 * Pure erasable TypeScript helpers for CCGPT S4 CRM pages:
 * /consult-v2/crm/pool, /consult-v2/crm/leads, /consult-v2/crm/report.
 */

export interface FilterSpec {
  include: Record<string, string[]>;
  exclude: Record<string, string[]>;
}

export interface FilterFormInput {
  includeTags?: string;
  includeRegion?: string;
  includeCarrier?: string;
  includeIndustry?: string;
  includeGrade?: string[];
  excludeTags?: string;
  excludeGrade?: string[];
  excludeRegion?: string;
}

function splitCsv(raw: string | undefined): string[] {
  return String(raw ?? "")
    .split(/[,，]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export function buildFilterSpec(input: FilterFormInput): FilterSpec {
  const include: Record<string, string[]> = {};
  const exclude: Record<string, string[]> = {};
  const put = (target: Record<string, string[]>, key: string, values: string[]) => {
    if (values.length > 0) target[key] = values;
  };
  put(include, "tags", splitCsv(input.includeTags));
  put(include, "region", splitCsv(input.includeRegion));
  put(include, "carrier", splitCsv(input.includeCarrier));
  put(include, "industry", splitCsv(input.includeIndustry));
  put(include, "grade", input.includeGrade ?? []);
  put(exclude, "tags", splitCsv(input.excludeTags));
  put(exclude, "region", splitCsv(input.excludeRegion));
  put(exclude, "grade", input.excludeGrade ?? []);
  return { include, exclude };
}

const FIELD_LABELS: Record<string, string> = {
  tags: "标签",
  region: "地区",
  carrier: "运营商",
  industry: "行业",
  grade: "意向",
  stage: "阶段",
  owner: "负责人",
  group_id: "分组",
};

function describeBlock(block: Record<string, string[]>): string {
  return Object.entries(block)
    .map(([k, v]) => `${FIELD_LABELS[k] ?? k}=${v.join("/")}`)
    .join(" · ");
}

export function summarizeFilterSpec(spec: Partial<FilterSpec>): string {
  const inc = describeBlock(spec.include ?? {});
  const exc = describeBlock(spec.exclude ?? {});
  const parts: string[] = [];
  if (inc) parts.push(`包含 ${inc}`);
  if (exc) parts.push(`不包含 ${exc}`);
  return parts.length > 0 ? parts.join("；") : "无筛选条件";
}

export interface StageAction {
  to: string;
  label: string;
}

const STAGE_FLOW: Record<string, StageAction[]> = {
  pool: [{ to: "following", label: "领取并跟进" }],
  following: [
    { to: "quoted", label: "标记已报价" },
    { to: "signed", label: "标记签约" },
    { to: "return_to_pool", label: "退回公海" },
  ],
  quoted: [
    { to: "following", label: "回到跟进中" },
    { to: "signed", label: "标记签约" },
    { to: "return_to_pool", label: "退回公海" },
  ],
  signed: [{ to: "return_to_pool", label: "退回公海" }],
};

export function buildStageActions(stage: string): StageAction[] {
  return STAGE_FLOW[stage] ? [...STAGE_FLOW[stage]] : [];
}

export interface TreeNode {
  group_id: string;
  label: string;
  count: number;
}

export function groupLeadsByTree(leads: Array<{ group_id?: string }>): TreeNode[] {
  const counts = new Map<string, number>();
  for (const l of leads) {
    const gid = l.group_id ?? "";
    counts.set(gid, (counts.get(gid) ?? 0) + 1);
  }
  const named = [...counts.entries()].filter(([g]) => g !== "");
  const nodes: TreeNode[] = named.map(([g, c]) => ({ group_id: g, label: g, count: c }));
  if (counts.has("")) nodes.push({ group_id: "", label: "未分组", count: counts.get("") ?? 0 });
  return nodes;
}

const STAGE_LABELS: Record<string, string> = {
  pool: "公海",
  following: "跟进中",
  quoted: "已报价",
  signed: "签约",
};

export function stageLabel(stage: string): string {
  return STAGE_LABELS[stage] ?? stage;
}

export interface FunnelSvgRow {
  stage: string;
  label: string;
  count: number;
  rate: number;
  width: number;
  y: number;
}

export function buildFunnelSvgRows(
  funnel: Array<{ stage: string; count: number; rate: number }>,
  maxWidth: number,
  rowHeight = 44,
): FunnelSvgRow[] {
  const top = Math.max(...funnel.map((f) => Number(f.count) || 0), 0);
  return funnel.map((f, i) => {
    const count = Number(f.count) || 0;
    const width = top > 0 ? Math.round((count / top) * maxWidth) : 0;
    return {
      stage: f.stage,
      label: stageLabel(f.stage),
      count,
      rate: Number.isFinite(f.rate) ? f.rate : 0,
      width,
      y: i * rowHeight,
    };
  });
}
