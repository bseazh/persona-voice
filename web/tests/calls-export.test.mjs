import assert from "node:assert/strict";
import test from "node:test";

import {
  buildCallsCsv,
  buildCallsMarkdown,
  formatBytes,
  formatDuration,
  statusLabel,
} from "../lib/inquiry-v2/calls-export.ts";

const sample = [
  {
    id: "11111111-1111-1111-1111-111111111111",
    title: "显控科技（深圳）",
    status: "closed",
    voice_state: "ended",
    phone_number: "13802559061",
    reason: "completed",
    created_at: "2026-12-21T03:00:00.000Z",
    ended_at: "2026-12-21T03:01:05.000Z",
    duration_ms: 65000,
    message_count: 8,
    recording: { available: true, size: 512000, url: "/api/inquiry-v2/calls/11111111-1111-1111-1111-111111111111/recording" },
    summary: {
      profile_id: "plc_replacement",
      supplier_name: "显控科技（深圳）",
      recommended_model: "SK-PLC-200",
      price: "1200元/台（含税）",
      stock: "有现货，3天内发",
      invoice: "支持13%专票",
      contact: "张经理 13802559061",
      outcome: "completed",
      hangup_reason: "normal_completion",
    },
  },
];

test("formatDuration formats seconds and minutes cleanly", () => {
  assert.equal(formatDuration(null), "—");
  assert.equal(formatDuration(0), "—");
  assert.equal(formatDuration(12400), "12秒");
  assert.equal(formatDuration(65000), "1分5秒");
});

test("formatBytes formats KB and MB cleanly", () => {
  assert.equal(formatBytes(null), "—");
  assert.equal(formatBytes(512000), "500 KB");
  assert.equal(formatBytes(2097152), "2.00 MB");
});

test("statusLabel maps active and ended states", () => {
  assert.equal(statusLabel({ status: "active", voice_state: null, reason: null }), "通话中");
  assert.equal(statusLabel({ status: "closed", voice_state: "ended", reason: "completed" }), "已结束");
});

test("buildCallsCsv and buildCallsMarkdown include key PLC columns", () => {
  const csv = buildCallsCsv(sample);
  assert.match(csv, /厂家\/标题,联系电话,模板,推荐型号,价格,现货\/交期,专票/);
  assert.match(csv, /显控科技（深圳）/);
  assert.match(csv, /SK-PLC-200/);
  assert.match(csv, /1200元\/台（含税）/);

  const md = buildCallsMarkdown(sample);
  assert.match(md, /\| 显控科技（深圳） \| 13802559061 \| SK-PLC-200 \| 1200元\/台（含税） \| 有现货，3天内发 \| 支持13%专票 \| 已结束 \| 1分5秒 \| 有录音 \|/);
});
