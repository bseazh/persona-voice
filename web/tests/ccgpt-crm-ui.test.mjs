import assert from "node:assert/strict";
import test from "node:test";

import {
  buildConsoleNavItems,
  buildCrmFilterQuery,
  buildDashboardKpiCards,
  buildKbReviewPayload,
  parseLeadsCsv,
} from "../lib/inquiry-v2/crm-helpers.ts";

test("buildConsoleNavItems returns 7 unified workspace entries without legacy 任务台", () => {
  const items = buildConsoleNavItems();
  assert.equal(items.length, 7);
  assert.deepEqual(
    items.map((i) => i.href),
    [
      "/consult-v2",
      "/consult-v2/agents",
      "/consult-v2/phone",
      "/consult-v2/calls",
      "/consult-v2/eval",
      "/consult-v2/skills",
      "/consult-v2/crm",
    ],
  );
  assert.equal(items[0].label, "工作台首页");
  assert.equal(items[1].label, "智能体");
  assert.equal(items[6].label, "公海触达");
});

test("buildDashboardKpiCards returns 9 cards with safe zero fallbacks and no NaN", () => {
  const emptyCards = buildDashboardKpiCards(null);
  assert.equal(emptyCards.length, 9);
  assert.equal(emptyCards[0].label, "总接通");
  assert.equal(emptyCards[0].value, "0");
  assert.equal(emptyCards[1].label, "平均通话时长");
  assert.equal(emptyCards[1].value, "--");
  assert.equal(emptyCards[2].label, "在岗数量");
  assert.equal(emptyCards[2].value, "0");
  assert.equal(emptyCards[3].label, "A级意向");
  assert.equal(emptyCards[8].label, "F级意向");
  for (const card of emptyCards) {
    assert.ok(!String(card.value).includes("NaN"));
  }

  const populated = buildDashboardKpiCards({
    direction: "outbound",
    connected_count: 12,
    avg_duration_s: 68.4,
    active_agents: 3,
    grades: { A: 2, B: 4, C: 3, D: 1, E: 1, F: 1 },
  });
  assert.equal(populated[0].value, "12");
  assert.equal(populated[1].value, "68.4s");
  assert.equal(populated[2].value, "3");
  assert.equal(populated[3].value, "2");
  assert.equal(populated[8].value, "1");
});

test("parseLeadsCsv parses rows, normalizes phones, and drops empty lines", () => {
  const csv = `
+86 138-0000-0000,张三,优易科技,重点跟进
   
139-1111-2222,李四,华南算力
  `.trim();
  const rows = parseLeadsCsv(csv);
  assert.equal(rows.length, 2);
  assert.deepEqual(rows[0], {
    phone: "13800000000",
    name: "张三",
    company: "优易科技",
    notes: "重点跟进",
  });
  assert.deepEqual(rows[1], {
    phone: "13911112222",
    name: "李四",
    company: "华南算力",
    notes: "",
  });
});

test("buildCrmFilterQuery and buildKbReviewPayload shape API parameters", () => {
  const qs = buildCrmFilterQuery({ grade: "A", tag: "有现货", search: " 优易 " });
  assert.equal(qs, "grade=A&tag=%E6%9C%89%E7%8E%B0%E8%B4%A7&search=%E4%BC%98%E6%98%93");
  assert.equal(buildCrmFilterQuery({}), "");

  const approvePayload = buildKbReviewPayload("kbc_123", "approve");
  assert.deepEqual(approvePayload, {
    action: "kb_review",
    candidate_id: "kbc_123",
    review_action: "approve",
  });
});
