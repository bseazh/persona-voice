/**
 * Approved whitelist directory labels & dynamic buyer-facts presentation helpers.
 * Zero workstation-specific hardcoding for non-rental templates.
 */

export type LineType = "self" | "mobile" | "landline" | "400";

export interface WhitelistEntry {
  number: string;
  name: string;
  contact: string;
  lineType: LineType;
  note?: string;
}

export const APPROVED_WHITELIST_DIRECTORY: Record<string, WhitelistEntry> = {
  "19221659824": {
    number: "19221659824",
    name: "预演测试（本机）",
    contact: "你自己",
    lineType: "self",
    note: "建议外呼厂家前先拨一通验证话术与录音",
  },
  "13802559061": {
    number: "13802559061",
    name: "显控科技（深圳宝安）",
    contact: "张经理",
    lineType: "mobile",
    note: "手机直拨，推荐优先呼出",
  },
  "075526504053": {
    number: "075526504053",
    name: "亿维自动化（深圳南山）",
    contact: "业务咨询",
    lineType: "landline",
    note: "座机总机，如遇语音导航需人工转接",
  },
  "075586226822": {
    number: "075586226822",
    name: "合信技术（深圳南山）",
    contact: "总部转销售",
    lineType: "landline",
    note: "座机总机，如遇语音导航需人工转接",
  },
  "075526433338": {
    number: "075526433338",
    name: "雷赛智能（深圳南山）",
    contact: "总部转销售",
    lineType: "landline",
    note: "座机总机，如遇语音导航需人工转接",
  },
  "4007009997": {
    number: "4007009997",
    name: "英威腾（深圳光明）",
    contact: "工业自动化咨询",
    lineType: "400",
    note: "400 热线，如遇语音导航需人工转接",
  },
};

export function describeWhitelistNumber(number: string): WhitelistEntry {
  const clean = (number || "").replace(/\s+/g, "");
  if (APPROVED_WHITELIST_DIRECTORY[clean]) return APPROVED_WHITELIST_DIRECTORY[clean];
  if (/^400/.test(clean)) {
    return { number: clean, name: `400 热线`, contact: "", lineType: "400" };
  }
  if (/^0/.test(clean)) {
    return { number: clean, name: `座机总机`, contact: "", lineType: "landline" };
  }
  return { number: clean, name: `手机号码`, contact: "", lineType: "mobile" };
}

export function lineTypeBadge(lineType: LineType): string {
  switch (lineType) {
    case "self":
      return "预演自测";
    case "mobile":
      return "手机直拨";
    case "landline":
      return "总机（可能含导航）";
    case "400":
      return "400 热线（可能含导航）";
  }
}

const BUYER_FACT_LABELS: Record<string, string> = {
  company: "买方公司",
  caller_surname: "联系人姓氏",
  call_reason: "一句话来电原因",
  quantity: "数量",
  rental_plan: "租期计划",
  need_by: "到位时间",
  usage: "用途与场景",
  spec_floor: "规格参考",
  delivery_invoice: "交付与开票",
  wechat_mode: "加微信方式",
  wechat_remark: "加微信备注",
  followup_eta: "发资料时效",
  notes: "补充说明",
};

/**
 * Only show buyer facts that actually exist on the selected template
 * (plus notes if provided), avoiding rental-only labels on PLC templates.
 */
export function buyerFactEntriesForTemplate(
  facts: Record<string, unknown> | null | undefined,
): Array<{ key: string; label: string; value: string }> {
  if (!facts || typeof facts !== "object") return [];
  const entries: Array<{ key: string; label: string; value: string }> = [];
  for (const [key, raw] of Object.entries(facts)) {
    const value = typeof raw === "string" ? raw : raw == null ? "" : String(raw);
    if (!value.trim() && key !== "notes") continue;
    entries.push({
      key,
      label: BUYER_FACT_LABELS[key] || key,
      value,
    });
  }
  if (!entries.some((e) => e.key === "notes")) {
    entries.push({ key: "notes", label: "补充说明", value: "" });
  }
  return entries;
}

/**
 * URL 携带 ?agent_id= 或 ?number= 时直接落在步骤 2（dial），避免用户被拦在旧步骤 1 模板页。
 */
export function resolveInitialPhoneStep(params: {
  agentId?: string | null;
  number?: string | null;
}): "setup" | "dial" {
  const agentId = String(params?.agentId ?? "").trim();
  const number = String(params?.number ?? "").trim();
  return agentId || number ? "dial" : "setup";
}

