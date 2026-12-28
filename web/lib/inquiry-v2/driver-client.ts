/**
 * Server-side bridge: spawn the python_bridge driver (offline, deterministic, 0-token).
 * Only usable in Node runtime (API routes); never imported from client components.
 */
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";

import type {
  ClarifyOut,
  CompareOut,
  DiscoverOut,
  EditedFieldsPatch,
  FeedbackAnalyzeOut,
  FeedbackApplyOut,
  IntakeOut,
  PlanOut,
  PublishFeishuOut,
  RunOut,
  SessionFinishOut,
  SessionStartOut,
  SessionTurnOut,
  SessionVoiceTurnOut,
  SupplierScriptOut,
  TaskDetailOut,
  TaskSaveOut,
  TasksListOut,
} from "./types";

export type DriverCommand =
  | "profiles"
  | "prompt-preview"
  | "opening-preview"
  | "intake"
  | "clarify"
  | "plan"
  | "run"
  | "discover"
  | "supplier-script"
  | "session-start"
  | "session-turn"
  | "session-voice-turn"
  | "session-finish"
  | "compare"
  | "publish-feishu"
  | "tasks-list"
  | "tasks-save"
  | "tasks-load"
  | "task-queue-next"
  | "task-result-save"
  | "feedback-analyze"
  | "feedback-apply"
  | "qa_analyze"
  | "eval_compare"
  | "eval_boundary_step"
  | "eval_scripts_list"
  | "eval_runs_list"
  | "skills_catalog"
  | "skills_list"
  | "skills_save"
  | "plugins_list"
  | "plugins_save"
  | "plugins_test"
  | "crm_list"
  | "crm_import"
  | "crm_filter_run"
  | "crm_filter_save"
  | "crm_filter_list"
  | "crm_stage_update"
  | "crm_follow_logs"
  | "crm_report"
  | "crm_push_to_campaign"
  | "crm_blacklist_toggle"
  | "redial_list"
  | "outreach_send_test"
  | "kb_candidates_list"
  | "kb_candidate_review"
  | "dashboard_kpi"
  | "agents_list"
  | "agents_get"
  | "agents_save"
  | "agents_clone_template"
  | "agents_publish"
  | "agents_delete"
  | "agent_groups_list"
  | "agent_groups_save"
  | "campaigns_list"
  | "campaigns_save"
  | "campaigns_status"
  | "workbench_stats"
  | "risk_rules_list"
  | "risk_rules_save"
  | "qa_templates_list"
  | "qa_templates_save"
  | "call_time_save"
  | "kb_list"
  | "kb_base_save"
  | "kb_base_delete"
  | "kb_item_add_qa"
  | "kb_item_add_doc"
  | "kb_item_delete"
  | "kb_search"
  | "intentions_list"
  | "intentions_save"
  | "intentions_delete"
  | "prompt_templates_list"
  | "prompt_templates_save"
  | "prompt_templates_delete"
  // W1 Day 2：坏案例台词本 + 方案 B 分诊（连字符命名，与旧 eval_scripts_list 无关）。
  | "eval-scripts-list"
  | "eval-scripts-save"
  | "eval-scripts-export"
  | "eval-scripts-run"
  | "eval-scripts-diagnose"
  | "eval-scripts-apply"
  | "eval-scripts-rollback"
  // W1 Day 3：网页试麦令牌路由的编译入口（纯本地，绝不拨号）。
  | "agent-compile-spec";

const DRIVER_REL = "web/lib/inquiry-v2/python_bridge/driver.py";
const DEFAULT_TIMEOUT_MS = 120_000;

export class DriverError extends Error {
  readonly detail?: string;

  constructor(message: string, detail?: string) {
    super(message);
    this.name = "DriverError";
    this.detail = detail;
  }
}

function findRepoRoot(): string {
  const candidates = [
    process.env.INQUIRY_REPO_ROOT,
    path.resolve(process.cwd(), ".."),
    process.cwd(),
  ];
  for (const candidate of candidates) {
    if (candidate && existsSync(path.join(candidate, DRIVER_REL))) {
      return candidate;
    }
  }
  throw new DriverError("repo_root_not_found", `${DRIVER_REL} missing under any cwd candidate`);
}

export function resolvePythonBin(repoRoot: string): string {
  const fromEnv = process.env.INQUIRY_PYTHON?.trim();
  if (fromEnv) return fromEnv;
  const venvPython = path.join(repoRoot, ".venv-agent/bin/python");
  if (existsSync(venvPython)) return venvPython;
  return "python3";
}

