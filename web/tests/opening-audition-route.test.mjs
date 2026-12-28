// W1 Day 1 开场白一键试听：/api/inquiry-v2/voice/tts 支持 opening_template 渲染
// + preview_only 零 TTS 确定性路径；resolvePythonBin 遵循 INQUIRY_PYTHON
// （CI/Ubuntu 无 .venv-agent 时必须回落，不得写死 python 路径）。
import test from "node:test";
import assert from "node:assert/strict";
import { register } from "node:module";
import { pathToFileURL } from "node:url";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HELPERS = path.dirname(fileURLToPath(import.meta.url)) + "/helpers";
register("./alias-loader.mjs", pathToFileURL(HELPERS + "/"));

const { NextRequest } = await import("next/server");
const { POST } = await import("../app/api/inquiry-v2/voice/tts/route.ts");

function postTts(body) {
  return POST(
    new NextRequest("http://localhost/api/inquiry-v2/voice/tts", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    }),
  );
}

test("tts: opening_template + preview_only 必须渲染开场白（零花括号、零 TTS）", async () => {
  const res = await postTts({
    opening_template: "你好，请问是{{supplier_short}}吗？",
    variables: { supplier_short: "" },
    preview_only: true,
  });
  assert.equal(res.status, 200);
  const out = await res.json();
  assert.equal(out.ok, true);
  const rendered = String(out.rendered_text || "");
  assert.ok(rendered.length >= 4, `rendered_text 过短: ${rendered}`);
  assert.ok(!rendered.includes("{"), `rendered_text 漏花括号: ${rendered}`);
  assert.ok(!rendered.includes("}"), `rendered_text 漏花括号: ${rendered}`);
  assert.ok(!rendered.includes("请问是吗"), `残缺悬空句漏出: ${rendered}`);
  assert.equal(out.audio_base64, undefined, "preview_only 不得产生音频");
});

test("tts: 空 text 且空 opening_template 必须 400 text_required", async () => {
  const res = await postTts({ text: "  ", opening_template: "  " });
  assert.equal(res.status, 400);
  const out = await res.json();
  assert.equal(out.error, "text_required");
});

// ---- Task 4：buildOpeningAuditionRequest 纯函数（编辑器一键试听请求构造） ----

test("helpers: buildOpeningAuditionRequest 去模板首尾空白、保留空串变量、缺省语速 1.0", async () => {
  const { buildOpeningAuditionRequest } = await import(
    "../lib/inquiry-v2/agent-workbench-helpers.ts"
  );
  const req = buildOpeningAuditionRequest({
    opening_template: "  你好，请问是{{supplier_short}}吗？  ",
    variables: { supplier_short: "", contact_name: "" },
  });
  assert.ok(req, "非空模板必须返回请求对象");
  assert.equal(req.opening_template, "你好，请问是{{supplier_short}}吗？");
  assert.deepEqual(
    req.variables,
    { supplier_short: "", contact_name: "" },
    "空串变量必须原样保留（空值兜底交给后端唯一渲染入口）",
  );
  assert.equal(req.speed, 1.0, "未传 speed 必须回落 1.0");
  assert.equal(req.voice_id, undefined, "未传音色不得携带 voice_id");
  assert.ok(!("text" in req), "试听请求严禁携带 text 字段（路由 text 优先会绕过开场白渲染）");
});

test("helpers: buildOpeningAuditionRequest 仅音色非空时转发 voice_id，并夹紧 speed 到 [0.5,2.0]", async () => {
  const { buildOpeningAuditionRequest } = await import(
    "../lib/inquiry-v2/agent-workbench-helpers.ts"
  );
  const withVoice = buildOpeningAuditionRequest({
    opening_template: "你好",
    variables: {},
    tts_voice: "  female-shaonv  ",
    speed: 5,
  });
  assert.equal(withVoice.voice_id, "female-shaonv");
  assert.equal(withVoice.speed, 2.0, "speed 超上限必须夹紧到 2.0");
  const slow = buildOpeningAuditionRequest({
    opening_template: "你好",
    variables: {},
    tts_voice: "   ",
    speed: 0.1,
  });
  assert.ok(!("voice_id" in slow), "空白音色不得携带 voice_id 键");
  assert.equal(slow.speed, 0.5, "speed 低于下限必须夹紧到 0.5");
});

test("helpers: buildOpeningAuditionRequest 空白模板必须返回 null", async () => {
  const { buildOpeningAuditionRequest } = await import(
    "../lib/inquiry-v2/agent-workbench-helpers.ts"
  );
  assert.equal(buildOpeningAuditionRequest({ opening_template: "   ", variables: {} }), null);
  assert.equal(buildOpeningAuditionRequest({ opening_template: "", variables: {} }), null);
  assert.equal(buildOpeningAuditionRequest(null), null);
});

// ---- 收口优化：供应商简称输入必须同时映射 supplier_short 与 supplier_name ----

