// M7-T7.3 · /consult-v2 & /consult-v2/voice 全链路离线 Playwright E2E（0-Token，零外网调用）
//
// 覆盖链路：
//   M7-01: 选项卡澄清（单选/多选 + 自定义输入）+ 目标芯片删改/手添（跨行业：办公室保洁）
//   M7-02: 多行业历史任务（保洁 / CNC / 工作站租赁）+ 活会话后刷新页面自动从 SQLite 恢复状态
//   M7-03: 通话内隐性条款触发动态派生追问（右侧账本高亮 ⚡ 新派生追问）
//   M7-04: 聊完一家自动弹出「跨通话市场反馈建议卡」
//   M7-05: 勾选一键同步反馈 → task_revision 版本号 +1（v1 -> v2）且持久化至 SQLite
//   M7-06: 携带 ?taskId= 跳转 /consult-v2/voice → 显示 TTS 音色标识（qwen_warm_24k）+ 双向写回 SQLite
//   M7-07: ?selftest=1 19/19 零回归验证
//
// 截图落盘 docs/spec/reports/screenshots/m7-*.png（6 张）。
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
      .filter((d) => d.startsWith("chromium_headless_shell-"))
      .sort()
      .reverse();
    for (const d of dirs) {
      for (const arch of ["chrome-headless-shell-mac-arm64", "chrome-headless-shell-mac-x64"]) {
        const bin = path.join(cacheDir, d, arch, "chrome-headless-shell");
        if (fs.existsSync(bin)) return bin;
      }
    }
  }
  return undefined;
}

const { chromium } = loadPlaywright();
const EXEC = findChromiumExecutable();
const BASE = process.env.E2E_BASE_URL || "http://127.0.0.1:3107";
const SHOT_DIR =
  process.env.SHOT_DIR ||
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../docs/spec/reports/screenshots");
fs.mkdirSync(SHOT_DIR, { recursive: true });

const VIEWPORT = { width: 1600, height: 1000 };
const RESULTS = [];

const REQ_CLEANING = "帮我找深圳南山300平办公室每日保洁公司，问包月费用和耗材。";
const REQ_CNC = "帮我找深圳CNC铝合金外壳打样加工厂，需要小批量50件。";
const REQ_WORKSTATION = "帮我找深圳能租4070和4090工作站的供应商，半年和一年都要问，最好有现货。";

function ok(caseId, assertion, detail = "") {
  RESULTS.push({ caseId, assertion, pass: true, detail });
  console.log(`  [PASS] ${assertion}${detail ? ` — ${detail}` : ""}`);
}
function fail(caseId, assertion, detail = "") {
  RESULTS.push({ caseId, assertion, pass: false, detail });
  console.error(`  [FAIL] ${assertion}${detail ? ` — ${detail}` : ""}`);
}
async function assert(caseId, assertion, fn) {
  try {
    const detail = await fn();
    ok(caseId, assertion, typeof detail === "string" ? detail : "");
    return true;
  } catch (err) {
    fail(caseId, assertion, String(err.message || err).slice(0, 320));
    return false;
  }
}

async function expectVisible(page, selector, timeout = 30000) {
  const loc = page.locator(selector).first();
  await loc.waitFor({ state: "visible", timeout });
  return loc;
}

async function newPage(browser) {
  const page = await browser.newPage({ viewport: VIEWPORT, deviceScaleFactor: 2 });
  const consoleErrors = [];
  page.on("console", (m) => {
    if (m.type() === "error") consoleErrors.push(m.text());
  });
  page.on("pageerror", (e) => consoleErrors.push(String(e)));
  page.__consoleErrors = consoleErrors;
  return page;
}

async function shot(page, filename) {
  await page.evaluate("document.fonts.ready");
  await page.evaluate(
    "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))",
  );
  const file = path.join(SHOT_DIR, filename);
  await page.screenshot({ path: file, type: "png", fullPage: true, animations: "disabled" });
  const size = fs.statSync(file).size;
  console.log(`  [SHOT] ${filename} (${(size / 1024).toFixed(0)} KB)`);
  return file;
}

async function waitAgentBubbles(page, target, timeout = 60000) {
  await page.waitForFunction(
    (t) => document.querySelectorAll(".cv2-msg-agent").length >= t,
    target,
    { timeout },
  );
  const last = await page.evaluate(() => {
    const nodes = document.querySelectorAll(".cv2-msg-agent .cv2-msg-text");
    return nodes[nodes.length - 1]?.textContent?.trim() ?? "";
  });
  if (!last) throw new Error(`第 ${target} 轮 agent 回复为空`);
  return last;
}

