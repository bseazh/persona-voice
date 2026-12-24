/**
 * Pure erasable TypeScript helpers for CCGPT S3 pages:
 * - /consult-v2/agents/knowledge
 * - /consult-v2/agents/tools (5 Tab)
 * - /consult-v2/agents/intentions
 * - /consult-v2/lines
 * Zero React/Next/DOM imports so node:test can execute directly.
 */

export interface ToolTabDescriptor {
  id: "skills" | "plugins" | "templates" | "voices" | "http";
  label: string;
  count: number;
}

export function previewSentenceChunks(content: string, maxChars = 500): string[] {
  const raw = String(content ?? "").trim();
  if (!raw || maxChars <= 0) return [];

  const parts = raw
    .split(/(?<=[。\n！？!?])/)
    .filter((p) => p && p.trim().length > 0);
  if (parts.length === 0) return [];

  const chunks: string[] = [];
  let buf = "";

  for (const part of parts) {
    if (part.length > maxChars) {
      if (buf.trim()) {
        chunks.push(buf.trim());
        buf = "";
      }
      for (let i = 0; i < part.length; i += maxChars) {
        const piece = part.slice(i, i + maxChars).trim();
        if (piece) chunks.push(piece);
      }
      continue;
    }
    if (buf.length > 0 && buf.length + part.length > maxChars) {
      chunks.push(buf.trim());
      buf = "";
    }
    buf += part;
  }
  if (buf.trim()) chunks.push(buf.trim());
  return chunks;
}

export function buildToolTabs(counts: {
  skills?: number;
  plugins?: number;
  templates?: number;
  voices?: number;
  httpCalls?: number;
}): ToolTabDescriptor[] {
  return [
    { id: "skills", label: "技能", count: counts.skills ?? 0 },
    { id: "plugins", label: "插件", count: counts.plugins ?? 0 },
    { id: "templates", label: "提示词模板", count: counts.templates ?? 0 },
    { id: "voices", label: "音色", count: counts.voices ?? 0 },
    { id: "http", label: "数据调用", count: counts.httpCalls ?? 0 },
  ];
}

export function defaultIntentionColors(): Record<"A" | "B" | "C" | "D" | "E" | "F", string> {
  return {
    A: "#33b028",
    B: "#4f7afd",
    C: "#7f838f",
    D: "#ffb025",
    E: "#ff5050",
    F: "#6e6efb",
  };
}

const BLOCKED_METADATA_HOSTS = new Set([
  "169.254.169.254",
  "metadata.google.internal",
  "100.100.100.200",
]);

export function isBlockedMetadataHost(urlStr: string): boolean {
  try {
    const parsed = new URL(urlStr);
    const host = parsed.hostname.toLowerCase();
    return BLOCKED_METADATA_HOSTS.has(host);
  } catch {
    return false;
  }
}

export const BUILTIN_VOICE_PRESETS = [
  {
    id: "minimax_moss_male",
    provider: "MiniMax MOSS",
    name: "沉稳男声 · 采购专员",
    sampleText: "您好，我们这边想采购一批工作站设备，请问有现货吗？",
  },
  {
    id: "qwen_warm_24k",
    provider: "通义千问 24k",
    name: "温和女声 · 商务助理",
    sampleText: "好的收到，麻烦您确认一下含13%专票的月租价格。",
  },
  {
    id: "custom_mock_8k",
    provider: "自研电话音色",
    name: "8kHz 线路优化音色",
    sampleText: "没问题，我晚点加您微信，您把报价单发我就行。",
  },
];
