// M8.5 UI 截图采集（离线 selftest 模式，不拨号、不外呼）。
// 用法：先起 dev server（如 INQUIRY_DB_PATH=/tmp/m85-shots.db npx next dev -p 3109），
//      再 BASE=http://127.0.0.1:3109 node web/scripts/shots-m85.mjs
import { createRequire } from "node:module";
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

const BASE = process.env.E2E_BASE_URL || "http://127.0.0.1:3109";
const SHOT_DIR =
  process.env.SHOT_DIR || path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../docs/spec/reports/screenshots");
fs.mkdirSync(SHOT_DIR, { recursive: true });

const { chromium } = loadPlaywright();
const executablePath = findChromiumExecutable();
const browser = await chromium.launch({
  headless: true,
  ...(executablePath ? { executablePath } : {}),
});
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 2 });

async function shot(name, fullPage = true) {
  const file = path.join(SHOT_DIR, name);
  await page.screenshot({ path: file, fullPage });
  console.log(`[SHOT] ${name}`);
}

// 1. selftest 模式：自动跑完 intake→plan→run→compare（离线），结果区含四大按钮。
await page.goto(`${BASE}/consult-v2?selftest=1`, { waitUntil: "load", timeout: 60000 });
await page.waitForSelector("text=自测", { timeout: 90000 });
await page.waitForTimeout(25000); // 等 selftest 胶囊 19/19 与结果区渲染
await shot("m85-07-workbench-action-buttons.png");

// 2. 展开真机试拨面板 + 演练答词卡（unauth 提示即 M8.5 的 401 兜底 UI）。
const panelHead = page.locator("text=路线 B · V2 真机试拨").first();
if (await panelHead.count()) {
  await panelHead.click();
  await page.waitForTimeout(1200);
  const card = page.locator("[data-testid=rehearsal-card] summary").first();
  if (await card.count()) {
    await card.click();
    await page.waitForTimeout(400);
  }
  await shot("m85-08-panel-rehearsal-and-unauth.png", false);
}

// 3. 防串台：改需求文本 → rosterStale 红条 + 拨号锁定。
const textarea = page.locator("textarea").first();
if (await textarea.count()) {
  await textarea.fill("定制咖啡纸杯 5000 个，要报价含税含运费");
  await page.waitForTimeout(1200);
  await shot("m85-09-stale-guard.png", false);
}

await browser.close();
console.log("M8.5 shots done →", SHOT_DIR);
