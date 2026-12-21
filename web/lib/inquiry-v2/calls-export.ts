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
  };
};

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
  ];
  const body = rows.map((row) => [
    row.summary.supplier_name || row.title || "未命名通话",
    row.phone_number || "",
    row.summary.profile_id || "",
    row.summary.recommended_model || "",
    row.summary.price || "",
    row.summary.stock || "",
    row.summary.invoice || "",
    row.summary.contact || "",
    statusLabel(row),
    formatDuration(row.duration_ms),
    String(row.message_count),
    row.recording.available ? "是" : "否",
    row.id,
  ]);
  return [header, ...body].map((line) => line.map(csvCell).join(",")).join("\n");
}

function mdCell(value: string): string {
  return value.replace(/\|/g, "\\|").replace(/\r?\n/g, " ") || "—";
}

export function buildCallsMarkdown(rows: CallSummaryRow[]): string {
  const lines = [
    "| 厂家/标题 | 联系电话 | 推荐型号 | 价格 | 现货/交期 | 专票 | 状态 | 时长 | 录音 |",
    "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
  ];
  for (const row of rows) {
    lines.push(
      `| ${[
        row.summary.supplier_name || row.title || "未命名通话",
        row.phone_number || "—",
        row.summary.recommended_model || "—",
        row.summary.price || "—",
        row.summary.stock || "—",
        row.summary.invoice || "—",
        statusLabel(row),
        formatDuration(row.duration_ms),
        row.recording.available ? "有录音" : "无",
      ]
        .map(mdCell)
        .join(" | ")} |`,
    );
  }
  return lines.join("\n");
}
