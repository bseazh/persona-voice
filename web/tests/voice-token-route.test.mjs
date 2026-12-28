// W1 Day 3：/api/inquiry-v2/voice/token 路由行为测试。
// 真实 Python 桥执行（agents_clone_template / agent-compile-spec，临时 db_path 隔离），
// LiveKit 环境变量用 mock 值；房间创建走路由模块导出的 roomCreationSeam（单元测试
// 替换该对象属性短路网络，绝不连真实 LiveKit）。校验顺序钉死：
// (a) agent_id_required 400 → (b) livekit_not_configured 503 →
// (c) agent_not_found / opening_template_required 400 → (d) spec_too_large 400。
// 房名前缀断言只用路由导出的 WEB_TEST_ROOM_PREFIX 常量（唯一来源
// services/agent/room_kind.py 的 WEB_TEST_PREFIX；本文件不写字面前缀）。
import test from "node:test";
import assert from "node:assert/strict";
import { register } from "node:module";
import { pathToFileURL, fileURLToPath } from "node:url";
import path from "node:path";
import os from "node:os";
import { mkdtempSync } from "node:fs";

const HELPERS = path.dirname(fileURLToPath(import.meta.url)) + "/helpers";
register("./alias-loader.mjs", pathToFileURL(HELPERS + "/"));

const { POST, roomCreationSeam, buildRoomMetadata, WEB_TEST_ROOM_PREFIX } = await import(
  "../app/api/inquiry-v2/voice/token/route.ts"
);
const { runDriver } = await import("../lib/inquiry-v2/driver-client.ts");

const URL_BASE = "http://localhost/api/inquiry-v2/voice/token";
const postReq = (body) =>
  new Request(URL_BASE, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });

const tmpdb = () => path.join(mkdtempSync(path.join(os.tmpdir(), "voice-token-")), "voice.db");

// mock LiveKit 环境变量（键名与 web/lib/phone.ts 现有约定一致，绝不发明新名）。
const MOCK_ENV = {
  LIVEKIT_URL: "http://127.0.0.1:7880",
  LIVEKIT_API_KEY: "devkey-mock",
  LIVEKIT_API_SECRET: "secret-mock-0123456789abcdef",
};

async function withEnv(env, fn) {
  const saved = {};
  for (const key of Object.keys(MOCK_ENV)) {
    saved[key] = process.env[key];
    if (env && env[key]) process.env[key] = env[key];
    else delete process.env[key];
  }
  try {
    return await fn();
  } finally {
    for (const key of Object.keys(MOCK_ENV)) {
      if (saved[key] === undefined) delete process.env[key];
      else process.env[key] = saved[key];
    }
  }
}

// 每个用例一个全新临时库；seam 桩在用例内替换、用例后还原。
async function withSeamStub(fn) {
  const captured = [];
  const original = roomCreationSeam.createWebTestRoom;
  roomCreationSeam.createWebTestRoom = async (args) => {
    captured.push(args);
    return { room_name: args.roomName };
  };
  try {
    return { captured, result: await fn() };
  } finally {
    roomCreationSeam.createWebTestRoom = original;
  }
}

async function cloneAgent(dbPath, name = "试麦令牌路由智能体") {
  const out = await runDriver("agents_clone_template", {
    db_path: dbPath,
    profile_id: "workstation_rental_dual",
    name,
  });
  return out.agent;
}

test("(a) 缺/空 agent_id → 400 agent_id_required，且先于 LiveKit 环境检查（环境未配置也 400）", async () => {
  await withEnv(null, async () => {
    for (const body of [{}, { agent_id: "" }, { agent_id: "   " }]) {
      const res = await POST(postReq(body));
      assert.equal(res.status, 400, `body=${JSON.stringify(body)}`);
      const out = await res.json();
      assert.equal(out.ok, false);
      assert.equal(out.error, "agent_id_required");
    }
  });
});

