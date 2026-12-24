"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";

import { ConsoleShell } from "@/app/consult-v2/console-shell";
import type {
  AgentRecordOut,
  CampaignGroupOut,
  CampaignRecordOut,
} from "@/lib/inquiry-v2/driver-client";
import { validateCampaignDraft } from "@/lib/inquiry-v2/workbench-helpers";

import styles from "../workbench.module.css";

export default function OutboundWorkbenchPage() {
  const [campaigns, setCampaigns] = useState<CampaignRecordOut[]>([]);
  const [groups, setGroups] = useState<CampaignGroupOut[]>([]);
  const [agents, setAgents] = useState<AgentRecordOut[]>([]);
  const [activeGroup, setActiveGroup] = useState<string>("all");
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [agentId, setAgentId] = useState("");
  const [isTest, setIsTest] = useState(true);
  const [leadsText, setLeadsText] = useState("19221659824 优易测试");

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [wbRes, agRes] = await Promise.all([
        fetch("/api/inquiry-v2/workbench", { cache: "no-store" }),
        fetch("/api/inquiry-v2/agents", { cache: "no-store" }),
      ]);
      const wbJson = await wbRes.json();
      const agJson = await agRes.json();
      if (!wbRes.ok || !wbJson.ok) {
        throw new Error(wbJson.detail || wbJson.error || "加载外呼任务失败");
      }
      setCampaigns(wbJson.campaigns ?? []);
      setGroups(wbJson.groups ?? []);
      if (agRes.ok && agJson.ok && Array.isArray(agJson.agents)) {
        setAgents(agJson.agents);
        if (!agentId && agJson.agents.length > 0) {
          setAgentId(agJson.agents[0].agent_id);
        }
      }
    } catch (err) {
      setError(String(err));
    } finally {
      setLoading(false);
    }
  }, [agentId]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleCreateCampaign = async () => {
    setError(null);
    setNotice(null);
    const chosen = agents.find((a) => a.agent_id === agentId);
    const check = validateCampaignDraft({
      name,
      agent_id: agentId,
      agentStatus: chosen?.status,
      startImmediately: false,
    });
    if (!check.ok) {
      setError(`创建校验未通过：${check.error}`);
      return;
    }

    const leads = leadsText
      .split(/\n+/)
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => {
        const [phone, ...rest] = line.split(/\s+/);
        return { phone, name: rest.join(" ") || "线索" };
      });

    try {
      const resp = await fetch("/api/inquiry-v2/workbench", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "campaign_save",
          campaign: {
            name: name.trim(),
            agent_id: agentId,
            group_id: activeGroup === "all" ? "default" : activeGroup,
            is_test: isTest,
            dry_run: true,
            leads,
          },
        }),
      });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "保存外呼任务失败");
      }
      setName("");
      setNotice(`已创建外呼任务「${json.campaign?.name}」（默认 dry_run=true 安全草稿）`);
      await loadData();
    } catch (err) {
      setError(String(err));
    }
  };

  const handleChangeStatus = async (
    camp: CampaignRecordOut,
    status: "running" | "paused" | "completed",
  ) => {
    setError(null);
    setNotice(null);
    try {
      const resp = await fetch("/api/inquiry-v2/workbench", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "campaign_status",
          campaign_id: camp.campaign_id,
          status,
        }),
      });
      const json = await resp.json();
      if (!resp.ok || !json.started) {
        throw new Error(json.detail || json.error || "状态切换失败");
      }
      setNotice(`外呼任务「${camp.name}」状态已更新为 ${status}`);
      await loadData();
    } catch (err) {
      setError(String(err));
    }
  };

  const visibleCampaigns =
    activeGroup === "all"
      ? campaigns
      : campaigns.filter((c) => c.group_id === activeGroup);

  return (
    <ConsoleShell
      title="外呼任务管理"
      topActions={
        <Link href="/consult-v2/workbench/stat" className={styles.btnSecondary}>
          查看统计看板 →
        </Link>
      }
    >
      <div className={styles.pageWrap}>
        {notice && <div className={styles.bannerOk}>{notice}</div>}
        {error && <div className={styles.bannerErr}>{error}</div>}

        <section className={styles.card}>
          <div className={styles.cardHeader}>
            <h2 className={styles.cardTitle}>创建外呼任务（绑定已发布智能体）</h2>
            <span className={`${styles.badge} ${styles.badgeMuted}`}>默认 dry_run=true · 绝不自动真机拨号</span>
          </div>
          <div className={styles.formGrid}>
            <label className={styles.fieldLabel}>
              任务名称
              <input
                className={styles.input}
                placeholder="例如：华东工作站首轮询价"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <label className={styles.fieldLabel}>
              绑定智能体
              <select
                className={styles.select}
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
              >
                <option value="">请选择智能体...</option>
                {agents.map((a) => (
                  <option key={a.agent_id} value={a.agent_id}>
                    {a.name}（{a.status === "published" ? "已发布" : "草稿"}）
                  </option>
                ))}
              </select>
            </label>
            <label className={styles.fieldLabel}>
              白名单 / 公海线索（每行一条：手机号 名称）
              <input
                className={styles.input}
                value={leadsText}
                onChange={(e) => setLeadsText(e.target.value)}
              />
            </label>
            <label className={styles.fieldLabel}>
              任务属性
              <select
                className={styles.select}
                value={isTest ? "test" : "prod"}
                onChange={(e) => setIsTest(e.target.value === "test")}
              >
                <option value="test">内部测试任务</option>
                <option value="prod">正式业务任务</option>
              </select>
            </label>
          </div>
          <button type="button" className={styles.btnPrimary} onClick={() => void handleCreateCampaign()}>
            创建外呼任务
          </button>
        </section>

        <section className={styles.splitLayout}>
          <aside className={styles.card}>
            <div className={styles.cardHeader}>
              <h2 className={styles.cardTitle}>任务分组</h2>
            </div>
            <div className={styles.groupList}>
              <button
                type="button"
                className={`${styles.groupItem} ${activeGroup === "all" ? styles.groupItemActive : ""}`}
                onClick={() => setActiveGroup("all")}
              >
                全部任务 ({campaigns.length})
              </button>
              <button
                type="button"
                className={`${styles.groupItem} ${activeGroup === "default" ? styles.groupItemActive : ""}`}
                onClick={() => setActiveGroup("default")}
              >
                默认分组
              </button>
              {groups.map((g) => (
                <button
                  key={g.group_id}
                  type="button"
                  className={`${styles.groupItem} ${activeGroup === g.group_id ? styles.groupItemActive : ""}`}
                  onClick={() => setActiveGroup(g.group_id)}
                >
                  {g.name}
                </button>
              ))}
            </div>
          </aside>

          <div className={styles.card}>
            <div className={styles.cardHeader}>
              <h2 className={styles.cardTitle}>任务列表 ({visibleCampaigns.length})</h2>
              <button type="button" className={styles.btnSecondary} onClick={() => void loadData()}>
                刷新
              </button>
            </div>
            {loading ? (
              <div>加载中...</div>
            ) : visibleCampaigns.length === 0 ? (
              <div style={{ color: "var(--pv-ink-muted)", fontSize: 13 }}>暂无外呼任务，请先创建。</div>
            ) : (
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th>任务名称</th>
                    <th>绑定 Agent</th>
                    <th>线索数</th>
                    <th>状态</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleCampaigns.map((c) => (
                    <tr key={c.campaign_id}>
                      <td>
                        <strong>{c.name}</strong>
                        {c.is_test && (
                          <span className={`${styles.badge} ${styles.badgeMuted}`} style={{ marginLeft: 6 }}>
                            测试
                          </span>
                        )}
                      </td>
                      <td>{c.agent_id}</td>
                      <td>{c.leads.length}</td>
                      <td>
                        <span
                          className={`${styles.badge} ${
                            c.status === "running"
                              ? styles.badgeSuccess
                              : c.status === "paused"
                                ? styles.badgeWarning
                                : styles.badgeMuted
                          }`}
                        >
                          {c.status}
                        </span>
                      </td>
                      <td style={{ display: "flex", gap: 6 }}>
                        <button
                          type="button"
                          className={styles.btnSecondary}
                          onClick={() => void handleChangeStatus(c, "running")}
                        >
                          启动
                        </button>
                        <button
                          type="button"
                          className={styles.btnSecondary}
                          onClick={() => void handleChangeStatus(c, "paused")}
                        >
                          暂停
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </section>
      </div>
    </ConsoleShell>
  );
}
