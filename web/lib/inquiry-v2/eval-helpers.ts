/**
 * Pure erasable TypeScript helpers for /consult-v2/eval and /consult-v2/calls.
 * Zero React / Next.js imports so Node 22+ test runner can import directly.
 */

export type BoundaryEvent = "no_response" | "noise" | "hangup";

export type BoundaryPayload = {
  action: "boundary";
  event: BoundaryEvent;
  state: {
    silence_hits: number;
  };
};

export type ComparePayload<P = unknown> = {
  action: "compare";
  prompts: P[];
  models: string[];
  script_name?: string;
  script_turns?: string[];
  save: boolean;
};

export type ClampedComparisonSelection<P, M> = {
  prompts: P[];
  models: M[];
  clamped: boolean;
  droppedPrompts: number;
  droppedModels: number;
};

export type RadarAxisPoint = {
  key: string;
  label: string;
  value: number;
  x: number;
  y: number;
  axisX: number;
  axisY: number;
};

export type RadarPolygonResult = {
  points: RadarAxisPoint[];
  pointsAttr: string;
};

export type QaBadgeInfo = {
  grade: string;
  label: string;
  fgToken: string;
  bgToken: string;
  fg: string;
  bg: string;
};

export type JumpTimestampItem = {
  timestamp_s?: number | null;
  started_at_s?: number | null;
  offset_s?: number | null;
  created_at?: string | null;
};

const VALID_BOUNDARY_EVENTS = new Set<string>(["no_response", "noise", "hangup"]);

const RADAR_AXIS_LABELS: Record<string, string> = {
  opening: "开场破冰",
  goal_coverage: "目标覆盖",
  spoken_conciseness: "口语精炼",
  interruption_control: "打断控制",
  hallucination_safety: "防幻觉",
};

const QA_GRADE_MAP: Record<string, QaBadgeInfo> = {
  A: {
    grade: "A",
    label: "A 明确意向",
    fgToken: "--pv-grade-a",
    bgToken: "--pv-grade-a-bg",
    fg: "#33b028",
    bg: "#f6ffed",
  },
  B: {
    grade: "B",
    label: "B 潜在意向",
    fgToken: "--pv-grade-b",
    bgToken: "--pv-grade-b-bg",
    fg: "#4f7afd",
    bg: "#f3f6ff",
  },
  C: {
    grade: "C",
    label: "C 无意向",
    fgToken: "--pv-grade-c",
    bgToken: "--pv-grade-c-bg",
    fg: "#7f838f",
    bg: "#f5f7fa",
  },
  D: {
    grade: "D",
    label: "D 需跟进",
    fgToken: "--pv-grade-d",
    bgToken: "--pv-grade-d-bg",
    fg: "#ffb025",
    bg: "#fffbe6",
  },
  E: {
    grade: "E",
    label: "E 强拒绝",
    fgToken: "--pv-grade-e",
    bgToken: "--pv-grade-e-bg",
    fg: "#ff5050",
    bg: "#fff1f0",
  },
  F: {
    grade: "F",
    label: "F 小助理",
    fgToken: "--pv-grade-f",
    bgToken: "--pv-grade-f-bg",
    fg: "#6e6efb",
    bg: "#f4f3ff",
  },
};

const QA_GRADE_FALLBACK: QaBadgeInfo = {
  grade: "—",
  label: "未质检",
  fgToken: "--pv-grade-c",
  bgToken: "--pv-grade-c-bg",
  fg: "#7f838f",
  bg: "#f5f7fa",
};

function roundCoord(value: number): number {
  if (!Number.isFinite(value)) return 0;
  const rounded = Math.round(value * 100) / 100;
  return Object.is(rounded, -0) ? 0 : rounded;
}

/**
 * Clamp prompt & model selections to at most maxPrompts x maxModels (default 6x6).
 */
