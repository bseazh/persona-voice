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
import styles from "./editor.module.css";

type RightTab = "text" | "voice" | "clone";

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

  // 声音克隆状态（MiniMax 语音复刻 → 绑定 agent.advanced_voice.tts_voice → LiveKit 试麦/外呼共用）
  const [cloneFile, setCloneFile] = useState<File | null>(null);
  const [cloneRecording, setCloneRecording] = useState(false);
  const [cloneLoading, setCloneLoading] = useState(false);
  const [cloneError, setCloneError] = useState<string | null>(null);
  const [cloneSuccess, setCloneSuccess] = useState<string | null>(null);
  const cloneRecorderRef = useRef<MediaRecorder | null>(null);
  const cloneStreamRef = useRef<MediaStream | null>(null);
  const cloneChunksRef = useRef<BlobPart[]>([]);

  const stopCloneRecording = useCallback(() => {
    try {
      if (cloneRecorderRef.current && cloneRecorderRef.current.state !== "inactive") {
        cloneRecorderRef.current.stop();
      }
    } catch {
      // ignore
    }
    if (cloneStreamRef.current) {
      for (const t of cloneStreamRef.current.getTracks()) {
        try {
          t.stop();
        } catch {
          // ignore
        }
      }
      cloneStreamRef.current = null;
    }
    setCloneRecording(false);
  }, []);

  useEffect(() => () => stopCloneRecording(), [stopCloneRecording]);

  const handleToggleCloneRecording = useCallback(async () => {
    if (cloneRecording) {
      stopCloneRecording();
      return;
    }
    setCloneError(null);
    setCloneSuccess(null);
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      setCloneError("当前浏览器不支持直接录音，请上传音频文件（mp3/wav/m4a）。");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      cloneStreamRef.current = stream;
      cloneChunksRef.current = [];
      const recorder = new MediaRecorder(stream);
      cloneRecorderRef.current = recorder;
      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) cloneChunksRef.current.push(ev.data);
      };
      recorder.onstop = () => {
        const blob = new Blob(cloneChunksRef.current, { type: recorder.mimeType || "audio/webm" });
        if (blob.size > 0) {
          setCloneFile(new File([blob], "voice_sample.webm", { type: blob.type }));
        }
        if (cloneStreamRef.current) {
          for (const t of cloneStreamRef.current.getTracks()) t.stop();
          cloneStreamRef.current = null;
        }
        setCloneRecording(false);
      };
      recorder.start();
      setCloneRecording(true);
    } catch (err) {
      setCloneError(err instanceof Error ? err.message : "无法访问麦克风，请检查权限或改用上传音频。");
      setCloneRecording(false);
    }
  }, [cloneRecording, stopCloneRecording]);

  const persistClonedVoice = useCallback(
    async (voiceId: string) => {
      if (!agent) return;
      const nextAgent: AgentRecordOut = {
        ...agent,
        advanced_voice: {
          ...agent.advanced_voice,
          tts_voice: voiceId,
        },
      };
      setAgent(nextAgent);
      const saveResp = await fetch(`/api/inquiry-v2/agents/${encodeURIComponent(agentId)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: serializeAgentSavePayload(nextAgent),
      });
      const saveData = (await saveResp.json()) as { agent?: AgentRecordOut; error?: string };
      if (!saveResp.ok || !saveData.agent) {
        throw new Error(saveData.error || "绑定音色后保存人设失败");
      }
      setAgent(saveData.agent);
    },
    [agent, agentId],
  );

  const handleRunVoiceClone = useCallback(async () => {
    if (!agent || !cloneFile) return;
    setCloneLoading(true);
    setCloneError(null);
    setCloneSuccess(null);
    try {
      const form = new FormData();
      form.append("agent_id", agentId);
      form.append("file", cloneFile, cloneFile.name || "voice_sample.wav");
      if (agent.opening_template?.trim()) {
        form.append("preview_text", agent.opening_template.trim().slice(0, 120));
      }
      const resp = await fetch("/api/inquiry-v2/voice/clone", {
        method: "POST",
        body: form,
      });
      const data = (await resp.json()) as {
        ok?: boolean;
        voice_id?: string;
        error?: string;
        detail?: string;
      };
      if (!resp.ok || !data.ok || !data.voice_id) {
        throw new Error(data.detail || data.error || "声音克隆失败");
      }
      await persistClonedVoice(data.voice_id);
      setCloneSuccess(`已克隆并绑定音色 ${data.voice_id}，LiveKit 试麦与真机外呼将自动使用该声音。`);
    } catch (err) {
      setCloneError(err instanceof Error ? err.message : String(err));
    } finally {
      setCloneLoading(false);
    }
  }, [agent, agentId, cloneFile, persistClonedVoice]);

  const handleResetDefaultVoice = useCallback(async () => {
    if (!agent) return;
    setCloneLoading(true);
    setCloneError(null);
    setCloneSuccess(null);
    try {
      await persistClonedVoice("default");
      setCloneSuccess("已恢复系统默认音色（default）。");
    } catch (err) {
      setCloneError(err instanceof Error ? err.message : String(err));
    } finally {
      setCloneLoading(false);
    }
  }, [agent, persistClonedVoice]);

  // 右栏测试区 Tab（文字 & 坏案例测试 | 麦克风实时试麦 | 声音克隆）
  const [rightTab, setRightTab] = useState<RightTab>("text");
  // 麦克风实时测试抽屉（W1 Day 3：WebRTC 直连 web-test-* 房间，不拨号不扣费）
  const [voiceDrawerOpen, setVoiceDrawerOpen] = useState(false);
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

  // 预载已保存的坏案例台词本（eval-scripts SQLite 清单）。
  useEffect(() => {
    if (badcaseScripts.length > 0) return;
    void (async () => {
      try {
        const resp = await fetch("/api/inquiry-v2/eval-scripts?limit=50", { cache: "no-store" });
        const data = await resp.json();
        if (resp.ok && data.ok !== false && Array.isArray(data.scripts)) {
          setBadcaseScripts(data.scripts as EvalScriptRecordOut[]);
          if (data.scripts.length > 0) {
            setSelectedBadcaseId(String(data.scripts[0].script_id ?? ""));
          }
        }
      } catch {
        // 预载失败不打断页面；点「一键复跑」时再报错。
      }
    })();
  }, [badcaseScripts.length]);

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
      const customerTurns = selectedBadcase.turns
        .map((t) => String(t.text ?? ""))
        .filter((text) => text.trim());
      // 复跑测的是当前未保存草稿（opening_template / system_prompt 来自内存 agent）。
      const payload = buildBadCaseRunPayload(agent, selectedBadcase.script_id, {
        turns: customerTurns,
        model: selectedModel,
        script_title: selectedBadcase.title,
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
      const run_result = assembleRunResultFromCell(cell, customerTurns.length);
      const runResp = await fetch("/api/inquiry-v2/eval-scripts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "run",
          script_id: selectedBadcase.script_id,
          run_result,
        }),
      });
      const runData = await runResp.json();
      if (!runResp.ok || runData.ok === false) {
        throw new Error(runData.detail || runData.error || "坏案例判分失败");
      }
      // 过期请求（期间换选了台词本或发起了新请求）：结果整包丢弃，不复活旧横幅。
      if (badcaseEpochRef.current !== epoch) return;
      const transcript = Array.isArray(cell.transcript) ? cell.transcript : [];
      setLastTraceTurns(
        transcript.map((item: Record<string, unknown>, idx: number) => ({
          turn_index: idx,
          speaker: String(item.speaker ?? ""),
          text: String(item.text ?? ""),
        })),
      );
      setBadcaseRun({
        script_id: selectedBadcase.script_id,
        title: selectedBadcase.title,
        passed: Boolean(runData.passed),
        diffs: Array.isArray(runData.diffs) ? runData.diffs : [],
        run_result,
        transcript: transcript.map((item: Record<string, unknown>) => ({
          speaker: String(item.speaker ?? ""),
          text: String(item.text ?? ""),
        })),
      });
    } catch (err) {
      if (badcaseEpochRef.current !== epoch) return;
      setBadcaseError(err instanceof Error ? err.message : String(err));
    } finally {
      setBadcaseRunning(false);
    }
  };

  const runTriageDiagnose = async () => {
    if (!selectedBadcaseId) return;
    const epoch = ++badcaseEpochRef.current;
    setTriageLoading(true);
    setBadcaseError(null);
    setApplyResult(null);
    setTriageHint(null);
    try {
      // 离线分诊（use_llm=false，零 API 花费）：轨迹来自上一次复跑，未复跑时为 []。
      const resp = await fetch("/api/inquiry-v2/eval-scripts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "diagnose",
          script_id: selectedBadcaseId,
          trace_turns: lastTraceTurns,
          use_llm: false,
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
      setApplyResult({
        version_id: String(data.version_id ?? ""),
        regression: (data.regression ?? {
          ran: false,
          passed: 0,
          failed: 0,
          regressed_script_ids: [],
        }) as EvalRegressionOut,
      });
      setTriageHint("已写入服务器已保存配置；编辑器草稿未变，保存草稿会覆盖该改动。");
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
                  onClick={() => {
                    setVoiceDrawerOpen(false);
                    stopCloneRecording();
                    setRightTab("text");
                  }}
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
                  onClick={() => {
                    stopCloneRecording();
                    setRightTab("voice");
                    setVoiceDrawerOpen(true);
                  }}
                >
                  麦克风实时试麦
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={rightTab === "clone"}
                  className={`${styles.rightTabBtn} ${
                    rightTab === "clone" ? styles.rightTabBtnActive : ""
                  }`}
                  onClick={() => {
                    setVoiceDrawerOpen(false);
                    setRightTab("clone");
                  }}
                >
                  声音克隆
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
                    <div className={styles.inlineRow}>
                      <strong>坏案例复跑</strong>
                      <select
                        className={styles.select}
                        style={{ width: 190 }}
                        value={selectedBadcaseId}
                        disabled={triageApplying}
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
                        disabled={triageApplying || badcaseRunning || testRunning || !selectedBadcase}
                        onClick={() => void runBadCaseReplay()}
                      >
                        {badcaseRunning ? "复跑中..." : "一键复跑"}
                      </button>
                      <button
                        type="button"
                        className={styles.btnAi}
                        disabled={
                          triageApplying || triageLoading || badcaseRunning || !selectedBadcaseId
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
              ) : rightTab === "clone" ? (
                <div className={styles.voiceLaunchCard}>
                  <p className={styles.voiceLaunchDesc}>
                    上传 10–30 秒人声录音或直接用麦克风录制，经 MiniMax 声音克隆生成专属{" "}
                    <code>voice_id</code> 并绑定到当前人设，保存后{" "}
                    <strong>LiveKit 在线试麦与真机外呼</strong>均自动使用该声音。
                  </p>
                  <div className={styles.inlineRow} style={{ justifyContent: "space-between" }}>
                    <span className={styles.hint}>
                      当前绑定音色：<code>{agent?.advanced_voice?.tts_voice || "default"}</code>
                    </span>
                    {agent?.advanced_voice?.tts_voice &&
                    agent.advanced_voice.tts_voice !== "default" ? (
                      <button
                        type="button"
                        className={styles.btnGhost}
                        disabled={cloneLoading}
                        onClick={handleResetDefaultVoice}
                      >
                        恢复默认音色
                      </button>
                    ) : null}
                  </div>
                  <div className={styles.inlineRow} style={{ flexWrap: "wrap", gap: 8 }}>
                    <input
                      type="file"
                      accept="audio/*"
                      aria-label="上传人声样本"
                      onChange={(e) => {
                        const f = e.target.files?.[0] ?? null;
                        setCloneFile(f);
                        setCloneError(null);
                        setCloneSuccess(null);
                      }}
                    />
                    <button
                      type="button"
                      className={styles.btnGhost}
                      disabled={cloneLoading}
                      onClick={handleToggleCloneRecording}
                    >
                      {cloneRecording ? "⏹ 停止录音" : "🎙️ 录制人声样本"}
                    </button>
                  </div>
                  {cloneFile ? (
                    <div className={styles.hint}>
                      已就绪样本：{cloneFile.name}（{Math.max(1, Math.round(cloneFile.size / 1024))} KB）
                    </div>
                  ) : null}
                  {cloneError ? (
                    <div className={styles.errorBanner} style={{ margin: 0 }}>
                      {cloneError}
                    </div>
                  ) : null}
                  {cloneSuccess ? (
                    <div className={styles.noticeBanner} style={{ margin: 0 }}>
                      {cloneSuccess}
                    </div>
                  ) : null}
                  <div className={styles.inlineRow} style={{ flexWrap: "wrap", gap: 8 }}>
                    <button
                      type="button"
                      className={styles.btnPrimary}
                      disabled={cloneLoading || !cloneFile || !agent}
                      onClick={handleRunVoiceClone}
                    >
                      {cloneLoading ? "克隆并绑定中..." : "开始克隆并绑定人设"}
                    </button>
                    <button
                      type="button"
                      className={styles.btnGhost}
                      disabled={loading || !agent}
                      onClick={() => {
                        setRightTab("voice");
                        setVoiceDrawerOpen(true);
                      }}
                    >
                      立即用 LiveKit 试麦 →
                    </button>
                  </div>
                </div>
              ) : (
                <div className={styles.voiceLaunchCard}>
                  <p className={styles.voiceLaunchDesc}>
                    通过浏览器 WebRTC 直连真机 <code>persona-voice-agent</code>（<code>web-test-*</code>{" "}
                    房间），使用与真机一致的声学与打断参数（<code>phone-balanced</code>），不拨号、不扣费。
                    测试将读取服务器<strong>已保存</strong>的人设配置。
                  </p>
                  <button
                    type="button"
                    className={styles.btnPrimary}
                    disabled={loading || !agent}
                    onClick={() => setVoiceDrawerOpen(true)}
                  >
                    打开麦克风实时试麦
                  </button>
                </div>
              )}
            </section>
          </div>
        )}
      </div>

      {/* 麦克风实时测试抽屉（W1 Day 3）：WebRTC 直连真机 Agent 的 web-test-* 房间；
          仅在 rightTab === "voice" 且 voiceDrawerOpen 为 true 时打开，切回文字测试自动触发 teardown */}
      <LiveVoiceTestDrawer
        open={rightTab === "voice" && voiceDrawerOpen}
        agentId={agentId}
        agentName={agent?.name ?? ""}
        openingTemplate={agent?.opening_template ?? ""}
        systemPrompt={agent?.system_prompt ?? ""}
        onClose={() => {
          setVoiceDrawerOpen(false);
          setRightTab("text");
        }}
      />
    </ConsoleShell>
  );
}
