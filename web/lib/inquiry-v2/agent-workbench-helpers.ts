/**
 * Pure erasable TypeScript helpers for CCGPT S1 ConsoleShell Mega-Popover,
 * Home KPI cards (outbound 6 / inbound 9), prompt budget, and voice config clamping.
 * Zero React/Next/DOM imports so node:test can execute directly.
 */

export interface MegaNavSubItem {
  label: string;
  href: string;
}

export interface MegaNavGroup {
  id: "home" | "workbench" | "agents" | "crm" | "lines";
  label: string;
  href: string;
  placement?: "main" | "footer";
  subItems: MegaNavSubItem[];
}

export interface MinimalNavItem {
  id: "personas" | "phone" | "calls";
  label: string;
  href: string;
}

export interface PersonaCardMetaInput {
  agent_id?: string | null;
  name?: string | null;
  status?: string | null;
  system_prompt?: string | null;
}

export interface PersonaCardMeta {
  agentId: string;
  title: string;
  status: "published" | "draft";
  statusLabel: string;
  promptLength: number;
  promptLengthLabel: string;
  editHref: string;
  dialHref: string;
}

export interface HomeKpiInput {
  direction?: "outbound" | "inbound";
  total_calls?: number;
  connected_count?: number;
  connect_rate?: number;
  acquisition_cost?: number;
  avg_duration_s?: number;
  active_agents?: number;
  intent_count?: number;
  grades?: Partial<Record<"A" | "B" | "C" | "D" | "E" | "F", number>>;
}

export interface HomeKpiCard {
  key: string;
  label: string;
  value: string;
  hint: string;
  tone: "primary" | "A" | "B" | "C" | "D" | "E" | "F";
}

export interface PromptBudgetResult {
  chars: number;
  maxChars: number;
  ok: boolean;
  overBy: number;
}

export interface AdvancedVoiceConfigInput {
  max_pause_ms?: number | null;
  interruption_ms?: number | null;
  barge_in_guard_s?: number | null;
  opening_lead_silence_s?: number | null;
  tts_speed?: number | null;
  tts_volume?: number | null;
}

export interface ClampedAdvancedVoiceConfig {
  max_pause_ms: number;
  interruption_ms: number;
  barge_in_guard_s: number;
  opening_lead_silence_s: number;
  tts_speed: number;
  tts_volume: number;
}

export function buildMegaNavGroups(): MegaNavGroup[] {
  return [
    {
      id: "home",
      label: "首页",
      href: "/consult-v2",
      placement: "main",
      subItems: [{ label: "工作台首页", href: "/consult-v2" }],
    },
    {
      id: "workbench",
      label: "工作台",
      href: "/consult-v2/workbench/outbound",
      placement: "main",
      subItems: [
        { label: "外呼任务", href: "/consult-v2/workbench/outbound" },
        { label: "呼出记录", href: "/consult-v2/workbench/records" },
        { label: "统计看板", href: "/consult-v2/workbench/stat" },
        { label: "呼叫设置", href: "/consult-v2/workbench/settings" },
        { label: "风控策略", href: "/consult-v2/workbench/risk" },
        { label: "定时重呼", href: "/consult-v2/workbench/redial" },
        { label: "黑名单", href: "/consult-v2/workbench/blacklist" },
        { label: "推送转接", href: "/consult-v2/workbench/push" },
        { label: "通话记录", href: "/consult-v2/calls" },
        { label: "对比质检", href: "/consult-v2/eval" },
      ],
    },
    {
      id: "agents",
      label: "智能体",
      href: "/consult-v2/agents",
      placement: "main",
      subItems: [
        { label: "智能体列表", href: "/consult-v2/agents" },
        { label: "知识库", href: "/consult-v2/agents/knowledge" },
        { label: "组件库", href: "/consult-v2/agents/tools" },
        { label: "意向标签", href: "/consult-v2/agents/intentions" },
        { label: "技能市场", href: "/consult-v2/skills" },
      ],
    },
    {
      id: "crm",
      label: "CRM",
      href: "/consult-v2/crm",
      placement: "main",
      subItems: [
        { label: "公海与触达", href: "/consult-v2/crm" },
        { label: "数据公海", href: "/consult-v2/crm/pool" },
        { label: "客户管理", href: "/consult-v2/crm/leads" },
        { label: "数据中心", href: "/consult-v2/crm/report" },
      ],
    },
    {
      id: "lines",
      label: "线路·通知",
      href: "/consult-v2/phone",
      placement: "footer",
      subItems: [
        { label: "线路与网关体检", href: "/consult-v2/lines" },
        { label: "真机测试与拨号", href: "/consult-v2/phone" },
      ],
    },
  ];
}

