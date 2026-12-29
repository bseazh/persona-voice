"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";

import { ConsoleShell } from "../console-shell";
import styles from "../console.module.css";
import {
  buildBadCaseExtractPayload,
  buildCallRedialHref,
  buildCallsCsv,
  buildCallsMarkdown,
  extractAvailableAgentIds,
  filterCallRows,
  formatBytes,
  formatDuration,
  statusLabel,
  type CallSummaryRow,
} from "@/lib/inquiry-v2/calls-export";
import {
  buildBadCaseAgentHref,
  classifyHangupReason,
  type HangupTone,
} from "@/lib/inquiry-v2/phone-presets";
import type { TurnTraceCard } from "@/lib/inquiry-v2/call-archive";
import {
  computeRadarPolygonPoints,
  formatQaBadge,
  formatTtsCostCny,
  resolveJumpTimestamp,
  shouldRenderRadarChart,
} from "@/lib/inquiry-v2/eval-helpers";

type QaReportView = {
  grade?: string;
  tags?: string[];
  reason_summary?: string;
  skipped_by_filter?: boolean;
  filter_reason?: string;
};

type CallScoreView = {
  status?: string;
  total_score?: number;
  dimensions?: Record<string, number>;
};

type ArchiveDetail = {
  call_id: string;
  header: {
    id?: string;
    title: string;
    phone_number: string | null;
    status: string;
    voice_state: string | null;
    reason: string | null;
    created_at: string | null;
    connected_at?: string | null;
    ended_at: string | null;
    duration_ms: number | null;
    agent_id?: string | null;
  };
  /** 全链路白盒：一轮一卡；白盒监控上线前的通话为空数组。 */
  trace: TurnTraceCard[];
  transcript: {
    message_id: string;
    turn_id: number | null;
    speaker: "supplier" | "agent";
    text: string;
    interrupted: boolean;
    created_at: string | null;
    asr_latency_ms?: number | null;
  }[];
  recording: { file: string; path: string | null } | null;
  result: {
    call_result: Record<string, unknown> | null;
    hangup_reason: string | null;
  };
  telemetry?: {
    tts_cost_cny_est?: number | null;
    qa_status?: string | null;
    qa_error?: string | null;
    qa_report?: QaReportView | null;
    score?: CallScoreView | null;
  };
};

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

type QaGradeFilter = "all" | "A" | "B" | "C" | "D" | "E" | "F" | "ungraded";

function formatTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

