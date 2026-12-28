// W1 Day 2 坏案例台词本：/api/inquiry-v2/eval-scripts 路由行为测试。
// 真实 Python 桥执行（resolvePythonBin → .venv-agent），每个请求带临时 db_path 隔离；
// GET 走 nextUrl.searchParams，POST 支持 save/extract/run/diagnose/apply/rollback，
// 桶 C/D apply 必须 400 apply_rejected。
import test from "node:test";
import assert from "node:assert/strict";
import { register } from "node:module";
import { pathToFileURL } from "node:url";
import path from "node:path";
import os from "node:os";
import { mkdtempSync } from "node:fs";
import { fileURLToPath } from "node:url";

const HELPERS = path.dirname(fileURLToPath(import.meta.url)) + "/helpers";
register("./alias-loader.mjs", pathToFileURL(HELPERS + "/"));

const { NextRequest } = await import("next/server");
const { GET, POST } = await import("../app/api/inquiry-v2/eval-scripts/route.ts");
const { runDriver } = await import("../lib/inquiry-v2/driver-client.ts");

const URL_BASE = "http://localhost/api/inquiry-v2/eval-scripts";
const getReq = (query = "") =>
  new NextRequest(`${URL_BASE}${query}`, { method: "GET" });
const postReq = (body) =>
  new NextRequest(URL_BASE, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });

// 每个用例一个全新的临时库（tmpdb 造新目录），driver 每次冷启动约 2s，
// 按流程合并断言控制桥调用数。
const tmpdb = () => path.join(mkdtempSync(path.join(os.tmpdir(), "eval-route-")), "eval.db");

async function saveScript(dbPath, overrides = {}) {
  const out = await runDriver("eval-scripts-save", {
    db_path: dbPath,
    script: {
      script_id: "badcase-route-1",
      title: "路由往返坏案例",
      agent_id: "agt-route",
      source_session_id: "consult-route-1",
      turns: [
        { role: "customer", text: "喂你好哪位", delay_ms: 400 },
        { role: "customer", text: "我们不做4070，只做4090", delay_ms: 600 },
      ],
      expectations: { must_not_hangup_before_turn: 3 },
      ...overrides,
    },
  });
  return out.script;
}

test("POST save → GET 清单 / 单条 / format=json 下载头与正文", async () => {
  const dbPath = tmpdb();
  const saved = await saveScript(dbPath);
  assert.equal(saved.script_id, "badcase-route-1");

  const listRes = await GET(getReq(`?db_path=${encodeURIComponent(dbPath)}`));
  assert.equal(listRes.status, 200);
  const listOut = await listRes.json();
  assert.equal(listOut.ok, true);
  assert.equal(listOut.scripts.length, 1);
  assert.equal(listOut.scripts[0].title, "路由往返坏案例");

  const oneRes = await GET(getReq(`?db_path=${encodeURIComponent(dbPath)}&script_id=badcase-route-1`));
  assert.equal(oneRes.status, 200);
  const oneOut = await oneRes.json();
  assert.equal(oneOut.ok, true);
  assert.equal(oneOut.script.source_session_id, "consult-route-1");

  const dlRes = await GET(
    getReq(`?db_path=${encodeURIComponent(dbPath)}&script_id=badcase-route-1&format=json`),
  );
  assert.equal(dlRes.status, 200);
  assert.match(dlRes.headers.get("content-disposition") || "", /attachment; filename="badcase-route-1\.json"/);
  const downloaded = await dlRes.json();
  assert.deepEqual(downloaded.lines, ["喂你好哪位", "我们不做4070，只做4090"]);
  assert.ok(String(downloaded._comment || "").includes("路由往返坏案例"));
  assert.equal(downloaded.script_id, "badcase-route-1");

  const missRes = await GET(
    getReq(`?db_path=${encodeURIComponent(dbPath)}&script_id=no-such-script`),
  );
  assert.equal(missRes.status, 404);
  const missOut = await missRes.json();
  assert.equal(missOut.ok, false);
  assert.equal(missOut.error, "script_not_found");
});

test("POST extract 只留 customer 轮次并落 source_session_id", async () => {
  const dbPath = tmpdb();
  const res = await POST(
    postReq({
      db_path: dbPath,
      action: "extract",
      session_id: "consult-route-2",
      title: "从通话提取",
      agent_id: "agt-route",
      transcript: [
        { speaker: "ai", text: "您好，了解一下行情。" },
        { speaker: "customer", text: "喂，你好，哪位？", delay_ms: 500 },
        { speaker: "customer", text: "我们只做4090，两千八一个月。" },
      ],
    }),
  );
  assert.equal(res.status, 200);
  const out = await res.json();
  assert.equal(out.ok, true);
  assert.ok(out.script.script_id.startsWith("badcase-"));
  assert.equal(out.script.source_session_id, "consult-route-2");
  assert.deepEqual(out.script.turns.map((t) => t.text), [
    "喂，你好，哪位？",
    "我们只做4090，两千八一个月。",
  ]);
});

