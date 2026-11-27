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
const rc = load("rental-compare", {});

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

// ===== 工作站租赁询价模板 =====
const rental = t.rentalTemplate;

test("租赁模板：话术由模板数据拼出，占位符全部替换，两档配置与四格问法都在", () => {
  assert.ok(t.builtinTemplates.includes(rental));
  const base = { ...t.emptyTask(rental), company: "星河设备租赁", contact: "李经理" };
  const text = t.instructions(base, rental);
  const left = text.match(/\{[a-z_]+\}/);
  assert.ok(!left, "残留占位符：" + (left || [""])[0]);
  for (const must of [
    "深圳市觅拓机器人科技有限公司的智能询价助手", "企业实体工作站租赁询价",
    "我们想租一台放在深圳现场用的工作站，计划用半年或一年", "请问贵司能做企业实体工作站租赁吗",
    "RTX 4070 12GB", "RTX 4090 24GB", "128GB 内存", "7.68TB 企业级 SATA 固态", "四口网卡", "系统盘是 2TB 还是 1TB",
    "签六个月，每月多少钱？六个月合计多少？", "签十二个月呢", "月付和一次付清有没有差价",
    "押金多少、什么时候退", "价格有效到哪天", "提前退租、续租怎么计费", "您手里现在有几台整机现货可以出租",
    "最早哪天发货？最早哪天能送到深圳现场", "是工作日还是自然日",
    "整机原厂保修总共几年", "多久能换一台同档备用机", "停机期间租金怎么算",
    "书面的配置报价单", "结果记「未接」", "只销售", "600 秒",
  ]) assert.ok(text.includes(must), "话术缺少：" + must);
  assert.equal(rental.steps.length, text.split("\n").filter((l) => /^\d+\. /.test(l)).length, "步骤数一致");
  assert.ok(!text.includes("生活垃圾") && !text.includes("借样") && !text.includes("把图纸"), "不带采购询价的场景文案");
  // 交付城市可改：填了就用填的，没填默认深圳
  const other = t.instructions({ ...base, city: "东莞" }, rental);
  assert.ok(other.includes("最早哪天能送到东莞现场") && !other.includes("送到深圳现场"));
  // 上次记录与首问进入提示词
  const again = t.instructions({ ...base, last_record: "上次说 4090 要调货", first_question: "书面报价出来没有" }, rental);
  assert.ok(again.includes("这家之前联系过：上次说 4090 要调货") && again.includes("书面报价出来没有，您方便讲讲吗"));
});

test("租赁模板：号码规则收座机和 400，采购模板仍只收手机号", () => {
  const task = { ...t.emptyTask(rental), company: "A", phone: "075525518069" };
  assert.deepEqual(t.validateTask(task, rental, { requirePhone: true }), []);
  assert.deepEqual(t.validateTask({ ...task, phone: "4006100909" }, rental, { requirePhone: true }), []);
  assert.deepEqual(t.validateTask({ ...task, phone: "13900000001" }, rental, { requirePhone: true }), []);
  assert.ok(t.validateTask({ ...task, phone: "12345" }, rental, { requirePhone: true }).some((e) => e.includes("电话")));
  // 12 位的座机不会被截成 11 位
  assert.equal(t.parseTask({ company: "A", phone: "0755-2551 8069" }, rental).phone, "075525518069");
  assert.equal(t.parseTask({ company: "A", phone: "400-610-0909" }, rental).phone, "4006100909");
  // 采购询价模板的规则没变
  assert.ok(t.validateTask({ ...t.emptyTask(inquiry), company: "A", phone: "075525518069" }, inquiry, { requirePhone: true }).includes("电话需为 11 位手机号"));
  // 解析提示词：租赁没有品类字段，就不给解析器塞品类列表
  const rp = t.parseTaskPrompt("x", rental);
  assert.ok(!rp.includes("品类只能从下面列表里选") && rp.includes("座机带区号"));
  assert.ok(t.parseTaskPrompt("x", inquiry).includes("品类只能从下面列表里选"));
});

