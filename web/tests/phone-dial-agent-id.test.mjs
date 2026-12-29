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
const { TEST_AUTH_TOKEN, db, queries, events } = await import("./helpers/consultation-stub.mjs");
const { phoneCalls } = await import("./helpers/phone-stub.mjs");
const { POST: dialPOST } = await import("../app/api/inquiry-v2/phone/dial/route.ts");
const { POST: hangupPOST } = await import("../app/api/inquiry-v2/phone/hangup/route.ts");
const { GET: statusGET } = await import("../app/api/inquiry-v2/phone/status/route.ts");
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

// ============================================================================
// W1 Day 4 Task 3：/consult-v2/phone 纯助手函数（append-only）。
// 三个纯函数、零 IO、零桩依赖（不碰 @/lib/phone 与 @/lib/consultation）：
//   - buildDirectAgentDialPayload：直选人设拨号请求体（不含 call_task）；
//   - classifyHangupReason：把真机事件流/状态接口里的真实挂断词表归入五个 UI 标签。
//     词表与代码库实况对齐（services/task/schemas/enums.py HangupReason、
//     services/conversation/turn.py disposition_to_hangup_reason、
//     consultation_voice.py 的 closed/call_disposition/dial_rejected 事件、
//     phone/dial 路由落库的 phone_rejected）：
//       正常结束(ok)    ← normal_completion / time_limit_reached / wrong_number /
//                        supplier_not_matched / user_stopped；closed 前缀
//                        llm_end_call:*、all_questions_answered、
//                        participant_disconnected、operator_hangup
//       小助理拦截(warn) ← disposition F_assistant、ledger voicemail、closed 前缀
//                        assistant_intercept:* / skill_hangup:F_assistant、
//                        hello_streak_wechat_hangup
//       无人接听(warn)  ← no_answer（ledger 与 closed 同名）
//       暴躁挂断(danger) ← disposition E_hostile、ledger supplier_rejected
//                        （E_hostile 在 turn.py 映射为 SUPPLIER_REJECTED）、
//                        closed skill_hangup:E_hostile
//       线路异常(danger) ← technical_error、voice_provider_error、agent_shutdown、
//                        phone_rejected、dial_rejected 事件（拨号建立失败）
//     归因优先级：ledger v2_call_result.hangup_reason（溢出引用跳过）>
//     call_disposition > closed > dial_rejected；认不出的 → unknown。
//   - buildRedialDraft：一键重拨草稿只保留 agent_id/号码/供应商名；
//     新 request_id 由拨号路由生成（草稿绝不携带旧 session/request 编号）。
// ============================================================================
const {
  buildDirectAgentDialPayload,
  classifyHangupReason,
  buildRedialDraft,
} = await import("../lib/inquiry-v2/phone-presets.ts");

// ---- (T3-1) buildDirectAgentDialPayload：直拨请求体形状 ----------------------
test("(T3-1a) 直拨载荷：{number, consent, agent_id}，supplier_name 空白省略、非空携带，绝不夹带 call_task", () => {
  const minimal = buildDirectAgentDialPayload({
    agentId: "agt-1",
    number: "19221659824",
    consent: true,
    supplierName: "   ",
  });
  assert.deepEqual(minimal, { number: "19221659824", consent: true, agent_id: "agt-1" });
  assert.equal("supplier_name" in minimal, false, "空白供应商名必须省略键");
  assert.equal("call_task" in minimal, false, "直拨模式绝不携带 call_task");
  assert.equal("title" in minimal, false);

  const full = buildDirectAgentDialPayload({
    agentId: "  agt-1  ",
    number: " 19221659824 ",
    consent: true,
    supplierName: "优易电脑租赁（深圳）有限公司",
  });
  assert.equal(full.agent_id, "agt-1", "agent_id 必须去除首尾空白");
  assert.equal(full.number, "19221659824");
  assert.equal(full.supplier_name, "优易电脑租赁（深圳）有限公司", "非空供应商名必须透传");
  assert.equal(
    Object.keys(full).sort().join(","),
    "agent_id,consent,number,supplier_name",
    "载荷键集必须精确",
  );
});

