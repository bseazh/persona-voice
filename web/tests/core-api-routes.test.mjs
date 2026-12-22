// P1-2：4 个核心 Web 接口路由的真实行为单测（calls/[callId]、prompt-preview、intake、compare）。
import test from "node:test";
import assert from "node:assert/strict";
import { register } from "node:module";
import { pathToFileURL } from "node:url";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HELPERS = path.dirname(fileURLToPath(import.meta.url)) + "/helpers";
register("./alias-loader.mjs", pathToFileURL(HELPERS + "/"));

const { NextRequest } = await import("next/server");
const { TEST_AUTH_TOKEN, stubState } = await import("./helpers/consultation-stub.mjs");
const { GET: callDetailGET } = await import("../app/api/inquiry-v2/calls/[callId]/route.ts");
const { POST: previewPOST } = await import("../app/api/inquiry-v2/prompt-preview/route.ts");
const { POST: intakePOST } = await import("../app/api/inquiry-v2/intake/route.ts");
const { POST: comparePOST } = await import("../app/api/inquiry-v2/compare/route.ts");

const CALL_ID = "22222222-2222-4222-8222-222222222222";
const authed = (url, init = {}) =>
  new NextRequest(url, {
    ...init,
    headers: { "content-type": "application/json", ...(init.headers || {}), cookie: `consultation_session=${TEST_AUTH_TOKEN}` },
  });

// ---- GET /api/inquiry-v2/calls/[callId] ------------------------------------
test("calls/[callId]: 未登录 401、非法 UUID 400、无记录 404", async () => {
  stubState.callRow = null;
  const unauth = await callDetailGET(
    new NextRequest(`http://localhost/api/inquiry-v2/calls/${CALL_ID}`),
    { params: Promise.resolve({ callId: CALL_ID }) },
  );
  assert.equal(unauth.status, 401);

  const badId = await callDetailGET(
    authed("http://localhost/api/inquiry-v2/calls/not-a-uuid"),
    { params: Promise.resolve({ callId: "not-a-uuid" }) },
  );
  assert.equal(badId.status, 400);

  const missing = await callDetailGET(
    authed(`http://localhost/api/inquiry-v2/calls/${CALL_ID}`),
    { params: Promise.resolve({ callId: CALL_ID }) },
  );
  assert.equal(missing.status, 404);
});

test("calls/[callId]: 正常返回完整通话档案与白盒 trace 卡片", async () => {
  stubState.callRow = {
    id: CALL_ID,
    title: "显控科技",
    mode: "phone",
    status: "closed",
    voice_state: "ended",
    room_name: "sim-ai-test",
    duration_seconds: 42,
    created_at: "2026-12-22T10:00:00Z",
    template: null,
  };
  stubState.callMessages = [{ id: "m1", role: "user", text: "哪里？", interrupted: false, created_at: "2026-12-22T10:00:01Z" }];
  stubState.callEvents = [
    {
      seq: 1,
      kind: "voice.turn_context_snapshot",
      turn_id: 1,
      payload: { turn_seq: 1, turn_id: 1, entry: "unified", user_text: "哪里？", chat_ctx: { n_items: 2 } },
      created_at: "2026-12-22T10:00:01Z",
    },
    {
      seq: 2,
      kind: "voice.turn_output_snapshot",
      turn_id: 1,
      payload: { turn_seq: 1, turn_id: 1, raw_llm_text: "觅拓机器人，姓何。", tts_text: "觅拓机器人，姓何。" },
      created_at: "2026-12-22T10:00:02Z",
    },
  ];
  const res = await callDetailGET(
    authed(`http://localhost/api/inquiry-v2/calls/${CALL_ID}`),
    { params: Promise.resolve({ callId: CALL_ID }) },
  );
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.trace.length, 1);
  assert.equal(body.trace[0].output.tts_text, "觅拓机器人，姓何。");
});

// ---- POST /api/inquiry-v2/prompt-preview -----------------------------------
test("prompt-preview: 缺 task 返回 400", async () => {
  const res = await previewPOST(
    authed("http://localhost/api/inquiry-v2/prompt-preview", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  );
  assert.equal(res.status, 400);
  const body = await res.json();
  assert.equal(body.error, "task_required");
});

// ---- POST /api/inquiry-v2/intake -------------------------------------------
test("intake: 空需求/超长/非法 mode 返回 400；offline 模式真实走通 Python 桥", async () => {
  const empty = await intakePOST(new Request("http://localhost/api/inquiry-v2/intake", {
    method: "POST",
    body: JSON.stringify({ request: "   " }),
  }));
  assert.equal(empty.status, 400);

  const tooLong = await intakePOST(new Request("http://localhost/api/inquiry-v2/intake", {
    method: "POST",
    body: JSON.stringify({ request: "长".repeat(2001) }),
  }));
  assert.equal(tooLong.status, 400);

  const badMode = await intakePOST(new Request("http://localhost/api/inquiry-v2/intake", {
    method: "POST",
    body: JSON.stringify({ request: "找深圳工作站租赁", mode: "invalid" }),
  }));
  assert.equal(badMode.status, 400);

  const ok = await intakePOST(new Request("http://localhost/api/inquiry-v2/intake", {
    method: "POST",
    body: JSON.stringify({ request: "找深圳工作站租赁，低配和高配两档问月租现货", mode: "offline" }),
  }));
  assert.equal(ok.status, 200);
  const data = await ok.json();
  assert.equal(data.ok, true);
  assert.equal(data.mode_effective, "offline");
  assert.ok(data.result?.spec && data.matched_profile, "offline intake 必须经 Python 桥返回 result.spec 与 matched_profile");
});

// ---- POST /api/inquiry-v2/compare ------------------------------------------
test("compare: 缺 spec / 空 results / 超 50 条均返回 400", async () => {
  const noSpec = await comparePOST(new Request("http://localhost/api/inquiry-v2/compare", {
    method: "POST",
    body: JSON.stringify({ results: [{}] }),
  }));
  assert.equal(noSpec.status, 400);

  const emptyRes = await comparePOST(new Request("http://localhost/api/inquiry-v2/compare", {
    method: "POST",
    body: JSON.stringify({ spec: {}, results: [] }),
  }));
  assert.equal(emptyRes.status, 400);

  const tooMany = await comparePOST(new Request("http://localhost/api/inquiry-v2/compare", {
    method: "POST",
    body: JSON.stringify({ spec: {}, results: Array.from({ length: 51 }, () => ({})) }),
  }));
  assert.equal(tooMany.status, 400);
});
