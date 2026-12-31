"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ConsoleShell } from "../console-shell";
import styles from "../console.module.css";
import type { PromptPreviewOut } from "@/lib/inquiry-v2/driver-client";
import {
  buildDialSnapshotInfo,
  buildDirectAgentDialPayload,
  buildRedialDraft,
  buyerFactEntriesForTemplate,
  classifyHangupReason,
  describeWhitelistNumber,
  lineTypeBadge,
  pickDefaultProfileId,
  resolveInitialPhoneStep,
  type HangupReasonView,
  type HangupTone,
} from "@/lib/inquiry-v2/phone-presets";
import {
  checkCallTaskSize,
  PROMPT_CALL_TASK_LIMIT_BYTES,
} from "@/lib/inquiry-v2/prompt-preview";
import { buildDynamicRehearsalRows, REHEARSAL_PHONE } from "@/lib/inquiry-v2/rehearsal";
import type { CallTaskView, FieldSpecView, PromptConfigView } from "@/lib/inquiry-v2/types";

type StepId = "setup" | "dial" | "review";

interface ProfileSpec {
  schema_version?: string;
  task_id: string;
  task_revision?: number;
  profile_id: string;
  objective: string;
  transaction_type?: string;
  buyer_identity?: string;
  subjects: Array<{
    id: string;
    label: string;
    requirements?: Record<string, unknown>;
    reference_models?: string[];
  }>;
  constraints?: Record<string, unknown>;
  target_fields: Array<
    FieldSpecView & {
      completion_hint?: string | null;
      question_hint?: string | null;
    }
  >;
  buyer_facts?: Record<string, unknown> | null;
  prompt_config?: PromptConfigView | null;
  execution_limits?: Record<string, unknown>;
}

interface ProfileOption {
  profile_id: string;
  label: string;
  spec: ProfileSpec;
}

interface PhoneReadinessState {
  dial_enabled?: boolean;
  gateway_online?: boolean;
  busy?: boolean;
  reason?: string;
  whitelist?: string[];
}

interface LiveGoalItem {
  goal_id?: string;
  field_id?: string;
  key?: string;
  offer_id?: string;
  label?: string;
  status?: string;
  value?: unknown;
  evidence?: string | null;
  evidence_quote?: string | null;
}

interface PhoneStatusPayload {
  ok: boolean;
  session_id: string;
  status: string;
  voice_state: string | null;
  phone_state: string | null;
  reason?: string | null;
  transcript?: Array<{ turn_id?: number; speaker: string; text: string; interrupted?: boolean }>;
  messages?: Array<{ id?: string; role: string; text: string; interrupted?: boolean }>;
  events?: Array<{ seq?: number; kind: string; payload?: Record<string, unknown> }>;
  goal_state?: {
    done?: number;
    total?: number;
    goals?: LiveGoalItem[];
    goals_compact?: LiveGoalItem[];
  } | null;
  call_result?: Record<string, unknown> | null;
}

// ---- W1 Day 4 Task 3：直选人设拨号 / 实时监控 / 紧急挂断 / 一键重拨 -----------
interface SavedAgentOption {
  agent_id: string;
  name: string;
  status?: string;
  direction?: string;
  opening_template?: string;
  advanced_voice?: { hotwords?: unknown } & Record<string, unknown>;
}

/** /api/consult/events 的事件行（kind 带 voice. 前缀；payload 超限时只剩溢出引用）。 */
interface ConsultEventRowView {
  seq?: number;
  kind: string;
  payload?: Record<string, unknown> | null;
}

interface TranscriptTurnView {
  key: string;
  role: "assistant" | "user";
  text: string;
  interrupted: boolean;
}

const AGENT_DIAL_ERROR_LABELS: Record<string, string> = {
  agent_id_required: "缺少人设编号，请重新选择人设",
  agent_not_found: "人设不存在或已删除，请刷新人设列表后重试",
  opening_template_required: "该人设开场白为空，请先在人设编辑器补全开场白再拨号",
  spec_too_large: "人设编译后的任务超过 20KB 上限，请精简人设配置",
  agent_compile_failed: "人设编译失败，请稍后重试或检查后端日志",
};

/** 实时监控卡最多展示的话轮数（最新在最后）。 */
const TRANSCRIPT_MONITOR_MAX_TURNS = 30;

const hangupToneBadgeClass = (tone: HangupTone): string => {
  if (tone === "ok") return styles.badgeGreen;
  if (tone === "danger") return styles.badgeRed;
  return styles.badgeAmber;
};

function buildCallTaskFromSpec(
  spec: ProfileSpec,
  selectedFieldIds: Set<string>,
  buyerFacts: Record<string, string>,
  openingTemplate: string,
  phoneNumber: string,
  quickScreen: boolean,
): CallTaskView {
  const entry = describeWhitelistNumber(phoneNumber);
  const filteredFields = spec.target_fields.filter((f) => selectedFieldIds.has(f.id));
  const cleanFacts: Record<string, string> = {};
  for (const [k, v] of Object.entries(buyerFacts)) {
    if (v.trim()) cleanFacts[k] = v.trim();
  }
  return {
    call_task_id: `${spec.task_id}__${phoneNumber.replace(/\D+/g, "") || "target"}`,
    parent_task_id: spec.task_id,
    profile_id: spec.profile_id,
    objective: spec.objective,
    buyer_identity: spec.buyer_identity || "深圳市觅拓机器人科技有限公司",
    supplier: {
      supplier_id: `wl_${phoneNumber.replace(/\D+/g, "") || "target"}`,
      name: entry.name,
      phone: phoneNumber,
      source_url: null,
      notes: entry.contact || null,
    },
    subjects: spec.subjects,
    constraints: spec.constraints || {},
    target_fields: filteredFields,
    buyer_facts: cleanFacts,
    prompt_config: {
      ...(spec.prompt_config || {}),
      decision_mode: "llm_driven",
      opening_template: openingTemplate.trim(),
    },
    call_mode: quickScreen ? "quick_screen" : "full",
    guardrails: {
      allow_order_commitment: false,
      allow_budget_disclosure: false,
    },
  } as unknown as CallTaskView;
}

function goalBadge(status: string): { label: string; className: string } {
  switch (status) {
    case "answered":
      return { label: "已获取", className: styles.badgeGreen };
    case "partial":
      return { label: "部分获取", className: styles.badgeAmber };
    case "declined":
      return { label: "未答复", className: styles.badge };
    default:
      return { label: "待问", className: styles.badgeBlue };
  }
}

