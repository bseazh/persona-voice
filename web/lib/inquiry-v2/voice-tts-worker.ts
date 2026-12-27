/**
 * Persistent warm Python TTS worker pool (singleton per Node process).
 * Eliminates ~800ms cold Python + dashscope import penalty on every voice turn.
 */
import { spawn } from "node:child_process";
import type { ChildProcessWithoutNullStreams } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import readline from "node:readline";

import { resolvePythonBin } from "@/lib/inquiry-v2/driver-client";

interface PendingReq {
  resolve: (val: TtsResult) => void;
  reject: (err: Error) => void;
  timer: ReturnType<typeof setTimeout>;
}

export interface TtsOptions {
  voice_id?: string;
  vol?: number;
  pitch?: number;
  emotion?: string;
}

export interface TtsResult {
  ok: boolean;
  audio_base64?: string;
  audio_mime?: string;
  provider?: string;
  tts_latency_ms?: number;
  error?: string;
}

const DAEMON_REL = "web/lib/inquiry-v2/python_bridge/tts_daemon.py";

function findRepoRoot(): string {
  for (const cand of [process.env.INQUIRY_REPO_ROOT, path.resolve(process.cwd(), ".."), process.cwd()]) {
    if (cand && existsSync(path.join(cand, DAEMON_REL))) return cand;
  }
  throw new Error("repo_root_not_found_for_tts_daemon");
}

class WarmTtsWorker {
  private proc: ChildProcessWithoutNullStreams | null = null;
  private pending = new Map<string, PendingReq>();
  private seq = 0;

  private ensureProc(): ChildProcessWithoutNullStreams {
    if (this.proc && !this.proc.killed && this.proc.exitCode === null) {
      return this.proc;
    }
    const root = findRepoRoot();
    const proc = spawn(resolvePythonBin(root), [path.join(root, DAEMON_REL)], {
      cwd: root,
    });
    const rl = readline.createInterface({ input: proc.stdout });
    rl.on("line", (line) => {
      try {
        const msg = JSON.parse(line) as TtsResult & { id?: string };
        const entry = msg.id ? this.pending.get(msg.id) : undefined;
        if (entry) {
          clearTimeout(entry.timer);
          this.pending.delete(msg.id!);
          entry.resolve(msg);
        }
      } catch {
        // ignore malformed stdout line
      }
    });
    proc.on("exit", () => {
      for (const [, entry] of this.pending) {
        clearTimeout(entry.timer);
        entry.reject(new Error("tts_daemon_exited"));
      }
      this.pending.clear();
      this.proc = null;
    });
    this.proc = proc;
    return proc;
  }

  async synthesize(text: string, speed = 1.0, opts?: TtsOptions): Promise<TtsResult> {
    const proc = this.ensureProc();
    const id = `tts_${++this.seq}_${Date.now()}`;
    return await new Promise<TtsResult>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error("tts_daemon_timeout"));
      }, 30_000);
      this.pending.set(id, { resolve, reject, timer });
      proc.stdin.write(JSON.stringify({ id, text, speed, ...(opts || {}) }) + "\n");
    });
  }
}

const g = globalThis as unknown as { __inquiryWarmTts?: WarmTtsWorker };

export async function warmSynthesize(text: string, speed = 1.0, opts?: TtsOptions): Promise<TtsResult> {
  if (!g.__inquiryWarmTts) {
    g.__inquiryWarmTts = new WarmTtsWorker();
  }
  return g.__inquiryWarmTts.synthesize(text, speed, opts);
}
