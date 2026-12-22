import assert from "node:assert/strict";
import test from "node:test";

import {
  buyerFactEntriesForTemplate,
  describeWhitelistNumber,
  lineTypeBadge,
} from "../lib/inquiry-v2/phone-presets.ts";
import { defaultPromptConfigForTask } from "../lib/inquiry-v2/prompt-preview.ts";
import { buildDynamicRehearsalRows } from "../lib/inquiry-v2/rehearsal.ts";

test("describeWhitelistNumber labels approved PLC suppliers and line types", () => {
  const self = describeWhitelistNumber("19221659824");
  assert.equal(self.lineType, "self");
  assert.equal(lineTypeBadge(self.lineType), "预演自测");

  const mobile = describeWhitelistNumber("13802559061");
  assert.match(mobile.name, /显控/);
  assert.equal(mobile.lineType, "mobile");

  const hotline = describeWhitelistNumber("4007009997");
  assert.match(hotline.name, /英威腾/);
  assert.equal(hotline.lineType, "400");
});

test("buyerFactEntriesForTemplate omits rental-only labels for PLC template", () => {
  const entries = buyerFactEntriesForTemplate({
    company: "深圳市觅拓机器人科技有限公司",
    caller_surname: "何",
    call_reason: "新项目智能分选设备评估国产PLC替代，首批测试2到5台",
    usage: "智能分选设备测试单元",
    delivery_invoice: "需要开具 13% 增值税专票",
    wechat_remark: "觅拓PLC选型",
    followup_eta: "5分钟内",
  });
  const labels = entries.map((e) => e.label);
  assert.ok(labels.includes("买方公司"));
  assert.ok(labels.includes("联系人姓氏"));
  assert.ok(labels.includes("一句话来电原因"));
  assert.ok(labels.includes("用途与场景"));
  assert.ok(labels.includes("交付与开票"));
  assert.ok(labels.includes("加微信备注"));
  assert.ok(labels.includes("发资料时效"));
  assert.ok(!labels.includes("租期计划"));
});

test("defaultPromptConfigForTask prefers template opening_template over fallback", () => {
  const plcTask = {
    call_task_id: "plc_1",
    parent_task_id: "plc",
    objective: "PLC 替代询价",
    buyer_identity: "深圳市觅拓机器人科技有限公司",
    supplier: { supplier_id: "s1", name: "显控科技", phone: "13802559061" },
    subjects: [{ id: "plc_s7_1200_g2", label: "PLC" }],
    target_fields: [{ id: "unit_price", label: "价格", scope: "offer", priority: "required", order: 10 }],
    prompt_config: {
      decision_mode: "llm_driven",
      opening_template: "您好，我们是深圳市觅拓机器人科技有限公司，想咨询下国产 PLC 替代方案。",
    },
    guardrails: { allow_order_commitment: false, allow_budget_disclosure: false },
  };
  const cfg = defaultPromptConfigForTask(plcTask);
  assert.match(cfg.opening_template, /国产 PLC 替代方案/);
  assert.ok(!cfg.opening_template.includes("工作站"));
});

test("buildDynamicRehearsalRows derives questions from any template fields", () => {
  const rows = buildDynamicRehearsalRows([
    {
      id: "recommended_model",
      label: "推荐替代型号",
      priority: "required",
      question_hint: "您这边具体推荐哪款型号呢？",
      completion_hint: "记录具体型号",
    },
    {
      id: "written_quote_contact",
      label: "微信联系人",
      priority: "preferred",
    },
  ]);
  assert.equal(rows.length, 2);
  assert.equal(rows[0].question, "您这边具体推荐哪款型号呢？");
  assert.match(rows[0].sampleAnswer, /UH-1214C/);
  assert.equal(rows[1].priority, "preferred");
  assert.match(rows[1].question, /微信联系人/);
  assert.ok(rows[1].sampleAnswer.length > 0);
});
