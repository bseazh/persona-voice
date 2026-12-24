/**
 * Pure helper functions shared by ConsoleShell, /consult-v2/home, and /consult-v2/crm.
 * Zero React/DOM dependencies so node:test can verify them directly.
 */

export interface ConsoleNavItem {
  id: string;
  label: string;
  href: string;
  icon: string;
}

export interface DashboardKpiInput {
  direction?: "outbound" | "inbound";
  connected_count?: number;
  avg_duration_s?: number;
  active_agents?: number;
  grades?: Partial<Record<"A" | "B" | "C" | "D" | "E" | "F", number>>;
}

export interface DashboardKpiCard {
  key: string;
  label: string;
  value: string;
  hint: string;
  tone: "primary" | "A" | "B" | "C" | "D" | "E" | "F";
}

export interface ParsedLeadRow {
  phone: string;
  name: string;
  company: string;
  notes: string;
}

export function buildConsoleNavItems(): ConsoleNavItem[] {
  return [
    { id: "home", label: "工作台首页", href: "/consult-v2", icon: "⌂" },
    { id: "agents", label: "智能体", href: "/consult-v2/agents", icon: "▤" },
    { id: "phone", label: "电话测试", href: "/consult-v2/phone", icon: "☎" },
    { id: "calls", label: "通话记录", href: "/consult-v2/calls", icon: "◔" },
    { id: "eval", label: "对比质检", href: "/consult-v2/eval", icon: "◈" },
    { id: "skills", label: "技能市场", href: "/consult-v2/skills", icon: "✦" },
    { id: "crm", label: "公海触达", href: "/consult-v2/crm", icon: "◎" },
  ];
}

function safeInt(v: unknown): number {
  const n = Number(v);
  return Number.isFinite(n) && n >= 0 ? Math.trunc(n) : 0;
}

function safeDurationLabel(v: unknown): string {
  const n = Number(v);
  if (!Number.isFinite(n) || n <= 0) return "--";
  return `${n.toFixed(1)}s`;
}

export function buildDashboardKpiCards(kpi: DashboardKpiInput | null | undefined): DashboardKpiCard[] {
  const grades = kpi?.grades ?? {};
  return [
    {
      key: "connected",
      label: "总接通",
      value: String(safeInt(kpi?.connected_count)),
      hint: "已接通线索数",
      tone: "primary",
    },
    {
      key: "avg_duration",
      label: "平均通话时长",
      value: safeDurationLabel(kpi?.avg_duration_s),
      hint: "有效通话均值",
      tone: "primary",
    },
    {
      key: "active_agents",
      label: "在岗数量",
      value: String(safeInt(kpi?.active_agents)),
      hint: "已保存任务数",
      tone: "primary",
    },
    { key: "grade_A", label: "A级意向", value: String(safeInt(grades.A)), hint: "明确报价/加微", tone: "A" },
    { key: "grade_B", label: "B级意向", value: String(safeInt(grades.B)), hint: "可跟进确认", tone: "B" },
    { key: "grade_C", label: "C级意向", value: String(safeInt(grades.C)), hint: "一般接触", tone: "C" },
    { key: "grade_D", label: "D级意向", value: String(safeInt(grades.D)), hint: "待定时重呼", tone: "D" },
    { key: "grade_E", label: "E级意向", value: String(safeInt(grades.E)), hint: "无意向/拒绝", tone: "E" },
    { key: "grade_F", label: "F级意向", value: String(safeInt(grades.F)), hint: "错号/小助理", tone: "F" },
  ];
}

export function normalizePhoneClient(raw: string): string {
  const digits = String(raw ?? "").replace(/\D+/g, "");
  if (digits.startsWith("0086") && digits.length > 11) {
    return digits.slice(4);
  }
  if (digits.startsWith("86") && digits.length === 13) {
    return digits.slice(2);
  }
  return digits;
}

export function parseLeadsCsv(raw: string): ParsedLeadRow[] {
  const lines = String(raw ?? "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
  const rows: ParsedLeadRow[] = [];
  for (const line of lines) {
    const parts = line.split(/[,，]/).map((p) => p.trim());
    const phone = normalizePhoneClient(parts[0] ?? "");
    if (!phone) continue;
    rows.push({
      phone,
      name: parts[1] ?? "",
      company: parts[2] ?? "",
      notes: parts[3] ?? "",
    });
  }
  return rows;
}

export function buildCrmFilterQuery(params: {
  grade?: string;
  tag?: string;
  search?: string;
}): string {
  const qs = new URLSearchParams();
  if (params.grade && params.grade.trim()) qs.set("grade", params.grade.trim());
  if (params.tag && params.tag.trim()) qs.set("tag", params.tag.trim());
  if (params.search && params.search.trim()) qs.set("search", params.search.trim());
  return qs.toString();
}

export function buildKbReviewPayload(candidateId: string, action: "approve" | "reject") {
  return {
    action: "kb_review" as const,
    candidate_id: candidateId,
    review_action: action,
  };
}
