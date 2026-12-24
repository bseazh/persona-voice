"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import type { CrmFollowLog, CrmLeadRecord } from "@/lib/inquiry-v2/driver-client";
import { buildStageActions, groupLeadsByTree, stageLabel } from "@/lib/inquiry-v2/s4-helpers";

import { ConsoleShell } from "../../console-shell";
import styles from "../s4.module.css";

type View = "mine" | "signed";

async function postCrm(body: Record<string, unknown>) {
  const res = await fetch("/api/inquiry-v2/crm", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return res.json();
}

export default function CrmLeadsPage() {
  const [view, setView] = useState<View>("mine");
  const [leads, setLeads] = useState<CrmLeadRecord[]>([]);
  const [groupId, setGroupId] = useState<string | null>(null);
  const [active, setActive] = useState<CrmLeadRecord | null>(null);
  const [logs, setLogs] = useState<CrmFollowLog[]>([]);
  const [owner, setOwner] = useState("我");
  const [note, setNote] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const data = await postCrm({ action: "filter_run", spec: { include: {}, exclude: {} } });
    if (data?.ok) setLeads(data.leads ?? []);
    else setError(data?.detail || data?.error || "加载失败");
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const visible = useMemo(() => {
    const base = leads.filter((l) =>
      view === "signed" ? l.stage === "signed" : ["following", "quoted"].includes(l.stage),
    );
    return groupId === null ? base : base.filter((l) => (l.group_id ?? "") === groupId);
  }, [leads, view, groupId]);

  const tree = groupLeadsByTree(
    leads.filter((l) => (view === "signed" ? l.stage === "signed" : ["following", "quoted"].includes(l.stage))),
  );

  const openDrawer = async (lead: CrmLeadRecord) => {
    setActive(lead);
    const res = await fetch(`/api/inquiry-v2/crm?view=follow_logs&phone=${encodeURIComponent(lead.phone)}`, {
      cache: "no-store",
    });
    const data = await res.json();
    setLogs(data?.logs ?? []);
  };

  const handleStage = async (to: string) => {
    if (!active) return;
    setError(null);
    const data = await postCrm({ action: "stage_update", phone: active.phone, to_stage: to, owner, note });
    if (data?.ok) {
      setNote("");
      setNotice(`${active.phone} → ${stageLabel(data.lead.stage)}`);
      setActive(data.lead);
      await load();
      await openDrawer(data.lead);
    } else {
      setError(data?.detail || data?.error || "阶段推进失败");
    }
  };

  return (
    <ConsoleShell>
      <div className={styles.container}>
        <header className={styles.header}>
          <div>
            <h1 className={styles.title}>客户管理</h1>
            <p className={styles.subtitle}>我的线索 / 签约客户 · 分组树 · 阶段推进 · 跟进记录</p>
          </div>
        </header>

        <div className={styles.tabBar} role="tablist">
          <button type="button" role="tab" aria-selected={view === "mine"} className={`${styles.tabBtn} ${view === "mine" ? styles.tabBtnActive : ""}`} onClick={() => setView("mine")}>
            我的线索
          </button>
          <button type="button" role="tab" aria-selected={view === "signed"} className={`${styles.tabBtn} ${view === "signed" ? styles.tabBtnActive : ""}`} onClick={() => setView("signed")}>
            签约客户
          </button>
        </div>

        {notice ? <div className={styles.notice}>{notice}</div> : null}
        {error ? <div className={styles.error}>{error}</div> : null}

        <div className={styles.splitGrid}>
          <aside className={styles.card}>
            <h2 className={styles.cardTitle}>客户分组</h2>
            <button type="button" className={`${styles.groupItem} ${groupId === null ? styles.groupItemActive : ""}`} onClick={() => setGroupId(null)}>
              <span>全部</span>
            </button>
            {tree.map((n) => (
              <button key={n.group_id || "none"} type="button" className={`${styles.groupItem} ${groupId === n.group_id ? styles.groupItemActive : ""}`} onClick={() => setGroupId(n.group_id)}>
                <span>{n.label}</span>
                <span className={styles.tabCount}>{n.count}</span>
              </button>
            ))}
          </aside>

          <section className={styles.card}>
            <h2 className={styles.cardTitle}>线索列表（{visible.length}）</h2>
            {visible.length === 0 ? (
              <div className={styles.empty}>暂无线索，请先到「数据公海」领取并跟进。</div>
            ) : (
              <div className={styles.tableWrap}>
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th>手机号</th>
                      <th>姓名/公司</th>
                      <th>阶段</th>
                      <th>负责人</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visible.map((l) => (
                      <tr key={l.phone}>
                        <td className={styles.tabular}>{l.phone}</td>
                        <td>{l.name || "-"} / {l.company || "-"}</td>
                        <td><span className={`${styles.badge} ${styles.badgePrimary}`}>{stageLabel(l.stage)}</span></td>
                        <td>{l.owner || "-"}</td>
                        <td>
                          <button type="button" className={styles.btn} onClick={() => openDrawer(l)}>
                            阶段 / 记录
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>

        {active ? (
          <aside className={styles.drawer} aria-label="线索详情抽屉">
            <div className={styles.header}>
              <h2 className={styles.cardTitle}>{active.name || active.phone} · {stageLabel(active.stage)}</h2>
              <button type="button" className={styles.btn} onClick={() => setActive(null)}>
                关闭
              </button>
            </div>
            <input className={styles.input} placeholder="负责人" value={owner} onChange={(e) => setOwner(e.target.value)} />
            <textarea className={styles.textarea} placeholder="跟进备注" value={note} onChange={(e) => setNote(e.target.value)} />
            <div className={styles.row}>
              {buildStageActions(active.stage).map((a) => (
                <button key={a.to} type="button" className={`${styles.btn} ${styles.btnPrimary}`} onClick={() => handleStage(a.to)}>
                  {a.label}
                </button>
              ))}
            </div>
            <h3 className={styles.cardTitle}>跟进记录时间线</h3>
            {logs.length === 0 ? (
              <div className={styles.empty}>暂无跟进记录</div>
            ) : (
              logs.map((lg) => (
                <div key={lg.id} className={styles.timelineItem}>
                  <strong>{stageLabel(lg.from_stage)} → {lg.to_stage === "return_to_pool" ? "退回公海" : stageLabel(lg.to_stage)}</strong>
                  <div>{lg.owner || "-"} · {lg.created_at}</div>
                  {lg.note ? <div>{lg.note}</div> : null}
                </div>
              ))
            )}
          </aside>
        ) : null}
      </div>
    </ConsoleShell>
  );
}