export interface DialSnapshotInfo {
  mode: "agent" | "template";
  title: string;
  sourceLine: string;
  secondaryLine: string;
  openingLine: string;
  hotwords: string[];
}

/**
 * 构造步骤 2 右侧任务快照信息卡：人设直拨模式展示人设名/开场白/热词，不再泄露旧 PLC 模板。
 */
export function buildDialSnapshotInfo(params: {
  agentModeActive: boolean;
  selectedAgent?: {
    agent_id?: string | null;
    name?: string | null;
    opening_template?: string | null;
  } | null;
  agentHotwords?: readonly string[];
  legacyProfileId?: string | null;
  legacyFieldCount?: number;
  legacyOpening?: string | null;
}): DialSnapshotInfo {
  if (params.agentModeActive) {
    const agentName =
      String(params.selectedAgent?.name ?? "").trim() ||
      String(params.selectedAgent?.agent_id ?? "").trim() ||
      "已选人设";
    const hotwords = (params.agentHotwords ?? [])
      .map((w) => String(w ?? "").trim())
      .filter(Boolean);
    const opening = String(params.selectedAgent?.opening_template ?? "").trim();
    return {
      mode: "agent",
      title: "本次将下发的人设快照",
      sourceLine: `人设：${agentName}`,
      secondaryLine:
        hotwords.length > 0
          ? `领域热词（${hotwords.length}）：${hotwords.slice(0, 8).join("、")}`
          : "领域热词：未单独配置",
      openingLine: opening || "未填写",
      hotwords,
    };
  }
  return {
    mode: "template",
    title: "本次将下发的任务快照",
    sourceLine: `模板：${String(params.legacyProfileId ?? "").trim() || "—"}`,
    secondaryLine: `已锁定目标：${Math.max(0, Math.trunc(Number(params.legacyFieldCount) || 0))} 项（与步骤 1 预览一致）`,
    openingLine: String(params.legacyOpening ?? "").trim() || "未填写",
    hotwords: [],
  };
}

// ============================================================================
// W1 Day 4 Task 3：直选人设拨号 / 挂断原因归类 / 一键重拨草稿（纯函数，零 IO）。
//
// classifyHangupReason 的五个 UI 标签与后端真实词表的映射（词表出处见
// web/tests/phone-dial-agent-id.test.mjs T3 段注释）：
//   正常结束(ok)    ← ledger hangup_reason: normal_completion / time_limit_reached /
//                     wrong_number / supplier_not_matched / user_stopped；
//                     closed: all_questions_answered / participant_disconnected /
//                     operator_hangup / llm_end_call:*
//   小助理拦截(warn) ← disposition F_assistant；ledger voicemail（turn.py 把
//                     F_assistant 映射为 VOICEMAIL）；closed: assistant_intercept:* /
//                     skill_hangup:F_assistant / hello_streak_wechat_hangup
//   无人接听(warn)  ← no_answer（ledger 与 closed 同名）
//   暴躁挂断(danger) ← disposition E_hostile；ledger supplier_rejected（turn.py 把
//                     E_hostile 映射为 SUPPLIER_REJECTED）；closed: skill_hangup:E_hostile
//   线路异常(danger) ← ledger technical_error；closed: voice_provider_error /
//                     agent_shutdown / phone_rejected（拨号路由建立失败落库）；
//                     voice.dial_rejected 事件
// 归因优先级：voice.v2_call_result 的行内 call_result.hangup_reason（超限溢出时
// payload 只剩 {spilled,ref} 引用，跳过）> voice.call_disposition 的 disposition >
// voice.closed 的 reason > voice.dial_rejected。认不出的 → unknown。
// ============================================================================

export type HangupTone = "ok" | "warn" | "danger";

export interface HangupReasonView {
  code: string;
  label: string;
  tone: HangupTone;
}

/** /api/consult/events 返回的事件行（kind 带 voice. 前缀，payload 可能是溢出引用）。 */
export interface ConsultEventRow {
  seq?: number;
  kind?: string;
  type?: string;
  payload?: Record<string, unknown> | null;
}