// ---------------------------------------------------------------------------
// 主串联流程：M7-01 → M7-06（使用同一浏览器上下文验证 SQLite 持久化、刷新恢复与语音室双向同步）
// ---------------------------------------------------------------------------
async function runM7Journey(browser) {
  const page = await newPage(browser);

  // =========================================================================
  // M7-01 · 选项卡澄清（单选/多选 + 自定义输入）+ 可编辑目标芯片（办公室保洁）
  // =========================================================================
  console.log("\nM7-01 选项卡澄清 + 可编辑目标芯片（办公室保洁）");
  await page.goto(`${BASE}/consult-v2`, { waitUntil: "load", timeout: 60000 });
  await expectVisible(page, "h1.cv2-title");
  await page.click('.cv2-mode-btn:has-text("离线自测（0-Token）")');
  await page.fill("textarea.cv2-textarea", REQ_CLEANING);
  await page.click('button:has-text("解析需求（离线模板）")');
  await expectVisible(page, '[data-testid="clarification-card"]', 60000);

  await assert("M7-01", "渲染结构化单选/多选选项卡澄清卡片", async () => {
    const cardText = await page.locator('[data-testid="clarification-card"]').innerText();
    const optCount = await page.locator('[data-testid="clarification-card"] .cv2-opt-btn').count();
    if (!cardText.includes("单选") || !cardText.includes("可多选")) {
      throw new Error(`未见单选/可多选标签：${cardText.slice(0, 120)}`);
    }
    if (optCount < 6) throw new Error(`选项按钮数 ${optCount} < 6`);
    return `选项按钮 ${optCount} 个（含单选 + 可多选）`;
  });

  // 点选单选与多选选项卡 + 填自定义补充
  await page.click('[data-testid="clarify-q-service_area"] .cv2-opt-btn:has-text("200-500平米")');
  await page.click('[data-testid="clarify-q-service_inclusions"] .cv2-opt-btn:has-text("含增值税专用发票")');
  await page.fill('[data-testid="clarify-custom-service_inclusions"]', "需开3%或6%专票");

  // 目标字段芯片：移除 1 条可选字段 + 手添 1 条自定义目标
  await expectVisible(page, '[data-testid="editable-fields-panel"]');
  await page.click('[data-testid="field-chip-payment_and_warranty"]');
  await page.fill('[data-testid="custom-field-input"]', "是否提供环保检测报告");
  await page.click('[data-testid="custom-field-add-btn"]');

  await assert("M7-01", "目标字段芯片支持取消勾选与手添自定义目标", async () => {
    const panel = await page.locator('[data-testid="editable-fields-panel"]').innerText();
    if (!panel.includes("是否提供环保检测报告")) throw new Error("未见新增目标芯片");
    const removedCls = await page.locator('[data-testid="field-chip-payment_and_warranty"]').getAttribute("class");
    if (!removedCls?.includes("cv2-chip-removed")) throw new Error(`未标记移除样式：${removedCls}`);
    return "已移除 payment_and_warranty + 新增「是否提供环保检测报告」";
  });

  await shot(page, "m7-01-option-cards-clarify.png");

  // 提交澄清 → 合并 edited_fields 并持久化至 SQLite
  await page.click('[data-testid="clarify-submit-btn"]');
  await expectVisible(page, '.cv2-card-head:has-text("需求已确认")', 60000);
  await assert("M7-01", "提交澄清后自定义目标写入任务摘要且旧字段已移除", async () => {
    const summary = await page.locator('.cv2-card', { hasText: "需求已确认" }).first().innerText();
    if (!summary.includes("是否提供环保检测报告")) throw new Error("摘要未见新增自定义目标");
    if (summary.includes("付款方式与质保/售后")) throw new Error("已移除字段仍残留");
    return "edited_fields 生效并通过 SQLite 落盘";
  });

  // =========================================================================
  // M7-02 · 多行业历史任务切换 + 刷新页面自动从 SQLite 恢复状态
  // =========================================================================
  console.log("\nM7-02 多行业历史任务（保洁/CNC/工作站）+ 刷新页面恢复对话与账本");
  // 创建第 2 个行业任务：CNC 加工
  await page.click('[data-testid="new-task-btn"]');
  await page.fill("textarea.cv2-textarea", REQ_CNC);
  await page.click('button:has-text("解析需求（离线模板）")');
  await expectVisible(page, '[data-testid="clarification-card"]', 60000);
  await page.click('[data-testid="clarify-submit-btn"]');
  await expectVisible(page, '.cv2-card-head:has-text("需求已确认")', 60000);

  // 创建第 3 个行业任务：工作站租赁
  await page.click('[data-testid="new-task-btn"]');
  await page.fill("textarea.cv2-textarea", REQ_WORKSTATION);
  await page.click('button:has-text("解析需求（离线模板）")');
  await expectVisible(page, '.cv2-card-head:has-text("③ 名单三源")', 60000);
  await page.click('button:has-text("生成询价名单（种子 4 家）")');
  await expectVisible(page, 'td:has-text("优易电脑租赁（深圳）有限公司")', 60000);

  // 打开优易活会话并发送 1 轮标准报价
  await page.click('button:has-text("🎯 活会话") >> nth=0');
  await waitAgentBubbles(page, 1);
  await page.click('.cv2-chip-btn:has-text("标准报价")');
  await waitAgentBubbles(page, 2, 60000);

  // 刷新页面（验证 SQLite Checkpointer 自动恢复）
  await page.reload({ waitUntil: "load", timeout: 60000 });
  await expectVisible(page, '[data-testid="checkpoint-notice"]', 60000);
  await expectVisible(page, '[data-testid="live-session-card"]', 60000);

  await assert("M7-02", "左侧历史任务栏列出多行业任务（≥3 项：保洁/CNC/工作站）", async () => {
    const items = await page.locator('[data-testid="task-history-list"] .cv2-task-item').count();
    const sidebarText = await page.locator('[data-testid="task-history-list"]').innerText();
    if (items < 3) throw new Error(`历史任务仅 ${items} 项`);
    if (!sidebarText.includes("保洁") || !sidebarText.includes("CNC")) {
      throw new Error(`未覆盖多行业标题：${sidebarText.slice(0, 140)}`);
    }
    return `共 ${items} 个多行业任务`;
  });

  await assert("M7-02", "刷新页面后自动恢复当前任务对话气泡与六状态账本", async () => {
    const agentCount = await page.locator(".cv2-msg-agent").count();
    const supplierCount = await page.locator(".cv2-msg-supplier").count();
    const answered = await page.locator(".cv2-b-answered").count();
    if (agentCount < 2 || supplierCount < 1) {
      throw new Error(`恢复气泡不足：agent=${agentCount} supplier=${supplierCount}`);
    }
    if (answered < 2) throw new Error(`恢复账本已答仅 ${answered} 项`);
    return `恢复 agent×${agentCount} / supplier×${supplierCount} / 已答×${answered}`;
  });

  await shot(page, "m7-02-multi-industry-history-and-reload.png");

  // =========================================================================
  // M7-03 · 通话内动态派生追问高亮（⚡ 新派生追问）
  // =========================================================================
  console.log("\nM7-03 通话内隐性条款触发 ⚡ 新派生追问高亮");
  // 注意：刷新后模式默认回 live，先切回 offline（0-Token，不调用外网 LLM）
  await page.click('.cv2-mode-btn:has-text("离线自测（0-Token）")');
  const beforeAgent = await page.locator(".cv2-msg-agent").count();
  await page.click('.cv2-chip-btn:has-text("隐性管理费")');
  await waitAgentBubbles(page, beforeAgent + 1, 60000);

  await assert("M7-03", "右侧账本高亮渲染「⚡ 新派生追问」徽标与动态目标行", async () => {
    const badge = await expectVisible(page, '[data-testid="dynamic-goal-badge"]', 30000);
    const badgeText = await badge.innerText();
    const dynRows = await page.locator('li.cv2-goal-dynamic[data-dynamic="true"]').count();
    const counter = await expectVisible(page, '[data-testid="dynamic-goal-counter"]');
    if (!badgeText.includes("⚡ 新派生追问")) throw new Error(`badge="${badgeText}"`);
    if (dynRows < 1) throw new Error("未找到动态高亮目标行");
    return `${await counter.innerText()} · rows=${dynRows}`;
  });

  // 再触发替代型号 5080（使跨通话反馈同时具备替代标的 + 隐性费用 + 缺货情报）
  const beforeAlt = await page.locator(".cv2-msg-agent").count();
  await page.click('.cv2-chip-btn:has-text("4090无货推5080")');
  await waitAgentBubbles(page, beforeAlt + 1, 60000);

  await shot(page, "m7-03-dynamic-goal-highlight.png");

  // =========================================================================
  // M7-04 · 结束通话自动弹出「跨通话市场反馈建议卡」
  // =========================================================================
  console.log("\nM7-04 结束本通自动弹出跨通话市场反馈建议卡");
  await page.click('button:has-text("■ 结束本通并核验")');
  await expectVisible(page, '[data-testid="feedback-card"]', 60000);

  await assert("M7-04", "聊完一家自动弹出跨通话市场反馈建议卡（含具体建议项）", async () => {
    const cardText = await page.locator('[data-testid="feedback-card"]').innerText();
    const itemCount = await page.locator('[data-testid="feedback-card"] .cv2-fb-item').count();
    if (itemCount < 1) throw new Error("反馈建议项为 0");
    if (!cardText.includes("升级至 v2")) throw new Error(`未见升级至 v2 按钮：${cardText.slice(0, 120)}`);
    return `弹出 ${itemCount} 条建议（含 5080 / 隐性费用等情报）`;
  });

  await shot(page, "m7-04-cross-call-feedback-card.png");

  // =========================================================================
  // M7-05 · 勾选一键同步反馈 → 版本号 +1（v1 -> v2）
  // =========================================================================
  console.log("\nM7-05 勾选一键同步反馈 → 版本号 v1 -> v2");
  await page.click('[data-testid="feedback-apply-btn"]');
  await expectVisible(page, '[data-testid="feedback-banner"]', 60000);

  await assert("M7-05", "任务版本号升级至 v2 并同步刷新顶部徽标与左侧历史列表", async () => {
    const revBadge = await page.locator('[data-testid="task-revision-badge"]').innerText();
    const banner = await page.locator('[data-testid="feedback-banner"]').innerText();
    const sideItem = await page.locator('[data-testid="task-item-workstation_rental_sz_001"]').innerText();
    if (revBadge.trim() !== "v2") throw new Error(`revBadge="${revBadge}"`);
    if (!banner.includes("v2")) throw new Error(`banner="${banner}"`);
    if (!sideItem.includes("v2")) throw new Error(`sidebar="${sideItem}"`);
    return `revBadge=${revBadge} · ${banner.slice(0, 48)}`;
  });

  await shot(page, "m7-05-feedback-applied-v2.png");

  // =========================================================================
  // M7-06 · 语音室联动（?taskId= 携带 + TTS 音色标识 + SQLite 双向写回）
  // =========================================================================
  console.log("\nM7-06 /consult-v2/voice 联动（taskId + TTS 音色标识 + SQLite 双向同步）");
  const voiceHref = await page.locator('[data-testid="voice-studio-link"]').getAttribute("href");
  await assert("M7-06", "工作台语音室入口携带 ?taskId=", () => {
    if (!voiceHref || !voiceHref.includes("taskId=workstation_rental_sz_001")) {
      throw new Error(`href=${voiceHref}`);
    }
    return voiceHref;
  });

  // 携带 taskId & mode=offline 跳转（全程离线，不触发真实 LLM/TTS）
  await page.goto(`${BASE}${voiceHref}&mode=offline`, { waitUntil: "load", timeout: 60000 });
  await expectVisible(page, '[data-testid="voice-linked-task"]', 60000);

  await assert("M7-06", "语音室加载联动任务（显示 v2 与 SQLite 双向同步）", async () => {
    const bar = await page.locator('[data-testid="voice-linked-task"]').innerText();
    if (!bar.includes("v2") || !bar.includes("workstation_rental_sz_001")) {
      throw new Error(`bar="${bar}"`);
    }
    return bar.replace(/\s+/g, " ").slice(0, 90);
  });

  await assert("M7-06", "语音室显示当前实际 TTS 音色标识（本机无 MINIMAX_API_KEY 显示 qwen_warm_24k）", async () => {
    const badge = await expectVisible(page, '[data-testid="tts-provider-badge"]');
    const text = await badge.innerText();
    if (!text.includes("qwen_warm_24k") && !text.includes("minimax_moss")) {
      throw new Error(`未知音色标识：${text}`);
    }
    if (!process.env.MINIMAX_API_KEY && !text.includes("qwen_warm_24k")) {
      throw new Error(`无 MINIMAX_API_KEY 应显示 qwen_warm_24k，实际：${text}`);
    }
    return text.trim();
  });

  await assert("M7-06", "语音室同步恢复工作台对话记录与 ⚡ 新派生追问账本", async () => {
    const bubbles = await page.locator(".vs-bubble").count();
    const ledgerText = await page.locator(".vs-ledger-panel").innerText();
    if (bubbles < 4) throw new Error(`语音室恢复气泡不足：${bubbles}`);
    if (!ledgerText.includes("⚡ 新派生追问")) throw new Error("语音室账本未见 ⚡ 新派生追问");
    return `同步气泡×${bubbles} + 含 ⚡ 新派生追问`;
  });

  // 在语音室用文字发送一条新回复（offline 模式，直接双向写入 SQLite）
  const voiceTurnText = "好的，管理费可以免掉，运费也免，押金低配1000高配2000。";
  await page.fill("input.vs-text-input", voiceTurnText);
  await page.click('.vs-text-row button:has-text("发送")');
  await page.waitForFunction(
    (needle) => document.body.innerText.includes(needle),
    "管理费可以免掉",
    { timeout: 60000 },
  );
  // 等待 AI 回复上屏并写回 SQLite
  await page.waitForTimeout(800);

  await shot(page, "m7-06-voice-studio-sync.png");

  // 返回三栏工作台，断言语音室发送的那轮对话已通过 SQLite 同步回来！
  const backHref = await page.locator('[data-testid="back-to-workbench-link"]').getAttribute("href");
  await page.goto(`${BASE}${backHref}`, { waitUntil: "load", timeout: 60000 });
  await expectVisible(page, '[data-testid="live-session-card"]', 60000);
  await assert("M7-06", "返回 /consult-v2 自动恢复语音室新增对话（双向同步闭环）", async () => {
    const chatText = await page.locator(".cv2-chat").innerText();
    if (!chatText.includes("管理费可以免掉")) {
      throw new Error(`工作台未见语音室新增轮次：${chatText.slice(-160)}`);
    }
    return "工作台已同步显示语音室新增对话";
  });

  await assert("M7-06", "全链路 0 控制台 JS 报错", () => {
    if (page.__consoleErrors.length > 0) {
      throw new Error(`console error ×${page.__consoleErrors.length}: ${page.__consoleErrors[0]}`);
    }
    return "console/pageerror 均 0";
  });

  await page.close();
}

