import assert from "node:assert/strict";
import test from "node:test";

import {
  areGradesCompatible,
  assembleRunResultFromCell,
  normalizeExpectationsInput,
} from "../lib/inquiry-v2/agent-workbench-helpers.ts";
import { formatVoiceDisplayLabel } from "../components/consult-v2/voice-test-helpers.ts";
import {
  buildDialSnapshotInfo,
  resolveInitialPhoneStep,
} from "../lib/inquiry-v2/phone-presets.ts";
import {
  extractConnectedAt,
  resolveJumpTimestamp,
} from "../lib/inquiry-v2/eval-helpers.ts";
import {
  buildCallArchive,
  extractCallSummary,
} from "../lib/inquiry-v2/call-archive.ts";
import {
  buildCallsCsv,
  buildCallsMarkdown,
  extractAvailableAgentIds,
  filterCallRows,
} from "../lib/inquiry-v2/calls-export.ts";

// ============================================================================
// P2-1: expected_grade convergence + expectations editor normalization + tts_voice label
// ============================================================================

test("P2-1: areGradesCompatible & assembleRunResultFromCell converge A-F and PASS/FAIL", () => {
  assert.equal(areGradesCompatible("A", "PASS"), true);
  assert.equal(areGradesCompatible("B", "PASS"), true);
  assert.equal(areGradesCompatible("C", "PASS"), true);
  assert.equal(areGradesCompatible("D", "PASS"), false);
  assert.equal(areGradesCompatible("E", "FAIL"), true);
  assert.equal(areGradesCompatible("F", "FAIL"), true);
  assert.equal(areGradesCompatible("PASS", "A"), true);
  assert.equal(areGradesCompatible("B", "A"), false);

  const cell = {
    status: "ok",
    transcript: [
      { speaker: "customer", text: "有现货，月租1100含税" },
      { speaker: "ai", text: "好的，麻烦加微信发下报价单" },
    ],
    qa_report: { grade: "A", extracted_fields: { price: "1100" } },
  };
  const aligned = assembleRunResultFromCell(cell, 1, "PASS");
  assert.equal(aligned.qa_grade, "PASS");
  assert.equal(aligned.hung_up_at_turn, null);

  const untouched = assembleRunResultFromCell(cell, 1, "B");
  assert.equal(untouched.qa_grade, "A");
});

test("P2-1: normalizeExpectationsInput parses compact editor inputs cleanly", () => {
  const normalized = normalizeExpectationsInput({
    expected_grade: " pass ",
    must_not_hangup_before_turn: "3",
    must_extract_fields_text: "price, stock，invoice ",
  });
  assert.deepEqual(normalized, {
    expected_grade: "PASS",
    must_not_hangup_before_turn: 3,
    must_extract_fields: ["price", "stock", "invoice"],
  });

  const empty = normalizeExpectationsInput({
    expected_grade: "",
    must_not_hangup_before_turn: "",
    must_extract_fields_text: " , ",
  });
  assert.deepEqual(empty, {
    expected_grade: null,
    must_not_hangup_before_turn: null,
    must_extract_fields: [],
  });
});

test("P2-1: formatVoiceDisplayLabel renders actual tts_voice instead of hardcoded Southern Guy", () => {
  assert.equal(formatVoiceDisplayLabel("Cherry"), "Cherry");
  assert.equal(formatVoiceDisplayLabel("MiniMax speech-2.8-hd · 沉稳女声"), "MiniMax speech-2.8-hd · 沉稳女声");
  assert.equal(formatVoiceDisplayLabel(""), "默认语音音色");
  assert.equal(formatVoiceDisplayLabel(null), "默认语音音色");
});

// ============================================================================
// P2-2: direct dial lands on Step 2 + agent snapshot infoBox
// ============================================================================

