"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  buildCompiledPromptPreview,
  buildOpeningAuditionRequest,
  checkPromptBudget,
  clampAdvancedVoiceConfig,
  evaluateAgentReadiness,
  serializeAgentSavePayload,
  togglePresetSelection,
} from "@/lib/inquiry-v2/agent-workbench-helpers";
import type {
  AgentRecordOut,
  EvalBoundaryEvent,
  EvalBoundaryState,
  EvalScriptItem,
} from "@/lib/inquiry-v2/driver-client";

import { ConsoleShell } from "../../console-shell";
import styles from "./editor.module.css";

type EditorTab = "basic" | "skills" | "knowledge" | "analysis" | "flow" | "advanced";

const TABS: Array<{ id: EditorTab; label: string }> = [
  { id: "basic", label: "基础" },
  { id: "skills", label: "技能" },
  { id: "knowledge", label: "知识" },
  { id: "analysis", label: "分析" },
  { id: "flow", label: "流程" },
  { id: "advanced", label: "高级" },
];

const PRESET_OPTIONS = [
  { id: "noise_guard", label: "杂音/听不清安抚" },
  { id: "repeat_guard", label: "防重复提问" },
  { id: "wechat_handoff", label: "引导加微信" },
  { id: "price_anchor", label: "直接报预算锚点" },
  { id: "short_turn", label: "口语短句两句内" },
];

const SKILL_OPTIONS = [
  { id: "skill_wechat_handoff", label: "转接微信技能" },
  { id: "skill_callback_schedule", label: "预约回呼技能" },
  { id: "skill_price_probe", label: "阶梯报价追问" },
  { id: "skill_invoice_check", label: "13%专票核验" },
];

const KB_OPTIONS = [
  { id: "workstation_rental_dual", label: "工作站租赁知识库" },
  { id: "plc_replacement", label: "PLC 国产替代知识库" },
  { id: "supplier_faq", label: "供应商常见异议库" },
];

interface DrawerTurn {
  id: string;
  role: "ai" | "customer" | "system";
  text: string;
}

