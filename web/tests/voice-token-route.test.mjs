// W1 Day 3：/api/inquiry-v2/voice/token 路由行为测试。
// 真实 Python 桥执行（agents_clone_template / agent-compile-spec，临时 db_path 隔离），
// LiveKit 环境变量用 mock 值；房间创建走 voice-token-core 导出的 roomCreationSeam
// （单元测试替换该对象属性短路网络，绝不连真实 LiveKit）。校验顺序钉死：
// (a) agent_id_required 400 → (b) livekit_not_configured 503 →
// (c) agent_not_found / opening_template_required 400 → (d) spec_too_large 400。
// 房名前缀断言只用导出的 WEB_TEST_ROOM_PREFIX 常量（唯一来源
// services/agent/room_kind.py 的 WEB_TEST_PREFIX；本文件不写字面前缀）。
// （Next 15 路由类型校验只允许 route.ts 导出 HTTP 处理器 + 段配置，POST 仍从
// route.ts 导入，seam/纯助手从 voice-token-core.ts 导入——Task 3 拆分，断言不动。）
import test from "node:test";
import assert from "node:assert/strict";
import { register } from "node:module";
import { pathToFileURL, fileURLToPath } from "node:url";
import path from "node:path";
import os from "node:os";
import { mkdtempSync } from "node:fs";

const HELPERS = path.dirname(fileURLToPath(import.meta.url)) + "/helpers";
register("./alias-loader.mjs", pathToFileURL(HELPERS + "/"));

const { POST } = await import("../app/api/inquiry-v2/voice/token/route.ts");
const { POST: evalScriptsPOST } = await import("../app/api/inquiry-v2/eval-scripts/route.ts");
const { roomCreationSeam, buildRoomMetadata, WEB_TEST_ROOM_PREFIX, resolveLivekitAgentName } =
  await import("../lib/inquiry-v2/voice-token-core.ts");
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

// ─── W1 Day 3 Task 3：LiveVoiceTestDrawer 纯助手（错误映射 + 会话状态机） ───
// node --test 的 TypeScript 类型剥离不处理 JSX，无法直接 import .tsx；纯助手按
// 契约放抽屉同级小模块 voice-test-helpers.ts（抽屉文件原样 re-export 保持
// 「从抽屉导出」的 TS 使用方契约）。这里只钉纯助手行为，不钉事件形状。
const {
  mapVoiceConnectError,
  nextVoiceSessionState,
  upsertVoiceTurn,
  buildVoiceBadCaseSavePayload,
  summarizeBatchReplayResults,
} = await import("../components/consult-v2/voice-test-helpers.ts");

const MIC_HINT = "无法访问麦克风：请在浏览器地址栏允许麦克风权限后重试";
const LIVEKIT_HINT = "LiveKit 未配置：请在服务器环境变量中设置 LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET";
const SAVE_FIRST_HINT = "请先保存人设并填写开场白后再试";
const GENERIC_HINT = "连接失败，请检查网络后重试";

test("Task3 mapVoiceConnectError：NotAllowedError / 麦克风权限文案 → 麦克风权限提示", () => {
  const notAllowed = new Error("Permission denied");
  notAllowed.name = "NotAllowedError";
  assert.equal(mapVoiceConnectError(notAllowed), MIC_HINT);
  // 部分浏览器只在 message 里给权限文案，按关键词兜底命中。
  assert.equal(
    mapVoiceConnectError(new Error("麦克风权限被拒绝：permission denied by user")),
    MIC_HINT,
  );
});

test("Task3 mapVoiceConnectError：503 或 livekit_not_configured → LiveKit 未配置提示", () => {
  // 路由 503 原始 JSON：抽屉抛 Error 并挂 status/code（fetch 响应解析路径）。
  assert.equal(
    mapVoiceConnectError(
      Object.assign(new Error("livekit_not_configured"), { status: 503, code: "livekit_not_configured" }),
    ),
    LIVEKIT_HINT,
  );
  // 只有 status（错误体解析失败）同样命中。
  assert.equal(mapVoiceConnectError({ status: 503 }), LIVEKIT_HINT);
  // 只有 code（脱掉 HTTP 外壳）同样命中。
  assert.equal(mapVoiceConnectError({ code: "livekit_not_configured" }), LIVEKIT_HINT);
});

