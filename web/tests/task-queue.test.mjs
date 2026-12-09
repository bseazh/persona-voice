// FR-014 阶段 5 · 服务端任务队列 web 侧纯函数：拨号关联、call_outcome 映射、
// v2_call_result 事件解析（含落盘引用读回）。
// 运行：node --test web/tests/*.test.mjs
import test from "node:test";
import assert from "node:assert/strict";

import {
  extractCallResultPayload,
  mapCallOutcomeToStatus,
  spilledEventRef,
  supplierSessionIdFromCallTask,
} from "../lib/inquiry-v2/task-queue.ts";

const UUID = "11111111-2222-3333-4444-555555555555";

test("supplierSessionIdFromCallTask uses the call_task_id convention", () => {
  assert.equal(
    supplierSessionIdFromCallTask({
      call_task_id: `${UUID}__sup_youyi`,
      parent_task_id: UUID,
    }),
    `${UUID}__sup_youyi`,
  );
});

test("supplierSessionIdFromCallTask rejects malformed call tasks", () => {
  assert.equal(supplierSessionIdFromCallTask(null), null);
  assert.equal(supplierSessionIdFromCallTask({}), null);
  assert.equal(supplierSessionIdFromCallTask({ call_task_id: "   " }), null);
  assert.equal(supplierSessionIdFromCallTask("not-an-object"), null);
});

test("mapCallOutcomeToStatus follows the five-value status convention", () => {
  assert.equal(mapCallOutcomeToStatus("pending_callback"), "callback");
  assert.equal(mapCallOutcomeToStatus("completed"), "done");
  assert.equal(mapCallOutcomeToStatus("pending_written_quote"), "done");
  assert.equal(mapCallOutcomeToStatus("not_matched"), "done");
  assert.equal(mapCallOutcomeToStatus("contact_only"), "done");
  // 未知值按已结束处理，绝不映射回旧值 in_progress/completed。
  assert.equal(mapCallOutcomeToStatus(undefined), "done");
});

test("spilledEventRef only accepts bare file names", () => {
  assert.equal(spilledEventRef({ spilled: true, ref: `${UUID}.json` }), `${UUID}.json`);
  assert.equal(spilledEventRef({ spilled: true, ref: "../etc/passwd" }), null);
  assert.equal(spilledEventRef({ spilled: true, ref: "not-a-uuid.json" }), null);
  assert.equal(spilledEventRef({ spilled: false, ref: `${UUID}.json` }), null);
  assert.equal(spilledEventRef(null), null);
});

test("extractCallResultPayload reads a spilled payload back from disk", async () => {
  const callResult = {
    call_task_id: `${UUID}__sup_youyi`,
    parent_task_id: UUID,
    supplier_id: "sup_youyi",
    supplier_name: "优易电脑租赁",
    call_outcome: "completed",
  };
  const result = await extractCallResultPayload(
    { spilled: true, ref: `${UUID}.json` },
    async (ref) => (ref === `${UUID}.json` ? { call_result: callResult } : null),
  );
  assert.deepEqual(result, callResult);
});

test("extractCallResultPayload returns null for unusable events", async () => {
  const readNothing = async () => null;
  // 没有结果对象
  assert.equal(await extractCallResultPayload({ foo: 1 }, readNothing), null);
  // 结果缺关键字段（parent_task_id 不是 UUID）
  assert.equal(
    await extractCallResultPayload(
      { call_result: { parent_task_id: "oops", supplier_id: "sup_youyi", call_task_id: "t" } },
      readNothing,
    ),
    null,
  );
  // 引用读回失败
  assert.equal(
    await extractCallResultPayload({ spilled: true, ref: `${UUID}.json` }, readNothing),
    null,
  );
  // 空 payload
  assert.equal(await extractCallResultPayload(null, readNothing), null);
});
