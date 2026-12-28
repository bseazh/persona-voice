/**
 * POST /api/inquiry-v2/voice/token — 网页试麦（LiveKit WebRTC 麦克风实时语音测试）令牌签发。
 * W1 Day 3：编译选中智能体（真实 Python 桥 agent-compile-spec）→ 把编译规格挂到
 * web-test-<uuid> 房间 metadata → 给浏览器铸造入房 JWT。全程不碰 SIP/Asterisk/电话
 * 系统（"phone-balanced" 只是声学档位标签，表示与真机同款 VAD/回合参数）。
 *
 * 校验顺序（钉死，配置错误绝不铸造令牌）：
 *   (a) 缺/空白 agent_id                → 400 agent_id_required
 *   (b) LIVEKIT_URL/API_KEY/API_SECRET 任一缺失 → 503 livekit_not_configured
 *   (c) 未知 agent_id / 开场白空白        → 400 agent_not_found / opening_template_required
 *       （这两条要过桥编译，所以必须在 (a)(b) 之后——先挡配置错，再花钱编译）
 *   (d) 编译规格 JSON.stringify 超过 20KB → 400 spec_too_large
 * 成功 200：{ ok, room_name: "web-test-<uuid>", token, livekit_url, agent_id,
 *             acoustic_profile: "phone-balanced" }
 *
 * 环境变量名与 web/lib/phone.ts 现有 LiveKit 约定完全一致（不发明新名）。
 * `db_path` 为测试专用透传（单元测试指向临时库走真实桥）；生产请求不会携带。
 * `opening_template` / `system_prompt` 本阶段按契约接受但暂不生效（草稿覆盖
 * 待 Task 3 抽屉接线评估）；开场白空白校验针对的是 agent 已保存的开场白。
 */
import { AccessToken, RoomServiceClient } from "livekit-server-sdk";
import { agentCompileSpec, type DriverError } from "@/lib/inquiry-v2/driver-client";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// "web-test-" 前缀唯一来源是 services/agent/room_kind.py（WEB_TEST_PREFIX）。
// TS 无法导入 Python 模块：全仓库仅此处保留这一个 TS 字面量作为常量，其余
// 代码一律引用本常量，绝不另写字面量或前缀判断（AGENTS.md 铁律）。
export const WEB_TEST_ROOM_PREFIX = "web-test-";

// 20KB 护栏（与 services/agent/agent.py 的 WEB_TEST_METADATA_MAX_CHARS 同值）：
// 房间 metadata 超限会被 worker 侧判 {}（宁可空配，不可坏配），所以签发前先挡。
const METADATA_MAX_CHARS = 20 * 1024;

/**
 * 模块级接缝：单元测试替换 ``roomCreationSeam.createWebTestRoom`` 属性即可短路
 * LiveKit 网络调用（ESM 导出绑定不可变，所以用对象属性承载而不是直接导出函数；
 * 单元测试从不接触真实 LiveKit）。生产实现仅在调用时构造 RoomServiceClient，
 * 导入本模块绝不产生网络连接。HTTP 端点沿用 phone.ts 的 LIVEKIT_API_URL 约定。
 */
export const roomCreationSeam = {
  async createWebTestRoom(args: {
    roomName: string;
    metadata: string;
  }): Promise<{ room_name: string }> {
    const client = new RoomServiceClient(
      process.env.LIVEKIT_API_URL || "http://127.0.0.1:7880",
      process.env.LIVEKIT_API_KEY,
      process.env.LIVEKIT_API_SECRET,
      { requestTimeout: 5, failover: false },
    );
    await client.createRoom({ name: args.roomName, metadata: args.metadata });
    return { room_name: args.roomName };
  },
};

/** 编译规格 → 房间 metadata JSON 字符串；超过 20KB 返回 null（路由映射 spec_too_large）。 */
export function buildRoomMetadata(callTask: unknown): string | null {
  const metadata = JSON.stringify({ call_task_spec: callTask });
  if (metadata.length > METADATA_MAX_CHARS) return null;
  return metadata;
}