test("(T3-1b) 直拨载荷防御：consent 原样透传；agent_id/号码空白 → null（UI 禁用态兜底）", () => {
  assert.equal(
    buildDirectAgentDialPayload({ agentId: "agt-1", number: "19221659824", consent: false }).consent,
    false,
    "consent 只透传不做强制翻转",
  );
  assert.equal(
    buildDirectAgentDialPayload({ agentId: "   ", number: "19221659824", consent: true }),
    null,
    "空白 agent_id 必须返回 null",
  );
  assert.equal(
    buildDirectAgentDialPayload({ agentId: "agt-1", number: "", consent: true }),
    null,
    "空号码必须返回 null",
  );
  assert.equal(buildDirectAgentDialPayload(null), null);
});

// ---- (T3-2) classifyHangupReason：五个标签 + unknown 兜底 --------------------
test("(T3-2a) 正常结束：participant_disconnected / llm_end_call 前缀 / normal_completion → ok", () => {
  const expect = { code: "normal", label: "正常结束", tone: "ok" };
  for (const input of [
    { status: "closed", reason: "participant_disconnected" },
    { status: "closed", reason: "all_questions_answered" },
    { status: "closed", reason: "llm_end_call:all_questions_answered" },
    { call_result: { hangup_reason: "normal_completion" } },
    { call_result: { hangup_reason: "time_limit_reached" } },
    { call_result: { hangup_reason: "wrong_number" } },
    { call_result: { hangup_reason: "supplier_not_matched" } },
    { call_result: { hangup_reason: "user_stopped" } },
  ]) {
    assert.deepEqual(classifyHangupReason(input), expect, JSON.stringify(input));
  }
});

test("(T3-2b) 小助理拦截：F_assistant 处置 / voicemail / assistant_intercept 与 skill_hangup 前缀 → warn", () => {
  const expect = { code: "assistant_intercept", label: "小助理拦截", tone: "warn" };
  for (const input of [
    { kind: "voice.call_disposition", payload: { disposition: "F_assistant" } },
    { call_result: { hangup_reason: "voicemail" } },
    { kind: "voice.closed", payload: { reason: "assistant_intercept:ivr_menu" } },
    { kind: "voice.closed", payload: { reason: "skill_hangup:F_assistant" } },
    { kind: "voice.closed", payload: { reason: "hello_streak_wechat_hangup" } },
  ]) {
    assert.deepEqual(classifyHangupReason(input), expect, JSON.stringify(input));
  }
});

test("(T3-2c) 无人接听：no_answer（ledger 与 closed 同名）→ warn", () => {
  const expect = { code: "no_answer", label: "无人接听", tone: "warn" };
  assert.deepEqual(classifyHangupReason({ call_result: { hangup_reason: "no_answer" } }), expect);
  assert.deepEqual(
    classifyHangupReason([{ kind: "voice.closed", payload: { reason: "no_answer" } }]),
    expect,
  );
});

test("(T3-2d) 暴躁挂断：E_hostile 处置 / ledger supplier_rejected / skill_hangup:E_hostile → danger", () => {
  const expect = { code: "hostile", label: "暴躁挂断", tone: "danger" };
  for (const input of [
    { kind: "voice.call_disposition", payload: { disposition: "E_hostile" } },
    { call_result: { hangup_reason: "supplier_rejected" } },
    { kind: "voice.closed", payload: { reason: "skill_hangup:E_hostile" } },
  ]) {
    assert.deepEqual(classifyHangupReason(input), expect, JSON.stringify(input));
  }
});

