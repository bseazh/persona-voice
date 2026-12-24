import assert from "node:assert/strict";
import test from "node:test";

import {
  buildBoundaryPayload,
  buildComparePayload,
  clampComparisonSelection,
  computeRadarPolygonPoints,
  formatQaBadge,
  resolveJumpTimestamp,
  shouldRenderRadarChart,
} from "../lib/inquiry-v2/eval-helpers.ts";
import {
  buildCallArchive,
  summarizeArchiveTelemetry,
} from "../lib/inquiry-v2/call-archive.ts";

test("clampComparisonSelection keeps <=6 prompts and models untouched", () => {
  const prompts = ["p1", "p2", "p3"];
  const models = ["m1", "m2"];
  const res = clampComparisonSelection(prompts, models);
  assert.deepEqual(res.prompts, ["p1", "p2", "p3"]);
  assert.deepEqual(res.models, ["m1", "m2"]);
  assert.equal(res.clamped, false);
  assert.equal(res.droppedPrompts, 0);
  assert.equal(res.droppedModels, 0);
});

test("clampComparisonSelection truncates >6 prompts or >6 models to 6 with clamped=true", () => {
  const prompts = Array.from({ length: 8 }, (_, i) => ({ id: `p${i + 1}`, label: `Prompt ${i + 1}` }));
  const models = Array.from({ length: 7 }, (_, i) => `model-${i + 1}`);
  const res = clampComparisonSelection(prompts, models);
  assert.equal(res.prompts.length, 6);
  assert.equal(res.models.length, 6);
  assert.equal(res.clamped, true);
  assert.equal(res.droppedPrompts, 2);
  assert.equal(res.droppedModels, 1);
  assert.equal(res.prompts[5].id, "p6");
  assert.equal(res.models[5], "model-6");
});

test("buildBoundaryPayload builds valid payloads for no_response, noise, and hangup", () => {
  assert.deepEqual(buildBoundaryPayload("no_response"), {
    action: "boundary",
    event: "no_response",
    state: { silence_hits: 0 },
  });
  assert.deepEqual(buildBoundaryPayload("noise", { silence_hits: 2 }), {
    action: "boundary",
    event: "noise",
    state: { silence_hits: 2 },
  });
  assert.deepEqual(buildBoundaryPayload("hangup", { silence_hits: -3 }), {
    action: "boundary",
    event: "hangup",
    state: { silence_hits: 0 },
  });
  assert.throws(() => buildBoundaryPayload("invalid_event"), /boundary/i);
});

test("computeRadarPolygonPoints returns 5 valid non-NaN coordinates and SVG pointsAttr", () => {
  const res = computeRadarPolygonPoints(
    { a: 100, b: 50, c: 0, d: 100, e: 50 },
    { cx: 100, cy: 100, radius: 80 },
  );
  assert.equal(res.points.length, 5);
  for (const pt of res.points) {
    assert.equal(typeof pt.key, "string");
    assert.equal(typeof pt.label, "string");
    assert.ok(Number.isFinite(pt.x), `x should be finite for ${pt.key}`);
    assert.ok(Number.isFinite(pt.y), `y should be finite for ${pt.key}`);
    assert.ok(pt.value >= 0 && pt.value <= 100);
  }
  assert.equal(res.points[0].x, 100);
  assert.equal(res.points[0].y, 20);
  assert.equal(res.points[2].x, 100);
  assert.equal(res.points[2].y, 100);
  assert.ok(!res.pointsAttr.includes("NaN"));
  assert.equal(res.pointsAttr.split(" ").length, 5);
});

test("computeRadarPolygonPoints clamps out-of-range and NaN values and labels standard axes", () => {
  const res = computeRadarPolygonPoints({
    opening: 140,
    goal_coverage: -20,
    spoken_conciseness: Number.NaN,
    interruption_control: 75,
    hallucination_safety: 90,
  });
  assert.equal(res.points.length, 5);
  assert.equal(res.points[0].value, 100);
  assert.equal(res.points[0].label, "开场破冰");
  assert.equal(res.points[1].value, 0);
  assert.equal(res.points[1].label, "目标覆盖");
  assert.equal(res.points[2].value, 0);
  assert.equal(res.points[2].label, "口语精炼");
  assert.equal(res.points[3].value, 75);
  assert.equal(res.points[4].value, 90);
  assert.ok(!res.pointsAttr.includes("NaN"));
});

