"use client";

/**
 * consult-v2 · 通用询价 Agent V2 工作台（M3–M7）
 *
 * 布局：
 * - 左侧历史任务切换条（SQLite Checkpointer 持久化，刷新自动恢复任务与对话/账本）
 * - 左栏 对话澄清（① 自由文本需求 + ② 单选/多选选项卡澄清 + 可勾选/增删目标芯片 + ③ 名单三源）
 * - 中栏 授权执行（④ 供应商名单 + 红线授权 + L1 离线批量 + ⑤ 活会话对练：聊天 / 🎤 语音 / AI 自动对打）
 * - 右栏 GoalState 与比价（⑥ 六状态账本 + ⚡ 新派生追问高亮 + 跨通话市场反馈建议卡 + 60/40 比价 + 一键写飞书）
 *
 * 自测钩子：「一键端到端自测」走完 intake→plan→run→活会话→compare→publish（?selftest=1 自动触发，0-token）。
 * 严禁真实外呼。
 */
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { RealPhonePanel } from "./real-phone-panel";

import { feishuTableUrl } from "@/lib/feishu-schema";
import {
  buildInquiryReportMarkdown,
  buildSummaryText,
  buildTranscriptMarkdown,
  downloadTextFile,
} from "@/lib/inquiry-v2/report-export";
import { ensureRehearsalSupplier } from "@/lib/inquiry-v2/rehearsal";
import type {
  CallResultView,
  CallTaskView,
  ClarificationQuestion,
  CompareOut,
  DiscoveredCandidateView,
  EditedFieldsPatch,
  FeedbackAnalyzeOut,
  FeedbackApplyOut,
  FeedbackSuggestionView,
  FieldSpecView,
  GoalItemView,
  GoalStateView,
  GoalStatusValue,
  IntakeResultView,
  LedgerGoalView,
  LiveDirectiveView,
  LiveGoalStateView,
  LiveSessionStateJson,
  PublishResultView,
  QueueNextItemView,
  QueueNextOut,
  RankedRowView,
  RunOut,
  SessionStartOut,
  SessionTurnOut,
  SessionVoiceTurnOut,
  SupplierRefView,
  SupplierSessionRecordView,
  TaskDetailOut,
  TaskRevisionView,
  TaskSummaryView,
  TasksListOut,
  VoiceLatencyView,
} from "@/lib/inquiry-v2/types";

const SELFTEST_REQUEST =
  "帮我找深圳能租4070和4090工作站的供应商，半年和一年都要问，最好有现货。";
const ACTIVE_TASK_STORAGE_KEY = "consult_v2_active_task_id";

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

const PROFILE_BADGE: Record<string, string> = {
  workstation_rental: "工作站租赁",
  equipment_purchase: "设备采购",
  universal: "通用行业",
};

const FEEDBACK_ACTION_LABEL: Record<FeedbackSuggestionView["action_type"], string> = {
  add_subject: "新增对比标的",
  add_field: "新增必问字段",
  relax_constraint: "放宽约束条件",
};

/**
 * M9-A · 一期 A 主链条：左栏第一顺位一键场景（工作站租赁低配/高配双档询价）。
 * 覆盖 8 项核心信息：品牌/代理商、现货、供货时间、低配三租、高配三租、售后。
 */
const WORKSTATION_DUAL_SCENARIO =
  "帮我在深圳找企业塔式工作站租赁供应商（联想、浪潮、华为、华三、戴尔、惠普、易点云这类品牌/代理商都可以），" +
  "要低配版和高配版两档一起询价：每档分别问手里有没有整机现货、供货时间（付款后几天到深圳）、" +
  "月租、半年租、年租三个价（含税），以及售后服务怎么样（坏件怎么换、多久响应、能否上门）。" +
  "不核对详细硬件参数，先跑通询价主链条。";

/** 快捷测试句胶囊：覆盖 L1/M7 关键场景（含隐性费用派生子目标与替代型号）。 */
const QUICK_LINES: { label: string; text: string }[] = [
  {
    label: "标准报价",
    text: "您好，两档都有现货：低配4070半年1100一年950，高配4090半年2100一年1850，都含税。",
  },
  { label: "未税800", text: "我们低配报价未税800一个月，开13%专票要另加税点。" },
  { label: "4090无货推5080", text: "高配4090没货了，有5080可以替代，一年租大概1500一个月含税。" },
  {
    label: "隐性管理费",
    text: "对了，除了租金外还要另收800元管理费，而且押三付一。",
  },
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

interface CustomFieldDraft {
  tempId: string;
  label: string;
}

async function postJson<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = (await res.json()) as T & { ok?: boolean; error?: string; detail?: string };
  if (!res.ok || data.ok !== true) {
    throw new Error(`${url} -> ${res.status} ${data.error ?? "unknown"}`);
  }
  return data;
}

async function getJson<T>(url: string): Promise<T> {
  const res = await fetch(url, { cache: "no-store" });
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
  return Object.values(goals).sort((a, b) => {
    const dynDiff = Number(Boolean(b.is_dynamic)) - Number(Boolean(a.is_dynamic));
    if (dynDiff !== 0) return dynDiff;
    return (a.offer_id + a.field_id).localeCompare(b.offer_id + b.field_id);
  });
}

function goalStateFromSessionState(state: LiveSessionStateJson | null): LiveGoalStateView | null {
  if (!state) return null;
  const ledger = (
    state as {
      ledger?: {
        business_match?: string | null;
        alternative_offer_ids?: string[];
        goals?: Record<string, LedgerGoalView>;
      };
    }
  ).ledger;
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

function chatFromSessionState(state: LiveSessionStateJson | null, seqRef: { current: number }): ChatMsg[] {
  if (!state) return [];
  const transcript = (
    state as { transcript?: Array<{ speaker?: string; text?: string }>; turns?: Array<[string, string]> }
  ).transcript;
  if (Array.isArray(transcript) && transcript.length > 0) {
    return transcript.map((t) => {
      seqRef.current += 1;
      return {
        id: seqRef.current,
        role: t.speaker === "supplier" ? "supplier" : "agent",
        text: String(t.text ?? ""),
        meta: "已恢复",
      };
    });
  }
  const turns = (state as { turns?: Array<[string, string]> }).turns;
  if (Array.isArray(turns) && turns.length > 0) {
    return turns.map(([role, text]) => {
      seqRef.current += 1;
      return {
        id: seqRef.current,
        role: role === "supplier" ? "supplier" : "agent",
        text: String(text ?? ""),
        meta: "已恢复",
      };
    });
  }
  return [];
}

function isRootQualificationField(field: FieldSpecView): boolean {
  return field.scope === "supplier" && (!field.depends_on || field.depends_on.length === 0);
}

function formatShortTime(iso: string): string {
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso.slice(0, 16);
    const pad = (n: number) => String(n).padStart(2, "0");
    return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  } catch {
    return "";
  }
}