test("(T3-2e) 线路异常：technical_error / voice_provider_error / agent_shutdown / phone_rejected / dial_rejected → danger", () => {
  const expect = { code: "line_error", label: "线路异常", tone: "danger" };
  for (const input of [
    { call_result: { hangup_reason: "technical_error" } },
    { status: "closed", reason: "voice_provider_error" },
    { status: "closed", reason: "agent_shutdown" },
    { status: "closed", reason: "phone_rejected" },
    [{ kind: "voice.dial_rejected", payload: { reason: "opening_template_missing" } }],
  ]) {
    assert.deepEqual(classifyHangupReason(input), expect, JSON.stringify(input));
  }
});

test("(T3-2f) 归因优先级：v2_call_result(行内) > call_disposition > closed > dial_rejected；溢出引用跳过", () => {
  // 行内 ledger 结果压过一切。
  const inline = [
    { seq: 1, kind: "voice.call_disposition", payload: { disposition: "F_assistant" } },
    { seq: 2, kind: "voice.v2_call_result", payload: { call_result: { hangup_reason: "supplier_rejected" } } },
  ];
  assert.deepEqual(classifyHangupReason(inline), { code: "hostile", label: "暴躁挂断", tone: "danger" });

  // v2_call_result 超限溢出（payload 只剩引用，无 call_result）→ 跳过，落到 disposition。
  const spilled = [
    { seq: 1, kind: "voice.closed", payload: { reason: "participant_disconnected" } },
    { seq: 2, kind: "voice.call_disposition", payload: { disposition: "E_hostile" } },
    { seq: 3, kind: "voice.v2_call_result", payload: { spilled: true, ref: "evt-4.json" } },
  ];
  assert.deepEqual(classifyHangupReason(spilled), { code: "hostile", label: "暴躁挂断", tone: "danger" });

  // disposition 压过 closed。
  assert.deepEqual(
    classifyHangupReason([
      { seq: 1, kind: "voice.closed", payload: { reason: "participant_disconnected" } },
      { seq: 2, kind: "voice.call_disposition", payload: { disposition: "E_hostile" } },
    ]),
    { code: "hostile", label: "暴躁挂断", tone: "danger" },
  );

  // 只有溢出 v2_call_result + closed → closed 兜底。
  assert.deepEqual(
    classifyHangupReason([
      { seq: 1, kind: "voice.v2_call_result", payload: { spilled: true, ref: "evt-1.json" } },
      { seq: 2, kind: "voice.closed", payload: { reason: "no_answer" } },
    ]),
    { code: "no_answer", label: "无人接听", tone: "warn" },
  );
});

test("(T3-2g) 兜底：认不出的原因 / 空事件流 / null → unknown 未知原因 warn", () => {
  assert.deepEqual(classifyHangupReason({ status: "closed", reason: "future_reason_xyz" }), {
    code: "unknown",
    label: "未知原因",
    tone: "warn",
  });
  assert.deepEqual(classifyHangupReason([]), { code: "unknown", label: "未知原因", tone: "warn" });
  assert.deepEqual(classifyHangupReason(null), { code: "unknown", label: "未知原因", tone: "warn" });
  assert.deepEqual(classifyHangupReason(undefined), { code: "unknown", label: "未知原因", tone: "warn" });
});

// ---- (T3-3) buildRedialDraft：一键重拨草稿 ----------------------------------
test("(T3-3) 重拨草稿：保留 agent_id/号码/供应商名，绝不携带旧 session/request 编号", () => {
  const draft = buildRedialDraft({
    agent_id: "agt-9",
    number: "13802559061",
    supplier_name: "显控科技（深圳宝安）",
    // 旧通话的标识混进 lastCall 也绝不许泄漏到草稿里：
    session_id: "old-session-id",
    sessionId: "old-session-id",
    request_id: "old-request-id",
    requestId: "old-request-id",
  });
  assert.deepEqual(draft, {
    agentId: "agt-9",
    number: "13802559061",
    supplierName: "显控科技（深圳宝安）",
  });
  for (const key of ["session_id", "sessionId", "request_id", "requestId", "consent"]) {
    assert.equal(key in draft, false, `重拨草稿绝不能携带旧标识 ${key}`);
  }

  // 页面内存态的驼峰输入同款保留；供应商名缺省补空串。
  assert.deepEqual(
    buildRedialDraft({ agentId: "agt-9", number: "13802559061" }),
    { agentId: "agt-9", number: "13802559061", supplierName: "" },
  );

  // 防御：号码缺失 → null（没有号码无从重拨）。
  assert.equal(buildRedialDraft({ agent_id: "agt-9" }), null);
  assert.equal(buildRedialDraft(null), null);
});

