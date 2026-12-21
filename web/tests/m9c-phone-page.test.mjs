// M9-C（重构版）：确认模板驱动三步外呼控制台复用既有接口与关键锚点。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const WEB_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const pageSource = readFileSync(path.join(WEB_ROOT, "app/consult-v2/phone/page.tsx"), "utf8");
const workbenchSource = readFileSync(path.join(WEB_ROOT, "app/consult-v2/page.tsx"), "utf8");

test("专页复用模板驱动后端接口与既有拨号/归档路由", () => {
  assert.ok(pageSource.includes("/api/inquiry-v2/profiles"), "必须读取后端 profiles 单一数据源");
  assert.ok(pageSource.includes("/api/inquiry-v2/intake"), "支持粘贴新话术解析");
  assert.ok(pageSource.includes("/api/inquiry-v2/prompt-preview"), "复用后端 prompt 预览");
  assert.ok(pageSource.includes("/api/inquiry-v2/phone/dial"), "复用现有 dial API");
  assert.ok(pageSource.includes("/api/inquiry-v2/phone/status"), "复用现有 status API");
  assert.ok(pageSource.includes("/consult-v2/calls"), "衔接通话记录与汇总页");
  assert.ok(!pageSource.includes("WORKSTATION_DUAL_SCENARIO"), "不得再硬编码工作站双档默认场景");
  assert.ok(!pageSource.includes("租期计划"), "不得再硬编码租赁底牌文案");
});

test("专页关键 UI 锚点与登录引导齐全", () => {
  for (const anchor of [
    "phone-page-dial",
    "phone-page-buyer-facts",
    "phone-page-transcript",
    "phone-page-goals",
    "phone-page-unauth",
    "phone-page-session-id",
    "dial-target-card",
    "quick-screen-toggle",
  ]) {
    assert.ok(pageSource.includes(`data-testid="${anchor}"`), `缺少锚点 ${anchor}`);
  }
  assert.ok(pageSource.includes("/consult-v2/login?next=/consult-v2/phone"), "401 必须引导新工作台登录页");
});

test("工作台顶栏存在「📞 真机测试专页」直达链接", () => {
  assert.ok(workbenchSource.includes('href="/consult-v2/phone"'), "缺少专页直达链接");
  assert.ok(workbenchSource.includes("📞 真机测试专页"), "缺少链接文案");
});