test("Task3 mapVoiceConnectError：400 agent_not_found / opening_template_required → 先保存人设提示", () => {
  for (const code of ["agent_not_found", "opening_template_required"]) {
    assert.equal(
      mapVoiceConnectError(Object.assign(new Error(code), { status: 400, code })),
      SAVE_FIRST_HINT,
      `code=${code}`,
    );
    assert.equal(mapVoiceConnectError({ status: 400, code }), SAVE_FIRST_HINT, `code=${code}`);
  }
});

test("Task3 mapVoiceConnectError：网络/超时/未知/其它 4xx-5xx → 通用重试提示", () => {
  for (const err of [
    new Error("fetch failed"),
    new Error("ConnectionError: websocket closed"),
    { status: 502, code: "voice_token_compile_failed" },
    { status: 400, code: "agent_id_required" },
    { status: 400, code: "spec_too_large" },
    "boom",
    null,
    undefined,
  ]) {
    assert.equal(mapVoiceConnectError(err), GENERIC_HINT);
  }
});

test("Task3 nextVoiceSessionState：抽屉会话状态机全迁移表（非法迁移原地不动）", () => {
  // 正常生命周期
  assert.equal(nextVoiceSessionState("idle", "start"), "connecting");
  assert.equal(nextVoiceSessionState("connecting", "connected_ok"), "connected");
  assert.equal(nextVoiceSessionState("connecting", "connect_failed"), "error");
  assert.equal(nextVoiceSessionState("connecting", "hangup"), "closed", "连接中可取消");
  assert.equal(nextVoiceSessionState("connected", "hangup"), "closed");
  assert.equal(nextVoiceSessionState("connected", "remote_closed"), "closed", "对方挂断→已结束");
  assert.equal(nextVoiceSessionState("connecting", "remote_closed"), "error", "接通前对端断开按失败算");
  // 重试与复位
  assert.equal(nextVoiceSessionState("error", "start"), "connecting");
  assert.equal(nextVoiceSessionState("closed", "start"), "connecting");
  assert.equal(nextVoiceSessionState("error", "reset"), "idle");
  assert.equal(nextVoiceSessionState("closed", "reset"), "idle");
  // 非法迁移一律返回原状态（绝不闪回旧状态）
  assert.equal(nextVoiceSessionState("idle", "connected_ok"), "idle");
  assert.equal(nextVoiceSessionState("connected", "start"), "connected");
  assert.equal(nextVoiceSessionState("error", "hangup"), "error");
  assert.equal(nextVoiceSessionState("idle", "reset"), "idle");
});

test("resolveLivekitAgentName defaults to persona-voice-agent and respects override", () => {
  assert.equal(resolveLivekitAgentName({}), "persona-voice-agent");
  assert.equal(
    resolveLivekitAgentName({ LIVEKIT_AGENT_NAME: "custom-agent" }),
    "custom-agent",
  );
});

