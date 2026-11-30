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
  IntakeOut,
  PlanOut,
  PublishFeishuOut,
  RunOut,
  SessionFinishOut,
  SessionStartOut,
  SessionTurnOut,
  SessionVoiceTurnOut,
  SupplierScriptOut,
} from "./types";

export type DriverCommand =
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
  | "publish-feishu";

const DRIVER_REL = "web/lib/inquiry-v2/python_bridge/driver.py";
const DEFAULT_TIMEOUT_MS = 120_000;

export class DriverError extends Error {
  constructor(
    message: string,
    readonly detail?: string,
  ) {
    super(message);
    this.name = "DriverError";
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
}) => runDriver<IntakeOut>("intake", body);
export const clarify = (body: {
  result: unknown;
  answers: Record<string, string>;
  follow_up_text?: string;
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
export const sessionStart = (body: {
  task?: unknown;
  spec?: unknown;
  supplier?: unknown;
  mode?: "live" | "offline";
}) => runDriver<SessionStartOut>("session-start", body);
export const sessionTurn = (body: {
  state: unknown;
  supplier_text: string;
  remaining_seconds?: number;
}) => runDriver<SessionTurnOut>("session-turn", body);
export const sessionVoiceTurn = (body: {
  state: unknown;
  audio_base64: string;
  mime_type?: string;
}) =>
  // Voice roundtrips embed audio + real ASR/TTS calls: allow a longer budget.
  runDriver<SessionVoiceTurnOut>("session-voice-turn", body, 180_000);
export const sessionFinish = (body: { state: unknown }) =>
  runDriver<SessionFinishOut>("session-finish", body);
export const compare = (body: { spec: unknown; results: unknown[] }) =>
  runDriver<CompareOut>("compare", body);
export const publishFeishu = (body: {
  spec: unknown;
  results: unknown[];
  ranked_rows?: unknown[];
}) => runDriver<PublishFeishuOut>("publish-feishu", body);
