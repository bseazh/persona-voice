"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";

import {
  buildBoundaryPayload,
  buildComparePayload,
  clampComparisonSelection,
  computeRadarPolygonPoints,
  formatQaBadge,
  resolveJumpTimestamp,
  type BoundaryEvent,
} from "@/lib/inquiry-v2/eval-helpers";
import type {
  CallScoreOut,
  EvalBoundaryStepOut,
  EvalComparisonCellOut,
  EvalComparisonResultOut,
  EvalPromptVariantInput,
  EvalRunRecord,
  EvalScriptItem,
  QaAnalyzeOut,
  QaReportOut,
} from "@/lib/inquiry-v2/driver-client";

import styles from "./eval.module.css";

interface ChatTurnItem {
  id: string;
  speaker: "ai" | "customer" | "system";
  text: string;
  timestamp_s?: number;
  asr_latency_ms?: number;
  note?: string;
}

const DEFAULT_PROMPTS: EvalPromptVariantInput[] = [
  {
    id: "v1_concise",
    label: "口语精炼版",
    system_prompt: "先报来意，再问价格、现货与专票，每轮不超过两句话。",
  },
  {
    id: "v2_direct_quote",
    label: "直奔报价版",
    system_prompt: "直接核对型号与含税单价、交期和13%专票，不寒暄。",
  },
];

const MODEL_CATALOG: string[] = [
  "deepseek-chat",
  "qwen-plus",
  "qwen-turbo",
  "gpt-4o-mini",
  "doubao-pro-32k",
  "glm-4-air",
  "moonshot-v1-8k",
];

const REVERSE_SUPPLIER_CHIPS: Array<{ label: string; text: string }> = [
  { label: "有现货含税报价", text: "有现货，含税1200元一台，支持13%专票，今天就能发。" },
  { label: "没兴趣拒绝", text: "不用了，我们不做这个，别再打过来了。" },
  { label: "加微信发资料", text: "你加我微信13800138000，把型号清单发我看看。" },
  { label: "稍后跟进", text: "我现在开会不方便，下午三点你再打过来。" },
];

const INITIAL_TURNS: ChatTurnItem[] = [
  {
    id: "init-1",
    speaker: "ai",
    text: "您好，我们这边想采购一批工业控制模块，请问贵司有现货吗？含税单价大概多少？",
    timestamp_s: 0,
    asr_latency_ms: 210,
  },
  {
    id: "init-2",
    speaker: "customer",
    text: "有现货，含税1200一台，支持13%专票，加我微信我把规格书发你。",
    timestamp_s: 8,
  },
];

function renderRadarRings(cx: number, cy: number, radius: number, count: number): string[] {
  if (count < 3) return [];
  return [0.25, 0.5, 0.75, 1].map((scale) => {
    const pts: string[] = [];
    for (let i = 0; i < count; i += 1) {
      const angle = -Math.PI / 2 + (i * 2 * Math.PI) / count;
      const x = Math.round((cx + radius * scale * Math.cos(angle)) * 100) / 100;
      const y = Math.round((cy + radius * scale * Math.sin(angle)) * 100) / 100;
      pts.push(`${x},${y}`);
    }
    return pts.join(" ");
  });
}

