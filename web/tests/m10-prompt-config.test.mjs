// M10：话术配置台纯逻辑（预览渲染 / 默认配置 / 20KB 护栏）。
import test from "node:test";
import assert from "node:assert/strict";

import {
  checkCallTaskSize,
  defaultPromptConfigForTask,
  renderPromptPreview,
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
    { id: "stock_status", label: "两档现货", scope: "offer", priority: "required", order: 30, question_hint: "有整机现货吗？" },
    { id: "monthly_rent", label: "月租（两档）", scope: "offer", priority: "required", order: 40, question_hint: "月租多少钱？" },
    { id: "after_sales", label: "售后服务", scope: "offer", priority: "required", order: 80, question_hint: "售后怎么样？" },
  ],
};

test("默认配置：llm_driven + 开场模板含网站查到话术 + 8 项问题全勾选", () => {
  const cfg = defaultPromptConfigForTask(task);
  assert.equal(cfg.decision_mode, "llm_driven");
  assert.ok(cfg.opening_template.includes("在网站上查到您这边提供设备租赁"));
  assert.ok(cfg.opening_template.includes("{supplier_name}"));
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
  assert.ok(preview.includes("请问是「优易电脑租赁（深圳）有限公司」这边吗"), "占位符必须替换");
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