export default function AgentEditorPage() {
  const params = useParams<{ agentId: string }>();
  const agentId = typeof params?.agentId === "string" ? params.agentId : "";

  const [agent, setAgent] = useState<AgentRecordOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [activeTab, setActiveTab] = useState<EditorTab>("basic");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [customSkillInput, setCustomSkillInput] = useState("");
  const [customKbInput, setCustomKbInput] = useState("");

  // 文本测试抽屉状态
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [scripts, setScripts] = useState<EvalScriptItem[]>([]);
  const [selectedScriptName, setSelectedScriptName] = useState("");
  const [selectedModel, setSelectedModel] = useState("deepseek-chat");
  const [testRunning, setTestRunning] = useState(false);
  const [drawerTurns, setDrawerTurns] = useState<DrawerTurn[]>([]);
  const [customTurnInput, setCustomTurnInput] = useState("");
  const [boundaryState, setBoundaryState] = useState<Partial<EvalBoundaryState>>({
    silence_hits: 0,
  });

  // 开场白一键试听状态（W1 Day 1）
  const [auditionVars, setAuditionVars] = useState<{ supplier_short: string; contact_name: string }>({
    supplier_short: "",
    contact_name: "",
  });
  const [auditionLoading, setAuditionLoading] = useState(false);
  const [auditionPlaying, setAuditionPlaying] = useState(false);
  const [auditionPreviewText, setAuditionPreviewText] = useState("");
  const [auditionLatencyMs, setAuditionLatencyMs] = useState<number | null>(null);
  const [auditionError, setAuditionError] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const loadAgent = useCallback(async () => {
    if (!agentId) return;
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch(`/api/inquiry-v2/agents/${encodeURIComponent(agentId)}`, {
        cache: "no-store",
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false || !data.agent) {
        throw new Error(data.detail || data.error || "加载智能体失败");
      }
      setAgent(data.agent as AgentRecordOut);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [agentId]);

  useEffect(() => {
    void loadAgent();
  }, [loadAgent]);

  // 组件卸载时清理试听音频，避免离开页面后声音继续播放。
  useEffect(() => {
    return () => {
      const current = audioRef.current;
      if (current) {
        current.onended = null;
        current.onerror = null;
        current.pause();
        current.src = "";
        audioRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    if (!drawerOpen || scripts.length > 0) return;
    void (async () => {
      try {
        const resp = await fetch("/api/inquiry-v2/eval?limit=12", { cache: "no-store" });
        const data = await resp.json();
        if (resp.ok && Array.isArray(data.scripts)) {
          setScripts(data.scripts as EvalScriptItem[]);
          if (data.scripts.length > 0) {
            setSelectedScriptName(data.scripts[0].name);
          }
        }
      } catch {
        // Ignore script preload errors in drawer; user can still type turns manually.
      }
    })();
  }, [drawerOpen, scripts.length]);

  const promptBudget = useMemo(
    () => checkPromptBudget(agent?.system_prompt ?? ""),
    [agent?.system_prompt],
  );

  const readiness = useMemo(
    () =>
      evaluateAgentReadiness({
        name: agent?.name,
        opening_template: agent?.opening_template,
        system_prompt: agent?.system_prompt,
      }),
    [agent?.name, agent?.opening_template, agent?.system_prompt],
  );

  const compiledPreview = useMemo(
    () =>
      buildCompiledPromptPreview({
        name: agent?.name,
        direction: agent?.direction,
        opening_template: agent?.opening_template,
        system_prompt: agent?.system_prompt,
        conversation_presets: agent?.conversation_presets,
        skill_ids: agent?.skill_ids,
        kb_ids: agent?.kb_ids,
      }),
    [agent],
  );

  const clampedVoice = useMemo(
    () => clampAdvancedVoiceConfig(agent?.advanced_voice),
    [agent?.advanced_voice],
  );

  const updateAgentField = <K extends keyof AgentRecordOut>(key: K, value: AgentRecordOut[K]) => {
    setAgent((prev) => (prev ? { ...prev, [key]: value } : prev));
  };

  const updateAdvancedVoice = (patch: Record<string, unknown>) => {
    setAgent((prev) => {
      if (!prev) return prev;
      const merged = { ...prev.advanced_voice, ...patch };
      const clamped = clampAdvancedVoiceConfig(merged);
      return {
        ...prev,
        advanced_voice: {
          ...merged,
          ...clamped,
        },
      };
    });
  };

  const updateTaskSpecField = (key: string, value: unknown) => {
    setAgent((prev) => {
      if (!prev) return prev;
      return {
        ...prev,
        task_spec: {
          ...(prev.task_spec ?? {}),
          [key]: value,
        },
      };
    });
  };

  const handleSave = async (): Promise<boolean> => {
    if (!agent) return false;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const resp = await fetch(`/api/inquiry-v2/agents/${encodeURIComponent(agent.agent_id)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: serializeAgentSavePayload(agent),
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false || !data.agent) {
        throw new Error(data.detail || data.error || "保存失败");
      }
      setAgent(data.agent as AgentRecordOut);
      setNotice("已保存草稿配置");
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      return false;
    } finally {
      setSaving(false);
    }
  };

  const handlePublish = async () => {
    if (!agent) return;
    setPublishing(true);
    setError(null);
    setNotice(null);
    try {
      // Persist latest edits first so publish checks reflect current editor state.
      const saveResp = await fetch(
        `/api/inquiry-v2/agents/${encodeURIComponent(agent.agent_id)}`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ agent }),
        },
      );
      const saveData = await saveResp.json();
      if (!saveResp.ok || saveData.ok === false) {
        throw new Error(saveData.detail || saveData.error || "保存失败");
      }

      const resp = await fetch(`/api/inquiry-v2/agents/${encodeURIComponent(agent.agent_id)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "publish" }),
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false) {
        if (data.error === "opening_template_required") {
          throw new Error("发布失败：开场白模板不能为空（opening_template_required），请在「基础」Tab 填写开场白后重试。");
        }
        throw new Error(data.detail || data.error || "发布失败");
      }
      setAgent(data.agent as AgentRecordOut);
      setNotice("智能体已发布上线");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setPublishing(false);
    }
  };

  const runTextCompare = async (overrideTurns?: string[]) => {
    if (!agent) return;
    setTestRunning(true);
    setError(null);
    try {
      const promptText = [
        agent.opening_template ? `开场白: ${agent.opening_template}` : "",
        agent.system_prompt || "",
      ]
        .filter(Boolean)
        .join("\n");

      const resp = await fetch("/api/inquiry-v2/eval", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "compare",
          prompts: [
            {
              id: agent.agent_id,
              label: agent.name || "当前草稿",
              system_prompt: promptText || "礼貌简洁完成询价。",
            },
          ],
          models: [selectedModel],
          script_name: overrideTurns ? undefined : selectedScriptName || undefined,
          script_turns: overrideTurns,
          save: false,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false) {
        throw new Error(data.detail || data.error || "文本测试执行失败");
      }
      const firstCell = data.result?.cells?.[0];
      const nextTurns: DrawerTurn[] = [];
      if (agent.opening_template) {
        nextTurns.push({
          id: `open-${Date.now()}`,
          role: "ai",
          text: agent.opening_template,
        });
      }
      const transcript = Array.isArray(firstCell?.transcript) ? firstCell.transcript : [];
      transcript.forEach((item: Record<string, unknown>, idx: number) => {
        const speaker = String(item.speaker ?? item.role ?? "").toLowerCase();
        const text = String(item.text ?? item.content ?? "");
        if (!text) return;
        nextTurns.push({
          id: `turn-${Date.now()}-${idx}`,
          role: speaker === "customer" || speaker === "user" ? "customer" : "ai",
          text,
        });
      });
      if (nextTurns.length === 0) {
        nextTurns.push({
          id: `empty-${Date.now()}`,
          role: "system",
          text: "已完成测试请求，未返回对话轮次。",
        });
      }
      setDrawerTurns(nextTurns);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setTestRunning(false);
    }
  };

  const runBoundaryTest = async (event: EvalBoundaryEvent) => {
    setTestRunning(true);
    try {
      const resp = await fetch("/api/inquiry-v2/eval", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "boundary",
          event,
          state: boundaryState,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false) {
        throw new Error(data.detail || data.error || "边界测试失败");
      }
      if (data.state) {
        setBoundaryState(data.state as Partial<EvalBoundaryState>);
      }
      const labelMap: Record<EvalBoundaryEvent, string> = {
        no_response: "无回应[测试]",
        noise: "杂音[测试]",
        hangup: "挂断[测试]",
      };
      const stepRes = data.result as {
        canned_reply?: string | null;
        attention_note?: string | null;
        action?: string;
        should_hangup?: boolean;
      } | undefined;
      const aiText = stepRes?.canned_reply || stepRes?.attention_note || null;
      setDrawerTurns((prev) => [
        ...prev,
        {
          id: `ev-${Date.now()}`,
          role: "system",
          text: `触发边界事件：${labelMap[event]}${stepRes?.should_hangup ? "（触发挂断）" : ""}`,
        },
        ...(aiText ? [{ id: `rep-${Date.now()}`, role: "ai" as const, text: String(aiText) }] : []),
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setTestRunning(false);
    }
  };

  const handleSendCustomTurn = () => {
    const trimmed = customTurnInput.trim();
    if (!trimmed) return;
    setCustomTurnInput("");
    void runTextCompare([trimmed]);
  };

  // 停止并释放当前试听音频（分离事件回调后再清 src，避免残留 onerror 误报）。
  const stopAuditionAudio = useCallback(() => {
    const current = audioRef.current;
    if (current) {
      current.onended = null;
      current.onerror = null;
      current.pause();
      current.src = "";
      audioRef.current = null;
    }
    setAuditionPlaying(false);
  }, []);

  // 开场白一键试听：先停上一段音频（防双击叠音），再经唯一渲染入口合成播放。
  const handleAuditionOpening = useCallback(async () => {
    if (!agent) return;
    stopAuditionAudio();
    setAuditionError(null);
    const request = buildOpeningAuditionRequest({
      opening_template: agent.opening_template ?? "",
      variables: { ...auditionVars },
      tts_voice: agent.advanced_voice?.tts_voice,
      speed: clampedVoice.tts_speed,
    });
    if (!request) {
      setAuditionError("请先填写开场白模板，再进行一键试听。");
      return;
    }
    setAuditionLoading(true);
    try {
      const resp = await fetch("/api/inquiry-v2/voice/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(request),
      });
      const data = (await resp.json().catch(() => null)) as {
        ok?: boolean;
        error?: string;
        detail?: string;
        audio_base64?: string;
        audio_mime?: string;
        rendered_text?: string;
        tts_latency_ms?: number;
      } | null;
      if (!resp.ok || !data?.ok) {
        const detail = data?.detail ? `：${data.detail}` : "";
        throw new Error(`${data?.error || `试听请求失败（HTTP ${resp.status}）`}${detail}`);
      }
      setAuditionPreviewText(String(data.rendered_text ?? ""));
      const latency = Number(data.tts_latency_ms);
      setAuditionLatencyMs(Number.isFinite(latency) ? latency : null);
      const audio = new Audio(`data:${data.audio_mime || "audio/mp3"};base64,${data.audio_base64}`);
      audioRef.current = audio;
      audio.onended = () => {
        if (audioRef.current === audio) {
          stopAuditionAudio();
        }
      };
      audio.onerror = () => {
        if (audioRef.current === audio) {
          stopAuditionAudio();
          setAuditionError("试听音频播放失败，请重试。");
        }
      };
      setAuditionPlaying(true);
      await audio.play();
    } catch (err) {
      stopAuditionAudio();
      setAuditionError(err instanceof Error ? err.message : String(err));
    } finally {
      setAuditionLoading(false);
    }
  }, [agent, auditionVars, clampedVoice.tts_speed, stopAuditionAudio]);

  return (
    <ConsoleShell title="智能体三栏工作台">
      <div className={styles.editorRoot}>
        <header className={styles.topBar}>
          <div className={styles.topLeft}>
            <Link href="/consult-v2/agents" className={styles.backLink}>
              ← 返回列表
            </Link>
            <input
              type="text"
              className={styles.nameInput}
              aria-label="智能体名称"
              value={agent?.name ?? ""}
              onChange={(e) => updateAgentField("name", e.target.value)}
              disabled={loading || !agent}
            />
            <span
              className={`${styles.statusBadge} ${
                agent?.status === "published" ? styles.statusPublished : styles.statusDraft
              }`}
            >
              {agent?.status === "published" ? "已发布" : "草稿"}
            </span>
          </div>
          <div className={styles.topRight}>
            <button
              type="button"
              className={styles.btnSecondary}
              onClick={() => void handleSave()}
              disabled={loading || saving || !agent}
            >
              {saving ? "保存中..." : "保存"}
            </button>
            <button
              type="button"
              className={styles.btnAi}
              onClick={() => setDrawerOpen(true)}
              disabled={loading || !agent}
            >
              文本测试
            </button>
            <Link
              href={`/consult-v2/phone?agent_id=${encodeURIComponent(agentId)}`}
              className={styles.btnSecondary}
            >
              语音测试
            </Link>
            <button
              type="button"
              className={styles.btnPrimary}
              onClick={() => void handlePublish()}
              disabled={loading || publishing || !agent}
            >
              {publishing ? "发布中..." : "发布"}
            </button>
          </div>
        </header>

        {error && (
          <div className={styles.bannerError} role="alert">
            <span>{error}</span>
            <button type="button" className={styles.btnSecondary} onClick={() => setError(null)}>
              关闭
            </button>
          </div>
        )}
        {notice && <div className={styles.bannerSuccess}>{notice}</div>}

        <nav className={styles.tabBar} aria-label="智能体配置分栏">
          {TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              className={`${styles.tabBtn} ${activeTab === tab.id ? styles.tabBtnActive : ""}`}
              onClick={() => setActiveTab(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </nav>

        {loading || !agent ? (
          <div className={styles.colCard}>正在加载智能体配置...</div>
        ) : (
          <div className={styles.threeCols}>
            {/* 左栏：当前 Tab 配置 */}
            <section className={styles.colCard}>
              <h2 className={styles.colTitle}>
                <span>{TABS.find((t) => t.id === activeTab)?.label}配置</span>
              </h2>

              {activeTab === "basic" && (
                <>
                  <div className={styles.field}>
                    <label className={styles.label} htmlFor="agent-direction">
                      通话方向
                    </label>
                    <select
                      id="agent-direction"
                      className={styles.select}
                      value={agent.direction}
                      onChange={(e) =>
                        updateAgentField(
                          "direction",
                          e.target.value === "inbound" ? "inbound" : "outbound",
                        )
                      }
                    >
                      <option value="outbound">呼出 (Outbound)</option>
                      <option value="inbound">呼入 (Inbound)</option>
                    </select>
                  </div>

                  <div className={styles.field}>
                    <label className={styles.label} htmlFor="agent-opening">
                      开场白模板（发布必填）
                    </label>
                    <textarea
                      id="agent-opening"
                      rows={3}
                      className={styles.textarea}
                      placeholder="例如：您好，我们这边想采购几台工作站，方便报个含税价吗？"
                      value={agent.opening_template}
                      onChange={(e) => updateAgentField("opening_template", e.target.value)}
                    />
                  </div>

                  <div className={styles.field}>
                    <span className={styles.label}>开场白一键试听（试听变量留空由后端智能兜底）</span>
                    <div className={styles.auditionVarRow}>
                      <label className={styles.auditionVarItem}>
                        <span>供应商简称</span>
                        <input
                          type="text"
                          className={styles.input}
                          value={auditionVars.supplier_short}
                          onChange={(e) =>
                            setAuditionVars((prev) => ({ ...prev, supplier_short: e.target.value }))
                          }
                          placeholder="留空则智能兜底"
                        />
                      </label>
                      <label className={styles.auditionVarItem}>
                        <span>联系人姓氏</span>
                        <input
                          type="text"
                          className={styles.input}
                          value={auditionVars.contact_name}
                          onChange={(e) =>
                            setAuditionVars((prev) => ({ ...prev, contact_name: e.target.value }))
                          }
                          placeholder="留空则智能兜底"
                        />
                      </label>
                    </div>
                    {auditionPreviewText && (
                      <pre className={styles.auditionPreview}>试听文本：{auditionPreviewText}</pre>
                    )}
                    <div className={styles.auditionControls}>
                      <button
                        type="button"
                        className={styles.btnPrimary}
                        disabled={auditionLoading || !agent}
                        onClick={() => void handleAuditionOpening()}
                      >
                        {auditionLoading ? "合成中..." : "一键试听"}
                      </button>
                      {auditionPlaying && (
                        <button
                          type="button"
                          className={styles.btnSecondary}
                          onClick={stopAuditionAudio}
                        >
                          停止播放
                        </button>
                      )}
                      {auditionLatencyMs !== null && (
                        <span className={styles.auditionLatency}>
                          TTS 延迟 {auditionLatencyMs} ms
                        </span>
                      )}
                    </div>
                    {auditionError && (
                      <div className={styles.auditionError} role="alert">
                        {auditionError}
                      </div>
                    )}
                  </div>

                  <div className={styles.field}>
                    <div className={styles.labelRow}>
                      <label className={styles.label} htmlFor="agent-prompt">
                        静态系统提示词（上限 1,200 字）
                      </label>
                      <span className={promptBudget.ok ? styles.budgetOk : styles.budgetOver}>
                        {promptBudget.chars} / {promptBudget.maxChars} 字
                        {!promptBudget.ok ? `（超出 ${promptBudget.overBy}）` : ""}
                      </span>
                    </div>
                    <textarea
                      id="agent-prompt"
                      rows={8}
                      className={styles.textarea}
                      placeholder="输入精炼人设与核心询问目标，建议保持口语化、不超过 1,200 字。"
                      value={agent.system_prompt}
                      onChange={(e) => updateAgentField("system_prompt", e.target.value)}
                    />
                  </div>

                  <div className={styles.field}>
                    <span className={styles.label}>对话预设（模块化开关）</span>
                    <div className={styles.chipGrid}>
                      {PRESET_OPTIONS.map((preset) => {
                        const active = agent.conversation_presets.includes(preset.id);
                        return (
                          <button
                            key={preset.id}
                            type="button"
                            className={`${styles.toggleChip} ${
                              active ? styles.toggleChipActive : ""
                            }`}
                            onClick={() =>
                              updateAgentField(
                                "conversation_presets",
                                togglePresetSelection(agent.conversation_presets, preset.id),
                              )
                            }
                          >
                            {preset.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  <div className={styles.inlineRow}>
                    <div className={styles.field} style={{ flex: 1 }}>
                      <label className={styles.label} htmlFor="agent-asr">
                        ASR 引擎
                      </label>
                      <select
                        id="agent-asr"
                        className={styles.select}
                        value={agent.advanced_voice?.asr_provider || "qwen"}
                        onChange={(e) => updateAdvancedVoice({ asr_provider: e.target.value })}
                      >
                        <option value="qwen">Qwen Streaming</option>
                        <option value="tencent_8k">Tencent 8k</option>
                        <option value="funasr">FunASR</option>
                      </select>
                    </div>
                    <div className={styles.field} style={{ flex: 1 }}>
                      <label className={styles.label} htmlFor="agent-tts-voice">
                        TTS 音色
                      </label>
                      <input
                        id="agent-tts-voice"
                        type="text"
                        className={styles.input}
                        value={agent.advanced_voice?.tts_voice || ""}
                        onChange={(e) => updateAdvancedVoice({ tts_voice: e.target.value })}
                        placeholder="female-shaonv"
                      />
                    </div>
                  </div>
                </>
              )}

              {activeTab === "skills" && (
                <>
                  <div className={styles.field}>
                    <span className={styles.label}>已挂载技能（点击切换）</span>
                    <div className={styles.chipGrid}>
                      {SKILL_OPTIONS.map((skill) => {
                        const active = agent.skill_ids.includes(skill.id);
                        return (
                          <button
                            key={skill.id}
                            type="button"
                            className={`${styles.toggleChip} ${
                              active ? styles.toggleChipActive : ""
                            }`}
                            onClick={() =>
                              updateAgentField(
                                "skill_ids",
                                togglePresetSelection(agent.skill_ids, skill.id),
                              )
                            }
                          >
                            {skill.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                  <div className={styles.inlineRow}>
                    <input
                      type="text"
                      className={styles.input}
                      placeholder="输入自定义技能 ID..."
                      value={customSkillInput}
                      onChange={(e) => setCustomSkillInput(e.target.value)}
                    />
                    <button
                      type="button"
                      className={styles.btnSecondary}
                      onClick={() => {
                        const v = customSkillInput.trim();
                        if (!v) return;
                        updateAgentField("skill_ids", togglePresetSelection(agent.skill_ids, v));
                        setCustomSkillInput("");
                      }}
                    >
                      添加
                    </button>
                  </div>
                </>
              )}

              {activeTab === "knowledge" && (
                <>
                  <div className={styles.field}>
                    <span className={styles.label}>知识库与场景档案绑定</span>
                    <div className={styles.chipGrid}>
                      {KB_OPTIONS.map((kb) => {
                        const active = agent.kb_ids.includes(kb.id);
                        return (
                          <button
                            key={kb.id}
                            type="button"
                            className={`${styles.toggleChip} ${
                              active ? styles.toggleChipActive : ""
                            }`}
                            onClick={() =>
                              updateAgentField(
                                "kb_ids",
                                togglePresetSelection(agent.kb_ids, kb.id),
                              )
                            }
                          >
                            {kb.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                  <div className={styles.inlineRow}>
                    <input
                      type="text"
                      className={styles.input}
                      placeholder="输入自定义知识库 ID..."
                      value={customKbInput}
                      onChange={(e) => setCustomKbInput(e.target.value)}
                    />
                    <button
                      type="button"
                      className={styles.btnSecondary}
                      onClick={() => {
                        const v = customKbInput.trim();
                        if (!v) return;
                        updateAgentField("kb_ids", togglePresetSelection(agent.kb_ids, v));
                        setCustomKbInput("");
                      }}
                    >
                      绑定
                    </button>
                  </div>
                </>
              )}

              {activeTab === "analysis" && (
                <>
                  <div className={styles.field}>
                    <label className={styles.label} htmlFor="qa-template-select">
                      质检与意向分级模板
                    </label>
                    <select
                      id="qa-template-select"
                      className={styles.select}
                      value={agent.qa_template_id || "default_af_qa"}
                      onChange={(e) => updateAgentField("qa_template_id", e.target.value)}
                    >
                      <option value="default_af_qa">标准 A-F 意向分级（防自嗨）</option>
                      <option value="strict_quote_qa">严格报价核验模板</option>
                      <option value="inbound_triage_qa">呼入分流质检模板</option>
                    </select>
                  </div>
                  <div className={styles.field}>
                    <label className={styles.label} htmlFor="qa-notes">
                      分析关注要点
                    </label>
                    <textarea
                      id="qa-notes"
                      rows={5}
                      className={styles.textarea}
                      placeholder="例如：重点提取含税单价、交期天数、13% 专票与微信联系方式。"
                      value={String(agent.task_spec?.qa_notes ?? "")}
                      onChange={(e) => updateTaskSpecField("qa_notes", e.target.value)}
                    />
                  </div>
                </>
              )}

              {activeTab === "flow" && (
                <>
                  <div className={styles.field}>
                    <label className={styles.label} htmlFor="flow-objective">
                      核心任务目标 (Objective)
                    </label>
                    <input
                      id="flow-objective"
                      type="text"
                      className={styles.input}
                      value={String(agent.task_spec?.objective ?? "")}
                      onChange={(e) => updateTaskSpecField("objective", e.target.value)}
                      placeholder="例如：询问双档工作站月租与押金"
                    />
                  </div>
                  <div className={styles.field}>
                    <label className={styles.label} htmlFor="flow-handoff">
                      流转与转人工规则备注
                    </label>
                    <textarea
                      id="flow-handoff"
                      rows={5}
                      className={styles.textarea}
                      value={String(agent.task_spec?.handoff_notes ?? "")}
                      onChange={(e) => updateTaskSpecField("handoff_notes", e.target.value)}
                      placeholder="例如：对方同意加微信或要求转人工销售时，记录微信号并礼貌收尾。"
                    />
                  </div>
                </>
              )}

              {activeTab === "advanced" && (
                <>
                  <div className={styles.sliderRow}>
                    <div className={styles.labelRow}>
                      <span className={styles.label}>停顿判定窗口 (max_pause_ms: 300–2000ms)</span>
                      <span className={styles.sliderVal}>{clampedVoice.max_pause_ms} ms</span>
                    </div>
                    <input
                      type="range"
                      min={300}
                      max={2000}
                      step={50}
                      className={styles.rangeInput}
                      value={clampedVoice.max_pause_ms}
                      onChange={(e) => updateAdvancedVoice({ max_pause_ms: Number(e.target.value) })}
                    />
                  </div>

                  <div className={styles.sliderRow}>
                    <div className={styles.labelRow}>
                      <span className={styles.label}>打断响应阈值 (interruption_ms: 200–1200ms)</span>
                      <span className={styles.sliderVal}>{clampedVoice.interruption_ms} ms</span>
                    </div>
                    <input
                      type="range"
                      min={200}
                      max={1200}
                      step={50}
                      className={styles.rangeInput}
                      value={clampedVoice.interruption_ms}
                      onChange={(e) =>
                        updateAdvancedVoice({ interruption_ms: Number(e.target.value) })
                      }
                    />
                  </div>

                  <div className={styles.sliderRow}>
                    <div className={styles.labelRow}>
                      <span className={styles.label}>启播防误打断保护 (barge_in_guard_s: 0–5s)</span>
                      <span className={styles.sliderVal}>{clampedVoice.barge_in_guard_s} s</span>
                    </div>
                    <input
                      type="range"
                      min={0}
                      max={5}
                      step={0.1}
                      className={styles.rangeInput}
                      value={clampedVoice.barge_in_guard_s}
                      onChange={(e) =>
                        updateAdvancedVoice({ barge_in_guard_s: Number(e.target.value) })
                      }
                    />
                  </div>

                  <div className={styles.sliderRow}>
                    <div className={styles.labelRow}>
                      <span className={styles.label}>
                        开场前导静音 (opening_lead_silence_s: 0–3s)
                      </span>
                      <span className={styles.sliderVal}>
                        {clampedVoice.opening_lead_silence_s} s
                      </span>
                    </div>
                    <input
                      type="range"
                      min={0}
                      max={3}
                      step={0.1}
                      className={styles.rangeInput}
                      value={clampedVoice.opening_lead_silence_s}
                      onChange={(e) =>
                        updateAdvancedVoice({ opening_lead_silence_s: Number(e.target.value) })
                      }
                    />
                  </div>

                  <div className={styles.sliderRow}>
                    <div className={styles.labelRow}>
                      <span className={styles.label}>语速倍率 (tts_speed: 0.5–2.0)</span>
                      <span className={styles.sliderVal}>{clampedVoice.tts_speed.toFixed(1)}x</span>
                    </div>
                    <input
                      type="range"
                      min={0.5}
                      max={2.0}
                      step={0.1}
                      className={styles.rangeInput}
                      value={clampedVoice.tts_speed}
                      onChange={(e) => updateAdvancedVoice({ tts_speed: Number(e.target.value) })}
                    />
                  </div>
                </>
              )}
            </section>

            {/* 中栏：实时编译提示词预览 */}
            <section className={styles.colCard}>
              <h2 className={styles.colTitle}>
                <span>编译提示词实时预览</span>
                <span className={promptBudget.ok ? styles.budgetOk : styles.budgetOver}>
                  {promptBudget.chars}/1200
                </span>
              </h2>
              <pre className={styles.previewBox}>{compiledPreview}</pre>
            </section>

            {/* 右栏：元信息与发布检查清单 */}
            <aside className={styles.colCard}>
              <h2 className={styles.colTitle}>发布检查清单</h2>
              <div className={styles.checkList}>
                {readiness.checks.map((item) => (
                  <div
                    key={item.key}
                    className={`${styles.checkItem} ${item.ok ? styles.checkOk : styles.checkFail}`}
                  >
                    <strong>
                      {item.ok ? "✓" : "!"} {item.label}
                    </strong>
                    <span>{item.detail}</span>
                  </div>
                ))}
              </div>

              <h2 className={styles.colTitle}>智能体元信息</h2>
              <div className={styles.metaList}>
                <div className={styles.metaRow}>
                  <span>ID</span>
                  <span className={styles.metaVal}>{agent.agent_id}</span>
                </div>
                <div className={styles.metaRow}>
                  <span>来源模板</span>
                  <span className={styles.metaVal}>{agent.source_profile_id || "自定义"}</span>
                </div>
                <div className={styles.metaRow}>
                  <span>质检模板</span>
                  <span className={styles.metaVal}>{agent.qa_template_id || "default"}</span>
                </div>
                <div className={styles.metaRow}>
                  <span>ASR / 音色</span>
                  <span className={styles.metaVal}>
                    {agent.advanced_voice?.asr_provider || "qwen"} /{" "}
                    {agent.advanced_voice?.tts_voice || "默认"}
                  </span>
                </div>
              </div>
            </aside>
          </div>
        )}
      </div>

      {/* 文本测试全高右侧抽屉 */}
      {drawerOpen && (
        <div className={styles.drawerBackdrop} role="dialog" aria-modal="true" aria-label="文本测试抽屉">
          <div className={styles.drawerPanel}>
            <div className={styles.drawerHeader}>
              <div className={styles.inlineRow}>
                <strong>文本测试</strong>
                <select
                  className={styles.select}
                  style={{ width: 150 }}
                  value={selectedModel}
                  onChange={(e) => setSelectedModel(e.target.value)}
                  aria-label="测试模型"
                >
                  <option value="deepseek-chat">deepseek-chat</option>
                  <option value="qwen-plus">qwen-plus</option>
                </select>
                <select
                  className={styles.select}
                  style={{ width: 160 }}
                  value={selectedScriptName}
                  onChange={(e) => setSelectedScriptName(e.target.value)}
                  aria-label="测试剧本"
                >
                  {scripts.length === 0 ? (
                    <option value="">默认对话剧本</option>
                  ) : (
                    scripts.map((s) => (
                      <option key={s.name} value={s.name}>
                        {s.name} ({s.lines_count}轮)
                      </option>
                    ))
                  )}
                </select>
              </div>
              <div className={styles.inlineRow}>
                <button
                  type="button"
                  className={styles.btnPrimary}
                  disabled={testRunning}
                  onClick={() => void runTextCompare()}
                >
                  {testRunning ? "运行中..." : "跑一轮测试"}
                </button>
                <button
                  type="button"
                  className={styles.btnSecondary}
                  onClick={() => setDrawerOpen(false)}
                >
                  关闭
                </button>
              </div>
            </div>

            <div className={styles.drawerBody}>
              {drawerTurns.length === 0 ? (
                <div className={styles.bubbleSystem}>
                  点击右上角「跑一轮测试」，将使用当前未保存的开场白与提示词实时试跑；也可点击下方边界快捷芯片。
                </div>
              ) : (
                drawerTurns.map((turn) => (
                  <div
                    key={turn.id}
                    className={
                      turn.role === "customer"
                        ? styles.bubbleCustomer
                        : turn.role === "system"
                          ? styles.bubbleSystem
                          : styles.bubbleAi
                    }
                  >
                    {turn.text}
                  </div>
                ))
              )}
            </div>

            <div className={styles.drawerFooter}>
              <div className={styles.chipBar}>
                <button
                  type="button"
                  className={styles.boundaryChip}
                  disabled={testRunning}
                  onClick={() => void runBoundaryTest("no_response")}
                >
                  无回应[测试]
                </button>
                <button
                  type="button"
                  className={styles.boundaryChip}
                  disabled={testRunning}
                  onClick={() => void runBoundaryTest("noise")}
                >
                  杂音[测试]
                </button>
                <button
                  type="button"
                  className={styles.boundaryChip}
                  disabled={testRunning}
                  onClick={() => void runBoundaryTest("hangup")}
                >
                  挂断[测试]
                </button>
              </div>
              <div className={styles.inlineRow}>
                <input
                  type="text"
                  className={styles.input}
                  placeholder="输入一句客户回复，测试当前草稿响应..."
                  value={customTurnInput}
                  onChange={(e) => setCustomTurnInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      handleSendCustomTurn();
                    }
                  }}
                />
                <button
                  type="button"
                  className={styles.btnPrimary}
                  disabled={testRunning || !customTurnInput.trim()}
                  onClick={handleSendCustomTurn}
                >
                  发送
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </ConsoleShell>
  );
}
