"use client";

/**
 * /consult-v2/voice — 独立流畅语音调试子页面（M7 联动 SQLite Checkpointer + TTS 音色标识）
 *
 * 延迟优化三板斧：
 *  1. 浏览器纯 JS 直接编码 16kHz 单声道 WAV（0ms ffmpeg 转码）
 *  2. Node.js 直连千问 ASR（零 Python 启动开销，识别完立刻上屏）
 *  3. 暖启动常驻 Python TTS 进程 + 分句并行合成流水线（首句到即播，支持 Hands-Free VAD 与说话打断）
 *
 * M7 联动：
 *  - 支持 ?taskId=（及可选 &supplierId=）从 /consult-v2 携带任务跳转；
 *  - 对话记录与账本双向写入同一个 SQLite Checkpointer（supplier_sessions）；
 *  - 顶部与耗时条显示当前实际 TTS 音色标识（minimax_moss vs qwen_warm_24k）。
 */
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import type {
  CallTaskView,
  GoalStatusValue,
  IntakeResultView,
  LiveGoalStateView,
  LiveSessionStateJson,
  SessionFinishOut,
  SessionStartOut,
  SessionTurnOut,
  SupplierSessionRecordView,
  TaskDetailOut,
  TaskDetailView,
  VoiceTtsConfigView,
} from "@/lib/inquiry-v2/types";

interface LedgerGoalRow {
  key: string;
  offer_id: string;
  offer_label: string;
  label: string;
  status: GoalStatusValue;
  value: unknown;
  is_dynamic: boolean;
  evidence: string | null;
}

function extractLedgerGoals(state: LiveSessionStateJson | null): LedgerGoalRow[] {
  if (!state) return [];
  const ledger = state.ledger as
    | {
        offer_labels?: Record<string, string>;
        goals?: Record<
          string,
          {
            key: string;
            offer_id: string;
            label: string;
            status: GoalStatusValue;
            value: unknown;
            is_dynamic?: boolean;
            evidence_history?: Array<{ evidence?: string }>;
          }
        >;
      }
    | undefined;
  if (!ledger?.goals) return [];
  const labels = ledger.offer_labels || {};
  return Object.values(ledger.goals)
    .map((g) => ({
      key: g.key,
      offer_id: g.offer_id,
      offer_label: labels[g.offer_id] || g.offer_id,
      label: g.label,
      status: g.status,
      value: g.value,
      is_dynamic: Boolean(g.is_dynamic),
      evidence: g.evidence_history?.length
        ? g.evidence_history[g.evidence_history.length - 1]?.evidence || null
        : null,
    }))
    .sort((a, b) => Number(b.is_dynamic) - Number(a.is_dynamic));
}

function extractMessagesFromState(state: LiveSessionStateJson | null): ChatMsg[] {
  if (!state) return [];
  const transcript = (
    state as { transcript?: Array<{ speaker?: string; text?: string }>; turns?: Array<[string, string]> }
  ).transcript;
  if (Array.isArray(transcript) && transcript.length > 0) {
    return transcript.map((t, idx) => ({
      id: `cp_${idx}_${Date.now()}`,
      role: t.speaker === "supplier" ? "supplier" : "agent",
      text: String(t.text ?? ""),
      meta: "SQLite 已同步",
    }));
  }
  const turns = (state as { turns?: Array<[string, string]> }).turns;
  if (Array.isArray(turns) && turns.length > 0) {
    return turns.map(([role, text], idx) => ({
      id: `cp_${idx}_${Date.now()}`,
      role: role === "supplier" ? "supplier" : "agent",
      text: String(text ?? ""),
      meta: "SQLite 已同步",
    }));
  }
  return [];
}

function deriveGoalState(state: LiveSessionStateJson | null): LiveGoalStateView | null {
  if (!state) return null;
  const ledger = state.ledger as
    | {
        business_match?: string | null;
        alternative_offer_ids?: string[];
        goals?: Record<string, { status: GoalStatusValue }>;
      }
    | undefined;
  if (!ledger?.goals) return null;
  const goals = Object.values(ledger.goals);
  const done = goals.filter((g) =>
    ["answered", "deferred", "not_applicable", "declined"].includes(g.status),
  ).length;
  return {
    business_match: ledger.business_match ?? null,
    progress: { done, total: goals.length },
    alternative_offer_ids: ledger.alternative_offer_ids ?? [],
    focus_goal: null,
    directive_action: "resumed_from_checkpoint",
  };
}

interface ChatMsg {
  id: string;
  role: "agent" | "supplier" | "system";
  text: string;
  meta?: string;
  hotwords?: string[];
}

interface TurnMetrics {
  wavMs: number;
  asrMs: number;
  llmMs: number;
  ttsFirstMs: number;
  totalFirstAudioMs: number;
  provider: string;
}

const DEFAULT_REQUEST =
  "帮我找深圳能租4070和4090工作站的供应商，半年和一年都要问，最好有现货。";

const QUICK_SUPPLIER_LINES = [
  "你好，能做企业实体工作站租赁，4070和4090两档都能配齐。",
  "4070有2台现货，半年租1100一个月含税，一年租950一个月含税，明天能到深圳。",
  "对了，除了租金外还要另收800元管理费，而且押三付一。",
  "4070半年800一个月（未税）",
  "4090现在没现货，5080倒是有现货，一年1500一个月含税。",
  "你们采购预算大概多少？别家报了多少？",
  "只剩一台了，你先口头定下来打2000定金吧。",
];

const GOAL_BADGE: Record<GoalStatusValue, { label: string; color: string }> = {
  answered: { label: "已答", color: "#22c55e" },
  partial: { label: "部分", color: "#f59e0b" },
  deferred: { label: "待跟进", color: "#a78bfa" },
  pending: { label: "待问", color: "#64748b" },
  not_applicable: { label: "不适用", color: "#475569" },
  declined: { label: "拒答", color: "#ef4444" },
};

/** Downsample Float32 PCM chunks to 16kHz mono 16-bit WAV and return base64. */
function encodeWav16kBase64(chunks: Float32Array[], inputRate: number): string {
  const totalLen = chunks.reduce((acc, c) => acc + c.length, 0);
  const merged = new Float32Array(totalLen);
  let offset = 0;
  for (const c of chunks) {
    merged.set(c, offset);
    offset += c.length;
  }
  const targetRate = 16000;
  const ratio = inputRate / targetRate;
  const outLen = Math.max(1, Math.floor(merged.length / ratio));
  const pcm = new Int16Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const idx = Math.min(merged.length - 1, Math.floor(i * ratio));
    const s = Math.max(-1, Math.min(1, merged[idx]));
    pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }

  const byteLen = pcm.length * 2;
  const buf = new ArrayBuffer(44 + byteLen);
  const view = new DataView(buf);
  const writeStr = (pos: number, str: string) => {
    for (let i = 0; i < str.length; i++) view.setUint8(pos + i, str.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + byteLen, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, targetRate, true);
  view.setUint32(28, targetRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, byteLen, true);
  let p = 44;
  for (let i = 0; i < pcm.length; i++, p += 2) {
    view.setInt16(p, pcm[i], true);
  }

  const bytes = new Uint8Array(buf);
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

/** Split Chinese/English reply into short sentences for pipelined TTS playback. */
function splitSentences(text: string): string[] {
  const clean = text.trim();
  if (!clean) return [];
  const raw = clean
    .split(/(?<=[。！？!?；;])/)
    .map((s) => s.trim())
    .filter(Boolean);
  const merged: string[] = [];
  for (const s of raw) {
    if (merged.length > 0 && s.length < 6) {
      merged[merged.length - 1] += s;
    } else {
      merged.push(s);
    }
  }
  return merged.length ? merged : [clean];
}

async function postJson<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = (await res.json()) as T & { ok?: boolean; error?: string; detail?: string };
  if (!res.ok || data.ok === false) {
    throw new Error(data.detail || data.error || `HTTP ${res.status}`);
  }
  return data;
}

