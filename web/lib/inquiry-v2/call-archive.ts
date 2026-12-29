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
    connected_at: string | null;
    ended_at: string | null;
    duration_ms: number | null;
    template_id: string | null;
    template_title: string | null;
    template_version: number | null;
    agent_id: string | null;
  };
  config: Record<string, unknown> | null;
  turns: { turn_id: number; events: { kind: string; created_at: string | null; payload: unknown }[] }[];
  /** 全链路白盒：一轮一卡（喂了什么 → 吐了什么 → 为什么）。上线前的通话为空数组。 */
  trace: TurnTraceCard[];
  transcript: {
    message_id: string;
    turn_id: number | null;
    speaker: "supplier" | "agent";
    text: string;
    text_ref: string | null;
    interrupted: boolean;
    created_at: string | null;
    asr_latency_ms: number | null;
  }[];
  recording: { file: string; path: string | null } | null;
  result: { call_result: Record<string, unknown> | null; report: unknown; hangup_reason: string | null };
  /** 可选遥测与质检摘要（旧通话安全降级为 null，不出现 NaN）。 */
  telemetry: {
    tts_cost_cny_est: number | null;
    qa_status: string | null;
    qa_error: string | null;
    qa_report: Record<string, unknown> | null;
    score: Record<string, unknown> | null;
  };
};

export type ArchiveTelemetrySummary = {
  ttsCostCny: number | null;
  ttsCostLabel: string;
  qaStatus: string | null;
  qaError: string | null;
  qaGrade: string | null;
  hasValidScore: boolean;
  totalScore: number | null;
};

/**
 * 全链路白盒回放的一张卡。拼装规则与 `services/conversation/archive.py` 的
 * `build_turn_trace` 一一对应（两边用同一份夹具 tests/inquiry/l1_scenarios/turn_trace_fixture.json 锁住）：
 * 1. turn_context_snapshot 开一张卡（kind=llm），turn_seq 为主键；
 * 2. turn_output_snapshot 填同一 turn_seq 的 output，其 turn_id 拿去对账本事件；
 * 3. turn_policy_decision 里 action 为 canned / skip 的轮没有快照，单开一张卡；
 * 4. turn_played_summary / turn_latency 按 seq 顺序贴到最近一张「有 output 或 canned」且还没贴过的卡上；
 * 5. goal_manager_updated / v2_extract_latency 按 payload.turn_id == card.turn_id 贴；
 * 6. context 快照的 policy_action 是 canned / skip 时（文字侧没调主脑的轮）kind 就用它们；
    output 里的 goal_after（文字侧记账在回合内完成）原样放进 card.goal_after，
    final=false 的 output 是被复读守卫丢弃的那次调用（自己一张卡）。
 */
export type TurnTraceCard = {
  kind: "llm" | "canned" | "skip";
  turn_seq: number | null;
  turn_id: number | null;
  user_message_id: string | null;
  entry: string | null;
  user_text: string;
  policy_action: string | null;
  policy_reason: string | null;
  turn_mode: string | null;
  turn_mode_reason: string | null;
  state: string | null;
  repeat_guard_fired: boolean;
  context: TraceContext | null;
  goal_before: { confirmed?: string[]; missing?: string[]; followup?: string[] } | null;
  ledger_turn_id: number | null;
  output: TraceOutput | null;
  played: { actual_played_text?: string; filler_text?: string; interrupted?: boolean } | null;
  latency: Record<string, unknown> | null;
  ledger_after: TraceLedger | null;
  goal_after: { confirmed?: string[]; missing?: string[]; followup?: string[] } | null;
};

export type TraceLedgerGoal = { label?: string; status?: string; value?: unknown };
export type TraceLedger = {
  goals?: TraceLedgerGoal[];
  done?: number;
  total?: number;
  extract_latency?: number;
  turn_to_extract_done?: number;
};

export type TraceContext = {
  n_items?: number;
  n_system?: number;
  static_head_chars?: number;
  static_head_sha1?: string;
  static_head?: string;
  situation?: string | null;
  guideline?: string | null;
  repeat_guard?: string | null;
  other_system?: { head?: string; text?: string }[];
  last4?: { role: string; chars: number; interrupted: boolean; head: string }[];
};

