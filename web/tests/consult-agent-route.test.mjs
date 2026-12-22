// AGENTS.md §7 盲区补测：consult-agent 路由鉴权、20KB 事件限额、8000 字逐字稿限额与 voice. 前缀入库。
import test from "node:test";
import assert from "node:assert/strict";
import { register } from "node:module";
import { pathToFileURL } from "node:url";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HELPERS = path.dirname(fileURLToPath(import.meta.url)) + "/helpers";
register("./alias-loader.mjs", pathToFileURL(HELPERS + "/"));

const { NextRequest } = await import("next/server");
const { queries, stubState } = await import("./helpers/consultation-stub.mjs");
const { POST } = await import("../app/api/consult-agent/route.ts");

const SECRET = "s".repeat(40);
const ROOM = "sim-ai-test-room-01";
const UUID1 = "11111111-1111-4111-8111-111111111111";

function postAgent(body, auth = `Bearer ${SECRET}`) {
  return POST(
    new NextRequest("http://localhost/api/consult-agent", {
      method: "POST",
      headers: { "content-type": "application/json", authorization: auth },
      body: JSON.stringify(body),
    }),
  );
}

test("consult-agent: 错误或缺失 Bearer secret 必须返回 401", async () => {
  process.env.CONSULTATION_AGENT_SECRET = SECRET;
  const res = await postAgent({ room: ROOM, action: "heartbeat" }, "Bearer wrong");
  assert.equal(res.status, 401);
});

test("consult-agent: 正常白盒快照自动补 voice. 前缀并入库", async () => {
  process.env.CONSULTATION_AGENT_SECRET = SECRET;
  stubState.sessionRow = { id: UUID1, status: "active", voice_state: "active", mode: "phone" };
  queries.length = 0;

  const res = await postAgent({
    room: ROOM,
    action: "turn_context_snapshot",
    event_id: UUID1,
    turn_id: 2,
    payload: { turn_seq: 1, slots: { history_turns: 4 } },
  });
  assert.equal(res.status, 200);
  const insert = queries.find((q) => q.sql.includes("INSERT INTO consult_events"));
  assert.ok(insert, "必须写入 consult_events");
  assert.equal(insert.params[1], "voice.turn_context_snapshot");
  assert.equal(insert.params[4], 2);
});

test("consult-agent（锁定现状）: 单条事件超过 20KB 且未 spill 必须回滚拒收（503）", async () => {
  process.env.CONSULTATION_AGENT_SECRET = SECRET;
  stubState.sessionRow = { id: UUID1, status: "active", voice_state: "active", mode: "phone" };
  queries.length = 0;

  const res = await postAgent({
    room: ROOM,
    action: "turn_context_snapshot",
    event_id: UUID1,
    payload: { huge: "x".repeat(20500) },
  });
  assert.equal(res.status, 503);
  assert.ok(queries.some((q) => q.sql === "ROLLBACK"), "超限事件必须回滚事务、不得入库");
});

test("consult-agent: 已 spill 为合法文件引用的事件必须放行（200）", async () => {
  process.env.CONSULTATION_AGENT_SECRET = SECRET;
  stubState.sessionRow = { id: UUID1, status: "active", voice_state: "active", mode: "phone" };

  const res = await postAgent({
    room: ROOM,
    action: "turn_context_snapshot",
    event_id: UUID1,
    payload: { spilled: true, ref: `${UUID1}.json`, bytes: 32000 },
  });
  assert.equal(res.status, 200);
});

test("consult-agent（锁定现状）: 单条逐字稿超过 8000 字且无 text_ref 必须回滚拒收（503）", async () => {
  process.env.CONSULTATION_AGENT_SECRET = SECRET;
  stubState.sessionRow = { id: UUID1, status: "active", voice_state: "active", mode: "phone" };
  queries.length = 0;

  const res = await postAgent({
    room: ROOM,
    action: "message",
    event_id: UUID1,
    payload: { id: "m1", role: "assistant", text: "字".repeat(8001) },
  });
  assert.equal(res.status, 503);
  assert.ok(queries.some((q) => q.sql === "ROLLBACK"), "超长逐字稿必须回滚事务、不得入库");
});
