// FR-009 通话档案回归：六类记录拼装 / 溢出内容读回 / 引用只接受文件名。
// 运行：node --test web/tests/*.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";

import {
  buildCallArchive,
  buildTurnTrace,
  extractCallSummary,
  readMessageText,
  readSpilledPayload,
  resolveEventPayload,
} from "../lib/inquiry-v2/call-archive.ts";
import { classifyHangupReason } from "../lib/inquiry-v2/phone-presets.ts";

const CALL_ID = "11111111-1111-1111-1111-111111111111";

const session = {
  id: CALL_ID,
  title: "深圳工作站租赁询价",
  mode: "phone",
  status: "closed",
  voice_state: "ended",
  phone_number: "13660199577",
  reason: "farewell_played",
  created_at: "2026-12-09T12:00:00.000Z",
  ended_at: "2026-12-09T12:03:00.000Z",
  duration_ms: "180000",
  template: { id: "procurement-inquiry-v2", title: "工作站租赁询价", version: 3 },
  report: { summary: "对方报了半年价" },
};

const messages = [
  { id: "m-agent-1", role: "assistant", text: "您好，想了解工作站租赁。", interrupted: false, created_at: "2026-12-09T12:00:05.000Z" },
  { id: "m-user-1", role: "user", text: "可以，半年一千一个月含税。", interrupted: true, created_at: "2026-12-09T12:00:20.000Z" },
  { id: "m-agent-2", role: "assistant", text: "明白，我复述一下。", interrupted: false, created_at: "2026-12-09T12:00:25.000Z" },
];

const events = [
  { seq: 1, kind: "voice.benchmark_config", turn_id: null, payload: { llm_model: "qwen-plus" }, created_at: "2026-12-09T12:00:01.000Z" },
  { seq: 2, kind: "voice.turn_policy_decision", turn_id: 0, payload: { action: "llm" }, created_at: "2026-12-09T12:00:20.000Z" },
  { seq: 3, kind: "voice.turn_played_summary", turn_id: 0, payload: { interrupted: true }, created_at: "2026-12-09T12:00:26.000Z" },
  { seq: 4, kind: "voice.call_archive", turn_id: null, payload: { reason: "farewell_played", recording: { file: CALL_ID + ".wav", path: "/var/spool/asterisk/monitor/" + CALL_ID + ".wav" } }, created_at: "2026-12-09T12:03:00.000Z" },
];

test("档案一次返回六类记录", () => {
  const archive = buildCallArchive({
    session,
    messages,
    events,
    config: events[0].payload,
    archive: events[3].payload,
    result: { call_result: { hangup_reason: "normal_completion", channel: "l3_sip_phone" } },
  });

  assert.ok(archive.header.id);
  for (const key of ["header", "config", "turns", "transcript", "recording", "result"]) {
    assert.ok(key in archive, `缺少 ${key}`);
  }
  assert.equal(archive.call_id, CALL_ID);
  assert.equal(archive.header.template_version, 3);
  assert.equal(archive.header.duration_ms, 180000);
  assert.deepEqual(archive.config, { llm_model: "qwen-plus" });
  assert.equal(archive.recording.file, CALL_ID + ".wav");
  assert.equal(archive.result.call_result.channel, "l3_sip_phone");
  assert.deepEqual(archive.result.report, session.report);
});

test("逐轮记录按轮次编号归并，逐字稿保留打断标记", () => {
  const archive = buildCallArchive({ session, messages, events });

  assert.deepEqual(archive.turns.map((t) => t.turn_id), [0]);
  assert.equal(archive.turns[0].events.length, 2);
  assert.deepEqual(
    archive.transcript.map((m) => [m.message_id, m.turn_id, m.speaker, m.interrupted]),
    [
      ["m-agent-1", null, "agent", false],
      ["m-user-1", 0, "supplier", true],
      ["m-agent-2", 0, "agent", false],
    ],
  );
});

test("没有归档事件时不编造录音位置", () => {
  const archive = buildCallArchive({ session, messages, events: [], result: null });
  assert.equal(archive.recording, null);
  assert.equal(archive.result.call_result, null);
  assert.equal(archive.result.hangup_reason, "farewell_played");
});

test("落文件的 payload 能按引用读回", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "call-archive-"));
  const payload = { call_result: { transcript: [{ text: "很长的逐字稿" }] } };
  await writeFile(path.join(root, CALL_ID + ".json"), JSON.stringify(payload), "utf8");

  const resolved = await resolveEventPayload({ spilled: true, ref: CALL_ID + ".json" }, root);
  assert.deepEqual(resolved, payload);
  assert.deepEqual(await readSpilledPayload(CALL_ID + ".json", root), payload);
});

