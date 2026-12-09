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

export async function initDB() {}

export const db = {
  async query(sql, params) {
    queries.push({ sql, params });
    // 幂等查询 / 其余写入一律按「无既有行」处理，保持拨号主流程可走通。
    return { rows: [], rowCount: 0 };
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
