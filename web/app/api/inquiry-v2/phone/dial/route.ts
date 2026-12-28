import { randomUUID } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

import { authenticate, db, event, initDB, limit, UserError } from "@/lib/consultation";
import { phoneReadiness, phoneRequest } from "@/lib/phone";
import {
  ensureV2NumberWhitelisted,
  parseV2Whitelist,
  validateV2DialConsent,
} from "@/lib/inquiry-v2/phone-guardrails";
import { supplierSessionIdFromCallTask } from "@/lib/inquiry-v2/task-queue";
import { agentCompileSpec, type DriverError } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const UUID_RE = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

const errDetail = (err: unknown): string =>
  err instanceof Error ? String((err as DriverError).detail ?? err.message) : String(err);

/**
 * POST /api/inquiry-v2/phone/dial
 * Route B V2 real-phone dial:
 *  - Requires /consult admin cookie (401 otherwise)
 *  - Hard-locks target number to INQUIRY_V2_PHONE_WHITELIST (default: 19221659824)
 *  - Persists V2 call_task_spec in consult_sessions so agent.py boots LiveKitGoalAdapter
 *
 * W1 Day 4 Task 2 双模式：请求体二选一——
 *  - 原始模式 `{number, consent, call_task, ...}`：行为与历史版本逐字节一致；
 *  - 直选人设模式 `{number, consent, agent_id, supplier_name?, ...}`：服务端经
 *    Python 桥 agent-compile-spec 编译出 call_task（未知人设 400 agent_not_found、
 *    开场白空白 400 opening_template_required），把领域热词嵌入规格顶层
 *    `call_task.hotwords`（STT 侧由 agent.py 读取），嵌入后超 20KB 拒绝
 *    （400 spec_too_large），templatePayload 落库带 agent_id（挂断归因 + 一键重拨）。
 * 两种模式共用同一条护栏流水线：白名单 403 / consent 400 永远先于一切
 * （拒绝号码零编译零拨号），随后开场白非空 → 20KB 上限 → 就绪门 → 落库 → 拨号。
 * `db_path` 为测试专用透传（单元测试指向临时库走真实桥）；生产请求不会携带。
 */