export default function EvalWorkbenchPage() {
  const [activeToolTab, setActiveToolTab] = useState<"prompt" | "model">("prompt");
  const [prompts, setPrompts] = useState<EvalPromptVariantInput[]>(DEFAULT_PROMPTS);
  const [selectedModels, setSelectedModels] = useState<string[]>([
    "deepseek-chat",
    "qwen-plus",
  ]);
  const [clampNotice, setClampNotice] = useState<string | null>(null);

  const [scripts, setScripts] = useState<EvalScriptItem[]>([]);
  const [selectedScript, setSelectedScript] = useState<string>("");
  const hasInitializedScriptRef = useRef<boolean>(false);
  const [recentRuns, setRecentRuns] = useState<EvalRunRecord[]>([]);

  const [matrixResult, setMatrixResult] = useState<EvalComparisonResultOut | null>(null);
  const [selectedCellKey, setSelectedCellKey] = useState<string | null>(null);

  const [turns, setTurns] = useState<ChatTurnItem[]>(INITIAL_TURNS);
  const [draftInput, setDraftInput] = useState<string>("");
  const [silenceHits, setSilenceHits] = useState<number>(0);

  const [qaReport, setQaReport] = useState<QaReportOut | null>(null);
  const [callScore, setCallScore] = useState<CallScoreOut | null>(null);

  const [loadingList, setLoadingList] = useState<boolean>(false);
  const [runningCompare, setRunningCompare] = useState<boolean>(false);
  const [runningBoundary, setRunningBoundary] = useState<boolean>(false);
  const [runningQa, setRunningQa] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const loadEvalMeta = useCallback(async () => {
    setLoadingList(true);
    try {
      const resp = await fetch("/api/inquiry-v2/eval?limit=12");
      const data = (await resp.json()) as {
        ok?: boolean;
        scripts?: EvalScriptItem[];
        runs?: EvalRunRecord[];
        error?: string;
      };
      if (data.ok) {
        setScripts(data.scripts ?? []);
        setRecentRuns(data.runs ?? []);
        if (!hasInitializedScriptRef.current && data.scripts && data.scripts.length > 0) {
          hasInitializedScriptRef.current = true;
          setSelectedScript(data.scripts[0].name);
        }
      }
    } catch (err) {
      setErrorMsg(`加载评测配置失败：${String(err)}`);
    } finally {
      setLoadingList(false);
    }
  }, []);

  useEffect(() => {
    void loadEvalMeta();
  }, [loadEvalMeta]);

  const clampedSelection = useMemo(
    () => clampComparisonSelection(prompts, selectedModels, 6, 6),
    [prompts, selectedModels],
  );

  const handleAddPrompt = () => {
    const nextIdx = prompts.length + 1;
    const candidate: EvalPromptVariantInput[] = [
      ...prompts,
      {
        id: `v${nextIdx}_${Date.now().toString(36).slice(-3)}`,
        label: `提示词版本 ${nextIdx}`,
        system_prompt: "先确认对方是否有现货，再追问含税单价与专票开具条件。",
      },
    ];
    const res = clampComparisonSelection(candidate, selectedModels, 6, 6);
    setPrompts(res.prompts);
    setClampNotice(
      res.clamped ? "提示词对比最多支持 6 个版本，已自动截断到前 6 个。" : null,
    );
  };

  const handleRemovePrompt = (id: string) => {
    if (prompts.length <= 1) return;
    setPrompts((prev) => prev.filter((item) => item.id !== id));
    setClampNotice(null);
  };

  const handleUpdatePrompt = (
    id: string,
    field: "label" | "system_prompt",
    value: string,
  ) => {
    setPrompts((prev) =>
      prev.map((item) => (item.id === id ? { ...item, [field]: value } : item)),
    );
  };

  const handleToggleModel = (model: string) => {
    const exists = selectedModels.includes(model);
    if (exists) {
      if (selectedModels.length <= 1) return;
      setSelectedModels((prev) => prev.filter((m) => m !== model));
      setClampNotice(null);
      return;
    }
    const candidate = [...selectedModels, model];
    const res = clampComparisonSelection(prompts, candidate, 6, 6);
    setSelectedModels(res.models);
    setClampNotice(
      res.clamped ? "模型对比最多支持 6 个模型，已自动截断到前 6 个。" : null,
    );
  };

  const handleRunCompare = async () => {
    setErrorMsg(null);
    const { prompts: safePrompts, models: safeModels, clamped } =
      clampComparisonSelection(prompts, selectedModels, 6, 6);
    if (clamped) {
      setClampNotice("已按 6×6 上限自动截断对比选择。");
    }
    if (safePrompts.length === 0 || safeModels.length === 0) {
      setErrorMsg("请至少保留 1 个提示词与 1 个模型。");
      return;
    }

    setRunningCompare(true);
    try {
      const customerTurns = turns
        .filter((t) => t.speaker === "customer")
        .map((t) => t.text);
      const comparePayload = buildComparePayload({
        prompts: safePrompts,
        models: safeModels,
        selectedScript,
        customerTurns,
        save: true,
      });
      const resp = await fetch("/api/inquiry-v2/eval", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(comparePayload),
      });
      const data = (await resp.json()) as {
        ok?: boolean;
        result?: EvalComparisonResultOut;
        error?: string;
        detail?: string;
      };
      if (!resp.ok || !data.ok || !data.result) {
        setErrorMsg(`对比执行失败：${data.error ?? resp.statusText}`);
        return;
      }
      setMatrixResult(data.result);
      const firstOk = data.result.cells.find((c) => c.status === "ok");
      if (firstOk) {
        inspectCell(firstOk);
      }
      void loadEvalMeta();
    } catch (err) {
      setErrorMsg(`对比请求异常：${String(err)}`);
    } finally {
      setRunningCompare(false);
    }
  };

  const inspectCell = (cell: EvalComparisonCellOut) => {
    setSelectedCellKey(`${cell.prompt_id}::${cell.model}`);
    if (cell.transcript && cell.transcript.length > 0) {
      setTurns(
        cell.transcript.map((item, idx) => ({
          id: `cell-${cell.prompt_id}-${cell.model}-${idx}`,
          speaker: item.speaker === "customer" ? "customer" : "ai",
          text: item.text,
          timestamp_s: idx * 6,
          asr_latency_ms: item.speaker === "ai" ? Math.round(cell.latency_ms) : undefined,
        })),
      );
    }
    setQaReport(cell.qa_report);
    setCallScore(cell.score);
  };

  const handleBoundaryEvent = async (event: BoundaryEvent) => {
    setErrorMsg(null);
    setRunningBoundary(true);
    try {
      const payload = buildBoundaryPayload(event, { silence_hits: silenceHits });
      const resp = await fetch("/api/inquiry-v2/eval", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = (await resp.json()) as EvalBoundaryStepOut & { error?: string };
      if (!resp.ok || !data.ok) {
        setErrorMsg(`边界模拟失败：${data.error ?? resp.statusText}`);
        return;
      }
      setSilenceHits(data.state.silence_hits);
      const labelMap: Record<BoundaryEvent, string> = {
        no_response: "无回应[测试]",
        noise: "杂音[测试]",
        hangup: "挂断[测试]",
      };
      const stepRes = data.result;
      const replyText =
        stepRes.canned_reply ??
        stepRes.attention_note ??
        `触发规则 ${stepRes.matched_rule_id ?? "default"} → 动作 ${stepRes.action}${
          stepRes.should_hangup ? "（结束通话）" : ""
        }`;
      setTurns((prev) => [
        ...prev,
        {
          id: `evt-in-${Date.now()}`,
          speaker: "customer",
          text: `[边界事件] ${labelMap[event]}`,
          timestamp_s: prev.length * 6,
        },
        {
          id: `evt-out-${Date.now() + 1}`,
          speaker: "ai",
          text: replyText,
          timestamp_s: (prev.length + 1) * 6,
          note: `step=${stepRes.step} · action=${stepRes.action}${
            stepRes.disposition ? ` · ${stepRes.disposition}` : ""
          }`,
        },
      ]);
    } catch (err) {
      setErrorMsg(`边界模拟异常：${String(err)}`);
    } finally {
      setRunningBoundary(false);
    }
  };

  const handleAppendCustomerTurn = (textValue?: string) => {
    const content = (textValue ?? draftInput).trim();
    if (!content) return;
    setTurns((prev) => [
      ...prev,
      {
        id: `cust-${Date.now()}`,
        speaker: "customer",
        text: content,
        timestamp_s: prev.length * 6,
      },
    ]);
    if (!textValue) {
      setDraftInput("");
    }
  };

  const handleRunQa = async () => {
    setErrorMsg(null);
    setRunningQa(true);
    try {
      const apiTurns = turns
        .filter((t) => t.speaker === "ai" || t.speaker === "customer")
        .map((t) => ({
          speaker: t.speaker,
          text: t.text,
          timestamp_s: resolveJumpTimestamp(t),
        }));
      const durationSeconds = Math.max(20, apiTurns.length * 8);
      const resp = await fetch("/api/inquiry-v2/qa", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          call_id: `eval-${Date.now().toString(36)}`,
          turns: apiTurns,
          duration_s: durationSeconds,
          save: true,
        }),
      });
      const data = (await resp.json()) as QaAnalyzeOut & { error?: string };
      if (!resp.ok || !data.ok) {
        setErrorMsg(`质检请求失败：${data.error ?? resp.statusText}`);
        return;
      }
      setQaReport(data.qa_report);
      setCallScore(data.score);
    } catch (err) {
      setErrorMsg(`质检请求异常：${String(err)}`);
    } finally {
      setRunningQa(false);
    }
  };

  const handleCopyText = async (id: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      setTimeout(() => setCopiedId((curr) => (curr === id ? null : curr)), 1200);
    } catch {
      // Clipboard unavailable in non-secure context; ignore silently.
    }
  };

  const radarData = useMemo(() => {
    const dims = callScore?.dimensions ?? {
      opening: 0,
      goal_coverage: 0,
      spoken_conciseness: 0,
      interruption_control: 0,
      hallucination_safety: 0,
    };
    return computeRadarPolygonPoints(dims, { cx: 110, cy: 110, radius: 74 });
  }, [callScore]);

  const radarRings = useMemo(
    () => renderRadarRings(110, 110, 74, radarData.points.length),
    [radarData.points.length],
  );

  const activeBadge = formatQaBadge(qaReport?.grade ?? callScore?.qa_grade);

  const matrixLookup = useMemo(() => {
    const map = new Map<string, EvalComparisonCellOut>();
    if (matrixResult) {
      for (const cell of matrixResult.cells) {
        map.set(`${cell.prompt_id}::${cell.model}`, cell);
      }
    }
    return map;
  }, [matrixResult]);

  return (
    <div className={styles.consoleShell}>
      {/* Collapsed 80px Sidebar Visual Rail */}
      <aside className={styles.sidebarRail} aria-label="主导航">
        <div className={styles.railTop}>
          <div className={styles.railBrandMark} title="Persona Voice 工作台">
            PV
          </div>
          <Link href="/consult-v2" className={styles.railItem}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
              <path d="M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1v-9.5z" />
            </svg>
            <span>工作台</span>
          </Link>
          <Link href="/consult-v2/eval" className={`${styles.railItem} ${styles.railItemActive}`}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
              <rect x="3" y="3" width="7" height="7" rx="1.5" />
              <rect x="14" y="3" width="7" height="7" rx="1.5" />
              <rect x="3" y="14" width="7" height="7" rx="1.5" />
              <rect x="14" y="14" width="7" height="7" rx="1.5" />
            </svg>
            <span>评测对比</span>
          </Link>
          <Link href="/consult-v2/calls" className={styles.railItem}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
              <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.8 19.8 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.12 4.18 2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.12.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.58 2.81.7A2 2 0 0 1 22 16.92z" />
            </svg>
            <span>通话记录</span>
          </Link>
        </div>
        <div className={styles.railBottom}>
          <div className={styles.railAvatar} title="质检员">
            QA
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className={styles.mainContainer}>
        {/* 65px Top Toolbar */}
        <header className={styles.topToolbar}>
          <div className={styles.toolbarLeft}>
            <h1 className={styles.pageTitle}>评测对比与质检工作台</h1>
            <span className={`${styles.statusBadge} ${styles.tabular}`}>
              {clampedSelection.prompts.length}×{clampedSelection.models.length} 矩阵
            </span>
          </div>
          <div className={styles.toolbarActions}>
            <button
              type="button"
              className={`${styles.btnSecondary} ${
                activeToolTab === "prompt" ? styles.btnSecondaryActive : ""
              }`}
              onClick={() => setActiveToolTab("prompt")}
            >
              提示词对比 ({clampedSelection.prompts.length}/6)
            </button>
            <button
              type="button"
              className={`${styles.btnSecondary} ${
                activeToolTab === "model" ? styles.btnSecondaryActive : ""
              }`}
              onClick={() => setActiveToolTab("model")}
            >
              模型对比 ({clampedSelection.models.length}/6)
            </button>
            <button
              type="button"
              className={styles.btnAi}
              onClick={handleRunQa}
              disabled={runningQa}
            >
              {runningQa ? "质检中..." : "质检"}
            </button>
            <button
              type="button"
              className={styles.btnPrimary}
              onClick={handleRunCompare}
              disabled={runningCompare}
            >
              {runningCompare ? "矩阵运行中..." : "运行 6×6 对比"}
            </button>
          </div>
        </header>

        <main className={styles.workspaceGrid}>
          {/* Left Column: Config + Matrix + Chat & Boundary Test Drawer */}
          <div className={styles.columnStack}>
            {errorMsg && <div className={styles.errorBanner}>{errorMsg}</div>}
            {clampNotice && <div className={styles.noticeBanner}>{clampNotice}</div>}

            {/* Prompt & Model Selector Card */}
            <section className={styles.card}>
              <div className={styles.cardHeader}>
                <h2 className={styles.cardTitle}>
                  {activeToolTab === "prompt" ? "提示词对比配置（最多 6 组）" : "模型对比配置（最多 6 个）"}
                </h2>
                <div className={styles.toolbarActions}>
                  <select
                    aria-label="选择内置剧本"
                    className={styles.selectInput}
                    value={selectedScript}
                    onChange={(e) => setSelectedScript(e.target.value)}
                    disabled={loadingList}
                  >
                    <option value="">使用当前对话客户句</option>
                    {scripts.map((sc) => (
                      <option key={sc.name} value={sc.name}>
                        {sc.name}（{sc.lines_count} 句）
                      </option>
                    ))}
                  </select>
                  {activeToolTab === "prompt" && (
                    <button
                      type="button"
                      className={styles.btnSecondary}
                      onClick={handleAddPrompt}
                      disabled={prompts.length >= 6}
                    >
                      + 新增提示词
                    </button>
                  )}
                </div>
              </div>
              <div className={styles.cardBody}>
                {activeToolTab === "prompt" ? (
                  <div>
                    {prompts.map((item, idx) => (
                      <div key={item.id} className={styles.promptEditorRow}>
                        <div className={styles.promptRowHead}>
                          <input
                            type="text"
                            className={styles.textInput}
                            value={item.label}
                            onChange={(e) => handleUpdatePrompt(item.id, "label", e.target.value)}
                            aria-label={`提示词 ${idx + 1} 名称`}
                          />
                          <button
                            type="button"
                            className={styles.btnSecondary}
                            onClick={() => handleRemovePrompt(item.id)}
                            disabled={prompts.length <= 1}
                          >
                            移除
                          </button>
                        </div>
                        <textarea
                          className={styles.textArea}
                          value={item.system_prompt}
                          onChange={(e) =>
                            handleUpdatePrompt(item.id, "system_prompt", e.target.value)
                          }
                          aria-label={`提示词 ${idx + 1} 内容`}
                        />
                      </div>
                    ))}
                  </div>
                ) : (
                  <div>
                    <div className={styles.sectionLabel}>
                      <span>勾选参与横向对比的模型（已选 {selectedModels.length}/6）</span>
                    </div>
                    <div className={styles.chipList}>
                      {MODEL_CATALOG.map((model) => {
                        const active = selectedModels.includes(model);
                        return (
                          <button
                            key={model}
                            type="button"
                            className={`${styles.selectableChip} ${
                              active ? styles.selectableChipActive : ""
                            }`}
                            onClick={() => handleToggleModel(model)}
                          >
                            {active ? "✓ " : "+ "}
                            {model}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            </section>

            {/* 6x6 Comparison Matrix Card */}
            <section className={styles.card}>
              <div className={styles.cardHeader}>
                <h2 className={styles.cardTitle}>
                  批量对比矩阵
                  {matrixResult && (
                    <span className={`${styles.cardSubtitle} ${styles.tabular}`}>
                      成功 {matrixResult.ok_cells}/{matrixResult.total_cells} · 失败{" "}
                      {matrixResult.error_cells}
                    </span>
                  )}
                </h2>
                <span className={styles.cardSubtitle}>点击任意单元格加载逐字稿与五维雷达图</span>
              </div>
              <div className={styles.tableWrap}>
                <table className={styles.matrixTable}>
                  <thead>
                    <tr>
                      <th>提示词 \ 模型</th>
                      {clampedSelection.models.map((model) => (
                        <th key={model}>{model}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {clampedSelection.prompts.map((prompt) => (
                      <tr key={prompt.id}>
                        <td>
                          <strong>{prompt.label}</strong>
                          <div className={styles.mutedText}>{prompt.id}</div>
                        </td>
                        {clampedSelection.models.map((model) => {
                          const key = `${prompt.id}::${model}`;
                          const cell = matrixLookup.get(key);
                          if (!cell) {
                            return (
                              <td key={key}>
                                <span className={styles.mutedText}>待运行</span>
                              </td>
                            );
                          }
                          if (cell.status === "error") {
                            return (
                              <td key={key}>
                                <div className={`${styles.matrixCellBtn} ${styles.matrixCellError}`}>
                                  <strong>执行失败</strong>
                                  <span>{cell.error ?? "unknown_error"}</span>
                                </div>
                              </td>
                            );
                          }
                          const badge = formatQaBadge(cell.qa_report?.grade ?? cell.score?.qa_grade);
                          const isSelected = selectedCellKey === key;
                          return (
                            <td key={key}>
                              <button
                                type="button"
                                className={`${styles.matrixCellBtn} ${
                                  isSelected ? styles.matrixCellSelected : ""
                                }`}
                                onClick={() => inspectCell(cell)}
                              >
                                <div className={styles.cellMetricRow}>
                                  <span
                                    className={styles.gradePill}
                                    style={{ color: badge.fg, background: badge.bg }}
                                  >
                                    {badge.label}
                                  </span>
                                  <span className={styles.tabular}>
                                    <strong>{Math.round(cell.score?.total_score ?? 0)}</strong> 分
                                  </span>
                                </div>
                                <div className={styles.cellMetricRow}>
                                  <span className={`${styles.mutedText} ${styles.tabular}`}>
                                    {Math.round(cell.latency_ms)} ms
                                  </span>
                                  <span className={styles.mutedText}>
                                    {(cell.qa_report?.tags ?? []).slice(0, 2).join(" · ") || "查看详情"}
                                  </span>
                                </div>
                              </button>
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            {/* Test Overlay Chat Drawer + Floating Boundary Capsule Bar */}
            <section className={styles.card}>
              <div className={styles.cardHeader}>
                <h2 className={styles.cardTitle}>
                  文本测试与边界模拟抽屉
                  <span className={`${styles.cardSubtitle} ${styles.tabular}`}>
                    静音计数：{silenceHits}
                  </span>
                </h2>
                <button
                  type="button"
                  className={styles.btnSecondary}
                  onClick={() => {
                    setTurns(INITIAL_TURNS);
                    setSilenceHits(0);
                  }}
                >
                  重置对话
                </button>
              </div>

              <div className={styles.chatScroll}>
                {turns.map((turn) => {
                  const isCustomer = turn.speaker === "customer";
                  const jumpSec = resolveJumpTimestamp(turn);
                  return (
                    <div
                      key={turn.id}
                      className={isCustomer ? styles.bubbleRowCustomer : styles.bubbleRowAi}
                    >
                      <div className={isCustomer ? styles.bubbleCustomer : styles.bubbleAi}>
                        {turn.text}
                      </div>
                      <div className={styles.bubbleMeta}>
                        <span>{isCustomer ? "客户" : "AI 坐席"}</span>
                        <span className={styles.tabular}>{jumpSec}s</span>
                        {!isCustomer && typeof turn.asr_latency_ms === "number" && (
                          <span className={`${styles.latencyChip} ${styles.tabular}`}>
                            {turn.asr_latency_ms}ms
                          </span>
                        )}
                        {turn.note && <span>{turn.note}</span>}
                        {!isCustomer && (
                          <button
                            type="button"
                            className={styles.btnSecondary}
                            style={{ height: 20, padding: "0 6px", fontSize: 11 }}
                            onClick={() => void handleCopyText(turn.id, turn.text)}
                          >
                            {copiedId === turn.id ? "已复制" : "复制文本"}
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Floating Boundary Capsules + Reverse Supplier Script Chips */}
              <div className={styles.boundaryDock}>
                <div className={styles.floatingCapsuleRow}>
                  <button
                    type="button"
                    className={`${styles.boundaryCapsule} ${styles.boundaryCapsuleSilence}`}
                    onClick={() => void handleBoundaryEvent("no_response")}
                    disabled={runningBoundary}
                  >
                    无回应[测试]
                  </button>
                  <button
                    type="button"
                    className={`${styles.boundaryCapsule} ${styles.boundaryCapsuleNoise}`}
                    onClick={() => void handleBoundaryEvent("noise")}
                    disabled={runningBoundary}
                  >
                    杂音[测试]
                  </button>
                  <button
                    type="button"
                    className={`${styles.boundaryCapsule} ${styles.boundaryCapsuleHangup}`}
                    onClick={() => void handleBoundaryEvent("hangup")}
                    disabled={runningBoundary}
                  >
                    挂断[测试]
                  </button>
                  {REVERSE_SUPPLIER_CHIPS.map((chip) => (
                    <button
                      key={chip.label}
                      type="button"
                      className={styles.boundaryCapsule}
                      onClick={() => handleAppendCustomerTurn(chip.text)}
                    >
                      {chip.label}
                    </button>
                  ))}
                </div>

                <div className={styles.composerRow}>
                  <input
                    type="text"
                    className={styles.composerInput}
                    placeholder="输入模拟客户原话（仅 <CUSTOMER> 会参与防自嗨 A–F 质检）..."
                    value={draftInput}
                    onChange={(e) => setDraftInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        handleAppendCustomerTurn();
                      }
                    }}
                  />
                  <button
                    type="button"
                    className={styles.sendCircleBtn}
                    onClick={() => handleAppendCustomerTurn()}
                    aria-label="发送客户话术"
                  >
                    发
                  </button>
                </div>
              </div>
            </section>
          </div>

          {/* Right Column: Customer-Only A-F QA + SVG 5-Axis Radar + Recent Runs */}
          <div className={styles.columnStack}>
            <section className={styles.card}>
              <div className={styles.cardHeader}>
                <h2 className={styles.cardTitle}>防自嗨 A–F 质检与五维雷达</h2>
                <span
                  className={styles.gradePill}
                  style={{ color: activeBadge.fg, background: activeBadge.bg }}
                >
                  {activeBadge.label}
                </span>
              </div>
              <div className={styles.cardBody}>
                <div className={styles.qaHeaderRow}>
                  <div>
                    <div className={styles.mutedText}>综合评分</div>
                    <div className={`${styles.kpiNumber} ${styles.tabular}`}>
                      {callScore ? Math.round(callScore.total_score) : "—"}
                    </div>
                  </div>
                  <div className={styles.chipList}>
                    {(qaReport?.tags ?? []).slice(0, 3).map((tag) => (
                      <span key={tag} className={styles.tagPill}>
                        {tag}
                      </span>
                    ))}
                  </div>
                </div>

                {/* Inline SVG 5-Dimension Radar Chart */}
                <div className={styles.radarWrap}>
                  <svg
                    width="220"
                    height="220"
                    viewBox="0 0 220 220"
                    role="img"
                    aria-label="五维通话质检雷达图"
                  >
                    {radarRings.map((pts, idx) => (
                      <polygon
                        key={`ring-${idx}`}
                        points={pts}
                        fill="none"
                        stroke="#eef1f6"
                        strokeWidth="1"
                      />
                    ))}
                    {radarData.points.map((pt) => (
                      <line
                        key={`axis-${pt.key}`}
                        x1="110"
                        y1="110"
                        x2={pt.axisX}
                        y2={pt.axisY}
                        stroke="#e5ebff"
                        strokeWidth="1"
                      />
                    ))}
                    {radarData.pointsAttr && (
                      <polygon
                        points={radarData.pointsAttr}
                        fill="rgba(79, 122, 253, 0.18)"
                        stroke="#4f7afd"
                        strokeWidth="2"
                      />
                    )}
                    {radarData.points.map((pt) => (
                      <g key={`pt-${pt.key}`}>
                        <circle cx={pt.x} cy={pt.y} r="3.5" fill="#4f7afd" />
                        <text
                          x={pt.axisX + (pt.axisX - 110) * 0.24}
                          y={pt.axisY + (pt.axisY - 110) * 0.2}
                          textAnchor="middle"
                          dominantBaseline="middle"
                          fontSize="10"
                          fill="#606266"
                        >
                          {pt.label}
                        </text>
                      </g>
                    ))}
                  </svg>

                  <div className={styles.dimList}>
                    {radarData.points.map((pt) => (
                      <div key={pt.key} className={styles.dimRow}>
                        <span>{pt.label}</span>
                        <strong className={styles.tabular}>{Math.round(pt.value)}</strong>
                      </div>
                    ))}
                  </div>
                </div>

                {qaReport ? (
                  <div className={styles.qaReasonBox}>
                    <div>
                      <strong>判定依据（仅看客户原话）：</strong>
                      {qaReport.reason_summary || "暂无"}
                    </div>
                    {qaReport.skipped_by_filter && (
                      <div style={{ marginTop: 6 }}>
                        <strong>前置过滤：</strong>
                        {qaReport.filter_reason}
                      </div>
                    )}
                  </div>
                ) : (
                  <div className={styles.qaReasonBox}>
                    点击右上角「质检」或运行 6×6 对比矩阵后，此处将展示仅基于{" "}
                    <code>&lt;CUSTOMER&gt;</code> 原话的 A–F 意向分级与雷达评分。
                  </div>
                )}
              </div>
            </section>

            {/* Recent Saved Eval Runs */}
            <section className={styles.card}>
              <div className={styles.cardHeader}>
                <h2 className={styles.cardTitle}>最近对比记录</h2>
                <span className={`${styles.cardSubtitle} ${styles.tabular}`}>
                  {recentRuns.length} 条
                </span>
              </div>
              <div className={styles.cardBody}>
                {recentRuns.length === 0 ? (
                  <div className={styles.mutedText}>暂无历史对比记录</div>
                ) : (
                  <div className={styles.runsList}>
                    {recentRuns.slice(0, 6).map((run) => (
                      <div key={run.run_id} className={styles.runRow}>
                        <div>
                          <div>
                            <strong>{run.script_name || "自定义对话"}</strong>
                          </div>
                          <div className={styles.mutedText}>{run.run_id}</div>
                        </div>
                        <div className={styles.tabular}>
                          {run.prompt_count}×{run.model_count} · 成功 {run.ok_cells}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </section>
          </div>
        </main>
      </div>
    </div>
  );
}