test("formatQaBadge maps A-F to CCGPT design tokens and Chinese labels with safe fallback", () => {
  const cases = [
    ["A", "A 明确意向", "--pv-grade-a", "--pv-grade-a-bg", "#33b028"],
    ["b", "B 潜在意向", "--pv-grade-b", "--pv-grade-b-bg", "#4f7afd"],
    ["C", "C 无意向", "--pv-grade-c", "--pv-grade-c-bg", "#7f838f"],
    ["D", "D 需跟进", "--pv-grade-d", "--pv-grade-d-bg", "#ffb025"],
    ["E", "E 强拒绝", "--pv-grade-e", "--pv-grade-e-bg", "#ff5050"],
    ["F", "F 小助理", "--pv-grade-f", "--pv-grade-f-bg", "#6e6efb"],
  ];
  for (const [grade, label, fgToken, bgToken, fg] of cases) {
    const badge = formatQaBadge(grade);
    assert.equal(badge.grade, grade.toUpperCase());
    assert.equal(badge.label, label);
    assert.equal(badge.fgToken, fgToken);
    assert.equal(badge.bgToken, bgToken);
    assert.equal(badge.fg, fg);
  }
  const fallback = formatQaBadge(null);
  assert.equal(fallback.grade, "—");
  assert.equal(fallback.label, "未质检");
  assert.equal(fallback.fgToken, "--pv-grade-c");
  const unknown = formatQaBadge("Z");
  assert.equal(unknown.grade, "—");
  assert.equal(unknown.label, "未质检");
});

test("resolveJumpTimestamp returns non-negative seconds and falls back to 0", () => {
  assert.equal(resolveJumpTimestamp({ timestamp_s: 12.5 }), 12.5);
  assert.equal(resolveJumpTimestamp({ started_at_s: 8 }), 8);
  assert.equal(resolveJumpTimestamp({ offset_s: 4.2 }), 4.2);
  assert.equal(resolveJumpTimestamp({ timestamp_s: -5 }), 0);
  assert.equal(
    resolveJumpTimestamp(
      { created_at: "2026-12-24T07:00:25.000Z" },
      "2026-12-24T07:00:10.000Z",
    ),
    15,
  );
  assert.equal(
    resolveJumpTimestamp(
      { created_at: "2026-12-24T07:00:05.000Z" },
      "2026-12-24T07:00:10.000Z",
    ),
    0,
  );
  assert.equal(resolveJumpTimestamp({}), 0);
  assert.equal(resolveJumpTimestamp({ timestamp_s: Number.NaN, created_at: "bad-date" }, "bad"), 0);
});

test("buildComparePayload sends script_name and omits script_turns when a built-in script is selected", () => {
  const payload = buildComparePayload({
    prompts: [{ id: "p1", label: "P1", system_prompt: "hi" }],
    models: ["deepseek-chat"],
    selectedScript: "plc_price_quote.json",
    customerTurns: ["有现货，1200一台"],
    save: true,
  });
  assert.equal(payload.action, "compare");
  assert.equal(payload.script_name, "plc_price_quote.json");
  assert.equal("script_turns" in payload, false);
  assert.equal(payload.script_turns, undefined);
  assert.equal(payload.save, true);
});

test("buildComparePayload sends script_turns and omits script_name when custom conversation is selected", () => {
  const payload = buildComparePayload({
    prompts: [{ id: "p1", label: "P1", system_prompt: "hi" }],
    models: ["deepseek-chat"],
    selectedScript: "",
    customerTurns: ["  有现货，1200一台  ", "", "支持专票"],
    save: false,
  });
  assert.equal(payload.action, "compare");
  assert.equal("script_name" in payload, false);
  assert.equal(payload.script_name, undefined);
  assert.deepEqual(payload.script_turns, ["有现货，1200一台", "支持专票"]);
  assert.equal(payload.save, false);
});

test("buildCallArchive degrades safely on legacy call without asr_latency_ms, tts_cost_cny_est, qa_report, or score", () => {
  const archive = buildCallArchive({
    session: {
      id: "legacy-call-1",
      title: "旧通话记录",
      mode: "phone",
      status: "closed",
      created_at: "2026-12-01T08:00:00.000Z",
      duration_ms: null,
      report: { summary: "历史摘要" },
    },
    messages: [
      { id: "m-1", role: "assistant", text: "您好", created_at: "2026-12-01T08:00:02.000Z" },
      { id: "m-2", role: "user", text: "不需要", created_at: "2026-12-01T08:00:08.000Z" },
    ],
    events: [],
    result: null,
  });

  assert.equal(archive.transcript.length, 2);
  assert.equal(archive.transcript[0].asr_latency_ms, null);
  assert.equal(archive.transcript[1].asr_latency_ms, null);
  assert.equal(archive.telemetry.tts_cost_cny_est, null);
  assert.equal(archive.telemetry.qa_report, null);
  assert.equal(archive.telemetry.score, null);

  const summary = summarizeArchiveTelemetry(archive);
  assert.equal(summary.ttsCostCny, null);
  assert.equal(summary.ttsCostLabel, "—");
  assert.equal(summary.qaGrade, null);
  assert.equal(summary.hasValidScore, false);
  assert.equal(summary.totalScore, null);
  assert.ok(!JSON.stringify(summary).includes("NaN"));
});