test("upsertVoiceTurn merges streaming partial segments by segmentId and deduplicates DataReceived finals", () => {
  let turns = [];
  let seq = 0;
  const nextId = () => ++seq;

  // Streaming AI partials with the same segmentId update a single bubble in place
  turns = upsertVoiceTurn(turns, { role: "ai", text: "您", segmentId: "seg_ai_1", final: false }, nextId);
  turns = upsertVoiceTurn(turns, { role: "ai", text: "您好，我是深圳觅拓", segmentId: "seg_ai_1", final: true }, nextId);
  assert.equal(turns.length, 1);
  assert.equal(turns[0].text, "您好，我是深圳觅拓");

  // Streaming customer ASR partials with the same segmentId update one bubble
  turns = upsertVoiceTurn(turns, { role: "customer", text: "喂喂喂，能", segmentId: "seg_u_1", final: false }, nextId);
  turns = upsertVoiceTurn(turns, { role: "customer", text: "喂喂喂，能听到我说。", segmentId: "seg_u_1", final: true }, nextId);
  assert.equal(turns.length, 2);
  assert.equal(turns[1].text, "喂喂喂，能听到我说。");

  // Duplicate DataReceived final without segmentId does not create a second identical bubble
  turns = upsertVoiceTurn(turns, { role: "customer", text: "喂喂喂，能听到我说。" }, nextId);
  assert.equal(turns.length, 2);

  // New distinct sentence appends normally
  turns = upsertVoiceTurn(turns, { role: "ai", text: "请问你们4090月租多少钱？", segmentId: "seg_ai_2", final: true }, nextId);
  assert.equal(turns.length, 3);
});

test("buildVoiceBadCaseSavePayload wraps fields in script and POST /api/inquiry-v2/eval-scripts accepts it", async () => {
  assert.equal(
    buildVoiceBadCaseSavePayload("ag_1", "工作站人设", [
      { id: 1, role: "ai", text: "你好，请问是智回吗？" },
      { id: 2, role: "system", text: "对方已结束" },
    ]),
    null,
  );

  const payload = buildVoiceBadCaseSavePayload("ag_1", "工作站人设", [
    { id: 1, role: "ai", text: "你好，请问是智回吗？" },
    { id: 2, role: "customer", text: "180" },
    { id: 3, role: "ai", text: "好，180开头，后面几位您说下。" },
    { id: 4, role: "customer", text: "773" },
  ]);
  assert.ok(payload);
  assert.equal(payload.action, "save");
  assert.equal(typeof payload.script, "object");
  assert.ok(payload.script !== null);
  assert.equal(payload.script.agent_id, "ag_1");
  assert.equal(payload.script.turns.length, 2);
  assert.deepEqual(
    payload.script.turns.map((t) => ({ role: t.role, text: t.text })),
    [
      { role: "customer", text: "180" },
      { role: "customer", text: "773" },
    ],
  );
  assert.equal(payload.script.expectations.must_not_hangup_before_turn, 2);

  // End-to-end verification against POST /api/inquiry-v2/eval-scripts (no 400 script_required)
  const dbPath = tmpdb();
  const res = await evalScriptsPOST(
    new Request("http://localhost/api/inquiry-v2/eval-scripts", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ ...payload, db_path: dbPath }),
    }),
  );
  assert.equal(res.status, 200);
  const out = await res.json();
  assert.equal(out.ok, true);
  assert.ok(out.script?.script_id);
  assert.equal(out.script.agent_id, "ag_1");
  assert.equal(out.script.turns.length, 2);
});

test("summarizeBatchReplayResults computes totals, pass/fail counts, passRate, failedIds, and label", () => {
  assert.equal(typeof summarizeBatchReplayResults, "function");

  assert.deepEqual(summarizeBatchReplayResults([]), {
    total: 0,
    passed: 0,
    failed: 0,
    passRate: 0,
    failedIds: [],
    label: "通过 0 / 0",
  });

  assert.deepEqual(
    summarizeBatchReplayResults([
      { script_id: "s1", title: "案例1", passed: true },
      { script_id: "s2", title: "案例2", passed: true },
    ]),
    {
      total: 2,
      passed: 2,
      failed: 0,
      passRate: 100,
      failedIds: [],
      label: "通过 2 / 2",
    },
  );

  assert.deepEqual(
    summarizeBatchReplayResults([
      { script_id: "s1", title: "案例1", passed: true },
      { script_id: "s2", title: "案例2", passed: false },
      { script_id: "s3", title: "案例3", passed: true, error: "timeout" },
    ]),
    {
      total: 3,
      passed: 1,
      failed: 2,
      passRate: 33,
      failedIds: ["s2", "s3"],
      label: "通过 1 / 3",
    },
  );
});
