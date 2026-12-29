"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  assembleRunResultFromCell,
  buildBadCaseRunPayload,
  buildOpeningAuditionRequest,
  checkPromptBudget,
  clampAdvancedVoiceConfig,
  describeRegressionOutcome,
  formatTriageCardView,
  normalizeExpectationsInput,
  serializeAgentSavePayload,
  togglePresetSelection,
} from "@/lib/inquiry-v2/agent-workbench-helpers";
import type {
  AgentRecordOut,
  EvalBoundaryEvent,
  EvalBoundaryState,
  EvalRegressionOut,
  EvalRunDiffOut,
  EvalScriptItem,
  EvalScriptRecordOut,
  TriageSuggestionOut,
} from "@/lib/inquiry-v2/driver-client";

import { ConsoleShell } from "../../console-shell";
import LiveVoiceTestDrawer from "@/components/consult-v2/LiveVoiceTestDrawer";
import {
  buildVoiceBadCaseSavePayload,
  summarizeBatchReplayResults,
  type BatchReplayItemResult,
  type VoiceTranscriptTurn,
} from "@/components/consult-v2/voice-test-helpers";
import styles from "./editor.module.css";

type RightTab = "text" | "voice";

const PRESET_OPTIONS = [
  { id: "noise_guard", label: "杂音/听不清安抚" },
  { id: "repeat_guard", label: "防重复提问" },
  { id: "wechat_handoff", label: "引导加微信" },
  { id: "price_anchor", label: "直接报预算锚点" },
  { id: "short_turn", label: "口语短句两句内" },
];

interface DrawerTurn {
  id: string;
  role: "ai" | "customer" | "system";
  text: string;
}

// diff 预期/实际值的紧凑展示：null/空 → 「—」，对象 JSON 化，其余原样。
const formatDiffValue = (value: unknown): string => {
  if (value === null || value === undefined) return "—";
  if (typeof value === "object") {
    try {
      return JSON.stringify(value);
    } catch {
      return String(value);
    }
  }
  const s = String(value);
  return s.trim() ? s : "—";
};