const HANGUP_NORMAL: HangupReasonView = { code: "normal", label: "正常结束", tone: "ok" };
const HANGUP_OPERATOR: HangupReasonView = { code: "operator_hangup", label: "人工紧急挂断", tone: "warn" };
const HANGUP_ASSISTANT: HangupReasonView = { code: "assistant_intercept", label: "小助理拦截", tone: "warn" };
const HANGUP_NO_ANSWER: HangupReasonView = { code: "no_answer", label: "无人接听", tone: "warn" };
const HANGUP_HOSTILE: HangupReasonView = { code: "hostile", label: "暴躁挂断", tone: "danger" };
const HANGUP_LINE_ERROR: HangupReasonView = { code: "line_error", label: "线路异常", tone: "danger" };
const HANGUP_UNKNOWN: HangupReasonView = { code: "unknown", label: "未知原因", tone: "warn" };

/** closed 事件 / 会话 reason 的前缀族：前缀本身已决定标签。 */
const CLOSED_REASON_PREFIX_TAGS: Record<string, HangupReasonView> = {
  assistant_intercept: HANGUP_ASSISTANT,
  llm_end_call: HANGUP_NORMAL,
};

/** 前缀剥离后剩余部分 / disposition / ledger hangup_reason 的精确对照。 */
const REASON_TAG_MAP: Record<string, HangupReasonView> = {
  // ledger HangupReason（services/task/schemas/enums.py）
  normal_completion: HANGUP_NORMAL,
  time_limit_reached: HANGUP_NORMAL,
  wrong_number: HANGUP_NORMAL,
  supplier_not_matched: HANGUP_NORMAL,
  user_stopped: HANGUP_NORMAL,
  no_answer: HANGUP_NO_ANSWER,
  voicemail: HANGUP_ASSISTANT,
  supplier_rejected: HANGUP_HOSTILE,
  technical_error: HANGUP_LINE_ERROR,
  // disposition（services/conversation/rules.py 技能处置标签，小写后比对）
  f_assistant: HANGUP_ASSISTANT,
  e_hostile: HANGUP_HOSTILE,
  f_wrong_number: HANGUP_NORMAL,
  // closed reason 与拨号路由落库原因（无前缀、无冒号的完整字符串）
  all_questions_answered: HANGUP_NORMAL,
  participant_disconnected: HANGUP_NORMAL,
  operator_hangup: HANGUP_OPERATOR,
  hello_streak_wechat_hangup: HANGUP_ASSISTANT,
  voice_provider_error: HANGUP_LINE_ERROR,
  agent_shutdown: HANGUP_LINE_ERROR,
  phone_rejected: HANGUP_LINE_ERROR,
  dial_rejected: HANGUP_LINE_ERROR,
};

const EXPLICIT_NON_DEFAULT_REASONS = new Set([
  "operator_hangup",
  "agent_shutdown",
  "technical_error",
  "phone_rejected",
  "dial_rejected",
]);

function isExplicitNonDefaultReason(raw: unknown): boolean {
  return typeof raw === "string" && EXPLICIT_NON_DEFAULT_REASONS.has(raw.trim().toLowerCase());
}

function isDefaultedNormalCallResult(callResult: unknown): boolean {
  if (!callResult || typeof callResult !== "object") return true;
  const raw = (callResult as { hangup_reason?: unknown }).hangup_reason;
  if (typeof raw !== "string" || !raw.trim()) return true;
  return raw.trim().toLowerCase() === "normal_completion";
}

function classifyRawReason(raw: unknown): HangupReasonView | null {
  if (typeof raw !== "string" || !raw.trim()) return null;
  const text = raw.trim().toLowerCase();
  const colonIdx = text.indexOf(":");
  const head = colonIdx >= 0 ? text.slice(0, colonIdx) : text;
  const tail = colonIdx >= 0 ? text.slice(colonIdx + 1) : "";
  if (colonIdx >= 0 && CLOSED_REASON_PREFIX_TAGS[head]) {
    return CLOSED_REASON_PREFIX_TAGS[head];
  }
  if (colonIdx >= 0 && head === "skill_hangup") {
    return REASON_TAG_MAP[tail.trim()] ?? null;
  }
  return REASON_TAG_MAP[text] ?? null;
}

