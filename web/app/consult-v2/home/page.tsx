"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { buildDashboardKpiCards, type DashboardKpiInput } from "@/lib/inquiry-v2/crm-helpers";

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
  const [kpi, setKpi] = useState<DashboardKpiInput | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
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

  const cards = buildDashboardKpiCards(kpi);

  const handleCreateTask = () => {
    const trimmed = promptText.trim();
    if (!trimmed) {
      router.push("/consult-v2");
      return;
    }
    const qs = new URLSearchParams({ prompt: trimmed });
    router.push(`/consult-v2?${qs.toString()}`);
  };

  return (
    <ConsoleShell
      title="工作台首页"
      topActions={
        <>
          <Link href="/consult-v2/phone" className={styles.pillBtn}>
            真机测试
          </Link>
          <Link href="/consult-v2" className={`${styles.pillBtn} ${styles.pillBtnPrimary}`}>
            新建询价任务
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
            <span>{direction === "outbound" ? "呼出数据概览" : "呼入数据概览"}</span>
            <span>{loading ? "加载中..." : "空库安全降级"}</span>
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

        <section className={styles.promptCard} aria-label="一句话新建询价">
          <textarea
            className={styles.promptTextarea}
            placeholder="一句话描述询价需求，例如：帮我找 5 家深圳工作站租赁商，询 4090 一年租含专票最低月租和现货情况…"
            value={promptText}
            onChange={(e) => setPromptText(e.target.value)}
          />
          <div className={styles.promptFooter}>
            <div className={styles.promptTools}>
              <button
                type="button"
                className={styles.aiChip}
                onClick={() =>
                  setPromptText("帮我找 5 家深圳实体工作站租赁商，询 RTX 4090 半年租/一年租含 13% 专票月租、押金与现货。")
                }
              >
                工作站模板
              </button>
              <button
                type="button"
                className={styles.aiChip}
                onClick={() =>
                  setPromptText("对标西门子 S7-1200 G2，联系国产 PLC 供应商确认现货交期、含税单价与技术支持。")
                }
              >
                PLC 替代模板
              </button>
            </div>
            <button type="button" className={styles.sendBtn} onClick={handleCreateTask}>
              开始创建任务 →
            </button>
          </div>
        </section>

        <section className={styles.quickLinks} aria-label="快捷入口">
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
          <Link href="/consult-v2/calls" className={styles.quickCard}>
            <span className={styles.quickTitle}>通话记录</span>
            <span className={styles.quickDesc}>录音回放、气泡耗时、成本与逐轮账单</span>
          </Link>
        </section>
      </div>
    </ConsoleShell>
  );
}
