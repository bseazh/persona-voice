"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { ConsoleShell } from "@/app/consult-v2/console-shell";
import type { WorkbenchStatsOut } from "@/lib/inquiry-v2/driver-client";
import { buildOutcomeMatrix14 } from "@/lib/inquiry-v2/workbench-helpers";

import styles from "../workbench.module.css";

type StatTab = "overview" | "matrix" | "duration" | "intent" | "eval";

export default function WorkbenchStatPage() {
  const [activeTab, setActiveTab] = useState<StatTab>("overview");
  const [granularity, setGranularity] = useState<"day" | "month" | "year">("day");
  const [includeTest, setIncludeTest] = useState(true);
  const [stats, setStats] = useState<WorkbenchStatsOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadStats = useCallback(async () => {
    setError(null);
    try {
      const resp = await fetch(
        `/api/inquiry-v2/workbench?granularity=${granularity}&include_test=${includeTest}`,
        { cache: "no-store" },
      );
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "加载统计失败");
      }
      setStats(json.stats);
    } catch (err) {
      setError(String(err));
    }
  }, [granularity, includeTest]);

  useEffect(() => {
    void loadStats();
  }, [loadStats]);

  const outcomeRows = useMemo(() => buildOutcomeMatrix14(stats), [stats]);

  return (
    <ConsoleShell title="统计看板">
      <div className={styles.pageWrap}>
        <section className={styles.card}>
          <div className={styles.cardHeader}>
            <div className={styles.tabRow}>
              {(
                [
                  ["overview", "总览"],
                  ["matrix", "14 种状态矩阵"],
                  ["duration", "通话时长"],
                  ["intent", "意向分布"],
                  ["eval", "测试对比"],
                ] as Array<[StatTab, string]>
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  className={`${styles.tabBtn} ${activeTab === key ? styles.tabBtnActive : ""}`}
                  onClick={() => setActiveTab(key)}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className={styles.tabRow}>
              <select
                className={styles.select}
                value={granularity}
                onChange={(e) => setGranularity(e.target.value as "day" | "month" | "year")}
              >
                <option value="day">按日统计</option>
                <option value="month">按月统计</option>
                <option value="year">按年统计</option>
              </select>
              <label style={{ fontSize: 13, display: "flex", alignItems: "center", gap: 6 }}>
                <input
                  type="checkbox"
                  checked={includeTest}
                  onChange={(e) => setIncludeTest(e.target.checked)}
                />
                包含测试任务
              </label>
            </div>
          </div>
        </section>

        {error && <div className={styles.bannerErr}>{error}</div>}

        <section className={styles.kpiGrid}>
          <div className={styles.kpiCard}>
            <div className={styles.kpiLabel}>总呼叫量</div>
            <div className={styles.kpiValue}>{stats?.total_calls ?? 0}</div>
          </div>
          <div className={styles.kpiCard}>
            <div className={styles.kpiLabel}>接通数</div>
            <div className={styles.kpiValue}>{stats?.connected_count ?? 0}</div>
          </div>
          <div className={styles.kpiCard}>
            <div className={styles.kpiLabel}>接通率</div>
            <div className={styles.kpiValue}>{stats ? `${stats.connect_rate.toFixed(1)}%` : "0.0%"}</div>
          </div>
          <div className={styles.kpiCard}>
            <div className={styles.kpiLabel}>平均通话时长</div>
            <div className={styles.kpiValue}>{stats ? `${stats.avg_duration_s.toFixed(1)}s` : "0.0s"}</div>
          </div>
        </section>

        {(activeTab === "overview" || activeTab === "matrix" || activeTab === "duration" || activeTab === "intent" || activeTab === "eval") && (
          <section className={styles.card}>
            <div className={styles.cardHeader}>
              <h2 className={styles.cardTitle}>14 种呼叫状态矩阵（空库归零无 NaN）</h2>
              <span className={`${styles.badge} ${styles.badgeMuted}`}>
                统计范围：{granularity} · {includeTest ? "含测试任务" : "仅正式任务"}
              </span>
            </div>
            <div className={styles.outcomeGrid}>
              {outcomeRows.map((row) => (
                <div key={row.key} className={styles.outcomeCard}>
                  <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                    <span style={{ fontSize: 13, fontWeight: 600 }}>{row.label}</span>
                    <span
                      className={`${styles.badge} ${
                        row.tone === "success"
                          ? styles.badgeSuccess
                          : row.tone === "warning"
                            ? styles.badgeWarning
                            : row.tone === "danger"
                              ? styles.badgeDanger
                              : styles.badgeMuted
                      }`}
                    >
                      {row.rateLabel}
                    </span>
                  </div>
                  <div style={{ fontSize: 22, fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>
                    {row.count}
                  </div>
                </div>
              ))}
            </div>
          </section>
        )}
      </div>
    </ConsoleShell>
  );
}