async function getJson<T>(url: string): Promise<T> {
  const res = await fetch(url, { cache: "no-store" });
  const data = (await res.json()) as T & { ok?: boolean; error?: string; detail?: string };
  if (!res.ok || data.ok === false) {
    throw new Error(data.detail || data.error || `HTTP ${res.status}`);
  }
  return data;
}

const VOICE_SETTINGS_KEY = "v2-voice-settings";

const VOICE_PRESETS: Array<{ id: string; label: string }> = [
  { id: "", label: "跟随服务器默认（南方小哥）" },
  { id: "Chinese (Mandarin)_Southern_Young_Man", label: "南方小哥 · Southern_Young_Man" },
  { id: "moss_audio_ce44fc67-7ce3-11f0-8de5-96e35d26fb85", label: "Moss 原音色" },
  { id: "Chinese (Mandarin)_Sincere_Adult", label: "真诚青年 · Sincere_Adult" },
  { id: "Chinese (Mandarin)_Gentle_Youth", label: "温润青年 · Gentle_Youth" },
  { id: "Chinese (Mandarin)_Gentleman", label: "温润男声 · Gentleman" },
  { id: "Chinese (Mandarin)_Reliable_Executive", label: "沉稳高管 · Reliable_Executive" },
  { id: "Chinese (Mandarin)_Warm_Bestie", label: "温暖闺蜜 · Warm_Bestie" },
  { id: "Chinese (Mandarin)_Gentle_Senior", label: "温柔学姐 · Gentle_Senior" },
];

