// 模板层单测（无外部依赖）：transpile web/lib/{outline,templates}.ts 到 vm 沙箱后断言。
// 运行：node scripts/test-templates.cjs [repoRoot]
const fs = require("fs");
const path = require("path");
const assert = require("assert");
const root = process.argv[2] || process.cwd();
const ts = require(path.join(root, "web/node_modules/typescript"));
const vm = require("vm");

function load(name, deps) {
  const code = ts.transpileModule(fs.readFileSync(path.join(root, "web/lib", name + ".ts"), "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS },
  }).outputText;
  const ctx = { exports: {}, require: (id) => deps[id.replace("./", "")] };
  vm.runInNewContext(code, ctx);
  return ctx.exports;
}
const outline = load("outline", {});
const t = load("templates", { outline });

const passed = [];
const test = (name, fn) => { fn(); passed.push(name); };

const inquiry = t.inquiryTemplate;
const sample = `越海科技 张工 13800000000
品类：伺服电机
数量：首批 200 台，年 2000 台
要求：支持 48V，带刹车，交期 30 天内
备注：以前用过汇川，想比价`;

test("parseTask: 清洗字段（电话只留数字、品类不在列表则清空）", () => {
  const task = t.parseTask(
    { company: " 越海科技 ", phone: "138-0000-0000", category: "不存在的品类", quantity: 123, reference_models: ["A", "B"] },
    inquiry,
  );
  assert.equal(task.company, "越海科技");
  assert.equal(task.phone, "13800000000");
  assert.equal(task.category, "");
  assert.equal(task.reference_models, "A / B");
  assert.ok(t.emptyTask(inquiry).company === "");
  assert.throws(() => t.parseTask({ category: "伺服电机" }, inquiry), /公司名/);
});

test("parseTaskPrompt / outlinePrompt: 提示词含全部字段与品类列表", () => {
  const prompt = t.parseTaskPrompt("越海科技 伺服电机 200 台", inquiry);
  for (const f of inquiry.taskFields) assert.ok(prompt.includes(`"${f.key}"`), "缺字段 " + f.key);
  for (const c of inquiry.categories) assert.ok(prompt.includes(c));
});

test("validateTask: 必填缺失给出中文提示；电话需 11 位", () => {
  const task = { ...t.emptyTask(inquiry), company: "某公司", category: inquiry.categories[0], phone: "138" };
  const errors = t.validateTask(task, inquiry);
  assert.ok(errors.some((e) => e.includes("电话")));
  assert.ok(!errors.some((e) => e.includes("公司")));
  assert.deepEqual(t.validateTask({ ...task, phone: "13800000000", contact: "张工" }, inquiry), []);
});

test("instructions: 由模板数据拼装，占位符全部替换、带任务卡与品类提问卡", () => {
  const task = { ...t.emptyTask(inquiry), company: "越海科技", category: inquiry.categories[0], quantity: "首批 200 台", contact: "张工", channel: "微信", last_record: "上月报过价" };
  const text = t.instructions(task, inquiry);
  assert.ok(!/\{(company|category|org|persona|quantity|channel_rule|last_record_rule)\}/.test(text), "残留占位符");
  for (const must of ["越海科技", inquiry.categories[0], "数量：首批 200 台", "联系人：张工", "资料发至：微信", "这家之前联系过"]) assert.ok(text.includes(must), "缺少 " + must);
  assert.ok(text.includes(String(inquiry.limits.maxSeconds)), "带时长上限");
  assert.equal(inquiry.steps.length, text.split("\n").filter((l) => /^\d+\. /.test(l)).length, "步骤数一致");
  // 没填品类 → 先问主营；没填渠道 → 问渠道
  const bare = t.instructions({ ...t.emptyTask(inquiry), company: "A 公司" }, inquiry);
  assert.ok(bare.includes("品类未指定") && bare.includes("资料渠道没约定") && !bare.includes("这家之前联系过"));
  // 非询价模板回落到自由对话
  assert.equal(t.instructions({}, t.freeChatTemplate), t.freeChatInstructions());
});

const q = (goal, extra = {}) => ({ goal, ask_variants: ["问法一？", "问法二？"], followup: "追问", ...extra });

