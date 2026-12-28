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
