// W1 Day 4 Task 2：/api/inquiry-v2/phone/dial 直选人设（agent_id）编译分支行为测试。
// 真实 Python 桥执行 agent-compile-spec（临时 db_path 隔离，与 voice-token-route
// 同款做法）；鉴权/落库走 consultation-stub，网关就绪/拨号走 phone-stub——
// 全程零真实拨号、零真实 Asterisk、零真实 PG，只断言路由行为。
//
// 钉死的契约（与 m8 原始 call_task 路径共存，双模式）：
//   (1) 白名单 403 / consent 400 先于一切（含先于编译：用不存在的 agent_id 证明
//       编译从未发生——若顺序颠倒会得到 400 agent_not_found 而不是 403/400）；
//   (a) 缺/空白 agent_id → 400 agent_id_required；
//   (b) 未知 agent_id → 400 agent_not_found；开场白空白 → 400 opening_template_required
//       （桥 ValueError 精确前缀映射，与 Stage 1/2 路由同款）；
//   (c) supplier_name 覆写透传编译（supplier.name 落进编译规格）；
//   (d) 热词嵌入编译规格顶层 call_task.hotwords；嵌入后超 20KB → 400 spec_too_large；
//   (e) templatePayload 落库带 agent_id（挂断归因 + 一键重拨）；201 响应回显 agent_id；
//   (3) 向后兼容：不带 agent_id 的原始 {number, consent, call_task} 行为不变
//       （落库规格不含 agent_id、不注入 hotwords）。
// 热词断言只认显式 advanced_voice.hotwords（当前桥最小提取与 W1 Day 4 升级版
// extract_agent_hotwords 都会保留显式键），不断言 subjects 派生词，两种提取器下都过。
import test from "node:test";
import assert from "node:assert/strict";
import { register } from "node:module";
import { pathToFileURL, fileURLToPath } from "node:url";
import path from "node:path";
import os from "node:os";
import { mkdtempSync } from "node:fs";

// 注册 "@/..." 别名钩子后再动态导入路由处理器（register 必须先于 import 执行）。
const HELPERS = path.dirname(fileURLToPath(import.meta.url)) + "/helpers";
register("./alias-loader.mjs", pathToFileURL(HELPERS + "/"));

const { NextRequest } = await import("next/server");
const { TEST_AUTH_TOKEN, queries, events } = await import("./helpers/consultation-stub.mjs");
const { phoneCalls } = await import("./helpers/phone-stub.mjs");
const { POST: dialPOST } = await import("../app/api/inquiry-v2/phone/dial/route.ts");
const { runDriver } = await import("../lib/inquiry-v2/driver-client.ts");

const BASE = "http://localhost/api/inquiry-v2/phone/dial";
const authedReq = (body) =>
  new NextRequest(BASE, {
    method: "POST",
    body: JSON.stringify(body),
    headers: { cookie: `consultation_session=${TEST_AUTH_TOKEN}` },
  });

const tmpdb = () => path.join(mkdtempSync(path.join(os.tmpdir(), "dial-agent-")), "voice.db");

// 每个用例全新临时库；克隆模板人设拿到真实可编译的 agent 记录。
async function cloneAgent(dbPath, name = "直拨路由测试智能体") {
  const out = await runDriver("agents_clone_template", {
    db_path: dbPath,
    profile_id: "workstation_rental_dual",
    name,
  });
  return out.agent;
}

// 记录桩状态快照，用例内只允许出现「本用例新增」的副作用。
const snapshot = () => ({ calls: phoneCalls.length, qs: queries.length, evs: events.length });
function assertNoSideEffects(before, label) {
  assert.equal(phoneCalls.length, before.calls, `${label}：绝不允许发起网关拨号`);
  const newInserts = queries
    .slice(before.qs)
    .filter((q) => q.sql.includes("INSERT INTO consult_sessions"));
  assert.equal(newInserts.length, 0, `${label}：绝不允许落库会话`);
}

// ---- (1) 白名单 / consent 先于一切（含先于编译） -----------------------------
test("(1a) 非白名单号码 + agent_id → 403 白名单拒绝，且编译/拨号/落库零发生", async () => {
  const before = snapshot();
  // agent_id 故意用不存在的编号：若路由先编译，会得到 400 agent_not_found 而非 403，
  // 本用例就会红——以此钉死「白名单先于编译」的顺序。
  const res = await dialPOST(
    authedReq({ number: "10086", consent: true, agent_id: "agt-never-existed", db_path: tmpdb() }),
  );
  assert.equal(res.status, 403);
  const out = await res.json();
  assert.equal(out.ok, false);
  assert.ok(out.error.includes("白名单"));
  assertNoSideEffects(before, "非白名单 agent_id 拨号");
});

