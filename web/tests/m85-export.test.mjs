// M8.5 前端纯逻辑回归：导出格式化 / 演练答词卡 / 防串台默认供应商 / 目标徽章。
// 运行：node --test web/tests/*.test.mjs（CI 第 3b 步）
import test from "node:test";
import assert from "node:assert/strict";

import {
  buildInquiryReportMarkdown,
  buildSummaryText,
  buildTranscriptMarkdown,
} from "../lib/inquiry-v2/report-export.ts";
import {
  REHEARSAL_PHONE,
  REHEARSAL_SUPPLIER_ID,
  buildRehearsalScript,
  ensureRehearsalSupplier,
  goalStatusBadge,
  rehearsalSupplierName,
} from "../lib/inquiry-v2/rehearsal.ts";

const result = (over = {}) => ({
  call_task_id: "call_1",
  parent_task_id: "task_1",
  supplier_id: "s1",
  supplier_name: "示例甲供应商",
  channel: "l3_sip_phone",
  business_match: "matched",
  hangup_reason: "normal_completion",
  duration_seconds: 120,
  turn_count: 8,
  offers: [
    {
      offer_id: "low",
      is_alternative: false,
      subject_label: "低配 · RTX 4070",
      term_months: 6,
      monthly_rent: 1000,
      total_tax_included: 6000,
      mandatory_extra_fees: 0,
      refundable_deposit: 1000,
      tax_included: true,
      stock_status: "in_stock",
      lead_time_days: 2,
      after_sales: "质保一年",
      evidence_quotes: ["半年1000一个月含税"],
    },
  ],
  followup_required: false,
  followup_reason: null,
  transcript: [
    { turn_id: 1, speaker: "agent", text: "您好，想了解工作站租赁。" },
    { turn_id: 2, speaker: "supplier", text: "可以，半年1000一个月含税，另外另收200管理费。" },
  ],
  ...over,
});

const intakeLike = {
  spec: {
    task_id: "task_1",
    task_revision: 2,
    objective: "租工作站",
    subjects: [{ id: "low", label: "低配 4070", requirements: { cpu: "i9" } }],
    target_fields: [{ id: "monthly_price", label: "月租金" }],
    constraints: {},
  },
};

const taskLike = {
  call_task_id: "call_1",
  parent_task_id: "task_1",
  objective: "询价",
  buyer_identity: "测试助手",
  supplier: { supplier_id: "s1", name: "示例甲", phone: "13800000000" },
  guardrails: { allow_order_commitment: false, allow_budget_disclosure: false },
  subjects: [{ id: "low", label: "低配 · RTX 4070", requirements: {} }],
  target_fields: [
    { id: "monthly_price", label: "月租金", scope: "offer", priority: "required", order: 1 },
    { id: "lead_time", label: "交期", scope: "offer", priority: "required", order: 2 },
    { id: "invoice", label: "含税发票", scope: "offer", priority: "preferred", order: 3 },
    { id: "stock", label: "现货", scope: "offer", priority: "preferred", order: 4 },
    { id: "payment", label: "付款方式", scope: "supplier", priority: "preferred", order: 5 },
    { id: "deposit", label: "押金", scope: "offer_term", priority: "preferred", order: 6 },
  ],
};

test("报告导出：四大章节 + 证据原话 + 跨通话建议 + 结论", () => {
  const md = buildInquiryReportMarkdown({
    request: "定制咖啡纸杯询价",
    intake: intakeLike,
    compareOut: {
      ok: true,
      ranked_rows: [
        {
          group_key: "g1",
          offer_id: "low",
          subject_label: "低配 · RTX 4070",
          term_months: 6,
          supplier_id: "s1",
          supplier_name: "示例甲供应商",
          is_alternative: false,
          stock_status: "in_stock",
          monthly_rent: 1000,
          total_cost: 6000,
          refundable_deposit: 1000,
          lead_time_days: 2,
          score: 92.5,
          status_label: "ok",
          reason: "",
          evidence_quotes: ["半年1000一个月含税"],
        },
      ],
      markdown: "mini",
      weights: { price_weight: 60, delivery_weight: 40 },
    },
    feedbackSuggestions: [
      { id: "f1", title: "市场主推 5080", reason: "多家提到 5080", action_type: "add_subject", payload: {} },
    ],
    results: [result()],
    generatedAt: "2026/12/02 10:00:00",
  });
  for (const section of ["一、需求原文与目标", "二、60/40 证据比价表", "三、隐性条款 / 风险提示", "四、通话结果与结论建议"]) {
    assert.ok(md.includes(section), `缺少章节 ${section}`);
  }
  assert.ok(md.includes("半年1000一个月含税"), "比价表必须带原话证据");
  assert.ok(md.includes("市场主推 5080"), "跨通话建议进隐性条款区");
  assert.ok(md.includes("v2"), "报告需带任务版本");
  assert.ok(md.includes("建议结论"), "需给出结论建议");
});