// ============================================================================
// W1 Fri + W2 Task 3：operator_hangup 独立归因（人工紧急挂断）
// ============================================================================
test("(Task3-1) classifyHangupReason：operator_hangup 事件与 reason 归为 人工紧急挂断（warn/danger）", () => {
  for (const input of [
    [{ type: "operator_hangup", payload: {} }],
    [{ kind: "operator_hangup", payload: {} }],
    { status: "closed", reason: "operator_hangup" },
    { call_result: { hangup_reason: "operator_hangup" } },
    [
      { seq: 1, kind: "operator_hangup", payload: { engine: "v2" } },
      { seq: 2, kind: "voice.closed", payload: { reason: "participant_disconnected" } },
      { seq: 3, kind: "voice.v2_call_result", payload: { call_result: { hangup_reason: "normal_completion" } } },
    ],
  ]) {
    const view = classifyHangupReason(input);
    assert.equal(view.code, "operator_hangup", JSON.stringify(input));
    assert.equal(view.label, "人工紧急挂断", JSON.stringify(input));
    assert.ok(view.tone === "warn" || view.tone === "danger", JSON.stringify(input));
  }
});

test("(Task3-2) POST /api/inquiry-v2/phone/hangup 在挂断前落库 operator_hangup 事件与 reason", async () => {
  const sessionId = "11111111-2222-4333-8444-555555555555";
  const before = snapshot();
  const req = new NextRequest("http://localhost/api/inquiry-v2/phone/hangup", {
    method: "POST",
    body: JSON.stringify({ session_id: sessionId }),
    headers: { cookie: `consultation_session=${TEST_AUTH_TOKEN}` },
  });
  const res = await hangupPOST(req);
  assert.equal(res.status, 200);
  const out = await res.json();
  assert.equal(out.ok, true);

  const newEvents = events.slice(before.evs);
  const opIdx = newEvents.findIndex((e) => e.name === "operator_hangup");
  const reqIdx = newEvents.findIndex((e) => e.name === "phone.hangup_requested");
  assert.ok(opIdx >= 0, "必须发出 operator_hangup 事件");
  assert.ok(reqIdx > opIdx, "operator_hangup 必须先于 phone.hangup_requested 发出");
  assert.equal(phoneCalls.length - before.calls, 1);

  const updates = queries
    .slice(before.qs)
    .filter((q) => q.sql.includes("UPDATE consult_sessions") && q.sql.includes("operator_hangup"));
  assert.equal(updates.length, 1, "必须将 consult_sessions.reason 记为 operator_hangup");
});

