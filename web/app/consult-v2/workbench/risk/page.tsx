"use client";

import { useCallback, useEffect, useState } from "react";

import { ConsoleShell } from "@/app/consult-v2/console-shell";
import type { RiskRuleOut } from "@/lib/inquiry-v2/driver-client";

import styles from "../workbench.module.css";

export default function WorkbenchRiskPage() {
  const [rules, setRules] = useState<RiskRuleOut[]>([]);
  const [ruleName, setRuleName] = useState("7天内单号最多呼叫2次");
  const [windowDays, setWindowDays] = useState(7);
  const [maxCalls, setMaxCalls] = useState(2);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadRules = useCallback(async () => {
    setError(null);
    try {
      const resp = await fetch("/api/inquiry-v2/workbench", { cache: "no-store" });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "加载风控规则失败");
      }
      setRules(json.risk_rules ?? []);
    } catch (err) {
      setError(String(err));
    }
  }, []);

  useEffect(() => {
    void loadRules();
  }, [loadRules]);

  const handleSaveRule = async () => {
    setError(null);
    setNotice(null);
    try {
      const resp = await fetch("/api/inquiry-v2/workbench", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "risk_save",
          rule: {
            rule_id: `risk_${windowDays}d_${maxCalls}`,
            name: ruleName.trim(),
            enabled: true,
            window_days: windowDays,
            max_calls_per_number: maxCalls,
          },
        }),
      });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "保存风控规则失败");
      }
      setNotice(`已保存风控策略「${json.rule?.name}」`);
      await loadRules();
    } catch (err) {
      setError(String(err));
    }
  };

  return (
    <ConsoleShell title="风控策略">
      <div className={styles.pageWrap}>
        {notice && <div className={styles.bannerOk}>{notice}</div>}
        {error && <div className={styles.bannerErr}>{error}</div>}

        <section className={styles.card}>
          <div className={styles.cardHeader}>
            <h2 className={styles.cardTitle}>新增 / 更新频次风控规则</h2>
          </div>
          <div className={styles.formGrid}>
            <label className={styles.fieldLabel}>
              规则名称
              <input
                className={styles.input}
                value={ruleName}
                onChange={(e) => setRuleName(e.target.value)}
              />
            </label>
            <label className={styles.fieldLabel}>
              统计窗口（天）
              <input
                type="number"
                min={1}
                className={styles.input}
                value={windowDays}
                onChange={(e) => setWindowDays(Number(e.target.value))}
              />
            </label>
            <label className={styles.fieldLabel}>
              单号最大呼叫次数
              <input
                type="number"
                min={1}
                className={styles.input}
                value={maxCalls}
                onChange={(e) => setMaxCalls(Number(e.target.value))}
              />
            </label>
          </div>
          <button type="button" className={styles.btnPrimary} onClick={() => void handleSaveRule()}>
            保存风控规则
          </button>
        </section>

        <section className={styles.card}>
          <div className={styles.cardHeader}>
            <h2 className={styles.cardTitle}>已生效风控规则 ({rules.length})</h2>
          </div>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>规则名称</th>
                <th>窗口天数</th>
                <th>上限次数</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              {rules.map((r) => (
                <tr key={r.rule_id}>
                  <td>{r.name}</td>
                  <td>{r.window_days} 天</td>
                  <td>{r.max_calls_per_number} 次</td>
                  <td>
                    <span className={`${styles.badge} ${r.enabled ? styles.badgeSuccess : styles.badgeMuted}`}>
                      {r.enabled ? "已启用" : "已停用"}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </ConsoleShell>
  );
}
