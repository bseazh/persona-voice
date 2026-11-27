// 新版工作台走查：按业务线走完六步并截图（桌面 + 手机宽度），记录控制台错误。
// 前置：本地 dev server（端口 3000）已连本地库与模型。用法：node scripts/selftest-ui-v2.cjs
const path = require("path");
const { chromium } = require(path.join(__dirname, "..", "web", "node_modules", "playwright"));
const fs = require("fs");

const OUT = path.join(__dirname, "..", "BigApple输出", "询价工作台-自测", "v2");
const BASE = process.env.BASE || "http://127.0.0.1:3000";
const PW = process.env.LOCAL_PW || "local-test-password-32-chars-ok!!";

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const b = await chromium.launch({ headless: true });
  // 桌面用高视口：页面在内部滚动容器里，普通整页截图截不到下半部分。
  const page = await b.newPage({ viewport: { width: 1440, height: 1500 } });
  const issues = [];
  page.on("pageerror", (e) => issues.push("JS 错误: " + e.message.slice(0, 160)));
  page.on("console", (m) => { if (m.type() === "error" && !/favicon|404/.test(m.text())) issues.push("console 错误: " + m.text().slice(0, 160)); });
  const shot = async (name) => { await page.waitForTimeout(450); await page.screenshot({ path: path.join(OUT, name + ".png"), fullPage: true }); console.log("截图", name); };
  const rail = (name) => page.locator('nav[aria-label="询价流程"] button', { hasText: name });

  await page.goto(BASE + "/consult", { waitUntil: "networkidle" });
  await page.waitForTimeout(800);
  await shot("00-登录");
  await page.locator('input[type="password"]').fill(PW);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.getByRole("heading", { name: "这通电话要问什么？" }).waitFor({ timeout: 20000 });
  await page.waitForTimeout(2500);
  await shot("01-填写任务");

  await page.getByRole("button", { name: "信息齐全" }).click();
  await page.getByRole("button", { name: /解析任务/ }).click();
  await page.getByRole("heading", { name: "核对任务字段" }).waitFor({ timeout: 60000 });
  // 等清单生成完成（「正在按这些字段生成问题清单」消失）
  await page.waitForFunction(() => !document.body.innerText.includes("正在按这些字段生成问题清单"), null, { timeout: 60000 }).catch(() => issues.push("清单生成提示 60s 内未消失"));
  await shot("02-解析字段");

  await page.getByRole("button", { name: /下一步：问题清单/ }).click();
  await page.getByRole("heading", { name: "这通电话按这份清单问" }).waitFor({ timeout: 10000 });
  await shot("03-问题清单与红线");

  await page.getByRole("button", { name: /下一步：拨打电话/ }).click();
  await page.getByRole("heading", { name: "确认一下，然后开打" }).waitFor({ timeout: 10000 });
  await shot("04-拨打确认");
  await page.getByRole("tab", { name: "文字演练" }).click();
  await shot("04b-拨打确认-文字演练");

  await rail("任务池").click();
  await page.getByRole("heading", { name: /任务池：所有任务和结果在一处/ }).waitFor({ timeout: 10000 });
  await shot("05-任务池");

  await rail("逐字稿与回传").click();
  await page.getByRole("heading", { name: "逐字稿与回传", exact: true }).waitFor({ timeout: 10000 });
  await shot("06-逐字稿与回传");

  await page.getByRole("button", { name: "设置", exact: true }).click();
  await page.getByRole("dialog", { name: "设置" }).waitFor({ timeout: 5000 });
  await shot("07-设置-线路");
  await page.getByRole("tab", { name: "语音", exact: true }).click();
  await shot("08-设置-语音");
  await page.keyboard.press("Escape");

  // 手机宽度
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(BASE + "/consult?step=fill", { waitUntil: "networkidle" });
  await shot("m1-填写任务");
  await page.goto(BASE + "/consult?step=pool", { waitUntil: "networkidle" });
  await shot("m5-任务池");
  await page.goto(BASE + "/consult?step=report", { waitUntil: "networkidle" });
  await shot("m6-回传");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  if (overflow > 2) issues.push("手机宽度横向溢出 " + overflow + "px");

  console.log("问题:", issues.length ? issues : "无");
  fs.writeFileSync(path.join(OUT, "issues.json"), JSON.stringify(issues, null, 1));
  await b.close();
})();
