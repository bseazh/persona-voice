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

test("validateTask: 公司必填；电话只有真实拨号才必填；品类可以留空", () => {
  const base = { ...t.emptyTask(inquiry), company: "只有名字的公司", phone: "13900000001" };
  // 「只有公司名和电话」的脏任务：演练不需要号码也不需要品类，真实拨打需要号码
  assert.deepEqual(t.validateTask({ ...base, phone: "" }, inquiry, { requirePhone: false }), []);
  assert.deepEqual(t.validateTask(base, inquiry, { requirePhone: true }), []);
  assert.ok(t.validateTask({ ...base, phone: "" }, inquiry, { requirePhone: true }).some((e) => e.includes("电话")));
  assert.ok(t.validateTask({ ...base, phone: "" }, inquiry).some((e) => e.includes("电话")), "默认仍要求号码");
  assert.ok(t.validateTask({ ...base, company: "" }, inquiry, { requirePhone: false }).some((e) => e.includes("公司")));
  // 品类留空合法，但写了就必须在 11 类里
  assert.ok(t.validateTask({ ...base, category: "不存在的品类" }, inquiry, { requirePhone: false }).some((e) => e.includes("品类")));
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

test("全流程规则：标准/定制、借样与带料、加微信、看图后报价都进入提示词与回传列", () => {
  const text = t.instructions({ ...t.emptyTask(inquiry), company: "某公司", category: "相机与照明", quantity: "1台" }, inquiry);
  for (const must of ["标准款还是定制款", "借样或寄样", "带料到贵司场地测试", "初步单价范围", "需看图纸后详细报价", "加您微信", "样机到货", "售后规则", "结果记「错号」", "600 秒", "买1台含税大概什么价位"]) {
    assert.ok(text.includes(must), "提示词缺少：" + must);
  }
  // 红线以「短标题 + 完整规则」存放；规则进提示词，旧的自定义模板若仍是字符串也兼容
  for (const r of inquiry.redlines) assert.ok(r.title && text.includes(r.rule), "红线规则未进提示词：" + r.title);
  const legacy = { ...inquiry, redlines: ["旧格式红线"] };
  assert.ok(t.instructions({ ...t.emptyTask(inquiry), company: "A" }, legacy).includes("旧格式红线"));
  // 回传列覆盖新规则，且导出用的 key 唯一
  const cols = [...inquiry.report.callRecord, ...inquiry.report.products, ...inquiry.report.delivery, ...inquiry.report.followups].map((c) => c.key);
  for (const k of ["supplier_verified", "std_or_custom", "quote_stage", "borrow_test", "onsite_test", "sample_lead_time", "wechat", "wechat_id", "materials_to_send"]) assert.ok(cols.includes(k), "回传缺列 " + k);
  assert.equal(new Set(cols).size, cols.length, "回传列 key 重复");
  // 没填数量时不留下残缺的「买」字
  assert.ok(!/\{quantity\}|买含税/.test(t.instructions({ ...t.emptyTask(inquiry), company: "A" }, inquiry)));
  // 清单提示词要求覆盖这些必问点
  const op = t.outlinePrompt({ ...t.emptyTask(inquiry), company: "A", category: "相机与照明" }, inquiry);
  for (const must of ["标准款还是定制款", "带料到贵司场地测试", "初步单价范围", "样机多久到货"]) assert.ok(op.includes(must), "清单提示词缺少：" + must);
});

test("groundedReport: 新增列按原话透传，没聊到留空", () => {
  const raw = {
    summary: "对方只给了范围，约定微信发图纸。",
    call_record: { result: "已沟通", supplier_verified: "自述是该公司相机产品线销售，姓李", note: "" },
    products: [{ category: "相机与照明", brand_model: "MV-CL083", std_or_custom: "标准款", quote_stage: "需看图纸后详细报价", unit_price: "初步范围 2 到 3 万" }],
    delivery: { borrow_test: "可以借测两周", onsite_test: "", sample_lead_time: "" },
    followups: { wechat: "对方提出加微信，已约定", wechat_id: "", materials_to_send: "CAD 图纸、需求样式" },
  };
  const r = t.groundedReport(raw, inquiry, "我们是卖相机的，mv cl083 是标准款，可以借测两周，初步范围 2 到 3 万，加个微信你把 cad 图纸发我");
  assert.equal(r.products.length, 1);
  assert.equal(r.products[0].quote_stage, "需看图纸后详细报价");
  assert.equal(r.products[0].unit_price, "初步范围 2 到 3 万", "区间保持原话，不被改写成确定价");
  assert.equal(r.call_record.supplier_verified.startsWith("自述是"), true);
  assert.equal(r.delivery.borrow_test, "可以借测两周");
  assert.equal(r.delivery.onsite_test, "");
  assert.equal(r.followups.wechat_id, "", "对方没报微信号就留空");
  assert.equal(r.followups.materials_to_send, "CAD 图纸、需求样式");
});

test("freeChatInstructions: 不带采购流程约束", () => {
  const s = t.freeChatInstructions();
  assert.ok(s.length > 50 && !s.includes("步骤 1"));
});

for (const n of passed) console.log("ok  " + n);
console.log(`\n${passed.length} passed`);
