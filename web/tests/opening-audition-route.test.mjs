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
