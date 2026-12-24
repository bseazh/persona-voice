import assert from "node:assert/strict";
import test from "node:test";

import {
  buildCompiledPromptPreview,
  buildHomeKpiCards,
  buildMegaNavGroups,
  checkPromptBudget,
  clampAdvancedVoiceConfig,
  evaluateAgentReadiness,
  togglePresetSelection,
} from "../lib/inquiry-v2/agent-workbench-helpers.ts";

test("buildMegaNavGroups returns 5 groups with exact sub-routes and no legacy 任务台", () => {
  const groups = buildMegaNavGroups();
  assert.equal(groups.length, 5);
  assert.deepEqual(
    groups.map((g) => g.id),
    ["home", "workbench", "agents", "crm", "lines"],
  );
  assert.deepEqual(
    groups.map((g) => g.href),
    [
      "/consult-v2",
      "/consult-v2/workbench/outbound",
      "/consult-v2/agents",
      "/consult-v2/crm",
      "/consult-v2/phone",
    ],
  );
  assert.equal(groups[4].placement, "footer");

  assert.deepEqual(groups[0].subItems, [{ label: "工作台首页", href: "/consult-v2" }]);
  assert.deepEqual(groups[1].subItems, [
    { label: "外呼任务", href: "/consult-v2/workbench/outbound" },
    { label: "呼出记录", href: "/consult-v2/workbench/records" },
    { label: "统计看板", href: "/consult-v2/workbench/stat" },
    { label: "呼叫设置", href: "/consult-v2/workbench/settings" },
    { label: "风控策略", href: "/consult-v2/workbench/risk" },
    { label: "定时重呼", href: "/consult-v2/workbench/redial" },
    { label: "黑名单", href: "/consult-v2/workbench/blacklist" },
    { label: "推送转接", href: "/consult-v2/workbench/push" },
    { label: "通话记录", href: "/consult-v2/calls" },
    { label: "对比质检", href: "/consult-v2/eval" },
  ]);
  assert.deepEqual(groups[2].subItems, [
    { label: "智能体列表", href: "/consult-v2/agents" },
    { label: "知识库", href: "/consult-v2/agents/knowledge" },
    { label: "组件库", href: "/consult-v2/agents/tools" },
    { label: "意向标签", href: "/consult-v2/agents/intentions" },
    { label: "技能市场", href: "/consult-v2/skills" },
  ]);
  assert.deepEqual(groups[3].subItems, [
    { label: "公海与触达", href: "/consult-v2/crm" },
    { label: "数据公海", href: "/consult-v2/crm/pool" },
    { label: "客户管理", href: "/consult-v2/crm/leads" },
    { label: "数据中心", href: "/consult-v2/crm/report" },
  ]);
  assert.deepEqual(groups[4].subItems, [
    { label: "线路与网关体检", href: "/consult-v2/lines" },
    { label: "真机测试与拨号", href: "/consult-v2/phone" },
  ]);

  const serialized = JSON.stringify(groups);
  assert.equal(serialized.includes("任务台"), false);
});

test("buildHomeKpiCards returns 6 outbound cards with safe fallbacks and no NaN", () => {
  const emptyCards = buildHomeKpiCards("outbound", null);
  assert.equal(emptyCards.length, 6);
  assert.deepEqual(
    emptyCards.map((c) => c.label),
    ["总呼叫", "总接通", "接通率", "获客成本", "在岗数量", "意向客户数量"],
  );
  assert.equal(emptyCards[0].value, "0");
  assert.equal(emptyCards[1].value, "0");
  assert.equal(emptyCards[2].value, "--");
  assert.equal(emptyCards[3].value, "--");
  assert.equal(emptyCards[4].value, "0");
  assert.equal(emptyCards[5].value, "0");
  for (const card of emptyCards) {
    assert.ok(!String(card.value).includes("NaN"));
  }

  const populated = buildHomeKpiCards("outbound", {
    direction: "outbound",
    total_calls: 40,
    connected_count: 16,
    avg_duration_s: 52.3,
    active_agents: 4,
    acquisition_cost: 12.5,
    grades: { A: 3, B: 5, C: 4, D: 2, E: 1, F: 1 },
  });
  assert.equal(populated.length, 6);
  assert.equal(populated[0].value, "40");
  assert.equal(populated[1].value, "16");
  assert.equal(populated[2].value, "40.0%");
  assert.equal(populated[3].value, "¥12.50");
  assert.equal(populated[4].value, "4");
  assert.equal(populated[5].value, "8");
});