export function buildMinimalNavItems(): MinimalNavItem[] {
  return [
    { id: "personas", label: "我的人设", href: "/consult-v2" },
    { id: "phone", label: "真机拨号", href: "/consult-v2/phone" },
    { id: "calls", label: "通话记录", href: "/consult-v2/calls" },
  ];
}

function matchesPathPrefix(pathname: string, prefix: string): boolean {
  return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

export function isMinimalNavActive(pathname: string, item: MinimalNavItem): boolean {
  if (item.id === "personas") {
    return (
      pathname === "/consult-v2" ||
      pathname === "/consult-v2/" ||
      matchesPathPrefix(pathname, "/consult-v2/home") ||
      matchesPathPrefix(pathname, "/consult-v2/agents")
    );
  }
  return matchesPathPrefix(pathname, item.href);
}

export function formatPersonaCardMeta(agent: PersonaCardMetaInput | null | undefined): PersonaCardMeta {
  const agentId = String(agent?.agent_id ?? "").trim();
  const title = String(agent?.name ?? "").trim() || "未命名人设";
  const isPublished = agent?.status === "published";
  const status: "published" | "draft" = isPublished ? "published" : "draft";
  const statusLabel = isPublished ? "已发布" : "草稿";
  const promptLength = typeof agent?.system_prompt === "string" ? agent.system_prompt.length : 0;
  const encodedId = encodeURIComponent(agentId);

  return {
    agentId,
    title,
    status,
    statusLabel,
    promptLength,
    promptLengthLabel: `${promptLength} 字`,
    editHref: `/consult-v2/agents/${encodedId}`,
    dialHref: `/consult-v2/phone?agent_id=${encodedId}`,
  };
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

function safePercentLabel(rate: unknown, connected: number, total: number): string {
  if (rate !== undefined && rate !== null) {
    const n = Number(rate);
    if (Number.isFinite(n) && n >= 0) {
      return `${n.toFixed(1)}%`;
    }
  }
  if (total > 0) {
    return `${((connected / total) * 100).toFixed(1)}%`;
  }
  return "--";
}

function safeCurrencyLabel(cost: unknown): string {
  if (cost === undefined || cost === null) return "--";
  const n = Number(cost);
  if (!Number.isFinite(n) || n < 0) return "--";
  return `¥${n.toFixed(2)}`;
}

export function buildHomeKpiCards(
  direction: "outbound" | "inbound",
  data: HomeKpiInput | null | undefined,
): HomeKpiCard[] {
  const grades = data?.grades ?? {};

  if (direction === "outbound") {
    const connected = safeInt(data?.connected_count);
    const totalCalls =
      data?.total_calls !== undefined && data?.total_calls !== null
        ? safeInt(data.total_calls)
        : connected;
    const intentCount =
      data?.intent_count !== undefined && data?.intent_count !== null
        ? safeInt(data.intent_count)
        : safeInt(grades.A) + safeInt(grades.B);

    return [
      {
        key: "total_calls",
        label: "总呼叫",
        value: String(totalCalls),
        hint: "累计外呼次数",
        tone: "primary",
      },
      {
        key: "connected",
        label: "总接通",
        value: String(connected),
        hint: "已接通线索数",
        tone: "primary",
      },
      {
        key: "connect_rate",
        label: "接通率",
        value: safePercentLabel(data?.connect_rate, connected, totalCalls),
        hint: "接通 / 总呼叫",
        tone: "primary",
      },
      {
        key: "acquisition_cost",
        label: "获客成本",
        value: safeCurrencyLabel(data?.acquisition_cost),
        hint: "单意向估算成本",
        tone: "primary",
      },
      {
        key: "active_agents",
        label: "在岗数量",
        value: String(safeInt(data?.active_agents)),
        hint: "已配置智能体",
        tone: "primary",
      },
      {
        key: "intent_count",
        label: "意向客户数量",
        value: String(intentCount),
        hint: "A + B 级意向",
        tone: "A",
      },
    ];
  }

  return [
    {
      key: "connected",
      label: "总接通",
      value: String(safeInt(data?.connected_count)),
      hint: "已接通线索数",
      tone: "primary",
    },
    {
      key: "avg_duration",
      label: "平均通话时长",
      value: safeDurationLabel(data?.avg_duration_s),
      hint: "有效通话均值",
      tone: "primary",
    },
    {
      key: "active_agents",
      label: "在岗数量",
      value: String(safeInt(data?.active_agents)),
      hint: "已配置智能体",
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

export function checkPromptBudget(text: string, maxChars = 1200): PromptBudgetResult {
  const chars = String(text ?? "").length;
  return {
    chars,
    maxChars,
    ok: chars <= maxChars,
    overBy: Math.max(0, chars - maxChars),
  };
}

function clampNumber(value: unknown, min: number, max: number, fallback: number): number {
  if (value === undefined || value === null || value === "") return fallback;
  const n = Number(value);
  if (!Number.isFinite(n)) return fallback;
  return Math.min(max, Math.max(min, n));
}

export function clampAdvancedVoiceConfig(
  input: AdvancedVoiceConfigInput | null | undefined,
): ClampedAdvancedVoiceConfig {
  const src = input ?? {};
  return {
    max_pause_ms: Math.round(clampNumber(src.max_pause_ms, 300, 2000, 700)),
    interruption_ms: Math.round(clampNumber(src.interruption_ms, 200, 1200, 650)),
    barge_in_guard_s: clampNumber(src.barge_in_guard_s, 0, 5, 2.0),
    opening_lead_silence_s: clampNumber(src.opening_lead_silence_s, 0, 3, 0.8),
    tts_speed: clampNumber(src.tts_speed, 0.5, 2.0, 1.0),
    tts_volume: clampNumber(src.tts_volume, 0.5, 2.0, 1.0),
  };
}

export function togglePresetSelection(presets: string[], presetId: string): string[] {
  const unique = Array.from(new Set(presets.filter(Boolean)));
  if (unique.includes(presetId)) {
    return unique.filter((item) => item !== presetId);
  }
  return [...unique, presetId];
}

export interface AgentReadinessCheck {
  key: "name_non_empty" | "opening_non_empty" | "prompt_budget_ok";
  label: string;
  ok: boolean;
  detail: string;
}

export interface AgentReadinessResult {
  ready: boolean;
  checks: AgentReadinessCheck[];
}

export function evaluateAgentReadiness(agent: {
  name?: string;
  opening_template?: string;
  system_prompt?: string;
}): AgentReadinessResult {
  const nameOk = String(agent.name ?? "").trim().length > 0;
  const openingOk = String(agent.opening_template ?? "").trim().length > 0;
  const budget = checkPromptBudget(String(agent.system_prompt ?? ""), 1200);

  const checks: AgentReadinessCheck[] = [
    {
      key: "name_non_empty",
      label: "智能体名称",
      ok: nameOk,
      detail: nameOk ? "已填写名称" : "请填写智能体名称",
    },
    {
      key: "opening_non_empty",
      label: "开场白模板",
      ok: openingOk,
      detail: openingOk ? "开场白已就绪" : "发布前必须填写开场白（opening_template_required）",
    },
    {
      key: "prompt_budget_ok",
      label: "主提示词长度",
      ok: budget.ok,
      detail: budget.ok
        ? `${budget.chars} / ${budget.maxChars} 字`
        : `超出 ${budget.overBy} 字（上限 ${budget.maxChars} 字）`,
    },
  ];

  return {
    ready: checks.every((c) => c.ok),
    checks,
  };
}

export interface OpeningAuditionRequestInput {
  opening_template: string;
  variables: Record<string, string>;
  tts_voice?: string;
  voice_id?: string;
  speed?: number;
}

export interface OpeningAuditionRequest {
  opening_template: string;
  variables: Record<string, string>;
  speed: number;
  voice_id?: string;
}

/**
 * 构造「开场白一键试听」的 /api/inquiry-v2/voice/tts 请求体。
 * 铁律：绝不携带 text 字段——路由侧 text 优先级高于 opening_template，
 * 一旦混入 text 会绕过开场白唯一渲染入口（空值兜底、花括号清洗全部失效）。
 * 空串变量原样保留（唯一例外：supplier_short 非空且 supplier_name 缺省/空串时自动补齐同值，见下方映射）（兜底由 prompt_builder 统一负责），speed 夹紧到 [0.5, 2.0]，
 * 音色仅在非空时转发 voice_id；模板为空白时返回 null（不发起请求）。
 */
export function buildOpeningAuditionRequest(
  input: OpeningAuditionRequestInput | null | undefined,
): OpeningAuditionRequest | null {
  const template = String(input?.opening_template ?? "").trim();
  if (!template) return null;

  const variables: Record<string, string> = {};
  for (const [key, value] of Object.entries(input?.variables ?? {})) {
    variables[key] = String(value ?? "");
  }
  // 「供应商简称」输入同时服务于 {supplier_short} 与 {supplier_name} 两种模板写法：
  // 简称非空且调用方未显式给出全称（含空串占位）时，自动补齐同值。
  if (variables.supplier_short && !variables.supplier_name) {
    variables.supplier_name = variables.supplier_short;
  }

  const speedRaw = Number(input?.speed);
  const speed = Number.isFinite(speedRaw) ? Math.min(2.0, Math.max(0.5, speedRaw)) : 1.0;

  const rawVoiceId = String(input?.voice_id ?? input?.tts_voice ?? "").trim();
  const voiceId = rawVoiceId.toLowerCase() === "default" ? "" : rawVoiceId;
  const request: OpeningAuditionRequest = { opening_template: template, variables, speed };
  if (voiceId) {
    request.voice_id = voiceId;
  }
  return request;
}

/**
 * handleSave 的序列化缝：整包 { agent } 信封直传 PUT /api/inquiry-v2/agents/[agentId]，
 * 保证 opening_template / system_prompt / conversation_presets / advanced_voice /
 * skill_ids / kb_ids / task_spec 全量持久化，页面刷新后 100% 还原。
 */
export function serializeAgentSavePayload<T extends object>(agent: T): string {
  return JSON.stringify({ agent });
}

export function buildCompiledPromptPreview(agent: {
  name?: string;
  direction?: string;
  opening_template?: string;
  system_prompt?: string;
  conversation_presets?: string[];
  skill_ids?: string[];
  kb_ids?: string[];
}): string {
  const dirLabel = agent.direction === "inbound" ? "呼入" : "呼出";
  const presets = (agent.conversation_presets ?? []).filter(Boolean);
  const skills = (agent.skill_ids ?? []).filter(Boolean);
  const kbs = (agent.kb_ids ?? []).filter(Boolean);
  const opening = String(agent.opening_template ?? "").trim() || "（未设置开场白）";
  const prompt = String(agent.system_prompt ?? "").trim() || "（未设置系统提示词）";

  return [
    `# ${agent.name?.trim() || "未命名智能体"} [${dirLabel}]`,
    "",
    "## 开场白",
    opening,
    "",
    "## 核心人设与目标提示词",
    prompt,
    "",
    `## 对话预设 (${presets.length})`,
    presets.length > 0 ? presets.join(", ") : "无",
    "",
    `## 挂载技能 (${skills.length})`,
    skills.length > 0 ? skills.join(", ") : "无",
    "",
    `## 知识库绑定 (${kbs.length})`,
    kbs.length > 0 ? kbs.join(", ") : "无",
  ].join("\n");
}

// ---------------------------------------------------------------------------
// W1 Day 2：坏案例复跑 + 方案 B 四桶分诊卡（纯助手，零 React/DOM 依赖）。
// ---------------------------------------------------------------------------

/** 桥侧 TriageSuggestion 的结构最小视图（与 driver-client 的 TriageSuggestionOut 同形）。 */
export interface TriageSuggestionLike {
  bucket: "A" | "B" | "C" | "D";
  root_cause?: string;
  turn_index?: number | null;
  can_auto_apply?: boolean;
  patch?: Record<string, unknown>;
  before_preview?: string;
  after_preview?: string;
}

export interface TriageCardView {
  bucket: "A" | "B" | "C" | "D";
  bucketLabel: string;
  rootCause: string;
  turnIndexLabel: string;
  /** A/B 且 can_auto_apply=true 才允许渲染采纳按钮；C/D 或被守卫拒过的建议一律 false。 */
  canApply: boolean;
  beforePreview: string;
  afterPreview: string;
}

const TRIAGE_BUCKET_LABELS: Record<TriageCardView["bucket"], string> = {
  A: "A · 声学与参数（热词/打断等）",
  B: "B · 提示词微调（guidelines 增改 1 条）",
  C: "C · 记账/理解代码缺陷（仅诊断）",
  D: "D · 通用硬规则 rules.py（仅诊断）",
};

/**
 * 把桥侧分诊建议格式化成分诊卡视图模型。桶语义与 Python 侧
 * ``eval_script_store.TRIAGE_BUCKETS`` 对齐；canApply 诚实跟随
 * ``can_auto_apply``：桶 A/B 但标志为 false（例如曾被守卫拒绝）时
 * 降级为只读，绝不渲染采纳入口。未知桶返回 null（不渲染卡片）。
 */
export function formatTriageCardView(
  suggestion: TriageSuggestionLike | null | undefined,
): TriageCardView | null {
  const bucket = String(suggestion?.bucket ?? "").trim().toUpperCase();
  if (bucket !== "A" && bucket !== "B" && bucket !== "C" && bucket !== "D") {
    return null;
  }
  const b = bucket as TriageCardView["bucket"];
  const canApply = (b === "A" || b === "B") && suggestion?.can_auto_apply === true;
  const turnIndexRaw = Number(suggestion?.turn_index);
  const turnIndexLabel =
    Number.isInteger(turnIndexRaw) && turnIndexRaw >= 0
      ? `第 ${turnIndexRaw} 轮`
      : "未定位轮次";

  return {
    bucket: b,
    bucketLabel: TRIAGE_BUCKET_LABELS[b],
    rootCause: String(suggestion?.root_cause ?? "").trim(),
    turnIndexLabel,
    canApply,
    beforePreview: String(suggestion?.before_preview ?? ""),
    afterPreview: String(suggestion?.after_preview ?? ""),
  };
}

export interface BadCaseRunOptions {
  /** 坏案例台词本的客户台词（compare 的 script_turns）。 */
  turns?: string[];
  /** 测试模型，缺省 deepseek-chat（与抽屉既有默认一致）。 */
  model?: string;
  /** 台词本标题（compare 的 script_name）。 */
  script_title?: string;
}

export interface BadCaseRunPayload {
  action: "compare";
  prompts: Array<{ id: string; label: string; system_prompt: string }>;
  models: string[];
  script_turns: string[];
  script_name?: string;
  save: false;
  /** 回显台词本编号，供后续 eval-scripts run 判分使用。 */
  script_id: string;
  /** 内存草稿回显（Review Focus #5：复跑永远测未保存草稿）。 */
  opening_template: string;
  system_prompt: string;
}

/**
 * 构造「一键复跑坏案例」的 POST /api/inquiry-v2/eval compare 请求体。
 * 铁律（Review Focus #5）：opening_template / system_prompt 只从传入的
 * 内存草稿 agent 读取——草稿未加载或 scriptId 为空一律返回 null，
 * 绝不构造会落到「已保存配置」的请求；save 恒为 false，复跑不顺手保存。
 * prompts[0].system_prompt 与抽屉既有 runTextCompare 同构（开场白 + 主提示词拼接）。
 */
export function buildBadCaseRunPayload(
  agent:
    | {
        agent_id?: string;
        name?: string;
        opening_template?: string;
        system_prompt?: string;
      }
    | null
    | undefined,
  scriptId: string,
  options: BadCaseRunOptions = {},
): BadCaseRunPayload | null {
  const id = String(scriptId ?? "").trim();
  if (!agent || !id) return null;

  const openingTemplate = String(agent.opening_template ?? "");
  const systemPrompt = String(agent.system_prompt ?? "");
  const promptText =
    [openingTemplate ? `开场白: ${openingTemplate}` : "", systemPrompt]
      .filter(Boolean)
      .join("\n") || "礼貌简洁完成询价。";

  const turns = (options.turns ?? [])
    .map((t) => String(t ?? "").trim())
    .filter(Boolean);
  const scriptTitle = String(options.script_title ?? "").trim();

  return {
    action: "compare",
    prompts: [
      {
        id: String(agent.agent_id ?? ""),
        label: String(agent.name ?? "").trim() || "当前草稿",
        system_prompt: promptText,
      },
    ],
    models: [String(options.model ?? "").trim() || "deepseek-chat"],
    script_turns: turns,
    script_name: scriptTitle || undefined,
    save: false,
    script_id: id,
    opening_template: openingTemplate,
    system_prompt: systemPrompt,
  };
}

/** compare 单元格的结构最小视图（与 driver-client 的 EvalComparisonCellOut 同形）。 */
export interface ComparisonCellLike {
  status?: string;
  transcript?: Array<{ speaker?: unknown; text?: unknown }>;
  qa_report?: { grade?: unknown; extracted_fields?: unknown } | null;
  score?: { qa_grade?: unknown } | null;
}

/** 回归上报的结构最小视图（与 driver-client 的 EvalRegressionOut 同形）。 */
export interface EvalRegressionLike {
  ran?: boolean;
  passed?: number;
  failed?: number;
  regressed_script_ids?: string[];
  error?: string;
}

export interface RegressionOutcomeLabel {
  tone: "ok" | "warn" | "error";
  label: string;
}

/**
 * 采纳结果里「回归」一栏的诚实标签。服务器契约（store 裁定）：
 * ``regression = {ran, passed, failed, regressed_script_ids[, results][, error]}``。
 * 本 UI 采纳必带 run_regression=true，因此 ``ran:false`` 且有 error 是
 * 「回归执行崩溃」（如 regression_baseline_failed），必须红显错误原文；
 * 只有 ``ran:false`` 且无 error 才是真正的「未跑回归（无历史脚本）」。
 */
export function describeRegressionOutcome(
  regression: EvalRegressionLike | null | undefined,
): RegressionOutcomeLabel {
  const error = String(regression?.error ?? "").trim();
  if (regression?.ran) {
    const passed = Math.max(0, Math.trunc(Number(regression.passed) || 0));
    const failed = Math.max(0, Math.trunc(Number(regression.failed) || 0));
    const flips = (regression.regressed_script_ids ?? []).filter(Boolean).length;
    const summary = `已跑 ${passed + failed} 条，通过 ${passed}，失败 ${failed}`;
    if (flips > 0) {
      return {
        tone: "warn",
        label: `${summary}；${flips} 条历史脚本由 PASS 变 FAIL`,
      };
    }
    return { tone: "ok", label: summary };
  }
  if (error) {
    return { tone: "error", label: `回归执行失败：${error}` };
  }
  return { tone: "ok", label: "未跑回归（无历史脚本）" };
}

export interface RunResultLike {
  hung_up_at_turn: number | null;
  qa_grade: string | null;
  extracted_fields: Record<string, unknown>;
}

const isCustomerSpeaker = (speaker: unknown): boolean => {
  const s = String(speaker ?? "").trim().toLowerCase();
  return s === "customer" || s === "user";
};

const PASS_COMPATIBLE_GRADES = new Set(["A", "B", "C", "PASS"]);
const FAIL_COMPATIBLE_GRADES = new Set(["D", "E", "F", "FAIL"]);

/**
 * 统一 A-F 与 PASS/FAIL 两种评级词表的兼容判断，避免复跑（返回 A-F）
 * 与预期（可能写 PASS/FAIL 或 A-F）互相误判为假 FAIL。
 */
export function areGradesCompatible(
  actualGrade: string | null | undefined,
  expectedGrade: string | null | undefined,
): boolean {
  const act = String(actualGrade ?? "").trim().toUpperCase();
  const exp = String(expectedGrade ?? "").trim().toUpperCase();
  if (!exp) return true;
  if (!act) return false;
  if (act === exp) return true;
  if (exp === "PASS") return PASS_COMPATIBLE_GRADES.has(act);
  if (exp === "FAIL") return FAIL_COMPATIBLE_GRADES.has(act);
  if (act === "PASS") return exp === "A" || exp === "B" || exp === "C";
  if (act === "FAIL") return exp === "D" || exp === "E" || exp === "F";
  return false;
}

export interface ExpectationsEditorInput {
  expected_grade?: string | null;
  must_not_hangup_before_turn?: string | number | null;
  must_extract_fields_text?: string | null;
}

export interface NormalizedExpectations {
  expected_grade: string | null;
  must_not_hangup_before_turn: number | null;
  must_extract_fields: string[];
}

/**
 * 把右栏坏案例紧凑预期表单的输入规整为 eval-scripts save 接受的 expectations 对象。
 */
export function normalizeExpectationsInput(
  input: ExpectationsEditorInput,
): NormalizedExpectations {
  const rawGrade = String(input.expected_grade ?? "").trim().toUpperCase();
  const expectedGrade = rawGrade ? rawGrade : null;

  const rawTurn = String(input.must_not_hangup_before_turn ?? "").trim();
  const parsedTurn = rawTurn ? Number(rawTurn) : Number.NaN;
  const mustNotHangup =
    Number.isFinite(parsedTurn) && parsedTurn > 0 ? Math.trunc(parsedTurn) : null;

  const fields = String(input.must_extract_fields_text ?? "")
    .split(/[,，\n]/)
    .map((item) => item.trim())
    .filter(Boolean);

  return {
    expected_grade: expectedGrade,
    must_not_hangup_before_turn: mustNotHangup,
    must_extract_fields: [...new Set(fields)],
  };
}

/**
 * 把 compare 单元格折算成 eval-scripts run 需要的 run_result：
 * - ``hung_up_at_turn``：客户台词未念完就结束 = 已送达客户轮数；全部送达 = null；
 * - ``qa_grade``：qa_report.grade 优先，缺失时回退 score.qa_grade，否则 null；
 *   若提供 ``expectedGrade`` 且二者语义兼容（如 A/B/C ↔ PASS、D/E/F ↔ FAIL），
 *   则对齐到 ``expectedGrade`` 词表，避免跨词表误判；
 * - ``extracted_fields``：qa_report.extracted_fields（仅收对象），否则 {}。
 */
export function assembleRunResultFromCell(
  cell: ComparisonCellLike | null | undefined,
  expectedTurnCount: number,
  expectedGrade?: string | null,
): RunResultLike {
  const transcript = Array.isArray(cell?.transcript) ? cell?.transcript ?? [] : [];
  const delivered = transcript.filter((item) => isCustomerSpeaker(item?.speaker)).length;
  const expected = Math.max(0, Math.trunc(Number(expectedTurnCount) || 0));
  const hungUpAtTurn = delivered < expected ? delivered : null;

  const qaReport = (cell?.qa_report ?? null) as { grade?: unknown; extracted_fields?: unknown } | null;
  const score = (cell?.score ?? null) as { qa_grade?: unknown } | null;
  const gradeFromReport = String(qaReport?.grade ?? "").trim();
  const gradeFromScore = String(score?.qa_grade ?? "").trim();
  let qaGrade: string | null = gradeFromReport || gradeFromScore || null;
  const exp = String(expectedGrade ?? "").trim().toUpperCase();
  if (qaGrade && exp && areGradesCompatible(qaGrade, exp)) {
    qaGrade = exp;
  }

  let extracted: Record<string, unknown> = {};
  if (
    qaReport?.extracted_fields &&
    typeof qaReport.extracted_fields === "object" &&
    !Array.isArray(qaReport.extracted_fields)
  ) {
    extracted = qaReport.extracted_fields as Record<string, unknown>;
  }

  return { hung_up_at_turn: hungUpAtTurn, qa_grade: qaGrade, extracted_fields: extracted };
}
