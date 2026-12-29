/**
 * 麦克风实时测试抽屉的纯助手（W1 Day 3 · Module 2B）。
 *
 * 单独成文件的原因：node --test 的 TypeScript 类型剥离不处理 JSX，无法直接
 * import .tsx；抽屉文件（LiveVoiceTestDrawer.tsx）会原样 re-export 这里的一切，
 * 对 TS 使用方保持「从抽屉导出」的契约。只放纯函数/纯类型，不 import React。
 */

/** 抽屉连接会话的状态全集。 */
export type VoiceSessionState = "idle" | "connecting" | "connected" | "error" | "closed";

/** 驱动状态机的事件（与 LiveKit 回调 / 用户按钮一一对应）。 */
export type VoiceSessionEvent =
  | "start" // 点「开始语音测试」
  | "connected_ok" // room.connect + 开麦都成功
  | "connect_failed" // 取令牌 / 连接 / 开麦任一步失败
  | "hangup" // 用户点「挂断结束」
  | "remote_closed" // RoomEvent.Disconnected（对方/网络断开）
  | "reset"; // 抽屉重新打开时复位

/** 状态迁移表：不在表内的组合一律原地不动（防御旧异步回调闪回旧状态）。 */
const TRANSITIONS: Record<VoiceSessionState, Partial<Record<VoiceSessionEvent, VoiceSessionState>>> = {
  idle: { start: "connecting" },
  connecting: {
    connected_ok: "connected",
    connect_failed: "error",
    hangup: "closed", // 连接中允许取消
    remote_closed: "error", // 接通前对端断开按失败算
  },
  connected: {
    hangup: "closed",
    remote_closed: "closed",
    connect_failed: "error",
  },
  error: { start: "connecting", reset: "idle" },
  closed: { start: "connecting", reset: "idle" },
};

/** 纯状态机：返回下一个状态；非法迁移返回当前状态。 */
export function nextVoiceSessionState(
  current: VoiceSessionState,
  event: VoiceSessionEvent,
): VoiceSessionState {
  return TRANSITIONS[current]?.[event] ?? current;
}

export const VOICE_ERR_MIC = "无法访问麦克风：请在浏览器地址栏允许麦克风权限后重试";
export const VOICE_ERR_LIVEKIT =
  "LiveKit 未配置：请在服务器环境变量中设置 LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET";
export const VOICE_ERR_SAVE_FIRST = "请先保存人设并填写开场白后再试";
export const VOICE_ERR_GENERIC = "连接失败，请检查网络后重试";

const MIC_MESSAGE_PATTERN = /permission|权限|麦克风|microphone|NotAllowed/i;

/**
 * 把连接链路上任何一环的错误映射成一句给用户看的中文提示。
 *
 * 兼容三类形状（抽屉的 fetch/JSON 解析路径会把 HTTP 状态挂到 Error 上）：
 * - getUserMedia/LiveKit 抛的 DOMException（`name === "NotAllowedError"`，或
 *   message 含权限关键词）→ 麦克风权限提示；
 * - 带 `status`（HTTP 状态码）/`code`（路由 error 字段）的对象或 Error：
 *   503 / livekit_not_configured → LiveKit 未配置；
 *   400 + opening_template_required / agent_not_found → 先保存人设；
 * - 其余一切（网络断开、超时、未知）→ 通用重试提示。
 */
export function mapVoiceConnectError(err: unknown): string {
  if (err !== null && typeof err === "object") {
    const record = err as Record<string, unknown>;
    const name = typeof record.name === "string" ? record.name : "";
    const message = typeof record.message === "string" ? record.message : "";
    if (name === "NotAllowedError" || MIC_MESSAGE_PATTERN.test(message)) {
      return VOICE_ERR_MIC;
    }
    const status = typeof record.status === "number" ? record.status : Number(record.status);
    const code = typeof record.code === "string" ? record.code : "";
    if (status === 503 || code === "livekit_not_configured") {
      return VOICE_ERR_LIVEKIT;
    }
    if (status === 400 && (code === "opening_template_required" || code === "agent_not_found")) {
      return VOICE_ERR_SAVE_FIRST;
    }
  }
  return VOICE_ERR_GENERIC;
}

export interface VoiceTranscriptTurn {
  id: number;
  role: "ai" | "customer" | "system";
  text: string;
  segmentId?: string;
  final?: boolean;
}

export interface IncomingVoiceTurn {
  role: "ai" | "customer" | "system";
  text: string;
  segmentId?: string;
  final?: boolean;
}

/**
 * 流式字幕合并器：
 * 1) 带 segmentId 的增量分段（LiveKit TranscriptionReceived）：按 (segmentId, role) 原地更新同一气泡，
 *    不再把「您 → 您好 → 您好，我…」拆成几十个气泡；
 * 2) 无 segmentId 的终稿（DataReceived 推送）：若最近 3 条中已有同角色相同/包含文本，原地去重更新，
 *    防止 TranscriptionReceived 与 DataReceived 双路到达时重复刷出两条一样的气泡。
 */
