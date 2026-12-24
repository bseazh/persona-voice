"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";

import type {
  PluginConfigRecord,
  SkillCatalogOut,
  SkillItemRecord,
} from "@/lib/inquiry-v2/driver-client";
import {
  buildPluginPayload,
  getChipToneForTriggerCategory,
  reorderActionSteps,
} from "@/lib/inquiry-v2/skill-helpers";

import { ConsoleShell } from "../console-shell";
import styles from "./skills.module.css";

type ActiveTab = "groups" | "catalog" | "plugins" | "presets";

const CONVERSATION_PRESETS: Array<{ id: string; title: string; desc: string }> = [
  {
    id: "colloquial_short",
    title: "口语精炼表达",
    desc: "每轮控制在 1~2 句口语，去掉书面腔与套话，贴近真实采购电话。",
  },
  {
    id: "confirm_key_facts",
    title: "关键数字复述确认",
    desc: "对方报出含税价、押金或交期时，用自然口语复述核对避免误记。",
  },
  {
    id: "role_boundary",
    title: "身份与授权边界",
    desc: "不承诺下单付款、不泄露内部预算，仅在对方追问时说明采购身份。",
  },
  {
    id: "no_filler_stack",
    title: "禁叠垫词与空洞附和",
    desc: "避免连续使用“好的好的/嗯嗯明白”等机器感垫词堆叠。",
  },
];

function chipStyle(category: string): React.CSSProperties {
  const tone = getChipToneForTriggerCategory(category);
  return {
    color: `var(${tone.fgVar})`,
    background: `var(${tone.bgVar})`,
  };
}

