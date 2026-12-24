"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";

import { ConsoleShell } from "@/app/consult-v2/console-shell";

import styles from "../workbench.module.css";

interface CallSummaryRow {
  call_id: string;
  phone?: string;
  supplier_name?: string;
  status?: string;
  duration_seconds?: number;
  created_at?: string;
}

export default function WorkbenchRecordsPage() {
  const [calls, setCalls] = useState<CallSummaryRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadCalls = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch("/api/inquiry-v2/calls?limit=30", { cache: "no-store" });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "加载呼出记录失败");
      }
      setCalls(json.calls ?? []);
    } catch (err) {
      setError(String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCalls();
  }, [loadCalls]);

  return (
    <ConsoleShell
      title="呼出记录"
      topActions={
        <Link href="/consult-v2/calls" className={styles.btnSecondary}>
          打开完整质检与白盒回放抽屉 →
        </Link>
      }
    >
      <div className={styles.pageWrap}>
        {error && <div className={styles.bannerErr}>{error}</div>}
        <section className={styles.card}>
          <div className={styles.cardHeader}>
            <h2 className={styles.cardTitle}>最近呼出记录 ({calls.length})</h2>
            <button type="button" className={styles.btnSecondary} onClick={() => void loadCalls()}>
              刷新
            </button>
          </div>
          {loading ? (
            <div>加载中...</div>
          ) : calls.length === 0 ? (
            <div style={{ color: "var(--pv-ink-muted)", fontSize: 13 }}>
              暂无呼出记录（可通过对比测试或白名单测试号产生记录）。
            </div>
          ) : (
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>通话 ID</th>
                  <th>号码 / 供应商</th>
                  <th>状态</th>
                  <th>时长 (s)</th>
                  <th>详情</th>
                </tr>
              </thead>
              <tbody>
                {calls.map((c) => (
                  <tr key={c.call_id}>
                    <td>{c.call_id}</td>
                    <td>{c.supplier_name || c.phone || "--"}</td>
                    <td>{c.status || "--"}</td>
                    <td>{typeof c.duration_seconds === "number" ? c.duration_seconds.toFixed(1) : "--"}</td>
                    <td>
                      <Link href="/consult-v2/calls" className={styles.btnSecondary}>
                        质检抽屉
                      </Link>
                    </td>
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