test("只接受文件名引用，目录穿越与缺失文件都退回 null", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "call-archive-"));
  await writeFile(path.join(root, CALL_ID + ".json"), JSON.stringify({ ok: 1 }), "utf8");

  assert.equal(await readSpilledPayload("../" + CALL_ID + ".json", root), null);
  assert.equal(await readSpilledPayload("/etc/passwd", root), null);
  assert.equal(await readSpilledPayload(CALL_ID + ".json", path.join(root, "missing")), null);
  assert.deepEqual(await resolveEventPayload({ spilled: false, ref: CALL_ID + ".json" }, root), {
    spilled: false,
    ref: CALL_ID + ".json",
  });
});

test("超长逐字稿的正文按 text_ref 读回，缺文件时退回前缀", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "call-archive-"));
  await writeFile(path.join(root, CALL_ID + "-text.txt"), "完整正文", "utf8");

  assert.equal(await readMessageText({ text: "前缀", text_ref: CALL_ID + "-text.txt" }, root), "完整正文");
  assert.equal(await readMessageText({ text: "前缀", text_ref: CALL_ID + "-text.txt" }, path.join(root, "x")), "前缀");
  assert.equal(await readMessageText({ text: "前缀" }, root), "前缀");
});

// ── 全链路白盒回放：与 services/conversation/archive.py 共用同一夹具，拼装规则两边必须一致 ──
const TRACE_FIXTURE = JSON.parse(
  readFileSync(new URL("../../tests/inquiry/l1_scenarios/turn_trace_fixture.json", import.meta.url), "utf8"),
).events;

test("白盒回放：一轮一卡，两条快照按 turn_seq 配对，turn_id 取 output 的", () => {
  const cards = buildTurnTrace(TRACE_FIXTURE);
  assert.deepEqual(
    cards.map((c) => c.kind),
    // 前 4 张真机（unified）；后 3 张文字侧（text）：复读重生成的那次单独成卡
    ["llm", "llm", "canned", "skip", "llm", "llm", "canned"],
  );
  const [first, second] = cards;
  assert.equal(first.user_text, "哪里？");
  assert.equal(first.turn_seq, 1);
  assert.equal(first.output.turn_seq, 1);
  assert.equal(first.turn_id, 1, "turn_id 是回合结束后读到的 core.turn_id");
  assert.equal(first.turn_mode, "respond_only");
  assert.equal(first.turn_mode_reason, "short_question");
  assert.match(first.context.situation, /本轮模式：纯回应/);
  assert.deepEqual(first.goal_before.missing, ["是否有国产替代方案", "推荐替代型号", "含税价格"]);
  assert.equal(second.repeat_guard_fired, true);
  assert.equal(second.output.read_note, "确认身份|愿聊|报来意");
});

test("白盒回放：实际播出、时延、账本贴到对应的轮上；固定句轮不调主脑也有卡", () => {
  const cards = buildTurnTrace(TRACE_FIXTURE);
  const [first, second, canned] = cards;
  assert.equal(first.played.actual_played_text, "我这边是想找显控科技，请问是你们吗？");
  assert.equal(first.latency.e2e_latency, 1.384);
  assert.equal(first.ledger_after.goals, undefined, "第 1 轮账本没更新，不能贴第 2 轮的");
  assert.equal(second.ledger_after.goals[1].value, "TH");
  assert.equal(second.ledger_after.extract_latency, 2.74);
  assert.equal(canned.policy_reason, "hello_ladder_1");
  assert.equal(canned.context, null);
  assert.equal(canned.played.actual_played_text, "哎，在的。");
});

test("白盒回放（文字侧）：被复读守卫丢弃的那次单独成卡，账本结果落在同一张卡，固定句轮靠 policy_action 成卡", () => {
  const cards = buildTurnTrace(TRACE_FIXTURE);
  const [, , , , discarded, kept, textCanned] = cards;
  assert.equal(discarded.entry, "text");
  assert.equal(discarded.output.final, false);
  assert.equal(discarded.repeat_guard_fired, false);
  assert.equal(discarded.goal_after, null, "被丢弃的那次不带账本结果");
  assert.equal(kept.repeat_guard_fired, true);
  assert.match(kept.context.repeat_guard, /你上一句刚说过/);
  assert.equal(kept.output.final, true);
  assert.equal(kept.output.regenerated, true);
  assert.deepEqual(kept.goal_after.confirmed, ["同意加微信"]);
  assert.equal(kept.user_text, discarded.user_text, "同一轮的两次调用，对方是同一句话");
  assert.equal(textCanned.kind, "canned");
  assert.equal(textCanned.policy_reason, "hello_ladder_1");
  assert.equal(textCanned.output.tts_text, "哎，在的。");
  assert.equal(textCanned.played, null, "文字侧没有播出事件");
});