test("P2-2: resolveInitialPhoneStep lands directly on dial when agent_id or number is present", () => {
  assert.equal(resolveInitialPhoneStep({ agentId: "ag_workstation", number: "" }), "dial");
  assert.equal(resolveInitialPhoneStep({ agentId: "", number: "19221659824" }), "dial");
  assert.equal(resolveInitialPhoneStep({ agentId: "ag_1", number: "19221659824" }), "dial");
  assert.equal(resolveInitialPhoneStep({ agentId: "  ", number: "  " }), "setup");
  assert.equal(resolveInitialPhoneStep({}), "setup");
});

test("P2-2: buildDialSnapshotInfo renders agent opening and hotwords in agent mode", () => {
  const agentSnap = buildDialSnapshotInfo({
    agentModeActive: true,
    selectedAgent: {
      agent_id: "ag_ws_01",
      name: "工作站租赁专员",
      opening_template: "您好，请问贵司有4090工作站出租吗？",
    },
    agentHotwords: ["4090", "工作站", "含税月租"],
    legacyProfileId: "plc_replacement",
    legacyFieldCount: 5,
    legacyOpening: "旧PLC模板开场白",
  });
  assert.equal(agentSnap.mode, "agent");
  assert.equal(agentSnap.title, "本次将下发的人设快照");
  assert.match(agentSnap.sourceLine, /工作站租赁专员/);
  assert.equal(agentSnap.openingLine, "您好，请问贵司有4090工作站出租吗？");
  assert.deepEqual(agentSnap.hotwords, ["4090", "工作站", "含税月租"]);
  assert.doesNotMatch(agentSnap.sourceLine, /plc_replacement/);

  const templateSnap = buildDialSnapshotInfo({
    agentModeActive: false,
    selectedAgent: null,
    agentHotwords: [],
    legacyProfileId: "workstation_rental",
    legacyFieldCount: 4,
    legacyOpening: "模板开场白",
  });
  assert.equal(templateSnap.mode, "template");
  assert.match(templateSnap.sourceLine, /workstation_rental/);
  assert.equal(templateSnap.openingLine, "模板开场白");
});

// ============================================================================
// P2-3: connected_at recording jump calibration + workstation comparison summary + dynamic filters
// ============================================================================

test("P2-3: resolveJumpTimestamp calibrates from phone.state=connected and falls back to created_at", () => {
  const connectedAt = extractConnectedAt([
    { kind: "phone.state", created_at: "2026-12-29T08:00:02.000Z", payload: { state: "ringing" } },
    { kind: "phone.state", created_at: "2026-12-29T08:00:18.000Z", payload: { state: "connected" } },
  ]);
  assert.equal(connectedAt, "2026-12-29T08:00:18.000Z");

  // Turn happened at 08:00:25 -> 7s after connected (NOT 25s after created_at 08:00:00)
  const calibrated = resolveJumpTimestamp(
    { created_at: "2026-12-29T08:00:25.000Z" },
    "2026-12-29T08:00:00.000Z",
    connectedAt,
  );
  assert.equal(calibrated, 7);

  // Without connectedAt -> falls back to created_at
  const fallback = resolveJumpTimestamp(
    { created_at: "2026-12-29T08:00:25.000Z" },
    "2026-12-29T08:00:00.000Z",
    null,
  );
  assert.equal(fallback, 25);
});

test("P2-3: buildCallArchive exposes header.connected_at from phone.state=connected event", () => {
  const archive = buildCallArchive({
    session: {
      id: "11111111-1111-1111-1111-111111111111",
      title: "优易工作站",
      created_at: "2026-12-29T08:00:00.000Z",
    },
    messages: [],
    events: [
      { seq: 1, kind: "phone.state", created_at: "2026-12-29T08:00:15.000Z", payload: { state: "connected" } },
    ],
  });
  assert.equal(archive.header.connected_at, "2026-12-29T08:00:15.000Z");
});