test("buildCallArchive extracts per-bubble asr_latency_ms and telemetry tts_cost_cny_est / qa_report / score", () => {
  const archive = buildCallArchive({
    session: {
      id: "rich-call-1",
      title: "含质检与耗时通话",
      mode: "phone",
      status: "closed",
      created_at: "2026-12-24T08:00:00.000Z",
      duration_ms: 42000,
    },
    messages: [
      { id: "m-a1", role: "assistant", text: "您好，请问有现货吗？", created_at: "2026-12-24T08:00:02.000Z" },
      { id: "m-u1", role: "user", text: "有现货，1200一台。", created_at: "2026-12-24T08:00:08.000Z" },
      { id: "m-a2", role: "assistant", text: "能开专票吗？", created_at: "2026-12-24T08:00:12.000Z" },
      { id: "m-u2", role: "user", text: "可以开13%专票，加微信聊。", created_at: "2026-12-24T08:00:18.000Z" },
    ],
    events: [
      {
        seq: 1,
        kind: "voice.turn_timing",
        turn_id: 0,
        payload: { message_id: "m-u1", role: "user", metrics: { transcription_delay: 0.345 } },
      },
      {
        seq: 2,
        kind: "voice.turn_latency",
        turn_id: 1,
        payload: { asr_latency_ms: 280 },
      },
      {
        seq: 3,
        kind: "voice.call_cost",
        turn_id: null,
        payload: { tts_cost_cny_est: 0.032 },
      },
    ],
    result: {
      call_result: {
        qa_report: { grade: "A", tags: ["有现货", "可加微信"], reason_summary: "客户明确报价并同意加微信" },
        score: {
          status: "ok",
          total_score: 88.5,
          dimensions: {
            opening: 90,
            goal_coverage: 92,
            spoken_conciseness: 85,
            interruption_control: 86,
            hallucination_safety: 90,
          },
        },
      },
    },
  });

  assert.equal(archive.transcript[0].asr_latency_ms, null);
  assert.equal(archive.transcript[1].asr_latency_ms, 345);
  assert.equal(archive.transcript[2].asr_latency_ms, null);
  assert.equal(archive.transcript[3].asr_latency_ms, 280);
  assert.equal(archive.telemetry.tts_cost_cny_est, 0.032);
  assert.equal(archive.telemetry.qa_report?.grade, "A");
  assert.equal(archive.telemetry.score?.status, "ok");

  const summary = summarizeArchiveTelemetry(archive);
  assert.equal(summary.ttsCostCny, 0.032);
  assert.equal(summary.ttsCostLabel, "¥0.032");
  assert.equal(summary.qaGrade, "A");
  assert.equal(summary.hasValidScore, true);
  assert.equal(summary.totalScore, 88.5);
});

test("shouldRenderRadarChart returns false when score is missing or status !== 'ok', true only for valid ok scores", () => {
  assert.equal(shouldRenderRadarChart(null), false);
  assert.equal(shouldRenderRadarChart(undefined), false);
  assert.equal(shouldRenderRadarChart({ status: "unimplemented", dimensions: { a: 80, b: 80, c: 80 } }), false);
  assert.equal(shouldRenderRadarChart({ status: "skipped", dimensions: { a: 80, b: 80, c: 80 } }), false);
  assert.equal(shouldRenderRadarChart({ status: "ok", dimensions: { a: 80, b: 80 } }), false);
  assert.equal(
    shouldRenderRadarChart({ status: "ok", dimensions: { a: Number.NaN, b: 80, c: 90 } }),
    false,
  );
  assert.equal(
    shouldRenderRadarChart({
      status: "ok",
      dimensions: {
        opening: 80,
        goal_coverage: 85,
        spoken_conciseness: 90,
        interruption_control: 75,
        hallucination_safety: 95,
      },
    }),
    true,
  );
});
