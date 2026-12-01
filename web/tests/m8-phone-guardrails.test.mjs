// M8 Route B 安全护栏回归：白名单 403 / consent 400 / 管理员 Cookie 401 接线。
// 运行：node --test web/tests/（已接入 scripts/ci-inquiry-v2.sh 第 3 步）
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

import {
  V2_PHONE_WHITELIST_DEFAULT,
  ensureV2NumberWhitelisted,
  parseV2Whitelist,
  validateV2DialConsent,
} from "../lib/inquiry-v2/phone-guardrails.ts";

const WEB_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const routeSource = (name) =>
  readFileSync(path.join(WEB_ROOT, "app/api/inquiry-v2/phone", name, "route.ts"), "utf8");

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

// ---- 401 鉴权接线（四条路由全部复用 authenticate） ------------------------
test("readiness/dial/status/hangup 四路由都先过管理员 Cookie 鉴权（401）", () => {
  for (const name of ["readiness", "dial", "status", "hangup"]) {
    const src = routeSource(name);
    assert.ok(src.includes('from "@/lib/consultation"'), `${name} 必须复用 consultation 鉴权`);
    assert.ok(src.includes("await authenticate(req)"), `${name} 必须调用 authenticate（未登录 401）`);
  }
});

test("dial 路由接线共享护栏（白名单 403 + consent 400）；readiness 上报白名单", () => {
  const dial = routeSource("dial");
  assert.ok(dial.includes("ensureV2NumberWhitelisted"), "dial 必须使用共享白名单护栏");
  assert.ok(dial.includes("validateV2DialConsent"), "dial 必须使用共享 consent 校验");
  assert.ok(dial.includes("parseV2Whitelist(process.env.INQUIRY_V2_PHONE_WHITELIST)"));
  const readiness = routeSource("readiness");
  assert.ok(readiness.includes("parseV2Whitelist"), "readiness 必须上报同一白名单口径");
});
