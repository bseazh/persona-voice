import assert from "node:assert/strict";
import test from "node:test";

import {
  buildMinimalNavItems,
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