export default function AgentEditorPage() {
  const params = useParams<{ agentId: string }>();
  const agentId = typeof params?.agentId === "string" ? params.agentId : "";

  const [agent, setAgent] = useState<AgentRecordOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // 开始语音通话前自动保存左栏最新草稿，保证 LiveKit 编译到的永远是最新开场白与提示词
  const handleAutoSaveBeforeVoiceCall = useCallback(async () => {
    if (!agent) return;
    const saveResp = await fetch(`/api/inquiry-v2/agents/${encodeURIComponent(agentId)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: serializeAgentSavePayload(agent),
    });
    const saveData = (await saveResp.json()) as { agent?: AgentRecordOut; error?: string };
    if (!saveResp.ok || !saveData.agent) {
      throw new Error(saveData.error || "自动保存草稿失败，请先点击「保存」");
    }
    setAgent(saveData.agent);
  }, [agent, agentId]);

  // 右栏测试区 Tab（文字 & 坏案例测试 | 语音对话测试）
  const [rightTab, setRightTab] = useState<RightTab>("text");
  // 语音对话测试内嵌在右栏 voice 页签中，切回 text 页签卸载即自动 teardown 释放麦克风
  const [scripts, setScripts] = useState<EvalScriptItem[]>([]);
  const [selectedScriptName, setSelectedScriptName] = useState("");
  const [selectedModel, setSelectedModel] = useState("deepseek-chat");
  const [testRunning, setTestRunning] = useState(false);
  const [drawerTurns, setDrawerTurns] = useState<DrawerTurn[]>([]);
  const [customTurnInput, setCustomTurnInput] = useState("");
  const [boundaryState, setBoundaryState] = useState<Partial<EvalBoundaryState>>({
    silence_hits: 0,
  });

  // 坏案例复跑 + 方案 B 分诊状态（W1 Day 2）
  const [badcaseScripts, setBadcaseScripts] = useState<EvalScriptRecordOut[]>([]);
  const [selectedBadcaseId, setSelectedBadcaseId] = useState("");
  const [expGradeInput, setExpGradeInput] = useState("");
  const [expMinTurnInput, setExpMinTurnInput] = useState("");
  const [expFieldsInput, setExpFieldsInput] = useState("");
  const [savingExpectations, setSavingExpectations] = useState(false);
  const [pendingUrlScriptId, setPendingUrlScriptId] = useState("");
  const [badcaseRunning, setBadcaseRunning] = useState(false);
  const [badcaseRun, setBadcaseRun] = useState<{
    script_id: string;
    title: string;
    passed: boolean;
    diffs: EvalRunDiffOut[];
    run_result: {
      hung_up_at_turn: number | null;
      qa_grade: string | null;
      extracted_fields: Record<string, unknown>;
    };
    transcript: Array<{ speaker: string; text: string }>;
  } | null>(null);
  const [badcaseError, setBadcaseError] = useState<string | null>(null);
  const [lastTraceTurns, setLastTraceTurns] = useState<Array<Record<string, unknown>>>([]);
  const [triageLoading, setTriageLoading] = useState(false);
  const [triage, setTriage] = useState<TriageSuggestionOut | null>(null);
  const [triageApplying, setTriageApplying] = useState(false);
  const [applyResult, setApplyResult] = useState<{
    version_id: string;
    regression: EvalRegressionOut;
  } | null>(null);
  const [rollingBack, setRollingBack] = useState(false);
  const [triageHint, setTriageHint] = useState<string | null>(null);
  const [batchRunning, setBatchRunning] = useState(false);
  const [batchProgress, setBatchProgress] = useState<{ current: number; total: number } | null>(null);
  const [batchResults, setBatchResults] = useState<BatchReplayItemResult[]>([]);
  // 坏案例请求纪元：换选台词本或发起新请求时自增；在途请求完成后对照纪元，
  // 过期的一律丢弃（绝不把上一轮的结果横幅/错误复活到新选区之下）。
  const badcaseEpochRef = useRef(0);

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
    if (scripts.length > 0) return;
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
        // Ignore script preload errors; user can still type turns manually.
      }
    })();
  }, [scripts.length]);

  // 从 URL 读取 ?script_id=（避免无 Suspense 的 useSearchParams 触发 Next 预渲染报错）。
  useEffect(() => {
    if (typeof window === "undefined") return;
    const raw = new URLSearchParams(window.location.search).get("script_id");
    const trimmed = (raw ?? "").trim();
    if (trimmed) {
      setPendingUrlScriptId(trimmed);
    }
  }, []);

  // 预载已保存的坏案例台词本（eval-scripts SQLite 清单）。
  useEffect(() => {
    if (badcaseScripts.length > 0) return;
    void (async () => {
      try {
        const resp = await fetch("/api/inquiry-v2/eval-scripts?limit=50", { cache: "no-store" });
        const data = await resp.json();
        if (resp.ok && data.ok !== false && Array.isArray(data.scripts)) {
          const loaded = data.scripts as EvalScriptRecordOut[];
          setBadcaseScripts(loaded);
          if (loaded.length > 0) {
            const urlScriptId =
              typeof window !== "undefined"
                ? (new URLSearchParams(window.location.search).get("script_id") ?? "").trim()
                : "";
            const matched = urlScriptId
              ? loaded.find((s) => s.script_id === urlScriptId)
              : undefined;
            setSelectedBadcaseId(String((matched ?? loaded[0]).script_id ?? ""));
            if (matched) {
              setPendingUrlScriptId("");
            }
          }
        }
      } catch {
        // 预载失败不打断页面；点「一键复跑」时再报错。
      }
    })();
  }, [badcaseScripts.length]);

  // URL ?script_id= 存在且坏案例列表就绪后自动选中对应台词本。
  useEffect(() => {
    if (!pendingUrlScriptId || badcaseScripts.length === 0) return;
    const matched = badcaseScripts.find((s) => s.script_id === pendingUrlScriptId);
    if (matched) {
      setSelectedBadcaseId(matched.script_id);
    }
    setPendingUrlScriptId("");
  }, [pendingUrlScriptId, badcaseScripts]);

  const promptBudget = useMemo(
    () => checkPromptBudget(agent?.system_prompt ?? ""),
    [agent?.system_prompt],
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
          throw new Error("发布失败：开场白模板不能为空（opening_template_required），请在左侧填写开场白后重试。");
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

  // ---- 坏案例复跑 + 方案 B 分诊（W1 Day 2）----
  // 错误只落在抽屉本地 badcaseError，不污染页面级 error；采纳/回滚不动编辑器草稿
  // （Review Focus #5：草稿是复跑的唯一输入源，只有用户主动保存才会覆盖服务器配置）。
  const selectedBadcase = useMemo(
    () => badcaseScripts.find((s) => s.script_id === selectedBadcaseId) ?? null,
    [badcaseScripts, selectedBadcaseId],
  );

  useEffect(() => {
    const exp = selectedBadcase?.expectations;
    setExpGradeInput(String(exp?.expected_grade ?? ""));
    setExpMinTurnInput(
      exp?.must_not_hangup_before_turn != null ? String(exp.must_not_hangup_before_turn) : "",
    );
    setExpFieldsInput(
      Array.isArray(exp?.must_extract_fields) ? exp.must_extract_fields.join(", ") : "",
    );
  }, [selectedBadcase]);

  const handleSaveBadcaseExpectations = async () => {
    if (!selectedBadcase) return;
    setSavingExpectations(true);
    setBadcaseError(null);
    try {
      const expectations = normalizeExpectationsInput({
        expected_grade: expGradeInput,
        must_not_hangup_before_turn: expMinTurnInput,
        must_extract_fields_text: expFieldsInput,
      });
      const resp = await fetch("/api/inquiry-v2/eval-scripts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "save",
          script: {
            ...selectedBadcase,
            expectations,
          },
        }),
      });
      const data = (await resp.json()) as {
        ok?: boolean;
        script?: EvalScriptRecordOut;
        error?: string;
        detail?: string;
      };
      if (!resp.ok || data.ok === false || !data.script) {
        throw new Error(data.detail || data.error || "保存预期失败");
      }
      setBadcaseScripts((prev) =>
        prev.map((s) => (s.script_id === data.script!.script_id ? data.script! : s)),
      );
      setTriageHint("已更新该坏案例的判定预期，下次复跑将按新预期判分。");
    } catch (err) {
      setBadcaseError(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingExpectations(false);
    }
  };

  const batchSummary = useMemo(
    () => summarizeBatchReplayResults(batchResults),
    [batchResults],
  );

  const executeSingleBadCaseReplay = async (
    draftAgent: AgentRecordOut,
    script: EvalScriptRecordOut,
    model: string,
  ) => {
    const customerTurns = script.turns
      .map((t) => String(t.text ?? ""))
      .filter((text) => text.trim());
    // 复跑测的是当前未保存草稿（opening_template / system_prompt 来自内存 agent）。
    const payload = buildBadCaseRunPayload(draftAgent, script.script_id, {
      turns: customerTurns,
      model,
      script_title: script.title,
    });
    if (!payload) {
      throw new Error("草稿未加载，无法构造复跑请求");
    }
    const resp = await fetch("/api/inquiry-v2/eval", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await resp.json();
    if (!resp.ok || data.ok === false) {
      throw new Error(data.detail || data.error || "坏案例复跑失败");
    }
    const cell = data.result?.cells?.[0];
    if (!cell || cell.status !== "ok") {
      throw new Error(String(cell?.error || "坏案例复跑执行失败"));
    }
    const run_result = assembleRunResultFromCell(
      cell,
      customerTurns.length,
      script.expectations?.expected_grade ?? null,
    );
    const runResp = await fetch("/api/inquiry-v2/eval-scripts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action: "run",
        script_id: script.script_id,
        run_result,
      }),
    });
    const runData = await runResp.json();
    if (!runResp.ok || runData.ok === false) {
      throw new Error(runData.detail || runData.error || "坏案例判分失败");
    }
    const transcript = Array.isArray(cell.transcript) ? cell.transcript : [];
    const traceTurns = transcript.map((item: Record<string, unknown>, idx: number) => ({
      turn_index: idx,
      speaker: String(item.speaker ?? ""),
      text: String(item.text ?? ""),
    }));
    return {
      passed: Boolean(runData.passed),
      diffs: Array.isArray(runData.diffs) ? (runData.diffs as EvalRunDiffOut[]) : [],
      run_result,
      transcript: transcript.map((item: Record<string, unknown>) => ({
        speaker: String(item.speaker ?? ""),
        text: String(item.text ?? ""),
      })),
      traceTurns,
    };
  };

  const runBadCaseReplay = async () => {
    if (!agent || !selectedBadcase) return;
    const epoch = ++badcaseEpochRef.current;
    setBadcaseRunning(true);
    setBadcaseError(null);
    setBadcaseRun(null);
    setTriage(null);
    setApplyResult(null);
    setTriageHint(null);
    try {
      const result = await executeSingleBadCaseReplay(agent, selectedBadcase, selectedModel);
      // 过期请求（期间换选了台词本或发起了新请求）：结果整包丢弃，不复活旧横幅。
      if (badcaseEpochRef.current !== epoch) return;
      setLastTraceTurns(result.traceTurns);
      setBadcaseRun({
        script_id: selectedBadcase.script_id,
        title: selectedBadcase.title,
        passed: result.passed,
        diffs: result.diffs,
        run_result: result.run_result,
        transcript: result.transcript,
      });
    } catch (err) {
      if (badcaseEpochRef.current !== epoch) return;
      setBadcaseError(err instanceof Error ? err.message : String(err));
    } finally {
      setBadcaseRunning(false);
    }
  };

  const runBatchBadCaseReplay = async () => {
    if (!agent || badcaseScripts.length === 0) return;
    const epoch = ++badcaseEpochRef.current;
    const scriptsToRun = badcaseScripts.slice();
    setBatchRunning(true);
    setBatchProgress({ current: 0, total: scriptsToRun.length });
    setBatchResults([]);
    setBadcaseError(null);
    setBadcaseRun(null);
    setTriage(null);
    setApplyResult(null);
    setTriageHint(null);
    try {
      for (let i = 0; i < scriptsToRun.length; i += 1) {
        if (badcaseEpochRef.current !== epoch) break;
        const script = scriptsToRun[i];
        setBatchProgress({ current: i + 1, total: scriptsToRun.length });
        try {
          const out = await executeSingleBadCaseReplay(agent, script, selectedModel);
          if (badcaseEpochRef.current !== epoch) break;
          setBatchResults((prev) => [
            ...prev,
            {
              script_id: script.script_id,
              title: script.title || script.script_id,
              passed: out.passed,
              diffs: out.diffs,
              traceTurns: out.traceTurns,
            },
          ]);
        } catch (err) {
          if (badcaseEpochRef.current !== epoch) break;
          setBatchResults((prev) => [
            ...prev,
            {
              script_id: script.script_id,
              title: script.title || script.script_id,
              passed: false,
              error: err instanceof Error ? err.message : String(err),
              diffs: [],
              traceTurns: [],
            },
          ]);
        }
      }
    } finally {
      setBatchRunning(false);
    }
  };

  const runTriageDiagnose = async (
    scriptIdOverride?: string,
    traceTurnsOverride?: Array<Record<string, unknown>>,
  ) => {
    const targetScriptId = scriptIdOverride || selectedBadcaseId;
    if (!targetScriptId) return;
    const epoch = ++badcaseEpochRef.current;
    setTriageLoading(true);
    setBadcaseError(null);
    setApplyResult(null);
    setTriageHint(null);
    try {
      // 优先启用 LLM 分诊（use_llm=true）为 Bucket B 生成可执行 guideline 补丁；无可用 Key 时后端自动降级离线规则。
      const resp = await fetch("/api/inquiry-v2/eval-scripts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "diagnose",
          script_id: targetScriptId,
          trace_turns: traceTurnsOverride ?? lastTraceTurns,
          use_llm: true,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false) {
        throw new Error(data.detail || data.error || "AI 诊断失败");
      }
      if (badcaseEpochRef.current !== epoch) return;
      setTriage(data.suggestion as TriageSuggestionOut);
    } catch (err) {
      if (badcaseEpochRef.current !== epoch) return;
      setBadcaseError(err instanceof Error ? err.message : String(err));
    } finally {
      setTriageLoading(false);
    }
  };

  const handleSelectBatchFailRow = async (item: BatchReplayItemResult) => {
    if ((item.passed && !item.error) || batchRunning || triageApplying) return;
    setSelectedBadcaseId(item.script_id);
    const traceTurns = item.traceTurns ?? [];
    setLastTraceTurns(traceTurns);
    setBadcaseRun(null);
    setTriage(null);
    setApplyResult(null);
    setTriageHint(`已定位失败案例「${item.title}」，正在执行 4 桶 AI 分诊...`);
    await runTriageDiagnose(item.script_id, traceTurns);
  };

  const handleSaveVoiceAsBadCase = async (voiceTurns: VoiceTranscriptTurn[]) => {
    const payload = buildVoiceBadCaseSavePayload(agentId, agent?.name ?? "", voiceTurns);
    if (!payload) {
      throw new Error("至少需要 1 句你的语音记录，才能存为坏案例。");
    }
    const resp = await fetch("/api/inquiry-v2/eval-scripts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = (await resp.json()) as {
      ok?: boolean;
      script?: EvalScriptRecordOut;
      error?: string;
      detail?: string;
    };
    if (!resp.ok || data.ok === false || !data.script) {
      throw new Error(data.detail || data.error || "保存坏案例失败");
    }
    const saved = data.script;
    const traceTurns = voiceTurns
      .filter((t) => t.role === "customer" || t.role === "ai")
      .map((t) => ({ role: t.role, text: t.text }));
    setBadcaseScripts((prev) => [saved, ...prev.filter((s) => s.script_id !== saved.script_id)]);
    setSelectedBadcaseId(saved.script_id);
    setLastTraceTurns(traceTurns);
    setBadcaseRun(null);
    setTriage(null);
    setApplyResult(null);
    setTriageHint("已将刚才的语音通话存为坏案例，正在执行 4 桶 AI 分诊...");
    setRightTab("text");
    await runTriageDiagnose(saved.script_id, traceTurns);
  };

  const adoptTriageSuggestion = async () => {
    if (!agent || !triage) return;
    const epoch = ++badcaseEpochRef.current;
    setTriageApplying(true);
    setBadcaseError(null);
    setTriageHint(null);
    try {
      const resp = await fetch("/api/inquiry-v2/eval-scripts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "apply",
          agent_id: agent.agent_id,
          suggestion: triage,
          run_regression: true,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false) {
        if (data.error === "apply_rejected") {
          throw new Error(`采纳被守卫拒绝（${data.bucket ?? "?"} 桶）：${data.detail || ""}`);
        }
        throw new Error(data.detail || data.error || "采纳失败");
      }
      // 分钟级采纳在途期间的换选/新请求都会推进纪元；过期采纳的结果
      // （含红色回滚警告横幅）绝不复活到新选区之下。
      if (badcaseEpochRef.current !== epoch) return;
      if (data.agent && typeof data.agent === "object") {
        setAgent(data.agent as AgentRecordOut);
      }
      setApplyResult({
        version_id: String(data.version_id ?? ""),
        regression: (data.regression ?? {
          ran: false,
          passed: 0,
          failed: 0,
          regressed_script_ids: [],
        }) as EvalRegressionOut,
      });
      setTriageHint("已采纳补丁并同步刷新编辑器草稿；切到「语音对话测试」不会覆盖本次改动。");
    } catch (err) {
      if (badcaseEpochRef.current !== epoch) return;
      setBadcaseError(err instanceof Error ? err.message : String(err));
    } finally {
      setTriageApplying(false);
    }
  };

  const rollbackAppliedVersion = async () => {
    if (!agent || !applyResult?.version_id) return;
    const epoch = ++badcaseEpochRef.current;
    setRollingBack(true);
    setBadcaseError(null);
    try {
      const resp = await fetch("/api/inquiry-v2/eval-scripts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "rollback",
          agent_id: agent.agent_id,
          version_id: applyResult.version_id,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || data.ok === false) {
        throw new Error(data.detail || data.error || "回滚失败");
      }
      if (badcaseEpochRef.current !== epoch) return;
      if (data.agent && typeof data.agent === "object") {
        setAgent(data.agent as AgentRecordOut);
      }
      setTriageHint(`已回滚：智能体已还原到采纳前版本（${applyResult.version_id} 已撤销）。`);
      setApplyResult(null);
    } catch (err) {
      if (badcaseEpochRef.current !== epoch) return;
      setBadcaseError(err instanceof Error ? err.message : String(err));
    } finally {
      setRollingBack(false);
    }
  };

  const copyTriageReport = async () => {
    if (!triage) return;
    const view = formatTriageCardView(triage);
    const lines = [
      "【缺陷诊断单（方案 B 分诊 · 只读）】",
      `台词本：${selectedBadcase ? `${selectedBadcase.title}（${selectedBadcase.script_id}）` : selectedBadcaseId || "--"}`,
      `桶位：${view ? `${view.bucket}（${view.bucketLabel}）` : "--"}`,
      `根因：${view?.rootCause || "--"}`,
      `定位轮次：${view?.turnIndexLabel ?? "--"}`,
      `改前：${view?.beforePreview || "--"}`,
      `改后：${view?.afterPreview || "--"}`,
      `处置建议：桶 ${view?.bucket ?? "?"} 禁止自动采纳，请人工修复（代码缺陷 / 回合硬规则）后复跑回归验证。`,
    ];
    const text = lines.join("\n");
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
      }
      setTriageHint("缺陷诊断单已复制到剪贴板。");
    } catch {
      setTriageHint("复制失败，请手动选择文本复制。");
    }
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
    <ConsoleShell title="人设工作区">
      <div className={styles.editorRoot}>
        <header className={styles.topBar}>
          <div className={styles.topLeft}>
            <Link href="/consult-v2" className={styles.backLink}>
              ← 返回我的人设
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
              className={styles.btnSecondary}
              onClick={() => void handlePublish()}
              disabled={loading || publishing || !agent}
            >
              {publishing ? "发布中..." : "发布"}
            </button>
            <Link
              href={`/consult-v2/phone?agent_id=${encodeURIComponent(agentId)}`}
              className={styles.btnPrimary}
              style={{ textDecoration: "none" }}
            >
              用它打真机电话 →
            </Link>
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

        {loading || !agent ? (
          <div className={styles.colCard}>正在加载人设配置...</div>
        ) : (
          <div className={styles.twoCols}>
            {/* 左栏：4 项核心配置 + 默认折叠的高级语音与防呆参数 */}
            <section className={styles.colCard}>
              <h2 className={styles.colTitle}>
                <span>人设与开场白配置</span>
              </h2>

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
                <span className={styles.label}>开场白一键试听（变量留空由后端智能兜底）</span>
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
                    {auditionLoading ? "合成中..." : "一键试听 TTS"}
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
                    {promptBudget.chars} / 1,200 字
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
                <span className={styles.label}>常用护栏开关（对话预设）</span>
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

              <details className={styles.advancedDetails}>
                <summary className={styles.advancedSummary}>高级语音与防呆参数</summary>
                <div className={styles.advancedBody}>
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

                  <div className={styles.field}>
                    <label className={styles.label} htmlFor="agent-hotwords">
                      识别热词（逗号分隔）
                    </label>
                    <input
                      id="agent-hotwords"
                      type="text"
                      className={styles.input}
                      placeholder="例如：4090，含税，月租，专票"
                      value={
                        Array.isArray(agent.advanced_voice?.hotwords)
                          ? agent.advanced_voice.hotwords.join("，")
                          : String(agent.advanced_voice?.hotwords ?? "")
                      }
                      onChange={(e) => {
                        const list = e.target.value
                          .split(/[,，\n]/)
                          .map((s) => s.trim())
                          .filter(Boolean);
                        updateAdvancedVoice({ hotwords: list });
                      }}
                    />
                  </div>
                </div>
              </details>
            </section>

            {/* 右栏：常驻测试区（文字 & 坏案例测试 | 麦克风实时试麦） */}
            <section className={styles.colCard}>
              <div className={styles.rightTabBar} role="tablist" aria-label="人设测试模式">
                <button
                  type="button"
                  role="tab"
                  aria-selected={rightTab === "text"}
                  className={`${styles.rightTabBtn} ${
                    rightTab === "text" ? styles.rightTabBtnActive : ""
                  }`}
                  onClick={() => setRightTab("text")}
                >
                  文字 &amp; 坏案例测试
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={rightTab === "voice"}
                  className={`${styles.rightTabBtn} ${
                    rightTab === "voice" ? styles.rightTabBtnActive : ""
                  }`}
                  onClick={() => setRightTab("voice")}
                >
                  语音对话测试
                </button>
              </div>

              {rightTab === "text" ? (
                <>
                  <div className={styles.inlineTestToolbar}>
                    <div className={styles.inlineRow}>
                      <select
                        className={styles.select}
                        style={{ width: 148 }}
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
                    <button
                      type="button"
                      className={styles.btnPrimary}
                      disabled={testRunning}
                      onClick={() => void runTextCompare()}
                    >
                      {testRunning ? "运行中..." : "跑一轮测试"}
                    </button>
                  </div>

                  {/* W1 Day 2：坏案例复跑 + 方案 B 四桶分诊卡（复跑测当前未保存草稿） */}
                  <div className={styles.badcaseSection}>
                    <div className={styles.inlineRow} style={{ flexWrap: "wrap" }}>
                      <strong>坏案例复跑</strong>
                      <select
                        className={styles.select}
                        style={{ width: 190 }}
                        value={selectedBadcaseId}
                        disabled={triageApplying || batchRunning}
                        onChange={(e) => {
                          badcaseEpochRef.current += 1;
                          setSelectedBadcaseId(e.target.value);
                          setBadcaseRun(null);
                          setTriage(null);
                          setApplyResult(null);
                          setTriageHint(null);
                          setBadcaseError(null);
                          setLastTraceTurns([]);
                        }}
                        aria-label="坏案例台词本"
                      >
                        {badcaseScripts.length === 0 ? (
                          <option value="">（暂无保存的坏案例台词本）</option>
                        ) : (
                          badcaseScripts.map((s) => (
                            <option key={s.script_id} value={s.script_id}>
                              {s.title || s.script_id}
                            </option>
                          ))
                        )}
                      </select>
                      <button
                        type="button"
                        className={styles.btnPrimary}
                        disabled={
                          triageApplying ||
                          badcaseRunning ||
                          batchRunning ||
                          testRunning ||
                          !selectedBadcase
                        }
                        onClick={() => void runBadCaseReplay()}
                      >
                        {badcaseRunning ? "复跑中..." : "一键复跑"}
                      </button>
                      <button
                        type="button"
                        className={styles.btnSecondary}
                        disabled={
                          triageApplying ||
                          badcaseRunning ||
                          batchRunning ||
                          testRunning ||
                          badcaseScripts.length === 0
                        }
                        onClick={() => void runBatchBadCaseReplay()}
                      >
                        {batchRunning && batchProgress
                          ? `轮播中 ${batchProgress.current} / ${batchProgress.total}`
                          : "全库轮播复跑"}
                      </button>
                      <button
                        type="button"
                        className={styles.btnAi}
                        disabled={
                          triageApplying ||
                          triageLoading ||
                          badcaseRunning ||
                          batchRunning ||
                          !selectedBadcaseId
                        }
                        onClick={() => void runTriageDiagnose()}
                      >
                        {triageLoading ? "诊断中..." : "AI 诊断"}
                      </button>
                      {selectedBadcase ? (
                        <a
                          className={styles.btnSecondary}
                          style={{ textDecoration: "none" }}
                          href={`/api/inquiry-v2/eval-scripts?script_id=${encodeURIComponent(selectedBadcase.script_id)}&format=json`}
                        >
                          下载 JSON
                        </a>
                      ) : null}
                    </div>
                    {selectedBadcase ? (
                      <div className={styles.inlineRow} style={{ flexWrap: "wrap", gap: 6, marginTop: 6 }}>
                        <select
                          className={styles.select}
                          aria-label="预期评级"
                          value={expGradeInput}
                          onChange={(e) => setExpGradeInput(e.target.value)}
                          style={{ maxWidth: 120 }}
                        >
                          <option value="">预期评级：不限</option>
                          <option value="PASS">PASS（A/B/C）</option>
                          <option value="FAIL">FAIL（D/E/F）</option>
                          <option value="A">A 级</option>
                          <option value="B">B 级</option>
                          <option value="C">C 级</option>
                          <option value="D">D 级</option>
                          <option value="E">E 级</option>
                          <option value="F">F 级</option>
                        </select>
                        <input
                          type="number"
                          min={0}
                          className={styles.input}
                          aria-label="最小未挂断轮次"
                          placeholder="最少坚持轮次"
                          value={expMinTurnInput}
                          onChange={(e) => setExpMinTurnInput(e.target.value)}
                          style={{ maxWidth: 125 }}
                        />
                        <input
                          type="text"
                          className={styles.input}
                          aria-label="必提字段"
                          placeholder="必提字段（逗号分隔，如 price,stock）"
                          value={expFieldsInput}
                          onChange={(e) => setExpFieldsInput(e.target.value)}
                          style={{ minWidth: 180, flex: 1 }}
                        />
                        <button
                          type="button"
                          className={styles.btnSecondary}
                          disabled={savingExpectations}
                          onClick={() => void handleSaveBadcaseExpectations()}
                        >
                          {savingExpectations ? "保存中..." : "保存预期"}
                        </button>
                      </div>
                    ) : null}
                    {batchRunning || batchResults.length > 0 ? (
                      <div className={styles.badcaseResultBox}>
                        <div className={styles.inlineRow} style={{ justifyContent: "space-between" }}>
                          <strong>全库轮播复跑汇总</strong>
                          <span className={styles.badcaseMeta}>
                            {batchSummary.label}
                            {batchRunning && batchProgress
                              ? ` · 进度 ${batchProgress.current} / ${batchProgress.total}`
                              : `（通过率 ${batchSummary.passRate}%）`}
                          </span>
                        </div>
                        {batchResults.length > 0 ? (
                          <div className={styles.diffList}>
                            {batchResults.map((item) => {
                              const isPass = item.passed && !item.error;
                              const detailText = item.error
                                ? item.error
                                : isPass
                                  ? "全部预期通过"
                                  : `${item.diffs?.length ?? 0} 项差异 · 点击进入 AI 诊断 →`;
                              return isPass ? (
                                <div
                                  key={item.script_id}
                                  className={styles.diffRow}
                                  style={{ alignItems: "center", padding: "4px 6px" }}
                                >
                                  <span className={styles.passBadge}>PASS</span>
                                  <span className={styles.diffField}>{item.title}</span>
                                  <span className={styles.badcaseMeta}>{detailText}</span>
                                </div>
                              ) : (
                                <button
                                  key={item.script_id}
                                  type="button"
                                  className={styles.diffRow}
                                  disabled={batchRunning || triageApplying}
                                  onClick={() => void handleSelectBatchFailRow(item)}
                                  style={{
                                    alignItems: "center",
                                    padding: "4px 6px",
                                    border: "1px solid var(--pv-danger-border)",
                                    borderRadius: 6,
                                    background: "var(--pv-bg-card)",
                                    cursor: batchRunning ? "not-allowed" : "pointer",
                                    textAlign: "left",
                                    width: "100%",
                                  }}
                                >
                                  <span className={styles.failBadge}>FAIL</span>
                                  <span className={styles.diffField}>{item.title}</span>
                                  <span className={styles.badcaseMeta}>{detailText}</span>
                                </button>
                              );
                            })}
                          </div>
                        ) : null}
                      </div>
                    ) : null}
                    {badcaseError ? <div className={styles.badcaseError}>{badcaseError}</div> : null}
                    {badcaseRun ? (
                      <div className={styles.badcaseResultBox}>
                        <div className={styles.inlineRow}>
                          {badcaseRun.passed ? (
                            <span className={styles.passBadge}>PASS</span>
                          ) : (
                            <span className={styles.failBadge}>FAIL</span>
                          )}
                          <span className={styles.badcaseMeta}>
                            {badcaseRun.title} · 挂断轮次：
                            {badcaseRun.run_result.hung_up_at_turn ?? "未挂断"} · 质检评级：
                            {badcaseRun.run_result.qa_grade || "无"} · 提取字段：
                            {Object.keys(badcaseRun.run_result.extracted_fields ?? {}).length} 个
                          </span>
                        </div>
                        {badcaseRun.diffs.length > 0 ? (
                          <div className={styles.diffList}>
                            {badcaseRun.diffs.map((d, idx) => (
                              <div key={`${d.field}-${idx}`} className={styles.diffRow}>
                                <span className={styles.diffField}>{d.field}</span>
                                <span>预期 {formatDiffValue(d.expected)}</span>
                                <span>实际 {formatDiffValue(d.actual)}</span>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <div className={styles.badcaseMeta}>全部预期通过，无差异。</div>
                        )}
                        {badcaseRun.transcript.length > 0 ? (
                          <div className={styles.badcaseTranscript}>
                            {badcaseRun.transcript.map((t, idx) => {
                              const isCustomer = t.speaker === "customer" || t.speaker === "user";
                              return (
                                <div
                                  key={`t-${idx}`}
                                  className={
                                    isCustomer ? styles.badcaseTurnCustomer : styles.badcaseTurnAi
                                  }
                                >
                                  {isCustomer ? "客户" : "AI"}：{t.text}
                                </div>
                              );
                            })}
                          </div>
                        ) : null}
                      </div>
                    ) : null}
                    {triage
                      ? (() => {
                          const view = formatTriageCardView(triage);
                          if (!view) return null;
                          const regression = applyResult?.regression;
                          const regressedIds = regression?.regressed_script_ids ?? [];
                          return (
                            <div className={styles.triageCard}>
                              <div className={styles.inlineRow}>
                                <span
                                  className={`${styles.triageBadge} ${
                                    view.bucket === "A"
                                      ? styles.triageBadgeA
                                      : view.bucket === "B"
                                        ? styles.triageBadgeB
                                        : view.bucket === "C"
                                          ? styles.triageBadgeC
                                          : styles.triageBadgeD
                                  }`}
                                >
                                  {view.bucket}
                                </span>
                                <span className={styles.badcaseMeta}>{view.bucketLabel}</span>
                              </div>
                              <div className={styles.badcaseMeta}>根因：{view.rootCause || "--"}</div>
                              <div className={styles.badcaseMeta}>定位轮次：{view.turnIndexLabel}</div>
                              <div className={styles.triagePreviewRow}>
                                <div className={styles.triagePreviewBox}>
                                  <div className={styles.badcaseMeta}>改前</div>
                                  {view.beforePreview || "--"}
                                </div>
                                <div className={styles.triagePreviewArrow}>→</div>
                                <div className={styles.triagePreviewBox}>
                                  <div className={styles.badcaseMeta}>改后</div>
                                  {view.afterPreview || "--"}
                                </div>
                              </div>
                              {view.canApply ? (
                                <div className={styles.inlineRow}>
                                  <button
                                    type="button"
                                    className={styles.btnPrimary}
                                    disabled={triageApplying}
                                    onClick={() => void adoptTriageSuggestion()}
                                  >
                                    {triageApplying ? "采纳中..." : "一键采纳并重跑回归"}
                                  </button>
                                </div>
                              ) : (
                                <div className={styles.inlineRow}>
                                  <button
                                    type="button"
                                    className={styles.btnSecondary}
                                    onClick={() => void copyTriageReport()}
                                  >
                                    复制缺陷诊断单
                                  </button>
                                  <span className={styles.badcaseMeta}>
                                    桶 {view.bucket} 禁止自动采纳，仅导出诊断报告
                                  </span>
                                </div>
                              )}
                              {applyResult ? (
                                <div className={styles.badcaseResultBox}>
                                  {(() => {
                                    const outcome = describeRegressionOutcome(regression);
                                    return outcome.tone === "error" ? (
                                      <div className={styles.badcaseError}>{outcome.label}</div>
                                    ) : (
                                      <div className={styles.badcaseMeta}>
                                        已采纳，版本号：{applyResult.version_id || "--"} · 回归：
                                        {outcome.label}
                                      </div>
                                    );
                                  })()}
                                  {regressedIds.length > 0 ? (
                                    <>
                                      <div className={styles.rollbackWarning}>
                                        回归发现 {regressedIds.length} 条历史脚本由 PASS 变 FAIL：
                                        {regressedIds.join("、")}
                                      </div>
                                      <div className={styles.inlineRow}>
                                        <button
                                          type="button"
                                          className={styles.btnSecondary}
                                          disabled={rollingBack || !applyResult.version_id}
                                          onClick={() => void rollbackAppliedVersion()}
                                        >
                                          {rollingBack ? "回滚中..." : "一键回滚"}
                                        </button>
                                      </div>
                                    </>
                                  ) : null}
                                </div>
                              ) : null}
                              {triageHint ? <div className={styles.triageHint}>{triageHint}</div> : null}
                            </div>
                          );
                        })()
                      : null}
                  </div>

                  <div className={styles.inlineTestBody}>
                    {drawerTurns.length === 0 ? (
                      <div className={styles.bubbleSystem}>
                        点击上方「跑一轮测试」，将使用当前未保存的开场白与提示词实时试跑；也可点击下方边界快捷芯片。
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

                  <div className={styles.inlineTestFooter}>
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
                </>
              ) : (
                <LiveVoiceTestDrawer
                  inline
                  open
                  agentId={agentId}
                  agentName={agent?.name ?? ""}
                  openingTemplate={agent?.opening_template ?? ""}
                  systemPrompt={agent?.system_prompt ?? ""}
                  ttsVoice={agent?.advanced_voice?.tts_voice ?? null}
                  onBeforeConnect={handleAutoSaveBeforeVoiceCall}
                  onSaveAsBadCase={handleSaveVoiceAsBadCase}
                  onClose={() => setRightTab("text")}
                />
              )}
            </section>
          </div>
        )}
      </div>
    </ConsoleShell>
  );
}
