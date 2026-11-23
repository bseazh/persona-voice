// 服务器验收：用任务书首批 3 通的真实任务原文，走「LLM 解析→任务卡→大纲 prompt」全链
const fs = require("fs");
const path = require("path");
const root = process.argv[2] || process.cwd();
const ts = require(path.join(root, "web/node_modules/typescript"));
const vm = require("vm");
const code = ts.transpileModule(fs.readFileSync(path.join(root, "web/lib/inquiry.ts"), "utf8"),
  { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const ctx = { exports: {} };
vm.runInNewContext(code, ctx);
const q = ctx.exports;
const env = {};
for (const line of fs.readFileSync(path.join(root, ".env"), "utf8").split("\n")) {
  const m = line.match(/^([A-Z_]+)=(.*)$/);
  if (m) env[m[1]] = m[2];
}
const TASKS = [
  "打给佛山燊辉智能，冯生 18925966706。并联机械臂：先测 1 台，在约 800mm 宽皮带上做吸盘跟踪抓取，参考型号 SHZN-1600，问跟踪抓取方案、样测和报价。",
  "鼎达信 17722657299（先核实公司与对接人）。真空与阀：做四吸盘测试，问能否根据来料提供吸盘和真空发生器样件。",
  "东莞时海 13686075838（先核实公司与产品；厂名另有东海时海写法，请其报全称）。直线模组：做往复取放测试，问能否按有效行程和负载选直线模组。",
];
(async () => {
  const t0 = Date.now();
  for (const text of TASKS) {
    try {
      const r = await fetch(env.DEEPSEEK_BASE_URL.replace(/\/$/, "") + "/chat/completions", {
        method: "POST",
        headers: { Authorization: "Bearer " + env.DEEPSEEK_API_KEY, "Content-Type": "application/json" },
        body: JSON.stringify({
          model: env.LLM_MODEL || "qwen-flash",
          response_format: { type: "json_object" },
          temperature: 0.2,
          max_tokens: 800,
          messages: [
            { role: "system", content: "你是电话任务解析器，只输出 JSON。" },
            { role: "user", content: q.parseInquiryTaskPrompt(text) },
          ],
        }),
      });
      const data = await r.json();
      const task = q.parseInquiryTask(JSON.parse(data.choices[0].message.content));
      const card = q.inquiryCards[task.category];
      console.log(`✓ ${task.company} | ${task.contact || "-"} | ${task.phone} | ${task.category}${card ? "(卡OK)" : "(无卡!)"} | 备注:${task.phone_note || "无"}`);
      const ins = q.inquiryInstructions(task);
      const outlineOk = ins.includes(task.company) && (card ? ins.includes(card.questions[0].slice(0, 10)) : true) && ins.includes("8 步通话流程");
      console.log(`  instructions=${ins.length}字 8步+公司+卡注入=${outlineOk ? "PASS" : "FAIL"}`);
    } catch (e) {
      console.log("✗ 解析失败:", e.message);
      process.exit(1);
    }
  }
  console.log("总耗时", Date.now() - t0, "ms");
})();
