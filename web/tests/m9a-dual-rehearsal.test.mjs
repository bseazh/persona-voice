// M9-A：工作站租赁双档演练答词 + 一键场景文本回归。
import test from "node:test";
import assert from "node:assert/strict";

import { buildRehearsalScript } from "../lib/inquiry-v2/rehearsal.ts";

const dualTask = {
  call_task_id: "call_d1",
  parent_task_id: "task_d1",
  objective: "双档询价",
  buyer_identity: "测试助手",
  supplier: { supplier_id: "s1", name: "示例甲", phone: "13800000000" },
  guardrails: { allow_order_commitment: false, allow_budget_disclosure: false },
  subjects: [
    { id: "low_spec", label: "低配版 · RTX 4070 级塔式工作站", requirements: {} },
    { id: "high_spec", label: "高配版 · RTX 4090 级塔式工作站", requirements: {} },
  ],
  target_fields: [
    { id: "brand_agent_info", label: "品牌与代理商信息", scope: "supplier", priority: "required", order: 20 },
    { id: "stock_status", label: "两档现货情况", scope: "offer", priority: "required", order: 30 },
    { id: "delivery_time", label: "供货时间", scope: "offer", priority: "required", order: 40 },
    { id: "monthly_rent", label: "月租", scope: "offer", priority: "required", order: 50 },
    { id: "half_year_rent", label: "半年租", scope: "offer", priority: "required", order: 60 },
    { id: "annual_rent", label: "年租", scope: "offer", priority: "required", order: 70 },
    { id: "after_sales", label: "售后服务", scope: "offer", priority: "required", order: 80 },
  ],
};

test("双档工作站答词：品牌代理/现货/供货/两档三租/售后 + 押金运费钩子", () => {
  const { qas, hook } = buildRehearsalScript(dualTask);
  assert.equal(qas.length, 6);
  const text = qas.map((q) => `${q.field}｜${q.answer}`).join("\n");
  assert.ok(text.includes("代理商"), "品牌代理身份");
  assert.ok(text.includes("现货"), "现货情况");
  assert.ok(text.includes("深圳"), "供货到深圳");
  assert.ok(text.includes("低配版 · 月租/半年租/年租"));
  assert.ok(text.includes("高配版 · 月租/半年租/年租"));
  assert.ok(text.includes("1100") && text.includes("950"), "低配三价");
  assert.ok(text.includes("2100") && text.includes("1850"), "高配三价");
  assert.ok(text.includes("上门"), "上门售后");
  assert.ok(hook.includes("押金"), "钩子含押金");
  assert.ok(hook.includes("税点"), "钩子含开票加点");
});

test("非双档任务仍走通用 5 问模板", () => {
  const generic = {
    ...dualTask,
    subjects: [{ id: "cup", label: "咖啡纸杯", requirements: {} }],
    target_fields: dualTask.target_fields.filter((f) => f.id !== "half_year_rent"),
  };
  const { qas, hook } = buildRehearsalScript(generic);
  assert.equal(qas.length, 5);
  assert.ok(hook.includes("制版费"), "通用钩子不变");
});