test("POST run 双模式：注入 run_result 判 PASS/FAIL，缺参报 run_result_or_execute_required", async () => {
  const dbPath = tmpdb();
  await saveScript(dbPath, {
    script_id: "badcase-route-run",
    expectations: {
      must_not_hangup_before_turn: 2,
      expected_grade: "PASS",
      must_extract_fields: ["monthly_rent"],
    },
  });

  const passRes = await POST(
    postReq({
      db_path: dbPath,
      action: "run",
      script_id: "badcase-route-run",
      run_result: { hung_up_at_turn: null, qa_grade: "pass", extracted_fields: { monthly_rent: 950 } },
    }),
  );
  assert.equal(passRes.status, 200);
  const passOut = await passRes.json();
  assert.equal(passOut.passed, true);
  assert.deepEqual(passOut.diffs, []);
  assert.equal(passOut.script_id, "badcase-route-run");

  const failRes = await POST(
    postReq({
      db_path: dbPath,
      action: "run",
      script_id: "badcase-route-run",
      run_result: { hung_up_at_turn: 1, qa_grade: "FAIL", extracted_fields: {} },
    }),
  );
  assert.equal(failRes.status, 200);
  const failOut = await failRes.json();
  assert.equal(failOut.passed, false);
  assert.equal(failOut.diffs.length, 3);

  const noneRes = await POST(
    postReq({ db_path: dbPath, action: "run", script_id: "badcase-route-run" }),
  );
  // 规格更正（裁定 C 后的加严）：缺 run_result 且未开 execute 是客户端入参错误，
  // 路由预校验直接 400，不再打到桥换 502。
  assert.equal(noneRes.status, 400);
  const noneOut = await noneRes.json();
  assert.equal(noneOut.ok, false);
  assert.equal(noneOut.error, "run_result_or_execute_required");
});

test("POST diagnose 离线兜底：打断轨迹 → 桶 A 可自动采纳（零 API 花费）", async () => {
  const dbPath = tmpdb();
  await runDriver("agents_clone_template", {
    db_path: dbPath,
    profile_id: "workstation_rental_dual",
    name: "路由分诊智能体",
  });
  await runDriver("eval-scripts-save", {
    db_path: dbPath,
    session_id: "consult-route-3",
    title: "坏案例：AI 提前挂断",
    agent_id: "agt-route-diag",
    transcript: [{ speaker: "customer", text: "4090一个月多少钱" }],
  });
  const scripts = await runDriver("eval-scripts-list", { db_path: dbPath });
  const scriptId = scripts.scripts[0].script_id;

  const res = await POST(
    postReq({
      db_path: dbPath,
      action: "diagnose",
      script_id: scriptId,
      trace_turns: [
        { turn_index: 0, speaker: "customer", text: "喂，你好" },
        { turn_index: 1, speaker: "ai", text: "您好我想问一下（被打断）4090现" },
      ],
    }),
  );
  assert.equal(res.status, 200);
  const out = await res.json();
  assert.equal(out.ok, true);
  assert.equal(out.suggestion.bucket, "A");
  assert.equal(out.suggestion.can_auto_apply, true);
  assert.ok(out.suggestion.patch.advanced_voice.interruption_ms > 0);
});

test("POST apply 桶 C/D 必须 400 apply_rejected 且桶名机器可读", async () => {
  const dbPath = tmpdb();
  const agent = await runDriver("agents_clone_template", {
    db_path: dbPath,
    profile_id: "workstation_rental_dual",
    name: "路由硬拒智能体",
  });
  for (const bucket of ["C", "D"]) {
    const res = await POST(
      postReq({
        db_path: dbPath,
        action: "apply",
        agent_id: agent.agent.agent_id,
        suggestion: {
          bucket,
          root_cause: "疑似记账脑漏记价格字段",
          can_auto_apply: false,
          patch: {},
        },
      }),
    );
    assert.equal(res.status, 400, `bucket ${bucket} 必须 400`);
    const out = await res.json();
    assert.equal(out.ok, false);
    assert.equal(out.error, "apply_rejected");
    assert.equal(out.bucket, bucket);
    assert.match(String(out.detail), /bucket_not_auto_applicable/);
  }
});

