"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { buildHomeKpiCards, type HomeKpiInput } from "@/lib/inquiry-v2/agent-workbench-helpers";

import { ConsoleShell } from "../console-shell";
import styles from "./home.module.css";

const TONE_CLASS: Record<string, string> = {
  A: styles.toneA,
  B: styles.toneB,
  C: styles.toneC,
  D: styles.toneD,
  E: styles.toneE,
  F: styles.toneF,
};

export default function ConsultV2HomePage() {
  const router = useRouter();
  const [direction, setDirection] = useState<"outbound" | "inbound">("outbound");
  const [kpi, setKpi] = useState<HomeKpiInput | null>(null);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [createError, setCreateError] = useState<string | null>(null);
  const [promptText, setPromptText] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    fetch(`/api/inquiry-v2/crm?view=kpi&direction=${direction}`, { cache: "no-store" })
      .then((res) => res.json())
      .then((data) => {
        if (!active) return;
        if (data?.ok && data?.kpi) {
          setKpi(data.kpi);
        } else {
          setKpi(null);
          setError(data?.error ? `指标暂不可用：${data.error}` : null);
        }
      })
      .catch(() => {
        if (!active) return;
        setKpi(null);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [direction]);

  const cards = buildHomeKpiCards(direction, kpi);

  const handleCreateAgent = async () => {
    const trimmed = promptText.trim();
    if (!trimmed) {
      setCreateError("请先输入一句话业务需求，或点击下方模板快速填充。");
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
          direction,
        }),
      });
      const data = await res.json();
      if (!res.ok || !data?.ok || !data?.agent?.agent_id) {
        setCreateError(data?.detail || data?.error || "生成智能体失败，请稍后重试。");
        return;
      }
      router.push(`/consult-v2/agents/${data.agent.agent_id}`);
    } catch {
      setCreateError("网络异常，暂时无法生成智能体。");
    } finally {
      setCreating(false);
    }
  };

  return (
    <ConsoleShell
      title="工作台首页"
      topActions={
        <>
          <Link href="/consult-v2/phone" className={styles.pillBtn}>
            真机测试
          </Link>
          <Link href="/consult-v2/agents" className={`${styles.pillBtn} ${styles.pillBtnPrimary}`}>
            创建智能体
          </Link>
        </>
      }
    >
      <div className={styles.container}>
        <section className={styles.hero}>
          <h1 className={styles.heroTitle}>
            让每一次外呼询价更 <span className={styles.heroGradient}>自然高效</span>
          </h1>
          <p className={styles.heroSubtitle}>
            两脑分离实时通话 · 22×34 技能编排 · 6×6 对比质检 · 公海触达闭环
          </p>
          <div className={styles.directionRow} role="radiogroup" aria-label="通话方向">
            <button
              type="button"
              role="radio"
              aria-checked={direction === "outbound"}
              className={`${styles.directionPill} ${direction === "outbound" ? styles.directionPillActive : ""}`}
              onClick={() => setDirection("outbound")}
            >
              呼出
            </button>
            <button
              type="button"
              role="radio"
              aria-checked={direction === "inbound"}
              className={`${styles.directionPill} ${direction === "inbound" ? styles.directionPillActive : ""}`}
              onClick={() => setDirection("inbound")}
            >
              呼入
            </button>
          </div>
        </section>

        <section className={styles.kpiSection} aria-label="核心指标">
          <div className={styles.sectionHeader}>
            <span>{direction === "outbound" ? "呼出数据概览（6 项）" : "呼入数据概览（9 项）"}</span>
            <span>{loading ? "加载中..." : "实时安全指标"}</span>
          </div>
          <div className={styles.kpiRow}>
            {cards.map((card) => (
              <div key={card.key} className={styles.kpiCard}>
                <span className={styles.kpiLabel}>{card.label}</span>
                <span className={`${styles.kpiValue} ${TONE_CLASS[card.tone] ?? ""}`}>
                  {card.value}
                </span>
                <span className={styles.kpiHint}>{card.hint}</span>
              </div>
            ))}
          </div>
          {error ? <div className={styles.errorNote}>{error}</div> : null}
        </section>

        <section className={styles.promptCard} aria-label="一句话生成 AI 员工">
          <div className={styles.promptHeader}>
            <span className={styles.promptTitle}>一句话生成 AI 员工</span>
            <span className={styles.promptModeTag}>
              {direction === "outbound" ? "外呼询价模式" : "呼入接待模式"}
            </span>
          </div>
          <textarea
            className={styles.promptTextarea}
            placeholder="一句话描述业务需求，例如：帮我找深圳工作站租赁商，询 4090 一年租含专票最低月租和现货情况…"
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
                  setPromptText("帮我找 5 家深圳实体工作站租赁商，询 RTX 4090 半年租/一年租含 13% 专票月租、押金与现货。");
                  setCreateError(null);
                }}
              >
                工作站模板
              </button>
              <button
                type="button"
                className={styles.aiChip}
                onClick={() => {
                  setPromptText("对标西门子 S7-1200 G2，联系国产 PLC 供应商确认现货交期、含税单价与技术支持。");
                  setCreateError(null);
                }}
              >
                PLC 替代模板
              </button>
            </div>
            <button
              type="button"
              className={styles.sendBtn}
              disabled={creating}
              onClick={() => void handleCreateAgent()}
            >
              {creating ? "正在生成 AI 员工..." : "生成并进入编辑器 →"}
            </button>
          </div>
          {createError ? <div className={styles.errorNote}>{createError}</div> : null}
        </section>

        <section className={styles.quickLinks} aria-label="快捷入口">
          <Link href="/consult-v2/agents" className={styles.quickCard}>
            <span className={styles.quickTitle}>智能体工作台</span>
            <span className={styles.quickDesc}>分组树、官方模板库与三栏 6-Tab 编排</span>
          </Link>
          <Link href="/consult-v2/eval" className={styles.quickCard}>
            <span className={styles.quickTitle}>对比质检台</span>
            <span className={styles.quickDesc}>6×6 提示词与模型矩阵、A–F 防自嗨质检</span>
          </Link>
          <Link href="/consult-v2/skills" className={styles.quickCard}>
            <span className={styles.quickTitle}>技能市场</span>
            <span className={styles.quickDesc}>22×34 触发器/动作与插件 MCP 编排</span>
          </Link>
          <Link href="/consult-v2/crm" className={styles.quickCard}>
            <span className={styles.quickTitle}>公海与触达</span>
            <span className={styles.quickDesc}>去重导入、黑名单、D 级重呼与 KB 审核</span>
          </Link>
        </section>
      </div>
    </ConsoleShell>
  );
}