export function clampComparisonSelection<P, M>(
  prompts: readonly P[],
  models: readonly M[],
  maxPrompts = 6,
  maxModels = 6,
): ClampedComparisonSelection<P, M> {
  const safePrompts = Array.isArray(prompts) ? prompts : [];
  const safeModels = Array.isArray(models) ? models : [];
  const promptLimit = Number.isFinite(maxPrompts) && maxPrompts > 0 ? Math.floor(maxPrompts) : 6;
  const modelLimit = Number.isFinite(maxModels) && maxModels > 0 ? Math.floor(maxModels) : 6;

  const slicedPrompts = safePrompts.slice(0, promptLimit);
  const slicedModels = safeModels.slice(0, modelLimit);
  const droppedPrompts = Math.max(0, safePrompts.length - slicedPrompts.length);
  const droppedModels = Math.max(0, safeModels.length - slicedModels.length);

  return {
    prompts: slicedPrompts,
    models: slicedModels,
    clamped: droppedPrompts > 0 || droppedModels > 0,
    droppedPrompts,
    droppedModels,
  };
}

/**
 * Build a validated payload for POST /api/inquiry-v2/eval (action="boundary").
 */
export function buildBoundaryPayload(
  event: BoundaryEvent,
  state?: { silence_hits?: number },
): BoundaryPayload {
  if (typeof event !== "string" || !VALID_BOUNDARY_EVENTS.has(event)) {
    throw new Error(`Invalid boundary event: ${String(event)}`);
  }
  const rawHits = state?.silence_hits;
  const silenceHits =
    typeof rawHits === "number" && Number.isFinite(rawHits) && rawHits > 0
      ? Math.floor(rawHits)
      : 0;
  return {
    action: "boundary",
    event,
    state: {
      silence_hits: silenceHits,
    },
  };
}

/**
 * Build a validated payload for POST /api/inquiry-v2/eval (action="compare").
 * Sends `script_name` (and omits `script_turns`) when a built-in script is selected;
 * otherwise sends non-empty `script_turns` (and omits `script_name`).
 */
export function buildComparePayload<P>(params: {
  prompts: readonly P[];
  models: readonly string[];
  selectedScript?: string | null;
  customerTurns?: readonly string[];
  save?: boolean;
}): ComparePayload<P> {
  const { prompts, models } = clampComparisonSelection(params.prompts, params.models, 6, 6);
  const payload: ComparePayload<P> = {
    action: "compare",
    prompts,
    models,
    save: params.save ?? true,
  };
  const trimmedScript = typeof params.selectedScript === "string" ? params.selectedScript.trim() : "";
  if (trimmedScript) {
    payload.script_name = trimmedScript;
  } else if (Array.isArray(params.customerTurns)) {
    const cleanedTurns = params.customerTurns
      .map((line) => (typeof line === "string" ? line.trim() : ""))
      .filter((line) => line.length > 0);
    if (cleanedTurns.length > 0) {
      payload.script_turns = cleanedTurns;
    }
  }
  return payload;
}

/**
 * Compute SVG radar polygon vertices and `points` attribute from a dimension map.
 * Scores are clamped to [0, 100] with zero NaN coordinates.
 */
export function computeRadarPolygonPoints(
  dimensions: Record<string, number>,
  options?: { cx?: number; cy?: number; radius?: number },
): RadarPolygonResult {
  const cx =
    typeof options?.cx === "number" && Number.isFinite(options.cx) ? options.cx : 110;
  const cy =
    typeof options?.cy === "number" && Number.isFinite(options.cy) ? options.cy : 110;
  const radius =
    typeof options?.radius === "number" && Number.isFinite(options.radius) && options.radius > 0
      ? options.radius
      : 78;

  const entries =
    dimensions && typeof dimensions === "object" ? Object.entries(dimensions) : [];
  if (entries.length === 0) {
    return { points: [], pointsAttr: "" };
  }

  const count = entries.length;
  const points: RadarAxisPoint[] = entries.map(([key, rawValue], index) => {
    const numeric = typeof rawValue === "number" && Number.isFinite(rawValue) ? rawValue : 0;
    const clamped = Math.max(0, Math.min(100, numeric));
    const ratio = clamped / 100;
    const angle = -Math.PI / 2 + (index * 2 * Math.PI) / count;
    const x = roundCoord(cx + radius * ratio * Math.cos(angle));
    const y = roundCoord(cy + radius * ratio * Math.sin(angle));
    const axisX = roundCoord(cx + radius * Math.cos(angle));
    const axisY = roundCoord(cy + radius * Math.sin(angle));
    return {
      key,
      label: RADAR_AXIS_LABELS[key] ?? key,
      value: clamped,
      x,
      y,
      axisX,
      axisY,
    };
  });

  const pointsAttr = points.map((pt) => `${pt.x},${pt.y}`).join(" ");
  return { points, pointsAttr };
}