test("逐字稿导出：单通与汇总，客服/我方AI 标签正确", () => {
  const single = buildTranscriptMarkdown([result()], "单通");
  assert.ok(single.includes("## 示例甲供应商"));
  assert.ok(single.includes("**客服**：可以，半年1000一个月含税"));
  assert.ok(single.includes("**我方AI**：您好，想了解工作站租赁。"));
  const multi = buildTranscriptMarkdown([result(), result({ supplier_name: "示例乙", call_task_id: "c2" })]);
  assert.equal(multi.split("## ").length - 1, 2, "汇总导出含每通小节");
});

test("摘要复制：Top 比价行 + 飞书文档链接", () => {
  const text = buildSummaryText({
    request: "租工作站",
    compareOut: {
      ok: true,
      ranked_rows: [
        { supplier_name: "甲", subject_label: "低配", score: 92.5, total_cost: 6000 },
        { supplier_name: "乙", subject_label: "高配", score: 88, total_cost: 9000 },
      ],
      markdown: "",
      weights: { price_weight: 60, delivery_weight: 40 },
    },
    results: [result()],
    docxUrl: "https://feishu/docx/memo9",
  });
  assert.ok(text.includes("1. 甲"));
  assert.ok(text.includes("2. 乙"));
  assert.ok(text.includes("https://feishu/docx/memo9"));
  assert.ok(text.includes("完成 1 通通话"));
});

test("演练答词卡：对齐任务字段生成 5 问 + 固定隐性条款钩子", () => {
  const { qas, hook } = buildRehearsalScript(taskLike);
  assert.equal(qas.length, 5);
  assert.ok(qas.some((qa) => qa.field.includes("月租金")), "价格问题须对齐任务字段");
  assert.ok(hook.includes("制版费") && hook.includes("3 个点") && hook.includes("押三付一"), "钩子覆盖制版费/开票加点/押金");
  // 缺字段的稀疏任务也能补满 5 问
  const sparse = { ...taskLike, target_fields: taskLike.target_fields.slice(0, 1) };
  assert.equal(buildRehearsalScript(sparse).qas.length, 5);
});

test("防串台：行业匹配默认供应商 + 白名单号码 + 去重", () => {
  assert.equal(rehearsalSupplierName("定制咖啡纸杯 5000 个"), "广州优印测试供应商（白名单演练）");
  assert.equal(rehearsalSupplierName("办公室开荒保洁"), "深圳洁安测试供应商（白名单演练）");
  assert.ok(rehearsalSupplierName("某神秘需求").includes("白名单演练供应商"));
  const merged = ensureRehearsalSupplier([taskLike], "定制咖啡纸杯");
  assert.equal(merged.length, 2);
  assert.equal(merged[1].supplier.supplier_id, REHEARSAL_SUPPLIER_ID);
  assert.equal(merged[1].supplier.phone, REHEARSAL_PHONE, "演练供应商锁定白名单号码");
  assert.equal(merged[1].parent_task_id, taskLike.parent_task_id, "演练任务继承 parent_task_id");
  assert.equal(ensureRehearsalSupplier(merged, "x").length, 2, "重复调用不叠加");
  assert.equal(ensureRehearsalSupplier([], "x").length, 0, "空计划不注入");
});

test("目标徽章：answered/pending/dynamic/declined 四态", () => {
  assert.deepEqual(
    goalStatusBadge({ status: "answered" }).icon,
    "✅",
  );
  assert.deepEqual(goalStatusBadge({ status: "pending" }).icon, "🔵");
  assert.equal(goalStatusBadge({ status: "pending", is_dynamic: true }).icon, "⚡");
  assert.equal(goalStatusBadge({ status: "declined" }).icon, "⛔");
  assert.equal(goalStatusBadge({ status: "answered" }).label, "已获取");
});
