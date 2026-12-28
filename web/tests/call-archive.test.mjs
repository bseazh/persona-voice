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
  readMessageText,
  readSpilledPayload,
  resolveEventPayload,
} from "../lib/inquiry-v2/call-archive.ts";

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
