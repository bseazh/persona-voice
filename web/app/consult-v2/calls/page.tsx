"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import styles from "../console.module.css";
import {
  buildCallsCsv,
  buildCallsMarkdown,
  formatBytes,
  formatDuration,
  statusLabel,
  type CallSummaryRow,
} from "@/lib/inquiry-v2/calls-export";

type ArchiveDetail = {
  call_id: string;
  header: {
    title: string;
    phone_number: string | null;
    status: string;
    voice_state: string | null;
    reason: string | null;
    created_at: string | null;
    ended_at: string | null;
    duration_ms: number | null;
  };
  transcript: {
    message_id: string;
    turn_id: number | null;
    speaker: "supplier" | "agent";
    text: string;
    interrupted: boolean;
    created_at: string | null;
  }[];
  recording: { file: string; path: string | null } | null;
  result: {
    call_result: Record<string, unknown> | null;
    hangup_reason: string | null;
  };
};

type FilterMode = "all" | "plc_replacement" | "other";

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

export default function CallsSummaryPage() {
  const [rows, setRows] = useState<CallSummaryRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [needsLogin, setNeedsLogin] = useState(false);
  const [filter, setFilter] = useState<FilterMode>("all");
  const [query, setQuery] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ArchiveDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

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

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return rows.filter((row) => {
      if (filter === "plc_replacement" && row.summary.profile_id !== "plc_replacement") return false;
      if (filter === "other" && row.summary.profile_id === "plc_replacement") return false;
      if (!q) return true;
      const haystack = [
        row.title,
        row.summary.supplier_name || "",
        row.phone_number || "",
        row.summary.recommended_model || "",
        row.summary.price || "",
        row.summary.stock || "",
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [rows, filter, query]);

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

  return (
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
          <nav className={styles.nav} aria-label="页面导航">
            <Link href="/consult-v2" className={styles.btn}>
              任务工作台
            </Link>
            <Link href="/consult-v2/phone" className={styles.btn}>
              拨号控制台
            </Link>
            <button type="button" onClick={() => void loadCalls()} className={styles.btn}>
              刷新
            </button>
          </nav>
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
                {(
                  [
                    ["all", "全部通话"],
                    ["plc_replacement", "PLC 替代询价"],
                    ["other", "其他通话"],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    onClick={() => setFilter(value)}
                    className={`${styles.pill} ${filter === value ? styles.pillActive : ""}`}
                  >
                    {label}
                  </button>
                ))}
                <input
                  type="search"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="搜索厂家、电话、型号…"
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
                      <th>联系电话</th>
                      <th>推荐型号</th>
                      <th>价格</th>
                      <th>现货 / 交期</th>
                      <th>专票</th>
                      <th>状态</th>
                      <th className={styles.textRight}>时长</th>
                      <th className={styles.textCenter}>录音</th>
                    </tr>
                  </thead>
                  <tbody>
                    {loading && (
                      <tr>
                        <td colSpan={9} className={styles.emptyCell}>
                          正在加载通话记录…
                        </td>
                      </tr>
                    )}
                    {!loading && filtered.length === 0 && (
                      <tr>
                        <td colSpan={9} className={styles.emptyCell}>
                          暂无符合条件的通话记录
                        </td>
                      </tr>
                    )}
                    {!loading &&
                      filtered.map((row) => (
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
                          <td className={`${styles.mono} ${styles.tabular}`}>
                            {row.phone_number || "—"}
                          </td>
                          <td>
                            {row.summary.recommended_model || <span className={styles.cellEmpty}>—</span>}
                          </td>
                          <td className={styles.tabular}>
                            {row.summary.price || <span className={styles.cellEmpty}>—</span>}
                          </td>
                          <td>
                            {row.summary.stock || <span className={styles.cellEmpty}>—</span>}
                          </td>
                          <td>
                            {row.summary.invoice || <span className={styles.cellEmpty}>—</span>}
                          </td>
                          <td>
                            <span className={statusBadgeClass(row)}>{statusLabel(row)}</span>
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
                        </tr>
                      ))}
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
                <h2 className={styles.cardTitle}>
                  {selectedRow?.summary.supplier_name ||
                    detail?.header.title ||
                    selectedRow?.title ||
                    "通话详情"}
                </h2>
                <p className={styles.cellSub}>
                  {selectedRow?.phone_number || detail?.header.phone_number || "—"} ·{" "}
                  {formatTime(selectedRow?.created_at || detail?.header.created_at || null)} ·{" "}
                  {formatDuration(selectedRow?.duration_ms ?? detail?.header.duration_ms ?? null)}
                </p>
              </div>
              <button type="button" onClick={() => setSelectedId(null)} className={styles.btnGhost}>
                关闭
              </button>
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
                      return (
                        <div
                          key={item.message_id}
                          className={isAgent ? styles.bubbleGroupAgent : styles.bubbleGroupUser}
                        >
                          <span className={styles.bubbleMeta}>
                            {isAgent ? "AI 采购" : "对方"}
                            {item.interrupted ? " · 被打断" : ""}
                          </span>
                          <div className={isAgent ? styles.bubbleAgent : styles.bubbleUser}>
                            {item.text || "（空内容）"}
                          </div>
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
  );
}
