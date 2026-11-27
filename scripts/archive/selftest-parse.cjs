// 解析环节走查：任务池贴任务 → 点解析 → 截图 + 报错文案检查（本地无 LLM key 预期失败）
const path = require("path");
const { chromium } = require(path.join(__dirname, "..", "web", "node_modules", "playwright"));
const fs = require("fs");

const OUT = "/Users/Apple/Documents/Project/persona-voice/BigApple输出/询价工作台-自测";
const BASE = "http://127.0.0.1:3000";
const PW = "local-test-password-32-chars-ok!!";

(async () => {
  const b = await chromium.launch({ headless: true });
  const page = await b.newPage({ viewport: { width: 1440, height: 1000 } });
  await page.goto(BASE + "/consult", { waitUntil: "networkidle" });
  const pwInput = page.locator('input[type="password"]');
  if (await pwInput.count()) {
    await pwInput.fill(PW);
    await page.getByRole("button", { name: /登录/ }).click();
    await page.waitForTimeout(2500);
  }
  await page.locator("button, a", { hasText: "任务池" }).first().click();
  await page.waitForTimeout(800);
  const paste = page.locator("textarea").first();
  await paste.fill("打给佛山燊辉智能，冯生 18925966706。并联机械臂：先测 1 台，800mm 皮带吸盘跟踪抓取，参考 SHZN-1600，问方案、样测和报价。");
  await page.getByRole("button", { name: /解析/ }).first().click();
  await page.waitForTimeout(8000);
  await page.screenshot({ path: OUT + "/07-解析结果.png", fullPage: true });
  const t = await page.evaluate(() => document.body.innerText);
  fs.writeFileSync(OUT + "/解析结果文本.txt", t.slice(0, 5000));
  console.log("解析后页面文本片段:\n" + t.slice(0, 1200));
  await b.close();
})();