test("白盒回放：上线前的电话 trace 为空数组，不编造", () => {
  const archive = buildCallArchive({
    session,
    messages: [],
    events: [{ seq: 1, kind: "voice.turn_policy_decision", payload: { action: "llm", reason: "normal" } }],
    result: null,
  });
  assert.deepEqual(archive.trace, []);
});

test("档案透出 telemetry.qa_status / qa_error / qa_report / score 与 header.agent_id", () => {
  const archive = buildCallArchive({
    session: {
      ...session,
      template: { id: "procurement-inquiry-v2", title: "工作站租赁询价", version: 3, agent_id: "agt-workstation-1" },
    },
    messages,
    events,
    result: {
      call_result: { hangup_reason: "normal_completion", channel: "l3_sip_phone" },
      qa_status: "pending_retry",
      qa_error: "TimeoutError",
      qa_report: null,
      score: null,
    },
  });

  assert.equal(archive.header.agent_id, "agt-workstation-1");
  assert.equal(archive.telemetry.qa_status, "pending_retry");
  assert.equal(archive.telemetry.qa_error, "TimeoutError");
  assert.equal(archive.telemetry.qa_report, null);
  assert.equal(archive.telemetry.score, null);

  const legacyArchive = buildCallArchive({ session, messages: [], events: [], result: null });
  assert.equal(legacyArchive.header.agent_id, null);
  assert.equal(legacyArchive.telemetry.qa_status, null);
  assert.equal(legacyArchive.telemetry.qa_error, null);
});

// ── P0-2：calls 列表溢出回读 + agent_id + qa_grade ─────────────────────────────
test("P0-2：溢出 >18KB 的 call_result_event 经 resolveEventPayload 后能完整提取 summary / agent_id / qa_grade", async () => {
  const root = await mkdtemp(path.join(tmpdir(), "call-summary-spill-"));
  const bigPadding = "补充说明".repeat(6000); // > 18KB
  const spilledPayload = {
    call_result: {
      call_outcome: "completed",
      hangup_reason: "normal_completion",
      offers: [
        {
          recommended_model: "双路4090工作站 128G",
          unit_price: "3200元/月",
          stock_status: "现货2台",
          invoice_support: "含税13%专票",
          notes: { written_quote_contact: "李总 13900001111", detail: bigPadding },
        },
      ],
    },
    qa_report: { grade: "B", tags: ["已报价"] },
  };
  await writeFile(path.join(root, CALL_ID + ".json"), JSON.stringify(spilledPayload), "utf8");

  const resolvedResult = await resolveEventPayload({ spilled: true, ref: CALL_ID + ".json" }, root);
  const summary = extractCallSummary(
    {
      agent_id: "agt-ws-001",
      call_task_spec: {
        profile_id: "workstation_rental",
        supplier: { name: "星云算力（深圳）" },
      },
    },
    resolvedResult,
  );

  assert.equal(summary.agent_id, "agt-ws-001");
  assert.equal(summary.qa_grade, "B");
  assert.equal(summary.supplier_name, "星云算力（深圳）");
  assert.equal(summary.recommended_model, "双路4090工作站 128G");
  assert.equal(summary.price, "3200元/月");
  assert.equal(summary.stock, "现货2台");
  assert.equal(summary.invoice, "含税13%专票");
  assert.equal(summary.contact, "李总 13900001111");
  assert.equal(summary.outcome, "completed");

  // 较新的 voice.qa_retry_completed 覆盖 qa_grade
  const summaryWithRetry = extractCallSummary(
    { agent_id: "agt-ws-001" },
    resolvedResult,
    {
      callResultSeq: 10,
      qaRetryEvent: { qa_status: "completed", qa_report: { grade: "A" } },
      qaRetrySeq: 12,
    },
  );
  assert.equal(summaryWithRetry.qa_grade, "A");

  // 旧于 v2_call_result 的 qa_retry_completed 不覆盖
  const summaryWithStaleRetry = extractCallSummary(
    { agent_id: "agt-ws-001" },
    resolvedResult,
    {
      callResultSeq: 10,
      qaRetryEvent: { qa_status: "completed", qa_report: { grade: "D" } },
      qaRetrySeq: 8,
    },
  );
  assert.equal(summaryWithStaleRetry.qa_grade, "B");
});