function PhoneConsoleInner() {
  const [step, setStep] = useState<StepId>("setup");
  const [profiles, setProfiles] = useState<ProfileOption[]>([]);
  const [profilesLoading, setProfilesLoading] = useState(true);
  const [profilesError, setProfilesError] = useState<string | null>(null);
  const [selectedProfileId, setSelectedProfileId] = useState<string>("");
  const [activeSpec, setActiveSpec] = useState<ProfileSpec | null>(null);

  const [rawRequirement, setRawRequirement] = useState("");
  const [parsing, setParsing] = useState(false);
  const [parseMessage, setParseMessage] = useState<string | null>(null);
  const [openingTemplate, setOpeningTemplate] = useState("");
  const [buyerFacts, setBuyerFacts] = useState<Record<string, string>>({});
  const [selectedFieldIds, setSelectedFieldIds] = useState<Set<string>>(new Set());
  const [confirmed, setConfirmed] = useState(false);

  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewData, setPreviewData] = useState<PromptPreviewOut | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const [needsLogin, setNeedsLogin] = useState(false);
  const [readiness, setReadiness] = useState<PhoneReadinessState | null>(null);
  const [readinessLoading, setReadinessLoading] = useState(false);
  const [targetNumber, setTargetNumber] = useState(REHEARSAL_PHONE);
  const [consent, setConsent] = useState(false);
  const [quickScreen, setQuickScreen] = useState(false);
  const [dialing, setDialing] = useState(false);
  const [dialError, setDialError] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [callStatus, setCallStatus] = useState<PhoneStatusPayload | null>(null);
  const [showSampleAnswers, setShowSampleAnswers] = useState(true);
  const pollTimerRef = useRef<number | null>(null);

  // ---- W1 Day 4 Task 3：直选人设拨号 / 实时监控 / 紧急挂断 / 一键重拨 ----
  const searchParams = useSearchParams();
  const [savedAgents, setSavedAgents] = useState<SavedAgentOption[]>([]);
  const [agentsLoading, setAgentsLoading] = useState(false);
  const [agentsError, setAgentsError] = useState<string | null>(null);
  const [agentModeId, setAgentModeId] = useState("");
  const [supplierNameOverride, setSupplierNameOverride] = useState("");
  const [pendingUrlAgentId, setPendingUrlAgentId] = useState("");
  const [urlAgentMissing, setUrlAgentMissing] = useState(false);
  const [agentsLoadedOnce, setAgentsLoadedOnce] = useState(false);
  const [consultEvents, setConsultEvents] = useState<ConsultEventRowView[]>([]);
  const [emergencyStopping, setEmergencyStopping] = useState(false);
  const [redialNotice, setRedialNotice] = useState<string | null>(null);
  const agentsEpochRef = useRef(0);
  const transcriptTimerRef = useRef<number | null>(null);
  const transcriptEpochRef = useRef(0);
  const hasUrlNumberRef = useRef(false);
  // 拨号瞬间的上下文快照（一键重拨只允许从这里取，不携带旧会话标识）。
  const dialedContextRef = useRef<{ agent_id: string; number: string; supplier_name: string } | null>(
    null,
  );

  const applySpec = useCallback((spec: ProfileSpec) => {
    setActiveSpec(spec);
    setSelectedProfileId(spec.profile_id);
    setOpeningTemplate((spec.prompt_config?.opening_template || "").trim());
    const nextFacts: Record<string, string> = {};
    if (spec.buyer_facts && typeof spec.buyer_facts === "object") {
      for (const [k, v] of Object.entries(spec.buyer_facts)) {
        nextFacts[k] = typeof v === "string" ? v : v == null ? "" : String(v);
      }
    }
    setBuyerFacts(nextFacts);
    setSelectedFieldIds(new Set((spec.target_fields || []).map((f) => f.id)));
    setConfirmed(false);
    setPreviewData(null);
    setPreviewError(null);
  }, []);

  const loadProfiles = useCallback(async () => {
    setProfilesLoading(true);
    setProfilesError(null);
    try {
      const res = await fetch("/api/inquiry-v2/profiles", { cache: "no-store" });
      const data = (await res.json().catch(() => ({}))) as {
        ok?: boolean;
        profiles?: ProfileOption[];
        error?: string;
      };
      if (!res.ok || !data.ok || !Array.isArray(data.profiles) || data.profiles.length === 0) {
        setProfilesError(data.error || "加载模板失败，请稍后重试");
        return;
      }
      const profileOptions: ProfileOption[] = data.profiles;
      setProfiles(profileOptions);
      const preferredProfile =
        profileOptions.find(
          (p) => p.profile_id === pickDefaultProfileId(profileOptions),
        ) ?? profileOptions[0];
      applySpec(preferredProfile.spec);
    } catch {
      setProfilesError("网络请求失败，无法读取后端模板");
    } finally {
      setProfilesLoading(false);
    }
  }, [applySpec]);

  const checkReadiness = useCallback(async () => {
    setReadinessLoading(true);
    try {
      const res = await fetch("/api/inquiry-v2/phone/readiness", { cache: "no-store" });
      if (res.status === 401) {
        setNeedsLogin(true);
        setReadiness(null);
        return;
      }
      const data = (await res.json().catch(() => ({}))) as PhoneReadinessState;
      setNeedsLogin(false);
      setReadiness(data);
      if (Array.isArray(data.whitelist) && data.whitelist.length > 0 && !hasUrlNumberRef.current) {
        setTargetNumber((prev) =>
          data.whitelist!.includes(prev)
            ? prev
            : data.whitelist!.includes(REHEARSAL_PHONE)
              ? REHEARSAL_PHONE
              : data.whitelist![0],
        );
      }
    } catch {
      setReadiness({ dial_enabled: false, gateway_online: false, reason: "无法连接线路检测接口" });
    } finally {
      setReadinessLoading(false);
    }
  }, []);

  const loadAgents = useCallback(async () => {
    const epoch = ++agentsEpochRef.current;
    setAgentsLoading(true);
    setAgentsError(null);
    try {
      const res = await fetch("/api/inquiry-v2/agents", { cache: "no-store" });
      if (res.status === 401) {
        setNeedsLogin(true);
        return;
      }
      const data = (await res.json().catch(() => ({}))) as {
        ok?: boolean;
        agents?: SavedAgentOption[];
        error?: string;
      };
      if (agentsEpochRef.current !== epoch) return;
      if (!res.ok || !data.ok || !Array.isArray(data.agents)) {
        setAgentsError(data.error || "加载人设列表失败，请稍后重试");
        return;
      }
      setSavedAgents(data.agents);
    } catch {
      if (agentsEpochRef.current !== epoch) return;
      setAgentsError("网络请求失败，无法读取已保存人设");
    } finally {
      if (agentsEpochRef.current === epoch) {
        setAgentsLoading(false);
        setAgentsLoadedOnce(true);
      }
    }
  }, []);

  useEffect(() => {
    void loadProfiles();
    void checkReadiness();
    void loadAgents();
    return () => {
      if (pollTimerRef.current) window.clearInterval(pollTimerRef.current);
      if (transcriptTimerRef.current) window.clearInterval(transcriptTimerRef.current);
    };
  }, [loadProfiles, checkReadiness, loadAgents]);

  // ?agent_id= 与 ?number= 直选预选：URL 带了参数就自动预填并直达步骤 2（dial），知情确认需重新勾选。
  useEffect(() => {
    const wanted = (searchParams.get("agent_id") || "").trim();
    if (wanted) setPendingUrlAgentId(wanted);
    const wantedNumber = (searchParams.get("number") || "").trim();
    if (wantedNumber) {
      hasUrlNumberRef.current = true;
      setTargetNumber(wantedNumber);
      setConsent(false);
    }
    if (resolveInitialPhoneStep({ agentId: wanted, number: wantedNumber }) === "dial") {
      setStep("dial");
    }
  }, [searchParams]);

  useEffect(() => {
    if (!pendingUrlAgentId || !agentsLoadedOnce) return;
    if (savedAgents.some((a) => a.agent_id === pendingUrlAgentId)) {
      setAgentModeId(pendingUrlAgentId);
    } else {
      setUrlAgentMissing(true);
    }
    setPendingUrlAgentId("");
  }, [pendingUrlAgentId, savedAgents, agentsLoadedOnce]);

  const pollStatus = useCallback(async (id: string) => {
    try {
      const res = await fetch(`/api/inquiry-v2/phone/status?session_id=${encodeURIComponent(id)}`, {
        cache: "no-store",
      });
      if (res.status === 401) {
        setNeedsLogin(true);
        return;
      }
      const data = (await res.json().catch(() => ({}))) as PhoneStatusPayload;
      if (res.ok && data.ok) {
        setCallStatus(data);
        if (data.status === "closed" || data.voice_state === "ended") {
          if (pollTimerRef.current) {
            window.clearInterval(pollTimerRef.current);
            pollTimerRef.current = null;
          }
        }
      }
    } catch {
      // Soft retry on transient errors.
    }
  }, []);

  useEffect(() => {
    if (!sessionId) return;
    void pollStatus(sessionId);
    if (pollTimerRef.current) window.clearInterval(pollTimerRef.current);
    pollTimerRef.current = window.setInterval(() => void pollStatus(sessionId), 2000);
    return () => {
      if (pollTimerRef.current) {
        window.clearInterval(pollTimerRef.current);
        pollTimerRef.current = null;
      }
    };
  }, [sessionId, pollStatus]);

  const callEnded = callStatus?.status === "closed" || callStatus?.voice_state === "ended";

  // 实时逐字稿监控：拨号期间每 2 秒拉一次 /api/consult/events（voice.message 行），
  // 通话结束后停轮询（保留最后一帧）。异步回包一律带 epoch 守卫防串话。
  const pollTranscript = useCallback(async (id: string, epoch: number) => {
    try {
      const res = await fetch(`/api/consult/events?id=${encodeURIComponent(id)}`, {
        cache: "no-store",
      });
      if (res.status === 401) {
        setNeedsLogin(true);
        return;
      }
      if (!res.ok) return;
      const rows = (await res.json().catch(() => null)) as ConsultEventRowView[] | null;
      if (!Array.isArray(rows)) return;
      if (transcriptEpochRef.current !== epoch) return;
      setConsultEvents(rows);
    } catch {
      // 软失败：下一轮 2 秒轮询自动重试。
    }
  }, []);

  useEffect(() => {
    if (!sessionId || callEnded) {
      if (transcriptTimerRef.current) {
        window.clearInterval(transcriptTimerRef.current);
        transcriptTimerRef.current = null;
      }
      return;
    }
    const epoch = ++transcriptEpochRef.current;
    void pollTranscript(sessionId, epoch);
    if (transcriptTimerRef.current) window.clearInterval(transcriptTimerRef.current);
    transcriptTimerRef.current = window.setInterval(
      () => void pollTranscript(sessionId, epoch),
      2000,
    );
    return () => {
      if (transcriptTimerRef.current) {
        window.clearInterval(transcriptTimerRef.current);
        transcriptTimerRef.current = null;
      }
    };
  }, [sessionId, callEnded, pollTranscript]);

  const whitelistOptions = useMemo(() => {
    const raw =
      Array.isArray(readiness?.whitelist) && readiness.whitelist.length > 0
        ? readiness.whitelist
        : [REHEARSAL_PHONE];
    return raw.map((num) => describeWhitelistNumber(num));
  }, [readiness]);

  const draftCallTask = useMemo(() => {
    if (!activeSpec) return null;
    return buildCallTaskFromSpec(
      activeSpec,
      selectedFieldIds,
      buyerFacts,
      openingTemplate,
      targetNumber,
      quickScreen,
    );
  }, [activeSpec, selectedFieldIds, buyerFacts, openingTemplate, targetNumber, quickScreen]);

  const taskSizeBytes = useMemo(
    () => (draftCallTask ? JSON.stringify(draftCallTask).length : 0),
    [draftCallTask],
  );
  const taskSizeError = useMemo(
    () => (draftCallTask ? checkCallTaskSize(draftCallTask) : null),
    [draftCallTask],
  );

  const selectedGoalRows = useMemo(
    () =>
      activeSpec
        ? buildDynamicRehearsalRows(activeSpec.target_fields.filter((f) => selectedFieldIds.has(f.id)))
        : [],
    [activeSpec, selectedFieldIds],
  );

  const buyerFactRows = useMemo(() => buyerFactEntriesForTemplate(buyerFacts), [buyerFacts]);

  // ---- 直选人设派生数据 -------------------------------------------------------
  const agentModeActive = agentModeId.trim().length > 0;
  const selectedAgent = useMemo(
    () => savedAgents.find((a) => a.agent_id === agentModeId) || null,
    [savedAgents, agentModeId],
  );
  const agentHotwords = useMemo(() => {
    const raw = selectedAgent?.advanced_voice?.hotwords;
    if (!Array.isArray(raw)) return [];
    const words = raw
      .filter((w): w is string => typeof w === "string" && w.trim().length > 0)
      .map((w) => w.trim());
    return Array.from(new Set(words)).slice(0, 12);
  }, [selectedAgent]);
  const agentOpeningPreview = useMemo(() => {
    const template = (selectedAgent?.opening_template || "").trim();
    if (!template) return "";
    const effName = supplierNameOverride.trim() || describeWhitelistNumber(targetNumber).name;
    return template
      .replaceAll("{supplier_name}", effName)
      .replaceAll("{supplier_short}", effName.replace(/[（(][^）)]*[）)]/g, ""));
  }, [selectedAgent, supplierNameOverride, targetNumber]);
  const agentDialPayload = useMemo(
    () =>
      buildDirectAgentDialPayload({
        agentId: agentModeId,
        number: targetNumber,
        consent,
        supplierName: supplierNameOverride,
      }),
    [agentModeId, targetNumber, consent, supplierNameOverride],
  );

  // ---- 实时监控派生：voice.message 事件 → 紧凑话轮（最新在最后，上限 30 轮） ----
  const transcriptTurns = useMemo(() => {
    const turns: TranscriptTurnView[] = [];
    for (const row of consultEvents) {
      if (row.kind !== "voice.message") continue;
      const payload = (row.payload || {}) as {
        id?: unknown;
        role?: unknown;
        text?: unknown;
        interrupted?: unknown;
      };
      const text = typeof payload.text === "string" ? payload.text : "";
      const role =
        payload.role === "assistant" ? "assistant" : payload.role === "user" ? "user" : null;
      if (!role || !text.trim()) continue;
      turns.push({
        key: typeof payload.id === "string" ? payload.id : `seq-${row.seq ?? turns.length}`,
        role,
        text,
        interrupted: payload.interrupted === true,
      });
    }
    return turns.slice(-TRANSCRIPT_MONITOR_MAX_TURNS);
  }, [consultEvents]);

  // 挂断原因徽标：通话结束后归因（优先状态接口的 call_result/reason，缺了退事件流）。
  const hangupBadge: HangupReasonView | null = useMemo(() => {
    if (!callEnded) return null;
    return classifyHangupReason(callStatus ?? consultEvents);
  }, [callEnded, callStatus, consultEvents]);

  const statusMessages = useMemo(() => {
    if (Array.isArray(callStatus?.messages)) return callStatus.messages;
    if (Array.isArray(callStatus?.transcript)) {
      return callStatus.transcript.map((t, idx) => ({
        id: t.turn_id != null ? String(t.turn_id) : String(idx + 1),
        role: t.speaker === "supplier" ? "user" : "assistant",
        text: t.text,
        interrupted: Boolean(t.interrupted),
      }));
    }
    return [];
  }, [callStatus]);

  const liveGoalsMap = useMemo(() => {
    const map = new Map<string, LiveGoalItem>();
    const put = (k: string | undefined, item: LiveGoalItem) => {
      if (!k) return;
      const existing = map.get(k);
      if (!existing || existing.status !== "answered" || item.status === "answered") {
        map.set(k, item);
      }
    };
    const ingestGoals = (list: unknown) => {
      if (!Array.isArray(list)) return;
      for (const raw of list) {
        if (!raw || typeof raw !== "object") continue;
        const g = raw as LiveGoalItem;
        if (typeof g.field_id === "string" && g.field_id) {
          put(g.field_id, g);
        }
        if (typeof g.key === "string" && g.key) {
          put(g.key, g);
          if (typeof g.offer_id === "string" && g.offer_id && g.key.startsWith(`${g.offer_id}:`)) {
            const rest = g.key.slice(g.offer_id.length + 1);
            const fieldPart = rest.split(":")[0];
            if (fieldPart) put(fieldPart, g);
          } else if (g.key.includes(":")) {
            const parts = g.key.split(":");
            if (parts[1]) put(parts[1], g);
          }
        }
        if (typeof g.goal_id === "string" && g.goal_id) {
          put(g.goal_id, g);
        }
        if (typeof g.offer_id === "string" && g.offer_id) {
          put(g.offer_id, g);
        }
      }
    };
    const events = Array.isArray(callStatus?.events) ? callStatus.events : [];
    for (const ev of events) {
      if (ev.kind === "goal_manager_updated" || ev.kind === "voice.goal_manager_updated") {
        ingestGoals(ev.payload?.goals_compact);
        ingestGoals(ev.payload?.goals);
      }
    }
    ingestGoals(callStatus?.goal_state?.goals_compact);
    ingestGoals(callStatus?.goal_state?.goals);
    return map;
  }, [callStatus]);

  const answeredCount = useMemo(() => {
    let count = 0;
    for (const row of selectedGoalRows) {
      if (liveGoalsMap.get(row.id)?.status === "answered") count += 1;
    }
    return count;
  }, [selectedGoalRows, liveGoalsMap]);

  const handleSelectProfile = (profileId: string) => {
    const found = profiles.find((p) => p.profile_id === profileId);
    if (found) applySpec(found.spec);
  };

  const handleParseRequirement = async () => {
    const text = rawRequirement.trim();
    if (!text) return;
    setParsing(true);
    setParseMessage(null);
    try {
      const res = await fetch("/api/inquiry-v2/intake", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ request: text, mode: "live" }),
      });
      const data = (await res.json().catch(() => ({}))) as {
        ok?: boolean;
        spec?: ProfileSpec;
        result?: { spec?: ProfileSpec; matched_profile?: string | null };
        mode_effective?: string;
        degraded_reason?: string;
        error?: string;
      };
      const parsedSpec = data.result?.spec || data.spec;
      if (!res.ok || !data.ok || !parsedSpec) {
        setParseMessage(data.error || "需求解析失败，请稍后重试");
        return;
      }
      applySpec(parsedSpec);
      const modeHint =
        data.mode_effective === "live"
          ? "DeepSeek 实时解析"
          : `离线规则解析${data.degraded_reason ? `（${data.degraded_reason}）` : ""}`;
      setParseMessage(
        `已识别为模板「${parsedSpec.profile_id}」，共展开 ${parsedSpec.target_fields.length} 个 Goal 目标字段（${modeHint}）。`,
      );
    } catch {
      setParseMessage("网络请求失败，解析未完成");
    } finally {
      setParsing(false);
    }
  };

  const handleToggleField = (fieldId: string) => {
    setSelectedFieldIds((prev) => {
      const next = new Set(prev);
      if (next.has(fieldId)) next.delete(fieldId);
      else next.add(fieldId);
      return next;
    });
    setConfirmed(false);
  };

  const handleLoadPromptPreview = async () => {
    if (!draftCallTask) return;
    const nextOpen = !previewOpen;
    setPreviewOpen(nextOpen);
    if (!nextOpen) return;
    setPreviewLoading(true);
    setPreviewError(null);
    try {
      const res = await fetch("/api/inquiry-v2/prompt-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ task: draftCallTask }),
      });
      const data = (await res.json().catch(() => ({}))) as PromptPreviewOut & {
        ok?: boolean;
        error?: string;
      };
      if (!res.ok || !data.ok) {
        setPreviewError(data.error || "生成预览失败");
        return;
      }
      setPreviewData(data);
    } catch {
      setPreviewError("网络请求失败，无法加载完整指令预览");
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleConfirmSetup = () => {
    if (!openingTemplate.trim() || selectedFieldIds.size === 0 || taskSizeError) return;
    setConfirmed(true);
    setStep("dial");
    void checkReadiness();
  };

  const handleDial = async () => {
    if (dialing) return;
    // 直选人设模式：服务端按 agent_id 编译任务，请求体只有 number/consent/agent_id
    // （supplier_name 可选），新 request_id 由服务端生成。
    if (agentModeActive) {
      const payload = agentDialPayload;
      // 载荷为 null = 缺人设/号码；知情确认在此与按钮禁用态双重把守（与模板路径同款）。
      if (!payload || !consent) return;
      setDialing(true);
      setDialError(null);
      setCallStatus(null);
      setConsultEvents([]);
      setEmergencyStopping(false);
      setRedialNotice(null);
      dialedContextRef.current = {
        agent_id: payload.agent_id,
        number: payload.number,
        supplier_name: payload.supplier_name || "",
      };
      try {
        const res = await fetch("/api/inquiry-v2/phone/dial", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            ...payload,
            title: `直选人设 · ${selectedAgent?.name || payload.agent_id} · ${describeWhitelistNumber(payload.number).name}`,
          }),
        });
        if (res.status === 401) {
          setNeedsLogin(true);
          return;
        }
        const data = (await res.json().catch(() => ({}))) as {
          ok?: boolean;
          session_id?: string;
          error?: string;
        };
        if (!res.ok || !data.ok || !data.session_id) {
          setDialError(
            AGENT_DIAL_ERROR_LABELS[data.error || ""] || data.error || "发起拨号失败",
          );
          return;
        }
        setSessionId(data.session_id);
      } catch {
        setDialError("网络请求失败，拨号未确认");
      } finally {
        setDialing(false);
      }
      return;
    }
    if (!draftCallTask || !confirmed || !consent) return;
    setDialing(true);
    setDialError(null);
    setCallStatus(null);
    setConsultEvents([]);
    setEmergencyStopping(false);
    setRedialNotice(null);
    dialedContextRef.current = { agent_id: "", number: targetNumber, supplier_name: "" };
    try {
      const res = await fetch("/api/inquiry-v2/phone/dial", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          number: targetNumber,
          consent: true,
          title: `${describeWhitelistNumber(targetNumber).name} · ${activeSpec?.profile_id || "inquiry"}`,
          call_task: draftCallTask,
        }),
      });
      if (res.status === 401) {
        setNeedsLogin(true);
        return;
      }
      const data = (await res.json().catch(() => ({}))) as {
        ok?: boolean;
        session_id?: string;
        error?: string;
      };
      if (!res.ok || !data.ok || !data.session_id) {
        setDialError(data.error || "发起拨号失败");
        return;
      }
      setSessionId(data.session_id);
    } catch {
      setDialError("网络请求失败，拨号未确认");
    } finally {
      setDialing(false);
    }
  };

  const handleHangup = async () => {
    if (!sessionId) return;
    try {
      await fetch("/api/inquiry-v2/phone/hangup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId }),
      });
      void pollStatus(sessionId);
    } catch {
      setDialError("挂断请求失败，请检查线路状态");
    }
  };

  // 一键紧急挂断：点击立刻进入「已请求」视觉态，再发挂断请求（复用同一挂断接口）。
  // 失败路径（网络异常 / 接口非 2xx）复位按钮允许操作员重试；请求被网关接受时
  // 保持禁用直到通话结束（下一通拨号/重拨时统一复位）。
  const handleEmergencyHangup = async () => {
    if (!sessionId || emergencyStopping) return;
    setEmergencyStopping(true);
    try {
      const res = await fetch("/api/inquiry-v2/phone/hangup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId }),
      });
      if (!res.ok) {
        setEmergencyStopping(false);
        setDialError("紧急挂断请求失败，请检查线路状态");
        return;
      }
      void pollStatus(sessionId);
    } catch {
      setEmergencyStopping(false);
      setDialError("紧急挂断请求失败，请检查线路状态");
    }
  };

  // 一键手动重拨：恢复上一通的 agent_id + 号码（供应商名）草稿；知情确认必须重新
  // 勾选，旧会话/请求编号全部丢弃（新编号由下一次拨号请求的服务端重新生成）。
  const handleManualRedial = () => {
    const draft = buildRedialDraft(dialedContextRef.current);
    if (!draft) {
      setRedialNotice("没有可用的重拨号码（上一通未记录目标号码）。");
      return;
    }
    setTargetNumber(draft.number);
    setAgentModeId(draft.agentId);
    setSupplierNameOverride(draft.supplierName);
    setConsent(false);
    setSessionId(null);
    setCallStatus(null);
    setConsultEvents([]);
    setEmergencyStopping(false);
    setDialError(null);
    setRedialNotice(
      `已恢复重拨草稿（${draft.number}${draft.agentId ? ` · 人设 ${draft.agentId}` : ""}）。请重新勾选知情确认后再发起拨号；新通话将由服务端生成全新请求编号。`,
    );
  };

  const selectedEntry = describeWhitelistNumber(targetNumber);
  const dialSnapshot = buildDialSnapshotInfo({
    agentModeActive,
    selectedAgent: selectedAgent ?? (agentModeId ? { agent_id: agentModeId, name: agentModeId } : null),
    agentHotwords,
    legacyProfileId: activeSpec?.profile_id ?? null,
    legacyFieldCount: selectedFieldIds.size,
    legacyOpening: openingTemplate,
  });

  return (
    <ConsoleShell title="真机测试与线路">
      <div className={styles.page}>
      <div className={styles.container}>
        <header className={styles.header}>
          <div>
            <p className={styles.eyebrow}>Persona Voice · 模板驱动外呼</p>
            <h1 className={styles.title}>外呼准备与拨号控制台</h1>
            <p className={styles.subtitle}>
              先确认人设或模板字段，再拨号并跟踪实时进度；前端预览与真机执行共用同一份数据。
            </p>
          </div>
        </header>

        {needsLogin && (
          <div data-testid="phone-page-unauth" className={styles.authCard}>
            <h2 className={styles.cardTitle}>请先登录工作台</h2>
            <p className={styles.cardHint}>真机拨号与线路检测受管理员会话保护，登录后即可使用。</p>
            <div style={{ marginTop: 20 }}>
              <Link href="/consult-v2/login?next=/consult-v2/phone" className={styles.btnPrimary}>
                前往登录
              </Link>
            </div>
          </div>
        )}

        {!needsLogin && (
          <>
            <div role="tablist" aria-label="外呼流程步骤" className={styles.tablist}>
              {(
                [
                  ["setup", "1", "模板与字段解析", "选模板、核对开场白与 Goal 问题表"],
                  [
                    "dial",
                    "2",
                    "拨号与实时通话",
                    confirmed ? `已锁定 ${selectedFieldIds.size} 项，可拨号` : "请先在步骤 1 确认字段",
                  ],
                  ["review", "3", "录音与汇总交付", "回听录音、查看逐字稿与对比表"],
                ] as const
              ).map(([id, num, title, desc]) => (
                <button
                  key={id}
                  id={`tab-${id}`}
                  role="tab"
                  type="button"
                  aria-selected={step === id}
                  onClick={() => setStep(id)}
                  className={styles.tab}
                >
                  <span className={styles.tabNum}>{num}</span>
                  <span className={styles.tabMeta}>
                    <span className={styles.tabTitle}>{title}</span>
                    <span className={styles.tabDesc}>{desc}</span>
                  </span>
                </button>
              ))}
            </div>

            {/* STEP 1 */}
            <div role="tabpanel" aria-labelledby="tab-setup" hidden={step !== "setup"}>
              <div className={styles.stack}>
                {profilesLoading && (
                  <div className={styles.card}>
                    <p className={styles.emptyCell}>正在加载后端模板…</p>
                  </div>
                )}

                {profilesError && <div className={styles.bannerError}>{profilesError}</div>}

                {!profilesLoading && activeSpec && (
                  <>
                    <section className={styles.card}>
                      <div className={styles.rowBetween}>
                        <div className={styles.rowGrow}>
                          <label htmlFor="profile-select" className={styles.label}>
                            当前询价模板（单一数据源 · 来自后端 profiles）
                          </label>
                          <select
                            id="profile-select"
                            value={selectedProfileId}
                            onChange={(e) => handleSelectProfile(e.target.value)}
                            className={styles.select}
                            style={{ maxWidth: 420 }}
                          >
                            {profiles.map((p) => (
                              <option key={p.profile_id} value={p.profile_id}>
                                {p.label}
                              </option>
                            ))}
                          </select>
                        </div>
                        <span className={styles.badge}>
                          模板 ID：<span className={styles.mono}>{activeSpec.profile_id}</span>
                        </span>
                      </div>

                      <hr className={styles.divider} />

                      <label htmlFor="requirement-paste" className={styles.label}>
                        或粘贴一段新话术，由后端自动匹配模板并解析字段
                      </label>
                      <div className={styles.row}>
                        <input
                          id="requirement-paste"
                          type="text"
                          value={rawRequirement}
                          onChange={(e) => setRawRequirement(e.target.value)}
                          placeholder="例如：西门子 S7-1200 G2 国产 PLC 替代，问型号、价格、现货、专票…"
                          className={`${styles.input} ${styles.rowGrow}`}
                        />
                        <button
                          type="button"
                          disabled={parsing || !rawRequirement.trim()}
                          onClick={() => void handleParseRequirement()}
                          className={styles.btn}
                        >
                          {parsing ? "解析中…" : "解析话术"}
                        </button>
                      </div>
                      {parseMessage && <p className={styles.bannerSuccess}>{parseMessage}</p>}
                    </section>

                    <section className={styles.grid2}>
                      <div className={styles.card}>
                        <div className={styles.rowBetween}>
                          <h2 className={styles.cardTitle}>开场白</h2>
                          <button
                            type="button"
                            onClick={() => {
                              setOpeningTemplate((activeSpec.prompt_config?.opening_template || "").trim());
                              setConfirmed(false);
                            }}
                            className={styles.btnGhost}
                          >
                            恢复模板默认
                          </button>
                        </div>
                        <textarea
                          value={openingTemplate}
                          onChange={(e) => {
                            setOpeningTemplate(e.target.value);
                            setConfirmed(false);
                          }}
                          placeholder="接通后 AI 第一句说的话"
                          className={styles.textarea}
                          style={{ marginTop: 10 }}
                        />
                        <p className={styles.cardHint}>接通后将按此文本预缓存开场音频，拨号后立即生效。</p>
                      </div>

                      <div data-testid="phone-page-buyer-facts" className={styles.card}>
                        <h2 className={styles.cardTitle}>买方事实卡（随模板动态生成）</h2>
                        <div className={styles.fieldList}>
                          {buyerFactRows.map((entry) => (
                            <div key={entry.key}>
                              <label className={styles.label}>{entry.label}</label>
                              <input
                                type="text"
                                value={buyerFacts[entry.key] ?? ""}
                                onChange={(e) => {
                                  setBuyerFacts((prev) => ({ ...prev, [entry.key]: e.target.value }));
                                  setConfirmed(false);
                                }}
                                className={styles.input}
                              />
                            </div>
                          ))}
                        </div>
                      </div>
                    </section>

                    <section className={styles.card}>
                      <div className={styles.rowBetween}>
                        <div>
                          <h2 className={styles.cardTitle}>预期对话 3 拍预览</h2>
                          <p className={styles.cardHint}>
                            按当前所选号码（{selectedEntry.name}）实时替换 {"{supplier_short}"}，先确认身份再自报家门。
                          </p>
                        </div>
                        <span className={styles.badgeBlue}>已开启打断接回与静音看门狗</span>
                      </div>
                      <div className={styles.goalList} style={{ maxHeight: "none" }}>
                        <div className={styles.goalItem}>
                          <div className={styles.rowBetween}>
                            <span className={styles.cellMain}>第 1 拍 · 确认对方身份</span>
                            <span className={styles.badge}>接通即播</span>
                          </div>
                          <p className={styles.goalItemHint}>
                            {(openingTemplate || "喂您好，请问是{supplier_short}这边吗？")
                              .replaceAll("{supplier_name}", selectedEntry.name)
                              .replaceAll("{supplier_short}", selectedEntry.name.replace(/[（(][^）)]*[）)]/g, ""))}
                          </p>
                        </div>
                        <div className={styles.goalItem}>
                          <div className={styles.rowBetween}>
                            <span className={styles.cellMain}>第 2 拍 · 简短自报家门与来意</span>
                            <span className={styles.badge}>对方确认后</span>
                          </div>
                          <p className={styles.goalItemHint}>
                            我深圳觅拓这边，想问下西门子 S7-1200 G2 的国产 PLC 替代。
                          </p>
                        </div>
                        <div className={styles.goalItem}>
                          <div className={styles.rowBetween}>
                            <span className={styles.cellMain}>第 3 拍 · 逐项询问已勾选 Goal 目标</span>
                            <span className={styles.badge}>{selectedGoalRows.length} 项</span>
                          </div>
                          <p className={styles.goalItemHint}>
                            {selectedGoalRows.map((r) => r.label).join(" → ") || "请至少勾选 1 个目标字段"}
                          </p>
                        </div>
                      </div>
                    </section>

                    <section className={styles.cardFlush}>
                      <div className={styles.cardHeader}>
                        <div>
                          <h2 id="goal-fields-heading" className={styles.cardTitle}>
                            Goal Manager 目标字段解析（已勾选 {selectedFieldIds.size} / {activeSpec.target_fields.length}）
                          </h2>
                          <p className={styles.cardHint}>
                            通话中 AI 将只围绕勾选的字段提问并提取原话证据；取消勾选的字段不会发往真机。
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() => void handleLoadPromptPreview()}
                          className={styles.btn}
                        >
                          {previewOpen ? "收起完整 AI 指令" : "预览完整 AI 指令"}
                        </button>
                      </div>

                      <div
                        tabIndex={0}
                        role="region"
                        aria-labelledby="goal-fields-heading"
                        className={styles.tableWrapper}
                      >
                        <table className={styles.table}>
                          <thead>
                            <tr>
                              <th className={styles.textCenter} style={{ width: 64 }}>
                                启用
                              </th>
                              <th>目标字段</th>
                              <th style={{ width: 76 }}>优先级</th>
                              <th>AI 大概会怎么问</th>
                              <th>完成判定标准</th>
                            </tr>
                          </thead>
                          <tbody>
                            {activeSpec.target_fields.map((field) => {
                              const checked = selectedFieldIds.has(field.id);
                              const isRequired = field.priority !== "preferred";
                              return (
                                <tr key={field.id} className={checked ? undefined : styles.tableRowMuted}>
                                  <td className={styles.textCenter}>
                                    <input
                                      type="checkbox"
                                      checked={checked}
                                      aria-label={`启用 ${field.label}`}
                                      onChange={() => handleToggleField(field.id)}
                                      className={styles.checkbox}
                                    />
                                  </td>
                                  <td>
                                    <div className={styles.cellMain}>{field.label}</div>
                                    <div className={styles.cellSub}>{field.id}</div>
                                  </td>
                                  <td>
                                    <span className={isRequired ? styles.badgeRequired : styles.badgePreferred}>
                                      {isRequired ? "必问" : "选问"}
                                    </span>
                                  </td>
                                  <td>{field.question_hint || `请确认「${field.label}」`}</td>
                                  <td style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                                    {field.completion_hint || "记录对方明确答复与原话"}
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>

                      {previewOpen && (
                        <div className={styles.previewBox}>
                          {previewLoading && <p className={styles.cardHint}>正在调用后端渲染完整指令…</p>}
                          {previewError && <div className={styles.bannerError}>{previewError}</div>}
                          {!previewLoading && !previewError && previewData && (
                            <>
                              <div className={styles.rowBetween}>
                                <span className={styles.cardHint}>
                                  由后端 build_chat_brain_prompt 实时渲染（只读）
                                </span>
                                <span className={`${styles.badge} ${styles.tabular}`}>
                                  {previewData.static_chars} 字
                                </span>
                              </div>
                              <pre className={styles.previewPre}>{previewData.static_prompt}</pre>
                            </>
                          )}
                        </div>
                      )}
                    </section>

                    <div className={styles.footerBar}>
                      <span className={styles.cardHint}>
                        {taskSizeError ? (
                          <span style={{ color: "var(--red)" }}>{taskSizeError}</span>
                        ) : (
                          <>
                            任务体积{" "}
                            <span className={`${styles.mono} ${styles.tabular}`}>{taskSizeBytes}</span> /{" "}
                            <span className={`${styles.mono} ${styles.tabular}`}>
                              {PROMPT_CALL_TASK_LIMIT_BYTES}
                            </span>{" "}
                            B · 已选 <strong>{selectedFieldIds.size}</strong> 个目标字段
                          </>
                        )}
                      </span>
                      <button
                        type="button"
                        disabled={!openingTemplate.trim() || selectedFieldIds.size === 0 || Boolean(taskSizeError)}
                        onClick={handleConfirmSetup}
                        className={styles.btnPrimary}
                      >
                        确认字段并进入拨号 →
                      </button>
                    </div>
                  </>
                )}
              </div>
            </div>

            {/* STEP 2 */}
            <div role="tabpanel" aria-labelledby="tab-dial" hidden={step !== "dial"}>
              <div className={styles.stack}>
                {!confirmed && !agentModeActive && (
                  <div className={styles.bannerAmber}>
                    <span>尚未在步骤 1 确认本次字段表，拨号按钮暂已锁定。</span>
                    <button type="button" onClick={() => setStep("setup")} className={styles.btn}>
                      返回步骤 1 确认
                    </button>
                  </div>
                )}

                {redialNotice && (
                  <div className={styles.bannerAmber}>
                    <span>{redialNotice}</span>
                  </div>
                )}

                {/* W1 Day 4 Task 3：直选人设拨号（?agent_id= 预选 / 下拉选择 / 热词徽标） */}
                <section data-testid="agent-direct-dial-card" className={styles.card}>
                  <div className={styles.rowBetween}>
                    <div>
                      <h2 className={styles.cardTitle}>直选人设拨号（跳过模板任务）</h2>
                      <p className={styles.cardHint}>
                        选中已保存人设后直接拨号：服务端按人设自动编译任务并下发领域热词，无需步骤 1；
                        拨号请求体只含 number / consent / agent_id（供应商名可选覆写）。
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => void loadAgents()}
                      className={styles.btn}
                    >
                      {agentsLoading ? "刷新中…" : "刷新人设"}
                    </button>
                  </div>

                  {agentsError && <div className={styles.bannerError}>{agentsError}</div>}
                  {urlAgentMissing && (
                    <div className={styles.bannerAmber}>
                      <span>链接里的 agent_id 不在已保存列表中，请手动选择人设。</span>
                    </div>
                  )}

                  <hr className={styles.divider} />

                  <div className={styles.grid2}>
                    <div>
                      <label htmlFor="agent-select" className={styles.label}>
                        选择已保存人设
                      </label>
                      <select
                        id="agent-select"
                        value={agentModeId}
                        onChange={(e) => setAgentModeId(e.target.value)}
                        className={styles.select}
                      >
                        <option value="">不使用（走步骤 1 模板任务）</option>
                        {savedAgents.map((a) => (
                          <option key={a.agent_id} value={a.agent_id}>
                            {a.name}
                            {a.status ? `（${a.status === "published" ? "已发布" : "草稿"}）` : ""}
                          </option>
                        ))}
                        {agentModeId && !savedAgents.some((a) => a.agent_id === agentModeId) && (
                          <option value={agentModeId}>当前人设 {agentModeId}</option>
                        )}
                      </select>
                      {selectedAgent?.direction === "inbound" && (
                        <p className={styles.cardHint}>注意：该人设是呼入方向，外呼话术可能不适用。</p>
                      )}
                    </div>
                    <div>
                      <label htmlFor="supplier-name-override" className={styles.label}>
                        供应商名称覆写（可选）
                      </label>
                      <input
                        id="supplier-name-override"
                        type="text"
                        value={supplierNameOverride}
                        onChange={(e) => setSupplierNameOverride(e.target.value)}
                        placeholder={describeWhitelistNumber(targetNumber).name}
                        className={styles.input}
                      />
                    </div>
                  </div>

                  {agentModeActive && (
                    <div style={{ marginTop: 14 }}>
                      <div className={styles.rowBetween}>
                        <span className={styles.label}>开场白预览（只读，来自所选人设）</span>
                        <div className={styles.row}>
                          {agentHotwords.length > 0 ? (
                            <>
                              <span className={styles.cardHint}>STT 热词：</span>
                              {agentHotwords.map((word) => (
                                <span key={word} className={styles.badgeBlue}>
                                  {word}
                                </span>
                              ))}
                            </>
                          ) : (
                            <span className={styles.badge}>该人设未配置领域热词</span>
                          )}
                        </div>
                      </div>
                      <p className={styles.goalItemHint} style={{ marginTop: 6 }}>
                        {agentOpeningPreview || "（该人设开场白为空，拨号将被服务端拒绝；请先在编辑器补全）"}
                      </p>
                    </div>
                  )}
                </section>

                <section data-testid="dial-target-card" className={styles.card}>
                  <div className={styles.rowBetween}>
                    <div className={styles.row}>
                      <span
                        className={`${styles.statusDot} ${
                          readiness?.dial_enabled && readiness?.gateway_online
                            ? styles.dotOnline
                            : styles.dotOffline
                        }`}
                      />
                      <span className={styles.cardTitle}>
                        {readiness?.dial_enabled && readiness?.gateway_online
                          ? "线路就绪，可拨号"
                          : readiness?.reason || "正在检测线路…"}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => void checkReadiness()}
                      className={styles.btn}
                    >
                      {readinessLoading ? "刷新中…" : "刷新线路"}
                    </button>
                  </div>

                  <hr className={styles.divider} />

                  <div className={styles.grid2}>
                    <div>
                      <label htmlFor="target-number" className={styles.label}>
                        选择白名单号码
                      </label>
                      <select
                        id="target-number"
                        value={targetNumber}
                        onChange={(e) => setTargetNumber(e.target.value)}
                        className={styles.select}
                      >
                        {whitelistOptions.map((item) => (
                          <option key={item.number} value={item.number}>
                            {item.name} · {item.number}（{lineTypeBadge(item.lineType)}）
                          </option>
                        ))}
                      </select>
                      {selectedEntry.note && <p className={styles.cardHint}>{selectedEntry.note}</p>}
                    </div>

                    <div className={styles.infoBox}>
                      <div className={styles.infoBoxTitle}>{dialSnapshot.title}</div>
                      <div>{dialSnapshot.sourceLine}</div>
                      <div>{dialSnapshot.secondaryLine}</div>
                      <div className={styles.lineClamp1}>开场白：{dialSnapshot.openingLine}</div>
                    </div>
                  </div>

                  <hr className={styles.divider} />

                  <div className={styles.rowBetween}>
                    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                      <label className={styles.checkLabel}>
                        <input
                          type="checkbox"
                          checked={consent}
                          onChange={(e) => setConsent(e.target.checked)}
                          className={styles.checkbox}
                        />
                        <span>确认通过 SIM 网关拨打 {targetNumber}</span>
                      </label>
                      <label data-testid="quick-screen-toggle" className={styles.checkLabelSmall}>
                        <input
                          type="checkbox"
                          checked={quickScreen}
                          onChange={(e) => setQuickScreen(e.target.checked)}
                          className={styles.checkbox}
                        />
                        <span>30 秒初筛模式（快速确认后约加微信，45 秒兜底收尾）</span>
                      </label>
                    </div>

                    <div className={styles.row}>
                      {sessionId && !callEnded && (
                        <button
                          type="button"
                          onClick={() => void handleHangup()}
                          className={styles.btnDanger}
                        >
                          挂断当前通话
                        </button>
                      )}
                      <button
                        data-testid="phone-page-dial"
                        type="button"
                        disabled={
                          dialing ||
                          !readiness?.dial_enabled ||
                          !readiness?.gateway_online ||
                          (agentModeActive
                            ? !agentDialPayload || !consent
                            : !confirmed || !consent)
                        }
                        onClick={() => void handleDial()}
                        className={styles.btnPrimary}
                      >
                        {dialing
                          ? "正在拨号…"
                          : agentModeActive
                            ? "直拨选中人设"
                            : "发起真机拨号"}
                      </button>
                    </div>
                  </div>

                  {dialError && <div className={styles.bannerError}>{dialError}</div>}

                  {sessionId && (
                    <div className={styles.sessionStrip}>
                      <span data-testid="phone-page-session-id" className={styles.mono}>
                        通话编号：{sessionId}
                      </span>
                      <strong>
                        状态：{callStatus?.phone_state || callStatus?.status || "拨号中"}
                        {callEnded ? "（已结束）" : ""}
                      </strong>
                      {callEnded && (
                        <button
                          type="button"
                          onClick={() => setStep("review")}
                          className={styles.btnGhost}
                          style={{ color: "var(--blue)" }}
                        >
                          前往步骤 3 听录音与看总结 →
                        </button>
                      )}
                    </div>
                  )}

                  {callEnded && hangupBadge && (
                    <div
                      data-testid="aftercall-bar"
                      className={styles.row}
                      style={{ marginTop: 12, justifyContent: "space-between" }}
                    >
                      <span
                        className={`${hangupToneBadgeClass(hangupBadge.tone)} ${styles.tabular}`}
                      >
                        挂断原因：{hangupBadge.label}
                      </span>
                      <button
                        data-testid="manual-redial"
                        type="button"
                        onClick={handleManualRedial}
                        className={styles.btnDanger}
                      >
                        一键手动重拨
                      </button>
                    </div>
                  )}
                </section>

                {/* W1 Day 4 Task 3：实时逐字稿监控 + 一键紧急挂断（通话进行中显示） */}
                {sessionId && !callEnded && (
                  <section data-testid="live-monitor-card" className={styles.card}>
                    <div className={styles.rowBetween}>
                      <div>
                        <h2 className={styles.cardTitle}>实时逐字稿监控（事件流）</h2>
                        <p className={styles.cardHint}>
                          每 2 秒从通话事件流同步 voice.message 行，最新对白在最下方（最多保留{" "}
                          {TRANSCRIPT_MONITOR_MAX_TURNS} 轮）。
                        </p>
                      </div>
                      <button
                        data-testid="emergency-hangup"
                        type="button"
                        onClick={() => void handleEmergencyHangup()}
                        disabled={emergencyStopping}
                        className={styles.btnDanger}
                      >
                        {emergencyStopping ? "挂断请求已发送…" : "一键紧急挂断"}
                      </button>
                    </div>
                    {emergencyStopping && (
                      <div className={styles.bannerError}>
                        紧急挂断已请求，正在等待线路切断……
                      </div>
                    )}
                    <div className={styles.bubbles} style={{ maxHeight: 260, overflowY: "auto" }}>
                      {transcriptTurns.length === 0 ? (
                        <p className={styles.emptyCell}>接通后这里按事件流实时滚动双边对白。</p>
                      ) : (
                        transcriptTurns.map((t) => (
                          <div
                            key={t.key}
                            className={t.role === "assistant" ? styles.bubbleGroupAgent : styles.bubbleGroupUser}
                          >
                            <span className={styles.bubbleMeta}>
                              {t.role === "assistant" ? "AI 采购" : "对方"}
                              {t.interrupted ? " · 被打断" : ""}
                            </span>
                            <div className={t.role === "assistant" ? styles.bubbleAgent : styles.bubbleUser}>
                              {t.text}
                            </div>
                          </div>
                        ))
                      )}
                    </div>
                  </section>
                )}

                <section className={styles.grid2}>
                  <div data-testid="phone-page-transcript" className={styles.card}>
                    <h2 className={styles.cardTitle}>实时通话逐字稿</h2>
                    {statusMessages.length === 0 ? (
                      <p className={styles.emptyCell}>拨号接通后，这里将每 2 秒同步一次双边对话。</p>
                    ) : (
                      <div className={styles.bubbles}>
                        {statusMessages.map((m, idx) => {
                          const isAgent = m.role !== "user";
                          return (
                            <div
                              key={m.id || idx}
                              className={isAgent ? styles.bubbleGroupAgent : styles.bubbleGroupUser}
                            >
                              <span className={styles.bubbleMeta}>
                                {isAgent ? "AI 采购" : "对方"}
                                {m.interrupted ? " · 被打断" : ""}
                              </span>
                              <div className={isAgent ? styles.bubbleAgent : styles.bubbleUser}>
                                {m.text}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  <div data-testid="phone-page-goals" className={styles.card}>
                    <div className={styles.rowBetween}>
                      <h2 className={styles.cardTitle}>Goal 目标实时进度</h2>
                      <div className={styles.row}>
                        <button
                          type="button"
                          onClick={() => setShowSampleAnswers((v) => !v)}
                          className={styles.btnGhost}
                        >
                          {showSampleAnswers ? "隐藏测试答词" : "显示测试答词"}
                        </button>
                        <span className={`${styles.badge} ${styles.tabular}`}>
                          {answeredCount} / {selectedGoalRows.length} 已完成
                        </span>
                      </div>
                    </div>
                    <div className={styles.goalList}>
                      {selectedGoalRows.map((row) => {
                        const live = liveGoalsMap.get(row.id);
                        const st = goalBadge(live?.status || "pending");
                        const hasValue = live?.value != null && String(live.value).trim();
                        return (
                          <div key={row.id} className={styles.goalItem}>
                            <div className={styles.rowBetween}>
                              <span className={styles.cellMain}>{row.label}</span>
                              <span className={st.className}>{st.label}</span>
                            </div>
                            <p className={styles.goalItemHint}>
                              {hasValue
                                ? `提取值：${String(live?.value)}`
                                : `参考问法：${row.question}`}
                            </p>
                            {showSampleAnswers && !hasValue && (
                              <p
                                className={styles.goalItemHint}
                                style={{ color: "var(--blue)", marginTop: 4 }}
                              >
                                测试答词：{row.sampleAnswer}
                              </p>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </section>
              </div>
            </div>

            {/* STEP 3 */}
            <div role="tabpanel" aria-labelledby="tab-review" hidden={step !== "review"}>
              <div className={styles.stack}>
                <section className={styles.card}>
                  <div className={styles.rowBetween}>
                    <div>
                      <h2 className={styles.cardTitle}>本通录音与复盘</h2>
                      <p className={styles.cardHint}>
                        {sessionId
                          ? `通话编号：${sessionId}`
                          : "当前会话尚未拨号；你可直接前往全部通话汇总页查看历史记录。"}
                      </p>
                    </div>
                    <Link href="/consult-v2/calls" className={styles.btnPrimary}>
                      打开全部通话汇总表 →
                    </Link>
                  </div>

                  {sessionId && (
                    <div className={styles.audioCard} style={{ marginTop: 18 }}>
                      <div className={styles.rowBetween}>
                        <span className={styles.cellMain}>通话录音</span>
                        <a
                          href={`/api/inquiry-v2/calls/${encodeURIComponent(sessionId)}/recording?download=1`}
                          className={styles.btnGhost}
                          style={{ color: "var(--blue)" }}
                        >
                          下载 WAV
                        </a>
                      </div>
                      <audio
                        controls
                        preload="none"
                        src={`/api/inquiry-v2/calls/${encodeURIComponent(sessionId)}/recording`}
                        className={styles.audio}
                      />
                    </div>
                  )}

                  {statusMessages.length > 0 && (
                    <div style={{ marginTop: 20 }}>
                      <h3 className={styles.cardTitle}>对话逐字稿</h3>
                      <div className={styles.bubbles}>
                        {statusMessages.map((m, idx) => {
                          const isAgent = m.role !== "user";
                          return (
                            <div
                              key={m.id || idx}
                              className={isAgent ? styles.bubbleGroupAgent : styles.bubbleGroupUser}
                            >
                              <span className={styles.bubbleMeta}>{isAgent ? "AI 采购" : "对方"}</span>
                              <div className={isAgent ? styles.bubbleAgent : styles.bubbleUser}>
                                {m.text}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </section>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
    </ConsoleShell>
  );
}

/** useSearchParams 需要 Suspense 边界（Next 15 静态预渲染要求），页面主体包在内层。 */
export default function PhoneConsolePage() {
  return (
    <Suspense fallback={null}>
      <PhoneConsoleInner />
    </Suspense>
  );
}
