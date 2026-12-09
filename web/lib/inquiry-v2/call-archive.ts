/**
 * FR-009 · 通话档案：溢出内容解析 + 六类记录拼装（纯函数，web/tests 离线覆盖）。
 *
 * 约定与 `services/conversation/archive.py` 一一对应：
 * - 事件 payload 超限时落文件，事件里留 `{spilled:true, ref:"<event_id>.json"}`；
 * - 单条逐字稿超长时正文落文件，消息里留 `text_ref:"<event_id>-text.txt"`；
 * - 引用只用文件名，读取固定在溢出目录内，不接受任意路径。
 *
 * 档案接口按通话编号一次返回六类记录：头信息、配置快照、逐轮记录、逐字稿、录音位置、结果。
 */
import path from "node:path";
import { readFile } from "node:fs/promises";

const SPILL_NAME = /^[0-9a-f-]{36}(?:-text)?\.(?:json|txt)$/;

export function spillRoot(): string {
  return (
    process.env.INQUIRY_EVENT_SPILL_DIR ||
    path.join(process.env.PERSONA_PROJECT_ROOT || process.cwd(), "data", "event-spill")
  );
}

/** 合法引用（只有文件名，没有目录）；其余一律当作没有引用。 */
export function spilledRef(payload: unknown): string | null {
  const ref = (payload as { ref?: unknown } | null)?.ref;
  return typeof ref === "string" && SPILL_NAME.test(ref) ? ref : null;
}

async function readRef(ref: string, root: string): Promise<string | null> {
  if (!SPILL_NAME.test(ref)) return null;
  try {
    return await readFile(path.join(root, ref), "utf8");
  } catch {
    return null;
  }
}

/** 读回落盘的整条 payload；不是引用时返回 null。 */
export async function readSpilledPayload<T = Record<string, unknown>>(
  ref: string,
  root = spillRoot(),
): Promise<T | null> {
  const raw = await readRef(ref, root);
  if (raw === null) return null;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return null;
  }
}

/** 事件 payload 归一化：引用则读回原文，否则原样返回。 */
export async function resolveEventPayload<T = Record<string, unknown>>(
  payload: unknown,
  root = spillRoot(),
): Promise<T | null> {
  if (!payload || typeof payload !== "object") return (payload ?? null) as T | null;
  const body = payload as { spilled?: unknown; ref?: unknown };
  if (body.spilled && spilledRef(payload)) {
    return await readSpilledPayload<T>(spilledRef(payload) as string, root);
  }
  return payload as T;
}

/** 读回超长逐字稿正文；文件不在时退回事件里保留的前缀。 */
export async function readMessageText(
  message: { text?: string | null; text_ref?: string | null },
  root = spillRoot(),
): Promise<string> {
  const ref = message.text_ref;
  if (typeof ref === "string" && SPILL_NAME.test(ref)) {
    const full = await readRef(ref, root);
    if (full !== null) return full;
  }
  return typeof message.text === "string" ? message.text : "";
}

export type ArchiveSession = {
  id: string;
  title?: string | null;
  mode?: string | null;
  status?: string | null;
  voice_state?: string | null;
  phone_number?: string | null;
  reason?: string | null;
  created_at?: string | Date | null;
  ended_at?: string | Date | null;
  duration_ms?: number | string | null;
  template?: unknown;
  report?: unknown;
};

export type ArchiveMessage = {
  id: string;
  role: string;
  text?: string | null;
  text_ref?: string | null;
  interrupted?: boolean | null;
  created_at?: string | Date | null;
};

export type ArchiveEvent = {
  seq: number | string;
  kind: string;
  turn_id?: number | null;
  payload?: unknown;
  created_at?: string | Date | null;
};

export type CallArchiveInput = {
  session: ArchiveSession;
  messages: ArchiveMessage[];
  /** 已解析溢出的 payload（调用方负责 resolveEventPayload）。 */
  events: ArchiveEvent[];
  config?: Record<string, unknown> | null;
  archive?: Record<string, unknown> | null;
  result?: Record<string, unknown> | null;
};