test("normalizeOutline: 4–8 题边界、id 去重、问法上限 3、「无」追问清空", () => {
  assert.throws(() => outline.normalizeOutline({ questions: [] }), /4–8/);
  assert.throws(() => outline.normalizeOutline({ questions: [q("a"), q("b"), q("c")] }), /4–8/);
  // 9 题裁剪保留前 8（降级优于整份失败）；4 题以下信息不足仍抛错
  const trimmed = outline.normalizeOutline({ questions: Array.from({ length: 9 }, (_, i) => q("问题" + i)) });
  assert.equal(trimmed.questions.length, 8);
  assert.throws(() => outline.normalizeOutline({ questions: Array.from({ length: 3 }, (_, i) => q("问题" + i)) }), /4–8/);
  assert.throws(() => outline.normalizeOutline({ questions: [q(""), q("b"), q("c"), q("d")] }), /缺少目标/);
  assert.throws(() => outline.normalizeOutline({ questions: [{ goal: "a" }, q("b"), q("c"), q("d")] }), /缺少问法/);
  const o = outline.normalizeOutline({
    wrapup: " 复述型号与交期 ",
    questions: [
      q("核实身份", { id: "S1" }),
      q("主营", { id: "S1" }), // 重复 id → 回落 Q2
      q("型号", { ask_variants: ["1", "2", "3", "4"] }),
      q("交期", { followup: "无" }),
    ],
  });
  assert.deepEqual(o.questions.map((x) => x.id), ["S1", "Q2", "Q3", "Q4"]);
  assert.equal(o.questions[2].ask_variants.length, 3);
  assert.equal(o.questions[3].followup, "");
  assert.equal(o.wrapup, "复述型号与交期");
  assert.ok(outline.outlineInstructions(o).includes("核实身份"));
});

const o = outline.normalizeOutline({
  questions: [q("主营品类", { id: "S1" }), q("规格型号", { id: "S2" }), q("价格", { id: "S3" }), q("交期", { id: "S4" })],
});

test("parseOutlineProgress: 匹配编排层 snapshot（含 已得: 证据）", () => {
  const snapshot = "S1[answered]: 主营品类 已得:主要做精密行星减速机\nS2[pending]: 规格型号\nS3[partial]: 价格 已得:批量价八折";
  const p = outline.parseOutlineProgress(snapshot);
  // 保持大纲原顺序，前端按清单顺序渲染
  assert.deepEqual(p.map((x) => x.id), ["S1", "S2", "S3"]);
  assert.deepEqual(p.map((x) => x.status), ["answered", "pending", "partial"]);
  assert.equal(p[2].evidence, "批量价八折");
  assert.equal(p[0].evidence, "主要做精密行星减速机");
  // 被截断/损坏的行直接忽略，不抛错
  const partial = outline.parseOutlineProgress(snapshot + "\nS4[ans");
  assert.equal(partial.length, 3);
  // 尚无编排层事件：整张大纲按 pending 展示
  assert.deepEqual(outline.pendingProgress(o).map((x) => [x.id, x.status]), [["S1", "pending"], ["S2", "pending"], ["S3", "pending"], ["S4", "pending"]]);
  assert.deepEqual(outline.pendingProgress(null), []);
});

test("groundedReport: 丢弃转录里没有原话依据的产品", () => {
  const raw = {
    summary: "对方介绍了 AB-115。",
    call_record: { result: "已沟通", note: "张工接听" },
    products: [
      { brand_model: "AB-115", key_params: "批量大", unit_price: "八折", evidence: "我们 AB-115 批量价八折" },
      { brand_model: "编造型号 X-9", unit_price: "1 元", evidence: "对方没说过这句" },
      { unit_price: "第二个没报型号的" }, // 没填型号：无法核验，保留
    ],
    delivery: "标准 30 天",
    followups: ["发规格书"],
  };
  const record = "我们是越海，ab 115 批量价八折，115系列，标准 30 天发货。";
  const r = t.groundedReport(raw, inquiry, record);
  assert.equal(r.products.length, 2);
  assert.equal(r.products[0].brand_model, "AB-115");
  assert.equal(r.products[0].unit_price, "八折");
  assert.ok(!("evidence" in r.products[0]), "非模板列被丢弃");
  assert.equal(r.call_record.result, "已沟通");
  assert.ok(r.limits.includes("已被过滤"));
  // 不传转录：不过滤
  assert.equal(t.groundedReport(raw, inquiry).products.length, 3);
  // 无效结果值回落
  assert.equal(t.groundedReport({ ...raw, call_record: { result: "随便写" } }, inquiry, record).call_record.result, "已沟通");
  assert.throws(() => t.groundedReport({ summary: "" }, inquiry, record));
});

test("customTemplate / findTemplate / templateFromStored 往返", () => {
  const o = outline.normalizeOutline({ questions: ["库存", "价格", "账期", "交期"].map((g) => q(g)) });
  const c = t.customTemplate(inquiry, "备件询价", o, { tone: "更干脆" });
  assert.ok(c.id.startsWith("custom:"));
  assert.equal(c.title, "备件询价");
  assert.equal(c.kind, "inquiry");
  assert.equal(c.limits.maxSeconds, inquiry.limits.maxSeconds, "继承基础模板的时长");
  assert.equal(c.persona.tone, "更干脆");
  assert.equal(t.findTemplate(t.inquiryId), inquiry);
  assert.throws(() => t.findTemplate("custom:nope"), /未知通话模板/);
  const back = t.templateFromStored(JSON.parse(JSON.stringify(c)));
  assert.equal(back.id, c.id);
  assert.equal(back.outline.questions.length, 4);
});

test("freeChatInstructions: 不带采购流程约束", () => {
  const s = t.freeChatInstructions();
  assert.ok(s.length > 50 && !s.includes("步骤 1"));
});

for (const n of passed) console.log("ok  " + n);
console.log(`\n${passed.length} passed`);
