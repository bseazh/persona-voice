/**
 * 网页试麦令牌签发的可测试内核（W1 Day 3）：把房间创建接缝、房名前缀常量与
 * metadata 护栏从 route.ts 拆出来单独放。
 *
 * 为什么单独成文件：Next 15 build 的路由类型校验只允许 route.ts 导出 HTTP
 * 处理器 + 段配置（`buildRoomMetadata` is not a valid Route export field），
 * 单元测试要直测的纯助手/接缝必须住在 lib 模块里。行为与拆分前逐字一致。
 */
import { AgentDispatchClient, RoomServiceClient } from "livekit-server-sdk";

// 20KB 护栏（与 services/agent/agent.py 的 WEB_TEST_METADATA_MAX_CHARS 同值）：
// 房间 metadata 超限会被 worker 侧判 {}（宁可空配，不可坏配），所以签发前先挡。
const METADATA_MAX_CHARS = 20 * 1024;

// "web-test-" 前缀唯一来源是 services/agent/room_kind.py（WEB_TEST_PREFIX）。
// TS 无法导入 Python 模块：全仓库仅此处保留这一个 TS 字面量作为常量，其余
// 代码一律引用本常量，绝不另写字面量或前缀判断（AGENTS.md 铁律）。
export const WEB_TEST_ROOM_PREFIX = "web-test-";

export function resolveLivekitAgentName(
  env: Record<string, string | undefined> = process.env,
): string {
  const raw = (env.LIVEKIT_AGENT_NAME || "").trim();
  return raw || "persona-voice-agent";
}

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
    const host = process.env.LIVEKIT_API_URL || "http://127.0.0.1:7880";
    const apiKey = process.env.LIVEKIT_API_KEY;
    const apiSecret = process.env.LIVEKIT_API_SECRET;
    const client = new RoomServiceClient(host, apiKey, apiSecret, {
      requestTimeout: 5,
      failover: false,
    });
    await client.createRoom({ name: args.roomName, metadata: args.metadata });
    // services/agent/agent.py 使用 @server.rtc_session(agent_name=AGENT_NAME) 显式派发模式：
    // 只 createRoom 不会自动把 persona-voice-agent 派进 web-test-* 房间，必须显式 createDispatch。
    const dispatcher = new AgentDispatchClient(host, apiKey, apiSecret);
    await dispatcher.createDispatch(args.roomName, resolveLivekitAgentName(), {
      metadata: args.metadata,
    });
    return { room_name: args.roomName };
  },
};

/** 编译规格 → 房间 metadata JSON 字符串；超过 20KB 返回 null（路由映射 spec_too_large）。 */
export function buildRoomMetadata(callTask: unknown): string | null {
  const metadata = JSON.stringify({ call_task_spec: callTask });
  if (metadata.length > METADATA_MAX_CHARS) return null;
  return metadata;
}