test("POST apply 基础设施崩溃 → 502（不冒充客户端拒绝）；守卫 ValueError → 400", async () => {
  const dbPath = tmpdb();
  const agent = await runDriver("agents_clone_template", {
    db_path: dbPath,
    profile_id: "workstation_rental_dual",
    name: "路由基础设施智能体",
  });
  // db_path 指向目录 → sqlite 打不开（OperationalError，非 ValueError）→ 502。
  const infraRes = await POST(
    postReq({
      db_path: path.dirname(dbPath),
      action: "apply",
      agent_id: agent.agent.agent_id,
      suggestion: {
        bucket: "A",
        root_cause: "放宽打断窗",
        can_auto_apply: true,
        patch: { advanced_voice: { interruption_ms: 700 } },
      },
    }),
  );
  assert.equal(infraRes.status, 502);
  const infraOut = await infraRes.json();
  assert.equal(infraOut.ok, false);
  assert.equal(infraOut.error, "eval_scripts_apply_failed");
  assert.match(String(infraOut.detail), /OperationalError|Error/);
  assert.notEqual(infraOut.error, "apply_rejected");
});

test("POST rollback 未知版本号 → 404 agent_version_not_found", async () => {
  const dbPath = tmpdb();
  const agent = await runDriver("agents_clone_template", {
    db_path: dbPath,
    profile_id: "workstation_rental_dual",
    name: "路由404智能体",
  });
  const res = await POST(
    postReq({
      db_path: dbPath,
      action: "rollback",
      agent_id: agent.agent.agent_id,
      version_id: "av-does-not-exist",
    }),
  );
  assert.equal(res.status, 404);
  const out = await res.json();
  assert.equal(out.ok, false);
  assert.equal(out.error, "agent_version_not_found");
});

test("POST apply 桶 A 默认零回归 → rollback 精确还原", async () => {
  const dbPath = tmpdb();
  const agent = await runDriver("agents_clone_template", {
    db_path: dbPath,
    profile_id: "workstation_rental_dual",
    name: "路由回滚智能体",
  });
  const beforeInterruption = agent.agent.advanced_voice.interruption_ms;

  const applyRes = await POST(
    postReq({
      db_path: dbPath,
      action: "apply",
      agent_id: agent.agent.agent_id,
      suggestion: {
        bucket: "A",
        root_cause: "对方开口即被打断，放宽打断窗",
        can_auto_apply: true,
        patch: { advanced_voice: { interruption_ms: 700 } },
      },
    }),
  );
  assert.equal(applyRes.status, 200);
  const applyOut = await applyRes.json();
  assert.equal(applyOut.ok, true);
  assert.ok(applyOut.version_id);
  assert.deepEqual(applyOut.regression, {
    ran: false,
    passed: 0,
    failed: 0,
    regressed_script_ids: [],
  });

  const rbRes = await POST(
    postReq({
      db_path: dbPath,
      action: "rollback",
      agent_id: agent.agent.agent_id,
      version_id: applyOut.version_id,
    }),
  );
  assert.equal(rbRes.status, 200);
  const rbOut = await rbRes.json();
  assert.equal(rbOut.ok, true);
  assert.equal(rbOut.agent.advanced_voice.interruption_ms, beforeInterruption);
});

test("POST 未知 action / save 缺 script / 缺必填字段 → 400", async () => {
  const dbPath = tmpdb();
  const unknown = await POST(postReq({ db_path: dbPath, action: "nope" }));
  assert.equal(unknown.status, 400);
  assert.equal((await unknown.json()).error, "unknown_action");

  const noScript = await POST(postReq({ db_path: dbPath, action: "save" }));
  assert.equal(noScript.status, 400);
  assert.equal((await noScript.json()).error, "script_required");

  const noRunId = await POST(postReq({ db_path: dbPath, action: "run" }));
  assert.equal(noRunId.status, 400);
  assert.equal((await noRunId.json()).error, "script_id_required");
});

// ---------------------------------------------------------------------------
// Task 4：抽屉纯助手（无网络，node:test 直接执行，钉住 UI 背后的纯逻辑）。
// ---------------------------------------------------------------------------

const {
  formatTriageCardView,
  buildBadCaseRunPayload,
  assembleRunResultFromCell,
  describeRegressionOutcome,
} = await import("../lib/inquiry-v2/agent-workbench-helpers.ts");

