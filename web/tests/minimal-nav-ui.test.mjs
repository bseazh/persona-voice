import assert from "node:assert/strict";
import test from "node:test";

import {
  buildMinimalNavItems,
  formatPersonaCardMeta,
  isMinimalNavActive,
  serializeAgentSavePayload,
} from "../lib/inquiry-v2/agent-workbench-helpers.ts";

test("buildMinimalNavItems returns exactly 3 core mainline entries", () => {
  const items = buildMinimalNavItems();
  assert.equal(items.length, 3);
  assert.deepEqual(items, [
    { id: "personas", label: "我的人设", href: "/consult-v2" },
    { id: "phone", label: "真机拨号", href: "/consult-v2/phone" },
    { id: "calls", label: "通话记录", href: "/consult-v2/calls" },
  ]);

  const forbiddenLabels = ["CRM", "技能市场", "对比质检", "公海"];
  for (const item of items) {
    for (const forbidden of forbiddenLabels) {
      assert.equal(
        item.label.includes(forbidden),
        false,
        `minimal nav must not contain ${forbidden}`,
      );
    }
  }
});

test("isMinimalNavActive highlights personas on /consult-v2, /consult-v2/home, and /consult-v2/agents*", () => {
  const [personasItem, phoneItem, callsItem] = buildMinimalNavItems();

  assert.equal(isMinimalNavActive("/consult-v2", personasItem), true);
  assert.equal(isMinimalNavActive("/consult-v2/home", personasItem), true);
  assert.equal(isMinimalNavActive("/consult-v2/agents", personasItem), true);
  assert.equal(isMinimalNavActive("/consult-v2/agents/ag_1", personasItem), true);

  assert.equal(isMinimalNavActive("/consult-v2/phone", personasItem), false);
  assert.equal(isMinimalNavActive("/consult-v2/calls", personasItem), false);
  assert.equal(isMinimalNavActive("/consult-v2/agents-other", personasItem), false);

  assert.equal(isMinimalNavActive("/consult-v2/phone", phoneItem), true);
  assert.equal(isMinimalNavActive("/consult-v2/phone/dial", phoneItem), true);
  assert.equal(isMinimalNavActive("/consult-v2", phoneItem), false);
  assert.equal(isMinimalNavActive("/consult-v2/calls", phoneItem), false);

  assert.equal(isMinimalNavActive("/consult-v2/calls", callsItem), true);
  assert.equal(isMinimalNavActive("/consult-v2/calls/call_123", callsItem), true);
  assert.equal(isMinimalNavActive("/consult-v2", callsItem), false);
  assert.equal(isMinimalNavActive("/consult-v2/phone", callsItem), false);
});

test("formatPersonaCardMeta formats status badge, prompt length, and action links", () => {
  const published = formatPersonaCardMeta({
    agent_id: "ag_001",
    name: "深圳4090工作站询价",
    status: "published",
    system_prompt: "你是一名专业采购，负责询问RTX 4090工作站月租价格与含税情况。",
  });
  assert.equal(published.agentId, "ag_001");
  assert.equal(published.title, "深圳4090工作站询价");
  assert.equal(published.status, "published");
  assert.equal(published.statusLabel, "已发布");
  assert.equal(published.promptLength, 34);
  assert.equal(published.promptLengthLabel, "34 字");
  assert.equal(published.editHref, "/consult-v2/agents/ag_001");
  assert.equal(published.dialHref, "/consult-v2/phone?agent_id=ag_001");

  const draft = formatPersonaCardMeta({
    agent_id: "ag draft/1",
    name: "",
    status: "draft",
    system_prompt: null,
  });
  assert.equal(draft.title, "未命名人设");
  assert.equal(draft.status, "draft");
  assert.equal(draft.statusLabel, "草稿");
  assert.equal(draft.promptLength, 0);
  assert.equal(draft.promptLengthLabel, "0 字");
  assert.equal(draft.editHref, "/consult-v2/agents/ag%20draft%2F1");
  assert.equal(draft.dialHref, "/consult-v2/phone?agent_id=ag%20draft%2F1");
});

test("serializeAgentSavePayload preserves advanced_voice, skill_ids, kb_ids, and task_spec when only opening_template is edited", () => {
  const loadedAgent = {
    agent_id: "ag_preserve_001",
    name: "工作站租赁测试",
    opening_template: "你好，请问{supplier_short}这边有4090工作站出租吗？",
    system_prompt: "你是一名专业采购。",
    conversation_presets: ["anti_repeat", "silence_nudge"],
    advanced_voice: {
      asr_engine: "volcengine_bigmodel",
      tts_voice: "zh_female_vv_uranus_bigtts",
      speed: 1.05,
      vad_silence_ms: 420,
      barge_in_enabled: true,
      hotwords: ["4090", "含税", "月租"],
    },
    skill_ids: ["skill_quote_extract", "skill_hangup_guard"],
    kb_ids: ["kb_workstation_2026"],
    task_spec: {
      goal: "询问4090工作站月租与含税价格",
      required_slots: ["unit_price", "tax_included"],
    },
  };

  // Simulate editing only opening_template while advanced voice <details> is collapsed
  const updatedAgent = {
    ...loadedAgent,
    opening_template: "您好{surname}老师，请问{supplier_short}有4090工作站可租吗？",
  };

  const parsed = JSON.parse(serializeAgentSavePayload(updatedAgent));
  assert.equal(parsed.agent.opening_template, updatedAgent.opening_template);
  assert.deepEqual(parsed.agent.advanced_voice, loadedAgent.advanced_voice);
  assert.deepEqual(parsed.agent.skill_ids, loadedAgent.skill_ids);
  assert.deepEqual(parsed.agent.kb_ids, loadedAgent.kb_ids);
  assert.deepEqual(parsed.agent.task_spec, loadedAgent.task_spec);
});
