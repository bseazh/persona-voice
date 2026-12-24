"use client";

import { useCallback, useEffect, useState } from "react";

import type { CrmReport } from "@/lib/inquiry-v2/driver-client";
import { buildFunnelSvgRows } from "@/lib/inquiry-v2/s4-helpers";

import { ConsoleShell } from "../../console-shell";
import styles from "../s4.module.css";

type Tab = "board" | "ranking" | "profile";

const EMPTY_REPORT: CrmReport = {
  briefing: [],
  alerts: { pending_follow: 0, expected_deals: 0, expiring: 0 },
  funnel: [],
  goal_progress: { target: 10, achieved: 0, percent: 0 },
};

export default function CrmReportPage() {
  const [tab, setTab] = useState<Tab>("board");
  const [report, setReport] = useState<CrmReport>(EMPTY_REPORT);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await fetch("/api/inquiry-v2/crm?view=report", { cache: "no-store" });
      const data = await res.json();
      if (data?.ok) setReport(data.report);
      else setError(data?.detail || data?.error || "加载失败");
    } catch (err) {
      setError(String(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const funnelRows = buildFunnelSvgRows(report.funnel, 480);
  const tabs: Array<{ id: Tab; label: string }> = [
    { id: "board", label: "数据看板" },
    { id: "ranking", label: "业务排名" },
    { id: "profile", label: "客户画像" },
  ];

  return (
    <ConsoleShell>
      <div className={styles.container}>
        <header className={styles.header}>
          <div>
            <h1 className={styles.title}>数据中心</h1>
            <p className={styles.subtitle}>业务简报 8 指标 · 业务预警 · 销售漏斗 · 业绩目标进度</p>
          </div>
          <button type="button" className={styles.btn} onClick={load}>
            刷新
          </button>
        </header>

        <div className={styles.tabBar} role="tablist">
          {tabs.map((t) => (
            <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} className={`${styles.tabBtn} ${tab === t.id ? styles.tabBtnActive : ""}`} onClick={() => setTab(t.id)}>
              {t.label}
            </button>
          ))}
        </div>

        {error ? <div className={styles.error}>{error}</div> : null}

        {tab === "board" && (
          <>
            <section className={styles.kpiGrid} aria-label="业务简报">
              {(report.briefing.length ? report.briefing : []).map((b) => (
                <div key={b.key} className={styles.kpiCard}>
                  <span className={styles.subtitle}>{b.label}</span>
                  <span className={styles.kpiValue}>{Number.isFinite(b.value) ? b.value : 0}</span>
                </div>
              ))}
            </section>

            <section className={styles.card}>
              <h2 className={styles.cardTitle}>业务预警</h2>
              <div className={styles.row}>
                <span className={`${styles.badge} ${styles.badgeWarn}`}>待跟进 {report.alerts.pending_follow}</span>
                <span className={`${styles.badge} ${styles.badgeOk}`}>预计成交 {report.alerts.expected_deals}</span>
                <span className={`${styles.badge} ${styles.badgeDanger}`}>即将掉保 {report.alerts.expiring}</span>
              </div>
            </section>

            <section className={styles.card}>
              <h2 className={styles.cardTitle}>销售漏斗</h2>
              <svg width="100%" viewBox={`0 0 520 ${Math.max(funnelRows.length * 44, 44)}`} role="img" aria-label="销售漏斗">
                {funnelRows.map((r) => (
                  <g key={r.stage} transform={`translate(0, ${r.y})`}>
                    <rect x={(520 - r.width) / 2} y={4} width={r.width} height={32} rx={6} fill="#4f7afd" opacity={0.85} />
                    <text x={260} y={25} textAnchor="middle" fontSize={13} fill={r.width > 120 ? "#ffffff" : "#303133"}>
                      {r.label} {r.count}（{r.rate}%）
                    </text>
                  </g>
                ))}
              </svg>
            </section>

            <section className={styles.card}>
              <h2 className={styles.cardTitle}>
                业绩目标：签约 {report.goal_progress.achieved} / {report.goal_progress.target}（{report.goal_progress.percent}%）
              </h2>
              <div className={styles.progressTrack}>
                <div className={styles.progressFill} style={{ width: `${report.goal_progress.percent}%` }} />
              </div>
            </section>
          </>
        )}

        {tab === "ranking" && (
          <section className={styles.card}>
            <h2 className={styles.cardTitle}>业务排名</h2>
            <div className={styles.empty}>按负责人统计签约数的排名将在有跟进数据后展示。</div>
          </section>
        )}

        {tab === "profile" && (
          <section className={styles.card}>
            <h2 className={styles.cardTitle}>客户画像</h2>
            <div className={styles.empty}>地区 / 运营商 / 行业分布将基于公海线索标签自动汇总。</div>
          </section>
        )}
      </div>
    </ConsoleShell>
  );
}
