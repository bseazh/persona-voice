"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import type {
  PluginConfigRecord,
  PromptTemplateOut,
  SkillItemRecord,
} from "@/lib/inquiry-v2/driver-client";
import {
  BUILTIN_VOICE_PRESETS,
  buildToolTabs,
  isBlockedMetadataHost,
  type ToolTabDescriptor,
} from "@/lib/inquiry-v2/s3-helpers";

import { ConsoleShell } from "../../console-shell";
import styles from "../s3.module.css";

type ToolTabId = ToolTabDescriptor["id"];

export default function AgentToolsPage() {
  const [tab, setTab] = useState<ToolTabId>("skills");
  const [skills, setSkills] = useState<SkillItemRecord[]>([]);
  const [plugins, setPlugins] = useState<PluginConfigRecord[]>([]);
  const [templates, setTemplates] = useState<PromptTemplateOut[]>([]);
  const [tplName, setTplName] = useState("");
  const [tplContent, setTplContent] = useState("");
  const [httpUrl, setHttpUrl] = useState("https://mock.local/api/quote");
  const [httpResult, setHttpResult] = useState<string | null>(null);
  const [voicePlayingId, setVoicePlayingId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    try {
      const [skillsRes, pluginsRes, kbRes] = await Promise.all([
        fetch("/api/inquiry-v2/skills", { cache: "no-store" }),
        fetch("/api/inquiry-v2/plugins", { cache: "no-store" }),
        fetch("/api/inquiry-v2/knowledge?view=templates", { cache: "no-store" }),
      ]);
      const skillsData = await skillsRes.json();
      const pluginsData = await pluginsRes.json();
      const tplData = await kbRes.json();

      const persisted: SkillItemRecord[] = Array.isArray(skillsData?.items)
        ? skillsData.items.map((r: { spec: SkillItemRecord }) => r.spec)
        : [];
      setSkills(persisted.length > 0 ? persisted : (skillsData?.default_skills ?? []));
      setPlugins(pluginsData?.plugins ?? []);
      setTemplates(tplData?.templates ?? []);
    } catch (err) {
      setError(String(err));
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const tabs = buildToolTabs({
    skills: skills.length,
    plugins: plugins.length,
    templates: templates.length,
    voices: BUILTIN_VOICE_PRESETS.length,
    httpCalls: 1,
  });

  const handleSaveTemplate = async () => {
    if (!tplName.trim() || !tplContent.trim()) return;
    setError(null);
    const res = await fetch("/api/inquiry-v2/knowledge", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action: "template_save",
        name: tplName.trim(),
        content: tplContent.trim(),
      }),
    });
    const data = await res.json();
    if (data?.ok) {
      setTplName("");
      setTplContent("");
      setNotice("提示词模板已保存");
      await loadAll();
    } else {
      setError(data?.detail || data?.error || "保存模板失败");
    }
  };

  const handleDeleteTemplate = async (templateId: string) => {
    const res = await fetch("/api/inquiry-v2/knowledge", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "template_delete", template_id: templateId }),
    });
    const data = await res.json();
    if (data?.ok) {
      await loadAll();
    }
  };

  const handleMockVoice = (voiceId: string, name: string) => {
    setVoicePlayingId(voiceId);
    setNotice(`离线 Mock 试听完成：${name}（无 Key 安全降级）`);
  };

  const handleTestHttpMock = () => {
    setError(null);
    if (isBlockedMetadataHost(httpUrl)) {
      setHttpResult(null);
      setError("安全拦截：禁止向内网元信息地址（如 169.254.169.254）发起请求");
      return;
    }
    setHttpResult(
      JSON.stringify(
        {
          mock: true,
          url: httpUrl,
          status: 200,
          data: { stock: "现货 2 台", unit_price: 1850, invoice: "13%专票" },
        },
        null,
        2,
      ),
    );
  };

  return (
    <ConsoleShell>
      <div className={styles.container}>
        <header className={styles.header}>
          <div>
            <h1 className={styles.title}>组件库（5 Tab）</h1>
            <p className={styles.subtitle}>
              统一复用 P2 技能市场、插件/MCP，并补全提示词模板、音色试听与 HTTP 数据调用
            </p>
          </div>
          <Link href="/consult-v2/skills" className={styles.btn}>
            打开 22×34 技能编排台 →
          </Link>
        </header>

        <div className={styles.tabBar} role="tablist" aria-label="组件库">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              className={`${styles.tabBtn} ${tab === t.id ? styles.tabBtnActive : ""}`}
              onClick={() => setTab(t.id)}
            >
              <span>{t.label}</span>
              <span className={styles.tabCount}>{t.count}</span>
            </button>
          ))}
        </div>

        {notice ? <div className={styles.notice}>{notice}</div> : null}
        {error ? <div className={styles.error}>{error}</div> : null}

        {tab === "skills" && (
          <section className={styles.card}>
            <h2 className={styles.cardTitle}>已加载技能模板（{skills.length}）</h2>
            <div className={styles.gridCards}>
              {skills.map((s) => (
                <div key={s.id} className={styles.chunkBox}>
                  <div className={styles.row} style={{ justifyContent: "space-between", marginBottom: 4 }}>
                    <strong>{s.name}</strong>
                    <span className={`${styles.badge} ${s.enabled ? styles.badgeOk : ""}`}>
                      {s.enabled ? "已启用" : "停用"}
                    </span>
                  </div>
                  <div>{s.description || `触发器 ${s.triggers.length} 项 · 步骤 ${s.steps.length} 步`}</div>
                </div>
              ))}
            </div>
          </section>
        )}

        {tab === "plugins" && (
          <section className={styles.card}>
            <h2 className={styles.cardTitle}>插件与 MCP 注册表（{plugins.length}）</h2>
            {plugins.length === 0 ? (
              <div className={styles.empty}>暂无自定义插件，可前往技能编排台新建。</div>
            ) : (
              <div className={styles.gridCards}>
                {plugins.map((p) => (
                  <div key={p.id} className={styles.chunkBox}>
                    <strong>{p.name}</strong>
                    <div className={styles.row} style={{ marginTop: 4 }}>
                      <span className={`${styles.badge} ${styles.badgePrimary}`}>{p.kind}</span>
                      <span>{p.method}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        )}

        {tab === "templates" && (
          <section className={styles.card}>
            <h2 className={styles.cardTitle}>提示词模板库（{templates.length}）</h2>
            <input
              className={styles.input}
              placeholder="模板名称"
              value={tplName}
              onChange={(e) => setTplName(e.target.value)}
            />
            <textarea
              className={styles.textarea}
              placeholder="模板内容（建议 ≤ 1,200 字，口语简洁）"
              value={tplContent}
              onChange={(e) => setTplContent(e.target.value)}
            />
            <div className={styles.row}>
              <button type="button" className={`${styles.btn} ${styles.btnPrimary}`} onClick={handleSaveTemplate}>
                保存模板
              </button>
            </div>
            {templates.length === 0 ? (
              <div className={styles.empty}>暂无提示词模板</div>
            ) : (
              <div className={styles.gridCards}>
                {templates.map((tpl) => (
                  <div key={tpl.template_id} className={styles.chunkBox}>
                    <div className={styles.row} style={{ justifyContent: "space-between", marginBottom: 4 }}>
                      <strong>{tpl.name}</strong>
                      <button
                        type="button"
                        className={`${styles.btn} ${styles.btnDanger}`}
                        onClick={() => handleDeleteTemplate(tpl.template_id)}
                      >
                        删除
                      </button>
                    </div>
                    <div>{tpl.content}</div>
                  </div>
                ))}
              </div>
            )}
          </section>
        )}

        {tab === "voices" && (
          <section className={styles.card}>
            <h2 className={styles.cardTitle}>音色库（MiniMax / 千问 / 自研 · 支持离线 Mock 试听）</h2>
            <div className={styles.gridCards}>
              {BUILTIN_VOICE_PRESETS.map((v) => (
                <div key={v.id} className={styles.chunkBox}>
                  <div className={styles.row} style={{ justifyContent: "space-between", marginBottom: 6 }}>
                    <strong>{v.name}</strong>
                    <span className={`${styles.badge} ${styles.badgePrimary}`}>{v.provider}</span>
                  </div>
                  <div style={{ marginBottom: 8 }}>{v.sampleText}</div>
                  <button
                    type="button"
                    className={`${styles.btn} ${voicePlayingId === v.id ? styles.btnPrimary : ""}`}
                    onClick={() => handleMockVoice(v.id, v.name)}
                  >
                    {voicePlayingId === v.id ? "✓ 已试听 (Mock)" : "试听 (Mock)"}
                  </button>
                </div>
              ))}
            </div>
          </section>
        )}

        {tab === "http" && (
          <section className={styles.card}>
            <h2 className={styles.cardTitle}>数据调用 HTTP Function（默认拦截内网元信息 IP，离线 Mock 联调）</h2>
            <div className={styles.row}>
              <input
                className={styles.input}
                style={{ flex: 1, minWidth: 240 }}
                value={httpUrl}
                onChange={(e) => setHttpUrl(e.target.value)}
                placeholder="https://example.com/api/query"
              />
              <button type="button" className={`${styles.btn} ${styles.btnPrimary}`} onClick={handleTestHttpMock}>
                Mock 测试调用
              </button>
            </div>
            {httpResult ? (
              <pre className={styles.chunkBox} style={{ margin: 0, overflowX: "auto" }}>
                {httpResult}
              </pre>
            ) : null}
          </section>
        )}
      </div>
    </ConsoleShell>
  );
}
