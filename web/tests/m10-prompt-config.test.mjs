// M10：话术配置台纯逻辑（预览渲染 / 默认配置 / 20KB 护栏）。
import test from "node:test";
import assert from "node:assert/strict";

import {
  checkCallTaskSize,
  defaultPromptConfigForTask,
  loadStoredPromptConfig,
  promptConfigFingerprint,
  quickScreenCoreFieldIds,
  renderPromptPreview,
  serializePromptConfig,
  PROMPT_CALL_TASK_LIMIT_BYTES,
} from "../lib/inquiry-v2/prompt-preview.ts";

const task = {
  call_task_id: "call_d1",
  parent_task_id: "task_d1",
  objective: "获取企业塔式工作站租赁报价（低配版/高配版双档）",
  buyer_identity: "深圳觅拓机器人采购这边的",
  supplier: { supplier_id: "s1", name: "优易电脑租赁（深圳）有限公司", phone: "13800000000" },
  guardrails: { allow_order_commitment: false, allow_budget_disclosure: false },
  subjects: [{ id: "low_spec", label: "低配版", requirements: { gpu: "4070级" } }],
  target_fields: [
    { id: "rental_available", label: "实体工作站租赁能力", scope: "supplier", priority: "required", value_type: "boolean", order: 10, question_hint: "咱们这边工作站能租吗？" },
    { id: "stock_status", label: "两档现货", scope: "offer", priority: "required", order: 30, question_hint: "有整机现货吗？" },
    { id: "monthly_rent", label: "月租（两档）", scope: "offer", priority: "required", value_type: "currency", order: 40, question_hint: "月租多少钱？" },
    { id: "after_sales", label: "售后服务", scope: "offer", priority: "required", order: 80, question_hint: "售后怎么样？" },
  ],
};

test("默认配置：llm_driven + 开场模板含网站查到话术 + 8 项问题全勾选", () => {
  const cfg = defaultPromptConfigForTask(task);
  assert.equal(cfg.decision_mode, "llm_driven");
  assert.ok(cfg.opening_template.includes("工作站出租吗"));
  assert.ok(cfg.question_items.length >= 3);
  assert.ok(cfg.question_items.every((q) => q.enabled));
});

test("预览渲染：占位符替换 + 只出现勾选项 + 关闭项显式标记不要问", () => {
  const cfg = defaultPromptConfigForTask(task);
  cfg.question_items = cfg.question_items.map((q) =>
    q.id === "after_sales" ? { ...q, enabled: false } : q,
  );
  const preview = renderPromptPreview(task, cfg, {
    quantity: "低配 2 台 + 高配 1 台",
    usage: "机器人仿真与 AI 模型训练",
  });
  assert.ok(preview.includes("正给「优易电脑租赁（深圳）有限公司」打电话"), "供应商名必须渲染进系统提示");
  assert.ok(preview.includes("请问你们这边工作站出租吗"), "开场白必须渲染");
  assert.ok(preview.includes("月租（两档）"), "勾选项出现在清单");
  assert.ok(preview.includes("用户已关闭，不要问：售后服务"), "关闭项显式标记");
  assert.ok(!preview.includes("（参考问法：售后怎么样"), "关闭项不带参考问法");
  assert.ok(preview.includes("低配 2 台 + 高配 1 台"), "底牌卡进预览");
  assert.ok(preview.includes("严禁主动透露预算"), "红线保留");
});

test("20KB 护栏：正常配置通过，超长规则被拦截", () => {
  const cfg = defaultPromptConfigForTask(task);
  const smallCallTask = { ...task, prompt_config: cfg, buyer_facts: { quantity: "3台" } };
  assert.equal(checkCallTaskSize(smallCallTask), null);

  const huge = { ...smallCallTask };
  huge.prompt_config = {
    ...cfg,
    style_rules: [...cfg.style_rules, "很长".repeat(12000)],
  };
  const err = checkCallTaskSize(huge);
  assert.ok(err && err.includes("20KB"), "超限必须返回提示");
  assert.ok(JSON.stringify(smallCallTask).length <= PROMPT_CALL_TASK_LIMIT_BYTES);
});

test("去AI味默认规则：禁书面腔 + few-shot 好/坏对照 + 型号不带「级」", () => {
  const cfg = defaultPromptConfigForTask(task);
  const joined = cfg.style_rules.join("\n");
  assert.ok(joined.includes("不用书面腔和客服腔"));
  assert.ok(joined.includes("示例（只学语气和节奏，内容不照抄）"));
  assert.ok(joined.includes("❌『针对两档配置，烦请告知相应月租报价及其含税情况。』"));
  assert.ok(joined.includes("不要写成『四千零七十』"));
  assert.ok(joined.includes("4070 的"));
  assert.ok(!joined.includes("关键数字"));
});

test("quick_screen 预览：插入 30 秒初筛块，只留核心三问，其余标注留给微信", () => {
  const cfg = defaultPromptConfigForTask(task);
  const quickTask = { ...task, call_mode: "quick_screen" };
  assert.deepEqual(quickScreenCoreFieldIds(quickTask).sort(), ["monthly_rent", "rental_available"]);
  const preview = renderPromptPreview(quickTask, cfg);
  assert.ok(preview.includes("【本通模式：30 秒初筛 + 导流微信】"));
  assert.ok(preview.includes("①租不租 ②大概月租区间"));
  assert.ok(preview.includes("（参考问法：咱们这边工作站能租吗？）"), "核心问题保留");
  assert.ok(preview.includes("（参考问法：月租多少钱？）"), "核心问题保留");
  assert.ok(preview.includes("（初筛模式不问，留给微信跟进：售后服务）"));
  assert.ok(!preview.includes("（参考问法：有整机现货吗？"), "非核心不带参考问法");
  // full 模式不受影响
  const full = renderPromptPreview(task, cfg);
  assert.ok(!full.includes("初筛"));
  assert.ok(full.includes("（参考问法：有整机现货吗？）"));
});

test("话术 localStorage：基线指纹一致才沿用；基线变化 / 旧格式视为过期", () => {
  const base = defaultPromptConfigForTask(task);
  const edited = { ...base, opening_template: "喂，您好，打扰一下，想问个工作站租赁的事。" };
  const raw = serializePromptConfig(task, edited);
  const hit = loadStoredPromptConfig(task, raw);
  assert.equal(hit.fromStorage, true);
  assert.equal(hit.stale, false);
  assert.equal(hit.cfg.opening_template, edited.opening_template);

  // profile 话术更新（任务默认变了）→ 旧存档失效，回退任务默认
  const updatedTask = {
    ...task,
    prompt_config: { ...base, opening_template: "新上线的默认开场" },
  };
  const stale = loadStoredPromptConfig(updatedTask, raw);
  assert.equal(stale.stale, true);
  assert.equal(stale.fromStorage, false);
  assert.equal(stale.cfg.opening_template, "新上线的默认开场");
  assert.notEqual(promptConfigFingerprint(updatedTask), promptConfigFingerprint(task));

  // M10 旧格式（裸对象）→ 同样失效
  const legacy = loadStoredPromptConfig(task, JSON.stringify(edited));
  assert.equal(legacy.stale, true);
  assert.equal(legacy.cfg.opening_template, base.opening_template);

  // 无存档 / 坏 JSON
  assert.equal(loadStoredPromptConfig(task, null).fromStorage, false);
  assert.equal(loadStoredPromptConfig(task, "{not json").stale, true);
});
