import { NextRequest, NextResponse } from "next/server";

import {
  authenticate,
  checkOrigin,
  initDB,
  LLM_LABEL,
  login,
  UserError,
} from "@/lib/consultation";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const json = (data: unknown, status = 200) =>
  NextResponse.json(data, { status, headers: { "Cache-Control": "no-store" } });

function failure(e: unknown) {
  const userErr = e instanceof UserError;
  return json(
    {
      error: userErr
        ? e.message
        : "服务暂不可用，请稍后重试；已保存的内容不会因此清除",
    },
    userErr ? e.status : 503,
  );
}

/**
 * FR-015 · 登录接口迁到 /api/inquiry-v2：沿用 consult_auth 表与
 * consultation.ts 的 login()/authenticate()，cookie 仍是 consultation_session，
 * 因此 dial/readiness 等既有路由的鉴权行为不变。
 */

/** GET /api/inquiry-v2/login → 当前登录状态（原 /api/consult/me 的鉴权部分）。 */
export async function GET(req: NextRequest) {
  try {
    await initDB();
    await authenticate(req);
    return json({ authenticated: true, role: "operator", llm: LLM_LABEL });
  } catch (e) {
    if (e instanceof UserError && e.status === 401)
      return json({ authenticated: false }, 200);
    return failure(e);
  }
}

/** POST /api/inquiry-v2/login → 登录（密码换 12 小时会话 cookie）。 */
export async function POST(req: NextRequest) {
  try {
    await initDB();
    checkOrigin(req);
    if (Number(req.headers.get("content-length")) > 4096)
      throw new UserError("请求过大");
    const body = await req.json();
    const token = await login(
      typeof body.password === "string" ? body.password : "",
      req,
    );
    const r = json({ ok: true });
    r.cookies.set("consultation_session", token, {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "strict",
      maxAge: 43200,
      path: "/",
    });
    return r;
  } catch (e) {
    return failure(e);
  }
}