export type TraceOutput = {
  turn_seq?: number;
  raw_llm_text?: string;
  tts_text?: string;
  robotic_hits?: string[];
  read_note?: string | null;
  repeat_guard_next?: string | null;
  cancelled?: boolean;
  elapsed_ms?: number;
  final?: boolean;
  regenerated?: boolean;
  extract_ms?: number | null;
};

const TRACE_KINDS = new Set([
  "voice.turn_context_snapshot",
  "voice.turn_output_snapshot",
  "voice.turn_policy_decision",
  "voice.turn_played_summary",
  "voice.turn_latency",
  "voice.goal_manager_updated",
  "voice.v2_extract_latency",
]);

const num = (value: unknown): number | null => (typeof value === "number" ? value : null);
const str = (value: unknown, fallback = ""): string => (typeof value === "string" ? value : fallback);

/** 把一通电话的事件拼成「一轮一卡」；输入必须已按 seq 排好且 payload 已解析溢出。 */
export function buildTurnTrace(events: ArchiveEvent[]): TurnTraceCard[] {
  const cards: TurnTraceCard[] = [];
  const bySeq = new Map<number, TurnTraceCard>();
  const latest = (pred: (card: TurnTraceCard) => boolean): TurnTraceCard | undefined => {
    for (let i = cards.length - 1; i >= 0; i--) if (pred(cards[i])) return cards[i];
    return undefined;
  };

  for (const event of events) {
    if (!TRACE_KINDS.has(event.kind)) continue;
    const payload = (event.payload ?? {}) as Record<string, unknown>;
    switch (event.kind) {
      case "voice.turn_context_snapshot": {
        const action = typeof payload.policy_action === "string" ? payload.policy_action : "";
        const card: TurnTraceCard = {
          kind: action === "canned" || action === "skip" ? action : "llm",
          turn_seq: num(payload.turn_seq),
          turn_id: num(payload.turn_id),
          user_message_id: typeof payload.user_message_id === "string" ? payload.user_message_id : null,
          entry: typeof payload.entry === "string" ? payload.entry : null,
          user_text: str(payload.user_text),
          policy_action: typeof payload.policy_action === "string" ? payload.policy_action : null,
          policy_reason: typeof payload.policy_reason === "string" ? payload.policy_reason : null,
          turn_mode: typeof payload.turn_mode === "string" ? payload.turn_mode : null,
          turn_mode_reason: typeof payload.turn_mode_reason === "string" ? payload.turn_mode_reason : null,
          state: typeof payload.state === "string" ? payload.state : null,
          repeat_guard_fired: Boolean(payload.repeat_guard_fired),
          context: (payload.chat_ctx as TraceContext) ?? null,
          goal_before: (payload.goal_before as TurnTraceCard["goal_before"]) ?? null,
          ledger_turn_id: num(payload.ledger_turn_id),
          output: null,
          played: null,
          latency: null,
          ledger_after: null,
          goal_after: null,
        };
        cards.push(card);
        if (card.turn_seq !== null) bySeq.set(card.turn_seq, card);
        break;
      }
      case "voice.turn_output_snapshot": {
        const seq = num(payload.turn_seq);
        const card = seq === null ? undefined : bySeq.get(seq);
        if (!card) break;
        card.output = payload as unknown as TraceOutput;
        if (payload.goal_after) card.goal_after = payload.goal_after as TurnTraceCard["goal_after"];
        card.turn_id = num(payload.turn_id) ?? card.turn_id;
        break;
      }
      case "voice.turn_policy_decision": {
        const action = str(payload.action);
        if (action !== "canned" && action !== "skip") break;
        cards.push({
          kind: action,
          turn_seq: null,
          turn_id: num(event.turn_id),
          user_message_id: null,
          entry: null,
          user_text: str(payload.user_text),
          policy_action: action,
          policy_reason: typeof payload.reason === "string" ? payload.reason : null,
          turn_mode: null,
          turn_mode_reason: null,
          state: null,
          repeat_guard_fired: false,
          context: null,
          goal_before: null,
          ledger_turn_id: null,
          output: null,
          played: null,
          latency: null,
          ledger_after: null,
          goal_after: null,
        });
        break;
      }
      case "voice.turn_played_summary": {
        const card = latest((c) => c.played === null && (c.output !== null || c.kind === "canned"));
        if (card) card.played = payload as TurnTraceCard["played"];
        break;
      }
      case "voice.turn_latency": {
        const card = latest((c) => c.latency === null && c.output !== null);
        if (card) card.latency = payload;
        break;
      }
      case "voice.goal_manager_updated":
      case "voice.v2_extract_latency": {
        const turnId = num(payload.turn_id);
        const card = latest((c) => c.turn_id === turnId && c.output !== null);
        if (!card) break;
        const slot: NonNullable<TurnTraceCard["ledger_after"]> = card.ledger_after ?? {};
        card.ledger_after = slot;
        if ("goals" in payload) {
          slot.goals = payload.goals as TraceLedgerGoal[];
          slot.done = num(payload.done) ?? undefined;
          slot.total = num(payload.total) ?? undefined;
        } else {
          slot.extract_latency = num(payload.extract_latency) ?? undefined;
          slot.turn_to_extract_done = num(payload.turn_to_extract_done) ?? undefined;
        }
        break;
      }
    }
  }
  return cards;
}