test("租赁模板：固定清单合规、回传列对齐需求原件、租赁报价行不标报价阶段", () => {
  assert.equal(rental.fixedOutline, true);
  const o = outline.normalizeOutline(JSON.parse(JSON.stringify(rental.outline)));
  assert.deepEqual(o.questions.map((q) => q.id), ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8"]);
  const p = outline.parseOutlineProgress("R4[partial]: 两档各问六个月和十二个月的月租与合计 已得:低配半年每月900");
  assert.equal(p.length, 1);
  assert.equal(p[0].id, "R4");
  const rp = t.reportPrompt(rental);
  for (const k of ["tier", "term", "monthly_rent", "total_tax_included", "mandatory_fees", "deposit", "stock", "earliest_arrive", "count_rule", "warranty", "spare_machine", "evidence_level"]) assert.ok(rp.includes(`"${k}"`), "回传缺列 " + k);
  assert.ok(!rp.includes("quote_stage") && !rp.includes("borrow_test"), "不带采购询价的列");
  assert.ok(rp.includes("每条报价一行"), "模板专属的回传规则进了提示词");
  const cols = [...rental.report.callRecord, ...rental.report.products, ...rental.report.delivery, ...rental.report.followups].map((c) => c.key);
  assert.equal(new Set(cols).size, cols.length, "回传列 key 唯一");
  const raw = {
    summary: "对方报了低配半年价。", call_record: { result: "已沟通", lead_outcome: "能租" },
    products: [{ tier: "低配", term: "半年", monthly_rent: "每月 900 含税", total_tax_included: "5400 含税" }],
    delivery: { earliest_arrive: "付款后 3 天" }, followups: { contact_person: "李经理" },
  };
  const r = t.groundedReport(raw, rental, "低配的话半年每月九百，一共五千四，含税。");
  assert.equal(r.products.length, 1);
  assert.equal(r.products[0].monthly_rent, "每月 900 含税");
  assert.equal(t.quoteStageOf(r.products[0]), "", "租赁报价行没有报价阶段");
  assert.equal(t.quoteStageOf({ quote_stage: "", unit_price: "" }), "未报价", "采购行不受影响");
  // 示例里不能出现首轮名单的真实号码
  assert.ok(!JSON.stringify(rental.examples).includes("25518069") && !JSON.stringify(rental.examples).includes("13543262833"));
});

// ===== 比价：金额/天数解析 + 推荐值 =====
test("比价：从对方原话里读金额和到场天数", () => {
  assert.equal(rc.cnNumber("一千二"), 1200);
  assert.equal(rc.cnNumber("两万两千八"), 22800);
  assert.equal(rc.cnNumber("一万三千二"), 13200);
  assert.equal(rc.cnNumber("十二"), 12);
  assert.equal(rc.cnNumber("三"), 3);
  assert.equal(rc.cnNumber("一千二元"), null, "带单位的不算纯数字");
  assert.deepEqual(rc.parseAmount("22800元，含税，12个月"), { value: 22800, range: false });
  assert.deepEqual(rc.parseAmount("含税，12个月，合计5400元"), { value: 5400, range: false });
  assert.deepEqual(rc.parseAmount("5400 含税"), { value: 5400, range: false });
  assert.deepEqual(rc.parseAmount("每月900-1100元"), { value: 1100, range: true }, "区间取上限");
  assert.deepEqual(rc.parseAmount("运费 300 元，安装 200 元", "sum"), { value: 500, range: false }, "费用项相加");
  assert.deepEqual(rc.parseAmount("月付1200元，一次付清1100元"), { value: 1200, range: true }, "并列报价取最大并标记");
  assert.deepEqual(rc.parseAmount("含税，开13%专票，打九八折"), { value: 13, range: false }, "折扣不算金额");
  assert.deepEqual(rc.parseAmount("押金 2 个月租金"), null, "没写金额就是没有");
  assert.deepEqual(rc.parseAmount("一千二"), { value: 1200, range: false });
  assert.deepEqual(rc.parseAmount("1.2万"), { value: 12000, range: false });
  assert.equal(rc.parseAmount("面议"), null);
  assert.equal(rc.parseAmount(""), null);
  assert.deepEqual(rc.parseDays("付款第二天"), { days: 1, workday: false });
  assert.deepEqual(rc.parseDays("付款后 3 天"), { days: 3, workday: false });
  assert.deepEqual(rc.parseDays("当天"), { days: 0, workday: false });
  assert.deepEqual(rc.parseDays("次日送达"), { days: 1, workday: false });
  assert.deepEqual(rc.parseDays("2个工作日"), { days: 2, workday: true });
  assert.deepEqual(rc.parseDays("三个工作日"), { days: 3, workday: true });
  assert.equal(rc.parseDays("周五"), null, "说不出天数就不能拿来比");
  assert.equal(rc.parseDays("从付款当天开始算"), null, "「当天」只是起算点，不是当天到");
  assert.deepEqual(rc.parseDays("下单当天送达"), { days: 0, workday: false });
  // 到场天数 = 发货等待 + 在途：「收到全款后 2 个工作日内发货，发货后第二天到」是 3 天
  assert.deepEqual(rc.arriveDays("收到全款后2个工作日内发货", "发货后第二天送达现场", ""), { days: 3, workday: true });
  assert.deepEqual(rc.arriveDays("付款当天发货", "第二天到深圳现场", ""), { days: 1, workday: false });
  // 到场时间没单独说，起算条件里带了「第二天」：同样加上发货等待
  assert.deepEqual(rc.arriveDays("收到全款后2个工作日内发货", "", "从收到全款当天开始算工作日，第二天送达现场"), { days: 3, workday: true });
  assert.deepEqual(rc.arriveDays("", "", ""), null);
  assert.equal(rc.normalizeTier("高配"), "高配");
  assert.equal(rc.normalizeTier("4070 那档"), "低配");
  assert.equal(rc.normalizeTerm("十二个月"), "一年");
  assert.equal(rc.normalizeTerm("6个月"), "半年");
});

test("比价：按档位×租期分组算推荐值，对得上需求原件的示例", () => {
  const cell = (tier, term, total, stock, arrive) => ({
    summary: "x", call_record: { result: "已沟通", lead_outcome: "能租" },
    products: [{ tier, term, monthly_rent: "每月" + total / 6 + "元", total_tax_included: total + "元，含税", stock, evidence_level: "电话口报" }],
    delivery: { earliest_arrive: arrive }, followups: {},
  });
  // 需求原件「填写示例 · 假设低配租半年」：甲 6600 元、付款后 2 天 → 94.5；乙 6000 元、付款后 5 天 → 80.0
  const sessions = [
    { id: "a", created_at: "2026-11-27T10:00:00+08:00", template: { task: { company: "示例甲", phone: "13900000001" } }, report: cell("低配", "半年", 6600, "整机现货 1 台", "付款后 2 天") },
    { id: "b", template: { task: { company: "示例乙" } }, report: cell("低配", "半年", 6000, "需调货", "付款后 5 天") },
    { id: "c", template: { task: { company: "示例丙" } }, report: { call_record: { result: "未接", note: "无人接听，约明天上午回拨" }, products: [] } },
  ];
  const lines = rc.compareQuotes(sessions);
  const jia = lines.find((l) => l.supplier === "示例甲");
  const yi = lines.find((l) => l.supplier === "示例乙");
  assert.equal(jia.score, 94.5);
  assert.equal(yi.score, 80);
  assert.equal(jia.rank, 1);
  assert.ok(jia.verdict.includes("优先") && jia.verdict.includes("低配") && jia.verdict.includes("半年"));
  assert.ok(lines.find((l) => l.supplier === "示例丙").reason.includes("没有报价行"), "未接通的电话也留一行可追溯");
  // 忺项的行不参与比较
  const ding = rc.compareQuotes([{ id: "d", template: { task: { company: "示例丁" } }, report: { ...cell("高配", "一年", 20000, "有现货", "面议"), } }])[0];
  assert.equal(ding.eligible, false);
  assert.ok(ding.reason.includes("到场时间"));
  // 报的是不含税价：不能当含税总成本参与比较
  const noTax = rc.compareQuotes([{
    id: "f", template: { task: { company: "示例己" } },
    report: { ...cell("低配", "半年", 6300, "现货 5 台", "付款后 1 天"), products: [{ tier: "低配", term: "半年", total_tax_included: "6300元，不含税；含税加 6 个点", stock: "现货 5 台" }], delivery: { earliest_arrive: "付款后 1 天" } },
  }])[0];
  assert.equal(noTax.eligible, false);
  assert.ok(noTax.reason.includes("不含税"), noTax.reason);
  // 到货时间按报价行记：同一通电话里低配要现装（3 天）、高配有现货（1 天）
  const perRow = rc.compareQuotes([{
    id: "g", template: { task: { company: "示例庚" } },
    report: {
      summary: "x", call_record: { result: "已沟通" }, delivery: {}, followups: {},
      products: [
        { tier: "低配", term: "半年", total_tax_included: "7000元 含税", stock: "需现装，2 个工作日", earliest_arrive: "付款后 3 天" },
        { tier: "高配", term: "半年", total_tax_included: "14000元 含税", stock: "现货 1 台", earliest_arrive: "付款后 1 天" },
      ],
    },
  }]);
  assert.equal(perRow.find((l) => l.tier === "低配").arriveDays, 3);
  assert.equal(perRow.find((l) => l.tier === "高配").arriveDays, 1);
  // 同组只有一家合格：标「唯一可用报价」，不打相对分
  const only = rc.compareQuotes([{ id: "a", template: { task: { company: "示例甲" } }, report: cell("高配", "半年", 9000, "现货 2 台", "付款后 1 天") }])[0];
  assert.equal(only.verdict, "唯一可用报价");
  assert.equal(only.score, null);
  // 必付费用计入总成本，押金不计入
  const withFees = rc.compareQuotes([{
    id: "e", template: { task: { company: "示例戊" } },
    report: { ...cell("高配", "半年", 6000, "现货 1 台", "付款后 2 天"), products: [{ tier: "高配", term: "半年", total_tax_included: "6000元", mandatory_fees: "运费 300 元，安装 200 元", deposit: "押金 1000 元", stock: "现货 1 台" }], delivery: { earliest_arrive: "付款后 2 天" } },
  }])[0];
  assert.equal(withFees.totalCost, 6500);
  // CSV 带表头、能转义引号
  const csv = rc.toCsv(lines);
  assert.ok(csv.split("\r\n")[0].includes("供应商") && csv.split("\r\n")[0].includes("推荐值"));
  assert.equal(csv.split("\r\n").length, 4);
  const md = rc.toMarkdown(lines);
  assert.ok(md.includes("### 低配 · 半年") && md.includes("示例甲") && md.includes("没有报价的电话"));
});

for (const n of passed) console.log("ok  " + n);
console.log(`\n${passed.length} passed`);
