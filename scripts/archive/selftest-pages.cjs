// B 步骤页面走查：登录 → 逐 tab 截图 → 输出「丑乱难」清单素材
const path = require("path");
const { chromium } = require(path.join(__dirname, "..", "web", "node_modules", "playwright"));
const fs = require("fs");

const OUT = process.env.OUT_DIR || "/Users/Apple/Documents/Project/persona-voice/BigApple输出/询价工作台-自测";
const BASE = "http://127.0.0.1:3000";
const PW = process.env.LOCAL_PW || "local-test-password-32-chars-ok!!";

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const b = await chromium.launch({ headless: true });
  const page = await b.newPage({ viewport: { width: 1440, height: 1000 } });
  const issues = [];
  page.on("pageerror", (e) => issues.push("JS 错误: " + e.message.slice(0, 120)));
  page.on("console", (m) => { if (m.type() === "error") issues.push("console 错误: " + m.text().slice(0, 120)); });

  // 登录
  await page.goto(BASE + "/consult", { waitUntil: "networkidle" });
  await page.screenshot({ path: OUT + "/00-登录页.png", fullPage: true });
  const pwInput = page.locator('input[type="password"]');
  if (await pwInput.count()) {
    await pwInput.fill(PW);
    await page.getByRole("button", { name: /登录/ }).click();
    await page.waitForTimeout(2500);
  }
  await page.screenshot({ path: OUT + "/01-主界面.png", fullPage: true });

  // 收集左侧导航/主区块文本，确认页面结构
  const bodyText = await page.evaluate(() => document.body.innerText);
  fs.writeFileSync(OUT + "/主界面文本.txt", bodyText);
  for (const kw of ["任务池", "拨打", "回传", "设置"]) {
    if (!bodyText.includes(kw)) issues.push("主界面缺少关键词: " + kw);
  }

  // 手机宽度
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(800);
  await page.screenshot({ path: OUT + "/02-手机宽度.png", fullPage: true });
  const hScroll = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 2);
  if (hScroll) issues.push("手机宽度出现横向滚动条");
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.waitForTimeout(600);

  // 逐 tab 走查
  async function shotTab(navText, file) {
    const link = page.locator("button, a", { hasText: navText }).first();
    if (await link.count()) { await link.click(); await page.waitForTimeout(1200); }
    await page.screenshot({ path: OUT + "/" + file, fullPage: true });
    return await page.evaluate(() => document.body.innerText.slice(0, 4000));
  }
  const dialText = await shotTab("拨打", "03-拨打页.png");
  if (!/线路|拨打|演练|模式/.test(dialText)) issues.push("拨打页缺少关键内容");
  fs.writeFileSync(OUT + "/拨打页文本.txt", dialText);
  const repText = await shotTab("回传记录", "04-回传页.png");
  fs.writeFileSync(OUT + "/回传页文本.txt", repText);
  // 设置抽屉（⚙ 按钮）
  const gear = page.locator("button[title*='设置'], button[aria-label*='设置'], button:has-text('⚙')").first();
  if (await gear.count()) {
    await gear.click(); await page.waitForTimeout(1000);
    await page.screenshot({ path: OUT + "/05-设置抽屉.png", fullPage: true });
    const drawerText = await page.evaluate(() => document.body.innerText);
    fs.writeFileSync(OUT + "/抽屉文本.txt", drawerText);
    for (const kw of ["线路", "语音", "模板", "飞书"]) {
      if (!drawerText.includes(kw)) issues.push("设置抽屉缺少关键词: " + kw);
    }
  } else issues.push("找不到设置抽屉按钮(⚙)");

  // 解析任务（本地无 LLM key 预期失败——验证报错文案是人话）
  await shotTab("任务池", "06-任务池回看.png");
  const paste = page.locator("textarea").first();
  if (await paste.count()) {
    await paste.fill("打给佛山燊辉智能，冯生 18925966706。并联机械臂：先测 1 台，800mm 皮带吸盘跟踪抓取，参考 SHZN-1600，问方案、样测和报价。");
    const parseBtn = page.getByRole("button", { name: /解析/ }).first();
    if (await parseBtn.count()) {
      await parseBtn.click(); await page.waitForTimeout(6000);
      await page.screenshot({ path: OUT + "/07-解析结果.png", fullPage: true });
      const t = await page.evaluate(() => document.body.innerText);
      fs.writeFileSync(OUT + "/解析结果文本.txt", t.slice(0, 4000));
    }
  }
  console.log("issues:", JSON.stringify(issues, null, 1));
  fs.writeFileSync(OUT + "/问题清单-走查原始.json", JSON.stringify(issues, null, 1));
  await b.close();
})();
// 追加：逐 tab + 抽屉走查（独立脚本段，用 _page 全局由前段产出时跳过）