test("helpers: 供应商简称空缺 supplier_name 时自动用同值补齐（模板写 {supplier_name} 也生效）", async () => {
  const { buildOpeningAuditionRequest } = await import(
    "../lib/inquiry-v2/agent-workbench-helpers.ts"
  );
  const req = buildOpeningAuditionRequest({
    opening_template: "您好，请问是{{supplier_name}}吗？",
    variables: { supplier_short: "华南算力", supplier_name: "", contact_name: "" },
  });
  assert.ok(req, "非空模板必须返回请求");
  assert.equal(req.variables.supplier_short, "华南算力");
  assert.equal(req.variables.supplier_name, "华南算力", "supplier_name 必须自动补齐为简称同值");
});

test("helpers: 显式非空 supplier_name 不被简称覆盖", async () => {
  const { buildOpeningAuditionRequest } = await import(
    "../lib/inquiry-v2/agent-workbench-helpers.ts"
  );
  const req = buildOpeningAuditionRequest({
    opening_template: "您好",
    variables: { supplier_short: "华南", supplier_name: "大华租赁" },
  });
  assert.equal(req.variables.supplier_name, "大华租赁");
});

test("helpers: 简称为空时不补齐 supplier_name（保持空串，走空值兜底渲染）", async () => {
  const { buildOpeningAuditionRequest } = await import(
    "../lib/inquiry-v2/agent-workbench-helpers.ts"
  );
  const req = buildOpeningAuditionRequest({
    opening_template: "您好",
    variables: { supplier_short: "", supplier_name: "" },
  });
  assert.equal(req.variables.supplier_name, "");
});

// ---- Task 4：保存-刷新持久化契约（handleSave 序列化缝，整包 { agent } 信封） ----

test("helpers: serializeAgentSavePayload 必须整包携带 7 个持久化字段（保存-刷新 100% 还原）", async () => {
  const { serializeAgentSavePayload } = await import(
    "../lib/inquiry-v2/agent-workbench-helpers.ts"
  );
  const agent = {
    agent_id: "agt_test_1",
    name: "测试智能体",
    opening_template: "你好，请问是{{supplier_short}}吗？",
    system_prompt: "你是工作站租赁询价助理。",
    conversation_presets: ["noise_guard", "short_turn"],
    advanced_voice: { asr_provider: "qwen", tts_voice: "female-shaonv", tts_speed: 1.2 },
    skill_ids: ["skill_price_probe"],
    kb_ids: ["workstation_rental_dual"],
    task_spec: { objective: "询问月租与押金", qa_notes: "" },
  };
  const parsed = JSON.parse(serializeAgentSavePayload(agent));
  assert.ok(parsed.agent, "保存体必须是 { agent } 信封");
  for (const key of [
    "opening_template",
    "system_prompt",
    "conversation_presets",
    "advanced_voice",
    "skill_ids",
    "kb_ids",
    "task_spec",
  ]) {
    assert.ok(key in parsed.agent, `保存体缺少持久化字段: ${key}`);
  }
  assert.equal(parsed.agent.opening_template, agent.opening_template);
  assert.deepEqual(parsed.agent.advanced_voice, agent.advanced_voice);
  assert.deepEqual(parsed.agent.task_spec, agent.task_spec);
});

test("driver-client: resolvePythonBin 遵循 INQUIRY_PYTHON，其次 .venv-agent，再 python3", async () => {
  const { resolvePythonBin } = await import("../lib/inquiry-v2/driver-client.ts");
  const { existsSync } = await import("node:fs");
  // 真实仓库根从本测试文件位置推导（web/tests → 上两级），绝不依赖 process.cwd()：
  // CI 从仓库根跑 node --test，cwd 推导会把根指到仓库上一级。
  const realRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
  const hasVenv = existsSync(path.join(realRoot, ".venv-agent/bin/python"));
  const syntheticRoot = path.join(realRoot, "no-such-dir-for-resolver-test");
  const saved = process.env.INQUIRY_PYTHON;
  try {
    // INQUIRY_PYTHON 哨兵值必须赢过 venv 与 python3 兜底两种分支。
    process.env.INQUIRY_PYTHON = "/opt/ci/python3.12";
    assert.equal(resolvePythonBin(realRoot), "/opt/ci/python3.12");
    assert.equal(resolvePythonBin(syntheticRoot), "/opt/ci/python3.12");
    delete process.env.INQUIRY_PYTHON;
    if (hasVenv) {
      assert.equal(resolvePythonBin(realRoot), path.join(realRoot, ".venv-agent/bin/python"));
    } else {
      // CI/Ubuntu 无 .venv-agent：真实根也必须干净回落 python3。
      assert.equal(resolvePythonBin(realRoot), "python3");
    }
    // 不存在的根在任何机器上都必须确定性回落 python3。
    assert.equal(resolvePythonBin(syntheticRoot), "python3");
  } finally {
    if (saved === undefined) delete process.env.INQUIRY_PYTHON;
    else process.env.INQUIRY_PYTHON = saved;
  }
});
