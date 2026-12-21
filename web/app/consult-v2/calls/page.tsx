"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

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

function statusPillClass(row: CallSummaryRow): string {
  if (row.status === "active") return "bg-amber-50 text-amber-700 ring-amber-200";
  if (row.recording.available || row.message_count > 0) {
    return "bg-emerald-50 text-emerald-700 ring-emerald-200";
  }
  return "bg-slate-100 text-slate-600 ring-slate-200";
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
      if (filter === "plc_replacement" && row.summary.profile_id !== "plc_replacement") {
        return false;
      }
      if (filter === "other" && row.summary.profile_id === "plc_replacement") {
        return false;
      }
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

  const stats = useMemo(() => {
    const withRecording = filtered.filter((r) => r.recording.available).length;
    const withPrice = filtered.filter((r) => Boolean(r.summary.price)).length;
    const withStock = filtered.filter((r) => Boolean(r.summary.stock)).length;
    return { total: filtered.length, withRecording, withPrice, withStock };
  }, [filtered]);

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
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <div className="mx-auto max-w-7xl px-6 py-8 lg:px-8">
        {/* Top bar */}
        <header className="flex flex-col gap-4 border-b border-slate-200 pb-6 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="text-xs font-medium tracking-wider text-slate-500 uppercase">
              Persona Voice · 询价档案
            </p>
            <h1 className="mt-1 text-2xl font-semibold tracking-tight text-slate-900">
              通话记录与询价汇总
            </h1>
            <p className="mt-1 text-sm text-slate-500">
              集中查看每通电话的价格、现货与专票结论，点击任意行查看录音与完整逐字稿。
            </p>
          </div>
          <nav className="flex flex-wrap items-center gap-2">
            <Link
              href="/consult-v2"
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 transition hover:bg-slate-100"
            >
              任务工作台
            </Link>
            <Link
              href="/consult-v2/phone"
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 transition hover:bg-slate-100"
            >
              拨号控制台
            </Link>
            <button
              type="button"
              onClick={() => void loadCalls()}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 transition hover:bg-slate-100"
            >
              刷新
            </button>
          </nav>
        </header>

        {/* Login prompt */}
        {needsLogin && (
          <div className="mt-8 rounded-2xl border border-slate-200 bg-white p-10 text-center shadow-sm">
            <h2 className="text-lg font-semibold text-slate-900">请先登录工作台</h2>
            <p className="mt-2 text-sm text-slate-500">
              通话录音和逐字稿受管理员会话保护，登录后即可查看与导出。
            </p>
            <Link
              href="/consult-v2/login?next=/consult-v2/calls"
              className="mt-5 inline-flex items-center rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-medium text-white transition hover:bg-slate-800"
            >
              前往登录
            </Link>
          </div>
        )}

        {!needsLogin && (
          <>
            {/* Summary KPIs */}
            <section className="mt-6 grid grid-cols-2 gap-4 sm:grid-cols-4">
              <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-sm">
                <p className="text-xs font-medium text-slate-500">通话总数</p>
                <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">
                  {stats.total}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-sm">
                <p className="text-xs font-medium text-slate-500">已留存录音</p>
                <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">
                  {stats.withRecording}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-sm">
                <p className="text-xs font-medium text-slate-500">已提取价格</p>
                <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">
                  {stats.withPrice}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-sm">
                <p className="text-xs font-medium text-slate-500">已确认现货/交期</p>
                <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">
                  {stats.withStock}
                </p>
              </div>
            </section>

            {/* Filter & export toolbar */}
            <section className="mt-6 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex flex-wrap items-center gap-2">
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
                    className={`rounded-full px-3.5 py-1.5 text-sm font-medium transition ${
                      filter === value
                        ? "bg-slate-900 text-white"
                        : "bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100"
                    }`}
                  >
                    {label}
                  </button>
                ))}
                <input
                  type="search"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="搜索厂家、电话、型号…"
                  className="ml-0 w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-400 focus:outline-none sm:ml-2 sm:w-64"
                />
              </div>

              <div className="flex items-center gap-2">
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
                  className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  导出 CSV
                </button>
                <button
                  type="button"
                  disabled={filtered.length === 0}
                  onClick={() => void handleCopyMarkdown()}
                  className="rounded-lg bg-slate-900 px-3 py-1.5 text-sm font-medium text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {copied ? "已复制 Markdown" : "复制 Markdown 表格"}
                </button>
              </div>
            </section>

            {error && (
              <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
                {error}
              </div>
            )}

            {/* Main summary table */}
            <section className="mt-4 overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-sm">
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
                  <thead className="bg-slate-50/80 text-xs font-medium tracking-wide text-slate-500">
                    <tr>
                      <th className="px-4 py-3">厂家 / 通话标题</th>
                      <th className="px-4 py-3">联系电话</th>
                      <th className="px-4 py-3">推荐型号</th>
                      <th className="px-4 py-3">价格</th>
                      <th className="px-4 py-3">现货 / 交期</th>
                      <th className="px-4 py-3">专票</th>
                      <th className="px-4 py-3">状态</th>
                      <th className="px-4 py-3 text-right">时长</th>
                      <th className="px-4 py-3 text-center">录音</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {loading && (
                      <tr>
                        <td colSpan={9} className="px-4 py-12 text-center text-slate-400">
                          正在加载通话记录…
                        </td>
                      </tr>
                    )}
                    {!loading && filtered.length === 0 && (
                      <tr>
                        <td colSpan={9} className="px-4 py-12 text-center text-slate-400">
                          暂无符合条件的通话记录
                        </td>
                      </tr>
                    )}
                    {!loading &&
                      filtered.map((row) => {
                        const isSelected = row.id === selectedId;
                        return (
                          <tr
                            key={row.id}
                            onClick={() => void openDetail(row.id)}
                            className={`cursor-pointer transition ${
                              isSelected ? "bg-slate-100/90" : "hover:bg-slate-50"
                            }`}
                          >
                            <td className="px-4 py-3.5">
                              <div className="font-medium text-slate-900">
                                {row.summary.supplier_name || row.title || "未命名通话"}
                              </div>
                              <div className="mt-0.5 text-xs text-slate-400">
                                {formatTime(row.created_at)} · {row.message_count} 条对话
                              </div>
                            </td>
                            <td className="px-4 py-3.5 font-mono text-xs text-slate-600 tabular-nums">
                              {row.phone_number || "—"}
                            </td>
                            <td className="px-4 py-3.5 text-slate-700">
                              {row.summary.recommended_model || (
                                <span className="text-slate-300">—</span>
                              )}
                            </td>
                            <td className="px-4 py-3.5 text-slate-700 tabular-nums">
                              {row.summary.price || <span className="text-slate-300">—</span>}
                            </td>
                            <td className="px-4 py-3.5 text-slate-700">
                              {row.summary.stock || <span className="text-slate-300">—</span>}
                            </td>
                            <td className="px-4 py-3.5 text-slate-700">
                              {row.summary.invoice || <span className="text-slate-300">—</span>}
                            </td>
                            <td className="px-4 py-3.5">
                              <span
                                className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${statusPillClass(row)}`}
                              >
                                {statusLabel(row)}
                              </span>
                            </td>
                            <td className="px-4 py-3.5 text-right text-slate-600 tabular-nums">
                              {formatDuration(row.duration_ms)}
                            </td>
                            <td className="px-4 py-3.5 text-center">
                              {row.recording.available ? (
                                <span className="inline-flex items-center rounded-full bg-blue-50 px-2.5 py-0.5 text-xs font-medium text-blue-700 ring-1 ring-blue-200 ring-inset">
                                  可播放
                                </span>
                              ) : (
                                <span className="text-xs text-slate-300">暂无</span>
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

      {/* Slide-over detail drawer */}
      {selectedId && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div
            className="fixed inset-0 bg-slate-900/20 backdrop-blur-[1px]"
            onClick={() => setSelectedId(null)}
            aria-hidden="true"
          />
          <aside className="relative z-10 flex h-full w-full max-w-xl flex-col bg-white shadow-2xl">
            <div className="flex items-start justify-between border-b border-slate-200 px-6 py-5">
              <div className="min-w-0 pr-4">
                <h2 className="truncate text-lg font-semibold text-slate-900">
                  {selectedRow?.summary.supplier_name ||
                    detail?.header.title ||
                    selectedRow?.title ||
                    "通话详情"}
                </h2>
                <p className="mt-1 font-mono text-xs text-slate-500">
                  {selectedRow?.phone_number || detail?.header.phone_number || "—"} ·{" "}
                  {formatTime(selectedRow?.created_at || detail?.header.created_at || null)} ·{" "}
                  {formatDuration(selectedRow?.duration_ms ?? detail?.header.duration_ms ?? null)}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setSelectedId(null)}
                className="rounded-lg px-2.5 py-1 text-sm text-slate-500 transition hover:bg-slate-100 hover:text-slate-900"
              >
                关闭
              </button>
            </div>

            <div className="flex-1 overflow-y-auto px-6 py-5">
              {/* Recording block */}
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-medium text-slate-900">通话录音</h3>
                  {selectedRow?.recording.available && selectedRow.recording.url && (
                    <a
                      href={`${selectedRow.recording.url}?download=1`}
                      className="text-xs font-medium text-blue-600 hover:text-blue-700"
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
                    className="mt-3 w-full"
                  />
                ) : (
                  <p className="mt-2 text-xs text-slate-500">
                    暂未检测到本地录音文件（后续接入腾讯云 COS 后将自动归档并支持在线回放）。
                  </p>
                )}
              </div>

              {/* Key extracted conclusions */}
              {selectedRow && (
                <div className="mt-5 grid grid-cols-2 gap-3">
                  {[
                    ["推荐型号", selectedRow.summary.recommended_model],
                    ["价格", selectedRow.summary.price],
                    ["现货 / 交期", selectedRow.summary.stock],
                    ["专票", selectedRow.summary.invoice],
                  ].map(([label, value]) => (
                    <div
                      key={label}
                      className="rounded-xl border border-slate-200/80 bg-white p-3"
                    >
                      <p className="text-xs text-slate-400">{label}</p>
                      <p className="mt-1 text-sm font-medium text-slate-900">
                        {value || "待确认"}
                      </p>
                    </div>
                  ))}
                </div>
              )}

              {/* Transcript */}
              <div className="mt-6">
                <h3 className="text-sm font-medium text-slate-900">完整逐字稿</h3>
                {detailLoading && (
                  <p className="mt-4 text-sm text-slate-400">正在读取逐字稿…</p>
                )}
                {detailError && (
                  <p className="mt-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">
                    {detailError}
                  </p>
                )}
                {!detailLoading && !detailError && detail && detail.transcript.length === 0 && (
                  <p className="mt-4 text-sm text-slate-400">本通电话暂无对话逐字稿。</p>
                )}
                {!detailLoading && !detailError && detail && detail.transcript.length > 0 && (
                  <div className="mt-3 space-y-3">
                    {detail.transcript.map((item) => {
                      const isAgent = item.speaker === "agent";
                      return (
                        <div
                          key={item.message_id}
                          className={`flex flex-col ${isAgent ? "items-end" : "items-start"}`}
                        >
                          <span className="mb-1 text-[11px] text-slate-400">
                            {isAgent ? "AI 采购" : "对方"}
                            {item.interrupted ? " · 被打断" : ""}
                          </span>
                          <div
                            className={`max-w-[85%] rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed ${
                              isAgent
                                ? "bg-slate-900 text-white"
                                : "border border-slate-200 bg-slate-50 text-slate-800"
                            }`}
                          >
                            {item.text || "（空内容）"}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Meta footer */}
              <div className="mt-6 border-t border-slate-100 pt-4 text-xs text-slate-400">
                <div>通话编号：{selectedId}</div>
                {detail?.result.hangup_reason && (
                  <div className="mt-1">挂断原因：{detail.result.hangup_reason}</div>
                )}
              </div>
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
