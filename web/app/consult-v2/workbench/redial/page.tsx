"use client";

import { useCallback, useEffect, useState } from "react";

import { ConsoleShell } from "@/app/consult-v2/console-shell";

import styles from "../workbench.module.css";

interface RedialJob {
  job_id: string;
  phone: string;
  status: string;
  scheduled_at?: string;
  reason?: string;
}

export default function WorkbenchRedialPage() {
  const [jobs, setJobs] = useState<RedialJob[]>([]);
  const [error, setError] = useState<string | null>(null);

  const loadJobs = useCallback(async () => {
    setError(null);
    try {
      const resp = await fetch("/api/inquiry-v2/crm", { cache: "no-store" });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "加载重呼队列失败");
      }
      setJobs(json.redial_jobs ?? []);
    } catch (err) {
      setError(String(err));
    }
  }, []);

  useEffect(() => {
    void loadJobs();
  }, [loadJobs]);

  return (
    <ConsoleShell title="定时重呼">
      <div className={styles.pageWrap}>
        {error && <div className={styles.bannerErr}>{error}</div>}
        <section className={styles.card}>
          <div className={styles.cardHeader}>
            <h2 className={styles.cardTitle}>D 级与无应答定时重呼队列 ({jobs.length})</h2>
            <button type="button" className={styles.btnSecondary} onClick={() => void loadJobs()}>
              刷新队列
            </button>
          </div>
          {jobs.length === 0 ? (
            <div style={{ color: "var(--pv-ink-muted)", fontSize: 13 }}>当前暂无待重呼任务。</div>
          ) : (
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>任务 ID</th>
                  <th>号码</th>
                  <th>状态</th>
                  <th>计划时间</th>
                  <th>原因</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((j) => (
                  <tr key={j.job_id}>
                    <td>{j.job_id}</td>
                    <td>{j.phone}</td>
                    <td>{j.status}</td>
                    <td>{j.scheduled_at || "--"}</td>
                    <td>{j.reason || "--"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>
    </ConsoleShell>
  );
}