test("(1b) 缺 consent + agent_id → 400 勾选确认，且编译/拨号/落库零发生", async () => {
  const before = snapshot();
  const res = await dialPOST(
    authedReq({ number: "19221659824", agent_id: "agt-never-existed", db_path: tmpdb() }),
  );
  assert.equal(res.status, 400);
  const out = await res.json();
  assert.equal(out.ok, false);
  assert.ok(out.error.includes("勾选"));
  assertNoSideEffects(before, "缺 consent 的 agent_id 拨号");
});

// ---- (a) 缺/空白 agent_id → 400 agent_id_required ---------------------------
test("(a) agent_id 显式为空/空白 → 400 agent_id_required（绝不落到原始 call_task 报错）", async () => {
  for (const agentId of ["", "   "]) {
    const res = await dialPOST(
      authedReq({ number: "19221659824", consent: true, agent_id: agentId }),
    );
    assert.equal(res.status, 400, `agent_id=${JSON.stringify(agentId)}`);
    const out = await res.json();
    assert.equal(out.ok, false);
    assert.equal(out.error, "agent_id_required");
  }
});

// ---- (b) 未知 agent_id / 开场白空白 → 400（真实桥编译，临时 db_path） --------
test("(b1) 未知 agent_id → 400 agent_not_found（真实桥编译，零拨号零落库）", async () => {
  const before = snapshot();
  const res = await dialPOST(
    authedReq({ number: "19221659824", consent: true, agent_id: "agt-never-existed", db_path: tmpdb() }),
  );
  assert.equal(res.status, 400);
  const out = await res.json();
  assert.equal(out.ok, false);
  assert.equal(out.error, "agent_not_found");
  assert.ok(String(out.detail).includes("agt-never-existed"), "detail 透传桥文案便于排查");
  assertNoSideEffects(before, "未知 agent_id 拨号");
});

test("(b2) agent 开场白空白 → 400 opening_template_required（D14 契约，编译路径）", async () => {
  const dbPath = tmpdb();
  const agent = await cloneAgent(dbPath, "空白开场白直拨智能体");
  await runDriver("agents_save", {
    db_path: dbPath,
    agent: { agent_id: agent.agent_id, opening_template: "   " },
  });
  const before = snapshot();
  const res = await dialPOST(
    authedReq({ number: "19221659824", consent: true, agent_id: agent.agent_id, db_path: dbPath }),
  );
  assert.equal(res.status, 400);
  const out = await res.json();
  assert.equal(out.ok, false);
  assert.equal(out.error, "opening_template_required");
  assertNoSideEffects(before, "空白开场白 agent 拨号");
});

// ---- 成功路径：编译 + 热词嵌入 + templatePayload.agent_id + 201（桩拨号） -----
test("成功路径：agent_id 编译含热词/supplier 覆写，落库带 agent_id，桩拨号恰好一次（201）", async () => {
  const dbPath = tmpdb();
  const agent = await cloneAgent(dbPath);
  // 显式热词键：当前桥最小提取与 W1 Day 4 升级提取器都保留显式键（断言子集即稳）。
  await runDriver("agents_save", {
    db_path: dbPath,
    agent: { agent_id: agent.agent_id, advanced_voice: { hotwords: ["4090", "42U"] } },
  });

  const before = snapshot();
  const res = await dialPOST(
    authedReq({
      number: "19221659824",
      consent: true,
      agent_id: agent.agent_id,
      supplier_name: "优易电脑租赁（深圳）有限公司",
      db_path: dbPath,
    }),
  );
  assert.equal(res.status, 201);
  const out = await res.json();
  assert.equal(out.ok, true);
  assert.equal(out.number, "19221659824");
  assert.ok(out.session_id, "必须返回会话编号");
  assert.equal(out.agent_id, agent.agent_id, "201 响应必须回显 agent_id（归因/重拨用）");

  // 唯一的网关出口是测试桩：恰好一次、路径与载荷与原始路径完全同款。
  assert.equal(phoneCalls.length - before.calls, 1, "必须且只经桩拨号一次");
  assert.deepEqual(phoneCalls.at(-1), {
    path: "dial",
    body: { number: "19221659824", request_id: out.session_id },
  });

  // 落库证据：INSERT 的 template JSON 里拿到编译规格——证明编译真的发生了。
  const inserts = queries
    .slice(before.qs)
    .filter((q) => q.sql.includes("INSERT INTO consult_sessions"));
  assert.equal(inserts.length, 1, "必须落一条 consult_sessions");
  const template = JSON.parse(inserts[0].params[2]);
  assert.equal(template.agent_id, agent.agent_id, "templatePayload 必须带 agent_id");
  const spec = template.call_task_spec;
  assert.equal(spec.call_task_id, `call_${agent.agent_id}`, "编译规格必须来自选中人设");
  assert.ok(
    typeof spec.prompt_config?.opening_template === "string" &&
      spec.prompt_config.opening_template.trim().length > 0,
    "编译规格必须带非空开场白",
  );
  assert.equal(spec.supplier?.name, "优易电脑租赁（深圳）有限公司", "supplier_name 覆写必须透传编译");
  assert.ok(Array.isArray(spec.hotwords), "热词必须嵌入规格顶层 call_task.hotwords");
  for (const word of ["4090", "42U"]) {
    assert.ok(
      spec.hotwords.includes(word),
      `显式热词 ${word} 必须出现在嵌入的热词里（两种提取器下都成立）`,
    );
  }
  for (const word of spec.hotwords) {
    assert.ok(typeof word === "string" && word.trim().length > 0, "热词必须是非空字符串");
  }
  assert.ok(
    JSON.stringify(spec).length <= 20 * 1024,
    "落库规格必须 ≤20KB",
  );

  const requested = events.slice(before.evs).filter((e) => e.name === "phone.requested");
  assert.equal(requested.length, 1, "必须落一条 phone.requested 事件");
  assert.equal(requested[0].payload.voice_route, "pipeline-minimax");
});

