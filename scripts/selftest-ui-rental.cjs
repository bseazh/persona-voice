// 工作站租赁询价 · 真实模型文字演练：选租赁模板 → 贴任务 → 解析 → 固定清单 → 文字演练（扮演供应商）→ 回传。
// 不拨任何真实电话。公司、人名、号码全部虚构。
// 前置：本地 dev server（端口 3000）已连本地库与模型。用法：node scripts/selftest-ui-rental.cjs
const path = require("path");
const { chromium } = require(path.join(__dirname, "..", "web", "node_modules", "playwright"));
const fs = require("fs");

const OUT = path.join(__dirname, "..", "BigApple输出", "询价工作台-自测", "rental");
const BASE = process.env.BASE || "http://127.0.0.1:3000";
const PW = process.env.LOCAL_PW || "local-test-password-32-chars-ok!!";
const TEMPLATE = process.env.TEMPLATE_TITLE || "询价任务 · 工作站租赁询价";
const TASK = process.env.TASK_TEXT ||
  "打给星河设备租赁，找企业租赁部的李经理，电话 0755-00000000。我们要租一台塔式工作站放在深圳现场，低配 4070、高配 4090 两档都要问，租半年和一年，问有没有整机现货、含税租金、多久能送到现场。";
// 供应商（虚构）：按环节依次回答；每句自带话题，AI 换个顺序问也能接上。
const SUPPLIER = (process.env.SUPPLIER_LINES || [
  "喂你好，这里是星河设备租赁，我姓李，是企业租赁这边的销售经理，配置和报价都归我管，您说。",
  "能做能做，我们企业实体工作站租赁做了好几年了。低配高配两档都能配，4070 和 4090 的机器我们都有。",
  "低配用的是七彩虹的 RTX 4070 战斧，12G 显存；高配是华硕的 RTX 4090 TUF，24G 显存。",
  "内存都是 128G，四条 32G 的 DDR5 5600，金士顿的。",
  "低配系统盘是三星 1TB 的 M.2 固态，另外一块 4TB 的希捷机械盘、一块 7.68TB 的三星企业级固态。高配的系统盘换成 2TB，其他一样。",
  "四口网卡是英特尔 X710，四个口都是万兆。电源低配 750 瓦、高配 1100 瓦，都是原装的。系统预装 Windows 11 专业版。",
  "低配的话，128G 内存和那块企业级固态要现装，整机现货没有，配件都有，装好大概两个工作日。",
  "高配我们仓库里有一台整机，是上个月客户退回来的，成色九成新。另外两台这个周五能调到。",
  "低配这套签六个月的话每月一千二，六个月合计七千二，这个是含税的。",
  "低配签十二个月有优惠，每月一千，一年合计一万二，也是含税。",
  "高配签六个月每月两千二，合计一万三千二，含税。",
  "高配十二个月每月一千九，合计两万两千八，含税。",
  "月付和一次付清有差别，一次付清的话整体打九八折。",
  "刚才报的都是含税价，可以开 13% 的增值税专用发票。",
  "押金低配一千、高配两千，租期结束机器验收没问题，七个工作日内原路退回。",
  "深圳市内免费送装，往返运费都不收；维保租期内免费，没有别的必付费用。",
  "低配是全新配件现场装机；高配那一台是九成新的退货机，外观没划痕。",
  "这个价格报给您以后 15 天内有效。",
  "提前退租的话，剩下租期的租金按三成收违约金；续租提前两周说一声，按原价续。",
  "低配装好之后，收到全款两个工作日内从深圳仓库发货；高配那台是现货，付款当天就能发。",
  "都是深圳本地，发货后第二天送到现场。",
  "从我们收到全款那天开始算，都是工作日；第二天是送到现场，不是发货。",
  "整机原厂保修三年，高配那台还剩两年四个月；低配是新装的，按装机日期算三年。",
  "加装的硬盘、网卡和内存是我们公司保，三年内坏了免费换新。",
  "租期内出了故障直接找我，工作日四小时内响应，深圳可以上门，一般第二天上门。",
  "修不好的话三个工作日内给您换一台同档备用机，维修和运输都是我们出，停机那几天不算租金。",
  "对对对，您复述得没错，就这样。",
  "可以，我今天下午把配置报价单发给您。加我微信吧，我微信号是 xinghe-liming，发您微信。",
  "好的，那回头联系，再见。",
].join("|")).split("|");

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const b = await chromium.launch({ headless: true });
  const page = await b.newPage({ viewport: { width: 1440, height: 900 } });
  const issues = [];
  page.on("pageerror", (e) => issues.push("JS 错误: " + e.message.slice(0, 200)));
  page.on("response", (r) => {
    // 登录前 /me 返回 401 是预期的未登录判定，不算问题
    if (r.url().includes("/api/consult/") && r.status() >= 400 && !(r.status() === 401 && r.url().endsWith("/me")))
      issues.push(r.status() + " " + r.url().replace(BASE, ""));
  });
  const shot = (name) => page.screenshot({ path: path.join(OUT, name + ".png"), fullPage: true });
  const readSession = (sid) => page.evaluate(async (id) => {
    const r = await fetch("/api/consult/session?id=" + id, { headers: { "x-consultation": "1" } });
    return r.ok ? r.json() : { error: r.status };
  }, sid);

  await page.goto(BASE + "/consult?step=fill", { waitUntil: "networkidle" });
  await page.waitForTimeout(700);
  if (await page.locator('input[type="password"]').count()) {
    await page.locator('input[type="password"]').fill(PW);
    await page.getByRole("button", { name: "登录", exact: true }).click();
  }
  await page.getByRole("heading", { name: "这通电话要问什么？" }).waitFor({ timeout: 20000 });
  await page.locator('select[aria-label="使用模板"]').selectOption({ label: TEMPLATE });
  await page.locator("textarea.cw-paste-input").fill(TASK);
  await shot("01-填写任务");
  await page.getByRole("button", { name: /解析任务/ }).click();
  await page.getByRole("heading", { name: "核对任务字段" }).waitFor({ timeout: 60000 });
  await page.waitForFunction(() => !document.body.innerText.includes("正在按这些字段生成问题清单"), null, { timeout: 30000 });
  await page.waitForTimeout(500);
  const fields = (await page.locator(".cw-form-grid").allInnerTexts()).join(" ｜ ");
  await shot("02-解析字段");
  console.log("解析字段：", fields.replace(/\s+/g, " ").slice(0, 400));

  await page.getByRole("button", { name: /下一步：问题清单/ }).click();
  await page.getByRole("heading", { name: "这通电话按这份清单问" }).waitFor({ timeout: 10000 });
  await shot("03-问题清单与红线");
  // 固定清单的目标写在输入框里（innerText 读不到输入框的值），所以从 input 取
  const goals = await page.locator(".cw-cols input").evaluateAll((els) => els.map((e) => e.value));
  const fixed = goals.includes("确认接电话的是这家公司负责配置报价的人") && goals.some((g) => g.includes("索要书面配置报价单"));
  console.log("固定清单：", fixed ? "是" : "否（可能是动态生成的清单）");
  if (await page.getByRole("button", { name: /重新生成/ }).count()) issues.push("固定清单的模板不应出现「重新生成」按钮");

  await page.getByRole("button", { name: /下一步：拨打电话/ }).click();
  await page.getByRole("heading", { name: "确认一下，然后开打" }).waitFor({ timeout: 10000 });
  await page.getByRole("tab", { name: "文字演练" }).click();
  await shot("04-拨打确认");
  await page.getByRole("button", { name: "开始文字演练" }).click();
  await page.locator(".cw-msg.ai").first().waitFor({ timeout: 60000 });
  console.log("AI 开场：", (await page.locator(".cw-msg.ai .cw-msg-bubble").first().innerText()).replace(/\n/g, " ").slice(0, 160));

  const box = page.locator("textarea.cw-grow");
  const viewBtn = page.getByRole("button", { name: /查看回传报告/ });
  const turns = [];
  for (const line of SUPPLIER) {
    if (await viewBtn.count()) break; // AI 已自然收尾，会话结束
    if (!(await box.count())) break;
    const before = await page.locator(".cw-msg.ai").count();
    await box.fill(line);
    await page.getByRole("button", { name: "发送" }).click();
    try {
      await page.waitForFunction((n) => document.querySelectorAll(".cw-msg.ai").length > n, before, { timeout: 60000 });
      const last = (await page.locator(".cw-msg.ai .cw-msg-bubble").last().innerText()).replace(/\n/g, " ");
      turns.push({ supplier: line, ai: last });
      console.log("对方：" + line.slice(0, 24) + "  →  AI：" + last.slice(0, 100));
    } catch {
      turns.push({ supplier: line, ai: "（没有等到 AI 回复）" });
      console.log("对方：" + line.slice(0, 24) + "  →  （没有等到 AI 回复）");
      break;
    }
  }
  await shot("05-对话");
  // AI 自己收尾后「查看回传报告」要过一两秒才出现：先等它，再决定要不要点结束（点了已结束的会话会得到 409）
  await viewBtn.waitFor({ timeout: 5000 }).catch(() => {});
  if (!(await viewBtn.count())) await page.getByRole("button", { name: /结束并生成回传/ }).click().catch(() => {});
  // 会话结束后停留在通话页，要点「查看回传报告」才会生成回传
  await viewBtn.waitFor({ timeout: 60000 });
  const id = new URL(page.url()).searchParams.get("id");
  await viewBtn.click();
  // 等回传真正生成完：轮询会话接口的 report_status，不拿页面上的「回传生成中」当信号
  let saved = null;
  for (let i = 0; i < 60 && id; i++) {
    await page.waitForTimeout(2000);
    saved = await readSession(id);
    if (saved?.report_status === "ready" || saved?.report_status === "failed" || saved?.error) break;
  }
  await page.waitForTimeout(800);
  await page.getByRole("tab", { name: "逐字稿与回传" }).click().catch(() => {});
  await page.waitForTimeout(500);
  await shot("06-回传");

  fs.writeFileSync(path.join(OUT, "turns.json"), JSON.stringify(turns, null, 1));
  if (!saved || saved.error) {
    console.log("会话：" + id + "｜读取回传失败", JSON.stringify(saved));
  } else {
    fs.writeFileSync(path.join(OUT, "session-" + id + ".json"), JSON.stringify(saved, null, 1));
    const ids = (saved.template?.outline?.questions || []).map((q) => q.id);
    console.log("会话：" + id + "｜清单题目 id：", JSON.stringify(ids), ids.join(",") === "R1,R2,R3,R4,R5,R6,R7,R8" ? "（固定清单）" : "（不是模板的固定清单）");
    console.log("回传状态：", saved.report_status);
    const report = saved.report;
    if (!report) {
      console.log("回传未生成");
    } else {
      const products = report.products || [];
      console.log("结果：" + report.call_record?.result + "｜报价行：" + products.length);
      for (const p of products) console.log("  报价行：", JSON.stringify({ tier: p.tier, term: p.term, monthly_rent: p.monthly_rent, total_tax_included: p.total_tax_included, deposit: p.deposit, stock: p.stock, evidence_level: p.evidence_level }));
      console.log("  概要：", report.summary);
      console.log("  通话记录：", JSON.stringify(report.call_record));
      console.log("  交付售后：", JSON.stringify(report.delivery));
      console.log("  后续动作：", JSON.stringify(report.followups));
      console.log("  限制：", report.limits);
    }
  }
  console.log("共 " + turns.length + " 轮对方发言");
  console.log("问题:", issues.length ? issues : "无");
  await b.close();
})();