export async function runDriver<T extends { ok: boolean }>(
  command: DriverCommand,
  payload: unknown,
  timeoutMs = DEFAULT_TIMEOUT_MS,
): Promise<T> {
  const repoRoot = findRepoRoot();
  const result = await new Promise<{ code: number | null; stdout: string; stderr: string }>(
    (resolve, reject) => {
      const child = spawn(
        resolvePythonBin(repoRoot),
        [path.join(repoRoot, DRIVER_REL), command],
        { cwd: repoRoot },
      );
      let stdout = "";
      let stderr = "";
      const timer = setTimeout(() => {
        child.kill("SIGKILL");
        reject(new DriverError("driver_timeout", `${command} exceeded ${timeoutMs}ms`));
      }, timeoutMs);
      child.stdout.on("data", (chunk) => (stdout += chunk));
      child.stderr.on("data", (chunk) => (stderr += chunk));
      child.on("error", (err) => {
        clearTimeout(timer);
        reject(new DriverError("driver_spawn_failed", String(err)));
      });
      child.on("close", (code) => {
        clearTimeout(timer);
        resolve({ code, stdout, stderr });
      });
      child.stdin.end(JSON.stringify(payload ?? {}));
    },
  );

  let parsed: unknown;
  try {
    parsed = JSON.parse(result.stdout);
  } catch {
    throw new DriverError(
      "driver_bad_output",
      `exit=${result.code} stderr=${result.stderr.slice(-600) || "(empty)"}`,
    );
  }
  const payload_out = parsed as { ok?: boolean; error?: string };
  if (result.code !== 0 || payload_out.ok !== true) {
    throw new DriverError(
      "driver_command_failed",
      payload_out.error ?? `exit=${result.code} stderr=${result.stderr.slice(-600)}`,
    );
  }
  return parsed as T;
}

// Typed thin wrappers for the inquiry-v2 API routes.
export const intake = (body: {
  request: string;
  profile_id?: string;
  mode?: "live" | "offline";
  edited_fields?: EditedFieldsPatch | unknown[];
}) => runDriver<IntakeOut>("intake", body);
export const clarify = (body: {
  result: unknown;
  answers: Record<string, unknown>;
  follow_up_text?: string;
  edited_fields?: EditedFieldsPatch | unknown[];
}) => runDriver<ClarifyOut>("clarify", body);
export const plan = (body: {
  result?: unknown;
  spec?: unknown;
  suppliers?: unknown[];
}) => runDriver<PlanOut>("plan", body);
export const run = (body: { result?: unknown; spec?: unknown }) => runDriver<RunOut>("run", body);
export const discover = (body: { spec: unknown }) =>
  runDriver<DiscoverOut>("discover", body);
export const supplierScript = (body: { task: unknown }) =>
  runDriver<SupplierScriptOut>("supplier-script", body);

export interface PromptPreviewOut {
  ok: boolean;
  static_prompt: string;
  static_chars: number;
  budget_chars: number;
  static_budget: number;
  guidelines: { id: string; on: string; when: string; do: string }[];
  preferences: Record<string, unknown> | null;
  turn_variable_budget: number;
}
export const promptPreview = (body: { task: unknown }) =>
  runDriver<PromptPreviewOut>("prompt-preview", body);

// W1 Day 1 开场白一键试听：渲染走唯一入口 render_opening_text（0-token 离线确定性）。
export interface OpeningPreviewOut {
  ok: boolean;
  rendered_text: string;
  placeholder_leaks: number;
}
export const openingPreview = (body: {
  opening_template: string;
  variables?: Record<string, string>;
  fallback_objective?: string;
  fallback_identity?: string;
}) => runDriver<OpeningPreviewOut>("opening-preview", body);
export const sessionStart = (body: {
  task?: unknown;
  spec?: unknown;
  supplier?: unknown;
  mode?: "live" | "offline";
  persist?: boolean;
  task_id?: string;
  session_id?: string;
}) => runDriver<SessionStartOut>("session-start", body);
export const sessionTurn = (body: {
  state: unknown;
  supplier_text: string;
  remaining_seconds?: number;
  persist?: boolean;
  task_id?: string;
  session_id?: string;
}) => runDriver<SessionTurnOut>("session-turn", body);
export const sessionVoiceTurn = (body: {
  state: unknown;
  audio_base64: string;
  mime_type?: string;
  persist?: boolean;
  task_id?: string;
  session_id?: string;
}) =>
  // Voice roundtrips embed audio + real ASR/TTS calls: allow a longer budget.
  runDriver<SessionVoiceTurnOut>("session-voice-turn", body, 180_000);
export const sessionFinish = (body: {
  state: unknown;
  persist?: boolean;
  task_id?: string;
  session_id?: string;
}) => runDriver<SessionFinishOut>("session-finish", body);
export const compare = (body: { spec: unknown; results: unknown[] }) =>
  runDriver<CompareOut>("compare", body);
export const publishFeishu = (body: {
  spec: unknown;
  results: unknown[];
  ranked_rows?: unknown[];
}) => runDriver<PublishFeishuOut>("publish-feishu", body);

// M7-T7.3 Checkpointer & Cross-call Feedback Advisor wrappers.
export const tasksList = (body?: { limit?: number; offset?: number }) =>
  runDriver<TasksListOut>("tasks-list", body ?? {});
export const tasksSave = (body: {
  spec?: unknown;
  title?: string;
  change_summary?: string;
  session?: {
    session_id?: string;
    task_id?: string;
    supplier_id: string;
    status?: string;
    state?: unknown;
    result?: unknown;
  };
}) => runDriver<TaskSaveOut>("tasks-save", body);
export const tasksLoad = (body: { task_id: string }) =>
  runDriver<TaskDetailOut>("tasks-load", body);

