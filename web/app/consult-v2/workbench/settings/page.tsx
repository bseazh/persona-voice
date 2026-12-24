"use client";

import { useCallback, useEffect, useState } from "react";

import { ConsoleShell } from "@/app/consult-v2/console-shell";
import type { CallTimeRuleOut, QaTemplateOut } from "@/lib/inquiry-v2/driver-client";
import { normalizeCallTimeWindows } from "@/lib/inquiry-v2/workbench-helpers";

import styles from "../workbench.module.css";

export default function WorkbenchSettingsPage() {
  const [templates, setTemplates] = useState<QaTemplateOut[]>([]);
  const [callTime, setCallTime] = useState<CallTimeRuleOut | null>(null);
  const [tplName, setTplName] = useState("标准客户原话质检");
  const [tplDesc, setTplDesc] = useState("仅依据 <CUSTOMER> 原话判级，防止 AI 自嗨");
  const [windowsText, setWindowsText] = useState("09:00-12:00, 14:00-20:00");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setError(null);
    try {
      const resp = await fetch("/api/inquiry-v2/workbench", { cache: "no-store" });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "加载呼叫设置失败");
      }
      setTemplates(json.qa_templates ?? []);
      setCallTime(json.call_time ?? null);
      if (json.call_time?.windows?.length) {
        setWindowsText(json.call_time.windows.join(", "));
      }
    } catch (err) {
      setError(String(err));
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleSaveTemplate = async () => {
    setError(null);
    setNotice(null);
    try {
      const resp = await fetch("/api/inquiry-v2/workbench", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "qa_template_save",
          template: {
            template_id: `qa_${Date.now()}`,
            name: tplName.trim(),
            description: tplDesc.trim(),
            customer_only: true,
            criteria: [
              { grade: "A", rule: "明确有现货且给出含税报价/交期" },
              { grade: "B", rule: "可配合报价或约加微信发送资料" },
              { grade: "D", rule: "当前不方便，约时间重呼" },
              { grade: "E", rule: "明确拒绝或不合作" },
            ],
          },
        }),
      });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "保存质检模板失败");
      }
      setNotice(`已保存质检模板「${json.template?.name}」（仅看客户原话默认开启）`);
      await loadData();
    } catch (err) {
      setError(String(err));
    }
  };

  const handleSaveCallTime = async () => {
    setError(null);
    setNotice(null);
    try {
      const windows = normalizeCallTimeWindows(windowsText);
      const resp = await fetch("/api/inquiry-v2/workbench", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "call_time_save",
          rule: {
            rule_id: "default",
            name: "工作日呼叫时段",
            enabled: true,
            windows,
          },
        }),
      });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "保存呼叫时段失败");
      }
      setCallTime(json.call_time);
      setNotice(`已更新默认呼叫时段：${windows.join(" / ")}`);
    } catch (err) {
      setError(String(err));
    }
  };

  return (
    <ConsoleShell title="呼叫设置">
      <div className={styles.pageWrap}>
        {notice && <div className={styles.bannerOk}>{notice}</div>}
        {error && <div className={styles.bannerErr}>{error}</div>}

        <section className={styles.card}>
          <div className={styles.cardHeader}>
            <h2 className={styles.cardTitle}>呼叫时段规则</h2>
            <span className={`${styles.badge} ${styles.badgeMuted}`}>
              当前：{callTime?.windows?.join(" / ") || "未配置"}
            </span>
          </div>
          <div className={styles.formGrid}>
            <label className={styles.fieldLabel}>
              允许外呼时段（逗号分隔，例如 09:00-12:00, 14:00-20:00）
              <input
                className={styles.input}
                value={windowsText}
                onChange={(e) => setWindowsText(e.target.value)}
              />
            </label>
          </div>
          <button type="button" className={styles.btnPrimary} onClick={() => void handleSaveCallTime()}>
            保存呼叫时段
          </button>
        </section>

        <section className={styles.card}>
          <div className={styles.cardHeader}>
            <h2 className={styles.cardTitle}>大模型质检模板（默认仅看 &lt;CUSTOMER&gt; 原话）</h2>
          </div>
          <div className={styles.formGrid}>
            <label className={styles.fieldLabel}>
              模板名称
              <input
                className={styles.input}
                value={tplName}
                onChange={(e) => setTplName(e.target.value)}
              />
            </label>
            <label className={styles.fieldLabel}>
              说明
              <input
                className={styles.input}
                value={tplDesc}
                onChange={(e) => setTplDesc(e.target.value)}
              />
            </label>
          </div>
          <button type="button" className={styles.btnPrimary} onClick={() => void handleSaveTemplate()}>
            保存质检模板
          </button>

          <table className={styles.table} style={{ marginTop: 16 }}>
            <thead>
              <tr>
                <th>模板名称</th>
                <th>防自嗨开关</th>
                <th>规则条目</th>
              </tr>
            </thead>
            <tbody>
              {templates.map((t) => (
                <tr key={t.template_id}>
                  <td>{t.name}</td>
                  <td>
                    <span className={`${styles.badge} ${t.customer_only ? styles.badgeSuccess : styles.badgeWarning}`}>
                      {t.customer_only ? "仅看客户原话" : "全量"}
                    </span>
                  </td>
                  <td>{t.criteria.length} 条</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </ConsoleShell>
  );
}