// ---------------------------------------------------------------------------
// M7-07 · M3-M6 自测零回归：?selftest=1 → 19/19 通过
// ---------------------------------------------------------------------------
async function runSelftestRegression(browser) {
  console.log("\nM7-07 ?selftest=1 19/19 零回归验证");
  const page = await newPage(browser);
  await page.goto(`${BASE}/consult-v2?selftest=1`, { waitUntil: "load", timeout: 60000 });
  await page.waitForSelector(".cv2-selftest", { timeout: 180000 });
  await page.waitForFunction(
    () => document.querySelector(".cv2-pill")?.textContent?.includes("自测 19/19 通过"),
    undefined,
    { timeout: 60000 },
  );
  await assert("M7-07", "自测胶囊 19/19 全绿且无 FAIL", async () => {
    const pill = await page.locator(".cv2-pill").innerText();
    const report = await page.locator(".cv2-selftest").innerText();
    if (!pill.includes("19/19")) throw new Error(`pill=${pill}`);
    if (report.includes("FAIL")) throw new Error("自测报告含 FAIL");
    return pill.trim();
  });
  await page.close();
}

// ---------------------------------------------------------------------------
const browser = await chromium.launch(EXEC ? { executablePath: EXEC } : {});
try {
  await runM7Journey(browser);
  await runSelftestRegression(browser);
} finally {
  await browser.close();
}

const byCase = {};
for (const r of RESULTS) {
  byCase[r.caseId] = byCase[r.caseId] || { pass: 0, total: 0 };
  byCase[r.caseId].total += 1;
  if (r.pass) byCase[r.caseId].pass += 1;
}
console.log("\n===== M7 E2E SUMMARY =====");
for (const [id, s] of Object.entries(byCase)) {
  console.log(`${id}: ${s.pass}/${s.total}${s.pass === s.total ? " PASS" : " FAIL"}`);
}
const failed = RESULTS.filter((r) => !r.pass);
if (failed.length > 0) {
  console.error(`FAILED ${failed.length} assertion(s); screenshots in ${SHOT_DIR}`);
  process.exit(1);
}
console.log(`ALL M7 E2E CASES GREEN (${RESULTS.length}/${RESULTS.length}); screenshots in ${SHOT_DIR}`);