// FR-014 · Phase 5 server-side task queue wrappers.
export const taskQueueNext = (body: { task_id: string }) =>
  runDriver<{
    ok: boolean;
    found: boolean;
    source: "db" | "roster";
    reason?: string;
    queue_item?: {
      session_id: string;
      task_id: string;
      supplier_id: string;
      supplier_name?: string;
      status: string;
      state?: unknown;
      result?: unknown;
      updated_at?: string;
    } | null;
  }>("task-queue-next", body);
export const taskResultSave = (body: {
  call_result: unknown;
  call_id?: string;
  session_id?: string;
  spec?: unknown;
}) =>
  runDriver<{
    ok: boolean;
    saved: boolean;
    status?: string;
    reason?: string;
    session?: {
      session_id: string;
      task_id: string;
      supplier_id: string;
      status: string;
      state: unknown;
      result: unknown;
      updated_at: string;
    } | null;
  }>("task-result-save", body);

export const feedbackAnalyze = (body: {
  spec: unknown;
  results: unknown[];
  dynamic_goals?: unknown[];
}) => runDriver<FeedbackAnalyzeOut>("feedback-analyze", body);
export const feedbackApply = (body: {
  spec: unknown;
  accepted_ids: string[];
  suggestions: unknown[];
  remaining_suppliers?: unknown[];
  title?: string;
  persist?: boolean;
}) => runDriver<FeedbackApplyOut>("feedback-apply", body);

// CCGPT P3: Customer-only A-F QA, 6x6 comparison matrix, and boundary simulator.
export type IntentGrade = "A" | "B" | "C" | "D" | "E" | "F";

export interface QaReportOut {
  call_id: string;
  grade: IntentGrade;
  tags: string[];
  reason_summary: string;
  extracted_fields: Record<string, unknown>;
  skipped_by_filter: boolean;
  filter_reason: string;
  raw_source: string;
}

export interface CallScoreOut {
  call_id: string;
  status: string;
  reason: string;
  dimensions: Record<string, number>;
  notes: string;
  total_score: number;
  qa_grade: string;
}

export interface QaAnalyzeOut {
  ok: boolean;
  qa_report: QaReportOut;
  score: CallScoreOut;
  saved?: boolean;
}

export interface EvalPromptVariantInput {
  id: string;
  label: string;
  system_prompt: string;
}

export interface EvalComparisonCellOut {
  prompt_id: string;
  model: string;
  status: "ok" | "error";
  transcript: Array<{ speaker: string; text: string }>;
  qa_report: QaReportOut | null;
  score: CallScoreOut | null;
  latency_ms: number;
  error: string | null;
}

export interface EvalComparisonResultOut {
  run_id: string;
  cells: EvalComparisonCellOut[];
  total_cells: number;
  ok_cells: number;
  error_cells: number;
}

export interface EvalCompareOut {
  ok: boolean;
  result: EvalComparisonResultOut;
}

export type EvalBoundaryEvent = "no_response" | "noise" | "hangup";

export interface EvalBoundaryState {
  silence_hits: number;
}

export interface EvalBoundaryStepResult {
  event: EvalBoundaryEvent;
  matched_rule_id: string | null;
  step: number;
  action: string;
  canned_reply: string | null;
  attention_note: string | null;
  blocked: boolean;
  should_hangup: boolean;
  disposition: string | null;
}

export interface EvalBoundaryStepOut {
  ok: boolean;
  result: EvalBoundaryStepResult;
  state: EvalBoundaryState;
}

export interface EvalScriptItem {
  name: string;
  comment: string;
  lines_count: number;
  has_opening_asr: boolean;
}

export interface EvalScriptsListOut {
  ok: boolean;
  scripts: EvalScriptItem[];
}

export interface EvalRunRecord {
  run_id: string;
  script_name: string;
  prompt_count: number;
  model_count: number;
  ok_cells: number;
  error_cells: number;
  summary: Record<string, unknown>;
  created_at: string;
}

export interface EvalRunsListOut {
  ok: boolean;
  runs: EvalRunRecord[];
}

export const qaAnalyze = (body: {
  call_id: string;
  turns: Array<Record<string, unknown>>;
  duration_s: number;
  pre_disposition?: string | null;
  extraction_schema?: Record<string, string> | null;
  default_grade?: IntentGrade;
  result?: Record<string, unknown>;
  save?: boolean;
}) => runDriver<QaAnalyzeOut>("qa_analyze", body);

export const evalCompare = (body: {
  prompts: EvalPromptVariantInput[];
  models: string[];
  script_turns?: Array<string | Record<string, unknown>>;
  script_name?: string;
  save?: boolean;
}) => runDriver<EvalCompareOut>("eval_compare", body);

export const evalBoundaryStep = (body: {
  event: EvalBoundaryEvent;
  state?: Partial<EvalBoundaryState>;
}) => runDriver<EvalBoundaryStepOut>("eval_boundary_step", body);

export const evalScriptsList = () =>
  runDriver<EvalScriptsListOut>("eval_scripts_list", {});