const iso = (value: string | Date | null | undefined): string | null =>
  value == null ? null : value instanceof Date ? value.toISOString() : String(value);

const speakerOf = (role: string): "supplier" | "agent" => (role === "user" ? "supplier" : "agent");

const finiteNonNegative = (value: unknown): number | null =>
  typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;

const asRecord = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;

function extractAsrLatencyMs(payload: Record<string, unknown> | null): number | null {
  if (!payload) return null;
  const directMs =
    finiteNonNegative(payload.asr_latency_ms) ?? finiteNonNegative(payload.asr_ms);
  if (directMs !== null) return Math.round(directMs);

  const metrics = asRecord(payload.metrics);
  if (metrics) {
    const metricMs =
      finiteNonNegative(metrics.asr_latency_ms) ?? finiteNonNegative(metrics.asr_ms);
    if (metricMs !== null) return Math.round(metricMs);
    const metricDelaySec = finiteNonNegative(metrics.transcription_delay);
    if (metricDelaySec !== null) return Math.round(metricDelaySec * 1000);
  }

  const delaySec = finiteNonNegative(payload.transcription_delay);
  if (delaySec !== null) return Math.round(delaySec * 1000);

  return null;
}

function extractTtsCostCny(
  events: ArchiveEvent[],
  callResult: Record<string, unknown> | null,
  archive: Record<string, unknown> | null | undefined,
  result: Record<string, unknown> | null | undefined,
): number | null {
  for (let i = events.length - 1; i >= 0; i -= 1) {
    if (events[i].kind !== "voice.call_cost") continue;
    const p = asRecord(events[i].payload);
    if (!p) continue;
    const cost =
      finiteNonNegative(p.tts_cost_cny_est) ??
      finiteNonNegative(asRecord(p.cost_ledger)?.tts_cost_cny_est);
    if (cost !== null) return cost;
  }

  const sources = [callResult, asRecord(archive), asRecord(result)];
  for (const src of sources) {
    if (!src) continue;
    const cost =
      finiteNonNegative(asRecord(src.cost_ledger)?.tts_cost_cny_est) ??
      finiteNonNegative(src.tts_cost_cny_est);
    if (cost !== null) return cost;
  }
  return null;
}

/**
 * 纯函数：把档案遥测与质检对象整理为前端安全展示值（缺失字段一律降级，绝不输出 NaN）。
 */
