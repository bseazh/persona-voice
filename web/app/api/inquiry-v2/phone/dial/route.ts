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

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const UUID_RE = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

/**
 * POST /api/inquiry-v2/phone/dial
 * Route B V2 real-phone dial:
 *  - Requires /consult admin cookie (401 otherwise)
 *  - Hard-locks target number to INQUIRY_V2_PHONE_WHITELIST (default: 19221659824)
 *  - Persists V2 call_task_spec in consult_sessions so agent.py boots LiveKitGoalAdapter
 */
export async function POST(req: NextRequest) {
  try {
    await initDB();
    await authenticate(req);

    const body = (await req.json().catch(() => ({}))) as {
      number?: string;
      consent?: boolean;
      call_task?: Record<string, unknown>;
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
    if (!body.call_task || typeof body.call_task !== "object") {
      throw new UserError("缺少 V2 call_task 任务定义", 400);
    }
    // buyer-talk 4.12（D14）：档案没有开场模板不许拨号——接口侧直接拒绝。
    const openingTemplate =
      typeof (body.call_task as { prompt_config?: { opening_template?: unknown } })
        .prompt_config?.opening_template === "string"
        ? ((body.call_task as { prompt_config: { opening_template: string } })
            .prompt_config.opening_template as string).trim()
        : "";
    if (!openingTemplate) {
      throw new UserError("缺少开场模板（prompt_config.opening_template），禁止拨号", 400);
    }

    // M9-B：call_task（含 buyer_facts 底牌卡）体积硬护栏，防超 20KB 上限。
    const callTaskSize = JSON.stringify(body.call_task).length;
    if (callTaskSize > 20 * 1024) {
      throw new UserError(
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
      typeof (body.call_task.supplier as { name?: string } | undefined)?.name === "string"
        ? (body.call_task.supplier as { name: string }).name
        : "V2 试拨测试";
    const title = (body.title || `V2 真机试拨 · ${supplierName}`).slice(0, 80);

    const templatePayload = {
      id: "inquiry-v2",
      kind: "inquiry",
      title,
      call_task_spec: body.call_task,
      // FR-014：把这通电话关联回询价任务里的那一家（供应商会话编号），
      // 挂断后服务端自动归档用它定位 supplier_sessions 里的会话。
      supplier_session_id: supplierSessionIdFromCallTask(body.call_task),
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

    return NextResponse.json({ ok: true, session_id: requestId, number }, { status: 201 });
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