export const evalRunsList = (body?: { limit?: number; offset?: number }) =>
  runDriver<EvalRunsListOut>("eval_runs_list", body ?? {});

// CCGPT P2: 22x34 Skill Marketplace & Webhook/Client/MCP Plugin Registry.
export interface SkillTriggerSpecOut {
  id: string;
  label: string;
  category: string;
  description: string;
  param_keys: string[];
  default_params?: Record<string, unknown> | null;
}

export interface SkillActionSpecOut {
  id: string;
  label: string;
  category: string;
  description: string;
  param_keys: string[];
  async_mock: boolean;
  default_params?: Record<string, unknown> | null;
}

export interface SkillCatalogOut {
  trigger_count: number;
  action_count: number;
  trigger_categories: string[];
  action_categories: string[];
  triggers: SkillTriggerSpecOut[];
  actions: SkillActionSpecOut[];
}

export interface SkillGroupRecord {
  group_id: string;
  name: string;
  description: string;
  enabled: boolean;
  updated_at?: string;
}

export interface SkillItemRecord {
  id: string;
  name: string;
  group_id: string;
  enabled: boolean;
  priority: number;
  match_count: number;
  logic: "AND" | "OR";
  description?: string;
  triggers: Array<{ trigger_type: string; params: Record<string, unknown> }>;
  steps: Array<{
    action_index: number;
    actions: Array<{ action_type: string; params: Record<string, unknown> }>;
  }>;
  pre_audio_variants?: string[];
  post_audio_variants?: string[];
}

export interface SkillCatalogBridgeOut {
  ok: boolean;
  catalog: SkillCatalogOut;
  default_skills: SkillItemRecord[];
}

export interface SkillsListBridgeOut {
  ok: boolean;
  groups: SkillGroupRecord[];
  items: Array<{
    item_id: string;
    group_id: string;
    name: string;
    enabled: boolean;
    priority: number;
    spec: SkillItemRecord;
    updated_at: string;
  }>;
}

export interface SkillsSaveBridgeOut {
  ok: boolean;
  group?: SkillGroupRecord;
  item?: {
    item_id: string;
    group_id: string;
    name: string;
    enabled: boolean;
    priority: number;
    spec: SkillItemRecord;
    updated_at: string;
  };
}

export interface PluginConfigRecord {
  id: string;
  kind: "webhook" | "client" | "mcp";
  name: string;
  endpoint: string;
  method: string;
  timeout_s: number;
  loading_voice: string;
  headers?: Record<string, string>;
  input_schema?: Record<string, unknown>;
  output_schema?: Record<string, unknown>;
  updated_at?: string;
}

export interface PluginsListBridgeOut {
  ok: boolean;
  plugins: PluginConfigRecord[];
}

export interface PluginsSaveBridgeOut {
  ok: boolean;
  plugin: PluginConfigRecord;
}

export interface PluginsTestBridgeOut {
  ok: boolean;
  result: {
    plugin_id: string;
    kind: string;
    name: string;
    endpoint: string;
    method: string;
    timeout_s: number;
    loading_voice: string;
    mock: boolean;
    status: string;
    latency_ms: number;
    echo_input: Record<string, unknown>;
    output: Record<string, unknown>;
  };
}

export const skillsCatalog = () =>
  runDriver<SkillCatalogBridgeOut>("skills_catalog", {});

export const skillsList = (body?: { group_id?: string }) =>
  runDriver<SkillsListBridgeOut>("skills_list", body ?? {});

export const skillsSave = (body: {
  group?: Partial<SkillGroupRecord> & { group_id: string };
  item?: SkillItemRecord;
}) => runDriver<SkillsSaveBridgeOut>("skills_save", body);

export const pluginsList = (body?: { kind?: string }) =>
  runDriver<PluginsListBridgeOut>("plugins_list", body ?? {});

export const pluginsSave = (body: { plugin: PluginConfigRecord }) =>
  runDriver<PluginsSaveBridgeOut>("plugins_save", body);

export const pluginsTest = (body: {
  plugin: PluginConfigRecord;
  sample_input?: Record<string, unknown>;
}) => runDriver<PluginsTestBridgeOut>("plugins_test", body);

// CCGPT P4: CRM lead pool, blacklist, redial queue, outreach logs, KB review & dashboard KPI.
export interface CrmLeadRecord {
  phone: string;
  name: string;
  company: string;
  notes: string;
  grade: string;
  tags: string[];
  reason_summary: string;
  extracted_fields: Record<string, unknown>;
  direction: "outbound" | "inbound";
  duration_s: number;
  call_count: number;
  source: string;
  stage: "pool" | "following" | "quoted" | "signed";
  owner: string;
  follow_status: string;
  group_id: string;
  region: string;
  carrier: string;
  industry: string;
  blacklisted: boolean;
  created_at: string;
  updated_at: string;
}

export interface CrmBlacklistRecord {
  phone: string;
  reason: string;
  created_at: string;
}

export interface RedialJobRecord {
  job_id: string;
  phone: string;
  grade: string;
  attempt: number;
  scheduled_at: string;
  status: string;
  dry_run: boolean;
  reason: string;
  created_at: string;
  updated_at: string;
}