export function summarizeArchiveTelemetry(
  archive: Pick<CallArchive, "telemetry"> | null | undefined,
): ArchiveTelemetrySummary {
  const telemetry = archive?.telemetry;
  const ttsCostCny = finiteNonNegative(telemetry?.tts_cost_cny_est);
  const ttsCostLabel = ttsCostCny !== null ? `¥${ttsCostCny.toFixed(3)}` : "—";

  const qaStatus =
    typeof telemetry?.qa_status === "string" && telemetry.qa_status.trim()
      ? telemetry.qa_status.trim()
      : null;
  const qaError =
    typeof telemetry?.qa_error === "string" && telemetry.qa_error.trim()
      ? telemetry.qa_error.trim()
      : null;

  const qaReport = asRecord(telemetry?.qa_report);
  const rawGrade = typeof qaReport?.grade === "string" ? qaReport.grade.trim().toUpperCase() : "";
  const qaGrade = rawGrade ? rawGrade : null;

  const score = asRecord(telemetry?.score);
  const dims = asRecord(score?.dimensions);
  let validAxes = 0;
  if (dims) {
    for (const v of Object.values(dims)) {
      if (typeof v === "number" && Number.isFinite(v)) validAxes += 1;
    }
  }
  const hasValidScore = Boolean(score && score.status === "ok" && validAxes >= 3);
  const totalScore =
    hasValidScore && typeof score?.total_score === "number" && Number.isFinite(score.total_score)
      ? score.total_score
      : null;

  return {
    ttsCostCny,
    ttsCostLabel,
    qaStatus,
    qaError,
    qaGrade,
    hasValidScore,
    totalScore,
  };
}

function nonEmptyString(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  return trimmed ? trimmed : null;
}

const EXPLICIT_NON_DEFAULT_HANGUP_REASONS = new Set([
  "operator_hangup",
  "agent_shutdown",
  "technical_error",
  "phone_rejected",
  "dial_rejected",
]);

function isExplicitNonDefaultHangupReason(reason: string | null): boolean {
  return reason !== null && EXPLICIT_NON_DEFAULT_HANGUP_REASONS.has(reason.toLowerCase());
}

function isDefaultedNormalCompletion(reason: string | null): boolean {
  return reason === null || reason.toLowerCase() === "normal_completion";
}

function resolveHangupReason(
  events: ArchiveEvent[],
  callResult: Record<string, unknown> | null,
  archive: Record<string, unknown> | null | undefined,
  sessionReason: string | null | undefined,
): string | null {
  const callResultReason = nonEmptyString(callResult?.hangup_reason);
  const archiveReason = nonEmptyString(archive?.reason);
  const explicitSessionReason = nonEmptyString(sessionReason);

  const hasOperatorHangupEvent = events.some(
    (ev) => ev.kind === "operator_hangup" || ev.kind === "voice.operator_hangup",
  );

  if (isDefaultedNormalCompletion(callResultReason)) {
    if (hasOperatorHangupEvent) return "operator_hangup";
    if (isExplicitNonDefaultHangupReason(explicitSessionReason)) return explicitSessionReason;
    if (isExplicitNonDefaultHangupReason(archiveReason)) return archiveReason;
  }

  return callResultReason ?? archiveReason ?? explicitSessionReason ?? null;
}

function extractGradeFromPayload(payload: unknown): string | null {
  const rec = asRecord(payload);
  if (!rec) return null;
  const directReport = asRecord(rec.qa_report);
  const nestedResult = asRecord(rec.call_result);
  const nestedReport = asRecord(nestedResult?.qa_report);
  const raw = nonEmptyString(directReport?.grade) ?? nonEmptyString(nestedReport?.grade);
  return raw ? raw.toUpperCase() : null;
}

export type ExtractedCallSummary = {
  profile_id: string | null;
  supplier_name: string | null;
  recommended_model: string | null;
  price: string | null;
  stock: string | null;
  invoice: string | null;
  contact: string | null;
  outcome: string | null;
  hangup_reason: string | null;
  agent_id: string | null;
  qa_grade: string | null;
  quote_summary: string | null;
  delivery: string | null;
  config: string | null;
  deposit: string | null;
  rental: string | null;
  tax: string | null;
  wechat: string | null;
};

/**
 * 纯函数：从已解析溢出的 call_result_event 与模板中提取通话列表摘要（含 agent_id 与 qa_grade）。
 */