export default function ConsultV2Page() {
  const [request, setRequest] = useState("");
  const [mode, setMode] = useState<LiveMode>("live");
  const [intake, setIntake] = useState<IntakeResultView | null>(null);
  const [answers, setAnswers] = useState<Record<string, string | string[]>>({});
  const [customInputs, setCustomInputs] = useState<Record<string, string>>({});
  const [removedFieldIds, setRemovedFieldIds] = useState<Set<string>>(new Set());
  const [addedFields, setAddedFields] = useState<CustomFieldDraft[]>([]);
  const [newFieldLabel, setNewFieldLabel] = useState("");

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

  // —— M7 左侧历史任务与 Checkpoint ——
  const [taskHistory, setTaskHistory] = useState<TaskSummaryView[]>([]);
  const [activeTaskId, setActiveTaskId] = useState<string | null>(null);
  // M8.5 防串台：记录生成当前供应商计划时的需求文本快照，改文本未重新生成即视为失配。
  const [planRequestText, setPlanRequestText] = useState<string | null>(null);
  const [summaryCopied, setSummaryCopied] = useState(false);
  const [revisions, setRevisions] = useState<TaskRevisionView[]>([]);
  const [checkpointNotice, setCheckpointNotice] = useState<string | null>(null);
  // FR-014 · 服务端任务队列：这一单「下一家待拨打」由服务端返回，刷新不丢。
  const [queueNext, setQueueNext] = useState<QueueNextItemView | null>(null);

  // —— M7 跨通话市场反馈建议卡 ——
  const [feedbackSuggestions, setFeedbackSuggestions] = useState<FeedbackSuggestionView[]>([]);
  const [selectedSuggestionIds, setSelectedSuggestionIds] = useState<Set<string>>(new Set());
  const [feedbackBanner, setFeedbackBanner] = useState<string | null>(null);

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
  const didBootstrapRef = useRef(false);

  const questions: ClarificationQuestion[] = intake?.clarification_questions ?? [];

  const appendChat = useCallback((role: "agent" | "supplier", text: string, meta?: string) => {
    chatSeq.current += 1;
    return { id: chatSeq.current, role, text, meta } satisfies ChatMsg;
  }, []);

  const syncActiveTaskPointer = useCallback((taskId: string | null) => {
    setActiveTaskId(taskId);
    if (typeof window === "undefined") return;
    try {
      if (taskId) {
        window.localStorage.setItem(ACTIVE_TASK_STORAGE_KEY, taskId);
      } else {
        window.localStorage.removeItem(ACTIVE_TASK_STORAGE_KEY);
      }
      const url = new URL(window.location.href);
      if (taskId) url.searchParams.set("taskId", taskId);
      else url.searchParams.delete("taskId");
      window.history.replaceState({}, "", url.toString());
    } catch {
      // ignore storage/history errors
    }
  }, []);

  const refreshTaskList = useCallback(async (): Promise<TaskSummaryView[]> => {
    try {
      const out = await getJson<TasksListOut>("/api/inquiry-v2/tasks");
      setTaskHistory(out.tasks);
      return out.tasks;
    } catch {
      return [];
    }
  }, []);

  // FR-014 · 读写服务端队列：恢复任务和每轮结束后刷新「下一家待拨打」，
  // 进度以服务端 SQLite 为准，页面刷新不丢。非阻塞，失败时静默清空。
  const refreshQueueNext = useCallback(async (taskId: string | null) => {
    if (!taskId) {
      setQueueNext(null);
      return;
    }
    try {
      const out = await getJson<QueueNextOut>(
        `/api/inquiry-v2/queue/next?task_id=${encodeURIComponent(taskId)}`,
      );
      setQueueNext(out.found && out.queue_item ? out.queue_item : null);
    } catch {
      setQueueNext(null);
    }
  }, []);

  const initClarificationDefaults = useCallback((qs: ClarificationQuestion[]) => {
    const nextAnswers: Record<string, string | string[]> = {};
    for (const q of qs) {
      if (q.selection_mode === "multi") {
        const defaultOpt =
          q.options?.find((o) => o === q.default_value || o.includes(q.default_value)) ??
          q.options?.[0];
        nextAnswers[q.field] = defaultOpt ? [defaultOpt] : q.default_value ? [q.default_value] : [];
      } else {
        const defaultOpt =
          q.options?.find((o) => o === q.default_value || o.includes(q.default_value)) ??
          q.default_value ??
          q.options?.[0] ??
          "";
        nextAnswers[q.field] = defaultOpt;
      }
    }
    setAnswers(nextAnswers);
    setCustomInputs({});
  }, []);

  const buildEditedFieldsPatch = useCallback((): EditedFieldsPatch | undefined => {
    const remove = [...removedFieldIds];
    const add = addedFields
      .map((f) => ({ label: f.label.trim() }))
      .filter((f) => Boolean(f.label));
    if (!remove.length && !add.length) return undefined;
    return { remove, add };
  }, [addedFields, removedFieldIds]);

  const runFeedbackAnalyze = useCallback(
    async (
      spec: IntakeResultView["spec"],
      results: CallResultView[],
      dynamicGoals?: LedgerGoalView[],
    ) => {
      if (!results.length && !(dynamicGoals && dynamicGoals.length)) return;
      try {
        const out = await postJson<FeedbackAnalyzeOut>("/api/inquiry-v2/feedback/analyze", {
          spec,
          results,
          dynamic_goals: dynamicGoals?.filter((g) => g.is_dynamic),
        });
        setFeedbackSuggestions(out.suggestions);
        setSelectedSuggestionIds(new Set(out.suggestions.map((s) => s.id)));
      } catch {
        // non-blocking advisory
      }
    },
    [],
  );

  // ---------------------------------------------------------------------
  // SQLite Checkpointer：恢复指定任务及其全部会话/账本
  // ---------------------------------------------------------------------
  const loadTaskById = useCallback(
    async (taskId: string) => {
      setBusy(`load:${taskId}`);
      setError(null);
      try {
        const detail = await getJson<TaskDetailOut>(
          `/api/inquiry-v2/tasks/${encodeURIComponent(taskId)}`,
        );
        if (!detail.found || !detail.task) {
          setError(`未找到任务 ${taskId}`);
          return;
        }
        const { task } = detail;
        const restoredIntake: IntakeResultView = {
          spec: task.spec,
          clarification_questions: [],
          captured_constraints: task.spec.constraints,
          parser_source: "offline",
          rounds: [{ user_text: task.spec.objective, parser_source: "offline", resolved_fields: [] }],
        };
        setRequest(task.spec.objective);
        setIntake(restoredIntake);
        setRevisions(detail.revisions ?? task.revisions ?? []);
        setRemovedFieldIds(new Set());
        setAddedFields([]);
        setNewFieldLabel("");
        setAnswers({});
        setCustomInputs({});
        setRunOut(null);
        setChecks(null);
        setPublishOut(null);
        setFeedbackBanner(null);
        setFeedbackSuggestions([]);
        setStage("ready");
        syncActiveTaskPointer(task.task_id);

        // Compile call tasks from restored spec
        const planOut = await postJson<{ call_tasks: CallTaskView[] }>("/api/inquiry-v2/plan", {
          spec: task.spec,
        });
        setCallTasks(ensureRehearsalSupplier(planOut.call_tasks, task.spec.objective));
        setPlanRequestText(task.spec.objective.trim());

        const sessions: SupplierSessionRecordView[] = detail.sessions ?? [];
        const completedResults = sessions
          .map((s) => s.result)
          .filter((r): r is CallResultView => Boolean(r));
        setSessionResults(completedResults);

        // Restore most recent session (with live chat + ledger)
        const latestSession = [...sessions].reverse().find((s) => s.state != null);
        if (latestSession && latestSession.state) {
          const matchedTask =
            planOut.call_tasks.find((t) => t.supplier.supplier_id === latestSession.supplier_id) ??
            (latestSession.state.call_task as CallTaskView | undefined) ??
            planOut.call_tasks[0];
          const goals = ledgerFromState(latestSession.state);
          prevStatusRef.current = new Map(goals.map((g) => [g.key, g.status]));
          setSession({
            task: matchedTask,
            state: latestSession.status === "completed" ? null : latestSession.state,
            chat: chatFromSessionState(latestSession.state, chatSeq),
            goalState: goalStateFromSessionState(latestSession.state),
            ledgerGoals: goals,
            changedKeys: new Set(),
            hangupReason:
              latestSession.result?.hangup_reason ??
              (latestSession.status === "completed" ? "completed" : null),
            canFinish: latestSession.status !== "completed",
            directive: null,
            latency: null,
          });
        } else {
          setSession(null);
        }

        if (completedResults.length > 0) {
          try {
            const cmp = await postJson<CompareOut>("/api/inquiry-v2/compare", {
              spec: task.spec,
              results: completedResults,
            });
            setCompareOut(cmp);
          } catch {
            setCompareOut(null);
          }
          const dynamicFromSessions = sessions.flatMap((s) =>
            ledgerFromState(s.state).filter((g) => g.is_dynamic),
          );
          await runFeedbackAnalyze(task.spec, completedResults, dynamicFromSessions);
        } else {
          setCompareOut(null);
        }
        setCheckpointNotice(
          `已从 SQLite 恢复任务「${task.title.slice(0, 24)}」· v${task.revision}（${sessions.length} 条会话）`,
        );
        // FR-014：恢复后从服务端队列取「下一家待拨打」。
        void refreshQueueNext(task.task_id);
      } catch (err) {
        setError(String(err));
      } finally {
        setBusy(null);
      }
    },
    [refreshQueueNext, runFeedbackAnalyze, syncActiveTaskPointer],
  );

  const handleNewTask = useCallback(() => {
    syncActiveTaskPointer(null);
    setRequest("");
    setPlanRequestText(null);
    setIntake(null);
    setAnswers({});
    setCustomInputs({});
    setRemovedFieldIds(new Set());
    setAddedFields([]);
    setNewFieldLabel("");
    setCallTasks(null);
    setAuthorized(false);
    setRunOut(null);
    setSession(null);
    setSessionResults([]);
    setCompareOut(null);
    setPublishOut(null);
    setRevisions([]);
    setFeedbackSuggestions([]);
    setSelectedSuggestionIds(new Set());
    setFeedbackBanner(null);
    setCheckpointNotice(null);
    setQueueNext(null);
    setError(null);
    setStage("intake");
  }, [syncActiveTaskPointer]);

  // ---------------------------------------------------------------------
  // 左栏：intake / clarify / editable target fields / plan
  // ---------------------------------------------------------------------
  const handleIntake = useCallback(async () => {
    setBusy("intake");
    setError(null);
    setCheckpointNotice(null);
    setFeedbackBanner(null);
    setFeedbackSuggestions([]);
    try {
      const out = await postJson<{
        result: IntakeResultView;
        mode_effective: string;
        degraded_reason?: string;
      }>("/api/inquiry-v2/intake", { request, mode });
      if (out.degraded_reason) {
        setError(`活交互已降级为离线模板（${out.degraded_reason}）`);
      }
      setIntake(out.result);
      setRemovedFieldIds(new Set());
      setAddedFields([]);
      setNewFieldLabel("");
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
      setRevisions([]);
      initClarificationDefaults(out.result.clarification_questions);
      setStage(out.result.clarification_questions.length ? "clarify" : "ready");

      // Persist newly parsed task to SQLite Checkpointer
      try {
        await postJson("/api/inquiry-v2/tasks", {
          spec: out.result.spec,
          title: request.trim().slice(0, 60) || out.result.spec.objective,
        });
        syncActiveTaskPointer(out.result.spec.task_id);
        await refreshTaskList();
      } catch {
        // non-blocking checkpoint
      }
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [initClarificationDefaults, mode, refreshTaskList, request, syncActiveTaskPointer]);

  const handleClarify = useCallback(async () => {
    if (!intake) return;
    setBusy("clarify");
    setError(null);
    try {
      const mergedAnswers: Record<string, unknown> = {};
      for (const q of intake.clarification_questions) {
        const custom = (customInputs[q.field] ?? "").trim();
        const selected = answers[q.field];
        if (q.selection_mode === "multi") {
          const list = Array.isArray(selected) ? [...selected] : selected ? [selected] : [];
          if (custom && !list.includes(custom)) list.push(custom);
          if (q.field === "rental_terms") {
            const months: number[] = [];
            for (const item of list) {
              if (item.includes("半年") || item.includes("6")) months.push(6);
              if (item.includes("一年") || item.includes("12")) months.push(12);
            }
            mergedAnswers[q.field] = months.length ? months : list;
          } else {
            mergedAnswers[q.field] = list;
          }
        } else {
          const val = custom || (Array.isArray(selected) ? selected[0] ?? "" : selected ?? q.default_value);
          if (q.field === "stock_policy") {
            if (val.includes("必须现货")) mergedAnswers[q.field] = "required";
            else if (val.includes("优先现货")) mergedAnswers[q.field] = "preferred";
            else mergedAnswers[q.field] = val;
          } else {
            mergedAnswers[q.field] = val;
          }
        }
      }

      const editedFields = buildEditedFieldsPatch();
      const out = await postJson<{ result: IntakeResultView }>("/api/inquiry-v2/clarify", {
        result: intake,
        answers: mergedAnswers,
        ...(editedFields ? { edited_fields: editedFields } : {}),
      });
      setIntake(out.result);
      setRemovedFieldIds(new Set());
      setAddedFields([]);
      setNewFieldLabel("");
      initClarificationDefaults(out.result.clarification_questions);
      setStage(out.result.clarification_questions.length ? "clarify" : "ready");

      // Checkpoint updated spec to SQLite
      try {
        await postJson("/api/inquiry-v2/tasks", {
          spec: out.result.spec,
          title: request.trim().slice(0, 60) || out.result.spec.objective,
        });
        syncActiveTaskPointer(out.result.spec.task_id);
        await refreshTaskList();
      } catch {
        // non-blocking
      }
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [
    answers,
    buildEditedFieldsPatch,
    customInputs,
    initClarificationDefaults,
    intake,
    refreshTaskList,
    request,
    syncActiveTaskPointer,
  ]);

  const handleSaveFieldEditsOnly = useCallback(async () => {
    if (!intake) return;
    const editedFields = buildEditedFieldsPatch();
    if (!editedFields) return;
    setBusy("clarify");
    setError(null);
    try {
      const out = await postJson<{ result: IntakeResultView }>("/api/inquiry-v2/clarify", {
        result: intake,
        answers: {},
        edited_fields: editedFields,
      });
      setIntake(out.result);
      setRemovedFieldIds(new Set());
      setAddedFields([]);
      setNewFieldLabel("");
      await postJson("/api/inquiry-v2/tasks", {
        spec: out.result.spec,
        title: request.trim().slice(0, 60) || out.result.spec.objective,
      });
      await refreshTaskList();
      setCheckpointNotice(`目标字段已保存（共 ${out.result.spec.target_fields.length} 项）`);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [buildEditedFieldsPatch, intake, refreshTaskList, request]);

  const handleAddCustomField = useCallback(() => {
    const clean = newFieldLabel.trim();
    if (!clean) return;
    setAddedFields((prev) => [...prev, { tempId: `custom_${Date.now()}_${prev.length}`, label: clean }]);
    setNewFieldLabel("");
  }, [newFieldLabel]);

  const toggleOption = useCallback(
    (q: ClarificationQuestion, opt: string) => {
      if (q.selection_mode === "multi") {
        setAnswers((prev) => {
          const cur = Array.isArray(prev[q.field]) ? [...(prev[q.field] as string[])] : [];
          const next = cur.includes(opt) ? cur.filter((x) => x !== opt) : [...cur, opt];
          return { ...prev, [q.field]: next };
        });
      } else {
        setAnswers((prev) => ({ ...prev, [q.field]: opt }));
        setCustomInputs((prev) => ({ ...prev, [q.field]: "" }));
      }
    },
    [],
  );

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
          ? `无搜索 API 凭证，回退首轮种子名单（${out.candidates.length} 家）`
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
      // M8.5 防串台：附 1 条与需求行业匹配的白名单演练供应商，并记录需求快照。
      setCallTasks(ensureRehearsalSupplier(out.call_tasks, request));
      setPlanRequestText(request.trim());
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
    }, [customSuppliers, intake, request]);

  // M8.5 防串台：需求文本已改但计划仍是旧需求 → 面板醒目提示 + 禁拨。
  const rosterStale = useMemo(
    () =>
      Boolean(
        callTasks?.length &&
          (planRequestText === null ||
            (request.trim().length > 0 && request.trim() !== planRequestText)),
      ),
    [callTasks?.length, planRequestText, request],
  );

  // M9-B 修复：一键切换「工作站租赁 · 低配/高配双档」时立即清空旧任务并自动完成 intake + plan，彻底杜绝拨出旧任务（如咖啡纸杯）。
  const handleStartWorkstationDual = useCallback(async () => {
    const reqText = WORKSTATION_DUAL_SCENARIO;
    setRequest(reqText);
    setPlanRequestText(null);
    setCallTasks(null);
    setIntake(null);
    setSession(null);
    setSessionResults([]);
    setCompareOut(null);
    setPublishOut(null);
    setRunOut(null);
    setAuthorized(false);
    setChecks(null);
    setFeedbackBanner(null);
    setFeedbackSuggestions([]);
    setError(null);
    setBusy("intake");
    try {
      const intakeOut = await postJson<{
        result: IntakeResultView;
        mode_effective: string;
        degraded_reason?: string;
      }>("/api/inquiry-v2/intake", { request: reqText, mode });
      if (intakeOut.degraded_reason) {
        setError(`活交互已降级为离线模板（${intakeOut.degraded_reason}）`);
      }
      setIntake(intakeOut.result);
      setRemovedFieldIds(new Set());
      setAddedFields([]);
      setNewFieldLabel("");
      setRosterSource("seed");
      setDiscovered(null);
      setManualList([]);
      setRevisions([]);
      initClarificationDefaults(intakeOut.result.clarification_questions);

      setBusy("plan");
      const planOut = await postJson<{ call_tasks: CallTaskView[] }>("/api/inquiry-v2/plan", {
        result: intakeOut.result,
      });
      setCallTasks(ensureRehearsalSupplier(planOut.call_tasks, reqText));
      setPlanRequestText(reqText.trim());
      setStage("ready");

      try {
        await postJson("/api/inquiry-v2/tasks", {
          spec: intakeOut.result.spec,
          title: "工作站租赁 · 低配/高配双档询价",
        });
        syncActiveTaskPointer(intakeOut.result.spec.task_id);
        void refreshTaskList();
      } catch {
        // Non-blocking checkpointer persistence
      }
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [initClarificationDefaults, mode, refreshTaskList, syncActiveTaskPointer]);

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
        if ((prev && prev !== g.status) || (!prev && g.is_dynamic)) changed.add(g.key);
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
          persist: Boolean(intake?.spec.task_id),
          task_id: intake?.spec.task_id,
          session_id: task.call_task_id,
        });
        mergeTurnIntoSession(task, out, out.opening_text);
        if (intake?.spec.task_id) void refreshTaskList();
      } catch (err) {
        setError(String(err));
      } finally {
        setBusy(null);
      }
    },
    [intake?.spec.task_id, mergeTurnIntoSession, mode, refreshTaskList],
  );

  const finishAndCollect = useCallback(
    async (task: CallTaskView, state: LiveSessionStateJson) => {
      const dynamicGoals = ledgerFromState(state).filter((g) => g.is_dynamic);
      const fin = await postJson<{ call_result: CallResultView; goal_state: LiveGoalStateView }>(
        "/api/inquiry-v2/session/finish",
        {
          state,
          persist: Boolean(intake?.spec.task_id),
          task_id: intake?.spec.task_id,
          session_id: task.call_task_id,
        },
      );
      const nextResults = [
        ...sessionResults.filter((r) => r.call_task_id !== fin.call_result.call_task_id),
        fin.call_result,
      ];
      setSessionResults(nextResults);
      setSession((prev) =>
        prev && prev.task.call_task_id === task.call_task_id
          ? { ...prev, state: null, hangupReason: fin.call_result.hangup_reason }
          : prev,
      );
      if (intake?.spec) {
        try {
          const cmp = await postJson<CompareOut>("/api/inquiry-v2/compare", {
            spec: intake.spec,
            results: nextResults,
          });
          setCompareOut(cmp);
        } catch {
          // compare may fail for non-rental universal schemas with no rental offers
        }
        await runFeedbackAnalyze(intake.spec, nextResults, dynamicGoals);
        void refreshTaskList();
        // FR-014：这家的结果已由 session-finish 写进服务端队列，刷新「下一家待拨打」。
        void refreshQueueNext(intake.spec.task_id);
      }
      return fin;
    },
    [intake, refreshQueueNext, refreshTaskList, runFeedbackAnalyze, sessionResults],
  );

  const handleApplyFeedback = useCallback(async () => {
    if (!intake || !feedbackSuggestions.length || selectedSuggestionIds.size === 0) return;
    setBusy("feedback_apply");
    setError(null);
    try {
      const finishedSupplierIds = new Set(sessionResults.map((r) => r.supplier_id));
      const remaining = (callTasks ?? [])
        .filter((t) => !finishedSupplierIds.has(t.supplier.supplier_id))
        .map((t) => t.supplier);
      const out = await postJson<FeedbackApplyOut>("/api/inquiry-v2/feedback/apply", {
        spec: intake.spec,
        accepted_ids: [...selectedSuggestionIds],
        suggestions: feedbackSuggestions,
        remaining_suppliers: remaining.length ? remaining : undefined,
        title: request.trim().slice(0, 60) || intake.spec.objective,
        persist: true,
      });
      setIntake((prev) => (prev ? { ...prev, spec: out.spec } : prev));
      setTaskHistory((prev) =>
        prev.map((item) =>
          item.task_id === out.spec.task_id
            ? { ...item, revision: out.new_revision, updated_at: new Date().toISOString() }
            : item,
        ),
      );
      if (out.call_tasks && out.call_tasks.length > 0 && callTasks) {
        const recompiledBySupplier = new Map(
          out.call_tasks.map((t) => [t.supplier.supplier_id, t]),
        );
        setCallTasks(
          callTasks.map((t) => recompiledBySupplier.get(t.supplier.supplier_id) ?? t),
        );
      }
      await refreshTaskList();
      setFeedbackBanner(
        `任务已升级至 v${out.new_revision}（原 v${out.previous_revision}）：${out.change_summary}`,
      );
      setFeedbackSuggestions([]);
      setSelectedSuggestionIds(new Set());
      try {
        const detail = await getJson<TaskDetailOut>(
          `/api/inquiry-v2/tasks/${encodeURIComponent(out.spec.task_id)}`,
        );
        if (detail.found && detail.revisions) setRevisions(detail.revisions);
      } catch {
        // non-blocking
      }
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [
    callTasks,
    feedbackSuggestions,
    intake,
    refreshTaskList,
    request,
    selectedSuggestionIds,
    sessionResults,
  ]);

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
          persist: Boolean(intake?.spec.task_id),
          task_id: intake?.spec.task_id,
          session_id: session.task.call_task_id,
        });
        const nextGoals = ledgerFromState(out.state);
        const changed = new Set<string>();
        for (const g of nextGoals) {
          const prev = prevStatusRef.current.get(g.key);
          if ((prev && prev !== g.status) || (!prev && g.is_dynamic)) changed.add(g.key);
          prevStatusRef.current.set(g.key, g.status);
        }
        setSession((prev) =>
          prev
            ? {
                ...prev,
                state: out.state,
                goalState: out.goal_state,
                ledgerGoals: nextGoals,
                changedKeys: changed,
                hangupReason: out.hangup_reason,
                canFinish: out.can_finish,
                directive: out.directive,
                chat: [
                  ...prev.chat,
                  ...(out.agent_reply
                    ? [appendChat("agent", out.agent_reply, `LLM ${out.llm_latency_ms ?? "?"}ms`)]
                    : []),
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
    [appendChat, intake?.spec.task_id, session],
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

  // AI 扮供应商：对当前会话按剧本自动跑完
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
          persist: Boolean(intake?.spec.task_id),
          task_id: intake?.spec.task_id,
          session_id: session.task.call_task_id,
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
  }, [appendChat, autoRunning, finishAndCollect, intake?.spec.task_id, session]);

  // 一键自动跑完全部名单：逐家 start → 剧本对打 → finish → compare → feedback analyze
  const autoRunAll = useCallback(async () => {
    if (!callTasks || autoRunning) return;
    setAutoRunning(true);
    setError(null);
    prevStatusRef.current = new Map();
    const collected: CallResultView[] = [];
    const collectedDynamic: LedgerGoalView[] = [];
    try {
      for (const task of callTasks) {
        const started = await postJson<SessionStartOut>("/api/inquiry-v2/session/start", {
          task,
          mode,
          persist: Boolean(intake?.spec.task_id),
          task_id: intake?.spec.task_id,
          session_id: task.call_task_id,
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
            persist: Boolean(intake?.spec.task_id),
            task_id: intake?.spec.task_id,
            session_id: task.call_task_id,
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
        collectedDynamic.push(...ledgerFromState(state).filter((g) => g.is_dynamic));
        const fin = await postJson<{ call_result: CallResultView }>("/api/inquiry-v2/session/finish", {
          state,
          persist: Boolean(intake?.spec.task_id),
          task_id: intake?.spec.task_id,
          session_id: task.call_task_id,
        });
        collected.push(fin.call_result);
        setSessionResults([...collected]);
        await sleep(200);
      }
      if (intake?.spec) {
        const cmp = await postJson<CompareOut>("/api/inquiry-v2/compare", {
          spec: intake.spec,
          results: collected,
        });
        setCompareOut(cmp);
        await runFeedbackAnalyze(intake.spec, collected, collectedDynamic);
        void refreshTaskList();
      }
    } catch (err) {
      setError(String(err));
    } finally {
      setAutoRunning(false);
    }
  }, [appendChat, autoRunning, callTasks, intake, mergeTurnIntoSession, mode, refreshTaskList, runFeedbackAnalyze]);

  // ---------------------------------------------------------------------
  // 🎤 网页语音：按住说话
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
        persist: Boolean(intake?.spec.task_id),
        task_id: intake?.spec.task_id,
        session_id: session.task.call_task_id,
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
  }, [appendChat, intake?.spec.task_id, session]);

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
  // M8.5 一键操作：导出报告 / 导出逐字稿 / 复制摘要
  // ---------------------------------------------------------------------
  const handleExportReport = useCallback(() => {
    if (!intake) return;
    downloadTextFile(
      `询价报告_${intake.spec.task_id}_v${intake.spec.task_revision}.md`,
      buildInquiryReportMarkdown({
        request,
        intake,
        compareOut,
        feedbackSuggestions,
        results: sessionResults,
        generatedAt: new Date().toLocaleString("zh-CN"),
      }),
    );
  }, [compareOut, feedbackSuggestions, intake, request, sessionResults]);

  const handleExportTranscripts = useCallback(() => {
    if (!sessionResults.length) return;
    downloadTextFile(
      `通话逐字稿_${intake?.spec.task_id ?? "all"}.md`,
      buildTranscriptMarkdown(sessionResults, intake?.spec.task_id),
    );
  }, [intake?.spec.task_id, sessionResults]);

  const handleExportSingleTranscript = useCallback(
    (result: CallResultView) => {
      downloadTextFile(
        `逐字稿_${result.supplier_name}_${result.call_task_id}.md`,
        buildTranscriptMarkdown([result], result.supplier_name),
      );
    },
    [],
  );

  const handleCopySummary = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(
        buildSummaryText({
          request,
          compareOut,
          results: sessionResults,
          docxUrl: publishOut?.docx?.url ?? null,
        }),
      );
      setSummaryCopied(true);
      setTimeout(() => setSummaryCopied(false), 1500);
    } catch {
      // 剪贴板不可用（非安全上下文）时静默；按钮回落为可重试。
    }
  }, [compareOut, publishOut?.docx?.url, request, sessionResults]);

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
      setPlanRequestText(SELFTEST_REQUEST.trim());
      setAuthorized(true);

      const run = await postJson<RunOut>("/api/inquiry-v2/run", {
        result: intakeOut.result,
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
        supplier_text:
          "你好，能做，低配4070有2台现货半年租每月1100含税一年租每月950含税；高配4090有1台现货半年租每月2100含税一年租每月1850含税。",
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
        "discover: 无搜索凭证回退首轮种子名单",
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

  // 挂载引导：?selftest=1 走自测；否则加载左侧历史任务列表并按 ?taskId= 或 localStorage 自动恢复。
  useEffect(() => {
    if (didBootstrapRef.current) return;
    didBootstrapRef.current = true;
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    if (params.get("selftest") === "1") {
      void runSelftest();
      return;
    }
    void (async () => {
      const list = await refreshTaskList();
      const urlTaskId = params.get("taskId");
      const savedTaskId = window.localStorage.getItem(ACTIVE_TASK_STORAGE_KEY);
      const targetId =
        urlTaskId || (savedTaskId && list.some((t) => t.task_id === savedTaskId) ? savedTaskId : null);
      if (targetId) {
        await loadTaskById(targetId);
      }
    })();
  }, [loadTaskById, refreshTaskList, runSelftest]);

  useEffect(() => {
    return () => {
      if (revealedTimer.current) clearInterval(revealedTimer.current);
    };
  }, []);

  // 新消息自动滚到底。
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ block: "nearest" });
  }, [session?.chat.length]);

  const passCount = checks?.filter((c) => c.pass).length ?? 0;
  const failCount = checks ? checks.length - passCount : 0;
  const discoveredSelected = (discovered ?? []).filter((c) => discoveredSel.has(c.supplier_id));
  const hasFieldEdits = removedFieldIds.size > 0 || addedFields.length > 0;
  const dynamicGoalCount = session?.ledgerGoals.filter((g) => g.is_dynamic).length ?? 0;
  const voiceStudioHref = intake?.spec.task_id
    ? `/consult-v2/voice?taskId=${encodeURIComponent(intake.spec.task_id)}`
    : "/consult-v2/voice";

  return (
    <main className="cv2-shell">
      <style>{CSS}</style>

      <header className="cv2-topbar">
        <div>
          <div className="cv2-eyebrow">Universal Inquiry Agent V2 · Milestone 7</div>
          <h1 className="cv2-title">
            询价工作台 V2
            {intake && (
              <span className="cv2-rev-pill" data-testid="task-revision-badge">
                v{intake.spec.task_revision}
              </span>
            )}
          </h1>
          <div className="cv2-sub">
            选项卡澄清 + 可编辑目标 → SQLite 持久化续聊 → 通话内 ⚡ 动态派生 + 跨通话反馈升级 → 语音室双向同步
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
            href={voiceStudioHref}
            className="cv2-btn"
            data-testid="voice-studio-link"
            style={{ textDecoration: "none", display: "inline-flex", alignItems: "center", gap: 6 }}
          >
            🎤 独立语音调试页{intake?.spec.task_id ? "（携带当前任务）" : ""}
          </Link>
          <Link
            href="/consult-v2/phone"
            target="_blank"
            rel="noreferrer"
            className="cv2-btn"
            data-testid="phone-page-link"
            style={{ textDecoration: "none", display: "inline-flex", alignItems: "center", gap: 6 }}
          >
            📞 真机测试专页 ↗
          </Link>
          <button className="cv2-btn cv2-btn-accent" onClick={() => void runSelftest()} disabled={busy !== null}>
            {busy === "selftest" ? "自测运行中…" : "▶ 一键端到端自测"}
          </button>
        </div>
      </header>

      {checkpointNotice && (
        <div className="cv2-notice" data-testid="checkpoint-notice">
          💾 {checkpointNotice}
        </div>
      )}

      {queueNext && (
        <div className="cv2-notice" data-testid="queue-next-notice">
          ⏭ 下一家待拨打：{queueNext.supplier_name || queueNext.supplier_id}
          （{queueNext.status === "callback" ? "待回电" : queueNext.status === "pending" ? "待打" : queueNext.status}）
          <span className="cv2-muted">· 进度存在服务端，刷新不丢</span>
        </div>
      )}

      {feedbackBanner && (
        <div className="cv2-notice cv2-notice-good" data-testid="feedback-banner">
          🔄 {feedbackBanner}
        </div>
      )}

      {error && (
        <div className="cv2-error">
          ⚠ {error}
          {mode === "live" && <span className="cv2-muted">（活交互模式需要 LLM/ASR/TTS 凭证，缺失时自动降级）</span>}
        </div>
      )}

      <div className="cv2-layout">
        {/* 左侧历史任务切换条（SQLite Checkpointer） */}
        <aside className="cv2-sidebar" data-testid="task-history-sidebar">
          <div className="cv2-side-head">
            <span>历史任务（{taskHistory.length}）</span>
            <button
              className="cv2-btn cv2-btn-mini cv2-btn-primary"
              data-testid="new-task-btn"
              onClick={handleNewTask}
              disabled={busy !== null}
            >
              + 新建任务
            </button>
          </div>
          <div className="cv2-side-list" data-testid="task-history-list">
            {taskHistory.length === 0 ? (
              <div className="cv2-empty">解析任意需求后自动落盘 SQLite，刷新页面不丢进度。</div>
            ) : (
              taskHistory.map((t) => (
                <button
                  key={t.task_id}
                  data-testid={`task-item-${t.task_id}`}
                  className={`cv2-task-item ${activeTaskId === t.task_id ? "cv2-task-active" : ""}`}
                  onClick={() => void loadTaskById(t.task_id)}
                  disabled={busy !== null}
                >
                  <div className="cv2-task-title">{t.title}</div>
                  <div className="cv2-task-meta">
                    <span className="cv2-chip">{PROFILE_BADGE[t.profile_id] ?? t.profile_id}</span>
                    <span className="cv2-mono">v{t.revision}</span>
                    <span className="cv2-mono">{t.session_count} 通</span>
                  </div>
                  <div className="cv2-task-time cv2-mono">{formatShortTime(t.updated_at)}</div>
                </button>
              ))
            )}
          </div>
        </aside>

        <div className="cv2-grid">
          {/* 左栏：对话澄清 + 可编辑目标芯片 + 名单三源 */}
          <section className="cv2-col">
            <h2 className="cv2-col-title">① 对话澄清</h2>

            <label className="cv2-label">提出需求（任意行业自由文本，自动编译目标与选项澄清卡片）</label>
            <div style={{ display: "flex", gap: 8, marginBottom: 8, flexWrap: "wrap" }}>
              <button
                className="cv2-btn cv2-btn-accent"
                data-testid="scenario-workstation-dual"
                title="一期 A 主链条：工作站租赁低配/高配双档询价（一键清空旧任务并自动生成计划）"
                disabled={busy !== null}
                onClick={() => void handleStartWorkstationDual()}
              >
                {busy ? "正在切换工作站任务…" : "★ 一键切换：工作站租赁 · 低配/高配双档询价（联想/浪潮/华为/华三/戴尔/惠普/易点云）"}
              </button>
            </div>
            <textarea
              className="cv2-textarea"
              rows={3}
              placeholder="例：帮我找深圳能租 4070 和 4090 工作站的供应商 / 办公室保洁 / CNC 铝件加工…"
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
              <div className="cv2-card" data-testid="clarification-card">
                <div className="cv2-card-head">
                  关键澄清（{questions.length} 问 · 点选卡片即可）
                </div>
                {questions.map((q) => {
                  const isMulti = q.selection_mode === "multi";
                  const curVal = answers[q.field];
                  const selectedList = Array.isArray(curVal)
                    ? curVal
                    : curVal
                      ? [curVal]
                      : [];
                  const options = q.options && q.options.length > 0 ? q.options : [q.default_value].filter(Boolean);
                  return (
                    <div className="cv2-q" key={q.field} data-testid={`clarify-q-${q.field}`}>
                      <div className="cv2-q-head">
                        <span className="cv2-q-text">{q.question}</span>
                        <span className={`cv2-chip ${isMulti ? "cv2-chip-alt" : "cv2-chip-ok"}`}>
                          {isMulti ? "可多选" : "单选"}
                        </span>
                      </div>
                      <div className="cv2-opt-grid">
                        {options.map((opt) => {
                          const isOn = selectedList.includes(opt);
                          return (
                            <button
                              type="button"
                              key={opt}
                              className={`cv2-opt-btn ${isOn ? "cv2-opt-on" : ""}`}
                              aria-pressed={isOn}
                              onClick={() => toggleOption(q, opt)}
                            >
                              <span className="cv2-opt-mark">{isMulti ? (isOn ? "☑" : "☐") : isOn ? "●" : "○"}</span>
                              <span>{opt}</span>
                            </button>
                          );
                        })}
                      </div>
                      {q.allow_custom !== false && (
                        <div className="cv2-q-row">
                          <input
                            className="cv2-input"
                            data-testid={`clarify-custom-${q.field}`}
                            placeholder="自定义补充（可选）…"
                            value={customInputs[q.field] ?? ""}
                            onChange={(e) => {
                              const val = e.target.value;
                              setCustomInputs((prev) => ({ ...prev, [q.field]: val }));
                              if (!isMulti && val.trim()) {
                                setAnswers((prev) => ({ ...prev, [q.field]: val.trim() }));
                              }
                            }}
                          />
                          {q.default_value && (
                            <button
                              type="button"
                              className="cv2-btn cv2-btn-mini"
                              onClick={() => {
                                setCustomInputs((prev) => ({ ...prev, [q.field]: "" }));
                                setAnswers((prev) => ({
                                  ...prev,
                                  [q.field]: isMulti ? [q.default_value] : q.default_value,
                                }));
                              }}
                            >
                              用默认
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
                <button
                  className="cv2-btn cv2-btn-primary"
                  data-testid="clarify-submit-btn"
                  onClick={() => void handleClarify()}
                  disabled={busy !== null}
                >
                  {busy === "clarify" ? "合并中…" : "确认所选澄清，生成任务口径"}
                </button>
              </div>
            )}

            {intake && (
              <EditableFieldsCard
                spec={intake.spec}
                removedFieldIds={removedFieldIds}
                addedFields={addedFields}
                newFieldLabel={newFieldLabel}
                onNewFieldLabelChange={setNewFieldLabel}
                onAddCustomField={handleAddCustomField}
                onToggleField={(fieldId) => {
                  setRemovedFieldIds((prev) => {
                    const next = new Set(prev);
                    if (next.has(fieldId)) next.delete(fieldId);
                    else next.add(fieldId);
                    return next;
                  });
                }}
                onRemoveAdded={(tempId) =>
                  setAddedFields((prev) => prev.filter((f) => f.tempId !== tempId))
                }
                showSaveButton={questions.length === 0 && hasFieldEdits}
                saving={busy === "clarify"}
                onSaveEdits={() => void handleSaveFieldEditsOnly()}
              />
            )}

            {intake && questions.length === 0 && <SpecSummary intake={intake} revisions={revisions} />}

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
                  <button
                    className="cv2-btn"
                    onClick={addManualSupplier}
                    disabled={!manualName.trim() || !manualPhone.trim()}
                  >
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
                    供应商名单（{callTasks.length} 家 · v{intake?.spec.task_revision ?? 1}）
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
                        <tr
                          key={t.call_task_id}
                          className={session?.task.call_task_id === t.call_task_id ? "cv2-row-active" : ""}
                        >
                          <td>
                            {t.supplier.name}
                            {t.task_revision && t.task_revision > 1 && (
                              <span className="cv2-chip cv2-chip-ok" style={{ marginLeft: 4 }}>
                                v{t.task_revision}
                              </span>
                            )}
                          </td>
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
              <div className="cv2-card cv2-live" data-testid="live-session-card">
                <div className="cv2-card-head">
                  <span>🎯 活会话 · {session.task.supplier.name}</span>
                  <span className="cv2-head-right">
                    <span className="cv2-muted cv2-head-meta cv2-mono">
                      {mode === "live" ? "真大模型" : "0-Token 剧本"}
                      {session.hangupReason ? ` · 已挂断（${session.hangupReason}）` : ""}
                    </span>
                    {intake?.spec.task_id && (
                      <Link
                        href={`/consult-v2/voice?taskId=${encodeURIComponent(intake.spec.task_id)}&supplierId=${encodeURIComponent(session.task.supplier.supplier_id)}`}
                        className="cv2-btn cv2-btn-mini"
                        data-testid="session-voice-link"
                      >
                        🎤 语音室续聊
                      </Link>
                    )}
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
                <div className="cv2-card-head">已完成通话（{sessionResults.length} 通）</div>
                {sessionResults.map((r) => (
                  <div
                    className="cv2-followup"
                    key={r.call_task_id}
                    style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}
                  >
                    <div>
                      <strong>{r.supplier_name}</strong>
                      <span className="cv2-muted">
                        {" "}
                        · {r.business_match === "matched" ? "匹配" : "不匹配"} · {r.turn_count} 轮 ·{" "}
                        {r.offers.length} 条报价
                        {r.channel === "l3_sip_phone" ? " · ☎ 真机" : ""}
                      </span>
                      {r.call_outcome === "pending_callback" && (
                        <span className="cv2-muted" style={{ color: "#fbbf24" }}>
                          {" "}· ⏳ 待回电{r.callback_time ? `（${r.callback_time}）` : ""}
                        </span>
                      )}
                      {r.call_outcome === "pending_written_quote" && (
                        <span className="cv2-muted" style={{ color: "#fbbf24" }}> · 📄 待书面报价</span>
                      )}
                      {r.call_outcome === "contact_only" && (
                        <span className="cv2-muted" style={{ color: "#fbbf24" }}> · ☎ 仅留联系方式</span>
                      )}
                    </div>
                    <button
                      className="cv2-btn"
                      style={{ fontSize: 11, padding: "2px 8px", whiteSpace: "nowrap" }}
                      onClick={() => handleExportSingleTranscript(r)}
                    >
                      📝 导出该通逐字稿
                    </button>
                  </div>
                ))}
              </div>
            )}
            {rosterStale && (
              <div className="cv2-error" data-testid="roster-stale">
                ⚠ 需求文本已修改，但供应商名单仍是旧需求生成的（防串台保护已锁定拨号）。请点击左栏「生成供应商计划」重新生成后再试拨。
              </div>
            )}
            <RealPhonePanel
              callTasks={callTasks}
              stale={rosterStale}
              onCallFinished={(callResult, autoFeishu, goalState) => {
                const nextResults = [
                  ...sessionResults.filter((r) => r.call_task_id !== callResult.call_task_id),
                  callResult,
                ];
                setSessionResults(nextResults);
                if (intake?.spec) {
                  // M8 闭环：真机结单同步写入 M7 SQLite Checkpointer（刷新/切任务不丢），
                  // 并触发跨通话市场反馈评估（隐性条款/押金/账期等供下一轮复用）。
                  const dynamicGoals: LedgerGoalView[] = (goalState?.goals ?? [])
                    .filter((g) => g.is_dynamic)
                    .map((g) => ({
                      key: g.key,
                      offer_id: g.offer_id,
                      field_id: g.key.includes("#") ? g.key.split("#").slice(1).join("#") : g.key,
                      label: g.label,
                      status: (g.status as GoalStatusValue) ?? "pending",
                      value: g.value,
                      is_dynamic: true,
                    }));
                  void postJson("/api/inquiry-v2/tasks", {
                    spec: intake.spec,
                    session: {
                      session_id: `realphone:${callResult.call_task_id}`,
                      task_id: intake.spec.task_id,
                      supplier_id: callResult.supplier_id,
                      status: callResult.business_match === "matched" ? "completed" : "finished",
                      state: {
                        channel: "l3_sip_phone",
                        source: "route_b_real_phone",
                        turn_count: callResult.turn_count,
                      },
                      result: callResult,
                    },
                    change_summary: `路线B真机通话完成：${callResult.supplier_name}（${callResult.business_match}，${callResult.offers.length} 条报价）`,
                  })
                    .then(() => refreshTaskList())
                    .catch(() => {
                      // non-blocking checkpoint（PG consult_sessions 已有通话记录兜底）
                    });
                  void postJson<CompareOut>("/api/inquiry-v2/compare", {
                    spec: intake.spec,
                    results: nextResults,
                  })
                    .then((cmp) => {
                      setCompareOut(cmp);
                      if (autoFeishu) {
                        return postJson("/api/inquiry-v2/publish-feishu", {
                          spec: intake.spec,
                          results: nextResults,
                          ranked_rows: cmp.ranked_rows,
                        });
                      }
                      return null;
                    })
                    .catch((err) => setError(String(err)));
                  void runFeedbackAnalyze(intake.spec, nextResults, dynamicGoals);
                }
              }}
            />
          </section>

          {/* 右栏：实时 GoalState + ⚡ 动态追问 + 跨通话反馈建议卡 + 比价 + 飞书 */}
          <section className="cv2-col">
            <h2 className="cv2-col-title">GoalState 与比价</h2>

            {/* M7 跨通话市场反馈建议卡 */}
            {feedbackSuggestions.length > 0 && intake && (
              <div className="cv2-card cv2-feedback-card" data-testid="feedback-card">
                <div className="cv2-card-head">
                  <span>🔄 跨通话市场反馈建议卡（{feedbackSuggestions.length} 条）</span>
                  <span className="cv2-chip cv2-chip-ok">当前 v{intake.spec.task_revision}</span>
                </div>
                <div className="cv2-muted cv2-note">
                  Agent A 从已完成通话中发现市场新情报，勾选后可一键同步到后续未聊供应商：
                </div>
                <div className="cv2-fb-list">
                  {feedbackSuggestions.map((s) => {
                    const checked = selectedSuggestionIds.has(s.id);
                    return (
                      <label className={`cv2-fb-item ${checked ? "cv2-fb-item-on" : ""}`} key={s.id}>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={(e) => {
                            const next = new Set(selectedSuggestionIds);
                            if (e.target.checked) next.add(s.id);
                            else next.delete(s.id);
                            setSelectedSuggestionIds(next);
                          }}
                        />
                        <div className="cv2-fb-body">
                          <div className="cv2-fb-title">
                            <span className="cv2-badge cv2-b-dynamic">
                              {FEEDBACK_ACTION_LABEL[s.action_type] ?? s.action_type}
                            </span>
                            <strong>{s.title}</strong>
                          </div>
                          <div className="cv2-fb-reason">{s.reason}</div>
                        </div>
                      </label>
                    );
                  })}
                </div>
                <div className="cv2-q-row">
                  <button
                    className="cv2-btn cv2-btn-accent"
                    data-testid="feedback-apply-btn"
                    onClick={() => void handleApplyFeedback()}
                    disabled={busy !== null || selectedSuggestionIds.size === 0}
                  >
                    {busy === "feedback_apply"
                      ? "同步升级中…"
                      : `✓ 同步到后续供应商（升级至 v${intake.spec.task_revision + 1}）`}
                  </button>
                  <button
                    className="cv2-btn"
                    onClick={() => setFeedbackSuggestions([])}
                    disabled={busy !== null}
                  >
                    暂不采纳
                  </button>
                </div>
              </div>
            )}

            {session ? (
              <div className="cv2-card cv2-live-goal">
                <div className="cv2-card-head">
                  <span>六状态账本 · {session.task.supplier.name}</span>
                  <span className="cv2-head-right">
                    {dynamicGoalCount > 0 && (
                      <span className="cv2-badge cv2-b-dynamic" data-testid="dynamic-goal-counter">
                        ⚡ {dynamicGoalCount} 条新派生追问
                      </span>
                    )}
                    <span className="cv2-muted cv2-head-meta cv2-mono">
                      {session.goalState
                        ? `${session.goalState.progress.done}/${session.goalState.progress.total} 已解决`
                        : "—"}
                    </span>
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
                      {busy === "publish" ? "写入中…" : "⬆ 写入飞书（表格 + 文档）"}
                    </button>
                    <button className="cv2-btn" onClick={handleExportReport} disabled={!intake}>
                      📄 导出完整询价报告 (.md)
                    </button>
                    <button className="cv2-btn" onClick={handleExportTranscripts} disabled={!sessionResults.length}>
                      📝 导出通话逐字稿 (.md)
                    </button>
                    <button className="cv2-btn" onClick={() => void handleCopySummary()}>
                      {summaryCopied ? "✅ 已复制" : "⧉ 一键复制摘要"}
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
                      {(publishOut.wiki_url || publishOut.docx?.url) && (
                        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginTop: 4 }}>
                          {publishOut.wiki_url && (
                            <a href={publishOut.wiki_url} target="_blank" rel="noreferrer" style={{ color: "#7dd3fc" }}>
                              📊 多维表格（已写入行）↗
                            </a>
                          )}
                          {publishOut.docx?.url && (
                            <a href={publishOut.docx.url} target="_blank" rel="noreferrer" style={{ color: "#7dd3fc" }}>
                              📄 云文档纪要 ↗
                            </a>
                          )}
                          {publishOut.memo_path && !publishOut.docx?.ok && (
                            <span className="cv2-muted">本地 Markdown 纪要：{publishOut.memo_path}</span>
                          )}
                        </div>
                      )}
                      {publishOut.docx && !publishOut.docx.ok && publishOut.docx.message && (
                        <div className="cv2-muted cv2-note">📄 云文档：{publishOut.docx.message}</div>
                      )}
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

            {!session && !compareOut && !runOut && !feedbackSuggestions.length && (
              <div className="cv2-empty">
                活会话每轮实时更新六状态账本；结束核验后自动生成跨通话反馈建议卡、60/40 比价表与一键写飞书入口。
              </div>
            )}
          </section>
        </div>
      </div>

      {checks && <SelftestReport checks={checks} ms={selftestMs} />}
    </main>
  );
}

function EditableFieldsCard({
  spec,
  removedFieldIds,
  addedFields,
  newFieldLabel,
  onNewFieldLabelChange,
  onAddCustomField,
  onToggleField,
  onRemoveAdded,
  showSaveButton,
  saving,
  onSaveEdits,
}: {
  spec: IntakeResultView["spec"];
  removedFieldIds: Set<string>;
  addedFields: CustomFieldDraft[];
  newFieldLabel: string;
  onNewFieldLabelChange: (val: string) => void;
  onAddCustomField: () => void;
  onToggleField: (fieldId: string) => void;
  onRemoveAdded: (tempId: string) => void;
  showSaveButton: boolean;
  saving: boolean;
  onSaveEdits: () => void;
}) {
  const activeCount =
    spec.target_fields.filter((f) => !removedFieldIds.has(f.id)).length + addedFields.length;
  return (
    <div className="cv2-card" data-testid="editable-fields-panel">
      <div className="cv2-card-head">
        <span>② 目标采集字段（可勾选删改 / 手添）</span>
        <span className="cv2-muted cv2-head-meta">已选 {activeCount} 项</span>
      </div>
      <div className="cv2-chips">
        {spec.target_fields.map((f) => {
          const locked = isRootQualificationField(f);
          const removed = removedFieldIds.has(f.id);
          return (
            <button
              type="button"
              key={f.id}
              data-testid={`field-chip-${f.id}`}
              className={`cv2-chip cv2-chip-btn ${removed ? "cv2-chip-removed" : "cv2-chip-ok"}`}
              disabled={locked}
              title={locked ? "资格根字段（必保留）" : removed ? "点击恢复此字段" : "点击取消采集此字段"}
              onClick={() => onToggleField(f.id)}
            >
              {locked ? "🔒 " : removed ? "＋ " : "✓ "}
              {f.label}
              {!locked && !removed ? " ×" : ""}
            </button>
          );
        })}
        {addedFields.map((af) => (
          <button
            type="button"
            key={af.tempId}
            className="cv2-chip cv2-chip-btn cv2-chip-alt"
            onClick={() => onRemoveAdded(af.tempId)}
            title="点击移除新增自定义目标"
          >
            + {af.label} ×
          </button>
        ))}
      </div>
      <div className="cv2-q-row">
        <input
          className="cv2-input"
          data-testid="custom-field-input"
          placeholder="手添 1 条自定义目标（如：是否提供检测报告）"
          value={newFieldLabel}
          onChange={(e) => onNewFieldLabelChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && newFieldLabel.trim()) {
              e.preventDefault();
              onAddCustomField();
            }
          }}
        />
        <button
          type="button"
          className="cv2-btn cv2-btn-mini"
          data-testid="custom-field-add-btn"
          onClick={onAddCustomField}
          disabled={!newFieldLabel.trim()}
        >
          + 添加目标
        </button>
      </div>
      {showSaveButton && (
        <button
          type="button"
          className="cv2-btn cv2-btn-primary"
          data-testid="save-field-edits-btn"
          onClick={onSaveEdits}
          disabled={saving}
        >
          {saving ? "保存中…" : "保存目标字段调整"}
        </button>
      )}
    </div>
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
                <li
                  key={g.key}
                  data-dynamic={g.is_dynamic ? "true" : "false"}
                  className={`cv2-goal ${changed.has(g.key) ? "cv2-goal-flash" : ""} ${g.is_dynamic ? "cv2-goal-dynamic" : ""}`}
                >
                  <span className={meta.cls}>{meta.label}</span>
                  {g.is_dynamic && (
                    <span className="cv2-badge cv2-b-dynamic" data-testid="dynamic-goal-badge">
                      ⚡ 新派生追问
                    </span>
                  )}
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

function SpecSummary({
  intake,
  revisions,
}: {
  intake: IntakeResultView;
  revisions: TaskRevisionView[];
}) {
  const spec = intake.spec;
  return (
    <div className="cv2-card">
      <div className="cv2-card-head">
        <span>需求已确认 · 询价任务摘要</span>
        <span className="cv2-chip cv2-chip-ok">v{spec.task_revision}</span>
      </div>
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
              {k}={Array.isArray(v) ? v.join("/") : String(v)}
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
      {revisions.length > 0 && (
        <div className="cv2-kv">
          <span className="cv2-k">版本记录</span>
          <div className="cv2-rev-list">
            {revisions.map((rev) => (
              <div key={rev.id} className="cv2-muted cv2-note">
                v{rev.revision}：{rev.change_summary}
              </div>
            ))}
          </div>
        </div>
      )}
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
                <li key={g.key} className={`cv2-goal ${g.is_dynamic ? "cv2-goal-dynamic" : ""}`}>
                  <span className={meta.cls}>{meta.label}</span>
                  {g.is_dynamic && <span className="cv2-badge cv2-b-dynamic">⚡ 新派生追问</span>}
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

function CompareTable({
  rows,
  weights,
}: {
  rows: RankedRowView[];
  weights: { price_weight: number; delivery_weight: number };
}) {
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
.cv2-shell { min-height: 100svh; padding: 18px clamp(14px, 2.2vw, 28px) 60px; }
.cv2-topbar { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 12px; }
.cv2-eyebrow { color: var(--green); font-size: 11px; letter-spacing: 0.14em; text-transform: uppercase; font-weight: 700; }
.cv2-title { margin: 4px 0 2px; font-size: 24px; letter-spacing: -0.03em; display: flex; align-items: center; gap: 8px; }
.cv2-rev-pill { font-size: 12px; font-weight: 700; padding: 2px 9px; border-radius: 999px; color: var(--green); border: 1px solid rgba(97,215,164,0.5); background: rgba(97,215,164,0.12); font-family: ui-monospace, Menlo, monospace; }
.cv2-sub { color: var(--muted); font-size: 12.5px; }
.cv2-top-actions { display: flex; align-items: center; gap: 8px; flex-shrink: 0; flex-wrap: wrap; justify-content: flex-end; }
.cv2-mode { display: inline-flex; border: 1px solid var(--line); border-radius: 999px; overflow: hidden; }
.cv2-mode-btn { border: 0; background: transparent; color: var(--muted); font-size: 12px; padding: 6px 12px; cursor: pointer; }
.cv2-mode-btn.cv2-mode-on { background: rgba(97,215,164,0.16); color: var(--green); font-weight: 700; }
.cv2-pill { font-size: 12px; padding: 4px 10px; border-radius: 999px; border: 1px solid var(--line); }
.cv2-pill-good { color: var(--green); border-color: rgba(97, 215, 164, 0.4); }
.cv2-pill-bad { color: var(--danger); border-color: rgba(255, 123, 117, 0.4); }
.cv2-notice { margin: 0 0 10px; padding: 8px 14px; border: 1px solid rgba(125,196,255,0.4); border-radius: 10px; color: #b9deff; font-size: 12.5px; background: rgba(125,196,255,0.08); }
.cv2-notice-good { border-color: rgba(97,215,164,0.5); color: var(--green); background: rgba(97,215,164,0.1); }
.cv2-error { margin: 0 0 10px; padding: 10px 14px; border: 1px solid rgba(255,123,117,0.45); border-radius: 10px; color: var(--danger); font-size: 13px; background: rgba(255,123,117,0.08); }
.cv2-layout { display: grid; grid-template-columns: 224px minmax(0, 1fr); gap: 14px; align-items: start; }
@media (max-width: 1240px) { .cv2-layout { grid-template-columns: 1fr; } }
.cv2-sidebar { border: 1px solid var(--line); border-radius: 14px; padding: 12px; background: var(--panel); display: flex; flex-direction: column; gap: 10px; max-height: calc(100vh - 130px); overflow-y: auto; }
.cv2-side-head { display: flex; justify-content: space-between; align-items: center; font-size: 13px; font-weight: 700; }
.cv2-side-list { display: flex; flex-direction: column; gap: 7px; }
.cv2-task-item { text-align: left; border: 1px solid var(--line); border-radius: 10px; padding: 8px 10px; background: rgba(255,255,255,0.02); color: var(--ink); cursor: pointer; display: flex; flex-direction: column; gap: 5px; transition: border-color 0.15s; }
.cv2-task-item:hover { border-color: rgba(97,215,164,0.45); }
.cv2-task-active { border-color: var(--green); background: rgba(97,215,164,0.1); }
.cv2-task-title { font-size: 12.5px; font-weight: 600; line-height: 1.35; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.cv2-task-meta { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; color: var(--muted); font-size: 11px; }
.cv2-task-time { font-size: 10.5px; color: var(--muted); }
.cv2-grid { display: grid; grid-template-columns: minmax(290px, 1.05fr) minmax(320px, 1.2fr) minmax(320px, 1.15fr); gap: 12px; align-items: start; }
@media (max-width: 1080px) { .cv2-grid { grid-template-columns: 1fr; } }
.cv2-col { border: 1px solid var(--line); border-radius: 14px; padding: 14px; background: var(--panel); backdrop-filter: blur(14px); display: flex; flex-direction: column; gap: 11px; }
.cv2-col-title { margin: 0; font-size: 15px; letter-spacing: -0.01em; }
.cv2-label { color: var(--muted); font-size: 12px; }
.cv2-textarea { width: 100%; resize: vertical; background: rgba(255,255,255,0.04); color: var(--ink); border: 1px solid var(--line); border-radius: 10px; padding: 9px 11px; font-size: 13px; line-height: 1.55; }
.cv2-btn { border: 1px solid var(--line); border-radius: 10px; padding: 7px 13px; background: rgba(255,255,255,0.05); color: var(--ink); font-size: 12.5px; text-decoration: none; cursor: pointer; }
.cv2-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.cv2-btn-primary { background: rgba(97,215,164,0.16); border-color: rgba(97,215,164,0.5); color: var(--green); font-weight: 600; }
.cv2-btn-accent { background: var(--green); border-color: var(--green); color: #07100c; font-weight: 700; }
.cv2-btn-mini { padding: 3px 9px; font-size: 11.5px; border-radius: 8px; }
.cv2-btn-rec { background: rgba(255,123,117,0.18); border-color: rgba(255,123,117,0.6); color: var(--danger); font-weight: 700; }
.cv2-card { border: 1px solid var(--line); border-radius: 12px; padding: 11px; display: flex; flex-direction: column; gap: 9px; background: rgba(255,255,255,0.02); }
.cv2-card-head { font-size: 13px; font-weight: 700; display: flex; justify-content: space-between; gap: 8px; align-items: center; flex-wrap: wrap; }
.cv2-head-right { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.cv2-head-meta { font-weight: 400; font-size: 11.5px; }
.cv2-muted { color: var(--muted); }
.cv2-mono { font-variant-numeric: tabular-nums; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11.5px; }
.cv2-note { font-size: 12px; line-height: 1.5; }
.cv2-q { display: flex; flex-direction: column; gap: 7px; padding-bottom: 10px; border-bottom: 1px dashed var(--line); }
.cv2-q-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }
.cv2-q-text { font-size: 12.8px; font-weight: 600; line-height: 1.45; }
.cv2-opt-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
.cv2-opt-btn { display: flex; align-items: center; gap: 6px; text-align: left; padding: 7px 9px; border-radius: 9px; border: 1px solid var(--line); background: rgba(255,255,255,0.03); color: var(--ink); font-size: 12px; cursor: pointer; line-height: 1.35; }
.cv2-opt-btn:hover { border-color: rgba(97,215,164,0.45); }
.cv2-opt-on { border-color: var(--green); background: rgba(97,215,164,0.14); color: var(--green); font-weight: 600; }
.cv2-opt-mark { flex-shrink: 0; font-size: 12px; }
.cv2-q-row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.cv2-input { flex: 1; min-width: 0; background: rgba(255,255,255,0.04); color: var(--ink); border: 1px solid var(--line); border-radius: 8px; padding: 6px 10px; font-size: 12.5px; }
.cv2-kv { display: flex; gap: 10px; font-size: 12.5px; line-height: 1.55; align-items: baseline; }
.cv2-k { color: var(--muted); flex-shrink: 0; width: 62px; }
.cv2-rev-list { display: flex; flex-direction: column; gap: 3px; }
.cv2-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.cv2-chip { border: 1px solid var(--line); border-radius: 999px; padding: 2px 9px; font-size: 11.5px; color: var(--muted); }
.cv2-chip-btn { cursor: pointer; background: transparent; }
.cv2-chip-btn:disabled { opacity: 0.65; cursor: default; }
.cv2-chip-ok { color: var(--green); border-color: rgba(97,215,164,0.45); }
.cv2-chip-off { color: var(--danger); border-color: rgba(255,123,117,0.45); }
.cv2-chip-removed { color: var(--muted); border-style: dashed; text-decoration: line-through; opacity: 0.6; }
.cv2-chip-alt { color: #b7a9ff; border-color: rgba(183,169,255,0.45); }
.cv2-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.cv2-table th { text-align: left; color: var(--muted); font-weight: 500; font-size: 11px; padding: 5px 7px; border-bottom: 1px solid var(--line); white-space: nowrap; }
.cv2-table td { padding: 6px 7px; border-bottom: 1px dashed rgba(255,255,255,0.06); vertical-align: top; }
.cv2-row-active td { background: rgba(97,215,164,0.07); }
.cv2-notes { color: var(--muted); font-size: 11.5px; }
.cv2-auth { display: flex; gap: 8px; align-items: flex-start; font-size: 12.5px; color: var(--muted); line-height: 1.5; }
.cv2-auth input { margin-top: 2px; }
.cv2-empty { color: var(--muted); font-size: 12px; padding: 10px; border: 1px dashed var(--line); border-radius: 10px; text-align: center; }
.cv2-exec { display: grid; grid-template-columns: 10px 1fr auto 72px auto; gap: 8px; align-items: center; padding: 7px 0; border-bottom: 1px dashed rgba(255,255,255,0.06); }
.cv2-dot { width: 9px; height: 9px; border-radius: 50%; background: var(--muted); }
.cv2-dot-ok { background: var(--green); box-shadow: 0 0 0 4px rgba(97,215,164,0.12); }
.cv2-dot-bad { background: var(--danger); box-shadow: 0 0 0 4px rgba(255,123,117,0.12); }
.cv2-exec-name { font-size: 12.5px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cv2-exec-meta { color: var(--muted); white-space: nowrap; }
.cv2-exec-bar { display: block; height: 6px; border-radius: 4px; background: rgba(255,255,255,0.08); overflow: hidden; }
.cv2-exec-bar span { display: block; height: 100%; background: var(--green); transition: width 0.4s ease; }
.cv2-live { border-color: rgba(97,215,164,0.4); }
.cv2-chat { display: flex; flex-direction: column; gap: 8px; max-height: 320px; overflow-y: auto; padding: 4px 2px; }
.cv2-msg { display: flex; flex-direction: column; gap: 2px; max-width: 92%; }
.cv2-msg-agent { align-self: flex-start; }
.cv2-msg-supplier { align-self: flex-end; align-items: flex-end; }
.cv2-msg-meta { font-size: 10.5px; color: var(--muted); }
.cv2-msg-text { font-size: 12.5px; line-height: 1.5; padding: 7px 10px; border-radius: 12px; border: 1px solid var(--line); background: rgba(255,255,255,0.04); overflow-wrap: anywhere; white-space: pre-wrap; }
.cv2-msg-agent .cv2-msg-text { border-color: rgba(97,215,164,0.35); background: rgba(97,215,164,0.08); }
.cv2-msg-supplier .cv2-msg-text { border-color: rgba(125,196,255,0.35); background: rgba(125,196,255,0.07); }
.cv2-disc-list { display: flex; flex-direction: column; gap: 4px; }
.cv2-disc { display: flex; gap: 8px; align-items: center; font-size: 12px; }
.cv2-live-goal { border-color: rgba(97,215,164,0.4); }
.cv2-goal-flash { animation: cv2-flash 1.6s ease; border-radius: 6px; }
@keyframes cv2-flash { 0% { background: rgba(97,215,164,0.35); } 100% { background: transparent; } }
.cv2-goal-dynamic { border: 1px solid rgba(251,191,36,0.55); background: rgba(251,191,36,0.1); border-radius: 8px; padding: 4px 7px !important; }
.cv2-b-dynamic { color: #fcd34d; border-color: rgba(251,191,36,0.65); background: rgba(251,191,36,0.16); font-weight: 700; }
.cv2-feedback-card { border-color: rgba(251,191,36,0.55); background: rgba(251,191,36,0.05); }
.cv2-fb-list { display: flex; flex-direction: column; gap: 7px; }
.cv2-fb-item { display: flex; gap: 8px; align-items: flex-start; padding: 8px 10px; border-radius: 9px; border: 1px solid var(--line); background: rgba(255,255,255,0.02); cursor: pointer; }
.cv2-fb-item-on { border-color: rgba(251,191,36,0.55); background: rgba(251,191,36,0.08); }
.cv2-fb-body { display: flex; flex-direction: column; gap: 4px; font-size: 12px; }
.cv2-fb-title { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.cv2-fb-reason { color: var(--muted); line-height: 1.45; }
.cv2-offer { padding-top: 8px; }
.cv2-offer-name { font-size: 12px; color: var(--green); font-weight: 700; margin-bottom: 6px; }
.cv2-goals { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 5px; }
.cv2-goal { display: flex; gap: 7px; align-items: baseline; flex-wrap: wrap; font-size: 12.3px; padding: 1px 4px; }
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
