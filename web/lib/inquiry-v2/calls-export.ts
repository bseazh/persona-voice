export type CallSummaryRow = {
  id: string;
  title: string;
  status: string;
  voice_state: string | null;
  phone_number: string | null;
  reason: string | null;
  created_at: string;
  ended_at: string | null;
  duration_ms: number | null;
  message_count: number;
  agent_id?: string | null;
  qa_grade?: string | null;
  recording: { available: boolean; size: number | null; url: string | null };
  summary: {
    profile_id: string | null;
    supplier_name: string | null;
    recommended_model: string | null;
    price: string | null;
    stock: string | null;
    invoice: string | null;
    contact: string | null;
    outcome: string | null;
    hangup_reason: string | null;
    agent_id?: string | null;
    qa_grade?: string | null;
    quote_summary?: string | null;
    delivery?: string | null;
    config?: string | null;
  };
};

export interface BadCaseExtractPayload {
  action: "extract";
  session_id: string;
  title: string;
  agent_id: string;
  transcript: Array<{ role: "customer" | "ai"; text: string }>;
}

/**
 * Build a 1-click redial link to `/consult-v2/phone` with `agent_id` & `number`.
 * Omits empty params and never carries any stale `session_id`.
 */
export function buildCallRedialHref(input: {
  agentId?: string | null;
  phoneNumber?: string | null;
}): string {
  const params = new URLSearchParams();
  const agentId = typeof input?.agentId === "string" ? input.agentId.trim() : "";
  const phoneNumber = typeof input?.phoneNumber === "string" ? input.phoneNumber.trim() : "";
  if (agentId) params.set("agent_id", agentId);
  if (phoneNumber) params.set("number", phoneNumber);
  const qs = params.toString();
  return qs ? `/consult-v2/phone?${qs}` : "/consult-v2/phone";
}

/**
 * Build `POST /api/inquiry-v2/eval-scripts` (`action="extract"`) payload from
 * an archive detail. Returns `null` when customer turns == 0 so UI can disable/warn cleanly.
 */
export function buildBadCaseExtractPayload(
  detail: {
    call_id?: string | null;
    header?: {
      id?: string | null;
      title?: string | null;
      agent_id?: string | null;
    } | null;
    transcript?: Array<{
      speaker?: string | null;
      role?: string | null;
      text?: string | null;
    }> | null;
  } | null | undefined,
): BadCaseExtractPayload | null {
  if (!detail || typeof detail !== "object") return null;
  const sessionId = (detail.call_id || detail.header?.id || "").trim();
  if (!sessionId || !Array.isArray(detail.transcript)) return null;

  const mapped: Array<{ role: "customer" | "ai"; text: string }> = [];
  let customerTurns = 0;
  for (const item of detail.transcript) {
    if (!item || typeof item !== "object") continue;
    const text = typeof item.text === "string" ? item.text.trim() : "";
    if (!text) continue;
    const isCustomer = item.speaker === "supplier" || item.role === "customer";
    const role: "customer" | "ai" = isCustomer ? "customer" : "ai";
    if (isCustomer) customerTurns += 1;
    mapped.push({ role, text });
  }
  if (customerTurns === 0) return null;

  const title = (detail.header?.title || "").trim() || sessionId;
  const agentId = (detail.header?.agent_id || "").trim();
  return {
    action: "extract",
    session_id: sessionId,
    title,
    agent_id: agentId,
    transcript: mapped,
  };
}

const HANGUP_LABEL_MAP: Record<string, string> = {
  normal_completion: "正常结束",
  time_limit_reached: "正常结束",
  wrong_number: "正常结束",
  supplier_not_matched: "正常结束",
  user_stopped: "正常结束",
  all_questions_answered: "正常结束",
  participant_disconnected: "正常结束",
  operator_hangup: "人工紧急挂断",
  f_wrong_number: "正常结束",
  no_answer: "无人接听",
  voicemail: "小助理拦截",
  f_assistant: "小助理拦截",
  hello_streak_wechat_hangup: "小助理拦截",
  supplier_rejected: "暴躁挂断",
  e_hostile: "暴躁挂断",
  technical_error: "线路异常",
  voice_provider_error: "线路异常",
  agent_shutdown: "线路异常",
  phone_rejected: "线路异常",
};