const errDetail = (err: unknown): string =>
  err instanceof Error ? String((err as DriverError).detail ?? err.message) : String(err);

export async function POST(req: Request) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ ok: false, error: "invalid_json_body" }, { status: 400 });
  }
  const payload = (body ?? {}) as Record<string, unknown>;

  // ---- (a) agent_id 必填（先于环境检查：入参错误永远优先于配置错误） ----
  const agentId = typeof payload.agent_id === "string" ? payload.agent_id.trim() : "";
  if (!agentId) {
    return Response.json({ ok: false, error: "agent_id_required" }, { status: 400 });
  }

  // ---- (b) LiveKit 环境齐备才继续（缺配置 503，绝不半途铸造令牌） ----
  const livekitUrl = process.env.LIVEKIT_URL;
  const livekitKey = process.env.LIVEKIT_API_KEY;
  const livekitSecret = process.env.LIVEKIT_API_SECRET;
  if (!livekitUrl || !livekitKey || !livekitSecret) {
    return Response.json({ ok: false, error: "livekit_not_configured" }, { status: 503 });
  }

  // ---- (c) 过桥编译（真实 AgentStore.compile_agent_record_to_call_spec） ----
  const supplierName =
    typeof payload.supplier_name === "string" ? payload.supplier_name.trim() : "";
  const dbPath = typeof payload.db_path === "string" && payload.db_path ? payload.db_path : undefined;
  let callTask: Record<string, unknown>;
  try {
    const compiled = await agentCompileSpec({
      agent_id: agentId,
      ...(supplierName ? { supplier: { name: supplierName } } : {}),
      ...(dbPath ? { db_path: dbPath } : {}),
    });
    callTask = compiled.call_task;
  } catch (err) {
    const detail = errDetail(err);
    // 桥把命令层 ValueError 变成 "ValueError: <msg>" 文案；按精确前缀映射 400，
    // 其余（sqlite 打不开等基础设施崩溃）→ 502，不冒充客户端错误。
    if (detail.startsWith("ValueError: Unknown agent:")) {
      return Response.json({ ok: false, error: "agent_not_found", detail }, { status: 400 });
    }
    if (detail.startsWith("ValueError: opening_template_required")) {
      return Response.json(
        { ok: false, error: "opening_template_required", detail },
        { status: 400 },
      );
    }
    return Response.json(
      { ok: false, error: "voice_token_compile_failed", detail },
      { status: 502 },
    );
  }

  // ---- (d) 20KB 护栏：超限 400 spec_too_large（metadata 超限会被 worker 判 {}） ----
  const metadata = buildRoomMetadata(callTask);
  if (metadata === null) {
    return Response.json({ ok: false, error: "spec_too_large" }, { status: 400 });
  }

  // ---- 建房（经接缝；metadata 携带 call_task_spec，worker 接房时解析配置） ----
  const roomName = `${WEB_TEST_ROOM_PREFIX}${crypto.randomUUID()}`;
  await roomCreationSeam.createWebTestRoom({ roomName, metadata });

  // ---- 铸造入房 JWT：最小授权（仅本房间 join + 双向音视频发布/订阅） ----
  const token = new AccessToken(livekitKey, livekitSecret, {
    identity: `web-tester-${crypto.randomUUID().slice(0, 8)}`,
  });
  token.addGrant({
    room: roomName,
    roomJoin: true,
    canPublish: true,
    canSubscribe: true,
  });
  const jwt = await token.toJwt();

  return Response.json(
    {
      ok: true,
      room_name: roomName,
      token: jwt,
      livekit_url: livekitUrl,
      agent_id: agentId,
      // 声学档位标签：web-test-* 与真机同走 phone-balanced（room_kind.prefer_phone_for_room）。
      acoustic_profile: "phone-balanced",
    },
    { status: 200 },
  );
}
