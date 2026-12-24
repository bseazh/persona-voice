"use client";

import { useCallback, useEffect, useState } from "react";

import { ConsoleShell } from "@/app/consult-v2/console-shell";

import styles from "../workbench.module.css";

interface OutreachLog {
  log_id: string;
  channel: string;
  target: string;
  status: string;
  created_at?: string;
}

export default function WorkbenchPushPage() {
  const [logs, setLogs] = useState<OutreachLog[]>([]);
  const [channel, setChannel] = useState<"wecom" | "sms" | "webhook">("wecom");
  const [target, setTarget] = useState("sales_quotes_group");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadLogs = useCallback(async () => {
    setError(null);
    try {
      const resp = await fetch("/api/inquiry-v2/crm", { cache: "no-store" });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "加载推送日志失败");
      }
      setLogs(json.outreach_logs ?? []);
    } catch (err) {
      setError(String(err));
    }
  }, []);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  const handleSendTest = async () => {
    setError(null);
    setNotice(null);
    try {
      const resp = await fetch("/api/inquiry-v2/crm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "outreach_test",
          channel,
          target,
          message: "CCGPT S2 Mock 推送测试消息",
        }),
      });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "发送 Mock 推送失败");
      }
      setNotice(`已完成 ${channel} Mock 推送测试（零外网请求）`);
      await loadLogs();
    } catch (err) {
      setError(String(err));
    }
  };

  return (
    <ConsoleShell title="推送与转接">
      <div className={styles.pageWrap}>
        {notice && <div className={styles.bannerOk}>{notice}</div>}
        {error && <div className={styles.bannerErr}>{error}</div>}

        <section className={styles.card}>
          <div className={styles.cardHeader}>
            <h2 className={styles.cardTitle}>企微 / 短信 / Webhook 推送测试（Mock 驱动）</h2>
          </div>
          <div className={styles.formGrid}>
            <label className={styles.fieldLabel}>
              推送通道
              <select
                className={styles.select}
                value={channel}
                onChange={(e) => setChannel(e.target.value as "wecom" | "sms" | "webhook")}
              >
                <option value="wecom">企业微信</option>
                <option value="sms">短信通知</option>
                <option value="webhook">Webhook 回调</option>
              </select>
            </label>
            <label className={styles.fieldLabel}>
              目标群 / 手机号 / 地址
              <input
                className={styles.input}
                value={target}
                onChange={(e) => setTarget(e.target.value)}
              />
            </label>
          </div>
          <button type="button" className={styles.btnPrimary} onClick={() => void handleSendTest()}>
            发送 Mock 推送测试
          </button>
        </section>

        <section className={styles.card}>
          <div className={styles.cardHeader}>
            <h2 className={styles.cardTitle}>触达与转接记录 ({logs.length})</h2>
          </div>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>日志 ID</th>
                <th>通道</th>
                <th>目标</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((l) => (
                <tr key={l.log_id}>
                  <td>{l.log_id}</td>
                  <td>{l.channel}</td>
                  <td>{l.target}</td>
                  <td>{l.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </ConsoleShell>
  );
}