export interface OutreachLogRecord {
  log_id: string;
  channel: string;
  event: string;
  status: string;
  payload: Record<string, unknown>;
  detail: string;
  created_at: string;
}

export interface KbCandidateRecord {
  candidate_id: string;
  session_id: string;
  question: string;
  answer_draft: string;
  status: "pending" | "approved" | "rejected";
  created_at: string;
  reviewed_at: string | null;
}

export interface DashboardKpiOut {
  direction: "outbound" | "inbound";
  connected_count: number;
  avg_duration_s: number;
  active_agents: number;
  grades: Record<"A" | "B" | "C" | "D" | "E" | "F", number>;
}

export const crmList = (body?: { grade?: string; tag?: string; search?: string; limit?: number }) =>
  runDriver<{
    ok: boolean;
    leads: CrmLeadRecord[];
    blacklist: CrmBlacklistRecord[];
    outreach_logs: OutreachLogRecord[];
  }>("crm_list", body ?? {});

export const crmImport = (body: { rows: Array<Record<string, unknown>> }) =>
  runDriver<{ ok: boolean; result: { inserted: number; deduped: number; blocked: number } }>(
    "crm_import",
    body,
  );

export const crmBlacklistToggle = (body: { phone: string; blocked: boolean; reason?: string }) =>
  runDriver<{ ok: boolean; entry: { phone: string; blocked: boolean; reason: string } }>(
    "crm_blacklist_toggle",
    body,
  );

export const redialList = (body?: { status?: string; limit?: number }) =>
  runDriver<{ ok: boolean; jobs: RedialJobRecord[] }>("redial_list", body ?? {});

export const outreachSendTest = (body: { event: string; payload?: Record<string, unknown> }) =>
  runDriver<{
    ok: boolean;
    records: Array<{ log_id: string; channel: string; event: string; status: string; detail: string }>;
  }>("outreach_send_test", body);

export const kbCandidatesList = (body?: { status?: string }) =>
  runDriver<{ ok: boolean; candidates: KbCandidateRecord[] }>("kb_candidates_list", body ?? {});

export const kbCandidateReview = (body: { candidate_id: string; action: "approve" | "reject" }) =>
  runDriver<{ ok: boolean; candidate: KbCandidateRecord }>("kb_candidate_review", body);

export const dashboardKpi = (body?: { direction?: "outbound" | "inbound" }) =>
  runDriver<{ ok: boolean; kpi: DashboardKpiOut }>("dashboard_kpi", body ?? {});

// CCGPT S1: First-class Agents & AgentGroups.
export interface AgentGroupOut {
  group_id: string;
  name: string;
  description: string;
  sort_order: number;
  created_at?: string;
}

export interface AgentAdvancedVoiceOut {
  max_pause_ms: number;
  interruption_ms: number;
  barge_in_guard_s: number;
  opening_lead_silence_s: number;
  asr_provider: string;
  tts_voice: string;
  tts_speed: number;
  [key: string]: unknown;
}

