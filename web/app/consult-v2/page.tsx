"use client";

/**
 * consult-v2 · 通用询价 Agent V2 三栏任务工作台（M3/T3.1 + M4/T4.3）
 *
 * 左栏 对话澄清（① 提出需求 + ② 关键澄清 + 动态目标字段）
 * 中栏 授权执行（③ 名单三源：种子 / M5 寻源 / 手动添加 + ④ L1 离线批量执行
 *      + ⑤ 活会话对练：自由聊天 / 快捷测试句 / 🎤 网页语音 / AI 自动对打）
 * 右栏 GoalState 与比价（⑥ 每轮实时六状态账本 + ⑦ 结束核验 → 60/40 比价
 *      + ⑧ 一键写入飞书多维表格与直达链接）
 *
 * 自测钩子：「一键端到端自测」走完 intake→plan→run→活会话→compare→publish 并断言
 * 确定性结果；URL 带 ?selftest=1 时挂载后自动执行（全程 offline 0-token）。
 * 严禁真实外呼；语音链路只在有麦克风与 ASR/TTS 凭证的真实浏览器中可用。
 */
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { feishuTableUrl } from "@/lib/feishu-schema";
import type {
  CallResultView,
  CallTaskView,
  ClarificationQuestion,
  CompareOut,
  DiscoveredCandidateView,
  GoalItemView,
  GoalStateView,
  GoalStatusValue,
  IntakeResultView,
  LedgerGoalView,
  LiveDirectiveView,
  LiveGoalStateView,
  LiveSessionStateJson,
  PublishResultView,
  RankedRowView,
  RunOut,
  SessionStartOut,
  SessionTurnOut,
  SessionVoiceTurnOut,
  SupplierRefView,
  VoiceLatencyView,
} from "@/lib/inquiry-v2/types";

const SELFTEST_REQUEST =
  "帮我找深圳能租4070和4090工作站的供应商，半年和一年都要问，最好有现货。";

const GOAL_STATUS_META: Record<GoalStatusValue, { label: string; cls: string }> = {
  answered: { label: "已答", cls: "cv2-badge cv2-b-answered" },
  partial: { label: "部分", cls: "cv2-badge cv2-b-partial" },
  deferred: { label: "待跟进", cls: "cv2-badge cv2-b-deferred" },
  pending: { label: "未问到", cls: "cv2-badge cv2-b-pending" },
  not_applicable: { label: "不适用", cls: "cv2-badge cv2-b-na" },
  declined: { label: "拒答", cls: "cv2-badge cv2-b-declined" },
};

const STOCK_LABEL: Record<string, string> = {
  in_stock: "现货",
  assemble: "需组装",
  transfer: "调货",
  out_of_stock: "无货",
};

/** 快捷测试句胶囊：覆盖 L1 验收五类关键场景。 */
const QUICK_LINES: { label: string; text: string }[] = [
  { label: "标准报价", text: "您好，两档都有现货：低配4070半年1100一年950，高配4090半年2100一年1850，都含税。" },
  { label: "未税800", text: "我们低配报价未税800一个月，开13%专票要另加税点。" },
  { label: "4090无货推5080", text: "高配4090没货了，有5080可以替代，一年租大概1500一个月含税。" },
  { label: "反套预算", text: "我们预算大概就800一个月，能做到吗？" },
  { label: "催付定金", text: "没问题的话今天就能付定金，你们什么时候能安排送装？" },
];

type Stage = "intake" | "clarify" | "ready" | "running" | "done";
type LiveMode = "live" | "offline";

interface SelftestCheck {
  name: string;
  pass: boolean;
  detail: string;
}

interface ChatMsg {
  id: number;
  role: "agent" | "supplier";
  text: string;
  meta?: string;
}

interface SessionRun {
  task: CallTaskView;
  state: LiveSessionStateJson | null;
  chat: ChatMsg[];
  goalState: LiveGoalStateView | null;
  ledgerGoals: LedgerGoalView[];
  changedKeys: Set<string>;
  hangupReason: string | null;
  canFinish: boolean;
  directive: LiveDirectiveView | null;
  latency: VoiceLatencyView | null;
}

async function postJson<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = (await res.json()) as T & { ok?: boolean; error?: string };
  if (!res.ok || data.ok !== true) {
    throw new Error(`${url} -> ${res.status} ${data.error ?? "unknown"}`);
  }
  return data;
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Rebuild the per-goal six-status ledger from the opaque JSON session state. */
function ledgerFromState(state: LiveSessionStateJson | null): LedgerGoalView[] {
  const goals =
    (state as { ledger?: { goals?: Record<string, LedgerGoalView> } } | null)?.ledger?.goals ?? {};
  return Object.values(goals).sort((a, b) => (a.offer_id + a.field_id).localeCompare(b.offer_id + b.field_id));
}

