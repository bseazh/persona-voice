// M6-T6.1 · /consult-v2 五条 Playwright 浏览器 E2E（Node，chromium headless，1600×1000@2x）。
// 前置：仓库根 build 过的 Next.js 生产服务（默认 http://127.0.0.1:3100）。
//   cd web && npm run build && npx next start -p 3100
//   node web/scripts/e2e-consult-v2-playwright.mjs
// 截图落盘 docs/spec/reports/screenshots/（可用 SHOT_DIR 覆盖）。
// 防污染：E2E-05 断言 publish 响应 mode=dry-run（无 LARK 凭证时引擎用 DryRunFeishuClient，物理不写真实飞书表）。
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import path from "node:path";
import fs from "node:fs";

const require = createRequire(import.meta.url);

function loadPlaywright() {
  const candidates = [
    "playwright-core",
    "/Users/haizhao/.npm/_npx/e41f203b7505f1fb/node_modules/playwright-core",
  ];
  for (const id of candidates) {
    try {
      return require(id);
    } catch {
      /* try next */
    }
  }
  throw new Error("playwright-core 未找到：请 `npm i -D playwright-core` 或设 PLAYWRIGHT_PATH");
}

const { chromium } = loadPlaywright();
const EXEC =
  process.env.PLAYWRIGHT_CHROMIUM ||
  "/Users/haizhao/Library/Caches/ms-playwright/chromium_headless_shell-1208/chrome-headless-shell-mac-arm64/chrome-headless-shell";
const BASE = process.env.E2E_BASE_URL || "http://127.0.0.1:3100";
const SHOT_DIR =
  process.env.SHOT_DIR ||
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../docs/spec/reports/screenshots");
fs.mkdirSync(SHOT_DIR, { recursive: true });

const VIEWPORT = { width: 1600, height: 1000 };
const RESULTS = [];
const REQ_WORKSTATION = "帮我找深圳能租4070和4090工作站的供应商，半年和一年都要问，最好有现货。";
const REQ_CLEANING = "帮我找深圳南山300平办公室每日保洁公司，问包月费用和耗材。";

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
    fail(caseId, assertion, String(err.message || err).slice(0, 300));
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

/** 离线模式下的通用前置：切档 → 输入需求 → 解析 → 生成种子名单。 */
async function prepareRoster(page, requestText) {
  await page.goto(`${BASE}/consult-v2`, { waitUntil: "load", timeout: 60000 });
  await expectVisible(page, "h1.cv2-title");
  await page.click('.cv2-mode-btn:has-text("离线自测（0-Token）")');
  await page.fill("textarea.cv2-textarea", requestText);
  await page.click('button:has-text("解析需求（离线模板）")');
  await expectVisible(page, '.cv2-card-head:has-text("③ 名单三源")', 60000);
  await page.click('button:has-text("生成询价名单（种子 4 家）")');
  await expectVisible(page, 'td:has-text("优易电脑租赁（深圳）有限公司")', 60000);
}

