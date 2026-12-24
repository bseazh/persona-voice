"use client";

import { useCallback, useEffect, useState } from "react";

import {
  buildCrmFilterQuery,
  buildKbReviewPayload,
  parseLeadsCsv,
} from "@/lib/inquiry-v2/crm-helpers";
import type {
  CrmBlacklistRecord,
  CrmLeadRecord,
  KbCandidateRecord,
  OutreachLogRecord,
  RedialJobRecord,
} from "@/lib/inquiry-v2/driver-client";

import { ConsoleShell } from "../console-shell";
import styles from "./crm.module.css";

type CrmTab = "leads" | "redial" | "outreach" | "kb";

const TABS: Array<{ id: CrmTab; label: string }> = [
  { id: "leads", label: "公海线索" },
  { id: "redial", label: "定时重呼队列" },
  { id: "outreach", label: "触达日志" },
  { id: "kb", label: "知识库候选审核" },
];

export default function ConsultV2CrmPage() {
  const [tab, setTab] = useState<CrmTab>("leads");
  const [leads, setLeads] = useState<CrmLeadRecord[]>([]);
  const [blacklist, setBlacklist] = useState<CrmBlacklistRecord[]>([]);
  const [redialJobs, setRedialJobs] = useState<RedialJobRecord[]>([]);
  const [outreachLogs, setOutreachLogs] = useState<OutreachLogRecord[]>([]);
  const [kbCandidates, setKbCandidates] = useState<KbCandidateRecord[]>([]);

  const [gradeFilter, setGradeFilter] = useState("");
  const [searchFilter, setSearchFilter] = useState("");
  const [csvText, setCsvText] = useState("");
  const [blacklistPhone, setBlacklistPhone] = useState("");
  const [blacklistReason, setBlacklistReason] = useState("客户要求勿扰");
  const [message, setMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const qs = buildCrmFilterQuery({ grade: gradeFilter, search: searchFilter });
      const res = await fetch(`/api/inquiry-v2/crm${qs ? `?${qs}` : ""}`, { cache: "no-store" });
      const data = await res.json();
      if (data?.ok) {
        setLeads(data.leads ?? []);
        setBlacklist(data.blacklist ?? []);
        setRedialJobs(data.redial_jobs ?? []);
        setOutreachLogs(data.outreach_logs ?? []);
        setKbCandidates(data.kb_candidates ?? []);
      } else {
        setMessage(`加载失败：${data?.error ?? "unknown_error"}`);
      }
    } catch (err) {
      setMessage(`加载异常：${String(err)}`);
    } finally {
      setLoading(false);
    }
  }, [gradeFilter, searchFilter]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleImport = async () => {
    const rows = parseLeadsCsv(csvText);
    if (rows.length === 0) {
      setMessage("请先输入至少一行 CSV 线索（手机号,姓名,公司,备注）。");
      return;
    }
    const res = await fetch("/api/inquiry-v2/crm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "import", rows }),
    });
    const data = await res.json();
    if (data?.ok) {
      const r = data.result;
      setMessage(`导入完成：新增 ${r.inserted}、去重 ${r.deduped}、黑名单拦截 ${r.blocked}`);
      setCsvText("");
      await loadData();
    } else {
      setMessage(`导入失败：${data?.error ?? "unknown_error"}`);
    }
  };

  const handleToggleBlacklist = async (phone: string, blocked: boolean, reason = "") => {
    const res = await fetch("/api/inquiry-v2/crm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "blacklist_toggle", phone, blocked, reason }),
    });
    const data = await res.json();
    if (data?.ok) {
      setMessage(`${data.entry.phone} 已${blocked ? "加入" : "移出"}黑名单`);
      setBlacklistPhone("");
      await loadData();
    } else {
      setMessage(`黑名单操作失败：${data?.error ?? "unknown_error"}`);
    }
  };

  const handleOutreachTest = async () => {
    const res = await fetch("/api/inquiry-v2/crm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action: "outreach_test",
        event: "A_intent",
        payload: { source: "crm_ui_mock_test", note: "Mock 企微/短信/Webhook 联调" },
      }),
    });
    const data = await res.json();
    if (data?.ok) {
      setMessage(`已发送 ${data.records?.length ?? 0} 条 Mock 触达通知并写入日志`);
      await loadData();
    } else {
      setMessage(`触达测试失败：${data?.error ?? "unknown_error"}`);
    }
  };

  const handleKbReview = async (candidateId: string, action: "approve" | "reject") => {
    const res = await fetch("/api/inquiry-v2/crm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildKbReviewPayload(candidateId, action)),
    });
    const data = await res.json();
    if (data?.ok) {
      setMessage(`候选条目已${action === "approve" ? "通过并发布" : "驳回"}`);
      await loadData();
    } else {
      setMessage(`审核失败：${data?.error ?? "unknown_error"}`);
    }
  };

  return (
    <ConsoleShell
      title="CRM 公海与触达闭环"
      topActions={
        <button type="button" className={styles.btn} onClick={loadData}>
          {loading ? "刷新中..." : "刷新数据"}
        </button>
      }
    >
      <div className={styles.container}>
        <div className={styles.tabBar} role="tablist" aria-label="CRM 模块">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              className={`${styles.tabBtn} ${tab === t.id ? styles.tabBtnActive : ""}`}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </div>

        {message ? <div className={styles.statusMsg}>{message}</div> : null}

        {tab === "leads" && (
          <>
            <section className={styles.card}>
              <div className={styles.cardHeader}>
                <h2 className={styles.cardTitle}>批量导入线索（自动去重 + 黑名单拦截）</h2>
                <button type="button" className={`${styles.btn} ${styles.btnPrimary}`} onClick={handleImport}>
                  导入 CSV
                </button>
              </div>
              <textarea
                className={styles.textarea}
                placeholder="每行一条：手机号,姓名,公司,备注（支持 +86、空格、短横线自动规范化）"
                value={csvText}
                onChange={(e) => setCsvText(e.target.value)}
              />
              <div className={styles.toolbar}>
                <input
                  className={styles.input}
                  placeholder="加入黑名单手机号"
                  value={blacklistPhone}
                  onChange={(e) => setBlacklistPhone(e.target.value)}
                />
                <input
                  className={styles.input}
                  placeholder="拦截原因"
                  value={blacklistReason}
                  onChange={(e) => setBlacklistReason(e.target.value)}
                />
                <button
                  type="button"
                  className={`${styles.btn} ${styles.btnDanger}`}
                  onClick={() => blacklistPhone.trim() && handleToggleBlacklist(blacklistPhone.trim(), true, blacklistReason)}
                >
                  加入黑名单（{blacklist.length}）
                </button>
              </div>
            </section>

            <section className={styles.card}>
              <div className={styles.cardHeader}>
                <h2 className={styles.cardTitle}>公海线索列表（{leads.length}）</h2>
                <div className={styles.toolbar}>
                  <select
                    className={styles.select}
                    value={gradeFilter}
                    onChange={(e) => setGradeFilter(e.target.value)}
                  >
                    <option value="">全部意向等级</option>
                    {["A", "B", "C", "D", "E", "F"].map((g) => (
                      <option key={g} value={g}>
                        {g} 级
                      </option>
                    ))}
                  </select>
                  <input
                    className={styles.input}
                    placeholder="搜索手机号 / 姓名 / 公司"
                    value={searchFilter}
                    onChange={(e) => setSearchFilter(e.target.value)}
                  />
                </div>
              </div>
              {leads.length === 0 ? (
                <div className={styles.empty}>暂无公海线索，可通过上方 CSV 导入。</div>
              ) : (
                <div className={styles.tableWrap}>
                  <table className={styles.table}>
                    <thead>
                      <tr>
                        <th>手机号</th>
                        <th>姓名 / 公司</th>
                        <th>意向</th>
                        <th>标签</th>
                        <th>备注 / 原因</th>
                        <th>操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {leads.map((lead) => (
                        <tr key={lead.phone}>
                          <td className={styles.tabular}>{lead.phone}</td>
                          <td>
                            <div>{lead.name || "-"}</div>
                            <div style={{ fontSize: 12, color: "#7f838f" }}>{lead.company || "-"}</div>
                          </td>
                          <td>
                            <span className={`${styles.badge} ${lead.grade === "A" ? styles.badgeOk : lead.grade === "D" ? styles.badgeWarn : lead.grade === "E" ? styles.badgeDanger : styles.badgePrimary}`}>
                              {lead.grade || "未评"}
                            </span>
                          </td>
                          <td>{lead.tags.length ? lead.tags.join(" / ") : "-"}</td>
                          <td>
                            {lead.notes ? <div>{lead.notes}</div> : null}
                            {lead.reason_summary ? (
                              <div style={{ fontSize: 12, color: "#7f838f" }}>{lead.reason_summary}</div>
                            ) : null}
                          </td>
                          <td>
                            <button
                              type="button"
                              className={`${styles.btn} ${lead.blacklisted ? styles.btnSuccess : styles.btnDanger}`}
                              onClick={() => handleToggleBlacklist(lead.phone, !lead.blacklisted, "manual_toggle")}
                            >
                              {lead.blacklisted ? "解除拉黑" : "拉黑"}
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </>
        )}

        {tab === "redial" && (
          <section className={styles.card}>
            <div className={styles.cardHeader}>
              <h2 className={styles.cardTitle}>D 级定时重呼队列（默认 dry_run=True 安全闸门）</h2>
              <span className={`${styles.badge} ${styles.badgeWarn}`}>静默时段 21:00–09:00 自动顺延</span>
            </div>
            {redialJobs.length === 0 ? (
              <div className={styles.empty}>暂无待重呼任务。</div>
            ) : (
              <div className={styles.tableWrap}>
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th>手机号</th>
                      <th>等级</th>
                      <th>第几次</th>
                      <th>计划时间</th>
                      <th>模式</th>
                      <th>状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    {redialJobs.map((job) => (
                      <tr key={job.job_id}>
                        <td className={styles.tabular}>{job.phone}</td>
                        <td>{job.grade}</td>
                        <td className={styles.tabular}>{job.attempt}</td>
                        <td className={styles.tabular}>{job.scheduled_at}</td>
                        <td>
                          <span className={`${styles.badge} ${styles.badgePrimary}`}>
                            {job.dry_run ? "dry_run" : "live"}
                          </span>
                        </td>
                        <td>
                          <span className={`${styles.badge} ${job.status === "blocked" ? styles.badgeDanger : styles.badgeOk}`}>
                            {job.status}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}

        {tab === "outreach" && (
          <section className={styles.card}>
            <div className={styles.cardHeader}>
              <h2 className={styles.cardTitle}>触达日志（企微 / 短信 / Webhook）</h2>
              <button type="button" className={`${styles.btn} ${styles.btnPrimary}`} onClick={handleOutreachTest}>
                发送 Mock 触达测试
              </button>
            </div>
            {outreachLogs.length === 0 ? (
              <div className={styles.empty}>暂无触达日志，可点击右上角发送 Mock 测试。</div>
            ) : (
              <div className={styles.tableWrap}>
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th>渠道</th>
                      <th>事件</th>
                      <th>状态</th>
                      <th>详情</th>
                      <th>时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {outreachLogs.map((log) => (
                      <tr key={log.log_id}>
                        <td>{log.channel}</td>
                        <td>{log.event}</td>
                        <td>
                          <span className={`${styles.badge} ${log.status === "ok" ? styles.badgeOk : styles.badgeDanger}`}>
                            {log.status}
                          </span>
                        </td>
                        <td>{log.detail || "-"}</td>
                        <td className={styles.tabular}>{log.created_at}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}

        {tab === "kb" && (
          <section className={styles.card}>
            <div className={styles.cardHeader}>
              <h2 className={styles.cardTitle}>知识库候选审核（未审核不会发布）</h2>
            </div>
            {kbCandidates.length === 0 ? (
              <div className={styles.empty}>暂无待审核的知识库候选问题。</div>
            ) : (
              <div className={styles.tableWrap}>
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th>候选问题</th>
                      <th>建议回答</th>
                      <th>状态</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {kbCandidates.map((cand) => (
                      <tr key={cand.candidate_id}>
                        <td>{cand.question}</td>
                        <td>{cand.answer_draft || "-"}</td>
                        <td>
                          <span
                            className={`${styles.badge} ${
                              cand.status === "approved"
                                ? styles.badgeOk
                                : cand.status === "rejected"
                                  ? styles.badgeDanger
                                  : styles.badgeWarn
                            }`}
                          >
                            {cand.status}
                          </span>
                        </td>
                        <td>
                          <div className={styles.toolbar}>
                            <button
                              type="button"
                              className={`${styles.btn} ${styles.btnSuccess}`}
                              onClick={() => handleKbReview(cand.candidate_id, "approve")}
                            >
                              通过发布
                            </button>
                            <button
                              type="button"
                              className={`${styles.btn} ${styles.btnDanger}`}
                              onClick={() => handleKbReview(cand.candidate_id, "reject")}
                            >
                              驳回
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}
      </div>
    </ConsoleShell>
  );
}
