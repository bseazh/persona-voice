import assert from "node:assert/strict";
import test from "node:test";

import {
  buildBadCaseExtractPayload,
  buildCallRedialHref,
  buildCallsCsv,
  buildCallsMarkdown,
} from "../lib/inquiry-v2/calls-export.ts";

test("buildCallRedialHref builds phone URL with agent_id and number, omitting empty params and never carrying session_id", () => {
  assert.equal(
    buildCallRedialHref({ agentId: "ag_1", phoneNumber: "19221659824" }),
    "/consult-v2/phone?agent_id=ag_1&number=19221659824",
  );
  assert.equal(
    buildCallRedialHref({ agentId: "  ag_2 ", phoneNumber: " 13802559061 " }),
    "/consult-v2/phone?agent_id=ag_2&number=13802559061",
  );
  assert.equal(
    buildCallRedialHref({ agentId: null, phoneNumber: "19221659824" }),
    "/consult-v2/phone?number=19221659824",
  );
  assert.equal(
    buildCallRedialHref({ agentId: "ag_1", phoneNumber: "" }),
    "/consult-v2/phone?agent_id=ag_1",
  );
  assert.equal(
    buildCallRedialHref({ agentId: "", phoneNumber: null }),
    "/consult-v2/phone",
  );

  // Even if caller passes extra fields like sessionId, it must never leak into the URL.
  const href = buildCallRedialHref({
    agentId: "ag_1",
    phoneNumber: "19221659824",
    sessionId: "sess-old-123",
  });
  assert.equal(href.includes("session_id"), false);
  assert.equal(href.includes("sess-old-123"), false);
});

test("buildBadCaseExtractPayload maps supplier->customer, preserves session_id, and returns null on 0 customer turns", () => {
  const payload = buildBadCaseExtractPayload({
    call_id: "call-ws-001",
    header: {
      id: "call-ws-001",
      title: "星云算力租赁",
      agent_id: "ag_ws_1",
    },
    transcript: [
      { message_id: "m1", speaker: "agent", text: "您好，咨询工作站租赁" },
      { message_id: "m2", speaker: "supplier", text: "我们只有按年租，没有月租" },
      { message_id: "m3", speaker: "agent", text: "好的谢谢" },
    ],
  });

  assert.deepEqual(payload, {
    action: "extract",
    session_id: "call-ws-001",
    title: "星云算力租赁",
    agent_id: "ag_ws_1",
    transcript: [
      { role: "ai", text: "您好，咨询工作站租赁" },
      { role: "customer", text: "我们只有按年租，没有月租" },
      { role: "ai", text: "好的谢谢" },
    ],
  });

  // 0 customer turns -> null
  assert.equal(
    buildBadCaseExtractPayload({
      call_id: "call-empty-1",
      header: { id: "call-empty-1", title: "无人接听", agent_id: "ag_ws_1" },
      transcript: [],
    }),
    null,
  );
  assert.equal(
    buildBadCaseExtractPayload({
      call_id: "call-ai-only",
      header: { id: "call-ai-only", title: "仅AI开场白", agent_id: "ag_ws_1" },
      transcript: [
        { message_id: "m1", speaker: "agent", text: "您好，请问有人吗？" },
        { message_id: "m2", speaker: "supplier", text: "   " },
      ],
    }),
    null,
  );
  assert.equal(buildBadCaseExtractPayload(null), null);
});

test("buildCallsCsv and buildCallsMarkdown support hangup reason, QA grade, and dynamic workstation quote columns", () => {
  const workstationRows = [
    {
      id: "ws-call-1",
      title: "星云算力（深圳）",
      status: "closed",
      voice_state: "ended",
      phone_number: "13900001111",
      reason: "all_questions_answered",
      created_at: "2026-12-28T09:00:00.000Z",
      ended_at: "2026-12-28T09:02:00.000Z",
      duration_ms: 120000,
      message_count: 10,
      qa_grade: "B",
      recording: { available: true, size: 102400, url: "/api/inquiry-v2/calls/ws-call-1/recording" },
      summary: {
        profile_id: "workstation_rental",
        supplier_name: "星云算力（深圳）",
        recommended_model: "双路4090工作站 128G",
        price: "3200元/月",
        stock: "2台现货，次日送达",
        invoice: "含税13%专票",
        contact: "李总 13900001111",
        outcome: "completed",
        hangup_reason: "normal_completion",
        qa_grade: "B",
        quote_summary: "押一付一，含上门维保",
      },
    },
  ];

  const csv = buildCallsCsv(workstationRows);
  assert.match(csv, /挂断原因/);
  assert.match(csv, /质检评级/);
  assert.match(csv, /报价\/交付摘要/);
  assert.match(csv, /星云算力（深圳）/);
  assert.match(csv, /双路4090工作站 128G/);
  assert.match(csv, /3200元\/月/);
  assert.match(csv, /正常结束/);
  assert.match(csv, /,B,/);
  assert.match(csv, /押一付一，含上门维保/);

  const md = buildCallsMarkdown(workstationRows);
  assert.match(md, /挂断原因/);
  assert.match(md, /质检评级/);
  assert.match(md, /报价\/交付摘要/);
  assert.match(md, /星云算力（深圳）/);
  assert.match(md, /双路4090工作站 128G/);
  assert.match(md, /正常结束/);
  assert.match(md, /\| B \|/);
  assert.match(md, /押一付一，含上门维保/);
});
