import assert from "node:assert/strict";
import test from "node:test";

import {
  buildMinimalNavItems,
  formatPersonaCardMeta,
  isMinimalNavActive,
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