async function shot(page, caseId, filename) {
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

/** 等待 agent 气泡数量达到 target（每轮真实 AI 回复非空断言的等待原语）。 */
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
// E2E-01 · 离线自测回归：?selftest=1 → 19/19 胶囊 + 60/40 比价表
// ---------------------------------------------------------------------------
async function e2e01(browser) {
  console.log("E2E-01 离线自测回归 (?selftest=1)");
  const page = await newPage(browser);
  await page.goto(`${BASE}/consult-v2?selftest=1`, { waitUntil: "load", timeout: 60000 });
  await page.waitForSelector(".cv2-selftest", { timeout: 180000 });
  await page.waitForFunction(
    () => document.querySelector(".cv2-pill")?.textContent?.includes("自测 19/19 通过"),
    undefined,
    { timeout: 60000 },
  );

  await assert("E2E-01", "自测胶囊显示「自测 19/19 通过」", async () => {
    const pill = await expectVisible(page, ".cv2-pill");
    const text = await pill.innerText();
    if (!text.includes("自测 19/19 通过")) throw new Error(`pill="${text}"`);
    return text.trim();
  });
  await assert("E2E-01", "右栏 60/40 比价表出现且 ≥4 组（四家供应商）", async () => {
    const head = await expectVisible(page, '.cv2-card-head:has-text("60/40 比价表")');
    await page.waitForSelector(".cv2-group .cv2-table tbody tr", { timeout: 30000 });
    const groups = await page.locator(".cv2-group").count();
    const rows = await page.locator(".cv2-group .cv2-table tbody tr").count();
    if (groups < 4 || rows < 4) throw new Error(`groups=${groups} rows=${rows}`);
    return `head="${await head.innerText()}" groups=${groups} rows=${rows}`;
  });
  await assert("E2E-01", "19 条断言明细渲染且无 FAIL 字样", async () => {
    const report = await page.locator(".cv2-selftest").innerText();
    const passCount = (report.match(/PASS/g) || []).length;
    if (report.includes("FAIL")) throw new Error("自测报告含 FAIL");
    if (passCount < 19) throw new Error(`PASS 计数 ${passCount} < 19`);
    return `PASS×${passCount}`;
  });
  await shot(page, "E2E-01", "01-selftest-pass.png");
  await page.close();
}

// ---------------------------------------------------------------------------
// E2E-02 · 活文字自由对话：优易 ≥3 轮（快捷胶囊）→ 结束核验 → GoalState/比价
// ---------------------------------------------------------------------------
async function e2e02(browser) {
  console.log("E2E-02 活文字自由对话（优易 3 轮 + 结束核验）");
  const page = await newPage(browser);
  await prepareRoster(page, REQ_WORKSTATION);
  await page.click('button:has-text("🎯 活会话") >> nth=0');
  const opening = await waitAgentBubbles(page, 1);
  if (!opening) throw new Error("开场白为空");

  const chips = ["标准报价", "未税800", "4090无货推5080"];
  const replies = [];
  for (let i = 0; i < chips.length; i++) {
    await page.click(`.cv2-chip-btn:has-text("${chips[i]}")`);
    replies.push(await waitAgentBubbles(page, i + 2, 90000));
  }
  await assert("E2E-02", "3 轮快捷胶囊问答，AI 每轮回复非空", () =>
    replies.map((r, i) => `R${i + 1}「${r.slice(0, 38)}…」`).join(" "));
  await assert("E2E-02", "右栏 GoalState 徽标出现「已答」（待问 → 已答）", async () => {
    const answered = await page.locator(".cv2-b-answered").count();
    if (answered < 2) throw new Error(`已答徽标仅 ${answered} 个`);
    return `已答×${answered}`;
  });
  await assert("E2E-02", "替代型号按 offer 单列（5080 替代轮生效）", async () => {
    const body = await page.locator(".cv2-live-goal, .cv2-goals").first().innerText();
    if (!body.includes("替代") && !body.includes("5080")) {
      throw new Error(`账本未见替代/5080：${body.slice(0, 120)}`);
    }
    return "账本含替代/5080 记录";
  });

  await page.click('button:has-text("■ 结束本通并核验")');
  await expectVisible(page, '.cv2-card-head:has-text("60/40 比价表")', 90000);
  await page.waitForSelector(".cv2-group .cv2-table tbody tr", { timeout: 30000 });
  await assert("E2E-02", "结束核验后 60/40 比价表正确展示", async () => {
    const rows = await page.locator(".cv2-group .cv2-table tbody tr").count();
    if (rows < 1) throw new Error("比价表 0 行");
    const top = await page.locator(".cv2-group .cv2-table tbody tr").first().innerText();
    return `rows=${rows} 首行=${top.slice(0, 40).replace(/\s+/g, " ")}`;
  });
  await assert("E2E-02", "本通 CallResult 落入「已完成通话」清单（l2_web_voice）", async () => {
    const done = await expectVisible(page, '.cv2-card-head:has-text("已完成通话")');
    const text = await done.innerText();
    if (!text.includes("1 通")) throw new Error(`head="${text}"`);
    return text.trim();
  });
  await shot(page, "E2E-02", "02-live-text-chat.png");
  await page.close();
}

// ---------------------------------------------------------------------------
// E2E-03 · 跨行业动态 Schema：办公室保洁需求 → 通用字段、无显卡字样、可进计划
// ---------------------------------------------------------------------------
async function e2e03(browser) {
  console.log("E2E-03 未知行业动态 Schema（办公室保洁）");
  const page = await newPage(browser);
  await page.goto(`${BASE}/consult-v2`, { waitUntil: "load", timeout: 60000 });
  await expectVisible(page, "h1.cv2-title");
  await page.click('.cv2-mode-btn:has-text("离线自测（0-Token）")');
  await page.fill("textarea.cv2-textarea", REQ_CLEANING);
  await page.click('button:has-text("解析需求（离线模板）")');
  await expectVisible(page, '.cv2-card-head:has-text("需求已确认")', 60000);

  await assert("E2E-03", "解析出保洁需求摘要（标的含「保洁」）", async () => {
    const card = await page.locator(".cv2-card", { hasText: "需求已确认" }).first().innerText();
    if (!card.includes("保洁")) throw new Error(`摘要未见保洁：${card.slice(0, 120)}`);
    return "标的含保洁";
  });
  await assert("E2E-03", "动态目标字段为保洁/通用话术（展示字段 chips）", async () => {
    const chips = await page.locator(".cv2-card .cv2-chip").allInnerTexts();
    const joined = chips.join(" | ");
    const hit = ["承接", "服务内容", "含税单价", "费用"].filter((w) => joined.includes(w));
    if (hit.length < 2) throw new Error(`字段 chips 未见通用字段：${joined.slice(0, 160)}`);
    return `chips 命中 ${hit.join("/")}`;
  });
  await assert("E2E-03", "全页无「显卡」「4070」「4090」字样（非租赁模板串场）", async () => {
    const body = await page.evaluate(() => document.body.innerText);
    for (const bad of ["显卡", "4070", "4090"]) {
      if (body.includes(bad)) throw new Error(`页面出现「${bad}」`);
    }
    return "0 命中";
  });
  await assert("E2E-03", "可进入计划：生成询价名单成功", async () => {
    await page.click('button:has-text("生成询价名单（种子 4 家）")');
    await expectVisible(page, 'td:has-text("优易电脑租赁（深圳）有限公司")', 60000);
    const rows = await page.locator(".cv2-roster tbody tr, table tbody tr").count();
    if (rows < 1) throw new Error("名单表 0 行");
    return `名单 ${rows} 行`;
  });
  await shot(page, "E2E-03", "03-cross-industry-cleaning.png");
  await page.close();
}

// ---------------------------------------------------------------------------
// E2E-04 · 网页语音控件：Mock 录音上传 voice-turn → 识别文字/回复/播放/分段耗时
//   （headless 无麦克风；任务卡允许 Mock/样本音频。真实 ASR/TTS 需云凭证，属 brain 域 T4.2 验收）
// ---------------------------------------------------------------------------
async function e2e04(browser) {
  console.log("E2E-04 网页语音控件（Mock 录音 → voice-turn）");
  const page = await newPage(browser);

  // headless 采音环境 Mock：getUserMedia 给合成静音流；MediaRecorder 产 2KB 样本；
  // Audio.play 记录调用（验证 moss 回复音频确实进入播放链路）。
  await page.addInitScript(() => {
    window.__audioPlayed = [];
    const bytes = new Uint8Array(2048).fill(0x77);
    class FakeRecorder {
      constructor() {
        this.mimeType = "audio/webm";
        this.state = "inactive";
        this.ondataavailable = null;
        this.onstop = null;
      }
      start() {
        this.state = "recording";
        setTimeout(() => {
          this.ondataavailable?.({ data: new Blob([bytes], { type: "audio/webm" }) });
        }, 600);
      }
      stop() {
        this.state = "inactive";
        this.onstop?.();
      }
    }
    window.MediaRecorder = FakeRecorder;
    navigator.mediaDevices.getUserMedia = async () => {
      const ctx = new AudioContext();
      return ctx.createMediaStreamDestination().stream;
    };
    window.Audio = class {
      constructor(src) {
        this.src = src;
      }
      play() {
        window.__audioPlayed.push(this.src);
        return Promise.resolve();
      }
    };
  });

  // 小 WAV（44B 头 + 100ms 8kHz 静音 PCM16），base64 后作为 TTS 回复音频。
  const pcm = Buffer.alloc(800, 0);
  const header = Buffer.alloc(44);
  header.write("RIFF", 0);
  header.writeUInt32LE(36 + pcm.length, 4);
  header.write("WAVE", 8);
  header.write("fmt ", 12);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20);
  header.writeUInt16LE(1, 22);
  header.writeUInt32LE(8000, 24);
  header.writeUInt32LE(16000, 28);
  header.writeUInt16LE(1, 32);
  header.writeUInt16LE(16, 34);
  header.write("data", 36);
  header.writeUInt32LE(pcm.length, 40);
  const wavB64 = Buffer.concat([header, pcm]).toString("base64");

  const MOCK = {
    transcript: "请问4070工作站半年租多少钱，含税吗？",
    reply: "低配4070半年租1100元每月，含税含发票，半年付另有优惠。",
  };
  await page.route("**/api/inquiry-v2/session/voice-turn", async (route) => {
    const req = route.request().postDataJSON();
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        transcript_text: MOCK.transcript,
        raw_asr_text: MOCK.transcript,
        hotword_fixes: [],
        agent_reply: MOCK.reply,
        audio_base64: wavB64,
        audio_mime: "audio/wav",
        tts_provider: "mock-web",
        state: req.state,
        goal_state: {
          business_match: "matched",
          progress: { done: 1, total: 16 },
          alternative_offer_ids: [],
          focus_goal: null,
          directive_action: "继续确认租期与含税口径",
        },
        hangup_reason: null,
        can_finish: true,
        guardrails_triggered: false,
        latency_ms: { asr: 812.3, llm: 654.1, extract: 201.5, tts: 933.7 },
      }),
    });
  });

  await prepareRoster(page, REQ_WORKSTATION);
  await page.click('button:has-text("🎯 活会话") >> nth=0');
  await waitAgentBubbles(page, 1);

  // 按住说话 1.2s（fake recorder 在 600ms 产出样本）→ 松开触发上传与渲染
  const voiceBtn = page.locator('button:has-text("按住说话")').first();
  const btnBox = await voiceBtn.boundingBox();
  await page.mouse.move(btnBox.x + btnBox.width / 2, btnBox.y + btnBox.height / 2);
  await page.mouse.down();
  await page.waitForTimeout(1100);
  await page.mouse.up();

  await expectVisible(page, '.cv2-msg-supplier:has-text("🎤 语音识别")', 30000);
  await assert("E2E-04", "识别文字渲染进聊天窗（🎤 语音识别气泡）", async () => {
    const bubble = await page.locator(".cv2-msg-supplier .cv2-msg-text").last().innerText();
    if (!bubble.includes(MOCK.transcript.slice(0, 10))) throw new Error(`气泡="${bubble}"`);
    return `「${bubble.slice(0, 24)}…」`;
  });
  await assert("E2E-04", "AI 回复文本渲染", async () => {
    const last = await page.evaluate(() => {
      const nodes = document.querySelectorAll(".cv2-msg-agent .cv2-msg-text");
      return nodes[nodes.length - 1]?.textContent?.trim() ?? "";
    });
    if (!last.includes(MOCK.reply.slice(0, 8))) throw new Error(`回复="${last}"`);
    return `「${last.slice(0, 24)}…」`;
  });
  await assert("E2E-04", "ASR/LLM/TTS 分段耗时渲染（812/654/934ms）", async () => {
    const hint = await page
      .locator('.cv2-note:has-text("ASR")')
      .first()
      .innerText();
    for (const want of ["ASR 812.3", "LLM 654.1", "TTS 933.7"]) {
      if (!hint.includes(want)) throw new Error(`未见 ${want}：${hint.slice(0, 140)}`);
    }
    return hint.trim();
  });
  await assert("E2E-04", "回复音频进入播放链路（Audio.play 被调用）", () => {
    return page.evaluate(() => {
      const played = window.__audioPlayed || [];
      if (played.length < 1) throw new Error("Audio.play 未被调用");
      if (!String(played[0]).startsWith("data:audio/wav")) {
        throw new Error(`src 非 wav data URI：${String(played[0]).slice(0, 40)}`);
      }
      return `播放 ×${played.length}，audio/wav`;
    });
  });
  await shot(page, "E2E-04", "04-web-voice-ui.png");
  await page.close();
}