function formatHangupReasonLabel(
  hangupReason: string | null | undefined,
  fallbackReason?: string | null,
): string {
  const raw = (hangupReason || fallbackReason || "").trim();
  if (!raw) return "";
  const lower = raw.toLowerCase();
  const colonIdx = lower.indexOf(":");
  const head = colonIdx >= 0 ? lower.slice(0, colonIdx) : lower;
  const tail = colonIdx >= 0 ? lower.slice(colonIdx + 1).trim() : "";
  if (colonIdx >= 0) {
    if (head === "assistant_intercept") return "小助理拦截";
    if (head === "llm_end_call") return "正常结束";
    if (head === "skill_hangup" && HANGUP_LABEL_MAP[tail]) return HANGUP_LABEL_MAP[tail];
  }
  return HANGUP_LABEL_MAP[lower] || raw;
}

export function formatDuration(ms: number | null): string {
  if (ms == null || !Number.isFinite(ms) || ms <= 0) return "—";
  const totalSec = Math.round(ms / 1000);
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return m > 0 ? `${m}分${s}秒` : `${s}秒`;
}

export function formatBytes(bytes: number | null): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes <= 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function statusLabel(row: Pick<CallSummaryRow, "status" | "voice_state" | "reason">): string {
  if (row.status === "active") return "通话中";
  if (row.voice_state === "ended" || row.status === "closed") return "已结束";
  return row.status || "未知";
}

function csvCell(value: string): string {
  const safe = value.replace(/\r?\n/g, " ");
  return /[",]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

function comparisonFields(row: CallSummaryRow) {
  const model = row.summary.recommended_model || row.summary.config || "";
  const stockOrDelivery = row.summary.stock || row.summary.delivery || "";
  const hangup = formatHangupReasonLabel(row.summary.hangup_reason, row.reason);
  const qaGrade = (row.summary.qa_grade || row.qa_grade || "").trim();
  const quoteSummary = row.summary.quote_summary || row.summary.delivery || row.summary.outcome || "";
  return { model, stockOrDelivery, hangup, qaGrade, quoteSummary };
}

export function buildCallsCsv(rows: CallSummaryRow[]): string {
  const header = [
    "厂家/标题",
    "联系电话",
    "模板",
    "推荐型号",
    "价格",
    "现货/交期",
    "专票",
    "联系方式",
    "状态",
    "时长",
    "消息数",
    "有录音",
    "通话编号",
    "挂断原因",
    "质检评级",
    "报价/交付摘要",
  ];
  const body = rows.map((row) => {
    const f = comparisonFields(row);
    return [
      row.summary.supplier_name || row.title || "未命名通话",
      row.phone_number || "",
      row.summary.profile_id || "",
      f.model,
      row.summary.price || "",
      f.stockOrDelivery,
      row.summary.invoice || "",
      row.summary.contact || "",
      statusLabel(row),
      formatDuration(row.duration_ms),
      String(row.message_count),
      row.recording.available ? "是" : "否",
      row.id,
      f.hangup,
      f.qaGrade,
      f.quoteSummary,
    ];
  });
  return [header, ...body].map((line) => line.map(csvCell).join(",")).join("\n");
}

function mdCell(value: string): string {
  return value.replace(/\|/g, "\\|").replace(/\r?\n/g, " ") || "—";
}

export function buildCallsMarkdown(rows: CallSummaryRow[]): string {
  const lines = [
    "| 厂家/标题 | 联系电话 | 推荐型号 | 价格 | 现货/交期 | 专票 | 状态 | 时长 | 录音 | 挂断原因 | 质检评级 | 报价/交付摘要 |",
    "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
  ];
  for (const row of rows) {
    const f = comparisonFields(row);
    lines.push(
      `| ${[
        row.summary.supplier_name || row.title || "未命名通话",
        row.phone_number || "—",
        f.model || "—",
        row.summary.price || "—",
        f.stockOrDelivery || "—",
        row.summary.invoice || "—",
        statusLabel(row),
        formatDuration(row.duration_ms),
        row.recording.available ? "有录音" : "无",
        f.hangup || "—",
        f.qaGrade || "—",
        f.quoteSummary || "—",
      ]
        .map(mdCell)
        .join(" | ")} |`,
    );
  }
  return lines.join("\n");
}
