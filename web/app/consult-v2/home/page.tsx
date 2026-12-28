"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import {
  formatPersonaCardMeta,
  type PersonaCardMetaInput,
} from "@/lib/inquiry-v2/agent-workbench-helpers";

import { ConsoleShell } from "../console-shell";
import styles from "./home.module.css";

const WORKSTATION_TEMPLATE =
  "帮我找 5 家深圳实体工作站租赁商，询 RTX 4090 半年租/一年租含 13% 专票月租、押金与现货。";
const GENERAL_OUTBOUND_TEMPLATE =
  "联系目标供应商核实主营产品报价、含税专票情况、交期与最低起订量，并记录联系人。";

export default function ConsultV2HomePage() {
  const router = useRouter();
  const [agents, setAgents] = useState<PersonaCardMetaInput[]>([]);
  const [loadingAgents, setLoadingAgents] = useState(true);
  const [agentsError, setAgentsError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [promptText, setPromptText] = useState("");

  const loadAgents = useCallback(async () => {
    setLoadingAgents(true);
    setAgentsError(null);
    try {
      const res = await fetch("/api/inquiry-v2/agents", { cache: "no-store" });
      const data = await res.json();
      if (!res.ok || data?.ok === false) {
        setAgents([]);
        setAgentsError(data?.detail || data?.error || "人设列表加载失败，请稍后重试。");
        return;
      }
      const list = Array.isArray(data?.agents) ? (data.agents as PersonaCardMetaInput[]) : [];
      setAgents(list);
    } catch {
      setAgents([]);
      setAgentsError("网络异常，暂时无法加载人设列表。");
    } finally {
      setLoadingAgents(false);
    }
  }, []);

  useEffect(() => {
    void loadAgents();
  }, [loadAgents]);

  const handleCreateAgent = async () => {
    const trimmed = promptText.trim();
    if (!trimmed) {
      setCreateError("请先输入一句话外呼需求，或点击下方模板快速填充。");
      return;
    }
    setCreating(true);
    setCreateError(null);
    try {
      const res = await fetch("/api/inquiry-v2/agents", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "from_request",
          request: trimmed,
          direction: "outbound",
        }),
      });
      const data = await res.json();
      if (!res.ok || !data?.ok || !data?.agent?.agent_id) {
        setCreateError(data?.detail || data?.error || "生成外呼人设失败，请稍后重试。");
        return;
      }
      router.push(`/consult-v2/agents/${encodeURIComponent(String(data.agent.agent_id))}`);
    } catch {
      setCreateError("网络异常，暂时无法生成外呼人设。");
    } finally {
      setCreating(false);
    }
  };

  return (
    <ConsoleShell
      title="我的人设"
      topActions={
        <Link href="/consult-v2/phone" className={styles.pillBtn}>
          真机拨号
        </Link>
      }
    >
      <div className={styles.container}>
        <section className={styles.promptCard} aria-label="一句话生成外呼人设">
          <div className={styles.promptHeader}>
            <div>
              <h1 className={styles.promptTitle}>一句话生成外呼人设</h1>
              <p className={styles.promptSubtitle}>
                粘贴采购或询价需求，自动生成开场白、外呼提示词与测试集，直接进入双栏试麦。
              </p>
            </div>
            <span className={styles.promptModeTag}>外呼询价</span>
          </div>
          <textarea
            className={styles.promptTextarea}
            placeholder="粘贴你的外呼需求，例如：帮我找深圳工作站租赁商，询 4090 一年租含专票最低月租和现货情况…"
            value={promptText}
            onChange={(e) => {
              setPromptText(e.target.value);
              if (createError) setCreateError(null);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void handleCreateAgent();
              }
            }}
          />
          <div className={styles.promptFooter}>
            <div className={styles.promptTools}>
              <button
                type="button"
                className={styles.aiChip}
                onClick={() => {
                  setPromptText(WORKSTATION_TEMPLATE);
                  setCreateError(null);
                }}
              >
                工作站模板
              </button>
              <button
                type="button"
                className={styles.aiChip}
                onClick={() => {
                  setPromptText(GENERAL_OUTBOUND_TEMPLATE);
                  setCreateError(null);
                }}
              >
                通用外呼模板
              </button>
            </div>
            <button
              type="button"
              className={styles.sendBtn}
              disabled={creating}
              onClick={() => void handleCreateAgent()}
            >
              {creating ? "正在生成外呼人设..." : "一键生成外呼人设 →"}
            </button>
          </div>
          {createError ? <div className={styles.errorNote}>{createError}</div> : null}
        </section>

        <section className={styles.personasSection} aria-label="我的人设列表">
          <div className={styles.sectionHeader}>
            <h2 className={styles.sectionTitle}>我的人设</h2>
            <span className={styles.sectionMeta}>
              {loadingAgents ? "加载中..." : `共 ${agents.length} 个`}
            </span>
          </div>

          {agentsError ? (
            <div className={styles.emptyCard}>
              <p className={styles.emptyTitle}>加载人设列表失败</p>
              <p className={styles.emptyDesc}>{agentsError}</p>
              <button
                type="button"
                className={styles.retryBtn}
                onClick={() => void loadAgents()}
              >
                重新加载
              </button>
            </div>
          ) : loadingAgents ? (
            <div className={styles.emptyCard}>
              <p className={styles.emptyDesc}>正在加载我的人设...</p>
            </div>
          ) : agents.length === 0 ? (
            <div className={styles.emptyCard}>
              <p className={styles.emptyTitle}>还没有外呼人设</p>
              <p className={styles.emptyDesc}>
                在上方粘贴业务需求或点击「工作站模板」/「通用外呼模板」，一键生成你的第一个外呼人设。
              </p>
            </div>
          ) : (
            <div className={styles.personaGrid}>
              {agents.map((agent, idx) => {
                const meta = formatPersonaCardMeta(agent);
                const key = meta.agentId || `persona-${idx}`;
                return (
                  <article key={key} className={styles.personaCard}>
                    <div className={styles.personaCardTop}>
                      <h3 className={styles.personaTitle} title={meta.title}>
                        {meta.title}
                      </h3>
                      <span
                        className={`${styles.statusBadge} ${
                          meta.status === "published"
                            ? styles.statusPublished
                            : styles.statusDraft
                        }`}
                      >
                        {meta.statusLabel}
                      </span>
                    </div>
                    <p className={styles.personaMeta}>提示词长度：{meta.promptLengthLabel}</p>
                    <div className={styles.personaActions}>
                      <Link
                        href={meta.editHref}
                        className={`${styles.actionBtn} ${styles.actionBtnPrimary}`}
                      >
                        打开测试
                      </Link>
                      <Link href={meta.dialHref} className={styles.actionBtn}>
                        去拨号
                      </Link>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </ConsoleShell>
  );
}
