// M8 Route B 安全护栏回归：白名单 403 / consent 400 / 管理员 Cookie 401。
// 阶段 6.7：读源码断言文字的写法改为行为测试——通过别名钩子真实调用四条
// 路由处理器，断言未登录 401、白名单 403、consent 400、readiness 白名单口径。
// 运行：node --test web/tests/（已接入 scripts/ci-inquiry-v2.sh 第 3 步）
import test from "node:test";
import assert from "node:assert/strict";
import { register } from "node:module";
import { pathToFileURL } from "node:url";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  V2_PHONE_WHITELIST_DEFAULT,
  ensureV2NumberWhitelisted,
  parseV2Whitelist,
  validateV2DialConsent,
} from "../lib/inquiry-v2/phone-guardrails.ts";

// 注册 "@/..." 别名钩子后再动态导入路由处理器（register 必须先于 import 执行）。
const HELPERS = path.dirname(fileURLToPath(import.meta.url)) + "/helpers";
register("./alias-loader.mjs", pathToFileURL(HELPERS + "/"));

const { NextRequest } = await import("next/server");
const { TEST_AUTH_TOKEN, events } = await import("./helpers/consultation-stub.mjs");
const { phoneCalls } = await import("./helpers/phone-stub.mjs");
const { GET: readinessGET } = await import("../app/api/inquiry-v2/phone/readiness/route.ts");
const { POST: dialPOST } = await import("../app/api/inquiry-v2/phone/dial/route.ts");
const { GET: statusGET } = await import("../app/api/inquiry-v2/phone/status/route.ts");
const { POST: hangupPOST } = await import("../app/api/inquiry-v2/phone/hangup/route.ts");

const BASE = "http://localhost/api/inquiry-v2/phone";
const authedReq = (url, init = {}) =>
  new NextRequest(url, {
    ...init,
    headers: { ...(init.headers || {}), cookie: `consultation_session=${TEST_AUTH_TOKEN}` },
  });

// ---- 白名单解析 -----------------------------------------------------------
test("parseV2Whitelist 默认仅放行 19221659824", () => {
  assert.deepEqual(parseV2Whitelist(undefined), ["19221659824"]);
  assert.deepEqual(parseV2Whitelist(null), ["19221659824"]);
  assert.deepEqual(parseV2Whitelist(""), ["19221659824"]);
  assert.deepEqual(parseV2Whitelist("   "), ["19221659824"]);
  assert.equal(V2_PHONE_WHITELIST_DEFAULT, "19221659824");
});

test("parseV2Whitelist 支持逗号分隔多号码并去除空白", () => {
  assert.deepEqual(parseV2Whitelist("19221659824, 13800138000 ,,0755-25518069"), [
    "19221659824",
    "13800138000",
    "0755-25518069",
  ]);
});

// ---- 白名单校验（403） -----------------------------------------------------
test("非白名单号码必须拒绝且映射 403", () => {
  const whitelist = parseV2Whitelist(undefined);
  for (const number of ["10086", "13660199577", "19221659825", ""]) {
    const check = ensureV2NumberWhitelisted(number, whitelist);
    assert.equal(check.ok, false, `${number} 不应放行`);
    assert.equal(check.status, 403);
    assert.ok(check.error.includes("白名单"));
  }
});

test("白名单内号码放行；环境变量扩表后新号码放行", () => {
  assert.deepEqual(ensureV2NumberWhitelisted("19221659824", ["19221659824"]), { ok: true });
  const extended = parseV2Whitelist("19221659824,13800138000");
  assert.deepEqual(ensureV2NumberWhitelisted("13800138000", extended), { ok: true });
});

// ---- consent 校验（400） ---------------------------------------------------
test("consent !== true 必须拒绝且映射 400", () => {
  for (const consent of [false, undefined, null, "true", 1]) {
    const check = validateV2DialConsent(consent);
    assert.equal(check.ok, false, `consent=${String(consent)} 不应放行`);
    assert.equal(check.status, 400);
    assert.ok(check.error.includes("勾选"));
  }
  assert.deepEqual(validateV2DialConsent(true), { ok: true });
});

// ---- 401 鉴权（真实调用四条路由，未登录必须 401） --------------------------
test("readiness/dial/status/hangup 未登录请求一律 401（真实路由行为）", async () => {
  const calls = [
    { name: "readiness", run: () => readinessGET(new NextRequest(`${BASE}/readiness`)) },
    {
      name: "dial",
      run: () =>
        dialPOST(
          new NextRequest(`${BASE}/dial`, {
            method: "POST",
            body: JSON.stringify({ number: "19221659824", consent: true, call_task: {} }),
          }),
        ),
    },
    { name: "status", run: () => statusGET(new NextRequest(`${BASE}/status?session_id=x`)) },
    {
      name: "hangup",
      run: () =>
        hangupPOST(
          new NextRequest(`${BASE}/hangup`, { method: "POST", body: JSON.stringify({}) }),
        ),
    },
  ];
  for (const { name, run } of calls) {
    const res = await run();
    assert.equal(res.status, 401, `${name} 未登录必须 401`);
    const body = await res.json();
    assert.equal(body.ok, false);
    assert.ok(body.error.includes("登录"), `${name} 401 文案应提示登录`);
  }
});

// ---- dial 路由护栏接线（真实路由行为） -------------------------------------
test("dial 未登录 401 之后：非白名单 403、缺 consent 400（真实路由行为）", async () => {
  const wrongNumber = await dialPOST(
    authedReq(`${BASE}/dial`, {
      method: "POST",
      body: JSON.stringify({ number: "10086", consent: true, call_task: { supplier: { name: "测试" } } }),
    }),
  );
  assert.equal(wrongNumber.status, 403);
  assert.ok((await wrongNumber.json()).error.includes("白名单"));

  const noConsent = await dialPOST(
    authedReq(`${BASE}/dial`, {
      method: "POST",
      body: JSON.stringify({ number: "19221659824", call_task: { supplier: { name: "测试" } } }),
    }),
  );
  assert.equal(noConsent.status, 400);
  assert.ok((await noConsent.json()).error.includes("勾选"));
});

test("dial 白名单 + consent + call_task 走通拨号主流程（201，网关被调用）", async () => {
  const res = await dialPOST(
    authedReq(`${BASE}/dial`, {
      method: "POST",
      body: JSON.stringify({
        number: "19221659824",
        consent: true,
        call_task: { supplier: { name: "优易电脑租赁（深圳）有限公司" }, prompt_config: { opening_template: "喂你好，请问你们这边工作站出租吗？" } },
      }),
    }),
  );
  assert.equal(res.status, 201);
  const body = await res.json();
  assert.equal(body.ok, true);
  assert.equal(body.number, "19221659824");
  assert.ok(body.session_id, "必须返回会话编号");
  assert.deepEqual(phoneCalls.at(-1), { path: "dial", body: { number: "19221659824", request_id: body.session_id } });
  const requested = events.filter((e) => e.name === "phone.requested");
  assert.equal(requested.length, 1, "必须落一条 phone.requested 事件");
  assert.equal(requested[0].payload.voice_route, "pipeline-minimax");
});

// ---- readiness 上报同一白名单口径（真实路由行为） ---------------------------
test("readiness 登录后上报同一白名单口径（真实路由行为）", async () => {
  const res = await readinessGET(authedReq(`${BASE}/readiness`));
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.ok, true);
  assert.deepEqual(body.whitelist, parseV2Whitelist(process.env.INQUIRY_V2_PHONE_WHITELIST));
  assert.deepEqual(body.whitelist, ["19221659824"]);
});