function classifyCallResult(callResult: unknown): HangupReasonView | null {
  if (!callResult || typeof callResult !== "object") return null;
  const byHangupReason = classifyRawReason(
    (callResult as { hangup_reason?: unknown }).hangup_reason,
  );
  if (byHangupReason) return byHangupReason;
  // CallResult.call_outcome（M9-B：completed / pending_callback /
  // pending_written_quote / contact_only / not_matched）都属「通话自然走完」，
  // 挂断异常由 hangup_reason 表达，这里只作次级兜底。
  const outcome = (callResult as { call_outcome?: unknown }).call_outcome;
  if (typeof outcome === "string" && outcome.trim()) return HANGUP_NORMAL;
  return null;
}

function classifyEventRows(rows: ConsultEventRow[]): HangupReasonView {
  // 归因优先级（后往前扫，取第一个可判定的信号）：
  // operator_hangup > v2_call_result(行内 call_result) > call_disposition > closed > dial_rejected。
  const candidates: Array<() => HangupReasonView | null> = [
    () => {
      for (const row of rows) {
        const evKind = row.kind || row.type;
        if (evKind === "operator_hangup" || evKind === "voice.operator_hangup") {
          return HANGUP_OPERATOR;
        }
      }
      return null;
    },
    () => {
      let defaultedNormalView: HangupReasonView | null = null;
      for (const row of rows) {
        const evKind = row.kind || row.type;
        if (evKind !== "voice.v2_call_result") continue;
        const payload = row.payload;
        if (!payload || typeof payload !== "object") continue;
        if ((payload as { spilled?: unknown }).spilled) continue; // 溢出引用，行内没有 call_result
        const cr = (payload as { call_result?: unknown }).call_result;
        const view = classifyCallResult(cr);
        if (!view) continue;
        if (!isDefaultedNormalCallResult(cr)) return view;
        defaultedNormalView = view;
      }
      if (defaultedNormalView) {
        // 显式非默认挂断原因（closed 里的异常原因或 dial_rejected）优先于默认的 normal_completion。
        for (const row of rows) {
          const evKind = row.kind || row.type;
          if (evKind === "voice.closed") {
            const rawReason = (row.payload as { reason?: unknown } | null)?.reason;
            if (isExplicitNonDefaultReason(rawReason)) {
              const explicitView = classifyRawReason(rawReason);
              if (explicitView) return explicitView;
            }
          }
          if (evKind === "voice.dial_rejected") return HANGUP_LINE_ERROR;
        }
        return defaultedNormalView;
      }
      return null;
    },
    () => {
      for (const row of rows) {
        const evKind = row.kind || row.type;
        if (evKind !== "voice.call_disposition") continue;
        const view = classifyRawReason((row.payload as { disposition?: unknown } | null)?.disposition);
        if (view) return view;
      }
      return null;
    },
    () => {
      for (const row of rows) {
        const evKind = row.kind || row.type;
        if (evKind !== "voice.closed") continue;
        const view = classifyRawReason((row.payload as { reason?: unknown } | null)?.reason);
        if (view) return view;
      }
      return null;
    },
    () => {
      for (const row of rows) {
        const evKind = row.kind || row.type;
        if (evKind === "voice.dial_rejected") return HANGUP_LINE_ERROR;
      }
      return null;
    },
  ];
  for (const pick of candidates) {
    const view = pick();
    if (view) return view;
  }
  return HANGUP_UNKNOWN;
}

function classifyStatusPayload(status: Record<string, unknown>): HangupReasonView {
  if (isExplicitNonDefaultReason(status.reason) && isDefaultedNormalCallResult(status.call_result)) {
    const explicitReason = classifyRawReason(status.reason);
    if (explicitReason) return explicitReason;
  }
  const byCallResult = classifyCallResult(status.call_result);
  if (byCallResult) return byCallResult;
  const byReason = classifyRawReason(status.reason);
  if (byReason) return byReason;
  return HANGUP_UNKNOWN;
}

/**
 * 把真机挂断原因归入五个 UI 标签（+unknown 兜底）。
 * 输入二选一：
 *  - /api/consult/events 的行数组（或单行对象）：按 voice.v2_call_result →
 *    voice.call_disposition → voice.closed → voice.dial_rejected 优先级归因；
 *  - /api/inquiry-v2/phone/status 的载荷对象：先 call_result.hangup_reason
 *    （次选 call_outcome），再会话 reason 字符串。
 */
