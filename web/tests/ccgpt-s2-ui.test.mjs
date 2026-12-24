import assert from "node:assert/strict";
import test from "node:test";

import {
  buildOutcomeMatrix14,
  normalizeCallTimeWindows,
  validateCampaignDraft,
} from "../lib/inquiry-v2/workbench-helpers.ts";

test("buildOutcomeMatrix14 returns all 14 outcomes with safe zero percentages and no NaN", () => {
  const emptyRows = buildOutcomeMatrix14(null);
  assert.equal(emptyRows.length, 14);
  for (const row of emptyRows) {
    assert.equal(row.count, 0);
    assert.equal(row.rateLabel, "0.0%");
    assert.ok(!row.rateLabel.includes("NaN"));
  }

  const rows = buildOutcomeMatrix14({
    total_calls: 10,
    outcomes: {
      connected: 4,
      no_answer: 3,
      assistant: 2,
      blacklist: 1,
    },
  });
  assert.equal(rows.length, 14);
  const sum = rows.reduce((acc, r) => acc + r.count, 0);
  assert.equal(sum, 10);
  const connectedRow = rows.find((r) => r.key === "connected");
  assert.equal(connectedRow?.label, "呼叫成功");
  assert.equal(connectedRow?.rateLabel, "40.0%");
});

test("validateCampaignDraft checks name, agent_id, and published status for start", () => {
  const missingAgent = validateCampaignDraft({
    name: "测试外呼",
    agent_id: "",
    startImmediately: false,
  });
  assert.equal(missingAgent.ok, false);

  const draftStart = validateCampaignDraft({
    name: "测试外呼",
    agent_id: "ag_1",
    agentStatus: "draft",
    startImmediately: true,
  });
  assert.equal(draftStart.ok, false);
  assert.equal(draftStart.error, "agent_not_published");

  const valid = validateCampaignDraft({
    name: "华东外呼批次",
    agent_id: "ag_1",
    agentStatus: "published",
    startImmediately: true,
  });
  assert.equal(valid.ok, true);
});

test("normalizeCallTimeWindows parses valid ranges and rejects malformed ranges", () => {
  const parsed = normalizeCallTimeWindows("09:00-12:00, 14:00-20:00");
  assert.deepEqual(parsed, ["09:00-12:00", "14:00-20:00"]);

  assert.throws(() => normalizeCallTimeWindows("25:00-26:00"));
  assert.throws(() => normalizeCallTimeWindows("18:00-09:00"));
});