// ============================================================================
// P0-1：GET /api/inquiry-v2/phone/status 必须返回 messages 与 events 数组，
// 防止拨号后首次轮询 /consult-v2/phone 读取 callStatus.messages.length 抛 TypeError。
// ============================================================================
test("(P0-1a) GET /api/inquiry-v2/phone/status 空会话返回 messages:[] 与 events:[]", async () => {
  const sessionId = "22222222-3333-4444-8555-666666666666";
  const origQuery = db.query;
  db.query = async (sql, params) => {
    queries.push({ sql, params });
    if (sql.includes("FROM consult_sessions WHERE id=$1 AND mode='phone'")) {
      return {
        rows: [
          {
            id: sessionId,
            title: "测试拨号",
            status: "active",
            voice_state: "connecting",
            phone_number: "19221659824",
            phone_state: "dialing",
            reason: null,
            created_at: "2026-12-29T06:00:00Z",
            ended_at: null,
          },
        ],
        rowCount: 1,
      };
    }
    return { rows: [], rowCount: 0 };
  };
  try {
    const req = new NextRequest(
      `http://localhost/api/inquiry-v2/phone/status?session_id=${sessionId}`,
      {
        method: "GET",
        headers: { cookie: `consultation_session=${TEST_AUTH_TOKEN}` },
      },
    );
    const res = await statusGET(req);
    assert.equal(res.status, 200);
    const out = await res.json();
    assert.equal(out.ok, true);
    assert.equal(out.session_id, sessionId);
    assert.deepEqual(out.transcript, []);
    assert.ok(Array.isArray(out.messages), "必须返回 messages 数组，防止前端 .length 崩溃");
    assert.deepEqual(out.messages, []);
    assert.ok(Array.isArray(out.events), "必须返回安全的 events 数组");
    assert.deepEqual(out.events, []);
    assert.equal(out.goal_state, null);
    assert.equal(out.call_result, null);
  } finally {
    db.query = origQuery;
  }
});

test("(P0-1b) GET /api/inquiry-v2/phone/status 将 transcript 规范化为 messages 并在 events 中透传 goal_manager_updated", async () => {
  const sessionId = "33333333-4444-4555-8666-777777777777";
  const goalPayload = {
    done: 1,
    total: 2,
    goals: [
      {
        key: "workstation_a:price_monthly",
        offer_id: "workstation_a",
        label: "月租",
        status: "answered",
        value: "1200元/月",
      },
    ],
  };
  const origQuery = db.query;
  db.query = async (sql, params) => {
    queries.push({ sql, params });
    if (sql.includes("FROM consult_sessions WHERE id=$1 AND mode='phone'")) {
      return {
        rows: [
          {
            id: sessionId,
            title: "测试拨号",
            status: "active",
            voice_state: "connected",
            phone_number: "19221659824",
            phone_state: "answered",
            reason: null,
            created_at: "2026-12-29T06:00:00Z",
            ended_at: null,
          },
        ],
        rowCount: 1,
      };
    }
    if (sql.includes("FROM consult_messages WHERE session_id=$1")) {
      return {
        rows: [
          { id: "m-1", role: "assistant", text: "您好，请问工作站月租多少？", interrupted: false },
          { id: "m-2", role: "user", text: "一千二一个月。", interrupted: true },
        ],
        rowCount: 2,
      };
    }
    if (sql.includes("kind='voice.goal_manager_updated'")) {
      return { rows: [{ payload: goalPayload }], rowCount: 1 };
    }
    return { rows: [], rowCount: 0 };
  };
  try {
    const req = new NextRequest(
      `http://localhost/api/inquiry-v2/phone/status?session_id=${sessionId}`,
      {
        method: "GET",
        headers: { cookie: `consultation_session=${TEST_AUTH_TOKEN}` },
      },
    );
    const res = await statusGET(req);
    assert.equal(res.status, 200);
    const out = await res.json();
    assert.equal(out.ok, true);
    assert.equal(out.transcript.length, 2);
    assert.deepEqual(out.messages, [
      { id: "m-1", role: "assistant", text: "您好，请问工作站月租多少？", interrupted: false },
      { id: "m-2", role: "user", text: "一千二一个月。", interrupted: true },
    ]);
    assert.deepEqual(out.goal_state, goalPayload);
    assert.ok(Array.isArray(out.events), "必须返回 events 数组");
    const goalEv = out.events.find((e) => e.kind === "goal_manager_updated");
    assert.ok(goalEv, "events 必须包含 goal_manager_updated 供前端实时进度消费");
    assert.deepEqual(goalEv.payload, goalPayload);
  } finally {
    db.query = origQuery;
  }
});