export async function POST(req: NextRequest) {
  try {
    await initDB();
    await authenticate(req);

    const body = (await req.json().catch(() => ({}))) as {
      number?: string;
      consent?: boolean;
      call_task?: Record<string, unknown>;
      agent_id?: string;
      supplier_name?: string;
      db_path?: string;
      request_id?: string;
      title?: string;
    };

    const number = String(body.number || "").replace(/\s+/g, "");
    const whitelist = parseV2Whitelist(process.env.INQUIRY_V2_PHONE_WHITELIST);
    const whitelistCheck = ensureV2NumberWhitelisted(number, whitelist);
    if (!whitelistCheck.ok) {
      return NextResponse.json(
        { ok: false, error: whitelistCheck.error },
        { status: whitelistCheck.status },
      );
    }
    const consentCheck = validateV2DialConsent(body.consent);
    if (!consentCheck.ok) {
      throw new UserError(consentCheck.error, consentCheck.status);
    }

    // ---- 拨号任务来源二选一：直选人设（agent_id 编译）或原始 call_task（兼容） ----
    // agent_id 显式出现即进入直选人设模式（原始 call_task 路径被整体替换）；
    // 白名单/consent 已在上面通过，此处才开始花钱编译（拒绝号码零编译）。
    let callTask: Record<string, unknown>;
    let compiledAgentId: string | undefined;
    if (body.agent_id !== undefined) {
      const agentId = typeof body.agent_id === "string" ? body.agent_id.trim() : "";
      if (!agentId) {
        throw new UserError("agent_id_required", 400);
      }
      compiledAgentId = agentId;
      const supplierOverride =
        typeof body.supplier_name === "string" ? body.supplier_name.trim() : "";
      const dbPath =
        typeof body.db_path === "string" && body.db_path ? body.db_path : undefined;
      let hotwords: string[];
      try {
        const compiled = await agentCompileSpec({
          agent_id: agentId,
          ...(supplierOverride ? { supplier: { name: supplierOverride } } : {}),
          ...(dbPath ? { db_path: dbPath } : {}),
        });
        callTask = compiled.call_task;
        hotwords = Array.isArray(compiled.hotwords) ? compiled.hotwords : [];
      } catch (err) {
        const detail = errDetail(err);
        // 桥把命令层 ValueError 变成 "ValueError: <msg>" 文案；按精确前缀映射 400
        // （与 Stage 1/2 路由同款），其余（sqlite 打不开等基础设施崩溃）→ 502，
        // 不冒充客户端错误。
        if (detail.startsWith("ValueError: Unknown agent:")) {
          return NextResponse.json(
            { ok: false, error: "agent_not_found", detail },
            { status: 400 },
          );
        }
        if (detail.startsWith("ValueError: opening_template_required")) {
          return NextResponse.json(
            { ok: false, error: "opening_template_required", detail },
            { status: 400 },
          );
        }
        return NextResponse.json(
          { ok: false, error: "agent_compile_failed", detail },
          { status: 502 },
        );
      }
      // 领域热词放规格顶层 call_task.hotwords（agent.py STT 侧按该键透传，
      // 体积超限与否都在下方统一 20KB 护栏裁决）。
      callTask = { ...callTask, hotwords };
    } else {
      if (!body.call_task || typeof body.call_task !== "object") {
        throw new UserError("缺少 V2 call_task 任务定义", 400);
      }
      callTask = body.call_task;
    }

    // buyer-talk 4.12（D14）：档案没有开场模板不许拨号——接口侧直接拒绝。
    // 编译路径的规格由桥同款守卫保证开场白非空，这里对两种来源统一再查一遍。
    const openingTemplate =
      typeof (callTask as { prompt_config?: { opening_template?: unknown } })
        .prompt_config?.opening_template === "string"
        ? ((callTask as { prompt_config: { opening_template: string } })
            .prompt_config.opening_template as string).trim()
        : "";
    if (!openingTemplate) {
      throw new UserError("缺少开场模板（prompt_config.opening_template），禁止拨号", 400);
    }

    // M9-B：call_task（含 buyer_facts 底牌卡）体积硬护栏，防超 20KB 上限。
    // 编译路径在热词嵌入之后量的是最终规格，超限报 spec_too_large；
    // 原始路径报错文案与历史版本保持逐字一致。
    const callTaskSize = JSON.stringify(callTask).length;
    if (callTaskSize > 20 * 1024) {
      throw compiledAgentId
        ? new UserError("spec_too_large", 400)
        : new UserError(
            `call_task 体积 ${callTaskSize} 字节超过 20KB 上限，请精简底牌卡内容`,
            400,
          );
    }

    const requestId =
      typeof body.request_id === "string" && UUID_RE.test(body.request_id)
        ? body.request_id
        : randomUUID();

    // Idempotent check
    const existing = (
      await db.query(
        "SELECT id, phone_number FROM consult_sessions WHERE id=$1 AND mode='phone'",
        [requestId],
      )
    ).rows[0];
    if (existing) {
      return NextResponse.json({ ok: true, session_id: existing.id, number: existing.phone_number });
    }

    await limit("phone-dial", 10, 3600);
    const readiness = await phoneReadiness("pipeline-minimax");
    if (!readiness.dial_enabled) {
      throw new UserError(readiness.reason || "电话线路未就绪（请先确认网关手机在服务器侧为 Avail）", 409);
    }

    const supplierName =
      typeof (callTask.supplier as { name?: string } | undefined)?.name === "string"
        ? (callTask.supplier as { name: string }).name
        : "V2 试拨测试";
    const title = (body.title || `V2 真机试拨 · ${supplierName}`).slice(0, 80);

    const templatePayload = {
      id: "inquiry-v2",
      kind: "inquiry",
      title,
      call_task_spec: callTask,
      // FR-014：把这通电话关联回询价任务里的那一家（供应商会话编号），
      // 挂断后服务端自动归档用它定位 supplier_sessions 里的会话。
      supplier_session_id: supplierSessionIdFromCallTask(callTask),
      // W1 Day 4：直选人设拨号回填 agent_id（挂断归因 + 一键重拨）。原始
      // call_task 模式不带该键——JSON.stringify 丢弃 undefined，落库字节不变。
      ...(compiledAgentId ? { agent_id: compiledAgentId } : {}),
    };

    try {
      await db.query(
        "INSERT INTO consult_sessions(id,title,template,mode,voice_state,phone_number,phone_state,voice_route) VALUES($1,$2,$3,'phone','dialing',$4,'submitting','pipeline-minimax')",
        [requestId, title, JSON.stringify(templatePayload), number],
      );
    } catch (e) {
      if ((e as { code?: string }).code === "23505") {
        throw new UserError("已有未结束的电话，请先挂断当前通话", 409);
      }
      throw e;
    }

    await event(requestId, "phone.requested", {
      engine: "v2",
      sim: 2,
      recipient_suffix: number.slice(-4),
      voice_route: "pipeline-minimax",
    });

    try {
      await phoneRequest("dial", { number, request_id: requestId });
    } catch (e) {
      await event(requestId, "phone.submit_error", {
        uncertain: !(e instanceof UserError && e.status < 500),
      });
      if (e instanceof UserError && e.status < 500) {
        await db.query(
          "UPDATE consult_sessions SET status='closed',voice_state='ended',ended_at=now(),reason='phone_rejected',phone_state='failed' WHERE id=$1",
          [requestId],
        );
      } else {
        await db.query(
          "UPDATE consult_sessions SET phone_state='uncertain' WHERE id=$1",
          [requestId],
        );
      }
      throw e;
    }

    return NextResponse.json(
      {
        ok: true,
        session_id: requestId,
        number,
        // 直选人设模式回显 agent_id（页面归因/一键重拨用）；原始模式不带该键。
        ...(compiledAgentId ? { agent_id: compiledAgentId } : {}),
      },
      { status: 201 },
    );
  } catch (err) {
    if (err instanceof UserError) {
      return NextResponse.json({ ok: false, error: err.message }, { status: err.status });
    }
    return NextResponse.json(
      { ok: false, error: "phone_dial_failed", detail: String(err) },
      { status: 503 },
    );
  }
}
