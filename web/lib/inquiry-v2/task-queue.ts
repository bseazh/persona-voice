/**
 * FR-014 · Phase 5 服务端任务队列：web 侧纯函数（与 driver.py 约定一一对应）。
 *
 * - `supplierSessionIdFromCallTask`：拨号时把通话任务关联回询价任务里的那一家，
 *   写进 consult_sessions.template.supplier_session_id。
 * - `mapCallOutcomeToStatus`：CallResult.call_outcome -> supplier_sessions 五值状态
 *   （pending/confirmed/dialing/done/callback），映射表与 Python 侧
 *   `CALL_OUTCOME_STATUS_MAP` 保持一致。
 * - `extractCallResultPayload`：从 voice.v2_call_result 事件（含落盘引用）里
 *   解出 call_result 对象。
 */

const UUID_RE = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

/** 供应商会话编号约定：<任务编号>__<供应商编号>（与 CallTaskSpec.call_task_id 一致）。 */
export function supplierSessionIdFromCallTask(
  callTask: unknown,
): string | null {
  if (!callTask || typeof callTask !== "object") return null;
  const id = (callTask as { call_task_id?: unknown }).call_task_id;
  return typeof id === "string" && id.trim() ? id.trim() : null;
}

/** call_outcome -> 五值状态：待回电映射 callback，其余已结束的通话映射 done。 */
export function mapCallOutcomeToStatus(
  callOutcome: unknown,
): "done" | "callback" {
  return callOutcome === "pending_callback" ? "callback" : "done";
}

type MaybeSpilled = {
  spilled?: unknown;
  ref?: unknown;
  call_result?: unknown;
};

/** 事件引用合法：只有文件名（<event_id>.json），不接受任意路径。 */
export function spilledEventRef(payload: unknown): string | null {
  if (!payload || typeof payload !== "object") return null;
  const body = payload as MaybeSpilled;
  return body.spilled === true &&
    typeof body.ref === "string" &&
    /^[0-9a-f-]{36}\.json$/.test(body.ref)
    ? body.ref
    : null;
}

/**
 * 从 v2_call_result 事件 payload 里解出 call_result：
 * 溢出时读回落盘文件，否则直接取 payload.call_result。
 * 返回 null 表示这条事件里没有可用的通话结果。
 */
export async function extractCallResultPayload(
  payload: unknown,
  readSpilled: (ref: string) => Promise<unknown>,
): Promise<Record<string, unknown> | null> {
  if (!payload || typeof payload !== "object") return null;
  const ref = spilledEventRef(payload);
  const source = ref ? await readSpilled(ref) : payload;
  if (!source || typeof source !== "object") return null;
  const callResult = (source as MaybeSpilled).call_result;
  if (!callResult || typeof callResult !== "object") return null;
  const result = callResult as Record<string, unknown>;
  // 最小完整性：主脑结果必带 parent_task_id / supplier_id / call_task_id。
  const hasIds =
    typeof result.parent_task_id === "string" &&
    UUID_RE.test(result.parent_task_id) &&
    typeof result.supplier_id === "string" &&
    result.supplier_id.trim().length > 0 &&
    typeof result.call_task_id === "string" &&
    result.call_task_id.trim().length > 0;
  return hasIds ? result : null;
}
