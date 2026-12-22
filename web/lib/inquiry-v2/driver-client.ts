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
  | "feedback-apply";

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
