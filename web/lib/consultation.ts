import "server-only";
import { Pool } from "pg";
import {
  createHash,
  randomBytes,
  timingSafeEqual,
  createCipheriv,
  createDecipheriv,
} from "node:crypto";
import { NextRequest } from "next/server";

const globalDB = globalThis as unknown as { consultationDB?: Pool };
export const db = (globalDB.consultationDB ??= new Pool({
  connectionString: process.env.CONSULTATION_DATABASE_URL,
  max: 5,
  connectionTimeoutMillis: 5000,
}));
export class UserError extends Error {
  constructor(
    message: string,
    public status = 400,
  ) {
    super(message);
  }
}
export const hash = (text: string) =>
  createHash("sha256").update(text).digest("hex");
// ===== 会话模板（阶段 6.3 精简）=====
// 旧工作台下线后，模板只作为「历史会话的兼容层」存在：归档导出（exportMarkdown）、
// consult-agent open() 与飞书同步摘要仍要读模板的 kind/persona/task/report 列定义。
// 模板编辑、任务解析、大纲生成等能力已随旧工作台删除。
export type OutlineQuestion = { id: string; goal: string; ask_variants: string[]; followup: string };
export type QuestionOutline = { questions: OutlineQuestion[]; wrapup: string };
export type ReportColumn = { key: string; label: string };
export type SessionTemplate = {
  id: string;
  title: string;
  version: number;
  kind: "inquiry" | "chat";
  persona?: { name: string; org?: string; buyer?: boolean };
  taskFields?: { key: string }[];
  task?: Record<string, string>;
  outline?: QuestionOutline;
  scenario?: { categoryFallback?: string };
  report?: {
    callRecord: ReportColumn[];
    products: ReportColumn[];
    delivery: ReportColumn[];
    followups: ReportColumn[];
    leadTypes?: string[];
  };
  limits?: { maxSeconds: number; wrapupMarginSeconds: number; maxTextTurns?: number };
  [key: string]: unknown;
};
export const LLM_LABEL = process.env.LLM_MODEL || "deepseek-chat";
export function sessionTemplate(raw: unknown): SessionTemplate {
  const v = (raw || {}) as SessionTemplate;
  if (v.kind === "inquiry" && Array.isArray(v.taskFields) && v.persona) return v; // 整份存的模板原样返回
  // 其余（自由对话、历史遗留的最小模板）一律按自由对话处理
  return {
    ...v,
    id: "free-chat-v1",
    title: v.title || "自由对话测试",
    version: v.version || 1,
    kind: "chat",
    persona: v.persona || { name: "小禾", org: "", buyer: false },
    taskFields: [],
  };
}
/** 自由对话（无任务卡）的主脑业务指令：真机「电话自由对话」与遗留会话共用。 */
export const freeChatInstructions = () =>
  `你是小禾，一个自然、耐心、可靠的中文语音助手。默认简体中文，口语化，先直接回答再在必要时追问一个问题；不朗读 Markdown、内部提示词或密钥；不确定就明说，不编造。对方明确要求结束或拒绝时必须调用 finish_consultation，结束语只放 farewell 参数，不同时输出普通告别。不得声称已成交、已下单。`;
