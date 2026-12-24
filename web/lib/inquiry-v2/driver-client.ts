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
  | "plugins_test";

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

export async function runDriver<T extends { ok: boolean }>(
  command: DriverCommand,
  payload: unknown,
  timeoutMs = DEFAULT_TIMEOUT_MS,
): Promise<T> {
  const repoRoot = findRepoRoot();
  const result = await new Promise<{ code: number | null; stdout: string; stderr: string }>(
    (resolve, reject) => {
      const child = spawn(
        path.join(repoRoot, ".venv-agent/bin/python"),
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