export default function SkillsMarketplacePage() {
  const [activeTab, setActiveTab] = useState<ActiveTab>("groups");
  const [catalog, setCatalog] = useState<SkillCatalogOut | null>(null);
  const [skills, setSkills] = useState<SkillItemRecord[]>([]);
  const [plugins, setPlugins] = useState<PluginConfigRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [catalogFilter, setCatalogFilter] = useState<"all" | "triggers" | "actions">("all");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [enabledPresets, setEnabledPresets] = useState<Record<string, boolean>>({
    colloquial_short: true,
    confirm_key_facts: true,
    role_boundary: true,
    no_filler_stack: false,
  });

  // Plugin draft form state
  const [pluginDraft, setPluginDraft] = useState({
    id: "mcp_erp_stock",
    kind: "mcp" as "webhook" | "client" | "mcp",
    name: "ERP 库存查询",
    endpoint: "https://mock.local/mcp/erp-stock",
    method: "POST",
    timeout_s: 2.5,
    loading_voice: "我帮您查一下库存。",
  });
  const [mockTestResult, setMockTestResult] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [skillsResp, pluginsResp] = await Promise.all([
        fetch("/api/inquiry-v2/skills", { cache: "no-store" }),
        fetch("/api/inquiry-v2/plugins", { cache: "no-store" }),
      ]);
      const skillsJson = await skillsResp.json();
      const pluginsJson = await pluginsResp.json();

      if (!skillsResp.ok || !skillsJson.ok) {
        throw new Error(skillsJson.detail || skillsJson.error || "加载 Skill 市场失败");
      }
      setCatalog(skillsJson.catalog);
      const persistedItems: SkillItemRecord[] = Array.isArray(skillsJson.items)
        ? skillsJson.items.map((row: { spec: SkillItemRecord }) => row.spec)
        : [];
      const defaults: SkillItemRecord[] = Array.isArray(skillsJson.default_skills)
        ? skillsJson.default_skills
        : [];
      setSkills(persistedItems.length > 0 ? persistedItems : defaults);

      if (pluginsResp.ok && pluginsJson.ok && Array.isArray(pluginsJson.plugins)) {
        setPlugins(pluginsJson.plugins);
      }
    } catch (err) {
      setError(String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleToggleSkill = async (skill: SkillItemRecord) => {
    const updated: SkillItemRecord = { ...skill, enabled: !skill.enabled };
    setSkills((prev) => prev.map((s) => (s.id === skill.id ? updated : s)));
    setSavingId(skill.id);
    setNotice(null);
    setError(null);
    try {
      const resp = await fetch("/api/inquiry-v2/skills", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          group: {
            group_id: updated.group_id || "default_outbound",
            name: "默认外呼技能组",
            description: "CCGPT P2 可扩展外呼技能规则集",
            enabled: true,
          },
          item: updated,
        }),
      });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "保存失败");
      }
      setNotice(`已保存技能「${updated.name}」状态为${updated.enabled ? "启用" : "停用"}`);
    } catch (err) {
      setError(String(err));
    } finally {
      setSavingId(null);
    }
  };

  const handleReorderStep = async (skill: SkillItemRecord, fromIdx: number, toIdx: number) => {
    const reordered = reorderActionSteps(skill.steps, fromIdx, toIdx);
    const updated: SkillItemRecord = { ...skill, steps: reordered };
    setSkills((prev) => prev.map((s) => (s.id === skill.id ? updated : s)));
    setNotice(`已重排「${skill.name}」的步骤顺序（请点击保存同步至 SQLite）`);
  };

  const handleSaveSkillOrder = async (skill: SkillItemRecord) => {
    setSavingId(skill.id);
    setError(null);
    setNotice(null);
    try {
      const resp = await fetch("/api/inquiry-v2/skills", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item: skill }),
      });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "保存步骤失败");
      }
      setNotice(`已持久化技能「${skill.name}」到 SQLite`);
    } catch (err) {
      setError(String(err));
    } finally {
      setSavingId(null);
    }
  };

  const handleSavePlugin = async () => {
    setError(null);
    setNotice(null);
    try {
      const payload = buildPluginPayload(pluginDraft);
      const resp = await fetch("/api/inquiry-v2/plugins", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "save", plugin: payload }),
      });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "保存插件失败");
      }
      setNotice(`插件「${payload.name}」已保存`);
      await loadAll();
    } catch (err) {
      setError(String(err));
    }
  };

  const handleTestPluginMock = async () => {
    setError(null);
    setNotice(null);
    setMockTestResult(null);
    try {
      const payload = buildPluginPayload(pluginDraft);
      const resp = await fetch("/api/inquiry-v2/plugins", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "test",
          plugin: payload,
          sample_input: { sku: "RTX-4090" },
        }),
      });
      const json = await resp.json();
      if (!resp.ok || !json.ok) {
        throw new Error(json.detail || json.error || "Mock 联调失败");
      }
      setMockTestResult(JSON.stringify(json.result, null, 2));
      setNotice(`已完成「${payload.name}」零网络 Mock 联调（超时 <= 3s）`);
    } catch (err) {
      setError(String(err));
    }
  };

  const filteredTriggers = useMemo(() => {
    if (!catalog) return [];
    if (catalogFilter === "actions") return [];
    return catalog.triggers.filter(
      (t) => categoryFilter === "all" || t.category === categoryFilter,
    );
  }, [catalog, catalogFilter, categoryFilter]);

  const filteredActions = useMemo(() => {
    if (!catalog) return [];
    if (catalogFilter === "triggers") return [];
    return catalog.actions.filter(
      (a) => categoryFilter === "all" || a.category === categoryFilter,
    );
  }, [catalog, catalogFilter, categoryFilter]);

  const allCategories = useMemo(() => {
    if (!catalog) return [];
    return [...catalog.trigger_categories, ...catalog.action_categories];
  }, [catalog]);

  return (
    <ConsoleShell>
    <div className={styles.consoleShell}>
      <header className={styles.topBar}>
        <div className={styles.topLeft}>
          <Link href="/consult-v2" className={styles.backLink}>
            ← 返回工作台
          </Link>
          <h1 className={styles.pageTitle}>Skill 市场与可视化配置台</h1>
          <span className={styles.statusBadge}>
            {catalog ? `${catalog.trigger_count} × ${catalog.action_count}` : "22 × 34"}
          </span>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            className={styles.btnSecondary}
            onClick={() => void loadAll()}
          >
            刷新
          </button>
        </div>
      </header>

      <nav className={styles.tabBar} aria-label="Skill 配置分页">
        {(
          [
            ["groups", "技能组与规则"],
            ["catalog", "22×34 能力市场"],
            ["plugins", "插件 / MCP"],
            ["presets", "对话预设"],
          ] as Array<[ActiveTab, string]>
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            className={`${styles.tabBtn} ${activeTab === key ? styles.tabBtnActive : ""}`}
            onClick={() => setActiveTab(key)}
          >
            {label}
          </button>
        ))}
      </nav>

      <main className={styles.container}>
        <section className={styles.kpiRow}>
          <div className={styles.kpiCard}>
            <div className={styles.kpiLabel}>触发器目录</div>
            <div className={styles.kpiValue}>{catalog?.trigger_count ?? 22}</div>
          </div>
          <div className={styles.kpiCard}>
            <div className={styles.kpiLabel}>动作目录</div>
            <div className={styles.kpiValue}>{catalog?.action_count ?? 34}</div>
          </div>
          <div className={styles.kpiCard}>
            <div className={styles.kpiLabel}>已配置技能</div>
            <div className={styles.kpiValue}>{skills.length}</div>
          </div>
          <div className={styles.kpiCard}>
            <div className={styles.kpiLabel}>已注册插件 / MCP</div>
            <div className={styles.kpiValue}>{plugins.length}</div>
          </div>
        </section>

        {notice && <div className={styles.noticeBanner}>{notice}</div>}
        {error && <div className={styles.errorBanner}>{error}</div>}
        {loading && <div className={styles.panelCard}>正在加载 Skill 目录与配置...</div>}

        {!loading && activeTab === "groups" && (
          <section className={styles.panelCard}>
            <div className={styles.panelHeader}>
              <h2 className={styles.panelTitle}>默认与已保存外呼技能规则</h2>
              <span className={styles.statusBadge}>基础安全规则 RULES = 9（保持上限 ≤10）</span>
            </div>
            <div className={styles.skillGrid}>
              {skills.map((skill) => (
                <article key={skill.id} className={styles.skillCard}>
                  <div className={styles.skillCardHeader}>
                    <div>
                      <h3 className={styles.skillName}>{skill.name}</h3>
                      <div style={{ fontSize: 11, color: "var(--pv-ink-hint)" }}>
                        {skill.id} · 优先级 {skill.priority} · 逻辑 {skill.logic}
                      </div>
                    </div>
                    <button
                      type="button"
                      className={skill.enabled ? styles.btnPrimary : styles.btnSecondary}
                      disabled={savingId === skill.id}
                      onClick={() => void handleToggleSkill(skill)}
                    >
                      {skill.enabled ? "已启用" : "已停用"}
                    </button>
                  </div>
                  <p className={styles.skillDesc}>{skill.description || "可扩展技能规则"}</p>
                  <div className={styles.chipRow}>
                    {skill.triggers.map((t, idx) => (
                      <span
                        key={`${t.trigger_type}-${idx}`}
                        className={styles.chip}
                        style={chipStyle("semantic")}
                      >
                        触发: {t.trigger_type}
                      </span>
                    ))}
                  </div>
                  <div className={styles.stepList}>
                    {skill.steps.map((step, idx) => (
                      <div key={step.action_index} className={styles.stepItem}>
                        <span>
                          第 {step.action_index} 次命中 →{" "}
                          {step.actions.map((a) => a.action_type).join(" + ")}
                        </span>
                        <span style={{ display: "flex", gap: 4 }}>
                          <button
                            type="button"
                            className={styles.btnMini}
                            disabled={idx === 0}
                            onClick={() => void handleReorderStep(skill, idx, idx - 1)}
                          >
                            ↑
                          </button>
                          <button
                            type="button"
                            className={styles.btnMini}
                            disabled={idx === skill.steps.length - 1}
                            onClick={() => void handleReorderStep(skill, idx, idx + 1)}
                          >
                            ↓
                          </button>
                        </span>
                      </div>
                    ))}
                  </div>
                  {skill.steps.length > 1 && (
                    <div style={{ marginTop: 10, display: "flex", justifyContent: "flex-end" }}>
                      <button
                        type="button"
                        className={styles.btnSecondary}
                        disabled={savingId === skill.id}
                        onClick={() => void handleSaveSkillOrder(skill)}
                      >
                        保存步骤顺序
                      </button>
                    </div>
                  )}
                </article>
              ))}
            </div>
          </section>
        )}

        {!loading && activeTab === "catalog" && (
          <section className={styles.panelCard}>
            <div className={styles.panelHeader}>
              <h2 className={styles.panelTitle}>6 类 22 触发器 × 6 类 34 动作能力市场</h2>
              <div style={{ display: "flex", gap: 8 }}>
                <select
                  className={styles.selectInput}
                  value={catalogFilter}
                  onChange={(e) => setCatalogFilter(e.target.value as "all" | "triggers" | "actions")}
                >
                  <option value="all">全部（56 项）</option>
                  <option value="triggers">仅触发器（22）</option>
                  <option value="actions">仅动作（34）</option>
                </select>
                <select
                  className={styles.selectInput}
                  value={categoryFilter}
                  onChange={(e) => setCategoryFilter(e.target.value)}
                >
                  <option value="all">全部分类</option>
                  {allCategories.map((cat) => (
                    <option key={cat} value={cat}>
                      {cat}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {filteredTriggers.length > 0 && (
              <>
                <h3 style={{ fontSize: 13, margin: "0 0 10px", color: "var(--pv-ink-secondary)" }}>
                  触发器 ({filteredTriggers.length})
                </h3>
                <div className={styles.catalogGrid} style={{ marginBottom: 20 }}>
                  {filteredTriggers.map((t) => (
                    <div key={t.id} className={styles.catalogCard}>
                      <div style={{ display: "flex", justifyContent: "space-between", gap: 6, marginBottom: 6 }}>
                        <strong style={{ fontSize: 13 }}>{t.label}</strong>
                        <span className={styles.chip} style={chipStyle(t.category)}>
                          {t.category}
                        </span>
                      </div>
                      <div style={{ fontSize: 11, color: "var(--pv-ink-hint)", marginBottom: 4 }}>
                        {t.id}
                      </div>
                      <div style={{ fontSize: 12, color: "var(--pv-ink-secondary)" }}>
                        {t.description}
                      </div>
                    </div>
                  ))}
                </div>
              </>
            )}

            {filteredActions.length > 0 && (
              <>
                <h3 style={{ fontSize: 13, margin: "0 0 10px", color: "var(--pv-ink-secondary)" }}>
                  动作 ({filteredActions.length})
                </h3>
                <div className={styles.catalogGrid}>
                  {filteredActions.map((a) => (
                    <div key={a.id} className={styles.catalogCard}>
                      <div style={{ display: "flex", justifyContent: "space-between", gap: 6, marginBottom: 6 }}>
                        <strong style={{ fontSize: 13 }}>{a.label}</strong>
                        <span className={styles.chip} style={chipStyle(a.category)}>
                          {a.category}
                        </span>
                      </div>
                      <div style={{ fontSize: 11, color: "var(--pv-ink-hint)", marginBottom: 4 }}>
                        {a.id} {a.async_mock ? "· 异步 Mock" : ""}
                      </div>
                      <div style={{ fontSize: 12, color: "var(--pv-ink-secondary)" }}>
                        {a.description}
                      </div>
                    </div>
                  ))}
                </div>
              </>
            )}
          </section>
        )}

        {!loading && activeTab === "plugins" && (
          <section className={styles.panelCard}>
            <div className={styles.panelHeader}>
              <h2 className={styles.panelTitle}>Webhook / Client / MCP 插件注册表</h2>
              <span className={styles.statusBadge}>默认零网络 Mock · 超时上限 ≤ 3s</span>
            </div>

            <div className={styles.formGrid}>
              <label className={styles.fieldLabel}>
                插件 ID
                <input
                  className={styles.textInput}
                  value={pluginDraft.id}
                  onChange={(e) => setPluginDraft((d) => ({ ...d, id: e.target.value }))}
                />
              </label>
              <label className={styles.fieldLabel}>
                插件类型
                <select
                  className={styles.selectInput}
                  value={pluginDraft.kind}
                  onChange={(e) =>
                    setPluginDraft((d) => ({
                      ...d,
                      kind: e.target.value as "webhook" | "client" | "mcp",
                    }))
                  }
                >
                  <option value="mcp">MCP 工具</option>
                  <option value="webhook">Webhook 回调</option>
                  <option value="client">Client 端侧动作</option>
                </select>
              </label>
              <label className={styles.fieldLabel}>
                插件名称
                <input
                  className={styles.textInput}
                  value={pluginDraft.name}
                  onChange={(e) => setPluginDraft((d) => ({ ...d, name: e.target.value }))}
                />
              </label>
              <label className={styles.fieldLabel}>
                Endpoint 地址
                <input
                  className={styles.textInput}
                  value={pluginDraft.endpoint}
                  onChange={(e) => setPluginDraft((d) => ({ ...d, endpoint: e.target.value }))}
                />
              </label>
              <label className={styles.fieldLabel}>
                超时时间（秒，0.5~30.0）
                <input
                  type="number"
                  step="0.5"
                  min="0.5"
                  max="30"
                  className={styles.textInput}
                  value={pluginDraft.timeout_s}
                  onChange={(e) =>
                    setPluginDraft((d) => ({ ...d, timeout_s: Number(e.target.value) }))
                  }
                />
              </label>
              <label className={styles.fieldLabel}>
                等待垫音（loading_voice）
                <input
                  className={styles.textInput}
                  value={pluginDraft.loading_voice}
                  onChange={(e) =>
                    setPluginDraft((d) => ({ ...d, loading_voice: e.target.value }))
                  }
                />
              </label>
            </div>

            <div style={{ display: "flex", gap: 8, marginBottom: 14 }}>
              <button type="button" className={styles.btnPrimary} onClick={() => void handleSavePlugin()}>
                保存插件到 SQLite
              </button>
              <button
                type="button"
                className={styles.btnSecondary}
                onClick={() => void handleTestPluginMock()}
              >
                执行 Mock 联调
              </button>
            </div>

            {mockTestResult && <pre className={styles.mockResultBox}>{mockTestResult}</pre>}

            <div style={{ marginTop: 18 }}>
              <h3 style={{ fontSize: 13, margin: "0 0 10px", color: "var(--pv-ink-secondary)" }}>
                已保存插件 ({plugins.length})
              </h3>
              {plugins.length === 0 ? (
                <div style={{ fontSize: 12, color: "var(--pv-ink-muted)" }}>暂无已保存插件</div>
              ) : (
                <div className={styles.skillGrid}>
                  {plugins.map((p) => (
                    <div key={p.id} className={styles.catalogCard}>
                      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
                        <strong>{p.name}</strong>
                        <span className={styles.chip} style={chipStyle("tool_call")}>
                          {p.kind}
                        </span>
                      </div>
                      <div style={{ fontSize: 12, color: "var(--pv-ink-secondary)" }}>{p.endpoint}</div>
                      <div style={{ fontSize: 11, color: "var(--pv-ink-hint)", marginTop: 4 }}>
                        timeout={p.timeout_s}s · loading_voice={p.loading_voice || "未配置"}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </section>
        )}

        {!loading && activeTab === "presets" && (
          <section className={styles.panelCard}>
            <div className={styles.panelHeader}>
              <h2 className={styles.panelTitle}>模块化对话预设（conversation_presets）</h2>
              <span className={styles.statusBadge}>渲染进主脑静态头 ≤ 1,200 字</span>
            </div>
            <div className={styles.presetGrid}>
              {CONVERSATION_PRESETS.map((preset) => {
                const active = Boolean(enabledPresets[preset.id]);
                return (
                  <div
                    key={preset.id}
                    className={`${styles.presetCard} ${active ? styles.presetCardActive : ""}`}
                  >
                    <div>
                      <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 4 }}>
                        {preset.title}
                      </div>
                      <div style={{ fontSize: 12, color: "var(--pv-ink-secondary)" }}>
                        {preset.desc}
                      </div>
                      <div style={{ fontSize: 11, color: "var(--pv-ink-hint)", marginTop: 6 }}>
                        id: {preset.id}
                      </div>
                    </div>
                    <button
                      type="button"
                      className={active ? styles.btnPrimary : styles.btnSecondary}
                      onClick={() =>
                        setEnabledPresets((prev) => ({
                          ...prev,
                          [preset.id]: !prev[preset.id],
                        }))
                      }
                    >
                      {active ? "已开启" : "未开启"}
                    </button>
                  </div>
                );
              })}
            </div>
          </section>
        )}
      </main>
    </div>
    </ConsoleShell>
  );
}