export function extractCallSummary(
  template: unknown,
  resultPayload: unknown,
  opts?: {
    sessionReason?: string | null;
    callResultSeq?: number | string | null;
    qaRetryEvent?: unknown;
    qaRetrySeq?: number | string | null;
  },
): ExtractedCallSummary {
  const tpl = (template || {}) as {
    agent_id?: unknown;
    call_task_spec?: {
      profile_id?: unknown;
      supplier?: { name?: unknown };
    };
  };
  const profileId = nonEmptyString(tpl.call_task_spec?.profile_id);
  const supplierName = nonEmptyString(tpl.call_task_spec?.supplier?.name);

  const resolvedRec = asRecord(resultPayload);
  const cr = (asRecord(resolvedRec?.call_result) || null) as {
    call_outcome?: unknown;
    hangup_reason?: unknown;
    agent_id?: unknown;
    offers?: Array<Record<string, unknown>>;
    unresolved_goals?: Array<Record<string, unknown>>;
    raw_fields?: Record<string, unknown>;
    notes?: unknown;
  } | null;

  const firstOffer = Array.isArray(cr?.offers) && cr.offers.length > 0 ? cr.offers[0] : null;
  const offerNotes =
    firstOffer?.notes && typeof firstOffer.notes === "object"
      ? (firstOffer.notes as Record<string, unknown>)
      : null;

  const pickStr = (...candidates: unknown[]): string | null => {
    for (const c of candidates) {
      if (typeof c === "string" && c.trim()) return c.trim();
      if (typeof c === "number" && Number.isFinite(c)) return String(c);
      if (typeof c === "boolean") return c ? "是" : "否";
    }
    return null;
  };

  const agentId =
    nonEmptyString(tpl.agent_id) ??
    nonEmptyString(cr?.agent_id) ??
    nonEmptyString(resolvedRec?.agent_id);

  const resultGrade = extractGradeFromPayload(resolvedRec);
  const retryGrade = extractGradeFromPayload(opts?.qaRetryEvent);
  const resultSeq = opts?.callResultSeq != null ? Number(opts.callResultSeq) : null;
  const retrySeq = opts?.qaRetrySeq != null ? Number(opts.qaRetrySeq) : null;
  const retryIsNewer =
    retryGrade !== null &&
    (resultSeq === null ||
      Number.isNaN(resultSeq) ||
      (retrySeq !== null && !Number.isNaN(retrySeq) && retrySeq > resultSeq));
  const qaGrade = retryIsNewer ? retryGrade : (resultGrade ?? retryGrade);

  const hangupReason = resolveHangupReason([], cr as Record<string, unknown> | null, null, opts?.sessionReason);

  const rawFields = asRecord(cr?.raw_fields);
  const qaReport = asRecord(resolvedRec?.qa_report) ?? asRecord((cr as Record<string, unknown> | null)?.qa_report);
  const qaExtracted = asRecord(qaReport?.extracted_fields);

  const config = pickStr(
    offerNotes?.config,
    firstOffer?.config,
    rawFields?.config,
    qaExtracted?.config,
    firstOffer?.recommended_model,
    firstOffer?.model,
    firstOffer?.label,
  );
  const rental = pickStr(
    firstOffer?.monthly_rent,
    offerNotes?.monthly_rent,
    firstOffer?.rental,
    rawFields?.monthly_rent,
    rawFields?.rental,
    qaExtracted?.monthly_rent,
    qaExtracted?.rental,
    firstOffer?.unit_price,
    firstOffer?.price,
  );
  const deposit = pickStr(
    firstOffer?.deposit,
    offerNotes?.deposit,
    rawFields?.deposit,
    qaExtracted?.deposit,
  );
  const tax = pickStr(
    firstOffer?.invoice_support,
    offerNotes?.invoice_support,
    firstOffer?.tax,
    offerNotes?.tax,
    rawFields?.tax,
    rawFields?.invoice,
    qaExtracted?.tax,
    firstOffer?.invoice,
  );
  const delivery = pickStr(
    firstOffer?.delivery,
    offerNotes?.delivery,
    firstOffer?.lead_time,
    offerNotes?.lead_time,
    rawFields?.delivery,
    qaExtracted?.delivery,
    firstOffer?.stock_status,
    firstOffer?.stock,
  );
  const wechat = pickStr(
    offerNotes?.written_quote_contact,
    firstOffer?.wechat,
    offerNotes?.wechat,
    rawFields?.wechat,
    qaExtracted?.wechat,
    firstOffer?.contact,
  );

  const quoteParts = [
    rental ? `月租 ${rental}` : null,
    deposit ? `押金 ${deposit}` : null,
    tax ? `税票 ${tax}` : null,
    delivery ? `交付 ${delivery}` : null,
    wechat ? `微信 ${wechat}` : null,
  ].filter(Boolean);
  const quoteSummary =
    pickStr(firstOffer?.quote_summary, offerNotes?.quote_summary, rawFields?.quote_summary) ??
    (quoteParts.length > 0 ? quoteParts.join("；") : null);

  return {
    profile_id: profileId,
    supplier_name: supplierName,
    recommended_model: pickStr(
      firstOffer?.recommended_model,
      firstOffer?.model,
      offerNotes?.recommended_model,
      firstOffer?.label,
    ),
    price: pickStr(
      firstOffer?.unit_price,
      firstOffer?.price,
      firstOffer?.monthly_rent,
      offerNotes?.unit_price,
    ),
    stock: pickStr(
      firstOffer?.stock_status,
      firstOffer?.stock,
      offerNotes?.stock_status,
    ),
    invoice: pickStr(
      firstOffer?.invoice_support,
      offerNotes?.invoice_support,
      firstOffer?.invoice,
    ),
    contact: pickStr(
      offerNotes?.written_quote_contact,
      firstOffer?.contact,
      wechat,
    ),
    outcome: pickStr(cr?.call_outcome),
    hangup_reason: hangupReason,
    agent_id: agentId,
    qa_grade: qaGrade,
    quote_summary: quoteSummary,
    delivery,
    config,
    deposit,
    rental,
    tax,
    wechat,
  };
}

