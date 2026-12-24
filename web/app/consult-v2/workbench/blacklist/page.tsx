"use client";

import { useCallback, useEffect, useState } from "react";

import { ConsoleShell } from "@/app/consult-v2/console-shell";

import styles from "../workbench.module.css";

interface BlacklistItem {
  phone: string;
  reason?: string;
  created_at?: string;
}

export default function WorkbenchBlacklistPage() {
  const [items, setItems] = useState<BlacklistItem[]>([]);
  const [phone, setPhone] = useState("");
  const [reason, setReason] = useState("用户明确拒绝来电");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadBlacklist = useCallback(async () => {
    setError(null);
    try {
      const resp = await fetch("/api/inquiry-v2/crm", { cache: "no-store" });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "加载黑名单失败");
      }
      setItems(json.blacklist ?? []);
    } catch (err) {
      setError(String(err));
    }
  }, []);

  useEffect(() => {
    void loadBlacklist();
  }, [loadBlacklist]);

  const handleToggle = async (targetPhone: string, active: boolean) => {
    setError(null);
    setNotice(null);
    try {
      const resp = await fetch("/api/inquiry-v2/crm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "blacklist_toggle",
          phone: targetPhone.trim(),
          blocked: active,
          reason,
        }),
      });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "黑名单更新失败");
      }
      setPhone("");
      setNotice(active ? `已将 ${targetPhone} 加入黑名单` : `已将 ${targetPhone} 移出黑名单`);
      await loadBlacklist();
    } catch (err) {
      setError(String(err));
    }
  };

  return (
    <ConsoleShell title="黑名单管理">
      <div className={styles.pageWrap}>
        {notice && <div className={styles.bannerOk}>{notice}</div>}
        {error && <div className={styles.bannerErr}>{error}</div>}

        <section className={styles.card}>
          <div className={styles.cardHeader}>
            <h2 className={styles.cardTitle}>添加黑名单拦截号码</h2>
          </div>
          <div className={styles.formGrid}>
            <label className={styles.fieldLabel}>
              手机 / 座机号码
              <input
                className={styles.input}
                placeholder="例如：13800138000"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
              />
            </label>
            <label className={styles.fieldLabel}>
              拦截原因
              <input
                className={styles.input}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
          </div>
          <button
            type="button"
            className={styles.btnPrimary}
            disabled={!phone.trim()}
            onClick={() => void handleToggle(phone, true)}
          >
            加入黑名单
          </button>
        </section>

        <section className={styles.card}>
          <div className={styles.cardHeader}>
            <h2 className={styles.cardTitle}>黑名单列表 ({items.length})</h2>
          </div>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>号码</th>
                <th>原因</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.phone}>
                  <td>{item.phone}</td>
                  <td>{item.reason || "--"}</td>
                  <td>
                    <button
                      type="button"
                      className={styles.btnSecondary}
                      onClick={() => void handleToggle(item.phone, false)}
                    >
                      移出
                    </button>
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