function downloadText(content: string, filename: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function statusBadgeClass(row: CallSummaryRow): string {
  if (row.status === "active") return styles.badgeAmber;
  if (row.recording.available || row.message_count > 0) return styles.badgeGreen;
  return styles.badge;
}

function hangupBadgeClass(tone: HangupTone): string {
  if (tone === "ok") return styles.badgeGreen;
  if (tone === "danger") return styles.badgeRed;
  return styles.badgeAmber;
}

function rowHangupView(row: CallSummaryRow) {
  return classifyHangupReason({
    reason: row.reason,
    call_result:
      row.summary.hangup_reason || row.summary.outcome
        ? {
            hangup_reason: row.summary.hangup_reason,
            call_outcome: row.summary.outcome,
          }
        : undefined,
  });
}

/** 去掉【…】标题行，只留正文（标题在行首已经显示）。 */
function bodyOf(text: string | null | undefined): string {
  if (!text) return "";
  const idx = text.indexOf("\n");
  return idx === -1 ? text : text.slice(idx + 1);
}

/**
 * 全链路白盒：一轮一卡，回答「这一句为什么这么说」。
 * 数据来自真机每轮写的 voice.turn_context_snapshot / voice.turn_output_snapshot，
 * 由 /api/inquiry-v2/calls/[id] 用 buildTurnTrace 拼好一并返回。
 */
function TurnTracePanel({ cards }: { cards: TurnTraceCard[] }) {
  const visible = cards.filter((c) => c.kind !== "skip");
  if (visible.length === 0) {
    return (
      <p className={styles.cardHint} style={{ marginTop: 8 }}>
        这通电话没有白盒快照（监控上线前，或没走到主脑）。
      </p>
    );
  }
  const preStyle: CSSProperties = { margin: "6px 0", fontSize: 12, lineHeight: 1.6 };
  const row = (label: string, value: ReactNode) => (
    <div style={{ display: "flex", gap: 8, fontSize: 13, lineHeight: 1.7 }}>
      <span className={styles.cellSub} style={{ flex: "0 0 72px" }}>
        {label}
      </span>
      <span style={{ flex: 1, minWidth: 0, wordBreak: "break-word" }}>{value}</span>
    </div>
  );
  let n = 0;
  return (
    <div className={styles.bubbles}>
      {visible.map((card, idx) => {
        n += 1;
        const ctx = card.context;
        const out = card.output;
        const played = card.played;
        const ledger = card.ledger_after;
        const missing = card.goal_before?.missing ?? [];
        const mode =
          card.kind === "canned"
            ? "固定句（不调主脑）"
            : `${card.turn_mode ?? "按上下文推进"}${card.state ? ` · 状态准则 ${card.state}` : ""}`;
        const changed = (ledger?.goals ?? []).filter((g) => g?.status === "answered");
        return (
          <details key={`${card.kind}-${card.turn_seq ?? idx}`} className={styles.audioCard} open={false}>
            <summary style={{ cursor: "pointer" }}>
              <span className={styles.badgeBlue}>第 {n} 轮</span>{" "}
              <span className={styles.cellMain}>
                对方：{card.user_text || "（无）"}
              </span>
              <span className={styles.cellSub}> · {mode}</span>
              {out?.robotic_hits?.length ? (
                <span className={styles.badgeAmber}>清洗 {out.robotic_hits.join("、")}</span>
              ) : null}
            </summary>
            <div style={{ marginTop: 8 }}>
              {row("回合策略", `${card.policy_action ?? "—"} / ${card.policy_reason ?? "—"}`)}
              {card.kind === "canned" ? (
                row(
                  "固定句播出",
                  <>
                    {played?.actual_played_text ?? out?.tts_text ?? "—"}
                    {played?.interrupted ? <span className={styles.cellSub}>（被打断）</span> : null}
                  </>,
                )
              ) : (
                <>
                  {card.repeat_guard_fired && row("复读守卫", "本轮开头注入了上一轮的反例")}
                  {card.goal_before && (
                    row(
                      "账本·生成前",
                      <>
                        还缺 {missing.length} 项
                        {missing.length ? `：${missing.join("；")}` : ""}
                        <span className={styles.cellSub}>（账本记到第 {card.ledger_turn_id} 句）</span>
                      </>,
                    )
                  )}
                  {ctx && (
                    <>
                      {row(
                        "上下文",
                        <>
                          共 {ctx.n_items} 条（system {ctx.n_system}）· 静态头 {ctx.static_head_chars} 字
                          <span className={styles.cellSub}> · 最近：</span>
                          {(ctx.last4 ?? [])
                            .map((m) => `${m.role === "user" ? "对方" : "AI"} ${m.chars}字${m.interrupted ? "⁂" : ""}`)
                            .join(" / ")}
                        </>,
                      )}
                      {ctx.situation && (
                        <>
                          {row("通话情况", <span className={styles.cellSub}>本轮注入的 system 消息</span>)}
                          <pre className={`${styles.previewPre} ${styles.mono}`} style={preStyle}>
                            {bodyOf(ctx.situation)}
                          </pre>
                        </>
                      )}
                      {ctx.guideline && (
                        <>
                          {row("本轮准则", "")}
                          <pre className={`${styles.previewPre} ${styles.mono}`} style={preStyle}>
                            {bodyOf(ctx.guideline)}
                          </pre>
                        </>
                      )}
                      {(ctx.other_system ?? []).map((m, i) => (
                        <pre
                          key={`o${i}`}
                          className={`${styles.previewPre} ${styles.mono}`}
                          style={preStyle}
                        >
                          {m.text}
                        </pre>
                      ))}
                    </>
                  )}
                  {!out
                    ? row("主脑", "（没有 output 快照：生成被取消或进程中断）")
                    : (() => {
                        const raw = out.raw_llm_text ?? "";
                        const tts = out.tts_text ?? "";
                        const cleaned = raw !== tts;
                        return (
                          <>
                            {out.final === false && (
                              <div style={{ marginBottom: 4 }}>
                                <span className={styles.badgeAmber}>被复读守卫丢弃</span>
                                <span className={styles.cellSub}> 这次输出与前面说过的话重复，下一张卡是重新生成的</span>
                              </div>
                            )}
                            {row("主脑原话", <span className={styles.mono}>{raw}</span>)}
                            {row(
                              "送 TTS",
                              <span className={styles.mono} style={{ fontWeight: cleaned ? 600 : 400 }}>
                                {tts}
                              </span>,
                            )}
                            {row(
                              "后处理",
                              <>
                                命中：{out.robotic_hits?.length ? out.robotic_hits.join("、") : "无"} · 用时{" "}
                                {out.elapsed_ms}ms
                                {out.extract_ms != null ? <span className={styles.cellSub}> · 记账 {out.extract_ms}ms</span> : null}
                                {out.cancelled ? <span className={styles.badgeAmber}>被取消</span> : null}
                                {out.read_note ? (
                                  <span className={styles.cellSub}> · 隐藏判读「{out.read_note}」</span>
                                ) : null}
                                {out.repeat_guard_next ? (
                                  <span className={styles.cellSub}> · 给下一轮留了复读反例</span>
                                ) : null}
                              </>,
                            )}
                          </>
                        );
                      })()}
                  {played && (
                    row(
                      "实际播出",
                      <>
                        {played.actual_played_text ?? "—"}
                        {played.filler_text ? <span className={styles.cellSub}> 垫音「{played.filler_text}」</span> : null}
                        {played.interrupted ? <span className={styles.badgeAmber}>被打断</span> : null}
                      </>,
                    )
                  )}
                  {card.goal_after && !ledger?.goals && (
                    row(
                      "账本·生成后",
                      <>
                        <span className={styles.cellSub}>文字侧，记账在回合内完成 · </span>
                        已记 {card.goal_after.confirmed?.length ?? 0} 项
                        {card.goal_after.confirmed?.length ? `：${card.goal_after.confirmed.join("；")}` : ""}
                        <span className={styles.cellSub}> · 还缺 </span>
                        {card.goal_after.missing?.length ?? 0} 项
                        {card.goal_after.missing?.length ? `：${card.goal_after.missing.join("；")}` : ""}
                      </>,
                    )
                  )}
                  {ledger?.goals && (
                    row(
                      "账本·生成后",
                      <>
                        +{(ledger.extract_latency ?? 0).toFixed(2)}s 才记上，已答 {ledger.done}/{ledger.total}
                        {changed.length
                          ? `：${changed.map((g) => `${g.label}=${g.value ?? "已确认"}`).join("；")}`
                          : ""}
                      </>,
                    )
                  )}
                </>
              )}
            </div>
          </details>
        );
      })}
    </div>
  );
}

export default function CallsSummaryPage() {
  const [rows, setRows] = useState<CallSummaryRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [needsLogin, setNeedsLogin] = useState(false);
  const [agentFilter, setAgentFilter] = useState<string>("all");
  const [qaGradeFilter, setQaGradeFilter] = useState<QaGradeFilter>("all");
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ArchiveDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [activeJumpId, setActiveJumpId] = useState<string | null>(null);
  const [liveQaReport, setLiveQaReport] = useState<QaReportView | null>(null);
  const [liveScore, setLiveScore] = useState<CallScoreView | null>(null);
  const [qaLoading, setQaLoading] = useState(false);
  const [qaError, setQaError] = useState<string | null>(null);
  const [badCaseLoading, setBadCaseLoading] = useState(false);
  const [badCaseError, setBadCaseError] = useState<string | null>(null);
  const [badCaseToast, setBadCaseToast] = useState<{
    scriptId: string;
    title: string;
    agentId: string;
  } | null>(null);

  const loadCalls = useCallback(async () => {
    setLoading(true);
    setError(null);
    setNeedsLogin(false);
    try {
      const res = await fetch("/api/inquiry-v2/calls?limit=100", { cache: "no-store" });
      if (res.status === 401) {
        setNeedsLogin(true);
        setRows([]);
        return;
      }
      const data = (await res.json().catch(() => ({}))) as {
        ok?: boolean;
        calls?: CallSummaryRow[];
        error?: string;
      };
      if (!res.ok || !data.ok) {
        setError(data.error || "加载通话记录失败");
        return;
      }
      setRows(Array.isArray(data.calls) ? data.calls : []);
    } catch {
      setError("网络请求失败，请稍后重试");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCalls();
  }, [loadCalls]);

  const openDetail = useCallback(async (callId: string) => {
    setSelectedId(callId);
    setDetail(null);
    setDetailError(null);
    setDetailLoading(true);
    setActiveJumpId(null);
    setLiveQaReport(null);
    setLiveScore(null);
    setQaError(null);
    setBadCaseError(null);
    setBadCaseToast(null);
    try {
      const res = await fetch(`/api/inquiry-v2/calls/${encodeURIComponent(callId)}`, {
        cache: "no-store",
      });
      if (res.status === 401) {
        setNeedsLogin(true);
        return;
      }
      const data = (await res.json().catch(() => ({}))) as ArchiveDetail & {
        ok?: boolean;
        error?: string;
      };
      if (!res.ok || !data.ok) {
        setDetailError(data.error || "加载通话详情失败");
        return;
      }
      setDetail(data);
    } catch {
      setDetailError("网络请求失败，请稍后重试");
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const availableAgentIds = useMemo(() => extractAvailableAgentIds(rows), [rows]);

  const filtered = useMemo(
    () =>
      filterCallRows(rows, {
        agentId: agentFilter,
        qaGrade: qaGradeFilter,
        query,
      }),
    [rows, agentFilter, qaGradeFilter, query],
  );

  const selectedRow = useMemo(
    () => rows.find((r) => r.id === selectedId) || null,
    [rows, selectedId],
  );

  const stats = useMemo(
    () => ({
      total: filtered.length,
      withRecording: filtered.filter((r) => r.recording.available).length,
      withPrice: filtered.filter((r) => Boolean(r.summary.price)).length,
      withStock: filtered.filter((r) => Boolean(r.summary.stock)).length,
    }),
    [filtered],
  );

  const handleCopyMarkdown = async () => {
    const md = buildCallsMarkdown(filtered);
    try {
      await navigator.clipboard.writeText(md);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      downloadText(md, "calls-summary.md", "text/markdown;charset=utf-8");
    }
  };

  const hasRecordingAudio = Boolean(selectedRow?.recording.available && selectedRow.recording.url);

  const handleJumpToTurn = useCallback(
    (item: ArchiveDetail["transcript"][number]) => {
      if (!hasRecordingAudio || !audioRef.current) return;
      const targetSec = resolveJumpTimestamp(
        item,
        detail?.header.created_at ?? selectedRow?.created_at ?? null,
        detail?.header.connected_at ?? null,
      );
      try {
        audioRef.current.currentTime = targetSec;
        void audioRef.current.play().catch(() => {});
        setActiveJumpId(item.message_id);
      } catch {
        // Ignore seek errors on unloaded media elements.
      }
    },
    [detail?.header.connected_at, detail?.header.created_at, hasRecordingAudio, selectedRow?.created_at],
  );

  const handleRunLiveQa = useCallback(async () => {
    if (!detail || !selectedId) return;
    setQaLoading(true);
    setQaError(null);
    try {
      const durationMs = selectedRow?.duration_ms ?? detail.header.duration_ms ?? 0;
      const durationS =
        typeof durationMs === "number" && Number.isFinite(durationMs) && durationMs > 0
          ? Math.round((durationMs / 1000) * 10) / 10
          : 0;
      const turns = detail.transcript.map((item) => ({
        speaker: item.speaker === "supplier" ? "customer" : "ai",
        text: item.text,
      }));
      const res = await fetch("/api/inquiry-v2/qa", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          call_id: selectedId,
          session_id: selectedId,
          turns,
          duration_s: durationS,
          save: true,
        }),
      });
      const data = (await res.json().catch(() => ({}))) as {
        ok?: boolean;
        qa_report?: QaReportView;
        score?: CallScoreView;
        error?: string;
      };
      if (!res.ok || !data.ok) {
        setQaError(data.error || "实时质检失败");
        return;
      }
      setLiveQaReport(data.qa_report ?? null);
      setLiveScore(data.score ?? null);
      // 刷新档案详情，同步更新 qa_status / qa_report / score
      const refreshRes = await fetch(`/api/inquiry-v2/calls/${encodeURIComponent(selectedId)}`, {
        cache: "no-store",
      });
      if (refreshRes.ok) {
        const refreshed = (await refreshRes.json().catch(() => null)) as
          | (ArchiveDetail & { ok?: boolean })
          | null;
        if (refreshed?.ok) setDetail(refreshed);
      }
    } catch {
      setQaError("质检请求失败，请稍后重试");
    } finally {
      setQaLoading(false);
    }
  }, [detail, selectedId, selectedRow?.duration_ms]);

  const badCasePayload = useMemo(() => buildBadCaseExtractPayload(detail), [detail]);

  const handleExportBadCase = useCallback(async () => {
    if (!badCasePayload) {
      setBadCaseError("本通电话暂无对方有效发言，无法生成坏案例台词本");
      return;
    }
    setBadCaseLoading(true);
    setBadCaseError(null);
    setBadCaseToast(null);
    try {
      const res = await fetch("/api/inquiry-v2/eval-scripts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(badCasePayload),
      });
      const data = (await res.json().catch(() => ({}))) as {
        ok?: boolean;
        script?: { script_id?: string; title?: string; agent_id?: string };
        error?: string;
      };
      if (!res.ok || !data.ok) {
        setBadCaseError(data.error || "导出坏案例台词本失败");
        return;
      }
      setBadCaseToast({
        scriptId: data.script?.script_id || "",
        title: data.script?.title || badCasePayload.title,
        agentId: data.script?.agent_id || badCasePayload.agent_id,
      });
    } catch {
      setBadCaseError("网络请求失败，请稍后重试");
    } finally {
      setBadCaseLoading(false);
    }
  }, [badCasePayload]);

  const activeQaReport = liveQaReport ?? detail?.telemetry?.qa_report ?? null;
  const activeScore = liveScore ?? detail?.telemetry?.score ?? null;
  const qaStatus = detail?.telemetry?.qa_status ?? null;
  const needsQaRetry = qaStatus === "pending_retry" || !activeQaReport;
  const drawerHangupView = useMemo(() => {
    if (!detail && !selectedRow) return null;
    return classifyHangupReason({
      reason: detail?.header.reason ?? selectedRow?.reason ?? null,
      call_result:
        detail?.result.call_result ??
        (detail?.result.hangup_reason
          ? { hangup_reason: detail.result.hangup_reason }
          : selectedRow?.summary.hangup_reason || selectedRow?.summary.outcome
            ? {
                hangup_reason: selectedRow?.summary.hangup_reason,
                call_outcome: selectedRow?.summary.outcome,
              }
            : undefined),
    });
  }, [detail, selectedRow]);
  const drawerRedialHref = useMemo(
    () =>
      buildCallRedialHref({
        agentId: detail?.header.agent_id ?? selectedRow?.agent_id ?? selectedRow?.summary.agent_id ?? null,
        phoneNumber: detail?.header.phone_number ?? selectedRow?.phone_number ?? null,
      }),
    [detail?.header.agent_id, detail?.header.phone_number, selectedRow],
  );
  const qaBadge = formatQaBadge(activeQaReport?.grade ?? null);
  const ttsCostLabel = formatTtsCostCny(detail?.telemetry?.tts_cost_cny_est ?? null);
  const canRenderRadar = shouldRenderRadarChart(activeScore);
  const radarData = useMemo(() => {
    if (!canRenderRadar || !activeScore?.dimensions) {
      return { points: [], pointsAttr: "" };
    }
    return computeRadarPolygonPoints(activeScore.dimensions, { cx: 110, cy: 110, radius: 74 });
  }, [activeScore, canRenderRadar]);
  const radarRings = useMemo(
    () => renderRadarRings(110, 110, 74, radarData.points.length),
    [radarData.points.length],
  );

  return (
    <ConsoleShell title="通话记录">
      <div className={styles.page}>
      <div className={styles.containerWide}>
        <header className={styles.header}>
          <div>
            <p className={styles.eyebrow}>Persona Voice · 询价档案</p>
            <h1 className={styles.title}>通话记录与询价汇总</h1>
            <p className={styles.subtitle}>
              集中查看每通电话的价格、现货与专票结论，点击任意行在右侧查看录音与完整逐字稿。
            </p>
          </div>
          <div className={styles.row}>
            <button type="button" onClick={() => void loadCalls()} className={styles.btn}>
              刷新
            </button>
          </div>
        </header>

        {needsLogin && (
          <div className={styles.authCard}>
            <h2 className={styles.cardTitle}>请先登录工作台</h2>
            <p className={styles.cardHint}>通话录音和逐字稿受管理员会话保护，登录后即可查看与导出。</p>
            <div style={{ marginTop: 20 }}>
              <Link href="/consult-v2/login?next=/consult-v2/calls" className={styles.btnPrimary}>
                前往登录
              </Link>
            </div>
          </div>
        )}

        {!needsLogin && (
          <>
            <section className={styles.kpiGrid}>
              <div className={styles.kpiCard}>
                <p className={styles.kpiLabel}>通话总数</p>
                <p className={styles.kpiValue}>{stats.total}</p>
              </div>
              <div className={styles.kpiCard}>
                <p className={styles.kpiLabel}>已留存录音</p>
                <p className={styles.kpiValue}>{stats.withRecording}</p>
              </div>
              <div className={styles.kpiCard}>
                <p className={styles.kpiLabel}>已提取价格</p>
                <p className={styles.kpiValue}>{stats.withPrice}</p>
              </div>
              <div className={styles.kpiCard}>
                <p className={styles.kpiLabel}>已确认现货/交期</p>
                <p className={styles.kpiValue}>{stats.withStock}</p>
              </div>
            </section>

            <section className={styles.toolbar}>
              <div className={styles.pills}>
                <select
                  aria-label="按人设筛选"
                  value={agentFilter}
                  onChange={(e) => setAgentFilter(e.target.value)}
                  className={styles.select}
                  style={{ maxWidth: 190 }}
                >
                  <option value="all">全部人设</option>
                  {availableAgentIds.map((id) => (
                    <option key={id} value={id}>
                      人设：{id}
                    </option>
                  ))}
                </select>
                {(
                  [
                    ["all", "全部评级"],
                    ["A", "A 级"],
                    ["B", "B 级"],
                    ["C", "C 级"],
                    ["D", "D 级待重呼"],
                    ["E", "E 级"],
                    ["F", "F 级"],
                    ["ungraded", "未质检"],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    onClick={() => setQaGradeFilter(value)}
                    className={`${styles.pill} ${qaGradeFilter === value ? styles.pillActive : ""}`}
                  >
                    {label}
                  </button>
                ))}
                <input
                  type="search"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="搜索厂家、电话、人设、配置/报价…"
                  className={styles.searchInput}
                />
              </div>

              <div className={styles.row}>
                <button
                  type="button"
                  disabled={filtered.length === 0}
                  onClick={() =>
                    downloadText(
                      `\uFEFF${buildCallsCsv(filtered)}`,
                      "calls-summary.csv",
                      "text/csv;charset=utf-8",
                    )
                  }
                  className={styles.btn}
                >
                  导出 CSV
                </button>
                <button
                  type="button"
                  disabled={filtered.length === 0}
                  onClick={() => void handleCopyMarkdown()}
                  className={styles.btnPrimary}
                >
                  {copied ? "已复制 Markdown" : "复制 Markdown 表格"}
                </button>
              </div>
            </section>

            {error && <div className={styles.bannerError}>{error}</div>}

            <section className={styles.cardFlush} style={{ marginTop: 16 }}>
              <div
                tabIndex={0}
                role="region"
                aria-label="通话汇总表"
                className={styles.tableWrapper}
              >
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th>厂家 / 通话标题</th>
                      <th>人设</th>
                      <th>质检评级</th>
                      <th>联系电话</th>
                      <th>配置 / 型号</th>
                      <th>价格 / 月租</th>
                      <th>现货 / 交期</th>
                      <th>专票</th>
                      <th>状态</th>
                      <th className={styles.textRight}>时长</th>
                      <th className={styles.textCenter}>录音</th>
                      <th className={styles.textRight}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {loading && (
                      <tr>
                        <td colSpan={12} className={styles.emptyCell}>
                          正在加载通话记录…
                        </td>
                      </tr>
                    )}
                    {!loading && filtered.length === 0 && (
                      <tr>
                        <td colSpan={12} className={styles.emptyCell}>
                          暂无符合条件的通话记录
                        </td>
                      </tr>
                    )}
                    {!loading &&
                      filtered.map((row) => {
                        const hangup = rowHangupView(row);
                        const rowAgentId = row.agent_id ?? row.summary.agent_id ?? null;
                        const rowGrade = row.qa_grade ?? row.summary.qa_grade ?? null;
                        const rowQaBadge = formatQaBadge(rowGrade);
                        const redialHref = buildCallRedialHref({
                          agentId: rowAgentId,
                          phoneNumber: row.phone_number,
                        });
                        return (
                          <tr
                            key={row.id}
                            onClick={() => void openDetail(row.id)}
                            className={`${styles.tableRowClickable} ${
                              row.id === selectedId ? styles.tableRowSelected : ""
                            }`}
                          >
                            <td>
                              <div className={styles.cellMain}>
                                {row.summary.supplier_name || row.title || "未命名通话"}
                              </div>
                              <div className={styles.cellSub}>
                                {formatTime(row.created_at)} · {row.message_count} 条对话
                              </div>
                            </td>
                            <td className={styles.mono}>
                              {rowAgentId || <span className={styles.cellEmpty}>—</span>}
                            </td>
                            <td>
                              {rowGrade ? (
                                <span
                                  className={styles.badge}
                                  style={{
                                    color: rowQaBadge.fg,
                                    background: rowQaBadge.bg,
                                  }}
                                >
                                  {rowQaBadge.grade} · {rowQaBadge.label}
                                </span>
                              ) : (
                                <span className={styles.cellEmpty}>未质检</span>
                              )}
                            </td>
                            <td className={`${styles.mono} ${styles.tabular}`}>
                              {row.phone_number || "—"}
                            </td>
                            <td>
                              {row.summary.recommended_model ||
                                row.summary.config || <span className={styles.cellEmpty}>—</span>}
                            </td>
                            <td className={styles.tabular}>
                              {row.summary.price ||
                                row.summary.rental || <span className={styles.cellEmpty}>—</span>}
                            </td>
                            <td>
                              {row.summary.stock ||
                                row.summary.delivery || <span className={styles.cellEmpty}>—</span>}
                            </td>
                            <td>
                              {row.summary.invoice ||
                                row.summary.tax || <span className={styles.cellEmpty}>—</span>}
                            </td>
                            <td>
                              <div className={styles.row} style={{ gap: 6, flexWrap: "wrap" }}>
                                <span className={statusBadgeClass(row)}>{statusLabel(row)}</span>
                                {hangup.code !== "unknown" && (
                                  <span className={hangupBadgeClass(hangup.tone)}>{hangup.label}</span>
                                )}
                              </div>
                            </td>
                            <td className={`${styles.textRight} ${styles.tabular}`}>
                              {formatDuration(row.duration_ms)}
                            </td>
                            <td className={styles.textCenter}>
                              {row.recording.available ? (
                                <span className={styles.badgeBlue}>可播放</span>
                              ) : (
                                <span className={styles.cellEmpty}>暂无</span>
                              )}
                            </td>
                            <td className={styles.textRight}>
                              {row.status !== "active" && row.phone_number ? (
                                <Link
                                  href={redialHref}
                                  onClick={(e) => e.stopPropagation()}
                                  className={styles.btnGhost}
                                  style={{ color: "var(--blue)" }}
                                >
                                  一键重拨
                                </Link>
                              ) : (
                                <span className={styles.cellEmpty}>—</span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}
      </div>

      {selectedId && (
        <div className={styles.drawerOverlay}>
          <div
            className={styles.drawerBackdrop}
            onClick={() => setSelectedId(null)}
            aria-hidden="true"
          />
          <aside className={styles.drawerPanel} role="dialog" aria-label="通话详情">
            <div className={styles.drawerHeader}>
              <div>
                <div className={styles.row} style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                  <h2 className={styles.cardTitle}>
                    {selectedRow?.summary.supplier_name ||
                      detail?.header.title ||
                      selectedRow?.title ||
                      "通话详情"}
                  </h2>
                  {drawerHangupView && (
                    <span className={hangupBadgeClass(drawerHangupView.tone)}>
                      {drawerHangupView.label}
                    </span>
                  )}
                </div>
                <p className={styles.cellSub}>
                  {selectedRow?.phone_number || detail?.header.phone_number || "—"} ·{" "}
                  {formatTime(selectedRow?.created_at || detail?.header.created_at || null)} ·{" "}
                  {formatDuration(selectedRow?.duration_ms ?? detail?.header.duration_ms ?? null)}
                </p>
              </div>
              <div className={styles.row} style={{ gap: 8 }}>
                {(detail?.header.phone_number || selectedRow?.phone_number) && (
                  <Link href={drawerRedialHref} className={styles.btn}>
                    一键重拨
                  </Link>
                )}
                <button type="button" onClick={() => setSelectedId(null)} className={styles.btnGhost}>
                  关闭
                </button>
              </div>
            </div>

            <div className={styles.drawerBody}>
              <div className={styles.audioCard}>
                <div className={styles.rowBetween}>
                  <span className={styles.cellMain}>通话录音</span>
                  {selectedRow?.recording.available && selectedRow.recording.url && (
                    <a
                      href={`${selectedRow.recording.url}?download=1`}
                      className={styles.btnGhost}
                      style={{ color: "var(--blue)" }}
                    >
                      下载 WAV（{formatBytes(selectedRow.recording.size)}）
                    </a>
                  )}
                </div>
                {selectedRow?.recording.available && selectedRow.recording.url ? (
                  <audio
                    ref={audioRef}
                    controls
                    preload="none"
                    src={selectedRow.recording.url}
                    className={styles.audio}
                  />
                ) : (
                  <p className={styles.cardHint}>
                    暂未检测到本地录音文件（后续接入腾讯云 COS 后将自动归档并支持在线回放）。
                  </p>
                )}
              </div>

              <div className={styles.qaTelemetryCard}>
                <div className={styles.telemetryHeader}>
                  <div className={styles.telemetryMeta}>
                    <span
                      className={styles.gradePill}
                      style={{ color: qaBadge.fg, background: qaBadge.bg }}
                    >
                      {qaBadge.label}
                    </span>
                    <span className={styles.costPill} title="预估 TTS 合成费用">
                      TTS 成本 {ttsCostLabel}
                    </span>
                    {qaStatus === "pending_retry" && (
                      <span
                        className={styles.badgeAmber}
                        title={detail?.telemetry?.qa_error || "挂断后自动质检超时或失败，可点击重新质检"}
                      >
                        待重试质检
                      </span>
                    )}
                  </div>
                  <div className={styles.row} style={{ gap: 8, flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className={styles.btn}
                      disabled={qaLoading || detailLoading || !detail || detail.transcript.length === 0}
                      onClick={() => void handleRunLiveQa()}
                    >
                      {qaLoading ? "质检中…" : needsQaRetry ? "重新质检" : "实时质检"}
                    </button>
                    <button
                      type="button"
                      className={styles.btnPrimary}
                      disabled={badCaseLoading || detailLoading || !badCasePayload}
                      title={
                        badCasePayload
                          ? "提取对方真实台词生成坏案例台词本"
                          : "本通电话暂无对方有效发言，无法生成坏案例台词本"
                      }
                      onClick={() => void handleExportBadCase()}
                    >
                      {badCaseLoading ? "生成中…" : "一键转为坏案例台词本"}
                    </button>
                  </div>
                </div>

                {qaError && <div className={styles.bannerError}>{qaError}</div>}
                {badCaseError && <div className={styles.bannerError}>{badCaseError}</div>}
                {badCaseToast && (
                  <div className={styles.bannerSuccess}>
                    已生成坏案例台词本「{badCaseToast.title}」
                    {badCaseToast.scriptId ? `（${badCaseToast.scriptId}）` : ""}。{" "}
                    <Link
                      href={buildBadCaseAgentHref({
                        agentId: badCaseToast.agentId,
                        scriptId: badCaseToast.scriptId,
                      })}
                      style={{ color: "inherit", textDecoration: "underline", fontWeight: 600 }}
                    >
                      前往人设工作台复跑与 Plan B 诊断 →
                    </Link>
                  </div>
                )}

                {Array.isArray(activeQaReport?.tags) && activeQaReport.tags.length > 0 && (
                  <div className={styles.tagList}>
                    {activeQaReport.tags.slice(0, 3).map((tag) => (
                      <span key={tag} className={styles.tagPill}>
                        {tag}
                      </span>
                    ))}
                  </div>
                )}

                <div className={styles.radarLayout}>
                  {canRenderRadar ? (
                    <>
                      <svg
                        width="196"
                        height="196"
                        viewBox="0 0 220 220"
                        role="img"
                        aria-label="通话五维质检雷达图"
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
                              y={pt.axisY + (pt.axisY - 110) * 0.22}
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
                        {typeof activeScore?.total_score === "number" &&
                          Number.isFinite(activeScore.total_score) && (
                            <div className={styles.dimRow}>
                              <span>综合评分</span>
                              <strong className={styles.tabular}>
                                {Math.round(activeScore.total_score)}
                              </strong>
                            </div>
                          )}
                        {radarData.points.map((pt) => (
                          <div key={pt.key} className={styles.dimRow}>
                            <span>{pt.label}</span>
                            <strong className={styles.tabular}>{Math.round(pt.value)}</strong>
                          </div>
                        ))}
                      </div>
                    </>
                  ) : (
                    <div className={styles.radarPlaceholder}>
                      暂无评分（点击右上角「实时质检」可按防自嗨规则即时评分）
                    </div>
                  )}
                </div>

                {activeQaReport?.reason_summary && (
                  <p className={styles.qaReasonText}>
                    <strong>判定依据：</strong>
                    {activeQaReport.reason_summary}
                  </p>
                )}
              </div>

              {selectedRow && (
                <div className={styles.conclusionGrid}>
                  {[
                    ["推荐型号", selectedRow.summary.recommended_model],
                    ["价格", selectedRow.summary.price],
                    ["现货 / 交期", selectedRow.summary.stock],
                    ["专票", selectedRow.summary.invoice],
                  ].map(([label, value]) => (
                    <div key={label} className={styles.conclusionCard}>
                      <p className={styles.conclusionLabel}>{label}</p>
                      <p className={styles.conclusionValue}>{value || "待确认"}</p>
                    </div>
                  ))}
                </div>
              )}

              <div style={{ marginTop: 22 }}>
                <h3 className={styles.cardTitle}>
                  白盒逐轮账单
                  <span className={styles.cellSub} style={{ marginLeft: 8, fontWeight: 400 }}>
                    每轮喂给主脑什么 → 主脑原话 → 清洗后 → 实际播出 → 账本滞后
                  </span>
                </h3>
                {detailLoading && <p className={styles.emptyCell}>正在读取快照…</p>}
                {!detailLoading && !detailError && detail && <TurnTracePanel cards={detail.trace ?? []} />}
              </div>

              <div style={{ marginTop: 22 }}>
                <h3 className={styles.cardTitle}>完整逐字稿</h3>
                {detailLoading && <p className={styles.emptyCell}>正在读取逐字稿…</p>}
                {detailError && <div className={styles.bannerError}>{detailError}</div>}
                {!detailLoading && !detailError && detail && detail.transcript.length === 0 && (
                  <p className={styles.emptyCell}>本通电话暂无对话逐字稿。</p>
                )}
                {!detailLoading && !detailError && detail && detail.transcript.length > 0 && (
                  <div className={styles.bubbles}>
                    {detail.transcript.map((item) => {
                      const isAgent = item.speaker === "agent";
                      const isActive = activeJumpId === item.message_id;
                      const jumpSec = resolveJumpTimestamp(
                        item,
                        detail.header.created_at ?? selectedRow?.created_at ?? null,
                      );
                      const avatarButton = (
                        <button
                          type="button"
                          disabled={!hasRecordingAudio}
                          onClick={() => handleJumpToTurn(item)}
                          className={`${styles.avatarBtn} ${
                            isAgent ? styles.avatarAgent : styles.avatarUser
                          } ${isActive ? styles.avatarBtnActive : ""}`}
                          title={
                            hasRecordingAudio
                              ? `点击跳至 ${jumpSec}s 回放`
                              : "当前通话暂无录音"
                          }
                          aria-label={
                            hasRecordingAudio
                              ? `跳至 ${jumpSec} 秒回放${isAgent ? "AI 采购" : "对方"}发言`
                              : `${isAgent ? "AI 采购" : "对方"}头像`
                          }
                        >
                          {isAgent ? "AI" : "客"}
                        </button>
                      );
                      return (
                        <div
                          key={item.message_id}
                          className={isAgent ? styles.bubbleRowAgent : styles.bubbleRowUser}
                        >
                          {!isAgent && avatarButton}
                          <div className={isAgent ? styles.bubbleBodyAgent : styles.bubbleBodyUser}>
                            <span className={styles.bubbleMeta}>
                              {isAgent ? "AI 采购" : "对方"}
                              {item.interrupted ? " · 被打断" : ""}
                              {!isAgent &&
                                typeof item.asr_latency_ms === "number" &&
                                Number.isFinite(item.asr_latency_ms) && (
                                  <span
                                    className={styles.latencyPill}
                                    title="ASR 识别耗时"
                                  >
                                    {Math.round(item.asr_latency_ms)}ms
                                  </span>
                                )}
                            </span>
                            <div className={isAgent ? styles.bubbleAgent : styles.bubbleUser}>
                              {item.text || "（空内容）"}
                            </div>
                          </div>
                          {isAgent && avatarButton}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className={styles.drawerFooter}>
                <div>通话编号：{selectedId}</div>
                {detail?.result.hangup_reason && <div>挂断原因：{detail.result.hangup_reason}</div>}
              </div>
            </div>
          </aside>
        </div>
      )}
    </div>
    </ConsoleShell>
  );
}
