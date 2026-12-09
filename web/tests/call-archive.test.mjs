// FR-009 通话档案回归：六类记录拼装 / 溢出内容读回 / 引用只接受文件名。
// 运行：node --test web/tests/*.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";

import {
  buildCallArchive,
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
