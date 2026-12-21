/**
 * M10 · 话术配置台纯逻辑（默认配置 / 体积护栏 / 指纹失效）。
 *
 * buyer-talk 4.10（M6）：预览改由后端同一份代码渲染（driver `prompt-preview`
 * → build_chat_brain_prompt，B8 parity 测试钉住），本模块不再另写一份渲染；
 * 可配置项只剩开场句；localStorage 话术带基线指纹，任务默认话术更新后自动失效。
 */
import type { CallTaskView, PromptConfigView } from "./types";

export const PROMPT_CFG_STORAGE_KEY = "m10-phone-prompt-config";

export const DEFAULT_OPENING_TEMPLATE =
  "喂你好，请问你们这边工作站出租吗？";

export function defaultPromptConfigForTask(task: CallTaskView): PromptConfigView {
  // buyer-talk 4.10：问题清单/风格/边界编辑器已删——电话不读这些字段；
  // 可配置的只剩开场句；优先取当前任务模板自带的 opening_template，不再强行覆盖为工作站文案。
  const templateOpening =
    typeof task?.prompt_config?.opening_template === "string" &&
    task.prompt_config.opening_template.trim()
      ? task.prompt_config.opening_template.trim()
      : DEFAULT_OPENING_TEMPLATE;
  return {
    decision_mode: "llm_driven",
    opening_template: templateOpening,
  };
}

function fingerprint(text: string): string {
  let hash = 5381;
  for (let i = 0; i < text.length; i += 1) hash = ((hash << 5) + hash + text.charCodeAt(i)) >>> 0;
  return hash.toString(36);
}

/** 任务自带话术优先，其次前端默认生成 —— 与页面初始化逻辑一致。 */
export function taskPromptConfigBase(task: CallTaskView): PromptConfigView {
  return task.prompt_config ?? defaultPromptConfigForTask(task);
}

export function promptConfigFingerprint(task: CallTaskView): string {
  return fingerprint(JSON.stringify(taskPromptConfigBase(task)));
}

/** 存入 localStorage 的信封：{ v, base: 基线指纹, cfg }。 */
export function serializePromptConfig(task: CallTaskView, cfg: PromptConfigView): string {
  return JSON.stringify({ v: 1, base: promptConfigFingerprint(task), cfg });
}

export interface StoredPromptConfig {
  cfg: PromptConfigView;
  /** true = 用的是浏览器里保存的版本 */
  fromStorage: boolean;
  /** true = 存在旧版本但已失效（基线话术变过 / 旧格式），调用方可提示并清理 */
  stale: boolean;
}

/**
 * 读 localStorage 里的配置台话术。只有「保存时的任务默认话术」与当前任务默认话术
 * 一致才沿用；否则（profile 更新、任务切换、M10 旧格式裸对象）视为过期，回退到
 * 任务默认话术 —— 避免浏览器里的旧话术悄悄覆盖新上线的话术。
 */
export function loadStoredPromptConfig(task: CallTaskView, raw: string | null): StoredPromptConfig {
  const base = taskPromptConfigBase(task);
  if (!raw) return { cfg: base, fromStorage: false, stale: false };
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return { cfg: base, fromStorage: false, stale: true };
  }
  if (
    parsed &&
    typeof parsed === "object" &&
    (parsed as { v?: unknown }).v === 1 &&
    typeof (parsed as { base?: unknown }).base === "string" &&
    (parsed as { cfg?: unknown }).cfg &&
    typeof (parsed as { cfg?: unknown }).cfg === "object"
  ) {
    const envelope = parsed as { v: 1; base: string; cfg: PromptConfigView };
    if (envelope.base === promptConfigFingerprint(task)) {
      return { cfg: envelope.cfg, fromStorage: true, stale: false };
    }
    return { cfg: base, fromStorage: false, stale: true };
  }
  return { cfg: base, fromStorage: false, stale: true };
}

/**
 * dial 提交前的 20KB 体积护栏（与 /api/inquiry-v2/phone/dial 服务端校验一致）。
 * 返回 null=通过；否则返回超限提示文案。
 */
export const PROMPT_CALL_TASK_LIMIT_BYTES = 20 * 1024;

export function checkCallTaskSize(callTask: unknown): string | null {
  const size = JSON.stringify(callTask).length;
  if (size > PROMPT_CALL_TASK_LIMIT_BYTES) {
    return `call_task 体积 ${size} 字节超过 20KB 上限，请精简话术/规则内容`;
  }
  return null;
}
