import test from "node:test";
import assert from "node:assert/strict";

import {
  buildClonedVoiceId,
  cloneVoiceWithMinimax,
} from "../lib/inquiry-v2/voice-clone-core.ts";
import { buildOpeningAuditionRequest } from "../lib/inquiry-v2/agent-workbench-helpers.ts";

test("buildClonedVoiceId generates valid MiniMax voice_id", () => {
  const id = buildClonedVoiceId("ag_workstation_01");
  assert.match(id, /^[a-zA-Z][a-zA-Z0-9_-]{7,}$/);
});

test("cloneVoiceWithMinimax validates agent_id, audio file, and MINIMAX_API_KEY", async () => {
  const dummyBlob = new Blob([new Uint8Array([1, 2, 3, 4])], { type: "audio/webm" });

  const r1 = await cloneVoiceWithMinimax({ agentId: "", file: dummyBlob, apiKey: "k" });
  assert.equal(r1.status, 400);
  assert.equal(r1.body.error, "agent_id_required");

  const r2 = await cloneVoiceWithMinimax({ agentId: "ag_1", file: null, apiKey: "k" });
  assert.equal(r2.status, 400);
  assert.equal(r2.body.error, "audio_file_required");

  const r3 = await cloneVoiceWithMinimax({ agentId: "ag_1", file: dummyBlob, apiKey: "" });
  assert.equal(r3.status, 503);
  assert.equal(r3.body.error, "minimax_not_configured");
});

test("cloneVoiceWithMinimax uploads file and clones voice via MiniMax API", async () => {
  const calls = [];
  const fakeFetch = async (url, init) => {
    calls.push({ url, method: init?.method, headers: init?.headers, body: init?.body });
    if (url.endsWith("/v1/files/upload")) {
      return new Response(
        JSON.stringify({ file: { file_id: 987654321 }, base_resp: { status_code: 0, status_msg: "success" } }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    if (url.endsWith("/v1/voice_clone")) {
      return new Response(
        JSON.stringify({ base_resp: { status_code: 0, status_msg: "success" } }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    throw new Error(`unexpected url: ${url}`);
  };

  const dummyBlob = new Blob([new Uint8Array([1, 2, 3, 4])], { type: "audio/wav" });
  const res = await cloneVoiceWithMinimax({
    agentId: "ag_ws_1",
    file: dummyBlob,
    fileName: "sample.wav",
    previewText: "您好，请问工作站怎么租？",
    apiKey: "test-minimax-key",
    fetchFn: fakeFetch,
  });

  assert.equal(res.status, 200);
  assert.equal(res.body.ok, true);
  assert.equal(res.body.file_id, "987654321");
  assert.match(res.body.voice_id, /^pv_clone_/);
  assert.equal(calls.length, 2);
  assert.ok(calls[0].url.endsWith("/v1/files/upload"));
  assert.ok(calls[1].url.endsWith("/v1/voice_clone"));
  const clonePayload = JSON.parse(calls[1].body);
  assert.equal(clonePayload.file_id, 987654321);
  assert.equal(clonePayload.voice_id, res.body.voice_id);
  assert.equal(clonePayload.text, "您好，请问工作站怎么租？");
});

test("cloneVoiceWithMinimax returns 502 when MiniMax API reports error", async () => {
  const fakeFetch = async () =>
    new Response(
      JSON.stringify({ base_resp: { status_code: 1004, status_msg: "bad audio" } }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );

  const dummyBlob = new Blob([new Uint8Array([1, 2, 3, 4])], { type: "audio/wav" });
  const res = await cloneVoiceWithMinimax({
    agentId: "ag_ws_1",
    file: dummyBlob,
    apiKey: "test-minimax-key",
    fetchFn: fakeFetch,
  });
  assert.equal(res.status, 502);
  assert.equal(res.body.error, "minimax_upload_failed");
});

test("buildOpeningAuditionRequest forwards custom voice_id and omits default", () => {
  const custom = buildOpeningAuditionRequest({
    opening_template: "您好",
    voice_id: "pv_clone_abc12345",
  });
  assert.equal(custom?.voice_id, "pv_clone_abc12345");

  const def = buildOpeningAuditionRequest({
    opening_template: "您好",
    voice_id: "default",
  });
  assert.equal("voice_id" in (def ?? {}), false);
});
