/**
 * Pure helper functions for /consult-v2/skills workbench (CCGPT P2).
 * Zero Node/React runtime imports so node:test runs directly on this file.
 */

export interface TriggerLeaf {
  trigger_type: string;
  params: Record<string, unknown>;
}

export interface TriggerGroupNode {
  logic: "AND" | "OR";
  conditions: Array<TriggerLeaf | TriggerGroupNode>;
}

export interface SkillActionEntry {
  action_type: string;
  params: Record<string, unknown>;
}

export interface SkillStepEntry {
  action_index: number;
  actions: SkillActionEntry[];
}

export interface ChipTone {
  fgVar: string;
  bgVar: string;
  label: string;
}

export interface PluginDraftInput {
  id: string;
  kind: "webhook" | "client" | "mcp";
  name: string;
  endpoint: string;
  method?: string;
  timeout_s: number;
  loading_voice?: string;
  headers?: Record<string, string>;
  input_schema?: Record<string, unknown>;
  output_schema?: Record<string, unknown>;
}

function isTriggerGroupNode(node: TriggerLeaf | TriggerGroupNode): node is TriggerGroupNode {
  return "logic" in node && Array.isArray((node as TriggerGroupNode).conditions);
}

/** Recursively normalize an AND/OR trigger group and drop empty conditions/groups. */
export function serializeTriggerGroup(group: TriggerGroupNode): TriggerGroupNode {
  const logic: "AND" | "OR" = group.logic === "OR" ? "OR" : "AND";
  const cleaned: Array<TriggerLeaf | TriggerGroupNode> = [];

  for (const node of group.conditions ?? []) {
    if (isTriggerGroupNode(node)) {
      const nested = serializeTriggerGroup(node);
      if (nested.conditions.length > 0) {
        cleaned.push(nested);
      }
    } else if (typeof node.trigger_type === "string" && node.trigger_type.trim().length > 0) {
      cleaned.push({
        trigger_type: node.trigger_type.trim(),
        params: node.params ? { ...node.params } : {},
      });
    }
  }

  return { logic, conditions: cleaned };
}

/** Move one action step from `fromIndex` to `toIndex` and renumber `action_index` from 1. */
export function reorderActionSteps(
  steps: SkillStepEntry[],
  fromIndex: number,
  toIndex: number,
): SkillStepEntry[] {
  const copy = steps.map((step) => ({
    action_index: step.action_index,
    actions: step.actions.map((a) => ({ action_type: a.action_type, params: { ...a.params } })),
  }));

  if (
    fromIndex >= 0 &&
    fromIndex < copy.length &&
    toIndex >= 0 &&
    toIndex < copy.length &&
    fromIndex !== toIndex
  ) {
    const [moved] = copy.splice(fromIndex, 1);
    copy.splice(toIndex, 0, moved);
  }

  return copy.map((step, idx) => ({
    ...step,
    action_index: idx + 1,
  }));
}

/** Map trigger/action category identifiers to CCGPT design-system --pv-chip-* tokens. */
export function getChipToneForTriggerCategory(category: string): ChipTone {
  switch (category) {
    case "temporal":
    case "environment":
      return {
        fgVar: "--pv-chip-silence-fg",
        bgVar: "--pv-chip-silence-bg",
        label: category === "temporal" ? "时间条件" : "环境参数",
      };
    case "call":
    case "model_override":
      return {
        fgVar: "--pv-chip-duration-fg",
        bgVar: "--pv-chip-duration-bg",
        label: category === "call" ? "通话事件" : "模型热切",
      };
    case "rule":
    case "outreach":
      return {
        fgVar: "--pv-chip-turns-fg",
        bgVar: "--pv-chip-turns-bg",
        label: category === "rule" ? "规则状态" : "触达通知",
      };
    case "profile":
    case "tool_call":
      return {
        fgVar: "--pv-chip-action-fg",
        bgVar: "--pv-chip-action-bg",
        label: category === "profile" ? "客户画像" : "工具调用",
      };
    case "special":
    case "flow":
      return {
        fgVar: "--pv-chip-silence-fg",
        bgVar: "--pv-chip-silence-bg",
        label: category === "special" ? "特殊信号" : "流程控制",
      };
    case "semantic":
    case "dialogue":
    default:
      return {
        fgVar: "--pv-chip-action-fg",
        bgVar: "--pv-chip-action-bg",
        label: category === "dialogue" ? "对话回应" : category === "semantic" ? "语义意图" : "扩展能力",
      };
  }
}

/** Validate and normalize a Webhook / Client / MCP plugin configuration payload. */
export function buildPluginPayload(input: PluginDraftInput): Required<
  Pick<PluginDraftInput, "id" | "kind" | "name" | "endpoint" | "method" | "timeout_s" | "loading_voice">
> & {
  headers: Record<string, string>;
  input_schema: Record<string, unknown>;
  output_schema: Record<string, unknown>;
} {
  const id = (input.id ?? "").trim();
  const name = (input.name ?? "").trim();
  const endpoint = (input.endpoint ?? "").trim();
  if (!id) throw new Error("插件 ID 不能为空");
  if (!name) throw new Error("插件名称不能为空");
  if (!endpoint) throw new Error("插件 endpoint 不能为空");

  const timeoutVal = Number(input.timeout_s);
  if (!Number.isFinite(timeoutVal) || timeoutVal < 0.5 || timeoutVal > 30.0) {
    throw new Error("timeout_s 必须在 0.5 ~ 30.0 秒之间");
  }

  const loadingVoice = (input.loading_voice ?? "").trim().slice(0, 60);
  const method = (input.method ?? "POST").trim().toUpperCase() || "POST";

  return {
    id,
    kind: input.kind,
    name,
    endpoint,
    method,
    timeout_s: timeoutVal,
    loading_voice: loadingVoice,
    headers: input.headers ? { ...input.headers } : {},
    input_schema: input.input_schema ? { ...input.input_schema } : {},
    output_schema: input.output_schema ? { ...input.output_schema } : {},
  };
}