test("P2-3: extractCallSummary and CSV/MD exports populate workstation comparison fields", () => {
  const summary = extractCallSummary(
    {
      agent_id: "ag_ws_dual",
      call_task_spec: {
        profile_id: "workstation_rental_dual",
        supplier: { name: "深圳优易科技" },
      },
    },
    {
      call_result: {
        call_outcome: "quoted",
        qa_report: {
          grade: "A",
          extracted_fields: {
            wechat: "youyi_sz",
            tax: "13%专票含税",
          },
        },
        offers: [
          {
            label: "高配 4090 / 128G / 三盘",
            monthly_rent: "2100元/月含税",
            deposit: "2000元",
            delivery: "付款后次日达深圳",
            invoice_support: "13%专票",
            notes: {
              config: "RTX 4090 + 128G + 4TB",
              written_quote_contact: "微信 youyi_sz",
            },
          },
        ],
      },
    },
  );

  assert.equal(summary.agent_id, "ag_ws_dual");
  assert.equal(summary.qa_grade, "A");
  assert.equal(summary.config, "RTX 4090 + 128G + 4TB");
  assert.equal(summary.delivery, "付款后次日达深圳");
  assert.equal(summary.rental, "2100元/月含税");
  assert.equal(summary.deposit, "2000元");
  assert.equal(summary.tax, "13%专票");
  assert.equal(summary.wechat, "微信 youyi_sz");
  assert.ok(summary.quote_summary && summary.quote_summary.includes("2100元/月含税"));
  assert.ok(summary.quote_summary && summary.quote_summary.includes("2000元"));

  const row = {
    id: "call-ws-1",
    title: "优易科技",
    status: "closed",
    voice_state: "ended",
    phone_number: "13800001111",
    reason: "normal_completion",
    created_at: "2026-12-29T08:00:00.000Z",
    ended_at: "2026-12-29T08:01:00.000Z",
    duration_ms: 60000,
    message_count: 8,
    agent_id: summary.agent_id,
    qa_grade: summary.qa_grade,
    recording: { available: true, size: 12345, url: "/rec" },
    summary,
  };
  const csv = buildCallsCsv([row]);
  const md = buildCallsMarkdown([row]);
  assert.match(csv, /2100元\/月含税/);
  assert.match(csv, /2000元/);
  assert.match(csv, /付款后次日达深圳/);
  assert.match(md, /2100元\/月含税/);
  assert.match(md, /付款后次日达深圳/);
});

test("P2-3: filterCallRows supports dynamic agent_id and qa_grade (including D 级待重呼)", () => {
  const mkRow = (id, agentId, qaGrade, supplier) => ({
    id,
    title: supplier,
    status: "closed",
    voice_state: "ended",
    phone_number: "13800000000",
    reason: null,
    created_at: "2026-12-29T08:00:00.000Z",
    ended_at: null,
    duration_ms: 30000,
    message_count: 4,
    agent_id: agentId,
    qa_grade: qaGrade,
    recording: { available: false, size: null, url: null },
    summary: {
      profile_id: "workstation_rental",
      supplier_name: supplier,
      recommended_model: null,
      price: null,
      stock: null,
      invoice: null,
      contact: null,
      outcome: null,
      hangup_reason: null,
      agent_id: agentId,
      qa_grade: qaGrade,
    },
  });

  const rows = [
    mkRow("c1", "ag_ws", "A", "优易"),
    mkRow("c2", "ag_ws", "D", "易点云"),
    mkRow("c3", "ag_plc", "F", "雷赛"),
    mkRow("c4", null, null, "未知厂家"),
  ];

  assert.deepEqual(extractAvailableAgentIds(rows), ["ag_plc", "ag_ws"]);
  assert.deepEqual(
    filterCallRows(rows, { agentId: "ag_ws", qaGrade: "all", query: "" }).map((r) => r.id),
    ["c1", "c2"],
  );
  assert.deepEqual(
    filterCallRows(rows, { agentId: "all", qaGrade: "D", query: "" }).map((r) => r.id),
    ["c2"],
  );
  assert.deepEqual(
    filterCallRows(rows, { agentId: "all", qaGrade: "ungraded", query: "" }).map((r) => r.id),
    ["c4"],
  );
});