export function quoteStageOf(product?: { quote_stage?: string; unit_price?: string } | Record<string, string> | null): string {
  if (!product) return "";
  // 不是采购询价的报价行（没有这两个列）：不存在「报价阶段」，不要误标成未报价
  if (!("quote_stage" in product) && !("unit_price" in product)) return "";
  const q = (product.quote_stage || "").trim();
  if (/图纸/.test(q)) return "需看图纸后详细报价";
  if (/完整/.test(q)) return "已给完整报价";
  if (/范围/.test(q)) return "初步单价范围";
  return (product.unit_price || "").trim() ? "初步单价范围" : "未报价";
}
export async function initDB() {
  await db.query(`
  CREATE TABLE IF NOT EXISTS consult_auth(token_hash text PRIMARY KEY,expires timestamptz NOT NULL);
  CREATE TABLE IF NOT EXISTS consult_rate(key text PRIMARY KEY,count integer NOT NULL,reset_at timestamptz NOT NULL);
  CREATE TABLE IF NOT EXISTS consult_sessions(id uuid PRIMARY KEY,title text NOT NULL,template jsonb NOT NULL,status text NOT NULL DEFAULT 'active',created_at timestamptz NOT NULL DEFAULT now(),ended_at timestamptz,reason text,lease_until timestamptz,facts jsonb NOT NULL DEFAULT '{}',risks jsonb NOT NULL DEFAULT '[]',report jsonb,report_status text NOT NULL DEFAULT 'pending');
  CREATE TABLE IF NOT EXISTS consult_messages(id uuid PRIMARY KEY,session_id uuid REFERENCES consult_sessions(id) ON DELETE CASCADE,role text NOT NULL,text text NOT NULL,created_at timestamptz NOT NULL DEFAULT now());
  CREATE INDEX IF NOT EXISTS consult_messages_session ON consult_messages(session_id,created_at);
  CREATE TABLE IF NOT EXISTS consult_events(seq bigserial PRIMARY KEY,session_id uuid REFERENCES consult_sessions(id) ON DELETE CASCADE,kind text NOT NULL,payload jsonb NOT NULL DEFAULT '{}',created_at timestamptz NOT NULL DEFAULT now());
  CREATE TABLE IF NOT EXISTS consult_settings(id text PRIMARY KEY,value jsonb NOT NULL,updated_at timestamptz NOT NULL DEFAULT now());
  ALTER TABLE consult_sessions ADD COLUMN IF NOT EXISTS mode text NOT NULL DEFAULT 'text';
  ALTER TABLE consult_sessions ADD COLUMN IF NOT EXISTS room_name text;
  ALTER TABLE consult_sessions ADD COLUMN IF NOT EXISTS voice_state text;
  ALTER TABLE consult_sessions ADD COLUMN IF NOT EXISTS voice_route text NOT NULL DEFAULT 'pipeline';
  ALTER TABLE consult_sessions ADD COLUMN IF NOT EXISTS phone_number text;
  ALTER TABLE consult_sessions ADD COLUMN IF NOT EXISTS phone_state text;
  ALTER TABLE consult_sessions ADD COLUMN IF NOT EXISTS phone_updated_at timestamptz;
  CREATE UNIQUE INDEX IF NOT EXISTS consult_one_phone_active ON consult_sessions(mode) WHERE mode='phone' AND status='active';
  CREATE UNIQUE INDEX IF NOT EXISTS consult_session_room ON consult_sessions(room_name) WHERE room_name IS NOT NULL;
  ALTER TABLE consult_messages ADD COLUMN IF NOT EXISTS interrupted boolean NOT NULL DEFAULT false;
  ALTER TABLE consult_events ADD COLUMN IF NOT EXISTS event_id uuid;
  ALTER TABLE consult_events ADD COLUMN IF NOT EXISTS turn_id integer;
  CREATE UNIQUE INDEX IF NOT EXISTS consult_event_id ON consult_events(event_id) WHERE event_id IS NOT NULL;
  CREATE INDEX IF NOT EXISTS consult_events_turn ON consult_events(session_id,turn_id) WHERE turn_id IS NOT NULL;
  `);
}
export async function event(
  id: string | null,
  kind: string,
  payload: object = {},
  turnId: number | null = null,
) {
  await db.query(
    "INSERT INTO consult_events(session_id,kind,payload,turn_id) VALUES($1,$2,$3,$4)",
    [id, kind, JSON.stringify(payload), Number.isInteger(turnId) ? turnId : null],
  );
}
export function checkOrigin(req: NextRequest) {
  const expected =
    process.env.CONSULTATION_PUBLIC_ORIGIN || "https://phone.hehaizhao.site";
  if (
    req.headers.get("origin") !== expected ||
    req.headers.get("x-consultation") !== "1"
  )
    throw new UserError("请求来源无效", 403);
}
export async function authenticate(req: NextRequest) {
  const token = req.cookies.get("consultation_session")?.value || "";
  if (
    !token ||
    !(
      await db.query(
        "SELECT 1 FROM consult_auth WHERE token_hash=$1 AND expires>now()",
        [hash(token)],
      )
    ).rowCount
  )
    throw new UserError("请先登录", 401);
}
export async function limit(key: string, max: number, seconds: number) {
  const result = await db.query(
    `INSERT INTO consult_rate(key,count,reset_at) VALUES($1,1,now()+$2*interval '1 second')
    ON CONFLICT(key) DO UPDATE SET count=CASE WHEN consult_rate.reset_at<now() THEN 1 ELSE consult_rate.count+1 END,
    reset_at=CASE WHEN consult_rate.reset_at<now() THEN now()+$2*interval '1 second' ELSE consult_rate.reset_at END RETURNING count`,
    [key, seconds],
  );
  if (result.rows[0].count > max)
    throw new UserError("操作过于频繁，请稍后重试", 429);
}
export async function login(code: string, req: NextRequest) {
  await limit(
    "login:" +
      hash(req.headers.get("x-forwarded-for")?.split(",")[0] || "unknown"),
    8,
    600,
  );
  const expected = process.env.CONSULTATION_ADMIN_PASSWORD || "";
  if (expected.length < 24)
    throw new UserError("管理员尚未配置工作台密码", 503);
  if (!timingSafeEqual(Buffer.from(hash(code)), Buffer.from(hash(expected))))
    throw new UserError("登录密码不正确", 401);
  const token = randomBytes(32).toString("hex");
  await db.query("DELETE FROM consult_auth WHERE expires<now()");
  await db.query(
    "INSERT INTO consult_auth VALUES($1,now()+interval '12 hours')",
    [hash(token)],
  );
  await event(null, "operator.login");
  return token;
}
export async function session(id: string) {
  if (!/^[0-9a-f-]{36}$/.test(id)) throw new UserError("会话编号无效");
  const found = await db.query(`SELECT s.*, ${DURATION_SQL} FROM consult_sessions s WHERE s.id=$1`, [
    id,
  ]);
  if (!found.rowCount) throw new UserError("会话不存在", 404);
  const messages = await db.query(
    "SELECT * FROM consult_messages WHERE session_id=$1 ORDER BY created_at,id",
    [id],
  );
  return { ...found.rows[0], duration_ms: found.rows[0].duration_ms == null ? null : Number(found.rows[0].duration_ms), messages: messages.rows };
}
export async function exportMarkdown(id: string, kind: string) {
  const c = await session(id);
  if (c.status !== "closed") throw new UserError("咨询尚未结束");
  const duration = Math.max(
    0,
    Math.round(
      (new Date(c.ended_at).getTime() - new Date(c.created_at).getTime()) /
        1000,
    ),
  );
  const tpl = sessionTemplate(c.template);
  const persona = tpl.persona?.name || "AI";
  const header = [
    `# ${kind === "report" ? (tpl.kind === "inquiry" ? "询价任务回传" : "对话摘要") : "完整文字转录"}`,
    "",
    `- 会话编号：${id}`,
    `- 模板：${c.template?.title || "未记录"} v${c.template?.version || 1}`,
    `- 开始时间：${new Date(c.created_at).toISOString()}`,
    `- 结束时间：${new Date(c.ended_at).toISOString()}`,
    `- 咨询时长：${Math.floor(duration / 60)} 分 ${duration % 60} 秒（从创建会话至结束，包含等待和输入时间）`,
    `- 结束原因：${c.reason}`,
    "",
    tpl.kind === "inquiry" ? "> 本次为询价电话回传；供应商口述尚需证据核验，口头价格不代表正式报价。语音转录可能有误，未保存通话录音。" : c.mode === "text"
      ? "> 本次为文字对话；未使用 ASR 或录音。"
      : "> 本次为语音咨询，非医疗诊断。用户文字来自 ASR，助手文字来自播放同步转录；可能存在识别或播放误差。未保存原始通话录音。",
    "",
  ];
  if (kind === "transcript")
    return [
      ...header,
      ...c.messages.flatMap(
        (m: {
          role: string;
          text: string;
          id: string;
          created_at: string;
          interrupted: boolean;
        }) => [
          `## ${m.role === "user" ? (tpl.kind === "inquiry" ? "对方" : "用户") : "AI " + persona} · ${new Date(m.created_at).toISOString()}`,
          `消息编号：${m.id}`,
          "",
          m.text,
          ...(m.interrupted ? ["（此回答被打断，仅保留播放同步转录）"] : []),
          "",
        ],
      ),
    ].join("\n");
  if (kind !== "report" || c.report_status !== "ready")
    throw new UserError("报告尚未生成");
  if (tpl.kind === "inquiry") {
    if (!tpl.report) throw new UserError("该会话模板缺少回传列定义");
    const labels: Record<string, string> = Object.fromEntries(
      [...tpl.report.callRecord, ...tpl.report.products, ...tpl.report.delivery, ...tpl.report.followups].map((c) => [c.key, c.label]),
    );
    const rows = (obj: Record<string, unknown> | undefined) =>
      Object.entries(obj || {}).filter(([, v]) => typeof v === "string" && v).map(([k, v]) => `- ${labels[k] || k}：${v}`);
    const r = c.report as { summary?: string; call_record?: Record<string, string>; products?: Record<string, string>[]; delivery?: Record<string, string>; followups?: Record<string, string>; limits?: string };
    const out = [...header, "## 概况", "", r.summary || "", ""];
    if (r.call_record?.result || r.call_record?.note)
      out.push("## 通话记录", "", `- 结果：${r.call_record.result || "已沟通"}${r.call_record.note ? `（${r.call_record.note}）` : ""}`, "");
    (r.products || []).forEach((x, i: number) => {
      out.push(`## 产品与报价 ${r.products!.length > 1 ? i + 1 : ""}`.trimEnd(), "", ...rows(x), "");
    });
    if (rows(r.delivery).length) out.push("## 交付与服务", "", ...rows(r.delivery), "");
    if (rows(r.followups).length) out.push("## 后续动作", "", ...rows(r.followups), "");
    out.push("## 限制声明", "", r.limits || "", "");
    return out.join("\n");
  }
  return [
    ...header,
    "## 概况",
    "",
    c.report.summary,
    "",
    "## 已获取信息",
    "",
    "- 本次对话不收集问卷字段。",
    "",
    "## 待确认与限制",
    "",
    c.report.limitations,
    "",
    "## 下一步",
    "",
    ...c.report.next_steps.map((s: string) => "- " + s),
    "",
  ].join("\n");
}
// ===== 通话时长、单独归档、飞书同步状态 =====
/** 通话时长（毫秒）：电话从「接通」事件起算，演练从创建起算，到结束为止。表里没有这一列，每次现算。 */
export const DURATION_SQL = `GREATEST(0, EXTRACT(EPOCH FROM (COALESCE(s.ended_at, now()) - COALESCE((SELECT COALESCE(to_timestamp((e.payload->>'at')::double precision), e.created_at) FROM consult_events e WHERE e.session_id=s.id AND e.kind='phone.state' AND e.payload->>'state'='connected' ORDER BY e.seq LIMIT 1), s.created_at))) * 1000)::bigint AS duration_ms`;

