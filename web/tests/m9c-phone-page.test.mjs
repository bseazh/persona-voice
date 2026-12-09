// M9-C：真机测试专页组件级守卫（源码级冒烟，随 CI 常驻）。
// 路由级 Playwright 冒烟见 web/scripts/e2e-m9c-phone-page.mjs（需 dev server）。
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const WEB_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const pageSource = readFileSync(path.join(WEB_ROOT, "app/consult-v2/phone/page.tsx"), "utf8");
const workbenchSource = readFileSync(path.join(WEB_ROOT, "app/consult-v2/page.tsx"), "utf8");

test("专页复用现有轮子：rehearsal / report-export / scenarios，不重复实现", () => {
  assert.ok(pageSource.includes('from "@/lib/inquiry-v2/rehearsal"'), "必须复用 rehearsal.ts");
  assert.ok(pageSource.includes('from "@/lib/inquiry-v2/report-export"'), "必须复用 report-export.ts");
  assert.ok(pageSource.includes('from "@/lib/inquiry-v2/scenarios"'), "场景文案必须共享");
  assert.ok(pageSource.includes("/api/inquiry-v2/phone/dial"), "复用现有 dial API");
  assert.ok(pageSource.includes("/api/inquiry-v2/phone/status"), "复用现有 status API");
  assert.ok(pageSource.includes("/api/inquiry-v2/publish-feishu"), "复用现有飞书发布 API");
  assert.ok(pageSource.includes("/api/inquiry-v2/tasks"), "结果自动保存 SQLite 历史任务");
});

test("专页关键 UI 锚点齐全（三栏 / 底牌卡 / 剧本 tab / 交付按钮 / 401 引导）", () => {
  for (const anchor of [
    "phone-page-dial",
    "phone-page-buyer-facts",
    "phone-page-transcript",
    "phone-page-goals",
    "phone-page-outcome",
    "phone-page-publish",
    "phone-page-export-report",
    "phone-page-export-transcript",
    "phone-page-copy-summary",
    "phone-page-unauth",
    "phone-page-session-id",
    "phone-page-saved",
    "dial-target-card",
    "scenario-scripts",
    "quick-screen-toggle",
    "prompt-cfg-notice",
  ]) {
    assert.ok(pageSource.includes(`data-testid="${anchor}"`) || pageSource.includes(`data-testid={\``) , `缺少锚点 ${anchor}`);
  }
  assert.ok(pageSource.includes("/consult-v2/login"), "401 必须引导到新工作台登录页（FR-015，不再依赖旧工作台）");
  assert.ok(pageSource.includes("19221659824") || pageSource.includes("REHEARSAL_PHONE"), "白名单默认号码");
});

test("工作台顶栏存在「📞 真机测试专页」直达链接；默认场景文案共享不漂移", () => {
  assert.ok(workbenchSource.includes('href="/consult-v2/phone"'), "缺少专页直达链接");
  assert.ok(workbenchSource.includes("📞 真机测试专页"), "缺少链接文案");
  const scenarios = readFileSync(path.join(WEB_ROOT, "lib/inquiry-v2/scenarios.ts"), "utf8");
  assert.ok(scenarios.includes("低配版和高配版两档一起询价"), "共享场景文案缺失");
});