/**
 * Map A-F intent grade to CCGPT design token and Chinese label.
 */
export function formatQaBadge(grade: string | null | undefined): QaBadgeInfo {
  if (typeof grade !== "string") {
    return { ...QA_GRADE_FALLBACK };
  }
  const normalized = grade.trim().toUpperCase();
  const matched = QA_GRADE_MAP[normalized];
  return matched ? { ...matched } : { ...QA_GRADE_FALLBACK };
}

/**
 * Extract the earliest `phone.state=connected` timestamp from call events so
 * recording jump offsets anchor to call answer time instead of dial creation time.
 */
export function extractConnectedAt(
  events:
    | ReadonlyArray<{
        kind?: unknown;
        created_at?: unknown;
        payload?: unknown;
      }>
    | null
    | undefined,
): string | null {
  if (!Array.isArray(events)) return null;
  for (const ev of events) {
    if (!ev || typeof ev !== "object") continue;
    const kind = typeof ev.kind === "string" ? ev.kind.trim().toLowerCase() : "";
    if (kind !== "phone.state" && kind !== "voice.phone_state") continue;
    const payload =
      ev.payload && typeof ev.payload === "object" && !Array.isArray(ev.payload)
        ? (ev.payload as Record<string, unknown>)
        : null;
    const state = String(payload?.state ?? payload?.phone_state ?? "").trim().toLowerCase();
    if (state === "connected") {
      if (typeof ev.created_at === "string" && ev.created_at.trim()) {
        return ev.created_at.trim();
      }
      if (ev.created_at instanceof Date && !Number.isNaN(ev.created_at.getTime())) {
        return ev.created_at.toISOString();
      }
    }
  }
  return null;
}

/**
 * Resolve a non-negative audio jump timestamp (in seconds) for a transcript turn.
 * Prefers `connectedAt` (from `phone.state=connected`) over `callCreatedAt` so
 * 10–25s ringing duration does not skew playback seek position.
 */
export function resolveJumpTimestamp(
  item: JumpTimestampItem | null | undefined,
  callCreatedAt?: string | null,
  connectedAt?: string | null,
): number {
  if (!item || typeof item !== "object") {
    return 0;
  }
  const numericCandidates = [item.timestamp_s, item.started_at_s, item.offset_s];
  for (const candidate of numericCandidates) {
    if (typeof candidate === "number" && Number.isFinite(candidate)) {
      return candidate > 0 ? candidate : 0;
    }
  }
  const anchorIso =
    typeof connectedAt === "string" && connectedAt.trim() && Number.isFinite(Date.parse(connectedAt))
      ? connectedAt
      : callCreatedAt;
  if (typeof item.created_at === "string" && typeof anchorIso === "string") {
    const itemMs = Date.parse(item.created_at);
    const anchorMs = Date.parse(anchorIso);
    if (Number.isFinite(itemMs) && Number.isFinite(anchorMs)) {
      const diffSec = (itemMs - anchorMs) / 1000;
      return diffSec > 0 ? roundCoord(diffSec) : 0;
    }
  }
  return 0;
}

/**
 * Return true ONLY when a CallScore has status === "ok" and >= 3 finite numeric
 * dimension axes, so the UI renders a valid SVG radar polygon instead of an empty shape.
 */
export function shouldRenderRadarChart(
  score: { status?: unknown; dimensions?: unknown } | null | undefined,
): boolean {
  if (!score || typeof score !== "object" || score.status !== "ok") {
    return false;
  }
  const dims = score.dimensions;
  if (!dims || typeof dims !== "object" || Array.isArray(dims)) {
    return false;
  }
  let validAxes = 0;
  for (const val of Object.values(dims as Record<string, unknown>)) {
    if (typeof val === "number" && Number.isFinite(val)) {
      validAxes += 1;
    }
  }
  return validAxes >= 3;
}

/**
 * Format estimated TTS cost in CNY (e.g. 0.032 -> "¥0.032"), returning "—" when absent or invalid.
 */
export function formatTtsCostCny(cost: unknown): string {
  if (typeof cost === "number" && Number.isFinite(cost) && cost >= 0) {
    return `¥${cost.toFixed(3)}`;
  }
  return "—";
}