test("(b) LiveKit 环境缺失/不齐 → 503 livekit_not_configured（不铸造令牌、不建房间）", async () => {
  await withEnv(null, async () => {
    const res = await POST(postReq({ agent_id: "agt-x" }));
    assert.equal(res.status, 503);
    const out = await res.json();
    assert.equal(out.ok, false);
    assert.equal(out.error, "livekit_not_configured");
  });
  // 只有 KEY+SECRET 缺 URL 同样 503（三个变量缺一不可）。
  await withEnv({ LIVEKIT_API_KEY: MOCK_ENV.LIVEKIT_API_KEY, LIVEKIT_API_SECRET: MOCK_ENV.LIVEKIT_API_SECRET }, async () => {
    const res = await POST(postReq({ agent_id: "agt-x" }));
    assert.equal(res.status, 503);
    assert.equal((await res.json()).error, "livekit_not_configured");
  });
});

test("(c1) 未知 agent_id → 400 agent_not_found（真实桥编译，临时 db_path）", async () => {
  const dbPath = tmpdb();
  await withEnv(MOCK_ENV, async () => {
    const res = await POST(postReq({ agent_id: "agt-never-existed", db_path: dbPath }));
    assert.equal(res.status, 400);
    const out = await res.json();
    assert.equal(out.ok, false);
    assert.equal(out.error, "agent_not_found");
  });
});

test("(c2) agent 开场白空白 → 400 opening_template_required", async () => {
  const dbPath = tmpdb();
  const agent = await cloneAgent(dbPath, "空白开场白智能体");
  await runDriver("agents_save", {
    db_path: dbPath,
    agent: { agent_id: agent.agent_id, opening_template: "   " },
  });
  await withEnv(MOCK_ENV, async () => {
    const res = await POST(postReq({ agent_id: agent.agent_id, db_path: dbPath }));
    assert.equal(res.status, 400);
    const out = await res.json();
    assert.equal(out.ok, false);
    assert.equal(out.error, "opening_template_required");
  });
});

test("成功路径：试麦前缀+uuid 房名 + 3 段 JWT + metadata 带 call_task_spec（seam 桩收到的房名一致）", async () => {
  const dbPath = tmpdb();
  const agent = await cloneAgent(dbPath);
  await withEnv(MOCK_ENV, async () => {
    let out;
    const { captured } = await withSeamStub(async () => {
      const res = await POST(postReq({ agent_id: agent.agent_id, db_path: dbPath }));
      assert.equal(res.status, 200);
      out = await res.json();
      return out;
    });
    // 全程只允许经 seam 建一次房；桩生效期间绝不触网。
    assert.equal(captured.length, 1, "room 创建必须且只能经 seam 调一次");
    assert.equal(out.ok, true);
    // 房名 = 路由常量前缀 + uuid v4（前缀字面量唯一在 route.ts，此处只用常量断言）。
    assert.ok(out.room_name.startsWith(WEB_TEST_ROOM_PREFIX), "房名必须以路由导出的试麦前缀开头");
    const roomSuffix = out.room_name.slice(WEB_TEST_ROOM_PREFIX.length);
    assert.match(
      roomSuffix,
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
      "前缀之后必须是 crypto.randomUUID() 的 uuid v4",
    );
    assert.equal(out.livekit_url, MOCK_ENV.LIVEKIT_URL);
    assert.equal(out.agent_id, agent.agent_id);
    assert.equal(out.acoustic_profile, "phone-balanced");
    const jwtParts = String(out.token).split(".");
    assert.equal(jwtParts.length, 3, "JWT 必须 3 段");
    assert.ok(jwtParts.every((p) => p.length > 0));

    // 桩断言：房名一致、metadata JSON 带 call_task_spec 且 ≤20KB。
    assert.equal(captured[0].roomName, out.room_name);
    const metadata = JSON.parse(captured[0].metadata);
    assert.equal(metadata.call_task_spec.call_task_id, `call_${agent.agent_id}`);
    assert.ok(
      Buffer.byteLength(captured[0].metadata, "utf8") <= 20 * 1024,
      "room metadata 必须 ≤20KB",
    );
  });
});

test("(d) buildRoomMetadata 纯助手：>20KB 返回 null（路由映射 spec_too_large），正常对象往返无损", () => {
  const small = { call_task_id: "call_x", objective: "询价" };
  const meta = buildRoomMetadata(small);
  assert.equal(typeof meta, "string");
  // metadata 形状钉死：{ call_task_spec: <编译规格> }（worker 侧按此键解析）。
  assert.deepEqual(JSON.parse(meta), { call_task_spec: small });

  const huge = { call_task_id: "call_x", objective: "x".repeat(25 * 1024) };
  assert.equal(buildRoomMetadata(huge), null);
});