// ── P0-3：重试质检事件 voice.qa_retry_completed 刷新持久化 ─────────────────────
test("P0-3：buildCallArchive 优先采用较新的 voice.qa_retry_completed 更新 telemetry", () => {
  const retryScore = {
    status: "ok",
    total_score: 86,
    dimensions: { opening: 85, discovery: 88, objection: 84, closing: 87, compliance: 86 },
  };
  const archive = buildCallArchive({
    session,
    messages,
    events: [
      ...events,
      {
        seq: 10,
        kind: "voice.v2_call_result",
        payload: {
          call_result: { hangup_reason: "normal_completion" },
          qa_status: "pending_retry",
          qa_error: "TimeoutError",
          qa_report: null,
          score: null,
        },
      },
      {
        seq: 11,
        kind: "voice.qa_retry_completed",
        payload: {
          qa_status: "completed",
          qa_report: { grade: "A", tags: ["明确报价"], reason_summary: "信息齐全" },
          score: retryScore,
        },
      },
    ],
    result: {
      call_result: { hangup_reason: "normal_completion" },
      qa_status: "pending_retry",
      qa_error: "TimeoutError",
      qa_report: null,
      score: null,
    },
  });

  assert.equal(archive.telemetry.qa_status, "completed");
  assert.equal(archive.telemetry.qa_error, null);
  assert.equal(archive.telemetry.qa_report?.grade, "A");
  assert.deepEqual(archive.telemetry.score, retryScore);

  // 如果 qa_retry_completed 比 v2_call_result 旧，不覆盖
  const olderRetryArchive = buildCallArchive({
    session,
    messages,
    events: [
      {
        seq: 5,
        kind: "voice.qa_retry_completed",
        payload: {
          qa_status: "completed",
          qa_report: { grade: "D" },
          score: { status: "ok", total_score: 40 },
        },
      },
      {
        seq: 10,
        kind: "voice.v2_call_result",
        payload: {
          call_result: { hangup_reason: "normal_completion" },
          qa_status: "completed",
          qa_report: { grade: "B" },
          score: { status: "ok", total_score: 78 },
        },
      },
    ],
    result: {
      call_result: { hangup_reason: "normal_completion" },
      qa_status: "completed",
      qa_report: { grade: "B" },
      score: { status: "ok", total_score: 78 },
    },
  });
  assert.equal(olderRetryArchive.telemetry.qa_report?.grade, "B");
  assert.equal(olderRetryArchive.telemetry.score?.total_score, 78);
});

// ── P0-4：显式非默认挂断原因不被 normal_completion 覆盖 ───────────────────────
test("P0-4：buildCallArchive 中显式 session.reason 或 operator_hangup 事件不被 normal_completion 覆盖", () => {
  for (const explicitReason of [
    "operator_hangup",
    "agent_shutdown",
    "technical_error",
    "phone_rejected",
    "dial_rejected",
  ]) {
    const archive = buildCallArchive({
      session: { ...session, reason: explicitReason },
      messages,
      events,
      result: { call_result: { hangup_reason: "normal_completion" } },
    });
    assert.equal(
      archive.result.hangup_reason,
      explicitReason,
      `session.reason=${explicitReason} 不应被 normal_completion 覆盖`,
    );
  }

  const opEventArchive = buildCallArchive({
    session: { ...session, reason: "participant_disconnected" },
    messages,
    events: [...events, { seq: 9, kind: "operator_hangup", payload: { engine: "v2" } }],
    result: { call_result: { hangup_reason: "normal_completion" } },
  });
  assert.equal(opEventArchive.result.hangup_reason, "operator_hangup");
});

test("P0-4：classifyHangupReason 中显式非默认 reason 或事件不被 normal_completion 覆盖", () => {
  assert.equal(
    classifyHangupReason({
      reason: "operator_hangup",
      call_result: { hangup_reason: "normal_completion" },
    }).code,
    "operator_hangup",
  );
  for (const lineErrReason of ["agent_shutdown", "technical_error", "phone_rejected", "dial_rejected"]) {
    const view = classifyHangupReason({
      reason: lineErrReason,
      call_result: { hangup_reason: "normal_completion" },
    });
    assert.equal(view.code, "line_error", `status.reason=${lineErrReason} 不应被 normal_completion 覆盖`);
  }

  // 事件数组：voice.closed(agent_shutdown) + voice.v2_call_result(normal_completion)
  assert.equal(
    classifyHangupReason([
      { seq: 1, kind: "voice.closed", payload: { reason: "agent_shutdown" } },
      { seq: 2, kind: "voice.v2_call_result", payload: { call_result: { hangup_reason: "normal_completion" } } },
    ]).code,
    "line_error",
  );
  assert.equal(
    classifyHangupReason([
      { seq: 1, kind: "voice.dial_rejected", payload: {} },
      { seq: 2, kind: "voice.v2_call_result", payload: { call_result: { hangup_reason: "normal_completion" } } },
    ]).code,
    "line_error",
  );
});
