"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import type {
  AgentGroupOut,
  AgentProfileSummaryOut,
  AgentRecordOut,
} from "@/lib/inquiry-v2/driver-client";

import { ConsoleShell } from "../console-shell";
import styles from "./agents.module.css";

type CreateMode = "blank_outbound" | "blank_inbound" | "clone" | "from_request";

function formatDate(iso: string | undefined): string {
  if (!iso) return "--";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16).replace("T", " ");
  return d.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function AgentsListPage() {
  const router = useRouter();
  const [agents, setAgents] = useState<AgentRecordOut[]>([]);
  const [groups, setGroups] = useState<AgentGroupOut[]>([]);
  const [profiles, setProfiles] = useState<AgentProfileSummaryOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [selectedGroupId, setSelectedGroupId] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [directionFilter, setDirectionFilter] = useState<string>("");
  const [searchText, setSearchText] = useState<string>("");

  const [showGroupForm, setShowGroupForm] = useState(false);
  const [newGroupName, setNewGroupName] = useState("");
  const [savingGroup, setSavingGroup] = useState(false);

  const [showCreateModal, setShowCreateModal] = useState(false);
  const [createMode, setCreateMode] = useState<CreateMode>("clone");
  const [createName, setCreateName] = useState("");
  const [createGroupId, setCreateGroupId] = useState("");
  const [createProfileId, setCreateProfileId] = useState("");
  const [createDirection, setCreateDirection] = useState<"outbound" | "inbound">("outbound");
  const [createRequest, setCreateRequest] = useState("");
  const [creating, setCreating] = useState(false);

  const loadAgents = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (selectedGroupId) qs.set("group_id", selectedGroupId);
      if (statusFilter) qs.set("status", statusFilter);
      if (directionFilter) qs.set("direction", directionFilter);
      if (searchText.trim()) qs.set("search", searchText.trim());
      const resp = await fetch(`/api/inquiry-v2/agents?${qs.toString()}`, {
        cache: "no-store",
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false) {
        throw new Error(data.detail || data.error || "加载智能体列表失败");
      }
      const nextAgents = Array.isArray(data.agents) ? (data.agents as AgentRecordOut[]) : [];
      const nextGroups = Array.isArray(data.groups) ? (data.groups as AgentGroupOut[]) : [];
      const nextProfiles = Array.isArray(data.profiles)
        ? (data.profiles as AgentProfileSummaryOut[])
        : [];
      setAgents(nextAgents);
      setGroups(nextGroups);
      setProfiles(nextProfiles);
      if (!createProfileId && nextProfiles.length > 0) {
        setCreateProfileId(nextProfiles[0].profile_id);
      }
      if (!createGroupId && nextGroups.length > 0) {
        setCreateGroupId(nextGroups[0].group_id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [selectedGroupId, statusFilter, directionFilter, searchText, createProfileId, createGroupId]);

  useEffect(() => {
    void loadAgents();
  }, [loadAgents]);

  const handleCreateGroup = async (e: FormEvent) => {
    e.preventDefault();
    const trimmed = newGroupName.trim();
    if (!trimmed) return;
    setSavingGroup(true);
    setError(null);
    try {
      const resp = await fetch("/api/inquiry-v2/agents", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "group_save", name: trimmed }),
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false) {
        throw new Error(data.detail || data.error || "创建分组失败");
      }
      setNewGroupName("");
      setShowGroupForm(false);
      setNotice(`已创建分组「${trimmed}」`);
      await loadAgents();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingGroup(false);
    }
  };

  const handlePublish = async (agent: AgentRecordOut) => {
    setError(null);
    setNotice(null);
    try {
      const resp = await fetch(`/api/inquiry-v2/agents/${encodeURIComponent(agent.agent_id)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "publish" }),
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false) {
        if (data.error === "opening_template_required") {
          throw new Error(`「${agent.name}」缺少开场白模板（opening_template_required），请先进入编辑器填写后再发布。`);
        }
        throw new Error(data.detail || data.error || "发布失败");
      }
      setNotice(`智能体「${agent.name}」已发布`);
      await loadAgents();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleDelete = async (agent: AgentRecordOut) => {
    if (typeof window !== "undefined" && !window.confirm(`确定删除智能体「${agent.name}」吗？`)) {
      return;
    }
    setError(null);
    setNotice(null);
    try {
      const resp = await fetch(`/api/inquiry-v2/agents/${encodeURIComponent(agent.agent_id)}`, {
        method: "DELETE",
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false) {
        throw new Error(data.detail || data.error || "删除失败");
      }
      setNotice(`已删除智能体「${agent.name}」`);
      await loadAgents();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleCreateAgent = async (e: FormEvent) => {
    e.preventDefault();
    setCreating(true);
    setError(null);
    try {
      let body: Record<string, unknown>;
      const targetGroup = createGroupId || undefined;
      if (createMode === "clone") {
        body = {
          action: "clone",
          profile_id: createProfileId || profiles[0]?.profile_id || "workstation_rental_dual",
          name: createName.trim() || undefined,
          group_id: targetGroup,
          direction: createDirection,
        };
      } else if (createMode === "from_request") {
        body = {
          action: "from_request",
          request: createRequest.trim(),
          name: createName.trim() || undefined,
          group_id: targetGroup,
          direction: createDirection,
        };
      } else {
        const direction = createMode === "blank_inbound" ? "inbound" : "outbound";
        body = {
          action: "save",
          agent: {
            name: createName.trim() || (direction === "inbound" ? "未命名呼入智能体" : "未命名呼出智能体"),
            direction,
            group_id: targetGroup,
            opening_template:
              direction === "inbound"
                ? "您好，这里是采购咨询专线，请问有什么可以帮您？"
                : "您好，请问贵店这边方便报个价吗？",
            system_prompt: "",
          },
        };
      }

      const resp = await fetch("/api/inquiry-v2/agents", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false || !data.agent?.agent_id) {
        throw new Error(data.detail || data.error || "创建智能体失败");
      }
      setShowCreateModal(false);
      router.push(`/consult-v2/agents/${encodeURIComponent(data.agent.agent_id)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setCreating(false);
    }
  };

  return (
    <ConsoleShell
      title="智能体管理"
      topActions={
        <button
          type="button"
          className={styles.primaryBtn}
          onClick={() => setShowCreateModal(true)}
        >
          + 创建智能体
        </button>
      }
    >
      <div className={styles.page}>
        {error && (
          <div className={styles.bannerError} role="alert">
            <span>{error}</span>
            <button type="button" className={styles.smallBtn} onClick={() => setError(null)}>
              关闭
            </button>
          </div>
        )}
        {notice && <div className={styles.bannerSuccess}>{notice}</div>}

        <div className={styles.layout}>
          <aside className={styles.groupPanel}>
            <div className={styles.groupHeader}>
              <h2 className={styles.panelTitle}>智能体分组</h2>
              <button
                type="button"
                className={styles.smallBtn}
                onClick={() => setShowGroupForm((prev) => !prev)}
              >
                {showGroupForm ? "取消" : "+ 分组"}
              </button>
            </div>

            <div className={styles.groupList}>
              <button
                type="button"
                className={`${styles.groupBtn} ${selectedGroupId === "" ? styles.groupBtnActive : ""}`}
                onClick={() => setSelectedGroupId("")}
              >
                <span>全部分组</span>
                <span className={styles.groupCount}>{agents.length}</span>
              </button>
              {groups.map((grp) => (
                <button
                  key={grp.group_id}
                  type="button"
                  className={`${styles.groupBtn} ${
                    selectedGroupId === grp.group_id ? styles.groupBtnActive : ""
                  }`}
                  onClick={() => setSelectedGroupId(grp.group_id)}
                >
                  <span>{grp.name}</span>
                </button>
              ))}
            </div>

            {showGroupForm && (
              <form className={styles.groupForm} onSubmit={handleCreateGroup}>
                <input
                  type="text"
                  className={styles.input}
                  placeholder="输入分组名称"
                  value={newGroupName}
                  onChange={(e) => setNewGroupName(e.target.value)}
                  required
                />
                <button type="submit" className={styles.primaryBtn} disabled={savingGroup}>
                  {savingGroup ? "创建中..." : "保存分组"}
                </button>
              </form>
            )}
          </aside>

          <section className={styles.mainPanel}>
            <div className={styles.filterBar}>
              <input
                type="search"
                className={`${styles.input} ${styles.searchInput}`}
                placeholder="搜索智能体名称、开场白或提示词..."
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
              />
              <select
                className={styles.select}
                aria-label="状态筛选"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                <option value="">全部状态</option>
                <option value="draft">草稿</option>
                <option value="published">已发布</option>
              </select>
              <select
                className={styles.select}
                aria-label="方向筛选"
                value={directionFilter}
                onChange={(e) => setDirectionFilter(e.target.value)}
              >
                <option value="">全部方向</option>
                <option value="outbound">呼出 (Outbound)</option>
                <option value="inbound">呼入 (Inbound)</option>
              </select>
              <button
                type="button"
                className={styles.secondaryBtn}
                onClick={() => void loadAgents()}
              >
                刷新
              </button>
            </div>

            <div className={styles.tableCard}>
              {loading ? (
                <div className={styles.emptyState}>正在加载智能体...</div>
              ) : agents.length === 0 ? (
                <div className={styles.emptyState}>
                  当前筛选条件下暂无智能体，点击右上角「+ 创建智能体」开始配置。
                </div>
              ) : (
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th>名称与模板来源</th>
                      <th>方向</th>
                      <th>状态</th>
                      <th>音色与预设</th>
                      <th>更新时间</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {agents.map((agent) => (
                      <tr key={agent.agent_id}>
                        <td>
                          <Link
                            href={`/consult-v2/agents/${encodeURIComponent(agent.agent_id)}`}
                            className={styles.agentNameLink}
                          >
                            {agent.name}
                          </Link>
                          <div className={styles.subMeta}>
                            {agent.source_profile_id ? `模板: ${agent.source_profile_id}` : "自定义智能体"}
                          </div>
                        </td>
                        <td>
                          <span
                            className={`${styles.badge} ${
                              agent.direction === "inbound"
                                ? styles.badgeInbound
                                : styles.badgeOutbound
                            }`}
                          >
                            {agent.direction === "inbound" ? "呼入" : "呼出"}
                          </span>
                        </td>
                        <td>
                          <span
                            className={`${styles.badge} ${
                              agent.status === "published"
                                ? styles.badgePublished
                                : styles.badgeDraft
                            }`}
                          >
                            {agent.status === "published" ? "已发布" : "草稿"}
                          </span>
                        </td>
                        <td>
                          <div>{agent.advanced_voice?.tts_voice || "默认音色"}</div>
                          <div className={styles.subMeta}>
                            预设 {agent.conversation_presets?.length ?? 0} · 技能{" "}
                            {agent.skill_ids?.length ?? 0}
                          </div>
                        </td>
                        <td>{formatDate(agent.updated_at)}</td>
                        <td>
                          <div className={styles.actionsCell}>
                            <Link
                              href={`/consult-v2/agents/${encodeURIComponent(agent.agent_id)}`}
                              className={styles.smallBtn}
                            >
                              编辑
                            </Link>
                            {agent.status !== "published" && (
                              <button
                                type="button"
                                className={styles.smallBtn}
                                onClick={() => void handlePublish(agent)}
                              >
                                发布
                              </button>
                            )}
                            <button
                              type="button"
                              className={styles.dangerBtn}
                              onClick={() => void handleDelete(agent)}
                            >
                              删除
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </section>
        </div>
      </div>

      {showCreateModal && (
        <div className={styles.modalOverlay} role="dialog" aria-modal="true" aria-label="创建智能体">
          <form className={styles.modalCard} onSubmit={handleCreateAgent}>
            <div className={styles.modalHeader}>
              <h2 className={styles.modalTitle}>创建智能体</h2>
              <button
                type="button"
                className={styles.smallBtn}
                onClick={() => setShowCreateModal(false)}
              >
                关闭
              </button>
            </div>

            <div className={styles.modeGrid}>
              <button
                type="button"
                className={`${styles.modeCard} ${
                  createMode === "clone" ? styles.modeCardActive : ""
                }`}
                onClick={() => setCreateMode("clone")}
              >
                <span className={styles.modeTitle}>从行业模板克隆</span>
                <span className={styles.modeDesc}>基于内置 profiles/*.json 快速克隆</span>
              </button>
              <button
                type="button"
                className={`${styles.modeCard} ${
                  createMode === "from_request" ? styles.modeCardActive : ""
                }`}
                onClick={() => setCreateMode("from_request")}
              >
                <span className={styles.modeTitle}>一句话生成</span>
                <span className={styles.modeDesc}>输入业务目标自动编译草稿</span>
              </button>
              <button
                type="button"
                className={`${styles.modeCard} ${
                  createMode === "blank_outbound" ? styles.modeCardActive : ""
                }`}
                onClick={() => {
                  setCreateMode("blank_outbound");
                  setCreateDirection("outbound");
                }}
              >
                <span className={styles.modeTitle}>空白呼出智能体</span>
                <span className={styles.modeDesc}>从零配置主动外呼询价角色</span>
              </button>
              <button
                type="button"
                className={`${styles.modeCard} ${
                  createMode === "blank_inbound" ? styles.modeCardActive : ""
                }`}
                onClick={() => {
                  setCreateMode("blank_inbound");
                  setCreateDirection("inbound");
                }}
              >
                <span className={styles.modeTitle}>空白呼入智能体</span>
                <span className={styles.modeDesc}>从零配置呼入接待与分流角色</span>
              </button>
            </div>

            <div className={styles.fieldRow}>
              <label className={styles.fieldLabel} htmlFor="create-agent-name">
                智能体名称
              </label>
              <input
                id="create-agent-name"
                type="text"
                className={styles.input}
                placeholder="例如：华东工作站租赁专员"
                value={createName}
                onChange={(e) => setCreateName(e.target.value)}
              />
            </div>

            {createMode === "clone" && (
              <div className={styles.fieldRow}>
                <label className={styles.fieldLabel} htmlFor="create-profile-select">
                  选择内置行业模板
                </label>
                <select
                  id="create-profile-select"
                  className={styles.select}
                  value={createProfileId}
                  onChange={(e) => setCreateProfileId(e.target.value)}
                >
                  {profiles.map((p) => (
                    <option key={p.profile_id} value={p.profile_id}>
                      {p.profile_id} — {p.objective}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {createMode === "from_request" && (
              <div className={styles.fieldRow}>
                <label className={styles.fieldLabel} htmlFor="create-request-text">
                  一句话业务需求
                </label>
                <textarea
                  id="create-request-text"
                  rows={3}
                  className={styles.textarea}
                  placeholder="例如：帮我联系深圳的图形工作站租赁商，询问 64G 内存含税月租与押金。"
                  value={createRequest}
                  onChange={(e) => setCreateRequest(e.target.value)}
                  required
                />
              </div>
            )}

            <div className={styles.fieldRow}>
              <label className={styles.fieldLabel} htmlFor="create-group-select">
                所属分组
              </label>
              <select
                id="create-group-select"
                className={styles.select}
                value={createGroupId}
                onChange={(e) => setCreateGroupId(e.target.value)}
              >
                <option value="">默认分组</option>
                {groups.map((g) => (
                  <option key={g.group_id} value={g.group_id}>
                    {g.name}
                  </option>
                ))}
              </select>
            </div>

            {(createMode === "clone" || createMode === "from_request") && (
              <div className={styles.fieldRow}>
                <label className={styles.fieldLabel} htmlFor="create-direction-select">
                  通话方向
                </label>
                <select
                  id="create-direction-select"
                  className={styles.select}
                  value={createDirection}
                  onChange={(e) =>
                    setCreateDirection(e.target.value === "inbound" ? "inbound" : "outbound")
                  }
                >
                  <option value="outbound">呼出 (Outbound)</option>
                  <option value="inbound">呼入 (Inbound)</option>
                </select>
              </div>
            )}

            <div className={styles.modalFooter}>
              <button
                type="button"
                className={styles.secondaryBtn}
                onClick={() => setShowCreateModal(false)}
              >
                取消
              </button>
              <button type="submit" className={styles.primaryBtn} disabled={creating}>
                {creating ? "创建中..." : "创建并进入工作台"}
              </button>
            </div>
          </form>
        </div>
      )}
    </ConsoleShell>
  );
}