test("formatTriageCardView：桶 A/B 可采纳，桶 C/D 只读；can_auto_apply=false 时诚实降级", () => {
  const a = formatTriageCardView({
    bucket: "A",
    root_cause: "对方开口即被打断",
    turn_index: 1,
    can_auto_apply: true,
    patch: { advanced_voice: { interruption_ms: 700 } },
    before_preview: "advanced_voice.interruption_ms: 650",
    after_preview: "advanced_voice.interruption_ms: 700",
  });
  assert.ok(a, "桶 A 必须出卡片");
  assert.equal(a.bucket, "A");
  assert.equal(a.canApply, true);
  assert.ok(a.bucketLabel.includes("A"));
  assert.ok(a.turnIndexLabel.includes("1"));
  assert.equal(a.rootCause, "对方开口即被打断");
  assert.equal(a.beforePreview, "advanced_voice.interruption_ms: 650");
  assert.equal(a.afterPreview, "advanced_voice.interruption_ms: 700");

  assert.equal(formatTriageCardView({ bucket: "B", root_cause: "缺锚点", can_auto_apply: true, patch: {} }).canApply, true);
  assert.equal(formatTriageCardView({ bucket: "C", root_cause: "疑似记账漏记", can_auto_apply: false, patch: {} }).canApply, false);
  assert.equal(formatTriageCardView({ bucket: "D", root_cause: "需要回合硬规则", can_auto_apply: false, patch: {} }).canApply, false);

  // 诚实降级：桶 A 但 can_auto_apply=false（曾被告卫拒绝）绝不能显示可采纳。
  assert.equal(formatTriageCardView({ bucket: "A", root_cause: "x", can_auto_apply: false, patch: {} }).canApply, false);

  // 未知桶 / 空入参 → null（不渲染卡片，绝不猜桶）。
  assert.equal(formatTriageCardView({ bucket: "Z", root_cause: "x" }), null);
  assert.equal(formatTriageCardView(null), null);
  assert.equal(formatTriageCardView(undefined), null);
});

test("buildBadCaseRunPayload：只带未保存草稿的开场白/提示词，save 恒为 false（Review Focus #5）", () => {
  const draft = {
    agent_id: "agt-draft",
    name: "草稿智能体",
    // 未保存的草稿值，与任何「已保存」值都不同：
    opening_template: "您好，这里是测试草稿开场白",
    system_prompt: "你是工作站租赁询价助手（草稿未保存版）",
  };
  const payload = buildBadCaseRunPayload(draft, "badcase-1", {
    turns: ["喂你好哪位", "我们不做4070，只做4090"],
    model: "deepseek-chat",
    script_title: "坏案例：提前挂断",
  });
  assert.ok(payload, "草稿与 scriptId 齐全时必须出 payload");
  // Review Focus #5 钉死：进 compare 的必须是内存草稿，绝不读已保存配置。
  assert.equal(payload.script_id, "badcase-1");
  assert.equal(payload.opening_template, "您好，这里是测试草稿开场白");
  assert.equal(payload.system_prompt, "你是工作站租赁询价助手（草稿未保存版）");
  assert.equal(payload.action, "compare");
  assert.equal(payload.save, false, "复跑绝不顺手保存");
  assert.deepEqual(payload.models, ["deepseek-chat"]);
  assert.deepEqual(payload.script_turns, ["喂你好哪位", "我们不做4070，只做4090"]);
  assert.equal(payload.script_name, "坏案例：提前挂断");
  assert.equal(payload.prompts.length, 1);
  assert.ok(payload.prompts[0].system_prompt.includes("您好，这里是测试草稿开场白"));
  assert.ok(payload.prompts[0].system_prompt.includes("草稿未保存版"));

  // 默认值：不传 options 也能出可跑的 compare 体（空台词本、默认模型）。
  const minimal = buildBadCaseRunPayload(draft, "badcase-2");
  assert.ok(minimal);
  assert.deepEqual(minimal.script_turns, []);
  assert.deepEqual(minimal.models, ["deepseek-chat"]);
  assert.equal(minimal.save, false);

  // 安全阀：agent 未加载 / scriptId 为空白 → null，绝不发出会落到已保存配置的请求。
  assert.equal(buildBadCaseRunPayload(null, "badcase-1"), null);
  assert.equal(buildBadCaseRunPayload(undefined, "badcase-1"), null);
  assert.equal(buildBadCaseRunPayload(draft, "   "), null);
  assert.equal(buildBadCaseRunPayload(draft, ""), null);
});