export function upsertVoiceTurn(
  turns: VoiceTranscriptTurn[],
  incoming: IncomingVoiceTurn,
  nextId: () => number,
  maxTurns = 200,
): VoiceTranscriptTurn[] {
  const clean = incoming.text.trim();
  if (!clean) return turns;
  const segId = incoming.segmentId?.trim() || undefined;

  if (segId) {
    const idx = turns.findIndex((t) => t.segmentId === segId && t.role === incoming.role);
    if (idx !== -1) {
      const next = turns.slice();
      next[idx] = {
        ...next[idx],
        text: clean,
        final: incoming.final ?? next[idx].final,
      };
      return next;
    }
  } else {
    const lookbackStart = Math.max(0, turns.length - 4);
    for (let i = turns.length - 1; i >= lookbackStart; i -= 1) {
      const prev = turns[i];
      if (prev.role !== incoming.role) continue;
      if (prev.text === clean || clean.startsWith(prev.text) || prev.text.startsWith(clean)) {
        const next = turns.slice();
        next[i] = {
          ...prev,
          text: clean.length >= prev.text.length ? clean : prev.text,
          final: true,
        };
        return next;
      }
      break;
    }
  }

  const created: VoiceTranscriptTurn = {
    id: nextId(),
    role: incoming.role,
    text: clean,
    ...(segId ? { segmentId: segId } : {}),
    ...(incoming.final !== undefined ? { final: incoming.final } : {}),
  };
  return [...turns.slice(-(maxTurns - 1)), created];
}

export interface VoiceBadCaseSavePayload {
  action: "save";
  script: {
    agent_id: string;
    title: string;
    turns: Array<{ role: "customer"; text: string; delay_ms: number }>;
    expectations: {
      must_not_hangup_before_turn: number;
      expected_grade: string | null;
      must_extract_fields: string[];
    };
  };
}

/**
 * 把「语音对话测试」中刚录到的客户 ASR 话轮打包为 POST /api/inquiry-v2/eval-scripts (action="save") 请求体。
 * 若 0 条客户话轮返回 null，前端禁用按钮避免存入空坏案例。
 */
export function buildVoiceBadCaseSavePayload(
  agentId: string,
  agentName: string,
  turns: VoiceTranscriptTurn[],
): VoiceBadCaseSavePayload | null {
  const cleanAgentId = String(agentId ?? "").trim();
  if (!cleanAgentId) return null;
  const customerTurns = turns
    .filter((t) => t.role === "customer" && typeof t.text === "string" && t.text.trim().length > 0)
    .map((t) => ({ role: "customer" as const, text: t.text.trim(), delay_ms: 400 }));
  if (customerTurns.length === 0) return null;

  const shortName = String(agentName ?? "").trim().slice(0, 20) || cleanAgentId;
  const preview = customerTurns[0].text.slice(0, 14);
  return {
    action: "save",
    script: {
      agent_id: cleanAgentId,
      title: `语音复盘：${shortName}（${preview}）`,
      turns: customerTurns,
      expectations: {
        must_not_hangup_before_turn: customerTurns.length,
        expected_grade: null,
        must_extract_fields: [],
      },
    },
  };
}

/**
 * 格式化语音对话测试面板展示的实际 TTS 音色，避免写死某个具体音色名。
 */
export function formatVoiceDisplayLabel(ttsVoice: string | null | undefined): string {
  const clean = String(ttsVoice ?? "").trim();
  return clean || "默认语音音色";
}

export interface BatchReplayItemResult {
  script_id: string;
  title: string;
  passed: boolean;
  error?: string | null;
  diffs?: Array<{ field: string; expected?: unknown; actual?: unknown }>;
  traceTurns?: Array<Record<string, unknown>>;
}

export interface BatchReplaySummary {
  total: number;
  passed: number;
  failed: number;
  passRate: number;
  failedIds: string[];
  label: string;
}

/**
 * 汇总「全库轮播复跑」结果：计算总数、通过数、失败数、通过率（整数百分比）及失败脚本 ID 列表。
 * 任意带 error 的条目一律按失败计，绝不误标为通过。
 */
export function summarizeBatchReplayResults(
  results: ReadonlyArray<BatchReplayItemResult>,
): BatchReplaySummary {
  const total = results.length;
  let passed = 0;
  const failedIds: string[] = [];

  for (const item of results) {
    const isPass = item.passed === true && !item.error;
    if (isPass) {
      passed += 1;
    } else {
      failedIds.push(item.script_id);
    }
  }

  const failed = total - passed;
  const passRate = total > 0 ? Math.round((passed / total) * 100) : 0;
  return {
    total,
    passed,
    failed,
    passRate,
    failedIds,
    label: `通过 ${passed} / ${total}`,
  };
}