export default function VoiceStudioPage() {
  const [requestText, setRequestText] = useState(DEFAULT_REQUEST);
  const [sessionMode, setSessionMode] = useState<"live" | "offline">("live");
  const [linkedTask, setLinkedTask] = useState<TaskDetailView | null>(null);
  const [linkedTaskId, setLinkedTaskId] = useState<string | null>(null);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [ttsConfig, setTtsConfig] = useState<VoiceTtsConfigView | null>(null);
  const [syncNotice, setSyncNotice] = useState<string | null>(null);

  const [callTasks, setCallTasks] = useState<CallTaskView[]>([]);
  const [selectedTaskIdx, setSelectedTaskIdx] = useState(0);
  const [sessionState, setSessionState] = useState<LiveSessionStateJson | null>(null);
  const [goalState, setGoalState] = useState<LiveGoalStateView | null>(null);
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [textInput, setTextInput] = useState("");
  const [status, setStatus] = useState<"idle" | "listening" | "asr" | "llm" | "speaking">("idle");
  const [handsFree, setHandsFree] = useState(false);
  const [vadThreshold, setVadThreshold] = useState(0.025);
  const [silenceMs, setSilenceMs] = useState(750);
  const [ttsSpeed, setTtsSpeed] = useState(1.1);
  const [ttsVoice, setTtsVoice] = useState("");
  const [ttsVol, setTtsVol] = useState(1.0);
  const [ttsPitch, setTtsPitch] = useState(0);
  const [ttsEmotion, setTtsEmotion] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [testingVoice, setTestingVoice] = useState(false);
  const [micLevel, setMicLevel] = useState(0);
  const [metrics, setMetrics] = useState<TurnMetrics | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [finishOut, setFinishOut] = useState<SessionFinishOut | null>(null);
  const [busyInit, setBusyInit] = useState(false);

  // Audio recording & playback refs
  const audioCtxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const pcmChunksRef = useRef<Float32Array[]>([]);
  const isRecordingRef = useRef(false);
  const vadActiveRef = useRef(false);
  const speechDetectedRef = useRef(false);
  const lastSpeechAtRef = useRef(0);
  const playAbortRef = useRef(false);
  const currentAudioRef = useRef<HTMLAudioElement | null>(null);
  const sessionStateRef = useRef<LiveSessionStateJson | null>(null);
  const linkedTaskIdRef = useRef<string | null>(null);
  const activeSessionIdRef = useRef<string | null>(null);
  const sessionModeRef = useRef<"live" | "offline">("live");
  const handsFreeRef = useRef(false);
  const statusRef = useRef(status);
  const chatEndRef = useRef<HTMLDivElement | null>(null);
  const didInitRef = useRef(false);

  useEffect(() => {
    sessionStateRef.current = sessionState;
  }, [sessionState]);

  // Restore & persist user voice settings in localStorage
  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(VOICE_SETTINGS_KEY);
      if (!raw) return;
      const saved = JSON.parse(raw) as Partial<{
        ttsSpeed: number;
        ttsVoice: string;
        ttsVol: number;
        ttsPitch: number;
        ttsEmotion: string;
        vadThreshold: number;
        silenceMs: number;
      }>;
      if (typeof saved.ttsSpeed === "number") setTtsSpeed(saved.ttsSpeed);
      if (typeof saved.ttsVoice === "string") setTtsVoice(saved.ttsVoice);
      if (typeof saved.ttsVol === "number") setTtsVol(saved.ttsVol);
      if (typeof saved.ttsPitch === "number") setTtsPitch(saved.ttsPitch);
      if (typeof saved.ttsEmotion === "string") setTtsEmotion(saved.ttsEmotion);
      if (typeof saved.vadThreshold === "number") setVadThreshold(saved.vadThreshold);
      if (typeof saved.silenceMs === "number") setSilenceMs(saved.silenceMs);
    } catch {
      // ignore corrupted localStorage
    }
  }, []);

  useEffect(() => {
    try {
      window.localStorage.setItem(
        VOICE_SETTINGS_KEY,
        JSON.stringify({ ttsSpeed, ttsVoice, ttsVol, ttsPitch, ttsEmotion, vadThreshold, silenceMs }),
      );
    } catch {
      // ignore quota errors
    }
  }, [ttsSpeed, ttsVoice, ttsVol, ttsPitch, ttsEmotion, vadThreshold, silenceMs]);
  useEffect(() => {
    linkedTaskIdRef.current = linkedTaskId;
  }, [linkedTaskId]);
  useEffect(() => {
    activeSessionIdRef.current = activeSessionId;
  }, [activeSessionId]);
  useEffect(() => {
    sessionModeRef.current = sessionMode;
  }, [sessionMode]);
  useEffect(() => {
    handsFreeRef.current = handsFree;
  }, [handsFree]);
  useEffect(() => {
    statusRef.current = status;
  }, [status]);
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const stopPlayback = useCallback(() => {
    playAbortRef.current = true;
    if (currentAudioRef.current) {
      currentAudioRef.current.pause();
      currentAudioRef.current.currentTime = 0;
      currentAudioRef.current = null;
    }
  }, []);

  // Load TTS voice config & optional ?taskId= checkpoint on mount
  useEffect(() => {
    if (didInitRef.current) return;
    didInitRef.current = true;
    if (typeof window === "undefined") return;

    void (async () => {
      try {
        const cfg = await getJson<VoiceTtsConfigView>("/api/inquiry-v2/voice/tts");
        setTtsConfig(cfg);
      } catch {
        setTtsConfig({
          ok: true,
          provider: "qwen_warm_24k",
          voice: "longanhuan_v3.1",
          minimax_configured: false,
        });
      }

      const params = new URLSearchParams(window.location.search);
      const modeParam = params.get("mode");
      if (modeParam === "offline") {
        setSessionMode("offline");
      }
      const taskIdParam = params.get("taskId");
      const supplierIdParam = params.get("supplierId");
      if (!taskIdParam) return;

      setBusyInit(true);
      setError(null);
      try {
        const detail = await getJson<TaskDetailOut>(
          `/api/inquiry-v2/tasks/${encodeURIComponent(taskIdParam)}`,
        );
        if (!detail.found || !detail.task) {
          setError(`未在 SQLite Checkpointer 中找到任务 ${taskIdParam}`);
          return;
        }
        const task = detail.task;
        const sessions: SupplierSessionRecordView[] = detail.sessions ?? [];
        const matchedSession =
          (supplierIdParam
            ? [...sessions].reverse().find((s) => s.supplier_id === supplierIdParam && s.state != null)
            : undefined) ?? [...sessions].reverse().find((s) => s.state != null);

        // Restore session messages & ledger immediately alongside linked task metadata
        if (matchedSession && matchedSession.state) {
          setSessionState(matchedSession.state);
          setActiveSessionId(matchedSession.session_id);
          setGoalState(deriveGoalState(matchedSession.state));
          setMessages(extractMessagesFromState(matchedSession.state));
          setSyncNotice(
            `已同步任务「${task.title.slice(0, 26)}」v${task.revision} 与供应商会话（SQLite Checkpointer 双向写入已开启）`,
          );
        } else {
          setSyncNotice(
            `已关联任务「${task.title.slice(0, 26)}」v${task.revision}，点击「📞 开始模拟通话」后自动写回 SQLite`,
          );
        }

        setLinkedTask(task);
        setLinkedTaskId(task.task_id);
        setRequestText(task.spec.objective);

        const planOut = await postJson<{ ok: boolean; call_tasks: CallTaskView[] }>(
          "/api/inquiry-v2/plan",
          { spec: task.spec },
        );
        setCallTasks(planOut.call_tasks);

        if (supplierIdParam) {
          const idx = planOut.call_tasks.findIndex((t) => t.supplier.supplier_id === supplierIdParam);
          if (idx >= 0) setSelectedTaskIdx(idx);
        } else if (matchedSession) {
          const idx = planOut.call_tasks.findIndex(
            (t) => t.supplier.supplier_id === matchedSession.supplier_id,
          );
          if (idx >= 0) setSelectedTaskIdx(idx);
        }
      } catch (err) {
        setError(`加载联动任务失败：${String(err)}`);
      } finally {
        setBusyInit(false);
      }
    })();
  }, []);

  /** Play AI reply sentence-by-sentence with parallel TTS pre-fetch. Returns first-sentence TTS ms + provider. */
  const speakPipelined = useCallback(
    async (text: string): Promise<{ firstMs: number; provider: string }> => {
      stopPlayback();
      playAbortRef.current = false;
      const fallbackProv = ttsConfig?.provider ?? "qwen_warm_24k";
      const sentences = splitSentences(text);
      if (!sentences.length) return { firstMs: 0, provider: fallbackProv };

      if (sessionModeRef.current === "offline") {
        setStatus(handsFreeRef.current ? "listening" : "idle");
        return { firstMs: 0, provider: fallbackProv };
      }

      setStatus("speaking");
      const started = performance.now();
      try {
        const promises = sentences.map((s) =>
          postJson<{
            ok: boolean;
            audio_base64?: string;
            audio_mime?: string;
            provider?: string;
            tts_latency_ms?: number;
          }>("/api/inquiry-v2/voice/tts", {
            text: s,
            speed: ttsSpeed,
            voice_id: ttsVoice.trim() || undefined,
            vol: ttsVol,
            pitch: ttsPitch,
            emotion: ttsEmotion || undefined,
          }),
        );

        let firstMs = 0;
        let provider: string = fallbackProv;
        for (let i = 0; i < promises.length; i++) {
          if (playAbortRef.current) break;
          const res = await promises[i];
          if (i === 0) {
            firstMs = Math.round(performance.now() - started);
            provider = res.provider || fallbackProv;
          }
          if (playAbortRef.current || !res.audio_base64) break;
          await new Promise<void>((resolve) => {
            const audio = new Audio(`data:${res.audio_mime || "audio/wav"};base64,${res.audio_base64}`);
            currentAudioRef.current = audio;
            audio.onended = () => resolve();
            audio.onerror = () => resolve();
            void audio.play().catch(() => resolve());
          });
        }
        currentAudioRef.current = null;
        if (!playAbortRef.current) {
          setStatus(handsFreeRef.current ? "listening" : "idle");
        }
        return { firstMs, provider };
      } catch {
        currentAudioRef.current = null;
        setStatus(handsFreeRef.current ? "listening" : "idle");
        return { firstMs: 0, provider: fallbackProv };
      }
    },
    [stopPlayback, ttsConfig?.provider, ttsSpeed, ttsVoice, ttsVol, ttsPitch, ttsEmotion],
  );

  const handleTestVoice = useCallback(async () => {
    setTestingVoice(true);
    setError(null);
    try {
      await speakPipelined("喂你好，请问这边工作站租赁能做吗？<#0.25#>带 4070 和 4090 那种。");
    } catch (err) {
      setError(`试听失败：${String(err)}`);
    } finally {
      setTestingVoice(false);
    }
  }, [speakPipelined]);

  const handleResetVoiceSettings = useCallback(() => {
    setTtsVoice("");
    setTtsSpeed(0.95);
    setTtsVol(1.0);
    setTtsPitch(0);
    setTtsEmotion("");
    setVadThreshold(0.025);
    setSilenceMs(750);
  }, []);

  const sendTurnText = useCallback(
    async (
      supplierText: string,
      opts?: { wavMs?: number; asrMs?: number; hotwords?: string[]; fromVoice?: boolean },
    ) => {
      const cur = sessionStateRef.current;
      const clean = supplierText.trim();
      if (!cur || !clean) return;

      setMessages((prev) => [
        ...prev,
        {
          id: `u_${Date.now()}`,
          role: "supplier",
          text: clean,
          meta: opts?.fromVoice ? `🎤 语音识别 ${opts.asrMs ?? 0}ms` : "⌨️ 文字输入",
          hotwords: opts?.hotwords,
        },
      ]);

      setStatus("llm");
      setError(null);
      const llmStart = performance.now();
      try {
        const turnOut = await postJson<SessionTurnOut>("/api/inquiry-v2/session/turn", {
          state: cur,
          supplier_text: clean,
          persist: Boolean(linkedTaskIdRef.current),
          task_id: linkedTaskIdRef.current ?? undefined,
          session_id: activeSessionIdRef.current ?? undefined,
        });
        const llmMs = Math.round(turnOut.llm_latency_ms ?? performance.now() - llmStart);
        setSessionState(turnOut.state);
        setGoalState(turnOut.goal_state);
        if (linkedTaskIdRef.current) {
          setSyncNotice(`本轮对话与账本已实时写入 SQLite（taskId=${linkedTaskIdRef.current}）`);
        }

        if (turnOut.agent_reply) {
          const msgId = `a_${Date.now()}`;
          setMessages((prev) => [
            ...prev,
            {
              id: msgId,
              role: "agent",
              text: turnOut.agent_reply,
              meta: `LLM ${llmMs}ms · 合成语音中…`,
            },
          ]);
          const { firstMs, provider } = await speakPipelined(turnOut.agent_reply);
          const wavMs = opts?.wavMs ?? 0;
          const asrMs = opts?.asrMs ?? 0;
          setMetrics({
            wavMs,
            asrMs,
            llmMs,
            ttsFirstMs: firstMs,
            totalFirstAudioMs: Math.round(wavMs + asrMs + llmMs + firstMs),
            provider,
          });
          setMessages((prev) =>
            prev.map((m) =>
              m.id === msgId ? { ...m, meta: `LLM ${llmMs}ms · 首句TTS ${firstMs}ms (${provider})` } : m,
            ),
          );
        } else {
          setStatus(handsFreeRef.current ? "listening" : "idle");
        }
      } catch (err) {
        setError(String(err));
        setStatus(handsFreeRef.current ? "listening" : "idle");
      }
    },
    [speakPipelined],
  );

  const flushAudioToAsr = useCallback(async () => {
    const chunks = pcmChunksRef.current;
    pcmChunksRef.current = [];
    const sampleRate = audioCtxRef.current?.sampleRate || 48000;
    if (!chunks.length) {
      setStatus(handsFreeRef.current ? "listening" : "idle");
      return;
    }
    const wavStart = performance.now();
    const audioBase64 = encodeWav16kBase64(chunks, sampleRate);
    const wavMs = Math.round(performance.now() - wavStart);

    setStatus("asr");
    setError(null);
    try {
      const asrRes = await postJson<{
        ok: boolean;
        text: string;
        raw_text: string;
        hotword_fixes: string[];
        asr_latency_ms: number;
      }>("/api/inquiry-v2/voice/asr", { audio_base64: audioBase64 });

      if (!asrRes.text.trim()) {
        setStatus(handsFreeRef.current ? "listening" : "idle");
        return;
      }
      await sendTurnText(asrRes.text, {
        wavMs,
        asrMs: Math.round(asrRes.asr_latency_ms),
        hotwords: asrRes.hotword_fixes,
        fromVoice: true,
      });
    } catch (err) {
      setError(`ASR 失败：${String(err)}`);
      setStatus(handsFreeRef.current ? "listening" : "idle");
    }
  }, [sendTurnText]);

  const ensureMicOpen = useCallback(async () => {
    if (audioCtxRef.current && streamRef.current) return;
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    const ctx = new AudioContext();
    const source = ctx.createMediaStreamSource(stream);
    const proc = ctx.createScriptProcessor(4096, 1, 1);

    proc.onaudioprocess = (ev) => {
      const input = ev.inputBuffer.getChannelData(0);
      let sum = 0;
      for (let i = 0; i < input.length; i++) sum += input[i] * input[i];
      const rms = Math.sqrt(sum / input.length);
      setMicLevel(Math.min(1, rms * 8));

      if (handsFreeRef.current && sessionStateRef.current) {
        if (rms > vadThreshold) {
          if (statusRef.current === "speaking" && rms > vadThreshold * 1.6) {
            stopPlayback();
            setStatus("listening");
          }
          if (statusRef.current === "listening" || statusRef.current === "idle") {
            speechDetectedRef.current = true;
            lastSpeechAtRef.current = performance.now();
            pcmChunksRef.current.push(new Float32Array(input));
          }
        } else if (speechDetectedRef.current) {
          pcmChunksRef.current.push(new Float32Array(input));
          if (performance.now() - lastSpeechAtRef.current >= silenceMs) {
            speechDetectedRef.current = false;
            if (statusRef.current === "listening" || statusRef.current === "idle") {
              void flushAudioToAsr();
            }
          }
        }
      } else if (isRecordingRef.current) {
        pcmChunksRef.current.push(new Float32Array(input));
      }
    };

    source.connect(proc);
    proc.connect(ctx.destination);
    streamRef.current = stream;
    audioCtxRef.current = ctx;
    processorRef.current = proc;
  }, [flushAudioToAsr, silenceMs, stopPlayback, vadThreshold]);

  const startPushToTalk = useCallback(async () => {
    if (!sessionStateRef.current) return;
    stopPlayback();
    try {
      await ensureMicOpen();
      if (audioCtxRef.current?.state === "suspended") {
        await audioCtxRef.current.resume();
      }
      pcmChunksRef.current = [];
      isRecordingRef.current = true;
      setStatus("listening");
    } catch (err) {
      setError(`无法打开麦克风：${String(err)}`);
    }
  }, [ensureMicOpen, stopPlayback]);

  const stopPushToTalk = useCallback(() => {
    if (!isRecordingRef.current) return;
    isRecordingRef.current = false;
    void flushAudioToAsr();
  }, [flushAudioToAsr]);

  const toggleHandsFree = useCallback(async () => {
    if (handsFree) {
      setHandsFree(false);
      vadActiveRef.current = false;
      speechDetectedRef.current = false;
      pcmChunksRef.current = [];
      setStatus("idle");
      return;
    }
    try {
      await ensureMicOpen();
      if (audioCtxRef.current?.state === "suspended") {
        await audioCtxRef.current.resume();
      }
      pcmChunksRef.current = [];
      speechDetectedRef.current = false;
      setHandsFree(true);
      vadActiveRef.current = true;
      setStatus("listening");
    } catch (err) {
      setError(`开启免按键语音失败：${String(err)}`);
    }
  }, [ensureMicOpen, handsFree]);

  // Spacebar push-to-talk shortcut
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.code !== "Space" || e.repeat) return;
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      e.preventDefault();
      void startPushToTalk();
    };
    const onKeyUp = (e: KeyboardEvent) => {
      if (e.code !== "Space") return;
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      e.preventDefault();
      stopPushToTalk();
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
    };
  }, [startPushToTalk, stopPushToTalk]);

  // Cleanup mic on unmount
  useEffect(() => {
    return () => {
      stopPlayback();
      processorRef.current?.disconnect();
      streamRef.current?.getTracks().forEach((t) => t.stop());
      void audioCtxRef.current?.close();
    };
  }, [stopPlayback]);

  /** Initialize call tasks & start a live/offline voice call immediately, synced to SQLite. */
  const handleStartCall = useCallback(async () => {
    setBusyInit(true);
    setError(null);
    setFinishOut(null);
    stopPlayback();
    try {
      let tasks = callTasks;
      let taskId = linkedTaskId;
      if (!tasks.length) {
        const intakeOut = await postJson<{ ok: boolean; result: IntakeResultView }>(
          "/api/inquiry-v2/intake",
          { request: requestText, mode: sessionMode },
        );
        // Save task to SQLite Checkpointer so voice room & /consult-v2 share the same taskId
        await postJson("/api/inquiry-v2/tasks", {
          spec: intakeOut.result.spec,
          title: requestText.trim().slice(0, 60) || intakeOut.result.spec.objective,
        });
        taskId = intakeOut.result.spec.task_id;
        setLinkedTaskId(taskId);
        if (typeof window !== "undefined") {
          const url = new URL(window.location.href);
          url.searchParams.set("taskId", taskId);
          window.history.replaceState({}, "", url.toString());
        }
        const planOut = await postJson<{ ok: boolean; call_tasks: CallTaskView[] }>(
          "/api/inquiry-v2/plan",
          { result: intakeOut.result },
        );
        tasks = planOut.call_tasks;
        setCallTasks(tasks);
      }
      const chosen = tasks[selectedTaskIdx] || tasks[0];
      const startOut = await postJson<SessionStartOut>("/api/inquiry-v2/session/start", {
        task: chosen,
        mode: sessionMode,
        persist: Boolean(taskId),
        task_id: taskId ?? undefined,
        session_id: chosen.call_task_id,
      });
      setSessionState(startOut.state);
      setActiveSessionId(chosen.call_task_id);
      setGoalState(startOut.goal_state);
      setMessages([
        {
          id: `open_${Date.now()}`,
          role: "agent",
          text: startOut.opening_text,
          meta: `开场白 · ${chosen.supplier.name}`,
        },
      ]);
      if (taskId) {
        setSyncNotice(`已写入 SQLite Checkpointer（taskId=${taskId} · session=${chosen.call_task_id}）`);
      }
      await speakPipelined(startOut.opening_text);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusyInit(false);
    }
  }, [callTasks, linkedTaskId, requestText, selectedTaskIdx, sessionMode, speakPipelined, stopPlayback]);

  const handleFinishCall = useCallback(async () => {
    if (!sessionState) return;
    stopPlayback();
    setHandsFree(false);
    try {
      const out = await postJson<SessionFinishOut>("/api/inquiry-v2/session/finish", {
        state: sessionState,
        persist: Boolean(linkedTaskId),
        task_id: linkedTaskId ?? undefined,
        session_id: activeSessionId ?? undefined,
      });
      setFinishOut(out);
      setGoalState(out.goal_state);
      setMessages((prev) => [
        ...prev,
        {
          id: `sys_${Date.now()}`,
          role: "system",
          text: `通话已结束并核验完成（已同步 SQLite）：共提取 ${out.call_result.offers.length} 条报价，待跟进：${out.call_result.followup_required ? out.call_result.followup_reason || "是" : "无"}。`,
        },
      ]);
    } catch (err) {
      setError(String(err));
    }
  }, [activeSessionId, linkedTaskId, sessionState, stopPlayback]);

  const items: LedgerGoalRow[] = extractLedgerGoals(sessionState);
  const answeredCount = goalState?.progress.done ?? items.filter((g) => g.status === "answered").length;
  const activeProvider = metrics?.provider || ttsConfig?.provider || "qwen_warm_24k";
  const backHref = linkedTaskId
    ? `/consult-v2?taskId=${encodeURIComponent(linkedTaskId)}`
    : "/consult-v2";

  return (
    <main className="vs-shell">
      <style>{VOICE_CSS}</style>

      <header className="vs-top">
        <div>
          <div className="vs-eyebrow">Inquiry Agent V2 · Milestone 7 · 流畅语音调试室</div>
          <h1 className="vs-title">🎤 网页语音模拟通话（低延迟直连）</h1>
          <div className="vs-sub">
            16k WAV 浏览器直编 · Node 直连千问 ASR · 暖启动分句并行 TTS · 支持免按键 VAD 与 SQLite 双向同步
          </div>
        </div>
        <div className="vs-top-right">
          <Link href="/consult" className="vs-link-btn" data-testid="back-to-console-link">
            ← 返回询价工作台
          </Link>
          <span
            className={`vs-tts-badge ${activeProvider === "minimax_moss" ? "vs-tts-minimax" : "vs-tts-qwen"}`}
            data-testid="tts-provider-badge"
            title={
              ttsConfig?.minimax_configured
                ? `MiniMax 已配置（voice=${ttsConfig.voice}）`
                : `未检测到 MINIMAX_API_KEY，当前使用 ${activeProvider}（voice=${ttsConfig?.voice ?? "longanhuan_v3.1"}）`
            }
          >
            🔊 TTS 音色：{activeProvider}
          </span>
          <button
            type="button"
            className={`vs-btn ${settingsOpen ? "vs-btn-live" : ""}`}
            onClick={() => setSettingsOpen((v) => !v)}
            data-testid="voice-settings-toggle"
          >
            ⚙️ 语音设置
          </button>
          <Link href={backHref} className="vs-link-btn" data-testid="back-to-workbench-link">
            ← 返回三栏工作台{linkedTaskId ? "（同步当前任务）" : ""}
          </Link>
        </div>
      </header>

      {settingsOpen && (
        <section className="vs-settings-panel" data-testid="voice-settings-panel">
          <div className="vs-settings-grid">
            <label className="vs-set-item">
              <span>音色</span>
              <select
                className="vs-select"
                value={VOICE_PRESETS.some((p) => p.id === ttsVoice) ? ttsVoice : "__custom__"}
                onChange={(e) => {
                  if (e.target.value !== "__custom__") setTtsVoice(e.target.value);
                }}
              >
                {VOICE_PRESETS.map((p) => (
                  <option key={p.id || "default"} value={p.id}>
                    {p.label}
                  </option>
                ))}
                <option value="__custom__">自定义 voice_id…</option>
              </select>
            </label>

            <label className="vs-set-item">
              <span>自定义 voice_id（选填）</span>
              <input
                className="vs-text-input"
                value={ttsVoice}
                onChange={(e) => setTtsVoice(e.target.value)}
                placeholder="留空走默认，或贴 moss_audio_..."
              />
            </label>

            <label className="vs-set-item">
              <span>语速：<b>{ttsSpeed.toFixed(2)}x</b></span>
              <input
                type="range"
                min={0.7}
                max={1.3}
                step={0.05}
                value={ttsSpeed}
                onChange={(e) => setTtsSpeed(Number(e.target.value))}
              />
            </label>

            <label className="vs-set-item">
              <span>音量：<b>{ttsVol.toFixed(1)}</b></span>
              <input
                type="range"
                min={0.6}
                max={1.8}
                step={0.1}
                value={ttsVol}
                onChange={(e) => setTtsVol(Number(e.target.value))}
              />
            </label>

            <label className="vs-set-item">
              <span>情感</span>
              <select
                className="vs-select"
                value={ttsEmotion}
                onChange={(e) => setTtsEmotion(e.target.value)}
              >
                <option value="">自动推断（推荐）</option>
                <option value="calm">calm · 沉稳</option>
                <option value="happy">happy · 轻快</option>
                <option value="neutral">neutral · 中性</option>
              </select>
            </label>

            <label className="vs-set-item">
              <span>音高：<b>{ttsPitch > 0 ? `+${ttsPitch}` : ttsPitch}</b></span>
              <input
                type="range"
                min={-4}
                max={4}
                step={1}
                value={ttsPitch}
                onChange={(e) => setTtsPitch(Number(e.target.value))}
              />
            </label>

            <label className="vs-set-item">
              <span>VAD 灵敏度：<b>{vadThreshold.toFixed(3)}</b></span>
              <input
                type="range"
                min={0.01}
                max={0.06}
                step={0.005}
                value={vadThreshold}
                onChange={(e) => setVadThreshold(Number(e.target.value))}
              />
            </label>

            <label className="vs-set-item">
              <span>静音断句：<b>{silenceMs}ms</b></span>
              <input
                type="range"
                min={400}
                max={1500}
                step={50}
                value={silenceMs}
                onChange={(e) => setSilenceMs(Number(e.target.value))}
              />
            </label>
          </div>
          <div className="vs-settings-actions">
            <button
              type="button"
              className="vs-btn vs-btn-primary"
              disabled={testingVoice}
              onClick={() => void handleTestVoice()}
            >
              {testingVoice ? "试听中…" : "🔊 试听当前设置"}
            </button>
            <button type="button" className="vs-btn" onClick={handleResetVoiceSettings}>
              ↺ 恢复默认
            </button>
            <span className="vs-set-hint">已自动保存在浏览器本地，实时生效于下一次播报</span>
          </div>
        </section>
      )}

      {linkedTask && (
        <div className="vs-sync-bar" data-testid="voice-linked-task">
          <span>
            🔗 联动任务：<strong>{linkedTask.title}</strong> ·{" "}
            <code className="vs-mono">{linkedTask.task_id}</code> · <strong>v{linkedTask.revision}</strong>
          </span>
          <span className="vs-sync-pill">SQLite Checkpointer 双向同步</span>
        </div>
      )}

      {syncNotice && !linkedTask && (
        <div className="vs-sync-bar" data-testid="voice-sync-notice">
          <span>💾 {syncNotice}</span>
        </div>
      )}

      {error && <div className="vs-error">⚠ {error}</div>}

      {/* Top Setup & Mode Toolbar */}
      <section className="vs-toolbar">
        <input
          className="vs-req-input"
          value={requestText}
          onChange={(e) => {
            setRequestText(e.target.value);
            setCallTasks([]);
          }}
          placeholder="输入任意询价需求（工作站租赁 / 空压机 / 保洁…）"
        />
        <select
          className="vs-select"
          value={sessionMode}
          onChange={(e) => setSessionMode(e.target.value as "live" | "offline")}
          aria-label="语音调试模式"
        >
          <option value="live">活交互（真大模型）</option>
          <option value="offline">离线自测（0-Token）</option>
        </select>
        {callTasks.length > 0 && (
          <select
            className="vs-select"
            value={selectedTaskIdx}
            onChange={(e) => setSelectedTaskIdx(Number(e.target.value))}
          >
            {callTasks.map((t, i) => (
              <option key={t.call_task_id} value={i}>
                {t.supplier.name}
              </option>
            ))}
          </select>
        )}
        <button className="vs-btn vs-btn-primary" onClick={() => void handleStartCall()} disabled={busyInit}>
          {busyInit ? "接通中…" : sessionState ? "↻ 重新拨通" : "📞 开始模拟通话"}
        </button>
        {sessionState && (
          <button className="vs-btn vs-btn-danger" onClick={() => void handleFinishCall()}>
            ■ 结束并核验
          </button>
        )}
      </section>

      {/* Main 2-Column Studio */}
      <div className="vs-grid">
        {/* Left: Spacious Voice Conversation + Controls */}
        <section className="vs-chat-panel">
          <div className="vs-chat-head">
            <span className={`vs-dot vs-dot-${status}`} />
            <strong>
              {status === "listening"
                ? "正在聆听（说话中…）"
                : status === "asr"
                  ? "识别语音中…"
                  : status === "llm"
                    ? "AI 思考并记账中…"
                    : status === "speaking"
                      ? "AI 播报中（开口说话可打断）"
                      : sessionState
                        ? "通话就绪（按住空格键或开启免按键模式）"
                        : "请先点击上方「📞 开始模拟通话」"}
            </strong>
            {status === "speaking" && (
              <button className="vs-btn-sm" onClick={stopPlayback}>
                ✋ 立即打断
              </button>
            )}
          </div>

          <div className="vs-messages">
            {messages.length === 0 && (
              <div className="vs-empty">
                点击「📞 开始模拟通话」，AI 会先说开场白并自动语音播报。你可以扮演供应商直接开口说话！
              </div>
            )}
            {messages.map((m) => (
              <div key={m.id} className={`vs-bubble vs-b-${m.role}`}>
                <div className="vs-b-meta">
                  <span>{m.role === "agent" ? "AI 采购员" : m.role === "supplier" ? "你（供应商）" : "系统"}</span>
                  {m.meta && <span>{m.meta}</span>}
                </div>
                <div className="vs-b-text">{m.text}</div>
                {m.hotwords && m.hotwords.length > 0 && (
                  <div className="vs-hotwords">热词纠偏：{m.hotwords.join(" · ")}</div>
                )}
              </div>
            ))}
            <div ref={chatEndRef} />
          </div>

          {/* Real-time Latency Telemetry & Active TTS Provider */}
          <div className="vs-metrics" data-testid="voice-telemetry-bar">
            {metrics ? (
              <>
                <span>WAV直编 <b>{metrics.wavMs}ms</b></span>
                <span>ASR <b>{metrics.asrMs}ms</b></span>
                <span>LLM <b>{metrics.llmMs}ms</b></span>
                <span>首句TTS <b>{metrics.ttsFirstMs}ms</b></span>
                <span className="vs-m-total">总首音 <b>{metrics.totalFirstAudioMs}ms</b></span>
              </>
            ) : (
              <span>等待首轮通话耗时采集…</span>
            )}
            <span className="vs-m-prov">{activeProvider}</span>
          </div>

          {/* Voice Control Deck */}
          <div className="vs-controls">
            <div className="vs-voice-row">
              <button
                className={`vs-ptt ${status === "listening" && !handsFree ? "vs-ptt-active" : ""}`}
                disabled={!sessionState || handsFree}
                onMouseDown={() => void startPushToTalk()}
                onMouseUp={stopPushToTalk}
                onMouseLeave={stopPushToTalk}
                onTouchStart={(e) => {
                  e.preventDefault();
                  void startPushToTalk();
                }}
                onTouchEnd={stopPushToTalk}
              >
                🎤 按住说话（或按住空格键）
              </button>

              <button
                className={`vs-btn ${handsFree ? "vs-btn-live" : ""}`}
                disabled={!sessionState}
                onClick={() => void toggleHandsFree()}
              >
                {handsFree ? "🟢 免按键对话已开启（点击关闭）" : "⚡ 开启免按键自动对话 (VAD)"}
              </button>

              <div className="vs-meter-wrap" title="麦克风实时音量">
                <div className="vs-meter-fill" style={{ width: `${Math.round(micLevel * 100)}%` }} />
              </div>
            </div>

            {/* Tuning Sliders */}
            <div className="vs-tuning">
              <label>
                静音断句 {silenceMs}ms
                <input
                  type="range"
                  min={400}
                  max={1500}
                  step={50}
                  value={silenceMs}
                  onChange={(e) => setSilenceMs(Number(e.target.value))}
                />
              </label>
              <label>
                VAD 灵敏度 {vadThreshold.toFixed(3)}
                <input
                  type="range"
                  min={0.01}
                  max={0.08}
                  step={0.005}
                  value={vadThreshold}
                  onChange={(e) => setVadThreshold(Number(e.target.value))}
                />
              </label>
              <label>
                TTS 语速 {ttsSpeed.toFixed(1)}x
                <input
                  type="range"
                  min={0.9}
                  max={1.5}
                  step={0.1}
                  value={ttsSpeed}
                  onChange={(e) => setTtsSpeed(Number(e.target.value))}
                />
              </label>
            </div>

            {/* Quick Text Fallback + Sample Pills */}
            <div className="vs-pills">
              {QUICK_SUPPLIER_LINES.map((line, idx) => (
                <button
                  key={idx}
                  className="vs-pill"
                  disabled={!sessionState || status === "llm"}
                  onClick={() => void sendTurnText(line)}
                >
                  {line.slice(0, 16)}…
                </button>
              ))}
            </div>
            <div className="vs-text-row">
              <input
                className="vs-text-input"
                value={textInput}
                disabled={!sessionState || status === "llm"}
                onChange={(e) => setTextInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && textInput.trim()) {
                    const t = textInput;
                    setTextInput("");
                    void sendTurnText(t);
                  }
                }}
                placeholder="也可以随时打字回复（按 Enter 发送，AI 会同步更新 SQLite 账本）…"
              />
              <button
                className="vs-btn vs-btn-primary"
                disabled={!sessionState || !textInput.trim() || status === "llm"}
                onClick={() => {
                  const t = textInput;
                  setTextInput("");
                  void sendTurnText(t);
                }}
              >
                发送
              </button>
            </div>
          </div>
        </section>

        {/* Right: Live Goal Manager 6-State Ledger */}
        <aside className="vs-ledger-panel">
          <div className="vs-ledger-head">
            <h2>实时 Goal Manager 账本</h2>
            <span className="vs-count">
              {answeredCount} / {items.length} 已答
            </span>
          </div>

          <div className="vs-ledger-list">
            {items.length === 0 && (
              <div className="vs-empty">通话开始后，这里会实时跳动展示所有目标字段与原话证据。</div>
            )}
            {items.map((g) => {
              const badge = GOAL_BADGE[g.status] || GOAL_BADGE.pending;
              return (
                <div key={g.key} className={`vs-goal-row ${g.is_dynamic ? "vs-goal-dynamic" : ""}`}>
                  <div className="vs-goal-top">
                    <span className="vs-goal-title">
                      {g.is_dynamic && <span className="vs-dyn-badge">⚡ 新派生追问</span>}
                      {g.offer_label !== "supplier" ? `[${g.offer_label}] ` : ""}
                      {g.label}
                    </span>
                    <span className="vs-badge" style={{ borderColor: badge.color, color: badge.color }}>
                      {badge.label}
                    </span>
                  </div>
                  {g.value != null && <div className="vs-goal-val">值：{String(g.value)}</div>}
                  {g.evidence && <div className="vs-goal-ev">“{g.evidence}”</div>}
                </div>
              );
            })}
          </div>

          {finishOut && (
            <div className="vs-finish-card">
              <strong>✅ 话后核验结果</strong>
              <div>有效报价：{finishOut.call_result.offers.length} 条</div>
              <div>业务匹配：{finishOut.call_result.business_match}</div>
              <div>挂断原因：{finishOut.call_result.hangup_reason}</div>
            </div>
          )}
        </aside>
      </div>
    </main>
  );
}