// ---- (d) 热词嵌入后超 20KB → 400 spec_too_large ------------------------------
test("(d) 巨量热词嵌入后规格超 20KB → 400 spec_too_large，零拨号零落库", async () => {
  const dbPath = tmpdb();
  const agent = await cloneAgent(dbPath, "超限热词直拨智能体");
  // 120 个 ×~300 字符的热词：最小提取（无上限）与升级提取（上限 100 条）算出来都超 20KB。
  const hugeHotwords = Array.from({ length: 120 }, (_, i) => `热词${"A".repeat(280)}${i}`);
  await runDriver("agents_save", {
    db_path: dbPath,
    agent: { agent_id: agent.agent_id, advanced_voice: { hotwords: hugeHotwords } },
  });

  const before = snapshot();
  const res = await dialPOST(
    authedReq({ number: "19221659824", consent: true, agent_id: agent.agent_id, db_path: dbPath }),
  );
  assert.equal(res.status, 400);
  const out = await res.json();
  assert.equal(out.ok, false);
  assert.equal(out.error, "spec_too_large");
  assertNoSideEffects(before, "超限规格拨号");
});

// ---- (3) 向后兼容：原始 call_task 路径行为不变（Review Focus #3） -------------
test("(3) 不带 agent_id 的原始 call_task 路径：201 主流程不变，落库不注入 agent_id/hotwords", async () => {
  const callTask = {
    supplier: { name: "优易电脑租赁（深圳）有限公司" },
    prompt_config: { opening_template: "喂你好，请问你们这边工作站出租吗？" },
  };
  const before = snapshot();
  const res = await dialPOST(
    authedReq({ number: "19221659824", consent: true, call_task: callTask }),
  );
  assert.equal(res.status, 201);
  const out = await res.json();
  assert.equal(out.ok, true);
  assert.equal(out.number, "19221659824");
  assert.equal(out.agent_id, undefined, "原始路径响应不得回显 agent_id");
  assert.deepEqual(phoneCalls.at(-1), {
    path: "dial",
    body: { number: "19221659824", request_id: out.session_id },
  });

  const inserts = queries
    .slice(before.qs)
    .filter((q) => q.sql.includes("INSERT INTO consult_sessions"));
  assert.equal(inserts.length, 1);
  const template = JSON.parse(inserts[0].params[2]);
  assert.equal(template.agent_id, undefined, "原始路径落库不得出现 agent_id 键");
  assert.deepEqual(
    template.call_task_spec,
    callTask,
    "原始路径落库规格必须是调用方原样 call_task（不注入 hotwords）",
  );
});

test("(3b) 既无 agent_id 也无 call_task → 400 缺少 call_task（原始路径报错文案不变）", async () => {
  const res = await dialPOST(authedReq({ number: "19221659824", consent: true }));
  assert.equal(res.status, 400);
  const out = await res.json();
  assert.equal(out.ok, false);
  assert.ok(out.error.includes("call_task"));
});