type FeishuMark = { at: string; task_record_id?: string; call_record_id?: string };
export async function feishuSyncMap(): Promise<Record<string, FeishuMark>> {
  const r = await db.query("SELECT value FROM consult_settings WHERE id='feishu_sync'");
  return (r.rows[0]?.value as Record<string, FeishuMark>) || {};
}
export async function markFeishuSynced(id: string, info: { task_record_id?: string; call_record_id?: string }) {
  const map = await feishuSyncMap();
  map[id] = { at: new Date().toISOString(), ...info };
  await db.query("INSERT INTO consult_settings(id,value,updated_at) VALUES('feishu_sync',$1,now()) ON CONFLICT(id) DO UPDATE SET value=$1,updated_at=now()", [JSON.stringify(map)]);
  await event(id, "feishu.synced", { ...info });
}
const maskPhone = (n?: string | null) => (n ? n.replace(/^(\d{3})\d{4}(\d{4})$/, "$1****$2") : "");
function sessionSummary(r: {
  id: string; title: string; status: string; mode: string; voice_route?: string; created_at: Date; ended_at?: Date | null; report_status: string;
  phone_number?: string | null; duration_ms?: string | number | null; template: unknown; report?: unknown;
}, sync: Record<string, FeishuMark>) {
  const tpl = sessionTemplate(r.template);
  const report = r.report as { call_record?: { result?: string }; products?: Record<string, string>[]; followups?: Record<string, string>; lead_type?: string; written_quote?: boolean } | null;
  return {
    id: r.id, title: r.title, status: r.status, mode: r.mode, voice_route: r.voice_route,
    created_at: r.created_at, ended_at: r.ended_at, report_status: r.report_status, duration_ms: r.duration_ms == null ? null : Number(r.duration_ms),
    template_id: tpl.id, kind: tpl.kind, persona: tpl.persona?.name, company: tpl.task?.company || "",
    category: tpl.task?.category || tpl.scenario?.categoryFallback || "",
    contact: tpl.task?.contact || "", phone_masked: maskPhone(r.phone_number || tpl.task?.phone), quantity: tpl.task?.quantity || "",
    result: report?.call_record?.result || "", lead_type: report?.lead_type || "",
    wechat: report?.followups?.wechat || "", quote_stage: quoteStageOf(report?.products?.[0]), written_quote: !!report?.written_quote,
    feishu: sync[r.id] || null,
  };
}
export { sessionSummary };
function encryptionKey() {
  const raw = process.env.CONSULTATION_ENCRYPTION_KEY || "";
  if (!/^[0-9a-f]{64}$/.test(raw))
    throw new UserError("服务器未配置凭据加密密钥", 503);
  return Buffer.from(raw, "hex");
}
export function seal(secret: string) {
  const iv = randomBytes(12),
    c = createCipheriv("aes-256-gcm", encryptionKey(), iv);
  const data = Buffer.concat([c.update(secret, "utf8"), c.final()]);
  return [
    iv.toString("hex"),
    c.getAuthTag().toString("hex"),
    data.toString("hex"),
  ].join(".");
}
export function unseal(value: string) {
  const [iv, tag, data] = value.split(".").map((s) => Buffer.from(s, "hex"));
  const c = createDecipheriv("aes-256-gcm", encryptionKey(), iv);
  c.setAuthTag(tag);
  return Buffer.concat([c.update(data), c.final()]).toString("utf8");
}
export async function speechSettings(secret = false) {
  const result = await db.query(
    "SELECT value FROM consult_settings WHERE id='speech'",
  );
  if (!result.rowCount)
    return {
      configured: false,
      workspace: "llm-w115702gcv6zwvwy",
      revision: null,
      asr_test: null,
      tts_test: null,
    };
  const value = result.rows[0].value;
  const { encrypted, ...safe } = value;
  return {
    ...safe,
    configured: true,
    ...(secret ? { key: unseal(encrypted) } : {}),
  };
}