// ---------------------------------------------------------------------------
// E2E-05 · 一键写飞书交互：dry-run 防污染 + 直达链接 + 0 控制台报错
// ---------------------------------------------------------------------------
async function e2e05(browser) {
  console.log("E2E-05 一键写飞书（dry-run 防污染模式）");
  const page = await newPage(browser);

  // 运行时防污染证据：监听 publish 响应，断言 dry-run（DryRunFeishuClient，0 行真实写表）
  let publishMode = null;
  let publishOk = null;
  page.on("response", async (res) => {
    if (res.url().includes("/api/inquiry-v2/publish-feishu")) {
      try {
        const data = await res.json();
        publishMode = data?.result?.publish?.mode ?? data?.publish?.mode ?? null;
        publishOk = data?.ok ?? null;
      } catch {
        /* ignore */
      }
    }
  });

  await prepareRoster(page, REQ_WORKSTATION);
  await page.click('button:has-text("🎯 活会话") >> nth=0');
  await waitAgentBubbles(page, 1);
  await page.click('button:has-text("▶ AI 扮供应商")');
  await expectVisible(page, '.cv2-card-head:has-text("60/40 比价表")', 180000);

  await page.click('button:has-text("⬆ 一键写入飞书")');
  await expectVisible(page, ".cv2-pub", 90000);
  await assert("E2E-05", "写入反馈渲染且为 dry-run（0 行真实写表）", async () => {
    const pub = await page.locator(".cv2-pub").innerText();
    if (!pub.toLowerCase().includes("dry-run")) throw new Error(`反馈未见 dry-run：${pub.slice(0, 120)}`);
    if (publishMode !== "dry-run") throw new Error(`publish 响应 mode=${publishMode}`);
    if (publishOk !== true) throw new Error(`publish 响应 ok=${publishOk}`);
    return `mode=${publishMode}（DryRunFeishuClient 防污染）`;
  });
  await assert("E2E-05", "飞书直达链接可点击且指向真实表 ID", async () => {
    const calls = page.locator('a:has-text("打开通话记录表")');
    if ((await calls.count()) < 1) throw new Error("未见通话记录表链接");
    const href = await calls.first().getAttribute("href");
    if (!href.includes("tblrHHOr4kI7ISqh")) throw new Error(`href=${href}`);
    const tasks = page.locator('a:has-text("打开询价任务表")');
    const href2 = await tasks.first().getAttribute("href");
    if (!href2.includes("tblgJXe661oktyPF")) throw new Error(`href=${href2}`);
    return `${href.slice(0, 60)}…`;
  });
  await assert("E2E-05", "全程 0 控制台 JS 报错", () => {
    if (page.__consoleErrors.length > 0) {
      throw new Error(`console error ×${page.__consoleErrors.length}: ${page.__consoleErrors[0]}`);
    }
    return "console/pageerror 均 0";
  });
  await shot(page, "E2E-05", "05-feishu-publish.png");
  await page.close();
}

// ---------------------------------------------------------------------------
const browser = await chromium.launch({ executablePath: EXEC });
try {
  await e2e01(browser);
  await e2e02(browser);
  await e2e03(browser);
  await e2e04(browser);
  await e2e05(browser);
} finally {
  await browser.close();
}

const byCase = {};
for (const r of RESULTS) {
  byCase[r.caseId] = byCase[r.caseId] || { pass: 0, total: 0 };
  byCase[r.caseId].total += 1;
  if (r.pass) byCase[r.caseId].pass += 1;
}
console.log("\n===== E2E SUMMARY =====");
for (const [id, s] of Object.entries(byCase)) {
  console.log(`${id}: ${s.pass}/${s.total}${s.pass === s.total ? " ✅" : " ❌"}`);
}
const failed = RESULTS.filter((r) => !r.pass);
if (failed.length > 0) {
  console.error(`FAILED ${failed.length} assertion(s); screenshots in ${SHOT_DIR}`);
  process.exit(1);
}
console.log(`ALL 5 CASES GREEN; screenshots in ${SHOT_DIR}`);