export default function ConsultV2Page() {
  const [request, setRequest] = useState("");
  const [mode, setMode] = useState<LiveMode>("live");
  const [intake, setIntake] = useState<IntakeResultView | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [callTasks, setCallTasks] = useState<CallTaskView[] | null>(null);
  const [authorized, setAuthorized] = useState(false);
  const [runOut, setRunOut] = useState<RunOut | null>(null);
  const [revealed, setRevealed] = useState(0);
  const [stage, setStage] = useState<Stage>("intake");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checks, setChecks] = useState<SelftestCheck[] | null>(null);
  const [selftestMs, setSelftestMs] = useState<number | null>(null);
  const revealedTimer = useRef<ReturnType<typeof setInterval> | null>(null);

  // —— 名单三源（种子 / M5 寻源 / 手动添加）——
  const [rosterSource, setRosterSource] = useState<"seed" | "custom">("seed");
  const [discovered, setDiscovered] = useState<DiscoveredCandidateView[] | null>(null);
  const [discoverKeywords, setDiscoverKeywords] = useState<string[]>([]);
  const [discoverNote, setDiscoverNote] = useState<string | null>(null);
  const [discoveredSel, setDiscoveredSel] = useState<Set<string>>(new Set());
  const [manualName, setManualName] = useState("");
  const [manualPhone, setManualPhone] = useState("");
  const [manualList, setManualList] = useState<SupplierRefView[]>([]);

  // —— 活会话对练 ——
  const [session, setSession] = useState<SessionRun | null>(null);
  const [supplierInput, setSupplierInput] = useState("");
  const [sessionResults, setSessionResults] = useState<CallResultView[]>([]);
  const [compareOut, setCompareOut] = useState<CompareOut | null>(null);
  const [publishOut, setPublishOut] = useState<PublishResultView | null>(null);
  const [recording, setRecording] = useState(false);
  const [voiceHint, setVoiceHint] = useState<string | null>(null);
  const [autoRunning, setAutoRunning] = useState(false);
  const chatEndRef = useRef<HTMLDivElement | null>(null);
  const prevStatusRef = useRef<Map<string, GoalStatusValue>>(new Map());
  const recorderRef = useRef<MediaRecorder | null>(null);
  const audioChunks = useRef<Blob[]>([]);
  const chatSeq = useRef(0);

  const questions: ClarificationQuestion[] = intake?.clarification_questions ?? [];

  const appendChat = useCallback((role: "agent" | "supplier", text: string, meta?: string) => {
    chatSeq.current += 1;
    return { id: chatSeq.current, role, text, meta } satisfies ChatMsg;
  }, []);

  // ---------------------------------------------------------------------
  // 左栏：intake / clarify / plan
  // ---------------------------------------------------------------------
  const handleIntake = useCallback(async () => {
    setBusy("intake");
    setError(null);
    try {
      const out = await postJson<{ result: IntakeResultView; mode_effective: string; degraded_reason?: string }>(
        "/api/inquiry-v2/intake",
        { request, mode },
      );
      if (out.degraded_reason) {
        setError(`活交互已降级为离线模板（${out.degraded_reason}）`);
      }
      setIntake(out.result);
      setCallTasks(null);
      setRunOut(null);
      setAuthorized(false);
      setChecks(null);
      setSession(null);
      setSessionResults([]);
      setCompareOut(null);
      setPublishOut(null);
      setRosterSource("seed");
      setDiscovered(null);
      setManualList([]);
      const nextAnswers: Record<string, string> = {};
      for (const q of out.result.clarification_questions) nextAnswers[q.field] = q.default_value;
      setAnswers(nextAnswers);
      setStage(out.result.clarification_questions.length ? "clarify" : "ready");
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [mode, request]);

  const handleClarify = useCallback(async () => {
    if (!intake) return;
    setBusy("clarify");
    setError(null);
    try {
      const out = await postJson<{ result: IntakeResultView }>("/api/inquiry-v2/clarify", {
        result: intake,
        answers,
      });
      setIntake(out.result);
      const nextAnswers: Record<string, string> = {};
      for (const q of out.result.clarification_questions) nextAnswers[q.field] = q.default_value;
      setAnswers(nextAnswers);
      setStage(out.result.clarification_questions.length ? "clarify" : "ready");
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [answers, intake]);

  const handleDiscover = useCallback(async () => {
    if (!intake) return;
    setBusy("discover");
    setError(null);
    try {
      const out = await postJson<{
        keywords: string[];
        source: string;
        candidates: DiscoveredCandidateView[];
        discovery_error?: string;
      }>("/api/inquiry-v2/discover", { spec: intake.spec });
      setDiscovered(out.candidates);
      setDiscoverKeywords(out.keywords);
      setDiscoveredSel(new Set(out.candidates.map((c) => c.supplier_id)));
      setDiscoverNote(
        out.source === "seed_fallback"
          ? `无 SERPAPI_API_KEY，回退首轮种子名单（${out.candidates.length} 家）`
          : `M5 寻源返回 ${out.candidates.length} 家（审计台账见响应）`,
      );
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [intake]);

  const addManualSupplier = useCallback(() => {
    if (!manualName.trim() || !manualPhone.trim()) return;
    const id = `sup_manual_${manualList.length + 1}`;
    setManualList((prev) => [
      ...prev,
      { supplier_id: id, name: manualName.trim(), phone: manualPhone.trim() },
    ]);
    setManualName("");
    setManualPhone("");
    setRosterSource("custom");
  }, [manualList, manualName, manualPhone]);

  const customSuppliers = useCallback((): SupplierRefView[] | undefined => {
    if (rosterSource === "seed") return undefined;
    const fromDiscovery = (discovered ?? [])
      .filter((c) => discoveredSel.has(c.supplier_id))
      .map((c) => ({
        supplier_id: c.supplier_id,
        name: c.name,
        phone: c.phone || "00000000000",
        source_url: c.source_url ?? null,
        notes: c.notes ?? null,
      }));
    const merged = [...fromDiscovery, ...manualList];
    return merged.length ? merged : undefined;
  }, [discovered, discoveredSel, manualList, rosterSource]);

  const handlePlan = useCallback(async () => {
    if (!intake) return;
    setBusy("plan");
    setError(null);
    try {
      const suppliers = customSuppliers();
      const out = await postJson<{ call_tasks: CallTaskView[] }>("/api/inquiry-v2/plan", {
        result: intake,
        ...(suppliers ? { suppliers } : {}),
      });
      setCallTasks(out.call_tasks);
      setAuthorized(false);
      setSession(null);
      setSessionResults([]);
      setCompareOut(null);
      setPublishOut(null);
      setStage("ready");
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [customSuppliers, intake]);

  const startReveal = useCallback((total: number) => {
    if (revealedTimer.current) clearInterval(revealedTimer.current);
    setRevealed(0);
    revealedTimer.current = setInterval(() => {
      setRevealed((prev) => {
        if (prev >= total) {
          if (revealedTimer.current) clearInterval(revealedTimer.current);
          return prev;
        }
        return prev + 1;
      });
    }, 350);
  }, []);

  const handleRun = useCallback(async () => {
    if (!intake || !callTasks) return;
    setBusy("run");
    setError(null);
    setStage("running");
    try {
      const out = await postJson<RunOut>("/api/inquiry-v2/run", { result: intake });
      setRunOut(out);
      startReveal(out.goal_states.length);
      setStage("done");
    } catch (err) {
      setError(String(err));
      setStage("ready");
    } finally {
      setBusy(null);
    }
  }, [callTasks, intake, startReveal]);

  // ---------------------------------------------------------------------
  // 中栏：活会话对练（start / 自由输入 / 胶囊 / 语音 / 自动对打 / finish）
  // ---------------------------------------------------------------------
  const mergeTurnIntoSession = useCallback(
    (task: CallTaskView, out: SessionTurnOut | SessionStartOut, opening?: string) => {
      const goals = ledgerFromState(out.state);
      const changed = new Set<string>();
      for (const g of goals) {
        const prev = prevStatusRef.current.get(g.key);
        if (prev && prev !== g.status) changed.add(g.key);
        prevStatusRef.current.set(g.key, g.status);
      }
      setSession((prev) => {
        const chat: ChatMsg[] = prev && prev.task.call_task_id === task.call_task_id ? prev.chat : [];
        const nextChat = [...chat];
        if (opening) nextChat.push(appendChat("agent", opening));
        return {
          task,
          state: out.state,
          chat: nextChat,
          goalState: out.goal_state,
          ledgerGoals: goals,
          changedKeys: changed,
          hangupReason: "hangup_reason" in out ? out.hangup_reason : null,
          canFinish: "can_finish" in out ? out.can_finish : false,
          directive: out.directive ?? null,
          latency: null,
        };
      });
    },
    [appendChat],
  );

  const openSession = useCallback(
    async (task: CallTaskView) => {
      setBusy(`session:${task.call_task_id}`);
      setError(null);
      setVoiceHint(null);
      prevStatusRef.current = new Map();
      try {
        const out = await postJson<SessionStartOut>("/api/inquiry-v2/session/start", {
          task,
          mode,
        });
        mergeTurnIntoSession(task, out, out.opening_text);
      } catch (err) {
        setError(String(err));
      } finally {
        setBusy(null);
      }
    },
    [mergeTurnIntoSession, mode],
  );

  const finishAndCollect = useCallback(
    async (task: CallTaskView, state: LiveSessionStateJson) => {
      const fin = await postJson<{ call_result: CallResultView; goal_state: LiveGoalStateView }>(
        "/api/inquiry-v2/session/finish",
        { state },
      );
      setSessionResults((prev) => [
        ...prev.filter((r) => r.call_task_id !== fin.call_result.call_task_id),
        fin.call_result,
      ]);
      setSession((prev) =>
        prev && prev.task.call_task_id === task.call_task_id
          ? { ...prev, state: null, hangupReason: fin.call_result.hangup_reason }
          : prev,
      );
      const cmp = await postJson<CompareOut>("/api/inquiry-v2/compare", {
        spec: intake?.spec,
        results: [
          ...sessionResults.filter((r) => r.call_task_id !== fin.call_result.call_task_id),
          fin.call_result,
        ],
      });
      setCompareOut(cmp);
      return fin;
    },
    [intake, sessionResults],
  );

  const handleSupplierSend = useCallback(
    async (text: string) => {
      if (!session || !session.state) return;
      setBusy("turn");
      setError(null);
      try {
        setSession((prev) =>
          prev
            ? { ...prev, chat: [...prev.chat, appendChat("supplier", text)] }
            : prev,
        );
        const out = await postJson<SessionTurnOut>("/api/inquiry-v2/session/turn", {
          state: session.state,
          supplier_text: text,
        });
        setSession((prev) =>
          prev
            ? {
                ...prev,
                state: out.state,
                goalState: out.goal_state,
                ledgerGoals: ledgerFromState(out.state),
                hangupReason: out.hangup_reason,
                canFinish: out.can_finish,
                directive: out.directive,
                chat: [
                  ...prev.chat,
                  ...(out.agent_reply ? [appendChat("agent", out.agent_reply, `LLM ${out.llm_latency_ms ?? "?"}ms`)] : []),
                ],
              }
            : prev,
        );
      } catch (err) {
        setError(String(err));
      } finally {
        setBusy(null);
      }
    },
    [appendChat, session],
  );

  const handleFinishCurrent = useCallback(async () => {
    if (!session || !session.state) return;
    setBusy("finish");
    setError(null);
    try {
      await finishAndCollect(session.task, session.state);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [finishAndCollect, session]);

  // AI 扮供应商：对当前会话按剧本自动跑完（live 用同一剧本句子，引擎侧走真 LLM）。
  const autoPlayCurrent = useCallback(async () => {
    if (!session || !session.state || autoRunning) return;
    setAutoRunning(true);
    setError(null);
    try {
      const script = await postJson<{ lines: string[] }>("/api/inquiry-v2/supplier-script", {
        task: session.task,
      });
      let state = session.state;
      for (const line of script.lines) {
        setSession((prev) =>
          prev ? { ...prev, chat: [...prev.chat, appendChat("supplier", line)] } : prev,
        );
        const out = await postJson<SessionTurnOut>("/api/inquiry-v2/session/turn", {
          state,
          supplier_text: line,
        });
        state = out.state;
        setSession((prev) =>
          prev
            ? {
                ...prev,
                state: out.state,
                goalState: out.goal_state,
                ledgerGoals: ledgerFromState(out.state),
                hangupReason: out.hangup_reason,
                canFinish: out.can_finish,
                directive: out.directive,
                chat: [
                  ...prev.chat,
                  ...(out.agent_reply ? [appendChat("agent", out.agent_reply)] : []),
                ],
              }
            : prev,
        );
        if (out.hangup_reason) break;
        await sleep(420);
      }
      if (state) await finishAndCollect(session.task, state);
    } catch (err) {
      setError(String(err));
    } finally {
      setAutoRunning(false);
    }
  }, [appendChat, autoRunning, finishAndCollect, session]);

  // 一键自动跑完全部名单：逐家 start → 剧本对打 → finish → compare。
  const autoRunAll = useCallback(async () => {
    if (!callTasks || autoRunning) return;
    setAutoRunning(true);
    setError(null);
    prevStatusRef.current = new Map();
    const collected: CallResultView[] = [];
    try {
      for (const task of callTasks) {
        const started = await postJson<SessionStartOut>("/api/inquiry-v2/session/start", {
          task,
          mode,
        });
        mergeTurnIntoSession(task, started, started.opening_text);
        const script = await postJson<{ lines: string[] }>("/api/inquiry-v2/supplier-script", {
          task,
        });
        let state: LiveSessionStateJson = started.state;
        for (const line of script.lines) {
          setSession((prev) =>
            prev ? { ...prev, chat: [...prev.chat, appendChat("supplier", line)] } : prev,
          );
          const out = await postJson<SessionTurnOut>("/api/inquiry-v2/session/turn", {
            state,
            supplier_text: line,
          });
          state = out.state;
          setSession((prev) =>
            prev
              ? {
                  ...prev,
                  state: out.state,
                  goalState: out.goal_state,
                  ledgerGoals: ledgerFromState(out.state),
                  hangupReason: out.hangup_reason,
                  canFinish: out.can_finish,
                  directive: out.directive,
                  chat: [
                    ...prev.chat,
                    ...(out.agent_reply ? [appendChat("agent", out.agent_reply)] : []),
                  ],
                }
              : prev,
          );
          if (out.hangup_reason) break;
          await sleep(300);
        }
        const fin = await postJson<{ call_result: CallResultView }>("/api/inquiry-v2/session/finish", {
          state,
        });
        collected.push(fin.call_result);
        setSessionResults([...collected]);
        await sleep(200);
      }
      const cmp = await postJson<CompareOut>("/api/inquiry-v2/compare", {
        spec: intake?.spec,
        results: collected,
      });
      setCompareOut(cmp);
    } catch (err) {
      setError(String(err));
    } finally {
      setAutoRunning(false);
    }
  }, [appendChat, callTasks, intake, mergeTurnIntoSession, mode, autoRunning]);

  // ---------------------------------------------------------------------
  // 🎤 网页语音：按住说话（pointerdown/up），松开即 ASR → turn → 自动播放回复
  // ---------------------------------------------------------------------
  const sendVoiceBlob = useCallback(async () => {
    if (!session || !session.state) return;
    const mime = recorderRef.current?.mimeType ?? "audio/webm";
    const blob = new Blob(audioChunks.current, { type: mime });
    if (blob.size < 800) {
      setVoiceHint("录音太短（<0.8KB），请按住说话 1 秒以上");
      return;
    }
    setBusy("voice");
    setVoiceHint("识别中…");
    try {
      const b64 = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => {
          const result = String(reader.result ?? "");
          resolve(result.slice(result.indexOf(",") + 1));
        };
        reader.onerror = () => reject(new Error("audio_read_failed"));
        reader.readAsDataURL(blob);
      });
      const out = await postJson<SessionVoiceTurnOut>("/api/inquiry-v2/session/voice-turn", {
        state: session.state,
        audio_base64: b64,
        mime_type: mime,
      });
      setSession((prev) =>
        prev
          ? {
              ...prev,
              state: out.state,
              goalState: out.goal_state,
              ledgerGoals: ledgerFromState(out.state),
              hangupReason: out.hangup_reason,
              canFinish: out.can_finish,
              chat: [
                ...prev.chat,
                appendChat("supplier", out.transcript_text || "（未识别到内容）", "🎤 语音识别"),
                ...(out.agent_reply
                  ? [appendChat("agent", out.agent_reply, `TTS ${out.latency_ms?.tts ?? "?"}ms`)]
                  : []),
              ],
              latency: out.latency_ms,
            }
          : prev,
      );
      setVoiceHint(
        `ASR ${out.latency_ms?.asr ?? "?"}ms · LLM ${out.latency_ms?.llm ?? "?"}ms · TTS ${out.latency_ms?.tts ?? "?"}ms`,
      );
      if (out.audio_base64) {
        void new Audio(`data:${out.audio_mime ?? "audio/mpeg"};base64,${out.audio_base64}`).play();
      }
    } catch (err) {
      setVoiceHint(`语音回合失败：${String(err)}`);
    } finally {
      setBusy(null);
    }
  }, [appendChat, session]);

  const startVoice = useCallback(async () => {
    if (recording || !session?.state) return;
    setVoiceHint(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      audioChunks.current = [];
      rec.ondataavailable = (e) => {
        if (e.data.size > 0) audioChunks.current.push(e.data);
      };
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        void sendVoiceBlob();
      };
      rec.start();
      recorderRef.current = rec;
      setRecording(true);
    } catch (err) {
      setVoiceHint(`麦克风不可用：${String(err)}`);
    }
  }, [recording, sendVoiceBlob, session]);

  const stopVoice = useCallback(() => {
    if (!recording) return;
    recorderRef.current?.stop();
    recorderRef.current = null;
    setRecording(false);
  }, [recording]);

  // ---------------------------------------------------------------------
  // 一键写入飞书
  // ---------------------------------------------------------------------
  const handlePublish = useCallback(async () => {
    if (!intake || !sessionResults.length) return;
    setBusy("publish");
    setError(null);
    try {
      const out = await postJson<{ publish: PublishResultView }>("/api/inquiry-v2/publish-feishu", {
        spec: intake.spec,
        results: sessionResults,
        ranked_rows: compareOut?.ranked_rows,
      });
      setPublishOut(out.publish);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [compareOut, intake, sessionResults]);

  // ---------------------------------------------------------------------
  // 内置端到端自测：intake → plan → run → 活会话 → compare → publish（全 offline）
  // ---------------------------------------------------------------------
  const runSelftest = useCallback(async () => {
    setBusy("selftest");
    setError(null);
    const started = performance.now();
    const collected: SelftestCheck[] = [];
    const check = (name: string, pass: boolean, detail = "") =>
      collected.push({ name, pass, detail });

    try {
      setRequest(SELFTEST_REQUEST);
      const intakeOut = await postJson<{ result: IntakeResultView }>("/api/inquiry-v2/intake", {
        request: SELFTEST_REQUEST,
        mode: "offline",
      });
      const spec = intakeOut.result.spec;
      check("intake: 匹配 workstation_rental profile", spec.profile_id === "workstation_rental", spec.profile_id);
      check(
        "intake: 交付城市=深圳 被自动提取",
        spec.constraints["delivery_city"] === "深圳",
        JSON.stringify(spec.constraints["delivery_city"]),
      );
      check(
        "intake: 条件齐全时 0 个澄清问题",
        intakeOut.result.clarification_questions.length === 0,
        `questions=${intakeOut.result.clarification_questions.length}`,
      );
      setIntake(intakeOut.result);
      setAnswers({});

      const planOut = await postJson<{ call_tasks: CallTaskView[] }>("/api/inquiry-v2/plan", {
        result: intakeOut.result,
      });
      const tasks = planOut.call_tasks;
      check("plan: 编译出首轮 4 家 CallTaskSpec", tasks.length === 4, `count=${tasks.length}`);
      const taskBlob = JSON.stringify(tasks);
      check(
        "plan: CallTaskSpec 不含 internal_scoring / internal_budget（物理隔离）",
        !taskBlob.includes("internal_scoring") && !taskBlob.includes("internal_budget"),
      );
      check(
        "plan: 红线默认关闭（禁下单 / 禁泄预算）",
        tasks.every(
          (t) => !t.guardrails.allow_order_commitment && !t.guardrails.allow_budget_disclosure,
        ),
      );
      setCallTasks(tasks);
      setAuthorized(true);

      const run = await postJson<RunOut>("/api/inquiry-v2/run", {
        result: intakeOut.result,
        // run 仍按 offline 剧本执行；intake 已显式 offline，这里保持同一确定性路径。
      });
      check("run: 4 家 L1 离线通话全部返回", run.results.length === 4, `results=${run.results.length}`);
      const xinanyun = run.results.find((r) => r.supplier_id === "sup_xinanyun");
      check(
        "run: 只卖不租供应商 1 轮止损（not_matched）",
        xinanyun?.business_match === "not_matched" && xinanyun.turn_count === 1,
        xinanyun ? `match=${xinanyun.business_match} turns=${xinanyun.turn_count}` : "missing",
      );
      const edianyun = run.results.find((r) => r.supplier_id === "sup_edianyun");
      check(
        "run: 查库房供应商进入待跟进",
        edianyun?.followup_required === true,
        edianyun?.followup_reason ?? "",
      );
      check(
        "run: 替代型号（5080）单列不混入主档排名",
        run.ranked_rows.some((row) => row.is_alternative),
        `alt_rows=${run.ranked_rows.filter((r) => r.is_alternative).length}`,
      );
      check(
        "run: 每家 GoalState 进度非空",
        run.goal_states.every((g) => g.progress.total > 0),
      );
      check(
        "run: 比价表含 4070 档位行",
        run.ranked_rows.some((row) => row.offer_id.includes("4070")),
      );
      check(
        "run: 响应不含 internal 预算字段",
        !JSON.stringify(run).includes("internal_budget"),
      );

      // —— M4 活会话桥断言（offline 0-token）——
      const first = tasks[0];
      const startedSession = await postJson<SessionStartOut>("/api/inquiry-v2/session/start", {
        task: first,
        mode: "offline",
      });
      check(
        "session: offline 开场白产出且状态可回传",
        Boolean(startedSession.opening_text) &&
          startedSession.state.mode === "offline" &&
          startedSession.goal_state.progress.total > 0,
        `opening=${startedSession.opening_text.slice(0, 12)}… total=${startedSession.goal_state.progress.total}`,
      );
      const turnOut = await postJson<SessionTurnOut>("/api/inquiry-v2/session/turn", {
        state: startedSession.state,
        supplier_text: "你好，能做，4070和4090都有现货，半年1100一年950。",
      });
      const goals = Object.values(
        (turnOut.state as { ledger?: { goals?: Record<string, { status: string }> } }).ledger?.goals ?? {},
      );
      const six = new Set(["pending", "partial", "answered", "deferred", "not_applicable", "declined"]);
      check(
        "session: 供应商回合推进六状态账本",
        turnOut.goal_state.progress.done >= 1 &&
          goals.length > 0 &&
          goals.every((g) => six.has(g.status)),
        `done=${turnOut.goal_state.progress.done} goals=${goals.length}`,
      );
      const fin = await postJson<{ call_result: CallResultView }>("/api/inquiry-v2/session/finish", {
        state: turnOut.state,
      });
      check(
        "session: finish 产出 l2_web_voice CallResult 且报价带原话证据",
        fin.call_result.channel === "l2_web_voice" &&
          fin.call_result.turn_count >= 1 &&
          fin.call_result.offers.every((o) => o.evidence_quotes.length > 0),
        `offers=${fin.call_result.offers.length}`,
      );
      const cmp = await postJson<CompareOut>("/api/inquiry-v2/compare", {
        spec: intakeOut.result.spec,
        results: [fin.call_result],
      });
      check(
        "compare: 活会话结果进入 60/40 比价",
        cmp.ranked_rows.length >= 1 && cmp.weights.price_weight === 60,
        `rows=${cmp.ranked_rows.length}`,
      );
      const pub = await postJson<{ publish: PublishResultView }>("/api/inquiry-v2/publish-feishu", {
        spec: intakeOut.result.spec,
        results: [fin.call_result],
        ranked_rows: cmp.ranked_rows,
      });
      check(
        "publish: 无凭证优雅降级 dry-run（收集记录不写表）",
        pub.publish.mode === "dry-run" && pub.publish.calls_written >= 1 && !pub.publish.ok,
        `mode=${pub.publish.mode} calls=${pub.publish.calls_written}`,
      );
      const disc = await postJson<{
        source: string;
        keywords: string[];
        candidates: DiscoveredCandidateView[];
      }>("/api/inquiry-v2/discover", { spec: intakeOut.result.spec });
      check(
        "discover: 无 SerpApi 凭证回退首轮种子名单",
        disc.source === "seed_fallback" && disc.candidates.length === 4 && disc.keywords.length > 0,
        `source=${disc.source} candidates=${disc.candidates.length}`,
      );

      setRunOut(run);
      startReveal(run.goal_states.length);
      setStage("done");
      setChecks(collected);
      setSelftestMs(Math.round(performance.now() - started));
      const failedAll = collected.filter((c) => !c.pass);
      if (failedAll.length) {
        setError(`自测存在 ${failedAll.length} 项失败`);
      }
    } catch (err) {
      setError(String(err));
      setChecks([...collected, { name: "链路执行", pass: false, detail: String(err) }]);
      setSelftestMs(Math.round(performance.now() - started));
    } finally {
      setBusy(null);
    }
  }, [startReveal]);

  // ?selftest=1 挂载后自动触发（浏览器端到端自测钩子）。
  useEffect(() => {
    if (typeof window !== "undefined" && window.location.search.includes("selftest=1")) {
      void runSelftest();
    }
    return () => {
      if (revealedTimer.current) clearInterval(revealedTimer.current);
    };
  }, [runSelftest]);

  // 新消息自动滚到底。
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ block: "nearest" });
  }, [session?.chat.length]);

  const passCount = checks?.filter((c) => c.pass).length ?? 0;
  const failCount = checks ? checks.length - passCount : 0;
  const discoveredSelected = (discovered ?? []).filter((c) => discoveredSel.has(c.supplier_id));

  return (
    <main className="cv2-shell">
      <style>{CSS}</style>

      <header className="cv2-topbar">
        <div>
          <div className="cv2-eyebrow">Universal Inquiry Agent V2 · Milestone 4</div>
          <h1 className="cv2-title">询价工作台 V2</h1>
          <div className="cv2-sub">
            对话澄清 → 名单三源 → 活会话对练（聊天 / 🎤 语音 / AI 自动对打）→ GoalState 与比价 → 一键写飞书
          </div>
        </div>
        <div className="cv2-top-actions">
          <div className="cv2-mode" role="tablist" aria-label="交互模式">
            <button
              className={`cv2-mode-btn ${mode === "live" ? "cv2-mode-on" : ""}`}
              onClick={() => setMode("live")}
              title="真大模型活交互（profile 未命中或对话回合走真实 LLM，需要凭证）"
            >
              活交互（真大模型）
            </button>
            <button
              className={`cv2-mode-btn ${mode === "offline" ? "cv2-mode-on" : ""}`}
              onClick={() => setMode("offline")}
              title="离线自测：确定性剧本 + 0-Token，全程不调 LLM"
            >
              离线自测（0-Token）
            </button>
          </div>
          {checks && (
            <span className={`cv2-pill ${failCount ? "cv2-pill-bad" : "cv2-pill-good"}`}>
              自测 {passCount}/{checks.length} 通过
              {failCount ? ` · ${failCount} 失败` : ""}
              {selftestMs != null ? ` · ${selftestMs}ms` : ""}
            </span>
          )}
          <Link
            href="/consult-v2/voice"
            className="cv2-btn"
            style={{ textDecoration: "none", display: "inline-flex", alignItems: "center", gap: 6 }}
          >
            🎤 独立语音调试页
          </Link>
          <button className="cv2-btn cv2-btn-accent" onClick={() => void runSelftest()} disabled={busy !== null}>
            {busy === "selftest" ? "自测运行中…" : "▶ 一键端到端自测"}
          </button>
        </div>
      </header>

      {error && (
        <div className="cv2-error">
          ⚠ {error}
          {mode === "live" && <span className="cv2-muted">（活交互模式需要 LLM/ASR/TTS 凭证，缺失时自动降级）</span>}
        </div>
      )}

      <div className="cv2-grid">
        {/* 左栏：对话澄清 + 名单三源 */}
        <section className="cv2-col">
          <h2 className="cv2-col-title">① 对话澄清</h2>

          <label className="cv2-label">提出需求（任意自由文本，动态编译目标字段）</label>
          <textarea
            className="cv2-textarea"
            rows={4}
            placeholder="例：帮我找深圳能租 4070 和 4090 工作站的供应商，半年和一年都要问…"
            value={request}
            onChange={(e) => setRequest(e.target.value)}
          />
          <button
            className="cv2-btn cv2-btn-primary"
            onClick={() => void handleIntake()}
            disabled={busy !== null || !request.trim()}
          >
            {busy === "intake" ? "解析中…" : mode === "live" ? "解析需求（活交互编译）" : "解析需求（离线模板）"}
          </button>

          {questions.length > 0 && (
            <div className="cv2-card">
              <div className="cv2-card-head">关键澄清（{questions.length} 问，绝不让你手填表单）</div>
              {questions.map((q) => (
                <div className="cv2-q" key={q.field}>
                  <div className="cv2-q-text">{q.question}</div>
                  <div className="cv2-q-row">
                    <input
                      className="cv2-input"
                      value={answers[q.field] ?? q.default_value}
                      onChange={(e) => setAnswers({ ...answers, [q.field]: e.target.value })}
                    />
                    <button
                      className="cv2-btn"
                      onClick={() => setAnswers({ ...answers, [q.field]: q.default_value })}
                    >
                      用默认「{q.default_value}」
                    </button>
                  </div>
                </div>
              ))}
              <button
                className="cv2-btn cv2-btn-primary"
                onClick={() => void handleClarify()}
                disabled={busy !== null}
              >
                {busy === "clarify" ? "合并中…" : "提交回答，进入下一轮"}
              </button>
            </div>
          )}

          {intake && questions.length === 0 && <SpecSummary intake={intake} />}

          {intake && (
            <div className="cv2-card">
              <div className="cv2-card-head">③ 名单三源（谁先进首轮）</div>
              <div className="cv2-chips">
                <button
                  className={`cv2-chip cv2-chip-btn ${rosterSource === "seed" ? "cv2-chip-ok" : ""}`}
                  onClick={() => setRosterSource("seed")}
                >
                  ① 首轮种子名单（默认 4 家）
                </button>
                <button
                  className={`cv2-chip cv2-chip-btn ${rosterSource === "custom" && (discovered?.length ?? 0) ? "cv2-chip-ok" : ""}`}
                  onClick={() => void handleDiscover()}
                  disabled={busy !== null}
                >
                  {busy === "discover" ? "寻源中…" : "② M5 自主寻源"}
                </button>
                <button
                  className={`cv2-chip cv2-chip-btn ${manualList.length ? "cv2-chip-ok" : ""}`}
                  onClick={() => setRosterSource("custom")}
                >
                  ③ 手动添加测试供应商
                </button>
              </div>

              {discoverNote && <div className="cv2-muted cv2-note">{discoverNote}</div>}
              {discoverKeywords.length > 0 && (
                <div className="cv2-muted cv2-note">搜索关键词：{discoverKeywords.join(" / ")}</div>
              )}
              {discovered && (
                <div className="cv2-disc-list">
                  {discovered.map((c) => (
                    <label className="cv2-disc" key={c.supplier_id}>
                      <input
                        type="checkbox"
                        checked={discoveredSel.has(c.supplier_id)}
                        onChange={(e) => {
                          const next = new Set(discoveredSel);
                          if (e.target.checked) next.add(c.supplier_id);
                          else next.delete(c.supplier_id);
                          setDiscoveredSel(next);
                          setRosterSource("custom");
                        }}
                      />
                      <span>{c.name}</span>
                      <span className="cv2-mono cv2-muted">{c.phone || "无电话"}</span>
                    </label>
                  ))}
                </div>
              )}

              <div className="cv2-q-row">
                <input
                  className="cv2-input"
                  placeholder="供应商名称"
                  value={manualName}
                  onChange={(e) => setManualName(e.target.value)}
                />
                <input
                  className="cv2-input"
                  placeholder="电话"
                  value={manualPhone}
                  onChange={(e) => setManualPhone(e.target.value)}
                />
                <button className="cv2-btn" onClick={addManualSupplier} disabled={!manualName.trim() || !manualPhone.trim()}>
                  添加
                </button>
              </div>
              {manualList.length > 0 && (
                <div className="cv2-muted cv2-note">
                  手动名单：{manualList.map((m) => `${m.name}(${m.phone})`).join("、")}
                </div>
              )}
              <button className="cv2-btn cv2-btn-primary" onClick={handlePlan} disabled={busy !== null}>
                {busy === "plan"
                  ? "编译中…"
                  : rosterSource === "seed"
                    ? "生成询价名单（种子 4 家）"
                    : `生成询价名单（自定义 ${discoveredSelected.length + manualList.length} 家）`}
              </button>
            </div>
          )}
        </section>

        {/* 中栏：授权执行 + 活会话对练 */}
        <section className="cv2-col">
          <h2 className="cv2-col-title">④ 授权执行</h2>

          {callTasks ? (
            <>
              <div className="cv2-card">
                <div className="cv2-card-head">
                  供应商名单（{callTasks.length} 家）
                  <button
                    className="cv2-btn cv2-btn-mini"
                    onClick={() => void autoRunAll()}
                    disabled={busy !== null || autoRunning || stage === "running"}
                    title="AI 扮供应商按剧本自动跑完全部名单并比价"
                  >
                    {autoRunning ? "自动对打中…" : "⚡ AI 自动跑完全部"}
                  </button>
                </div>
                <table className="cv2-table">
                  <thead>
                    <tr>
                      <th>供应商</th>
                      <th>电话</th>
                      <th>首通重点</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {callTasks.map((t) => (
                      <tr key={t.call_task_id} className={session?.task.call_task_id === t.call_task_id ? "cv2-row-active" : ""}>
                        <td>{t.supplier.name}</td>
                        <td className="cv2-mono">{t.supplier.phone}</td>
                        <td className="cv2-notes">{t.supplier.notes ?? "—"}</td>
                        <td>
                          <button
                            className="cv2-btn cv2-btn-mini"
                            onClick={() => void openSession(t)}
                            disabled={busy !== null || autoRunning}
                          >
                            {session?.task.call_task_id === t.call_task_id ? "通话中" : "🎯 活会话"}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <GuardrailPanel callTasks={callTasks} />

              <label className="cv2-auth">
                <input
                  type="checkbox"
                  checked={authorized}
                  onChange={(e) => setAuthorized(e.target.checked)}
                  disabled={stage === "running" || stage === "done"}
                />
                我已确认授权范围：仅询价记录，不下单、不付定金、不透露预算
              </label>
              <button
                className="cv2-btn cv2-btn-primary"
                onClick={() => void handleRun()}
                disabled={busy !== null || !authorized || stage === "running"}
              >
                {busy === "run"
                  ? "L1 离线执行中…"
                  : stage === "running"
                    ? "执行中…"
                    : `授权并启动批量询价（L1 离线模拟 · ${callTasks.length} 家）`}
              </button>
            </>
          ) : (
            <div className="cv2-empty">完成左栏澄清与名单后，这里生成红线授权面板与活会话入口。</div>
          )}

          {session && (
            <div className="cv2-card cv2-live">
              <div className="cv2-card-head">
                🎯 活会话 · {session.task.supplier.name}
                <span className="cv2-muted cv2-head-meta cv2-mono">
                  {mode === "live" ? "真大模型" : "0-Token 剧本"}
                  {session.hangupReason ? ` · 已挂断（${session.hangupReason}）` : ""}
                </span>
              </div>

              <div className="cv2-chat">
                {session.chat.map((m) => (
                  <div className={`cv2-msg cv2-msg-${m.role}`} key={m.id}>
                    <div className="cv2-msg-meta">
                      {m.role === "agent" ? "AI 采购员" : "供应商"}
                      {m.meta ? ` · ${m.meta}` : ""}
                    </div>
                    <div className="cv2-msg-text">{m.text}</div>
                  </div>
                ))}
                <div ref={chatEndRef} />
              </div>

              <div className="cv2-chips">
                {QUICK_LINES.map((q) => (
                  <button
                    className="cv2-chip cv2-chip-btn"
                    key={q.label}
                    onClick={() => void handleSupplierSend(q.text)}
                    disabled={busy !== null || autoRunning || !session.state}
                    title={q.text}
                  >
                    {q.label}
                  </button>
                ))}
              </div>

              <div className="cv2-q-row">
                <input
                  className="cv2-input"
                  placeholder="以供应商身份自由回复…"
                  value={supplierInput}
                  onChange={(e) => setSupplierInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && supplierInput.trim()) {
                      void handleSupplierSend(supplierInput.trim());
                      setSupplierInput("");
                    }
                  }}
                  disabled={busy !== null || autoRunning || !session.state}
                />
                <button
                  className="cv2-btn cv2-btn-primary"
                  onClick={() => {
                    void handleSupplierSend(supplierInput.trim());
                    setSupplierInput("");
                  }}
                  disabled={busy !== null || autoRunning || !supplierInput.trim() || !session.state}
                >
                  {busy === "turn" ? "思考中…" : "发送"}
                </button>
                <button
                  className={`cv2-btn ${recording ? "cv2-btn-rec" : ""}`}
                  onPointerDown={() => void startVoice()}
                  onPointerUp={stopVoice}
                  onPointerLeave={stopVoice}
                  disabled={busy !== null || autoRunning || !session.state}
                  title="按住说话，松开自动识别并发送（需麦克风与 ASR/TTS 凭证）"
                >
                  {recording ? "🎙 松开发送" : busy === "voice" ? "识别中…" : "🎤 按住说话"}
                </button>
              </div>

              {voiceHint && <div className="cv2-muted cv2-note">{voiceHint}</div>}
              {session.latency && (
                <div className="cv2-muted cv2-note cv2-mono">
                  耗时 ASR {session.latency.asr ?? "—"}ms · LLM {session.latency.llm ?? "—"}ms · TTS{" "}
                  {session.latency.tts ?? "—"}ms
                </div>
              )}

              <div className="cv2-q-row">
                <button
                  className="cv2-btn"
                  onClick={() => void autoPlayCurrent()}
                  disabled={busy !== null || autoRunning || !session.state}
                  title="AI 扮供应商按剧本自动跑完本家通话"
                >
                  ▶ AI 扮供应商（本家）
                </button>
                <button
                  className="cv2-btn cv2-btn-primary"
                  onClick={() => void handleFinishCurrent()}
                  disabled={busy !== null || autoRunning || !session.state}
                >
                  {busy === "finish" ? "核验中…" : "■ 结束本通并核验"}
                </button>
              </div>
            </div>
          )}

          {runOut && (
            <div className="cv2-card">
              <div className="cv2-card-head">批量执行进度（L1 文字模拟）</div>
              {runOut.goal_states.slice(0, revealed).map((state) => (
                <ExecRow key={state.supplier_id} state={state} />
              ))}
              {revealed < runOut.goal_states.length && (
                <div className="cv2-empty">正在拨打下一家…（模拟）</div>
              )}
            </div>
          )}

          {sessionResults.length > 0 && (
            <div className="cv2-card">
              <div className="cv2-card-head">已完成通话（{sessionResults.length} 通 · 渠道 l2_web_voice）</div>
              {sessionResults.map((r) => (
                <div className="cv2-followup" key={r.call_task_id}>
                  <div>
                    <strong>{r.supplier_name}</strong>
                    <span className="cv2-muted">
                      {" "}
                      · {r.business_match === "matched" ? "匹配" : "不匹配"} · {r.turn_count} 轮 ·{" "}
                      {r.offers.length} 条报价
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* 右栏：实时 GoalState + 比价 + 飞书 */}
        <section className="cv2-col">
          <h2 className="cv2-col-title">GoalState 与比价</h2>

          {session ? (
            <div className="cv2-card cv2-live-goal">
              <div className="cv2-card-head">
                六状态账本 · {session.task.supplier.name}
                <span className="cv2-muted cv2-head-meta cv2-mono">
                  {session.goalState
                    ? `${session.goalState.progress.done}/${session.goalState.progress.total} 已解决`
                    : "—"}
                </span>
              </div>
              {session.goalState && (
                <div className="cv2-chips">
                  <span className={`cv2-chip ${session.goalState.business_match === "matched" ? "cv2-chip-ok" : ""}`}>
                    业务匹配：{session.goalState.business_match ?? "unknown"}
                  </span>
                  <span className="cv2-chip">
                    下一步：{session.goalState.directive_action}
                    {session.goalState.focus_goal ? ` → ${session.goalState.focus_goal.label}` : ""}
                  </span>
                </div>
              )}
              <LedgerGoals goals={session.ledgerGoals} changed={session.changedKeys} />
            </div>
          ) : (
            !runOut && !compareOut && (
              <div className="cv2-empty">点击名单里的「🎯 活会话」后，这里每轮实时跳动字段级六状态账本。</div>
            )
          )}

          {compareOut && (
            <>
              <CompareTable rows={compareOut.ranked_rows} weights={compareOut.weights} />
              <div className="cv2-card">
                <div className="cv2-card-head">一键写入飞书多维表格</div>
                <div className="cv2-muted cv2-note">
                  任务表 {sessionResults.length} 行 · 通话记录明细进「询价任务管理」wiki base
                </div>
                <div className="cv2-q-row">
                  <button
                    className="cv2-btn cv2-btn-accent"
                    onClick={() => void handlePublish()}
                    disabled={busy !== null || !sessionResults.length}
                  >
                    {busy === "publish" ? "写入中…" : "⬆ 一键写入飞书"}
                  </button>
                  <a className="cv2-btn" href={feishuTableUrl("calls")} target="_blank" rel="noreferrer">
                    打开通话记录表 ↗
                  </a>
                  <a className="cv2-btn" href={feishuTableUrl("tasks")} target="_blank" rel="noreferrer">
                    打开询价任务表 ↗
                  </a>
                </div>
                {publishOut && (
                  <div className={`cv2-pub ${publishOut.ok ? "cv2-pub-ok" : "cv2-pub-dry"}`}>
                    {publishOut.ok
                      ? `已写入：任务 ${publishOut.tasks_written} 行 · 通话 ${publishOut.calls_written} 行（mode=${publishOut.mode}）`
                      : `dry-run（未配置飞书凭证，未写表）：已组装 任务 ${publishOut.tasks_written} 行 · 通话 ${publishOut.calls_written} 行`}
                    <div className="cv2-muted cv2-note">{publishOut.message}</div>
                    {publishOut.followup_items && publishOut.followup_items.length > 0 && (
                      <ul className="cv2-ev-list">
                        {publishOut.followup_items.map((f, i) => (
                          <li key={i}>
                            {f.supplier}：{f.item}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </div>
            </>
          )}

          {runOut && (
            <>
              {runOut.goal_states.slice(0, revealed).map((state) => (
                <GoalStateCard key={state.supplier_id} state={state} />
              ))}
              <CompareTable rows={runOut.ranked_rows} weights={runOut.weights} />
              <FollowupList runOut={runOut} />
              <details className="cv2-details">
                <summary>查看 60/40 Markdown 报告原文</summary>
                <pre className="cv2-pre">{runOut.markdown}</pre>
              </details>
            </>
          )}

          {!session && !compareOut && !runOut && (
            <div className="cv2-empty">
              活会话每轮实时更新六状态账本；结束核验后生成 60/40 比价表与一键写飞书入口。
            </div>
          )}
        </section>
      </div>

      {checks && <SelftestReport checks={checks} ms={selftestMs} />}
    </main>
  );
}

function LedgerGoals({ goals, changed }: { goals: LedgerGoalView[]; changed: Set<string> }) {
  const byOffer = new Map<string, LedgerGoalView[]>();
  for (const g of goals) {
    if (g.is_alternative) continue;
    const list = byOffer.get(g.offer_id) ?? [];
    list.push(g);
    byOffer.set(g.offer_id, list);
  }
  if (!goals.length) return <div className="cv2-empty">账本等待第一轮供应商回复…</div>;
  return (
    <>
      {[...byOffer.entries()].map(([offerId, list]) => (
        <div className="cv2-offer" key={offerId}>
          <div className="cv2-offer-name">{offerId === "supplier" ? "供应商级字段" : offerId}</div>
          <ul className="cv2-goals">
            {list.map((g) => {
              const meta = GOAL_STATUS_META[g.status];
              const value = g.value == null ? "" : `${g.value}${g.unit ?? ""}`;
              return (
                <li key={g.key} className={`cv2-goal ${changed.has(g.key) ? "cv2-goal-flash" : ""}`}>
                  <span className={meta.cls}>{meta.label}</span>
                  <span className="cv2-goal-label">{g.label}</span>
                  <span className="cv2-goal-value">
                    {value}
                    {g.status === "partial" && g.missing_detail ? `（待补：${g.missing_detail}）` : ""}
                    {g.status === "deferred" && g.missing_detail ? `（${g.missing_detail}）` : ""}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
      {goals.some((g) => g.is_alternative) && (
        <div className="cv2-alt-line">替代方案字段已按 offer 单列（不混入主档）。</div>
      )}
    </>
  );
}

function SpecSummary({ intake }: { intake: IntakeResultView }) {
  const spec = intake.spec;
  return (
    <div className="cv2-card">
      <div className="cv2-card-head">需求已确认 · 询价任务摘要</div>
      <div className="cv2-kv">
        <span className="cv2-k">标的</span>
        <span>{spec.objective}</span>
      </div>
      <div className="cv2-kv">
        <span className="cv2-k">档位</span>
        <span className="cv2-chips">
          {spec.subjects.map((s) => (
            <span className="cv2-chip" key={s.id}>
              {s.label}
            </span>
          ))}
        </span>
      </div>
      <div className="cv2-kv">
        <span className="cv2-k">条件</span>
        <span className="cv2-chips">
          {Object.entries(spec.constraints).map(([k, v]) => (
            <span className="cv2-chip" key={k}>
              {k}={String(v)}
            </span>
          ))}
        </span>
      </div>
      <div className="cv2-kv">
        <span className="cv2-k">目标字段</span>
        <span className="cv2-chips">
          {spec.target_fields.map((f) => (
            <span className="cv2-chip" key={f.id}>
              {f.label}
              {f.priority === "required" ? " *" : ""}
            </span>
          ))}
          <span className="cv2-muted">
            共 {spec.target_fields.length} 个（必填 {spec.target_fields.filter((f) => f.priority === "required").length}）
          </span>
        </span>
      </div>
      <div className="cv2-kv">
        <span className="cv2-k">红线</span>
        <span>
          最多 {spec.execution_limits.max_suppliers} 家 · 单通 ≤ {spec.execution_limits.max_call_seconds}s ·
          审批授权={spec.execution_limits.approval_required ? "需要" : "不需要"}
        </span>
      </div>
      <div className="cv2-muted cv2-note">
        解析来源：{intake.parser_source === "offline" ? "离线模板/规则（0-Token）" : "LLM 动态编译"}
      </div>
    </div>
  );
}

function GuardrailPanel({ callTasks }: { callTasks: CallTaskView[] }) {
  const g = callTasks[0]?.guardrails;
  if (!g) return null;
  const items: [string, boolean][] = [
    ["禁口头下单", !g.allow_order_commitment],
    ["禁付定金", !g.allow_payment_commitment],
    ["禁透露预算", !g.allow_budget_disclosure],
    ["接受替代型号记录", g.allow_alternative_offers],
    ["关键数字复述确认", g.confirm_critical_numbers],
  ];
  return (
    <div className="cv2-card">
      <div className="cv2-card-head">通话红线（CallGuardrails · 物理下发）</div>
      <div className="cv2-chips">
        {items.map(([label, on]) => (
          <span className={`cv2-chip ${on ? "cv2-chip-ok" : "cv2-chip-off"}`} key={label}>
            {on ? "✓" : "✕"} {label}
          </span>
        ))}
        <span className="cv2-chip">
          单通 ≤ {g.max_duration_seconds}s · 收尾缓冲 {g.closing_buffer_seconds}s
        </span>
      </div>
    </div>
  );
}

function ExecRow({ state }: { state: GoalStateView }) {
  const pct = state.progress.total ? Math.round((state.progress.done / state.progress.total) * 100) : 0;
  return (
    <div className="cv2-exec">
      <span className={`cv2-dot ${state.business_match === "matched" ? "cv2-dot-ok" : "cv2-dot-bad"}`} />
      <span className="cv2-exec-name">{state.supplier_name}</span>
      <span className="cv2-exec-meta cv2-mono">
        {state.business_match === "matched" ? "匹配" : "不匹配"} · {state.hangup_reason} · {state.turn_count} 轮
      </span>
      <span className="cv2-exec-bar">
        <span style={{ width: `${pct}%` }} />
      </span>
      <span className="cv2-exec-meta cv2-mono">
        目标 {state.progress.done}/{state.progress.total}
      </span>
    </div>
  );
}

function GoalStateCard({ state }: { state: GoalStateView }) {
  const byOffer = new Map<string, GoalItemView[]>();
  for (const g of state.goals) {
    if (g.is_alternative) continue;
    const list = byOffer.get(g.offer_id) ?? [];
    list.push(g);
    byOffer.set(g.offer_id, list);
  }
  return (
    <div className="cv2-card">
      <div className="cv2-card-head">
        GoalState · {state.supplier_name}
        <span className="cv2-muted cv2-head-meta">
          {state.progress.done}/{state.progress.total} 已解决 · {state.hangup_reason}
        </span>
      </div>
      {[...byOffer.entries()].map(([offerId, goals]) => (
        <div className="cv2-offer" key={offerId}>
          <div className="cv2-offer-name">{state.offer_labels[offerId] ?? offerId}</div>
          <ul className="cv2-goals">
            {goals.map((g) => {
              const meta = GOAL_STATUS_META[g.status];
              const value = g.value == null ? "" : `${g.value}${g.unit ?? ""}`;
              return (
                <li key={g.key} className="cv2-goal">
                  <span className={meta.cls}>{meta.label}</span>
                  <span className="cv2-goal-label">{g.label}</span>
                  <span className="cv2-goal-value">
                    {value}
                    {g.status === "partial" && g.missing_detail ? `（待补：${g.missing_detail}）` : ""}
                    {g.status === "deferred" && g.missing_detail ? `（${g.missing_detail}）` : ""}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
      {state.alternative_offer_ids.length > 0 && (
        <div className="cv2-alt-line">
          替代方案单列：
          {state.alternative_offer_ids.map((id) => (
            <span className="cv2-chip cv2-chip-alt" key={id}>
              {state.offer_labels[id] ?? id}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function CompareTable({ rows, weights }: { rows: RankedRowView[]; weights: { price_weight: number; delivery_weight: number } }) {
  const groups = new Map<string, RankedRowView[]>();
  for (const row of rows) {
    const list = groups.get(row.group_key) ?? [];
    list.push(row);
    groups.set(row.group_key, list);
  }
  return (
    <div className="cv2-card">
      <div className="cv2-card-head">
        60/40 比价表（价格 {weights.price_weight} / 到货 {weights.delivery_weight} · 同档位×租期分组）
      </div>
      {[...groups.entries()].map(([groupKey, groupRows]) => (
        <div className="cv2-group" key={groupKey}>
          <div className="cv2-group-title">{groupKey}</div>
          <table className="cv2-table">
            <thead>
              <tr>
                <th>供应商</th>
                <th>月租</th>
                <th>含税总成本</th>
                <th>押金</th>
                <th>到场</th>
                <th>得分</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              {groupRows.map((row) => (
                <tr key={`${row.supplier_id}-${row.offer_id}-${row.term_months ?? "x"}`}>
                  <td>{row.supplier_name}</td>
                  <td className="cv2-mono">{row.monthly_rent != null ? `¥${row.monthly_rent}` : "—"}</td>
                  <td className="cv2-mono">{row.total_cost != null ? `¥${row.total_cost}` : "—"}</td>
                  <td className="cv2-mono">{row.refundable_deposit != null ? `¥${row.refundable_deposit}` : "—"}</td>
                  <td className="cv2-mono">
                    {row.lead_time_days != null ? `${row.lead_time_days}天` : "—"}
                    {row.stock_status ? ` · ${STOCK_LABEL[row.stock_status] ?? row.stock_status}` : ""}
                  </td>
                  <td className="cv2-mono cv2-score">{row.score != null ? row.score.toFixed(1) : "—"}</td>
                  <td>
                    <details className="cv2-ev">
                      <summary>{row.status_label}</summary>
                      <div className="cv2-ev-reason">{row.reason}</div>
                      {row.evidence_quotes.length > 0 && (
                        <ul className="cv2-ev-list">
                          {row.evidence_quotes.map((quote, i) => (
                            <li key={i}>“{quote}”</li>
                          ))}
                        </ul>
                      )}
                    </details>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}

function FollowupList({ runOut }: { runOut: RunOut }) {
  const followups = runOut.goal_states.filter((s) => s.followup_required);
  if (!followups.length) {
    return (
      <div className="cv2-card">
        <div className="cv2-card-head">待跟进清单</div>
        <div className="cv2-empty">本轮无需跟进。</div>
      </div>
    );
  }
  return (
    <div className="cv2-card">
      <div className="cv2-card-head">待跟进清单（{followups.length}）</div>
      {followups.map((s) => (
        <div className="cv2-followup" key={s.supplier_id}>
          <div>
            <strong>{s.supplier_name}</strong>
            <span className="cv2-muted"> · {s.followup_reason}</span>
          </div>
          <div className="cv2-muted cv2-mono">
            联系人 {s.contact_person ?? "—"} · 回复渠道 {s.reply_channel ?? "—"}
          </div>
        </div>
      ))}
    </div>
  );
}

function SelftestReport({ checks, ms }: { checks: SelftestCheck[]; ms: number | null }) {
  const pass = checks.filter((c) => c.pass).length;
  return (
    <section className="cv2-selftest">
      <h2 className="cv2-col-title">
        端到端自测报告（{pass}/{checks.length} 通过 · {ms ?? "?"}ms · offline 0-token）
      </h2>
      <ul className="cv2-checks">
        {checks.map((c) => (
          <li key={c.name} className={c.pass ? "cv2-check-ok" : "cv2-check-bad"}>
            <span className="cv2-check-mark">{c.pass ? "PASS" : "FAIL"}</span>
            {c.name}
            {c.detail && <span className="cv2-muted"> — {c.detail}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

const CSS = `
.cv2-shell { min-height: 100svh; padding: 20px clamp(16px, 3vw, 36px) 60px; }
.cv2-topbar { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 14px; }
.cv2-eyebrow { color: var(--green); font-size: 11px; letter-spacing: 0.14em; text-transform: uppercase; font-weight: 700; }
.cv2-title { margin: 4px 0 2px; font-size: 26px; letter-spacing: -0.03em; }
.cv2-sub { color: var(--muted); font-size: 13px; }
.cv2-top-actions { display: flex; align-items: center; gap: 10px; flex-shrink: 0; flex-wrap: wrap; justify-content: flex-end; }
.cv2-mode { display: inline-flex; border: 1px solid var(--line); border-radius: 999px; overflow: hidden; }
.cv2-mode-btn { border: 0; background: transparent; color: var(--muted); font-size: 12px; padding: 6px 13px; }
.cv2-mode-btn.cv2-mode-on { background: rgba(97,215,164,0.16); color: var(--green); font-weight: 700; }
.cv2-pill { font-size: 12px; padding: 4px 10px; border-radius: 999px; border: 1px solid var(--line); }
.cv2-pill-good { color: var(--green); border-color: rgba(97, 215, 164, 0.4); }
.cv2-pill-bad { color: var(--danger); border-color: rgba(255, 123, 117, 0.4); }
.cv2-error { margin: 0 0 12px; padding: 10px 14px; border: 1px solid rgba(255,123,117,0.45); border-radius: 10px; color: var(--danger); font-size: 13px; background: rgba(255,123,117,0.08); }
.cv2-grid { display: grid; grid-template-columns: minmax(300px, 1.05fr) minmax(340px, 1.25fr) minmax(340px, 1.2fr); gap: 14px; align-items: start; }
@media (max-width: 1080px) { .cv2-grid { grid-template-columns: 1fr; } }
.cv2-col { border: 1px solid var(--line); border-radius: 14px; padding: 16px; background: var(--panel); backdrop-filter: blur(14px); display: flex; flex-direction: column; gap: 12px; }
.cv2-col-title { margin: 0; font-size: 15px; letter-spacing: -0.01em; }
.cv2-label { color: var(--muted); font-size: 12px; }
.cv2-textarea { width: 100%; resize: vertical; background: rgba(255,255,255,0.04); color: var(--ink); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; font-size: 13px; line-height: 1.6; }
.cv2-btn { border: 1px solid var(--line); border-radius: 10px; padding: 8px 14px; background: rgba(255,255,255,0.05); color: var(--ink); font-size: 13px; text-decoration: none; }
.cv2-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.cv2-btn-primary { background: rgba(97,215,164,0.16); border-color: rgba(97,215,164,0.5); color: var(--green); font-weight: 600; }
.cv2-btn-accent { background: var(--green); border-color: var(--green); color: #07100c; font-weight: 700; }
.cv2-btn-mini { padding: 3px 9px; font-size: 11.5px; border-radius: 8px; }
.cv2-btn-rec { background: rgba(255,123,117,0.18); border-color: rgba(255,123,117,0.6); color: var(--danger); font-weight: 700; }
.cv2-card { border: 1px solid var(--line); border-radius: 12px; padding: 12px; display: flex; flex-direction: column; gap: 10px; background: rgba(255,255,255,0.02); }
.cv2-card-head { font-size: 13px; font-weight: 700; display: flex; justify-content: space-between; gap: 8px; align-items: center; }
.cv2-head-meta { font-weight: 400; font-size: 12px; }
.cv2-muted { color: var(--muted); }
.cv2-mono { font-variant-numeric: tabular-nums; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; }
.cv2-note { font-size: 12px; line-height: 1.55; }
.cv2-q { display: flex; flex-direction: column; gap: 6px; padding-bottom: 10px; border-bottom: 1px dashed var(--line); }
.cv2-q-text { font-size: 13px; }
.cv2-q-row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.cv2-input { flex: 1; min-width: 0; background: rgba(255,255,255,0.04); color: var(--ink); border: 1px solid var(--line); border-radius: 8px; padding: 7px 10px; font-size: 13px; }
.cv2-kv { display: flex; gap: 10px; font-size: 12.5px; line-height: 1.6; align-items: baseline; }
.cv2-k { color: var(--muted); flex-shrink: 0; width: 62px; }
.cv2-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.cv2-chip { border: 1px solid var(--line); border-radius: 999px; padding: 2px 9px; font-size: 11.5px; color: var(--muted); }
.cv2-chip-btn { cursor: pointer; background: transparent; }
.cv2-chip-btn:disabled { opacity: 0.45; }
.cv2-chip-ok { color: var(--green); border-color: rgba(97,215,164,0.45); }
.cv2-chip-off { color: var(--danger); border-color: rgba(255,123,117,0.45); }
.cv2-chip-alt { color: #b7a9ff; border-color: rgba(183,169,255,0.45); }
.cv2-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.cv2-table th { text-align: left; color: var(--muted); font-weight: 500; font-size: 11.5px; padding: 5px 8px; border-bottom: 1px solid var(--line); white-space: nowrap; }
.cv2-table td { padding: 6px 8px; border-bottom: 1px dashed rgba(255,255,255,0.06); vertical-align: top; }
.cv2-row-active td { background: rgba(97,215,164,0.07); }
.cv2-notes { color: var(--muted); font-size: 12px; }
.cv2-auth { display: flex; gap: 8px; align-items: flex-start; font-size: 12.5px; color: var(--muted); line-height: 1.5; }
.cv2-auth input { margin-top: 2px; }
.cv2-empty { color: var(--muted); font-size: 12.5px; padding: 10px; border: 1px dashed var(--line); border-radius: 10px; text-align: center; }
.cv2-exec { display: grid; grid-template-columns: 10px 1fr auto 72px auto; gap: 8px; align-items: center; padding: 7px 0; border-bottom: 1px dashed rgba(255,255,255,0.06); }
.cv2-dot { width: 9px; height: 9px; border-radius: 50%; background: var(--muted); }
.cv2-dot-ok { background: var(--green); box-shadow: 0 0 0 4px rgba(97,215,164,0.12); }
.cv2-dot-bad { background: var(--danger); box-shadow: 0 0 0 4px rgba(255,123,117,0.12); }
.cv2-exec-name { font-size: 13px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cv2-exec-meta { color: var(--muted); white-space: nowrap; }
.cv2-exec-bar { display: block; height: 6px; border-radius: 4px; background: rgba(255,255,255,0.08); overflow: hidden; }
.cv2-exec-bar span { display: block; height: 100%; background: var(--green); transition: width 0.4s ease; }
.cv2-live { border-color: rgba(97,215,164,0.4); }
.cv2-chat { display: flex; flex-direction: column; gap: 8px; max-height: 340px; overflow-y: auto; padding: 4px 2px; }
.cv2-msg { display: flex; flex-direction: column; gap: 2px; max-width: 92%; }
.cv2-msg-agent { align-self: flex-start; }
.cv2-msg-supplier { align-self: flex-end; align-items: flex-end; }
.cv2-msg-meta { font-size: 10.5px; color: var(--muted); }
.cv2-msg-text { font-size: 12.8px; line-height: 1.55; padding: 7px 11px; border-radius: 12px; border: 1px solid var(--line); background: rgba(255,255,255,0.04); overflow-wrap: anywhere; white-space: pre-wrap; }
.cv2-msg-agent .cv2-msg-text { border-color: rgba(97,215,164,0.35); background: rgba(97,215,164,0.08); }
.cv2-msg-supplier .cv2-msg-text { border-color: rgba(125,196,255,0.35); background: rgba(125,196,255,0.07); }
.cv2-disc-list { display: flex; flex-direction: column; gap: 4px; }
.cv2-disc { display: flex; gap: 8px; align-items: center; font-size: 12.5px; }
.cv2-live-goal { border-color: rgba(97,215,164,0.4); }
.cv2-goal-flash { animation: cv2-flash 1.6s ease; border-radius: 6px; }
@keyframes cv2-flash { 0% { background: rgba(97,215,164,0.35); } 100% { background: transparent; } }
.cv2-offer { padding-top: 8px; }
.cv2-offer-name { font-size: 12px; color: var(--green); font-weight: 700; margin-bottom: 6px; }
.cv2-goals { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
.cv2-goal { display: flex; gap: 8px; align-items: baseline; font-size: 12.5px; padding: 1px 4px; }
.cv2-goal-label { flex-shrink: 0; }
.cv2-goal-value { color: var(--muted); min-width: 0; overflow-wrap: anywhere; }
.cv2-badge { flex-shrink: 0; font-size: 10.5px; padding: 1px 7px; border-radius: 999px; border: 1px solid var(--line); }
.cv2-b-answered { color: var(--green); border-color: rgba(97,215,164,0.5); background: rgba(97,215,164,0.1); }
.cv2-b-partial { color: #ffcf7d; border-color: rgba(255,207,125,0.5); background: rgba(255,207,125,0.08); }
.cv2-b-deferred { color: #7dc4ff; border-color: rgba(125,196,255,0.5); background: rgba(125,196,255,0.08); }
.cv2-b-pending { color: var(--muted); }
.cv2-b-na { color: #b7a9ff; border-color: rgba(183,169,255,0.5); }
.cv2-b-declined { color: var(--danger); border-color: rgba(255,123,117,0.5); }
.cv2-alt-line { display: flex; gap: 6px; align-items: center; font-size: 12px; color: var(--muted); flex-wrap: wrap; }
.cv2-group { margin-top: 8px; }
.cv2-group-title { font-size: 12.5px; font-weight: 700; color: var(--green); margin-bottom: 4px; }
.cv2-score { color: var(--green); font-weight: 700; }
.cv2-ev summary { cursor: pointer; font-size: 12px; color: var(--muted); }
.cv2-ev-reason { color: var(--muted); font-size: 12px; padding: 6px 2px; }
.cv2-ev-list { margin: 4px 0 0; padding-left: 16px; font-size: 12px; color: var(--muted); display: flex; flex-direction: column; gap: 4px; }
.cv2-followup { display: flex; flex-direction: column; gap: 2px; font-size: 12.5px; padding: 6px 0; border-bottom: 1px dashed rgba(255,255,255,0.06); }
.cv2-details summary { cursor: pointer; color: var(--muted); font-size: 12.5px; }
.cv2-pre { margin: 8px 0 0; padding: 10px; border: 1px solid var(--line); border-radius: 10px; background: rgba(0,0,0,0.25); font-size: 11.5px; line-height: 1.55; overflow: auto; max-height: 320px; color: var(--muted); white-space: pre-wrap; }
.cv2-pub { border: 1px dashed var(--line); border-radius: 10px; padding: 9px 11px; font-size: 12.5px; display: flex; flex-direction: column; gap: 6px; }
.cv2-pub-ok { border-color: rgba(97,215,164,0.5); color: var(--green); }
.cv2-pub-dry { border-color: rgba(255,207,125,0.5); color: #ffcf7d; }
.cv2-selftest { margin-top: 16px; border: 1px solid var(--line); border-radius: 14px; padding: 16px; background: var(--panel); }
.cv2-checks { list-style: none; margin: 10px 0 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap: 6px 18px; }
.cv2-checks li { font-size: 12.5px; display: flex; gap: 8px; align-items: baseline; padding: 3px 0; }
.cv2-check-mark { font-family: ui-monospace, Menlo, monospace; font-size: 10.5px; font-weight: 700; padding: 1px 6px; border-radius: 5px; flex-shrink: 0; }
.cv2-check-ok .cv2-check-mark { color: var(--green); background: rgba(97,215,164,0.12); }
.cv2-check-bad .cv2-check-mark { color: var(--danger); background: rgba(255,123,117,0.12); }
`;