const VOICE_CSS = `
:root { --bg: #f4f1ea; --card: #ffffff; --line: #e4ded3; --ink: #1d1a16; --muted: #746d64; --accent: #c0431d; }
* { box-sizing: border-box; }
input[type="range"] { accent-color: var(--accent); }
body { margin: 0; background: var(--bg); color: var(--ink); font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }
.vs-shell { max-width: 1440px; margin: 0 auto; padding: 18px 24px 32px; display: flex; flex-direction: column; gap: 12px; min-height: 100vh; }
.vs-top { display: flex; justify-content: space-between; align-items: center; gap: 12px; border-bottom: 1px solid var(--line); padding-bottom: 12px; flex-wrap: wrap; }
.vs-top-right { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.vs-eyebrow { font-size: 11px; letter-spacing: .12em; text-transform: uppercase; color: var(--accent); }
.vs-title { margin: 4px 0; font-size: 22px; }
.vs-sub { font-size: 13px; color: var(--muted); }
.vs-tts-badge { font-size: 12px; font-weight: 700; padding: 6px 12px; border-radius: 999px; border: 1px solid var(--line); font-family: ui-monospace, Menlo, monospace; }
.vs-tts-minimax { color: #96600a; border-color: #b45309; background: rgba(150,96,10,0.12); }
.vs-tts-qwen { color: #2b5f8a; border-color: #2b5f8a; background: rgba(43,95,138,0.12); }
.vs-link-btn { color: var(--ink); text-decoration: none; border: 1px solid var(--line); padding: 8px 14px; border-radius: 8px; background: var(--card); font-size: 13px; }
.vs-link-btn:hover { border-color: var(--accent); }
.vs-sync-bar { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; background: rgba(192,67,29,0.08); border: 1px solid rgba(192,67,29,0.35); color: #8c3113; padding: 8px 14px; border-radius: 10px; font-size: 12.5px; }
.vs-sync-pill { font-size: 11px; padding: 2px 9px; border-radius: 999px; border: 1px solid rgba(192,67,29,0.45); color: #8c3113; }
.vs-mono { font-family: ui-monospace, Menlo, monospace; font-size: 12px; }
.vs-error { background: #fbe5e3; border: 1px solid #b3261e; color: #8c1d18; padding: 10px 14px; border-radius: 8px; font-size: 13px; }
.vs-toolbar { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; background: var(--card); border: 1px solid var(--line); padding: 12px; border-radius: 12px; }
.vs-req-input { flex: 1; min-width: 260px; background: #ffffff; border: 1px solid var(--line); color: var(--ink); padding: 9px 12px; border-radius: 8px; font-size: 14px; }
.vs-select { background: #ffffff; border: 1px solid var(--line); color: var(--ink); padding: 9px 12px; border-radius: 8px; font-size: 13px; }
.vs-btn { border: 1px solid var(--line); background: #faf8f4; color: var(--ink); padding: 9px 14px; border-radius: 8px; cursor: pointer; font-size: 13px; font-weight: 600; }
.vs-btn:disabled { opacity: .45; cursor: not-allowed; }
.vs-btn-primary { background: #a23716; border-color: #c0431d; color: #fff; }
.vs-btn-danger { background: #8c1d18; border-color: #b3261e; color: #fff; }
.vs-btn-live { background: #8c3113; border-color: #c0431d; color: #f9e7df; }
.vs-btn-sm { margin-left: auto; border: 1px solid #b45309; background: #451a03; color: #96600a; padding: 4px 10px; border-radius: 6px; cursor: pointer; font-size: 12px; }
.vs-grid { display: grid; grid-template-columns: 1.75fr 1fr; gap: 16px; flex: 1; min-height: 600px; }
.vs-chat-panel, .vs-ledger-panel { background: var(--card); border: 1px solid var(--line); border-radius: 14px; display: flex; flex-direction: column; overflow: hidden; }
.vs-chat-head, .vs-ledger-head { padding: 12px 16px; border-bottom: 1px solid var(--line); display: flex; align-items: center; gap: 10px; font-size: 14px; }
.vs-ledger-head { justify-content: space-between; }
.vs-ledger-head h2 { margin: 0; font-size: 15px; }
.vs-count { font-size: 12px; color: var(--accent); background: #faf8f4; padding: 3px 9px; border-radius: 99px; }
.vs-dot { width: 10px; height: 10px; border-radius: 50%; background: #746d64; }
.vs-dot-listening { background: #c0431d; box-shadow: 0 0 10px #c0431d; }
.vs-dot-asr, .vs-dot-llm { background: #b45309; box-shadow: 0 0 10px #b45309; }
.vs-dot-speaking { background: #2b5f8a; box-shadow: 0 0 10px #2b5f8a; }
.vs-messages { flex: 1; overflow-y: auto; padding: 16px; display: flex; flex-direction: column; gap: 12px; max-height: 440px; }
.vs-empty { color: var(--muted); font-size: 13px; text-align: center; padding: 36px 16px; }
.vs-bubble { max-width: 82%; padding: 11px 14px; border-radius: 12px; line-height: 1.55; font-size: 14px; }
.vs-b-agent { align-self: flex-start; background: #f0ebe3; border: 1px solid #cfc7ba; }
.vs-b-supplier { align-self: flex-end; background: #e3edf6; border: 1px solid #2b5f8a; }
.vs-b-system { align-self: center; background: #f0ebe3; border: 1px dashed var(--line); font-size: 12.5px; color: var(--muted); }
.vs-b-meta { display: flex; justify-content: space-between; gap: 12px; font-size: 11px; color: var(--muted); margin-bottom: 4px; }
.vs-hotwords { margin-top: 6px; font-size: 11px; color: #8c3113; }
.vs-metrics { display: flex; gap: 14px; flex-wrap: wrap; padding: 8px 16px; background: #faf8f4; border-top: 1px solid var(--line); font-size: 12px; color: var(--muted); }
.vs-metrics b { color: var(--ink); font-weight: 600; }
.vs-m-total b { color: #c0431d; }
.vs-m-prov { margin-left: auto; color: #2b5f8a; font-family: ui-monospace, Menlo, monospace; font-weight: 600; }
.vs-controls { padding: 14px 16px; border-top: 1px solid var(--line); display: flex; flex-direction: column; gap: 10px; background: #f0ebe3; }
.vs-voice-row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.vs-ptt { flex: 1; min-width: 220px; padding: 13px 16px; border-radius: 10px; border: 1px solid #c0431d; background: #f0ebe3; color: #e2f2e8; font-size: 15px; font-weight: 650; cursor: pointer; user-select: none; }
.vs-ptt-active { background: #c0431d; color: #fff; box-shadow: 0 0 18px rgba(192,67,29,.45); }
.vs-ptt:disabled { opacity: .45; cursor: not-allowed; }
.vs-meter-wrap { width: 110px; height: 12px; background: #faf8f4; border: 1px solid var(--line); border-radius: 99px; overflow: hidden; }
.vs-meter-fill { height: 100%; background: linear-gradient(90deg, #c0431d, #b45309); transition: width 60ms linear; }
.vs-tuning { display: flex; gap: 16px; flex-wrap: wrap; font-size: 12px; color: var(--muted); }
.vs-tuning label { display: flex; align-items: center; gap: 6px; }
.vs-pills { display: flex; gap: 6px; flex-wrap: wrap; }
.vs-pill { border: 1px solid var(--line); background: #f9e7df; color: #8c3113; padding: 4px 10px; border-radius: 99px; font-size: 11.5px; cursor: pointer; }
.vs-pill:hover { border-color: var(--accent); color: #c0431d; }
.vs-text-row { display: flex; gap: 8px; }
.vs-text-input { flex: 1; background: #ffffff; border: 1px solid var(--line); color: var(--ink); padding: 9px 12px; border-radius: 8px; font-size: 13.5px; }
.vs-ledger-list { flex: 1; overflow-y: auto; padding: 12px; display: flex; flex-direction: column; gap: 8px; max-height: 600px; }
.vs-goal-row { background: #faf8f4; border: 1px solid var(--line); border-radius: 9px; padding: 9px 11px; font-size: 12.5px; }
.vs-goal-dynamic { border-color: rgba(150,96,10,0.55); background: rgba(251,191,36,0.08); }
.vs-dyn-badge { display: inline-block; margin-right: 6px; font-size: 10.5px; padding: 1px 6px; border-radius: 999px; color: #fcd34d; border: 1px solid rgba(150,96,10,0.55); background: rgba(251,191,36,0.16); }
.vs-goal-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.vs-goal-title { font-weight: 600; }
.vs-badge { font-size: 11px; border: 1px solid; padding: 1px 7px; border-radius: 99px; white-space: nowrap; }
.vs-goal-val { margin-top: 4px; color: #8c3113; }
.vs-goal-ev { margin-top: 3px; color: var(--muted); font-size: 11.5px; }
.vs-finish-card { margin: 12px; padding: 12px; border-radius: 10px; background: #faf8f4; border: 1px solid #c0431d; font-size: 13px; line-height: 1.7; }
.vs-settings-panel { background: var(--card); border: 1px solid #cfc7ba; border-radius: 12px; padding: 14px 16px; display: flex; flex-direction: column; gap: 12px; }
.vs-settings-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; }
.vs-set-item { display: flex; flex-direction: column; gap: 6px; font-size: 12.5px; color: var(--muted); }
.vs-set-item b { color: var(--ink); font-family: ui-monospace, Menlo, monospace; }
.vs-settings-actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; border-top: 1px solid var(--line); padding-top: 10px; }
.vs-set-hint { font-size: 12px; color: var(--muted); margin-left: auto; }
@media (max-width: 960px) { .vs-grid { grid-template-columns: 1fr; } }
`;