export function classifyHangupReason(
  eventsOrStatus: ConsultEventRow[] | ConsultEventRow | object | null | undefined,
): HangupReasonView {
  if (Array.isArray(eventsOrStatus)) {
    if (eventsOrStatus.length === 0) return HANGUP_UNKNOWN;
    return classifyEventRows(eventsOrStatus as ConsultEventRow[]);
  }
  if (!eventsOrStatus || typeof eventsOrStatus !== "object") return HANGUP_UNKNOWN;
  const obj = eventsOrStatus as Record<string, unknown>;
  if (("kind" in obj || "type" in obj) && !("status" in obj) && !("reason" in obj) && !("call_result" in obj)) {
    return classifyEventRows([obj as unknown as ConsultEventRow]);
  }
  return classifyStatusPayload(obj);
}

// ---- 直选人设拨号载荷与一键重拨草稿 ------------------------------------------

export interface DirectAgentDialPayload {
  number: string;
  consent: boolean;
  agent_id: string;
  supplier_name?: string;
}

/**
 * 构造直选人设拨号请求体：`{number, consent, agent_id, supplier_name?}`。
 * supplier_name 空白时省略键；绝不携带 call_task（直拨模式由服务端编译）。
 * agent_id / number 任一空白 → null（UI 层按钮禁用兜底）。
 */
export function buildDirectAgentDialPayload(input: {
  agentId?: string | null;
  number?: string | null;
  consent?: boolean;
  supplierName?: string | null;
} | null | undefined): DirectAgentDialPayload | null {
  if (!input || typeof input !== "object") return null;
  const agentId = typeof input.agentId === "string" ? input.agentId.trim() : "";
  const number = typeof input.number === "string" ? input.number.trim() : "";
  if (!agentId || !number) return null;
  const supplierName = typeof input.supplierName === "string" ? input.supplierName.trim() : "";
  return {
    number,
    consent: input.consent === true,
    agent_id: agentId,
    ...(supplierName ? { supplier_name: supplierName } : {}),
  };
}

export interface RedialDraft {
  agentId: string;
  number: string;
  supplierName: string;
}

/**
 * 一键重拨草稿：只保留 agent_id / 号码 / 供应商名。新 request_id / session_id 由
 * 下一次拨号请求重新生成（服务端 randomUUID），草稿绝不携带旧通话的任何会话
 * 标识——lastCall 里混进 session_id/request_id 也会被丢弃。
 * 号码缺失 → null（没有号码无从重拨）。
 */
export function buildRedialDraft(
  lastCall: {
    agent_id?: string | null;
    agentId?: string | null;
    number?: string | null;
    supplier_name?: string | null;
    supplierName?: string | null;
  } | null | undefined,
): RedialDraft | null {
  if (!lastCall || typeof lastCall !== "object") return null;
  const number = typeof lastCall.number === "string" ? lastCall.number.trim() : "";
  if (!number) return null;
  const agentId =
    typeof lastCall.agentId === "string" && lastCall.agentId.trim()
      ? lastCall.agentId.trim()
      : typeof lastCall.agent_id === "string"
        ? lastCall.agent_id.trim()
        : "";
  const supplierName =
    typeof lastCall.supplierName === "string" && lastCall.supplierName.trim()
      ? lastCall.supplierName.trim()
      : typeof lastCall.supplier_name === "string"
        ? lastCall.supplier_name.trim()
        : "";
  return { agentId, number, supplierName };
}

/**
 * 构造导出坏案例后的跳转链接：有人设时附带 `?script_id=`，无人设时回退对比测试台。
 */
export function buildBadCaseAgentHref(input: {
  agentId?: string | null;
  scriptId?: string | null;
}): string {
  const agentId = typeof input?.agentId === "string" ? input.agentId.trim() : "";
  if (!agentId) return "/consult-v2/eval";
  const scriptId = typeof input?.scriptId === "string" ? input.scriptId.trim() : "";
  const base = `/consult-v2/agents/${encodeURIComponent(agentId)}`;
  return scriptId ? `${base}?script_id=${encodeURIComponent(scriptId)}` : base;
}

/**
 * 拨号页默认模板：蜘蛛手支架档案置顶（2026-12-31 早验场景），缺省回退第一份模板。
 */
export function pickDefaultProfileId<T extends { profile_id: string }>(
  profiles: readonly T[],
  preferred = "spider_robot_bracket",
): string {
  return profiles.some((p) => p.profile_id === preferred)
    ? preferred
    : (profiles[0]?.profile_id ?? "");
}