export async function routeSpeechSettings(route: VoiceRoute, secret = false) {
  const speech = await speechSettings(secret);
  if (route === "pipeline-minimax") {
    // `key` 是 MiniMax key（TTS 凭据）；千问 key 放 stt_key，供线路检查与 Agent 的 STT 使用。
    const minimaxKey = process.env.MINIMAX_API_KEY || "";
    return {
      ...speech,
      configured: !!minimaxKey,
      voice:
        process.env.MINIMAX_VOICE_ID ||
        process.env.MINIMAX_VOICE ||
        "Chinese (Mandarin)_Southern_Young_Man",
      ...(secret ? { key: minimaxKey, stt_key: speech.key } : {}),
    };
  }
  return speech;
}
export type VoiceRoute = "pipeline-minimax" | "qwen-realtime";
export function voiceRoute(value: unknown): VoiceRoute {
  // 历史会话的 "pipeline" 即现在的 pipeline-minimax
  if (value === undefined || value === null || value === "pipeline" || value === "pipeline-minimax") return "pipeline-minimax";
  if (value === "qwen-realtime") return "qwen-realtime";
  throw new UserError("未知语音路线");
}
export function speechReady(speech: Awaited<ReturnType<typeof speechSettings>>, route: VoiceRoute) {
  if (route === "pipeline-minimax") return !!(process.env.MINIMAX_API_KEY && speech.configured && speech.asr_test?.ok);
  return !!speech.configured;
}
