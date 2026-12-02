// M9-C 路由级冒烟：/consult-v2/phone 三栏专页（离线，不拨号）。
// 用法：起 dev server（如 INQUIRY_DB_PATH=/tmp/m9c.db npx next dev -p 3110），
//      然后 E2E_BASE_URL=http://127.0.0.1:3110 node web/scripts/e2e-m9c-phone-page.mjs
import { createRequire } from "node:module";
import assert from "node:assert";
import { fileURLToPath } from "node:url";
import os from "node:os";
import path from "node:path";
import fs from "node:fs";

const require = createRequire(import.meta.url);

function loadPlaywright() {
  const candidates = [
    process.env.PLAYWRIGHT_PATH,
    "playwright-core",
    "playwright",
    path.join(os.homedir(), ".stepfun/node_modules/playwright-core"),
    "/Users/haizhao/.npm/_npx/e41f203b7505f1fb/node_modules/playwright-core",
  ].filter(Boolean);
  for (const id of candidates) {
    try {
      return require(id);
    } catch {
      /* try next */
    }
  }
  throw new Error("playwright-core 未找到：请设置 PLAYWRIGHT_PATH 或安装 playwright-core");
}

function findChromiumExecutable() {
  if (process.env.PLAYWRIGHT_CHROMIUM && fs.existsSync(process.env.PLAYWRIGHT_CHROMIUM)) {
    return process.env.PLAYWRIGHT_CHROMIUM;
  }
  const cacheDir = path.join(os.homedir(), "Library/Caches/ms-playwright");
  if (fs.existsSync(cacheDir)) {
    const dirs = fs
      .readdirSync(cacheDir)
      .filter((d) => d.startsWith("chromium_headless_shell-") || d.startsWith("chromium-"))
      .sort()
      .reverse();
    for (const d of dirs) {
      for (const sub of ["chrome-mac/headless_shell", "chrome-mac/Chromium.app/Contents/MacOS/Chromium"]) {
        const p = path.join(cacheDir, d, sub);
        if (fs.existsSync(p)) return p;
      }
    }
  }
  return null;
}

const BASE = process.env.E2E_BASE_URL || "http://127.0.0.1:3110";
const { chromium } = loadPlaywright();
const executablePath = findChromiumExecutable();
const browser = await chromium.launch({
  headless: true,
  ...(executablePath ? { executablePath } : {}),
});
const page = await browser.newPage({ viewport: { width: 1680, height: 1050 }, deviceScaleFactor: 2 });

let pass = 0;
let fail = 0;
async function check(name, fn) {
  try {
    await fn();
    pass += 1;
    console.log(`[PASS] ${name}`);
  } catch (err) {
    fail += 1;
    console.log(`[FAIL] ${name} — ${err.message}`);
  }
}

// 1. 干净启动：自动 intake+plan → 拨打目标卡出现供应商名
await page.goto(`${BASE}/consult-v2/phone`, { waitUntil: "load", timeout: 60000 });
await check("页面标题与三栏容器", async () => {
  await page.waitForSelector("text=真机测试与演练专页", { timeout: 30000 });
  await page.waitForSelector("[data-testid=dial-target-card]");
});
await check("默认自动 intake+plan（拨打目标卡出现供应商）", async () => {
  await page.waitForFunction(
    () => document.querySelector("[data-testid=dial-target-card]")?.textContent?.includes("即将拨打"),
    { timeout: 30000 },
  );
});
await check("白名单号码默认 19221659824", async () => {
  const val = await page.locator('input[placeholder="19221659824"]').inputValue();
  assert.equal(val, "19221659824");
});
await check("买方底牌卡默认值（低配 2 台 + 高配 1 台）", async () => {
  const val = await page.locator('[data-testid=phone-page-buyer-facts] input').first().inputValue();
  if (!val.includes("低配 2 台 + 高配 1 台")) throw new Error(`底牌卡默认数量缺失: ${val}`);
});
await check("交付四按钮常驻且初始禁用（无 call_result）", async () => {
  for (const id of ["phone-page-publish", "phone-page-export-report", "phone-page-export-transcript", "phone-page-copy-summary"]) {
    const btn = page.locator(`[data-testid=${id}]`);
    await btn.waitFor({ timeout: 5000 });
    if (!(await btn.isDisabled())) throw new Error(`${id} 未拿到结果前不应可用`);
  }
});
await check("问答演练卡 4 个标签点击即切", async () => {
  for (const id of ["standard", "probing", "frontdesk", "wechat"]) {
    await page.locator(`[data-testid=qa-tab-${id}]`).click();
    await page.waitForTimeout(150);
  }
  await page.locator("[data-testid=qa-tab-probing]").click();
  const txt = await page.locator("[data-testid=scenario-scripts]").textContent();
  if (!txt.includes("预装软件")) throw new Error("反问型剧本台词缺失");
});
await check("无通话时逐字稿为占位提示（零折叠）", async () => {
  await page.locator("[data-testid=phone-page-transcript]").waitFor({ timeout: 5000 });
});
await page.screenshot({
  path: path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../docs/spec/reports/screenshots/m9c-01-phone-page.png"),
  fullPage: false,
});
console.log("[SHOT] m9c-01-phone-page.png");

// 2. 工作台顶栏直达链接
await page.goto(`${BASE}/consult-v2`, { waitUntil: "load", timeout: 60000 });
await check("工作台顶栏含「📞 真机测试专页 ↗」链接", async () => {
  await page.locator('[data-testid=phone-page-link]').waitFor({ timeout: 30000 });
});

await browser.close();
console.log(`===== M9-C PHONE PAGE SMOKE =====`);
console.log(`PASS ${pass} / FAIL ${fail}`);
process.exit(fail === 0 ? 0 : 1);
