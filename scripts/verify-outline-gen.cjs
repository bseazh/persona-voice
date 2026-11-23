// 服务器端真实生成验收：读 .env → transpile outline.ts/templates.ts → qwen-flash 生成 → 校验 → 渲染
const fs = require("fs");
const path = require("path");
const root = process.argv[2] || process.cwd();
const ts = require(path.join(root, "web/node_modules/typescript"));
const vm = require("vm");

function load(name, deps) {
  const code = ts.transpileModule(
    fs.readFileSync(path.join(root, "web/lib", name + ".ts"), "utf8"),
    { compilerOptions: { module: ts.ModuleKind.CommonJS } },
  ).outputText;
  const ctx = { exports: {}, require: (id) => deps[id.replace("./", "")] };
  vm.runInNewContext(code, ctx);
  return ctx.exports;
}
const o = load("outline", {});
const p = load("templates", { outline: o });
const inquiry = p.inquiryTemplate;

const env = {};
for (const line of fs.readFileSync(path.join(root, ".env"), "utf8").split("\n")) {
  const m = line.match(/^([A-Z_]+)=(.*)$/);
  if (m) env[m[1]] = m[2];
}
const task = p.parseTask(
  { company: "大纲验收供应商", category: inquiry.categories[0], quantity: "首单 60 台，年框 200-300 台", context: "两班 16 小时，粉尘渗滤液", requirements: "压交期（标准 45 天希望 30 天）；关注密封与寿命" },
  inquiry,
);

(async () => {
  const t0 = Date.now();
  try {
    const r = await fetch(env.DEEPSEEK_BASE_URL.replace(/\/$/, "") + "/chat/completions", {
      method: "POST",
      headers: { Authorization: "Bearer " + env.DEEPSEEK_API_KEY, "Content-Type": "application/json" },
      body: JSON.stringify({
        model: env.LLM_MODEL || "qwen-flash",
        response_format: { type: "json_object" },
        temperature: 0.3,
        max_tokens: 2000,
        messages: [
          { role: "system", content: "你是采购电话的问题设计师，只输出 JSON。" },
          { role: "user", content: p.outlinePrompt(task, inquiry) },
        ],
      }),
    });
    const data = await r.json();
    const content = JSON.parse(data.choices[0].message.content);
    const outline = o.normalizeOutline(content);
    console.log("[3] 生成题数=" + outline.questions.length + " 耗时=" + (Date.now() - t0) + "ms usage=" + JSON.stringify(data.usage));
    for (const q of outline.questions) console.log("   " + q.id + " " + q.goal + " | 问法x" + q.ask_variants.length);
    console.log("[4] 渲染片段: " + o.outlineInstructions(outline).split("\n").slice(0, 3).join(" / ").slice(0, 160));
  } catch (e) {
    console.log("[3] 生成失败: " + e.message);
    process.exit(1);
  }
})();