/**
 * 拼装六类记录。顺序与条数都不裁剪：档案要能完整复盘一通电话。
 */
export function buildCallArchive(input: CallArchiveInput): CallArchive {
  const { session, messages, events } = input;
  const tpl = (session.template || {}) as {
    id?: unknown;
    title?: unknown;
    version?: unknown;
    agent_id?: unknown;
  };

  const byTurn = new Map<number, CallArchive["turns"][number]>();
  const asrByMessageId = new Map<string, number>();
  const asrByTurnId = new Map<number, number>();

  for (const event of events) {
    if (event.kind === "voice.turn_timing" || event.kind === "voice.turn_latency") {
      const payload = asRecord(event.payload);
      const asrMs = extractAsrLatencyMs(payload);
      if (asrMs !== null) {
        const msgId = typeof payload?.message_id === "string" ? payload.message_id : null;
        if (msgId) asrByMessageId.set(msgId, asrMs);
        const turnId =
          typeof event.turn_id === "number"
            ? event.turn_id
            : typeof payload?.turn_id === "number"
              ? payload.turn_id
              : null;
        if (turnId !== null) asrByTurnId.set(turnId, asrMs);
      }
    }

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
    const speaker = speakerOf(message.role);
    const turnId = turn >= 0 ? turn : null;
    const asrLatencyMs =
      asrByMessageId.get(message.id) ??
      (speaker === "supplier" && turnId !== null ? (asrByTurnId.get(turnId) ?? null) : null);
    return {
      message_id: message.id,
      turn_id: turnId,
      speaker,
      text: typeof message.text === "string" ? message.text : "",
      text_ref: typeof message.text_ref === "string" ? message.text_ref : null,
      interrupted: Boolean(message.interrupted),
      created_at: iso(message.created_at),
      asr_latency_ms: asrLatencyMs,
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

  const callResult = asRecord(input.result?.call_result);
  const sessionReport = asRecord(session.report);
  const ttsCostCnyEst = extractTtsCostCny(events, callResult, input.archive, input.result);

  let latestCallResultIdx = -1;
  let latestCallResultSeq: number | null = null;
  let latestQaRetryIdx = -1;
  let latestQaRetrySeq: number | null = null;
  let latestQaRetryPayload: Record<string, unknown> | null = null;
  for (let i = 0; i < events.length; i += 1) {
    const ev = events[i];
    if (ev.kind === "voice.v2_call_result") {
      latestCallResultIdx = i;
      const s = Number(ev.seq);
      latestCallResultSeq = Number.isNaN(s) ? null : s;
    } else if (ev.kind === "voice.qa_retry_completed") {
      const rec = asRecord(ev.payload);
      if (rec) {
        latestQaRetryIdx = i;
        const s = Number(ev.seq);
        latestQaRetrySeq = Number.isNaN(s) ? null : s;
        latestQaRetryPayload = rec;
      }
    }
  }
  const qaRetryIsNewer =
    latestQaRetryPayload !== null &&
    (latestCallResultIdx === -1 ||
      (latestQaRetrySeq !== null && latestCallResultSeq !== null
        ? latestQaRetrySeq > latestCallResultSeq
        : latestQaRetryIdx > latestCallResultIdx));

  let qaStatus =
    nonEmptyString(input.result?.qa_status) ??
    nonEmptyString(callResult?.qa_status) ??
    nonEmptyString(input.archive?.qa_status) ??
    nonEmptyString(sessionReport?.qa_status);
  let qaError =
    nonEmptyString(input.result?.qa_error) ??
    nonEmptyString(callResult?.qa_error) ??
    nonEmptyString(input.archive?.qa_error) ??
    nonEmptyString(sessionReport?.qa_error);
  let qaReport =
    asRecord(callResult?.qa_report) ??
    asRecord(input.result?.qa_report) ??
    asRecord(input.archive?.qa_report) ??
    asRecord(sessionReport?.qa_report);
  let score =
    asRecord(callResult?.score) ??
    asRecord(input.result?.score) ??
    asRecord(input.archive?.score) ??
    asRecord(sessionReport?.score);

  if (qaRetryIsNewer && latestQaRetryPayload) {
    qaStatus = nonEmptyString(latestQaRetryPayload.qa_status) ?? "completed";
    qaError = nonEmptyString(latestQaRetryPayload.qa_error) ?? null;
    qaReport = asRecord(latestQaRetryPayload.qa_report) ?? qaReport;
    score = asRecord(latestQaRetryPayload.score) ?? score;
  }

  const agentId =
    nonEmptyString(tpl.agent_id) ??
    nonEmptyString(input.config?.agent_id) ??
    nonEmptyString(callResult?.agent_id) ??
    nonEmptyString(input.result?.agent_id) ??
    nonEmptyString(sessionReport?.agent_id) ??
    nonEmptyString(input.archive?.agent_id);

  let connectedAt: string | null = null;
  for (const ev of events) {
    const kind = String(ev.kind || "").trim().toLowerCase();
    if (kind === "phone.state" || kind === "voice.phone_state") {
      const payload = asRecord(ev.payload);
      const st = String(payload?.state ?? payload?.phone_state ?? "").trim().toLowerCase();
      if (st === "connected") {
        connectedAt = iso(ev.created_at);
        if (connectedAt) break;
      }
    }
  }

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
      connected_at: connectedAt,
      ended_at: iso(session.ended_at),
      duration_ms:
        session.duration_ms == null || Number.isNaN(Number(session.duration_ms))
          ? null
          : Number(session.duration_ms),
      template_id: typeof tpl.id === "string" ? tpl.id : null,
      template_title: typeof tpl.title === "string" ? tpl.title : null,
      template_version: typeof tpl.version === "number" ? tpl.version : null,
      agent_id: agentId,
    },
    config: input.config ?? null,
    turns: [...byTurn.values()].sort((a, b) => a.turn_id - b.turn_id),
    trace: buildTurnTrace(events),
    transcript,
    recording,
    result: {
      call_result: callResult,
      report: session.report ?? null,
      hangup_reason: resolveHangupReason(events, callResult, input.archive, session.reason),
    },
    telemetry: {
      tts_cost_cny_est: ttsCostCnyEst,
      qa_status: qaStatus,
      qa_error: qaError,
      qa_report: qaReport,
      score,
    },
  };
}
