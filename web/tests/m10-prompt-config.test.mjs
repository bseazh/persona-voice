// M10：话术配置台纯逻辑（默认配置 / 20KB 护栏 / 指纹失效）。
// buyer-talk 4.10（M6）：预览改由后端同一份代码渲染（driver `prompt-preview`，
// 由 tests/inquiry/test_prompt_preview_parity.py 钉 B8）；可配置项只剩开场句。
import test from "node:test";
import assert from "node:assert/strict";

import {
  checkCallTaskSize,
  defaultPromptConfigForTask,
  loadStoredPromptConfig,
  promptConfigFingerprint,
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

test("默认配置：llm_driven + 默认开场模板；不再含问题清单/风格/边界字段", () => {
  const cfg = defaultPromptConfigForTask(task);
  assert.equal(cfg.decision_mode, "llm_driven");
  assert.ok(cfg.opening_template.includes("工作站出租吗"));
  assert.equal(cfg.style_rules, undefined);
  assert.equal(cfg.contingency_rules, undefined);
  assert.equal(cfg.question_items, undefined);
});

test("20KB 护栏：正常配置通过，超大 task 被拦截", () => {
  const smallCallTask = { ...task, prompt_config: defaultPromptConfigForTask(task) };
  assert.equal(checkCallTaskSize(smallCallTask), null);
  const bigCallTask = {
    ...task,
    prompt_config: { ...defaultPromptConfigForTask(task), opening_template: "很".repeat(30000) },
  };
  const err = checkCallTaskSize(bigCallTask);
  assert.ok(err && err.includes("20KB"), "超限必须返回提示");
  assert.ok(JSON.stringify(smallCallTask).length <= PROMPT_CALL_TASK_LIMIT_BYTES);
});

test("指纹失效：任务默认话术更新后，浏览器里的旧话术被弃用", () => {
  const base = serializePromptConfig(task, defaultPromptConfigForTask(task));
  const stored = loadStoredPromptConfig(task, base);
  assert.ok(stored && !stored.stale, "同版本话术应可用");
  assert.equal(stored.cfg.opening_template.includes("工作站出租吗"), true);
  // 任务侧默认话术变了 → 指纹对不上 → stale
  const changedTask = { ...task, prompt_config: { opening_template: "喂，出租工作站吗？" } };
  const stale = loadStoredPromptConfig(changedTask, base);
  assert.ok(stale.stale, "默认话术更新后旧存档必须判 stale");
});

test("serialize 往返：存取后的配置内容一致", () => {
  const cfg = { ...defaultPromptConfigForTask(task), opening_template: "自定义开场" };
  const raw = serializePromptConfig(task, cfg);
  const back = loadStoredPromptConfig(task, raw);
  assert.equal(back.cfg.opening_template, "自定义开场");
});