export type CallArchive = {
  ok: true;
  call_id: string;
  header: {
    id: string;
    title: string;
    mode: string;
    status: string;
    voice_state: string | null;
    phone_number: string | null;
    reason: string | null;
    created_at: string | null;
    ended_at: string | null;
    duration_ms: number | null;
    template_id: string | null;
    template_title: string | null;
    template_version: number | null;
  };
  config: Record<string, unknown> | null;
  turns: { turn_id: number; events: { kind: string; created_at: string | null; payload: unknown }[] }[];
  transcript: {
    message_id: string;
    turn_id: number | null;
    speaker: "supplier" | "agent";
    text: string;
    text_ref: string | null;
    interrupted: boolean;
    created_at: string | null;
  }[];
  recording: { file: string; path: string | null } | null;
  result: { call_result: Record<string, unknown> | null; report: unknown; hangup_reason: string | null };
};

const iso = (value: string | Date | null | undefined): string | null =>
  value == null ? null : value instanceof Date ? value.toISOString() : String(value);

const speakerOf = (role: string): "supplier" | "agent" => (role === "user" ? "supplier" : "agent");

/**
 * 拼装六类记录。顺序与条数都不裁剪：档案要能完整复盘一通电话。
 */
export function buildCallArchive(input: CallArchiveInput): CallArchive {
  const { session, messages, events } = input;
  const tpl = (session.template || {}) as { id?: unknown; title?: unknown; version?: unknown };

  const byTurn = new Map<number, CallArchive["turns"][number]>();
  for (const event of events) {
    if (typeof event.turn_id !== "number") continue;
    const bucket = byTurn.get(event.turn_id) || { turn_id: event.turn_id, events: [] };
    bucket.events.push({
      kind: event.kind,
      created_at: iso(event.created_at),
      payload: event.payload ?? null,
    });
    byTurn.set(event.turn_id, bucket);
  }

  // 轮次编号与运行时一致：对方每说一段算一轮，从 0 开始；AI 回复归到所在轮。
  let turn = -1;
  const transcript = messages.map((message) => {
    if (message.role === "user") turn += 1;
    return {
      message_id: message.id,
      turn_id: turn >= 0 ? turn : null,
      speaker: speakerOf(message.role),
      text: typeof message.text === "string" ? message.text : "",
      text_ref: typeof message.text_ref === "string" ? message.text_ref : null,
      interrupted: Boolean(message.interrupted),
      created_at: iso(message.created_at),
    };
  });

  const archiveRecording = (input.archive?.recording || null) as
    | { file?: unknown; path?: unknown }
    | null;
  const recording =
    archiveRecording && typeof archiveRecording.file === "string"
      ? {
          file: archiveRecording.file,
          path: typeof archiveRecording.path === "string" ? archiveRecording.path : null,
        }
      : null;

  const callResult = (input.result?.call_result || null) as Record<string, unknown> | null;

  return {
    ok: true,
    call_id: session.id,
    header: {
      id: session.id,
      title: String(session.title || ""),
      mode: String(session.mode || ""),
      status: String(session.status || ""),
      voice_state: session.voice_state ?? null,
      phone_number: session.phone_number ?? null,
      reason: session.reason ?? null,
      created_at: iso(session.created_at),
      ended_at: iso(session.ended_at),
      duration_ms:
        session.duration_ms == null || Number.isNaN(Number(session.duration_ms))
          ? null
          : Number(session.duration_ms),
      template_id: typeof tpl.id === "string" ? tpl.id : null,
      template_title: typeof tpl.title === "string" ? tpl.title : null,
      template_version: typeof tpl.version === "number" ? tpl.version : null,
    },
    config: input.config ?? null,
    turns: [...byTurn.values()].sort((a, b) => a.turn_id - b.turn_id),
    transcript,
    recording,
    result: {
      call_result: callResult,
      report: session.report ?? null,
      hangup_reason:
        (callResult?.hangup_reason as string | undefined) ??
        (input.archive?.reason as string | undefined) ??
        session.reason ??
        null,
    },
  };
}