export interface AgentRecordOut {
  agent_id: string;
  group_id: string;
  name: string;
  direction: "outbound" | "inbound";
  status: "draft" | "published";
  source_profile_id: string;
  opening_template: string;
  system_prompt: string;
  conversation_presets: string[];
  skill_ids: string[];
  kb_ids: string[];
  qa_template_id: string;
  /** 本次创建的需求解析来源："profile"（已知档案）| "llm"（AI 深度编译）| "offline_fallback"（离线兜底）；空=克隆/手工 */
  intake_source?: string;
  /** 本次创建是否真正调用了 LLM 编译 */
  used_llm?: boolean;
  advanced_voice: AgentAdvancedVoiceOut;
  task_spec: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface AgentProfileSummaryOut {
  profile_id: string;
  objective: string;
}

export const agentsList = (body?: {
  group_id?: string;
  status?: string;
  direction?: string;
  search?: string;
}) =>
  runDriver<{
    ok: boolean;
    agents: AgentRecordOut[];
    groups: AgentGroupOut[];
    profiles: AgentProfileSummaryOut[];
  }>("agents_list", body ?? {});

export const agentsGet = (body: { agent_id: string }) =>
  runDriver<{ ok: boolean; agent: AgentRecordOut }>("agents_get", body);

export const agentsSave = (
  body:
    | { agent: Partial<AgentRecordOut> & { name?: string } }
    | { request: string; name?: string; direction?: "outbound" | "inbound"; group_id?: string },
) => runDriver<{ ok: boolean; agent: AgentRecordOut }>("agents_save", body);

export const agentsCloneTemplate = (body: {
  profile_id: string;
  name?: string;
  group_id?: string;
  direction?: "outbound" | "inbound";
}) => runDriver<{ ok: boolean; agent: AgentRecordOut }>("agents_clone_template", body);

export const agentsPublish = (body: { agent_id: string }) =>
  runDriver<{ ok: boolean; agent: AgentRecordOut }>("agents_publish", body);

export const agentsDelete = (body: { agent_id: string }) =>
  runDriver<{ ok: boolean; deleted: boolean }>("agents_delete", body);

export const agentGroupsList = () =>
  runDriver<{ ok: boolean; groups: AgentGroupOut[] }>("agent_groups_list", {});

export const agentGroupsSave = (body: {
  group_id?: string;
  name: string;
  description?: string;
  sort_order?: number;
}) => runDriver<{ ok: boolean; group: AgentGroupOut }>("agent_groups_save", body);

// CCGPT S2: Workbench Campaigns, 14-outcome Stats, Risk Control, Call Time & QA Templates.
export interface CampaignRecordOut {
  campaign_id: string;
  group_id: string;
  name: string;
  agent_id: string;
  status: "draft" | "running" | "paused" | "completed";
  is_test: boolean;
  dry_run: boolean;
  leads: Array<{ phone: string; name?: string }>;
  stats: {
    total_calls: number;
    total_duration_s: number;
    outcomes: Record<string, number>;
  };
  config: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface CampaignGroupOut {
  group_id: string;
  name: string;
  description: string;
  sort_order: number;
  updated_at?: string;
}

export interface WorkbenchStatsOut {
  granularity: "day" | "month" | "year";
  include_test: boolean;
  campaign_count: number;
  total_calls: number;
  connected_count: number;
  connect_rate: number;
  avg_duration_s: number;
  outcomes: Record<string, number>;
  labels: Record<string, string>;
}

export interface RiskRuleOut {
  rule_id: string;
  name: string;
  enabled: boolean;
  window_days: number;
  max_calls_per_number: number;
  config: Record<string, unknown>;
  updated_at?: string;
}

export interface CallTimeRuleOut {
  rule_id: string;
  name: string;
  enabled: boolean;
  windows: string[];
  updated_at?: string;
}

export interface QaTemplateOut {
  template_id: string;
  name: string;
  description: string;
  customer_only: boolean;
  criteria: Array<{ grade: string; rule: string }>;
  updated_at?: string;
}

export const campaignsList = (body?: { group_id?: string; status?: string }) =>
  runDriver<{ ok: boolean; campaigns: CampaignRecordOut[]; groups: CampaignGroupOut[] }>(
    "campaigns_list",
    body ?? {},
  );

export const campaignsSave = (body: {
  campaign?: Partial<CampaignRecordOut> & { name: string; agent_id: string };
  group?: Partial<CampaignGroupOut> & { group_id: string; name: string };
}) => runDriver<{ ok: boolean; campaign?: CampaignRecordOut; group?: CampaignGroupOut }>("campaigns_save", body);

export const campaignsStatus = (body: {
  campaign_id: string;
  status: "draft" | "running" | "paused" | "completed";
}) =>
  runDriver<{
    ok: boolean;
    started: boolean;
    campaign?: CampaignRecordOut;
    error?: string;
    detail?: string;
  }>("campaigns_status", body);

export const workbenchStats = (body?: {
  granularity?: "day" | "month" | "year";
  include_test?: boolean;
}) => runDriver<{ ok: boolean; stats: WorkbenchStatsOut }>("workbench_stats", body ?? {});

export const riskRulesList = () =>
  runDriver<{ ok: boolean; rules: RiskRuleOut[]; call_time: CallTimeRuleOut | null }>(
    "risk_rules_list",
    {},
  );

export const riskRulesSave = (body: { rule: Partial<RiskRuleOut> & { name: string } }) =>
  runDriver<{ ok: boolean; rule: RiskRuleOut }>("risk_rules_save", body);

export const qaTemplatesList = () =>
  runDriver<{ ok: boolean; templates: QaTemplateOut[] }>("qa_templates_list", {});

export const qaTemplatesSave = (body: {
  template: Partial<QaTemplateOut> & { name: string };
}) => runDriver<{ ok: boolean; template: QaTemplateOut }>("qa_templates_save", body);

export const callTimeSave = (body: {
  rule: Partial<CallTimeRuleOut> & { windows: string[] };
}) => runDriver<{ ok: boolean; call_time: CallTimeRuleOut }>("call_time_save", body);

// CCGPT S3: Knowledge bases, chunking, intention tag groups, and prompt templates.
export interface KnowledgeBaseOut {
  kb_id: string;
  name: string;
  description: string;
  sort_order: number;
  item_count?: number;
  created_at: string;
  updated_at: string;
}

export interface KbItemOut {
  item_id: string;
  kb_id: string;
  kind: "qa" | "doc_chunk";
  title: string;
  question: string;
  content: string;
  chunk_index: number;
  source: string;
  created_at: string;
  updated_at: string;
}

export interface KbSearchResultOut {
  id: string;
  kb_id: string;
  source: string;
  title: string;
  question: string;
  content: string;
  score: number;
}

export interface IntentionTagOut {
  grade: "A" | "B" | "C" | "D" | "E" | "F";
  label: string;
  color: string;
  keywords: string[];
}

export interface IntentionGroupOut {
  group_id: string;
  name: string;
  scope: "personal" | "public";
  is_default: boolean;
  fallback_grade: string;
  tags: IntentionTagOut[];
  created_at: string;
  updated_at: string;
}

export interface PromptTemplateOut {
  template_id: string;
  name: string;
  category: string;
  description: string;
  content: string;
  created_at: string;
  updated_at: string;
}

export const kbList = (body?: { kb_id?: string }) =>
  runDriver<{ ok: boolean; bases: KnowledgeBaseOut[]; items: KbItemOut[] }>("kb_list", body ?? {});

export const kbBaseSave = (body: {
  kb_id?: string;
  name: string;
  description?: string;
  sort_order?: number;
}) => runDriver<{ ok: boolean; kb: KnowledgeBaseOut }>("kb_base_save", body);

export const kbBaseDelete = (body: { kb_id: string }) =>
  runDriver<{ ok: boolean; deleted: boolean }>("kb_base_delete", body);

export const kbItemAddQa = (body: { kb_id: string; question: string; answer: string }) =>
  runDriver<{ ok: boolean; item: KbItemOut }>("kb_item_add_qa", body);

export const kbItemAddDoc = (body: {
  kb_id: string;
  title: string;
  content: string;
  max_chars?: number;
  overlap?: number;
}) => runDriver<{ ok: boolean; chunks: KbItemOut[] }>("kb_item_add_doc", body);

export const kbItemDelete = (body: { item_id: string }) =>
  runDriver<{ ok: boolean; deleted: boolean }>("kb_item_delete", body);

export const kbSearch = (body: { query: string; kb_id?: string; limit?: number }) =>
  runDriver<{ ok: boolean; results: KbSearchResultOut[] }>("kb_search", body);

export const intentionsList = (body?: { scope?: string }) =>
  runDriver<{ ok: boolean; groups: IntentionGroupOut[] }>("intentions_list", body ?? {});

export const intentionsSave = (body: {
  group_id?: string;
  name: string;
  scope?: "personal" | "public";
  fallback_grade?: string;
  tags?: IntentionTagOut[];
}) => runDriver<{ ok: boolean; group: IntentionGroupOut }>("intentions_save", body);

export const intentionsDelete = (body: { group_id: string }) =>
  runDriver<{ ok: boolean; deleted: boolean }>("intentions_delete", body);

export const promptTemplatesList = (body?: { category?: string }) =>
  runDriver<{ ok: boolean; templates: PromptTemplateOut[] }>("prompt_templates_list", body ?? {});

export const promptTemplatesSave = (body: {
  template_id?: string;
  name: string;
  category?: string;
  description?: string;
  content: string;
}) => runDriver<{ ok: boolean; template: PromptTemplateOut }>("prompt_templates_save", body);

export const promptTemplatesDelete = (body: { template_id: string }) =>
  runDriver<{ ok: boolean; deleted: boolean }>("prompt_templates_delete", body);

// CCGPT S4: CRM advanced filters, stage flow, follow logs, data-center report, campaign push.
export interface CrmFilterSpec {
  include?: Record<string, string[]>;
  exclude?: Record<string, string[]>;
}

export interface CrmSavedFilter {
  filter_id: string;
  name: string;
  spec: CrmFilterSpec;
  updated_at: string;
}

export interface CrmFollowLog {
  id: number;
  phone: string;
  from_stage: string;
  to_stage: string;
  owner: string;
  note: string;
  created_at: string;
}

export interface CrmReport {
  briefing: Array<{ key: string; label: string; value: number }>;
  alerts: { pending_follow: number; expected_deals: number; expiring: number };
  funnel: Array<{ stage: string; count: number; rate: number }>;
  goal_progress: { target: number; achieved: number; percent: number };
}

export const crmFilterRun = (body: { spec?: CrmFilterSpec; filter_id?: string }) =>
  runDriver<{ ok: boolean; leads: CrmLeadRecord[] }>("crm_filter_run", body);

export const crmFilterSave = (body: { name: string; spec: CrmFilterSpec; filter_id?: string }) =>
  runDriver<{ ok: boolean; filter: CrmSavedFilter }>("crm_filter_save", body);

export const crmFilterList = () =>
  runDriver<{ ok: boolean; filters: CrmSavedFilter[] }>("crm_filter_list", {});

export const crmStageUpdate = (body: {
  phone: string;
  to_stage: string;
  owner?: string;
  note?: string;
}) => runDriver<{ ok: boolean; lead: CrmLeadRecord }>("crm_stage_update", body);

export const crmFollowLogs = (body: { phone: string }) =>
  runDriver<{ ok: boolean; logs: CrmFollowLog[] }>("crm_follow_logs", body);

export const crmReport = (body?: { goal_target?: number }) =>
  runDriver<{ ok: boolean; report: CrmReport }>("crm_report", body ?? {});

export const crmPushToCampaign = (body: { campaign_id: string; phones: string[] }) =>
  runDriver<{ ok: boolean; result: { added: number; skipped_blacklist: number } }>(
    "crm_push_to_campaign",
    body,
  );

// W1 Day 2：坏案例台词本双模式存储 + 方案 B 四桶分诊闭环（eval-scripts-*）。
export interface EvalExpectationsOut {
  must_not_hangup_before_turn: number | null;
  expected_grade: string | null;
  must_extract_fields: string[];
}

export interface EvalScriptRecordOut {
  script_id: string;
  title: string;
  agent_id: string;
  source_session_id: string;
  turns: Array<{ role: string; text: string; delay_ms: number }>;
  expectations: EvalExpectationsOut;
  created_at: string;
  updated_at: string;
}

export interface EvalScriptSingleOut {
  ok: boolean;
  script: EvalScriptRecordOut;
}

export interface EvalScriptListOut {
  ok: boolean;
  scripts: EvalScriptRecordOut[];
}

export interface EvalScriptSaveOut {
  ok: boolean;
  script: EvalScriptRecordOut;
}

export interface EvalScriptExportJsonOut {
  _comment: string;
  lines: string[];
  script_id: string;
  source_session_id: string;
  agent_id: string;
  turns: EvalScriptRecordOut["turns"];
  expectations: EvalExpectationsOut;
}

export interface EvalScriptExportOut {
  ok: boolean;
  script_json: EvalScriptExportJsonOut;
}

export interface EvalRunDiffOut {
  field: string;
  expected: unknown;
  actual: unknown;
}

export interface EvalRunResultOut {
  hung_up_at_turn: number | null;
  qa_grade: string | null;
  extracted_fields: Record<string, unknown>;
}

export interface EvalScriptRunOut {
  ok: boolean;
  script_id: string;
  passed: boolean;
  diffs: EvalRunDiffOut[];
  run_result: EvalRunResultOut;
}

export interface TriageSuggestionOut {
  bucket: "A" | "B" | "C" | "D";
  root_cause: string;
  turn_index: number | null;
  can_auto_apply: boolean;
  patch: Record<string, unknown>;
  before_preview: string;
  after_preview: string;
}

export interface EvalScriptDiagnoseOut {
  ok: boolean;
  suggestion: TriageSuggestionOut;
}

export interface EvalRegressionOut {
  ran: boolean;
  passed: number;
  failed: number;
  regressed_script_ids: string[];
  results?: Array<{
    script_id: string;
    title?: string;
    passed: boolean;
    diffs: EvalRunDiffOut[];
  }>;
  error?: string;
}

export interface EvalScriptApplyOut {
  ok: boolean;
  version_id: string;
  agent: AgentRecordOut;
  regression: EvalRegressionOut;
}

export interface EvalScriptRollbackOut {
  ok: boolean;
  agent: AgentRecordOut;
  version_id: string;
  version: number;
}

export const badcaseScriptsList = (body?: {
  db_path?: string;
  agent_id?: string;
  limit?: number;
  script_id?: string;
}) => runDriver<EvalScriptListOut>("eval-scripts-list", body ?? {});

export const badcaseScriptsSingle = (body: { script_id: string; db_path?: string }) =>
  runDriver<EvalScriptSingleOut>("eval-scripts-list", body);

export const badcaseScriptsSave = (
  body:
    | { db_path?: string; script: Record<string, unknown> }
    | {
        db_path?: string;
        session_id: string;
        transcript: Array<Record<string, unknown>>;
        title: string;
        agent_id?: string;
        expectations?: Record<string, unknown>;
      },
) => runDriver<EvalScriptSaveOut>("eval-scripts-save", body);

export const badcaseScriptsExport = (body: { script_id: string; db_path?: string }) =>
  runDriver<EvalScriptExportOut>("eval-scripts-export", body);

export const badcaseScriptsRun = (body: {
  script_id: string;
  db_path?: string;
  run_result?: EvalRunResultOut;
  execute?: boolean;
}) => runDriver<EvalScriptRunOut>("eval-scripts-run", body);

export const badcaseScriptsDiagnose = (body: {
  script_id: string;
  trace_turns: Array<Record<string, unknown>>;
  use_llm?: boolean;
  db_path?: string;
}) => runDriver<EvalScriptDiagnoseOut>("eval-scripts-diagnose", body);

export const badcaseScriptsApply = (body: {
  agent_id: string;
  suggestion: Partial<TriageSuggestionOut> & { bucket: TriageSuggestionOut["bucket"] };
  run_regression?: boolean;
  db_path?: string;
}) => runDriver<EvalScriptApplyOut>("eval-scripts-apply", body);

export const badcaseScriptsRollback = (body: {
  agent_id: string;
  version_id: string;
  db_path?: string;
}) => runDriver<EvalScriptRollbackOut>("eval-scripts-rollback", body);

// W1 Day 3：网页试麦令牌路由的编译入口（AgentStore.compile_agent_record_to_call_spec）。
export interface AgentCompileSpecOut {
  ok: boolean;
  call_task: Record<string, unknown>;
  /** W1 Day 4 完整提取（extract_agent_hotwords）：subjects 标签/参考型号 + 显式 advanced_voice.hotwords，casefold 去重、保持首现顺序、封顶 100。 */
  hotwords: string[];
}

export const agentCompileSpec = (body: {
  agent_id: string;
  supplier?: { supplier_id?: string; name?: string; phone?: string };
  db_path?: string;
}) => runDriver<AgentCompileSpecOut>("agent-compile-spec", body);
