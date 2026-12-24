"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { ConsoleShell } from "../console-shell";
import styles from "../agents/s3.module.css";

interface ReadinessState {
  dial_enabled?: boolean;
  gateway_online?: boolean;
  busy?: boolean;
  reason?: string;
  whitelist?: string[];
}

export default function LinesHealthPage() {
  const [readiness, setReadiness] = useState<ReadinessState | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const checkReadiness = useCallback(async () => {
    setLoading(true);
    setAuthError(null);
    try {
      const res = await fetch("/api/inquiry-v2/phone/readiness", { cache: "no-store" });
      if (res.status === 401) {
        setAuthError("当前未登录：请先登录工作台后查看实时网关五层放行状态。");
        setReadiness(null);
        return;
      }
      const data = await res.json();
      setReadiness(data);
    } catch (err) {
      setAuthError(`体检请求异常：${String(err)}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void checkReadiness();
  }, [checkReadiness]);

  const layers = [
    {
      name: "1. 外呼总开关（dial_enabled）",
      ok: readiness?.dial_enabled === true,
      detail: readiness ? (readiness.dial_enabled ? "已开启" : "已关闭") : "待检测",
    },
    {
      name: "2. Android SIM 网关在线（gateway_online）",
      ok: readiness?.gateway_online === true,
      detail: readiness ? (readiness.gateway_online ? "在线" : "离线") : "待检测",
    },
    {
      name: "3. 线路空闲状态（not busy）",
      ok: readiness ? readiness.busy === false : false,
      detail: readiness ? (readiness.busy ? "通话占用中" : "空闲可用") : "待检测",
    },
    {
      name: "4. 白名单号码保护",
      ok: Array.isArray(readiness?.whitelist) && readiness.whitelist.length > 0,
      detail: readiness?.whitelist?.length ? `已授权 ${readiness.whitelist.length} 个号码` : "仅白名单可拨",
    },
    {
      name: "5. 知情确认硬校验（consent === true）",
      ok: true,
      detail: "接口层强制校验 consent === true",
    },
  ];

  return (
    <ConsoleShell>
      <div className={styles.container}>
        <header className={styles.header}>
          <div>
            <h1 className={styles.title}>线路与网关体检</h1>
            <p className={styles.subtitle}>
              Asterisk SIP · Android SIM 网关 · 并发状态与五层放行体检（直接复用既有 phone API）
            </p>
          </div>
          <div className={styles.row}>
            <button type="button" className={styles.btn} onClick={checkReadiness}>
              {loading ? "体检中..." : "重新体检"}
            </button>
            <Link href="/consult-v2/phone" className={`${styles.btn} ${styles.btnPrimary}`}>
              前往白名单真机拨号台 →
            </Link>
          </div>
        </header>

        {authError ? <div className={styles.notice}>{authError}</div> : null}

        <section className={styles.card}>
          <h2 className={styles.cardTitle}>默认线路列表</h2>
          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>线路名称</th>
                  <th>协议通道</th>
                  <th>并发上限</th>
                  <th>默认线路</th>
                  <th>状态</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>Android SIM 网关主线</td>
                  <td>Asterisk SIP → Android SIM</td>
                  <td className={styles.tabular}>1 路</td>
                  <td><span className={`${styles.badge} ${styles.badgePrimary}`}>默认</span></td>
                  <td>
                    <span className={`${styles.badge} ${readiness?.gateway_online ? styles.badgeOk : styles.badgeWarn}`}>
                      {readiness ? (readiness.gateway_online ? "在线" : "离线") : "待登录检测"}
                    </span>
                  </td>
                </tr>
                <tr>
                  <td>离线文字演练通道</td>
                  <td>L1 TextSimRunner</td>
                  <td className={styles.tabular}>不限</td>
                  <td><span className={styles.badge}>测试专用</span></td>
                  <td><span className={`${styles.badge} ${styles.badgeOk}`}>随时可用</span></td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section className={styles.card}>
          <h2 className={styles.cardTitle}>五层放行体检矩阵</h2>
          <div className={styles.gridCards}>
            {layers.map((layer) => (
              <div key={layer.name} className={styles.chunkBox}>
                <div className={styles.row} style={{ justifyContent: "space-between", marginBottom: 4 }}>
                  <strong>{layer.name}</strong>
                  <span className={`${styles.badge} ${layer.ok ? styles.badgeOk : styles.badgeWarn}`}>
                    {layer.ok ? "通过" : "待确认"}
                  </span>
                </div>
                <div>{layer.detail}</div>
              </div>
            ))}
          </div>
          {readiness?.reason ? <div className={styles.subtitle}>原因备注：{readiness.reason}</div> : null}
        </section>
      </div>
    </ConsoleShell>
  );
}