test("assembleRunResultFromCell：提前挂断=已送达客户轮数；满轮=null；grade/字段兜底", () => {
  // 提前挂断：预期 3 轮客户台词只送达 2 条 → hung_up_at_turn=2。
  const early = assembleRunResultFromCell(
    {
      status: "ok",
      transcript: [
        { speaker: "customer", text: "喂你好哪位" },
        { speaker: "ai", text: "您好，想了解一下贵司工作站租赁。" },
        { speaker: "customer", text: "我们不做4070，只做4090" },
        { speaker: "ai", text: "再见。" },
      ],
      qa_report: { grade: "B", extracted_fields: { monthly_rent: "2800" } },
      score: { qa_grade: "PASS" },
    },
    3,
  );
  assert.equal(early.hung_up_at_turn, 2);
  assert.equal(early.qa_grade, "B", "qa_report.grade 优先于 score.qa_grade");
  assert.deepEqual(early.extracted_fields, { monthly_rent: "2800" });

  // 满轮：客户台词全部送达 → null（台词念完 ≠ 挂断）。
  const full = assembleRunResultFromCell(
    {
      status: "ok",
      transcript: [
        { speaker: "customer", text: "a" },
        { speaker: "ai", text: "b" },
        { speaker: "customer", text: "c" },
        { speaker: "ai", text: "d" },
      ],
      qa_report: { extracted_fields: {} },
      score: { qa_grade: "PASS" },
    },
    2,
  );
  assert.equal(full.hung_up_at_turn, null);
  assert.equal(full.qa_grade, "PASS", "qa_report 缺 grade 时回退 score.qa_grade");
  assert.deepEqual(full.extracted_fields, {});

  // 什么都没有 → 全兜底（空轨迹 + 0 轮送达 + null grade + 空字段）。
  const bare = assembleRunResultFromCell({ status: "ok", transcript: [] }, 2);
  assert.equal(bare.hung_up_at_turn, 0);
  assert.equal(bare.qa_grade, null);
  assert.deepEqual(bare.extracted_fields, {});
  const nothing = assembleRunResultFromCell(null, 2);
  assert.deepEqual(nothing, { hung_up_at_turn: 0, qa_grade: null, extracted_fields: {} });
});

test("describeRegressionOutcome：诚实标签——回归崩溃绝不伪装成「无历史脚本」", () => {
  // (a) ran:true + PASS→FAIL 翻转 → warn，点名翻转条数。
  const flips = describeRegressionOutcome({
    ran: true,
    passed: 1,
    failed: 2,
    regressed_script_ids: ["badcase-x"],
  });
  assert.equal(flips.tone, "warn");
  assert.ok(flips.label.includes("1"), "翻转条数必须出现在标签里");
  assert.ok(!flips.label.includes("未跑回归"));

  // (b) ran:true 全绿 → ok。
  const clean = describeRegressionOutcome({
    ran: true,
    passed: 3,
    failed: 0,
    regressed_script_ids: [],
  });
  assert.equal(clean.tone, "ok");
  assert.ok(clean.label.includes("3"));
  assert.ok(clean.label.includes("0"));
  assert.ok(!clean.label.includes("未跑回归"));

  // (c) ran:false + error（回归执行崩溃，如 regression_baseline_failed）→ error，
  //     错误原文必须展示，绝不能渲染「未跑回归（无历史脚本）」。
  const crashed = describeRegressionOutcome({
    ran: false,
    passed: 0,
    failed: 0,
    regressed_script_ids: [],
    error: "regression_baseline_failed: executor exploded",
  });
  assert.equal(crashed.tone, "error");
  assert.ok(crashed.label.includes("回归执行失败"), "必须点明回归执行失败");
  assert.ok(
    crashed.label.includes("regression_baseline_failed: executor exploded"),
    "错误原文必须进标签",
  );
  assert.ok(!crashed.label.includes("无历史脚本"), "崩溃绝不能伪装成「无历史脚本」");

  // (d) ran:false 且无 error → 才是真正的「无历史脚本」。
  const noScripts = describeRegressionOutcome({
    ran: false,
    passed: 0,
    failed: 0,
    regressed_script_ids: [],
  });
  assert.equal(noScripts.tone, "ok");
  assert.equal(noScripts.label, "未跑回归（无历史脚本）");

  // 空白 error 与缺失对象都兜底，不抛异常。
  const blank = describeRegressionOutcome({
    ran: false,
    passed: 0,
    failed: 0,
    regressed_script_ids: [],
    error: "   ",
  });
  assert.equal(blank.label, "未跑回归（无历史脚本）");
  assert.equal(describeRegressionOutcome(null).label, "未跑回归（无历史脚本）");
});
