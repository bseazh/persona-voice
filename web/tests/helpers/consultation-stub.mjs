// 行为测试桩：模拟 web/lib/consultation.ts 的鉴权/落库接口（不连真实 PG）。
// 鉴权语义与真实现一致：无/错 session cookie → UserError("请先登录", 401)。
export class UserError extends Error {
  constructor(message, status = 400) {
    super(message);
    this.status = status;
  }
}

export const TEST_AUTH_TOKEN = "stub-session-token";

export const queries = [];
export const DURATION_SQL = "0 AS duration_seconds";
export const stubState = {
  sessionRow: null,
  callRow: null,
  callMessages: [],
  callEvents: [],
};

export async function initDB() {}

export function sessionTemplate() {
  return { outline: null };
}
export function voiceRoute(v) {
  return v || "pipeline-minimax";
}
export async function routeSpeechSettings() {
  return { key: "k", stt_key: "sk", workspace: "", voice: "v", speechRate: 1.0 };
}
export function speechReady() {
  return true;
}

async function runQuery(sql, params) {
  queries.push({ sql, params });
  if (sql.includes("FROM consult_sessions WHERE room_name=$1") && stubState.sessionRow) {
    return { rows: [stubState.sessionRow], rowCount: 1 };
  }
  if (sql.includes("FROM consult_sessions s WHERE s.id=$1") && stubState.callRow) {
    return { rows: [stubState.callRow], rowCount: 1 };
  }
  if (sql.includes("FROM consult_messages WHERE session_id=$1")) {
    return { rows: stubState.callMessages, rowCount: stubState.callMessages.length };
  }
  if (sql.includes("FROM consult_events WHERE session_id=$1")) {
    return { rows: stubState.callEvents, rowCount: stubState.callEvents.length };
  }
  if (sql.includes("INSERT INTO consult_events")) {
    return { rows: [{ seq: queries.length }], rowCount: 1 };
  }
  return { rows: [], rowCount: 0 };
}

export const db = {
  query: runQuery,
  async connect() {
    return {
      query: runQuery,
      release() {},
    };
  },
};

export async function limit() {}

export const events = [];
export async function event(sessionId, name, payload) {
  events.push({ sessionId, name, payload });
}

export async function authenticate(req) {
  const token = req.cookies?.get?.("consultation_session")?.value || "";
  if (!token || token !== TEST_AUTH_TOKEN) {
    throw new UserError("请先登录", 401);
  }
}