test("buildHomeKpiCards returns 9 inbound cards with safe fallbacks and no NaN", () => {
  const emptyCards = buildHomeKpiCards("inbound", undefined);
  assert.equal(emptyCards.length, 9);
  assert.deepEqual(
    emptyCards.map((c) => c.label),
    [
      "总接通",
      "平均通话时长",
      "在岗数量",
      "A级意向",
      "B级意向",
      "C级意向",
      "D级意向",
      "E级意向",
      "F级意向",
    ],
  );
  assert.equal(emptyCards[0].value, "0");
  assert.equal(emptyCards[1].value, "--");
  assert.equal(emptyCards[2].value, "0");
  for (const card of emptyCards) {
    assert.ok(!String(card.value).includes("NaN"));
  }

  const populated = buildHomeKpiCards("inbound", {
    direction: "inbound",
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

test("checkPromptBudget enforces 1200 char budget", () => {
  const exact = "a".repeat(1200);
  assert.deepEqual(checkPromptBudget(exact), {
    chars: 1200,
    maxChars: 1200,
    ok: true,
    overBy: 0,
  });

  const over = "a".repeat(1235);
  assert.deepEqual(checkPromptBudget(over), {
    chars: 1235,
    maxChars: 1200,
    ok: false,
    overBy: 35,
  });
});

test("clampAdvancedVoiceConfig clamps ranges and applies safe defaults", () => {
  assert.deepEqual(clampAdvancedVoiceConfig(null), {
    max_pause_ms: 700,
    interruption_ms: 650,
    barge_in_guard_s: 2.0,
    opening_lead_silence_s: 0.8,
    tts_speed: 1.0,
    tts_volume: 1.0,
  });

  assert.deepEqual(
    clampAdvancedVoiceConfig({
      max_pause_ms: 50,
      interruption_ms: 9999,
      barge_in_guard_s: -2,
      opening_lead_silence_s: 9,
      tts_speed: 0.1,
      tts_volume: 5.5,
    }),
    {
      max_pause_ms: 300,
      interruption_ms: 1200,
      barge_in_guard_s: 0,
      opening_lead_silence_s: 3,
      tts_speed: 0.5,
      tts_volume: 2.0,
    },
  );
});

test("togglePresetSelection toggles unique preset IDs", () => {
  assert.deepEqual(togglePresetSelection([], "noise_guard"), ["noise_guard"]);
  assert.deepEqual(togglePresetSelection(["noise_guard", "repeat_guard"], "noise_guard"), [
    "repeat_guard",
  ]);
  assert.deepEqual(
    togglePresetSelection(["a", "a", "b"], "c"),
    ["a", "b", "c"],
  );
});

test("evaluateAgentReadiness checks name, non-empty opening_template, and 1200-char prompt budget", () => {
  const missingOpening = evaluateAgentReadiness({
    name: "工作站询价",
    opening_template: "   ",
    system_prompt: "先确认型号与含税单价。",
  });
  assert.equal(missingOpening.ready, false);
  assert.equal(missingOpening.checks.find((c) => c.key === "opening_non_empty")?.ok, false);
  assert.equal(missingOpening.checks.find((c) => c.key === "prompt_budget_ok")?.ok, true);

  const overBudget = evaluateAgentReadiness({
    name: "工作站询价",
    opening_template: "您好，请问贵店工作站怎么租？",
    system_prompt: "字".repeat(1205),
  });
  assert.equal(overBudget.ready, false);
  assert.equal(overBudget.checks.find((c) => c.key === "prompt_budget_ok")?.ok, false);

  const valid = evaluateAgentReadiness({
    name: "工作站询价",
    opening_template: "您好，请问贵店工作站怎么租？",
    system_prompt: "先确认型号与含税单价。",
  });
  assert.equal(valid.ready, true);
  assert.ok(valid.checks.every((c) => c.ok));
});

test("buildCompiledPromptPreview renders structured preview with presets, skills, and budget", () => {
  const preview = buildCompiledPromptPreview({
    name: "工作站询价专员",
    direction: "outbound",
    opening_template: "您好，我们这边想租几台图形工作站。",
    system_prompt: "直接问含税单价、租期和押金。",
    conversation_presets: ["noise_guard", "repeat_guard"],
    skill_ids: ["skill_wechat_handoff"],
    kb_ids: ["workstation_rental_dual"],
  });
  assert.ok(preview.includes("工作站询价专员"));
  assert.ok(preview.includes("呼出"));
  assert.ok(preview.includes("您好，我们这边想租几台图形工作站。"));
  assert.ok(preview.includes("直接问含税单价、租期和押金。"));
  assert.ok(preview.includes("noise_guard"));
  assert.ok(preview.includes("skill_wechat_handoff"));
  assert.ok(preview.includes("workstation_rental_dual"));
});
