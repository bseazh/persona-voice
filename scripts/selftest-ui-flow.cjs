// 用真实模型在本地走一遍「文字演练」：贴任务 → 解析 → 清单 → 开始文字演练 → 扮演供应商对话 → 结束 → 回传。
// 产出的会话留在本地库里，供页面截图与飞书同步脚本联调。不拨任何真实电话。
const path = require("path");
const { chromium } = require(path.join(__dirname, "..", "web", "node_modules", "playwright"));
const BASE = process.env.BASE || "http://127.0.0.1:3000";
const PW = process.env.LOCAL_PW || "local-test-password-32-chars-ok!!";
const TASK = process.env.TASK_TEXT || "打给华辰传动，张工 13900000001。并联机械臂：先测 1 台，800mm 宽皮带做吸盘跟踪抓取，参考 SHZN-1600，问方案、样测和报价。";
const SUPPLIER = (process.env.SUPPLIER_LINES || [
  "喂你好，我是华辰传动的销售张工，您说。",
  "吸盘跟踪抓取是吧，我们 SHZN-1600 可以做，这款是标准款。",
  "抓取范围一米六乘一米六，带上吸具还能带五公斤，每分钟能抓九十次左右。",
  "借测可以，寄样押金三千，两周内还；你们带料来我们厂里测也行。样机一般二十五天到货。",
  "准确价得看你们图纸才好报，先给个范围吧，含税大概四万五到五万二。",
  "质保一年，远程支持免费，上门另算。加个微信吧，你们把 CAD 图纸发我，我核准确价。",
  "行，就这样，回头微信发您报价单。",
  "好的再见。",
].join("|")).split("|");

(async () => {
  const b = await chromium.launch({ headless: true });
  const page = await b.newPage({ viewport: { width: 1440, height: 900 } });
  const issues = [];
  page.on("pageerror", (e) => issues.push("JS 错误: " + e.message.slice(0, 200)));
  page.on("response", async (r) => { if (r.url().includes("/api/consult/") && r.status() >= 400) issues.push(r.status() + " " + r.url().replace(BASE, "")); });
  await page.goto(BASE + "/consult?step=fill", { waitUntil: "networkidle" });
  await page.waitForTimeout(700);
  if (await page.locator('input[type="password"]').count()) {
    await page.locator('input[type="password"]').fill(PW);
    await page.getByRole("button", { name: "登录", exact: true }).click();
  }
  await page.getByRole("heading", { name: "这通电话要问什么？" }).waitFor({ timeout: 20000 });
  await page.locator("textarea.cw-paste-input").fill(TASK);
  await page.getByRole("button", { name: /解析任务/ }).click();
  await page.getByRole("heading", { name: "核对任务字段" }).waitFor({ timeout: 60000 });
  await page.waitForFunction(() => !document.body.innerText.includes("正在按这些字段生成问题清单"), null, { timeout: 60000 });
  await page.getByRole("button", { name: /下一步：问题清单/ }).click();
  await page.getByRole("button", { name: /下一步：拨打电话/ }).click();
  await page.getByRole("tab", { name: "文字演练" }).click();
  await page.getByRole("button", { name: "开始文字演练" }).click();
  await page.locator(".cw-msg.ai").first().waitFor({ timeout: 60000 });
  console.log("AI 开场：", (await page.locator(".cw-msg.ai .cw-msg-bubble").first().innerText()).slice(0, 120));
  const box = page.locator("textarea.cw-grow");
  for (const line of SUPPLIER) {
    const before = await page.locator(".cw-msg.ai").count();
    await box.fill(line);
    await page.getByRole("button", { name: "发送" }).click();
    await page.waitForFunction((n) => document.querySelectorAll(".cw-msg.ai").length > n, before, { timeout: 60000 });
    const last = page.locator(".cw-msg.ai .cw-msg-bubble").last();
    console.log("对方：" + line.slice(0, 26) + "  →  AI：" + (await last.innerText()).replace(/\n/g, " ").slice(0, 90));
  }
  // 通话已由 AI 收尾（或点结束）
  if (await page.getByRole("button", { name: /结束并生成回传/ }).count()) await page.getByRole("button", { name: /结束并生成回传/ }).click();
  await page.getByRole("button", { name: /查看回传报告/ }).waitFor({ timeout: 60000 });
  const id = new URL(page.url()).searchParams.get("id");
  await page.getByRole("button", { name: /查看回传报告/ }).click();
  await page.waitForFunction(() => !document.body.innerText.includes("正在整理这通电话的回传"), null, { timeout: 60000 });
  await page.waitForTimeout(800);
  await page.screenshot({ path: path.join(__dirname, "..", "BigApple输出/询价工作台-自测/v2/flow-回传.png"), fullPage: true });
  await page.getByRole("tab", { name: "逐字稿" }).click();
  await page.waitForTimeout(500);
  await page.screenshot({ path: path.join(__dirname, "..", "BigApple输出/询价工作台-自测/v2/flow-逐字稿.png"), fullPage: true });
  console.log("会话：" + id);
  console.log("问题:", issues.length ? issues : "无");
  await b.close();
})();
