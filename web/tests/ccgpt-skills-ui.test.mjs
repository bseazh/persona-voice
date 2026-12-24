import assert from "node:assert/strict";
import test from "node:test";

import {
  buildPluginPayload,
  getChipToneForTriggerCategory,
  reorderActionSteps,
  serializeTriggerGroup,
} from "../lib/inquiry-v2/skill-helpers.ts";

test("serializeTriggerGroup supports nested AND/OR and strips empty conditions", () => {
  const result = serializeTriggerGroup({
    logic: "AND",
    conditions: [
      { trigger_type: "keyword_match", params: { any: ["含税", "专票"] } },
      { trigger_type: "   ", params: {} },
      {
        logic: "OR",
        conditions: [
          { trigger_type: "", params: {} },
          { trigger_type: "silence_timeout", params: { min_seconds: 8 } },
        ],
      },
      { logic: "OR", conditions: [] },
    ],
  });

  assert.deepEqual(result, {
    logic: "AND",
    conditions: [
      { trigger_type: "keyword_match", params: { any: ["含税", "专票"] } },
      {
        logic: "OR",
        conditions: [
          { trigger_type: "silence_timeout", params: { min_seconds: 8 } },
        ],
      },
    ],
  });
});

test("reorderActionSteps swaps steps and renumbers action_index sequentially", () => {
  const steps = [
    { action_index: 1, actions: [{ action_type: "canned_reply", params: { text: "一" } }] },
    { action_index: 2, actions: [{ action_type: "boost_volume", params: { factor: 1.25 } }] },
    { action_index: 3, actions: [{ action_type: "hangup", params: { disposition: "signal_loss" } }] },
  ];

  const moved = reorderActionSteps(steps, 0, 2);
  assert.equal(moved[0].action_index, 1);
  assert.equal(moved[0].actions[0].action_type, "boost_volume");
  assert.equal(moved[1].action_index, 2);
  assert.equal(moved[1].actions[0].action_type, "hangup");
  assert.equal(moved[2].action_index, 3);
  assert.equal(moved[2].actions[0].action_type, "canned_reply");

  // Out-of-bounds swap returns normalized copy without throwing
  const unchanged = reorderActionSteps(steps, -1, 5);
  assert.equal(unchanged.length, 3);
  assert.deepEqual(
    unchanged.map((s) => s.action_index),
    [1, 2, 3],
  );
});

test("getChipToneForTriggerCategory maps categories to --pv-chip-* semantic tokens", () => {
  assert.equal(getChipToneForTriggerCategory("temporal").fgVar, "--pv-chip-silence-fg");
  assert.equal(getChipToneForTriggerCategory("call").fgVar, "--pv-chip-duration-fg");
  assert.equal(getChipToneForTriggerCategory("rule").fgVar, "--pv-chip-turns-fg");
  assert.equal(getChipToneForTriggerCategory("semantic").fgVar, "--pv-chip-action-fg");
  assert.equal(getChipToneForTriggerCategory("model_override").fgVar, "--pv-chip-duration-fg");
  assert.equal(getChipToneForTriggerCategory("outreach").fgVar, "--pv-chip-turns-fg");
  assert.equal(getChipToneForTriggerCategory("unknown_cat").fgVar, "--pv-chip-action-fg");
});

test("buildPluginPayload validates endpoint, timeout_s, and loading_voice boundaries", () => {
  const ok = buildPluginPayload({
    id: "mcp_stock",
    kind: "mcp",
    name: "ERP 库存",
    endpoint: "  https://mock.local/mcp  ",
    method: "post",
    timeout_s: 2.5,
    loading_voice: "  我帮您查一下库存。  ",
  });

  assert.equal(ok.endpoint, "https://mock.local/mcp");
  assert.equal(ok.method, "POST");
  assert.equal(ok.timeout_s, 2.5);
  assert.equal(ok.loading_voice, "我帮您查一下库存。");

  assert.throws(() =>
    buildPluginPayload({
      id: "bad_ep",
      kind: "webhook",
      name: "空地址",
      endpoint: "   ",
      timeout_s: 2,
    }),
  );

  assert.throws(() =>
    buildPluginPayload({
      id: "bad_to",
      kind: "mcp",
      name: "超时越界",
      endpoint: "https://mock.local/mcp",
      timeout_s: 0.1,
    }),
  );

  assert.throws(() =>
    buildPluginPayload({
      id: "bad_to_hi",
      kind: "client",
      name: "超时过高",
      endpoint: "client://open",
      timeout_s: 45,
    }),
  );

  // Overly long loading_voice is capped cleanly at 60 chars
  const longVoice = buildPluginPayload({
    id: "long_voice",
    kind: "mcp",
    name: "长垫音",
    endpoint: "https://mock.local/mcp",
    timeout_s: 2,
    loading_voice: "啊".repeat(120),
  });
  assert.equal(longVoice.loading_voice.length, 60);
});
