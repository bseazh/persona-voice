"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { PromptPreviewOut } from "@/lib/inquiry-v2/driver-client";
import {
  buyerFactEntriesForTemplate,
  describeWhitelistNumber,
  lineTypeBadge,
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
  label?: string;
  status?: string;
  value?: unknown;
  evidence_quote?: string | null;
}

interface PhoneStatusPayload {
  ok: boolean;
  session_id: string;
  status: string;
  voice_state: string | null;
  phone_state: string | null;
  reason?: string | null;
  messages: Array<{ id?: string; role: string; text: string; interrupted?: boolean }>;
  events?: Array<{ seq?: number; kind: string; payload?: Record<string, unknown> }>;
}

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

function goalStatusText(status: string): { label: string; cls: string } {
  switch (status) {
    case "answered":
      return { label: "已获取", cls: "bg-emerald-50 text-emerald-700 ring-emerald-200" };
    case "partial":
      return { label: "部分获取", cls: "bg-amber-50 text-amber-700 ring-amber-200" };
    case "declined":
      return { label: "未答复", cls: "bg-slate-100 text-slate-600 ring-slate-200" };
    default:
      return { label: "待问", cls: "bg-blue-50 text-blue-700 ring-blue-200" };
  }
}

export default function PhoneConsolePage() {
  const [step, setStep] = useState<StepId>("setup");
  const [profiles, setProfiles] = useState<ProfileOption[]>([]);
  const [profilesLoading, setProfilesLoading] = useState(true);
  const [profilesError, setProfilesError] = useState<string | null>(null);
  const [selectedProfileId, setSelectedProfileId] = useState<string>("");
  const [activeSpec, setActiveSpec] = useState<ProfileSpec | null>(null);

  // Editable Step 1 state (single source of truth sent to dial API)
  const [rawRequirement, setRawRequirement] = useState("");
  const [parsing, setParsing] = useState(false);
  const [parseMessage, setParseMessage] = useState<string | null>(null);
  const [openingTemplate, setOpeningTemplate] = useState("");
  const [buyerFacts, setBuyerFacts] = useState<Record<string, string>>({});
  const [selectedFieldIds, setSelectedFieldIds] = useState<Set<string>>(new Set());
  const [confirmed, setConfirmed] = useState(false);

  // Read-only prompt preview (rendered by backend build_chat_brain_prompt)
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewData, setPreviewData] = useState<PromptPreviewOut | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);

  // Step 2 dial & live call state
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
  const pollTimerRef = useRef<number | null>(null);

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
      setProfiles(data.profiles);
      applySpec(data.profiles[0].spec);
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
      if (Array.isArray(data.whitelist) && data.whitelist.length > 0) {
        setTargetNumber((prev) =>
          data.whitelist!.includes(prev) ? prev : data.whitelist!.includes(REHEARSAL_PHONE) ? REHEARSAL_PHONE : data.whitelist![0],
        );
      }
    } catch {
      setReadiness({ dial_enabled: false, gateway_online: false, reason: "无法连接线路检测接口" });
    } finally {
      setReadinessLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadProfiles();
    void checkReadiness();
    return () => {
      if (pollTimerRef.current) window.clearInterval(pollTimerRef.current);
    };
  }, [loadProfiles, checkReadiness]);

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
      // Keep polling softly on transient errors.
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

  // Extract latest live goal states from goal_manager_updated events if present.
  const liveGoalsMap = useMemo(() => {
    const map = new Map<string, LiveGoalItem>();
    const events = callStatus?.events || [];
    for (const ev of events) {
      if (ev.kind === "goal_manager_updated" && Array.isArray(ev.payload?.goals)) {
        for (const g of ev.payload.goals as LiveGoalItem[]) {
          if (g.field_id) map.set(g.field_id, g);
        }
      }
    }
    return map;
  }, [callStatus]);

  const answeredCount = useMemo(() => {
    let count = 0;
    for (const row of selectedGoalRows) {
      const live = liveGoalsMap.get(row.id);
      if (live?.status === "answered") count += 1;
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
        body: JSON.stringify({ request: text }),
      });
      const data = (await res.json().catch(() => ({}))) as {
        ok?: boolean;
        spec?: ProfileSpec;
        error?: string;
      };
      if (!res.ok || !data.ok || !data.spec) {
        setParseMessage(data.error || "需求解析失败，请稍后重试");
        return;
      }
      applySpec(data.spec);
      setParseMessage(`已识别为模板「${data.spec.profile_id}」，共展开 ${data.spec.target_fields.length} 个 Goal 目标字段。`);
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
    if (!draftCallTask || !confirmed || !consent) return;
    setDialing(true);
    setDialError(null);
    setCallStatus(null);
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

  const callEnded = callStatus?.status === "closed" || callStatus?.voice_state === "ended";
  const selectedEntry = describeWhitelistNumber(targetNumber);

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <div className="mx-auto max-w-6xl px-6 py-8 lg:px-8">
        {/* Header */}
        <header className="flex flex-col gap-4 border-b border-slate-200 pb-6 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="text-xs font-medium tracking-wider text-slate-500 uppercase">
              Persona Voice · 模板驱动外呼
            </p>
            <h1 className="mt-1 text-2xl font-semibold tracking-tight text-slate-900">
              外呼准备与拨号控制台
            </h1>
            <p className="mt-1 text-sm text-slate-500">
              先确认模板与 Goal 目标字段，再拨号并跟踪实时进度；前端预览与真机执行共用同一份数据。
            </p>
          </div>
          <nav className="flex flex-wrap items-center gap-2">
            <Link
              href="/consult-v2"
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 transition hover:bg-slate-100"
            >
              任务工作台
            </Link>
            <Link
              href="/consult-v2/calls"
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 transition hover:bg-slate-100"
            >
              通话记录与汇总
            </Link>
          </nav>
        </header>

        {/* Unauthenticated guard */}
        {needsLogin && (
          <div
            data-testid="phone-page-unauth"
            className="mt-8 rounded-2xl border border-slate-200 bg-white p-10 text-center shadow-sm"
          >
            <h2 className="text-lg font-semibold text-slate-900">请先登录工作台</h2>
            <p className="mt-2 text-sm text-slate-500">
              真机拨号与线路检测受管理员会话保护，登录后即可使用。
            </p>
            <Link
              href="/consult-v2/login?next=/consult-v2/phone"
              className="mt-5 inline-flex items-center rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-medium text-white transition hover:bg-slate-800"
            >
              前往登录
            </Link>
          </div>
        )}

        {!needsLogin && (
          <>
            {/* 3-step tabs */}
            <nav className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-3" aria-label="外呼流程步骤">
              {(
                [
                  ["setup", "1", "模板与字段解析", "选模板、核对开场白与 Goal 问题表"],
                  ["dial", "2", "拨号与实时通话", confirmed ? `已锁定 ${selectedFieldIds.size} 项，可拨号` : "请先在步骤 1 确认字段"],
                  ["review", "3", "录音与汇总交付", "回听录音、查看逐字稿与对比表"],
                ] as const
              ).map(([id, num, title, desc]) => {
                const isActive = step === id;
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setStep(id)}
                    className={`flex items-start gap-3 rounded-xl border p-4 text-left transition ${
                      isActive
                        ? "border-slate-900 bg-white shadow-sm ring-1 ring-slate-900"
                        : "border-slate-200 bg-white/70 hover:bg-white"
                    }`}
                  >
                    <span
                      className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                        isActive ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-600"
                      }`}
                    >
                      {num}
                    </span>
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-slate-900">{title}</div>
                      <div className="mt-0.5 text-xs text-slate-500">{desc}</div>
                    </div>
                  </button>
                );
              })}
            </nav>

            {/* STEP 1: Template & Goal Field Parsing */}
            {step === "setup" && (
              <div className="mt-6 space-y-5">
                {profilesLoading && (
                  <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-400">
                    正在加载后端模板…
                  </div>
                )}

                {profilesError && (
                  <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
                    {profilesError}
                  </div>
                )}

                {!profilesLoading && activeSpec && (
                  <>
                    {/* Template selector & paste parser */}
                    <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
                      <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
                        <div className="flex-1">
                          <label
                            htmlFor="profile-select"
                            className="block text-xs font-medium text-slate-500"
                          >
                            当前询价模板（单一数据源 · 默认加载 backend profile）
                          </label>
                          <select
                            id="profile-select"
                            value={selectedProfileId}
                            onChange={(e) => handleSelectProfile(e.target.value)}
                            className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-400 focus:outline-none md:max-w-md"
                          >
                            {profiles.map((p) => (
                              <option key={p.profile_id} value={p.profile_id}>
                                {p.label}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div className="text-xs text-slate-400">
                          模板 ID：<span className="font-mono text-slate-600">{activeSpec.profile_id}</span>
                        </div>
                      </div>

                      <div className="mt-5 border-t border-slate-100 pt-4">
                        <label
                          htmlFor="requirement-paste"
                          className="block text-xs font-medium text-slate-500"
                        >
                          或者粘贴一段新话术，由后端自动匹配模板并解析字段
                        </label>
                        <div className="mt-1.5 flex flex-col gap-2 sm:flex-row">
                          <input
                            id="requirement-paste"
                            type="text"
                            value={rawRequirement}
                            onChange={(e) => setRawRequirement(e.target.value)}
                            placeholder="例如：西门子 S7-1200 G2（6ES7214-1AH50-0XB0）国产 PLC 替代，问价格、现货、专票…"
                            className="flex-1 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-400 focus:outline-none"
                          />
                          <button
                            type="button"
                            disabled={parsing || !rawRequirement.trim()}
                            onClick={() => void handleParseRequirement()}
                            className="shrink-0 rounded-lg border border-slate-200 bg-slate-50 px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
                          >
                            {parsing ? "解析中…" : "解析话术"}
                          </button>
                        </div>
                        {parseMessage && (
                          <p className="mt-2 text-xs text-emerald-700">{parseMessage}</p>
                        )}
                      </div>
                    </section>

                    {/* Opening line & dynamic buyer facts */}
                    <section className="grid grid-cols-1 gap-5 lg:grid-cols-2">
                      <div className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
                        <div className="flex items-center justify-between">
                          <h2 className="text-sm font-semibold text-slate-900">开场白</h2>
                          <button
                            type="button"
                            onClick={() => {
                              setOpeningTemplate((activeSpec.prompt_config?.opening_template || "").trim());
                              setConfirmed(false);
                            }}
                            className="text-xs text-slate-500 hover:text-slate-900"
                          >
                            恢复模板默认
                          </button>
                        </div>
                        <textarea
                          rows={4}
                          value={openingTemplate}
                          onChange={(e) => {
                            setOpeningTemplate(e.target.value);
                            setConfirmed(false);
                          }}
                          placeholder="接通后 AI 第一句说的话"
                          className="mt-3 w-full rounded-xl border border-slate-200 bg-slate-50/50 p-3 text-sm leading-relaxed text-slate-900 focus:border-slate-400 focus:bg-white focus:outline-none"
                        />
                        <p className="mt-2 text-xs text-slate-400">
                          接通后将按此文本预缓存开场音频，拨号后立即生效。
                        </p>
                      </div>

                      <div
                        data-testid="phone-page-buyer-facts"
                        className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm"
                      >
                        <h2 className="text-sm font-semibold text-slate-900">买方事实卡（随模板动态生成）</h2>
                        <div className="mt-3 space-y-3">
                          {buyerFactRows.map((entry) => (
                            <div key={entry.key}>
                              <label className="block text-xs font-medium text-slate-500">
                                {entry.label}
                              </label>
                              <input
                                type="text"
                                value={buyerFacts[entry.key] ?? ""}
                                onChange={(e) => {
                                  setBuyerFacts((prev) => ({ ...prev, [entry.key]: e.target.value }));
                                  setConfirmed(false);
                                }}
                                className="mt-1 w-full rounded-lg border border-slate-200 bg-slate-50/50 px-3 py-1.5 text-sm text-slate-900 focus:border-slate-400 focus:bg-white focus:outline-none"
                              />
                            </div>
                          ))}
                        </div>
                      </div>
                    </section>

                    {/* Goal Manager field parsing table */}
                    <section className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-sm">
                      <div className="flex flex-col gap-2 border-b border-slate-100 px-6 py-4 sm:flex-row sm:items-center sm:justify-between">
                        <div>
                          <h2 className="text-sm font-semibold text-slate-900">
                            Goal Manager 目标字段解析（已勾选 {selectedFieldIds.size} / {activeSpec.target_fields.length}）
                          </h2>
                          <p className="mt-0.5 text-xs text-slate-500">
                            通话中 AI 将只围绕勾选的字段提问并提取原话证据；取消勾选的字段不会发往真机。
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() => void handleLoadPromptPreview()}
                          className="shrink-0 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
                        >
                          {previewOpen ? "收起完整 AI 指令" : "预览完整 AI 指令"}
                        </button>
                      </div>

                      <div className="overflow-x-auto">
                        <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
                          <thead className="bg-slate-50/80 text-xs font-medium text-slate-500">
                            <tr>
                              <th className="w-12 px-4 py-3 text-center">启用</th>
                              <th className="px-4 py-3">目标字段</th>
                              <th className="px-4 py-3">优先级</th>
                              <th className="px-4 py-3">AI 大概会怎么问</th>
                              <th className="px-4 py-3">完成判定标准</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {activeSpec.target_fields.map((field) => {
                              const checked = selectedFieldIds.has(field.id);
                              const isRequired = field.priority !== "preferred";
                              return (
                                <tr
                                  key={field.id}
                                  className={checked ? "bg-white" : "bg-slate-50/60 opacity-60"}
                                >
                                  <td className="px-4 py-3 text-center">
                                    <input
                                      type="checkbox"
                                      checked={checked}
                                      onChange={() => handleToggleField(field.id)}
                                      className="h-4 w-4 rounded border-slate-300 text-slate-900 focus:ring-slate-900"
                                    />
                                  </td>
                                  <td className="px-4 py-3">
                                    <div className="font-medium text-slate-900">{field.label}</div>
                                    <div className="font-mono text-[11px] text-slate-400">{field.id}</div>
                                  </td>
                                  <td className="px-4 py-3">
                                    <span
                                      className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${
                                        isRequired
                                          ? "bg-slate-900 text-white ring-slate-900"
                                          : "bg-slate-100 text-slate-600 ring-slate-200"
                                      }`}
                                    >
                                      {isRequired ? "必问" : "选问"}
                                    </span>
                                  </td>
                                  <td className="px-4 py-3 text-slate-700">
                                    {field.question_hint || `请确认「${field.label}」`}
                                  </td>
                                  <td className="px-4 py-3 text-xs leading-relaxed text-slate-500">
                                    {field.completion_hint || "记录对方明确答复与原话"}
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>

                      {previewOpen && (
                        <div className="border-t border-slate-200 bg-slate-50 px-6 py-4">
                          {previewLoading && (
                            <p className="text-xs text-slate-400">正在调用后端渲染完整指令…</p>
                          )}
                          {previewError && (
                            <p className="text-xs text-rose-600">{previewError}</p>
                          )}
                          {!previewLoading && !previewError && previewData && (
                            <>
                              <div className="mb-2 flex items-center justify-between text-xs text-slate-500">
                                <span>由后端 `build_chat_brain_prompt` 实时渲染（只读）</span>
                                <span className="tabular-nums">
                                  {previewData.static_chars} 字
                                </span>
                              </div>
                              <pre className="max-h-72 overflow-auto rounded-xl border border-slate-200 bg-white p-4 text-xs leading-relaxed whitespace-pre-wrap text-slate-700">
                                {previewData.static_prompt}
                              </pre>
                            </>
                          )}
                        </div>
                      )}
                    </section>

                    {/* Footer confirm bar */}
                    <div className="flex flex-col items-stretch justify-between gap-3 rounded-2xl border border-slate-200 bg-white px-6 py-4 shadow-sm sm:flex-row sm:items-center">
                      <div className="text-xs text-slate-500">
                        {taskSizeError ? (
                          <span className="text-rose-600">{taskSizeError}</span>
                        ) : (
                          <span>
                            任务体积 <span className="font-mono tabular-nums">{taskSizeBytes}</span> /{" "}
                            <span className="font-mono tabular-nums">{PROMPT_CALL_TASK_LIMIT_BYTES}</span> B ·
                            已选 <span className="font-medium text-slate-900">{selectedFieldIds.size}</span> 个目标字段
                          </span>
                        )}
                      </div>
                      <button
                        type="button"
                        disabled={!openingTemplate.trim() || selectedFieldIds.size === 0 || Boolean(taskSizeError)}
                        onClick={handleConfirmSetup}
                        className="rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-medium text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        确认字段并进入拨号 →
                      </button>
                    </div>
                  </>
                )}
              </div>
            )}

            {/* STEP 2: Dial & Live Call */}
            {step === "dial" && (
              <div className="mt-6 space-y-5">
                {!confirmed && (
                  <div className="flex flex-col items-start justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800 sm:flex-row sm:items-center">
                    <span>尚未在步骤 1 确认本次字段表，拨号按钮暂已锁定。</span>
                    <button
                      type="button"
                      onClick={() => setStep("setup")}
                      className="rounded-lg bg-amber-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-800"
                    >
                      返回步骤 1 确认
                    </button>
                  </div>
                )}

                {/* Dial control card */}
                <section
                  data-testid="dial-target-card"
                  className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4">
                    <div className="flex items-center gap-2 text-sm">
                      <span
                        className={`inline-block h-2.5 w-2.5 rounded-full ${
                          readiness?.dial_enabled && readiness?.gateway_online
                            ? "bg-emerald-500"
                            : "bg-rose-500"
                        }`}
                      />
                      <span className="font-medium text-slate-900">
                        {readiness?.dial_enabled && readiness?.gateway_online
                          ? "线路就绪，可拨号"
                          : readiness?.reason || "正在检测线路…"}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => void checkReadiness()}
                      className="rounded-lg border border-slate-200 px-3 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50"
                    >
                      {readinessLoading ? "刷新中…" : "刷新线路"}
                    </button>
                  </div>

                  <div className="mt-5 grid grid-cols-1 gap-4 md:grid-cols-2">
                    <div>
                      <label htmlFor="target-number" className="block text-xs font-medium text-slate-500">
                        选择白名单号码
                      </label>
                      <select
                        id="target-number"
                        value={targetNumber}
                        onChange={(e) => setTargetNumber(e.target.value)}
                        className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-400 focus:outline-none"
                      >
                        {whitelistOptions.map((item) => (
                          <option key={item.number} value={item.number}>
                            {item.name} · {item.number}（{lineTypeBadge(item.lineType)}）
                          </option>
                        ))}
                      </select>
                      {selectedEntry.note && (
                        <p className="mt-1.5 text-xs text-slate-500">{selectedEntry.note}</p>
                      )}
                    </div>

                    <div className="rounded-xl bg-slate-50 p-3.5 text-xs text-slate-600">
                      <div className="font-medium text-slate-900">本次将下发的任务快照</div>
                      <div className="mt-1">模板：{activeSpec?.profile_id || "—"}</div>
                      <div className="mt-0.5">
                        已锁定目标：{selectedFieldIds.size} 项（与步骤 1 预览一致）
                      </div>
                      <div className="mt-0.5 line-clamp-1">
                        开场白：{openingTemplate || "未填写"}
                      </div>
                    </div>
                  </div>

                  <div className="mt-5 flex flex-col gap-3 border-t border-slate-100 pt-4 sm:flex-row sm:items-center sm:justify-between">
                    <div className="space-y-2">
                      <label className="flex items-center gap-2 text-sm text-slate-700">
                        <input
                          type="checkbox"
                          checked={consent}
                          onChange={(e) => setConsent(e.target.checked)}
                          className="h-4 w-4 rounded border-slate-300 text-slate-900"
                        />
                        <span>确认通过 SIM 网关拨打 {targetNumber}</span>
                      </label>
                      <label
                        data-testid="quick-screen-toggle"
                        className="flex items-center gap-2 text-xs text-slate-500"
                      >
                        <input
                          type="checkbox"
                          checked={quickScreen}
                          onChange={(e) => setQuickScreen(e.target.checked)}
                          className="h-3.5 w-3.5 rounded border-slate-300 text-slate-900"
                        />
                        <span>30 秒初筛模式（快速确认后约加微信，45 秒兜底收尾）</span>
                      </label>
                    </div>

                    <div className="flex items-center gap-2">
                      {sessionId && !callEnded && (
                        <button
                          type="button"
                          onClick={() => void handleHangup()}
                          className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm font-medium text-rose-700 hover:bg-rose-100"
                        >
                          挂断当前通话
                        </button>
                      )}
                      <button
                        data-testid="phone-page-dial"
                        type="button"
                        disabled={
                          !confirmed ||
                          !consent ||
                          dialing ||
                          !readiness?.dial_enabled ||
                          !readiness?.gateway_online
                        }
                        onClick={() => void handleDial()}
                        className="rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-medium text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {dialing ? "正在拨号…" : "发起真机拨号"}
                      </button>
                    </div>
                  </div>

                  {dialError && (
                    <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-700">
                      {dialError}
                    </div>
                  )}

                  {sessionId && (
                    <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3.5 py-2 text-xs text-slate-600">
                      <span data-testid="phone-page-session-id" className="font-mono">
                        通话编号：{sessionId}
                      </span>
                      <span className="font-medium text-slate-900">
                        状态：{callStatus?.phone_state || callStatus?.status || "拨号中"}
                        {callEnded ? "（已结束）" : ""}
                      </span>
                      {callEnded && (
                        <button
                          type="button"
                          onClick={() => setStep("review")}
                          className="font-medium text-blue-600 hover:text-blue-700"
                        >
                          前往步骤 3 听录音与看总结 →
                        </button>
                      )}
                    </div>
                  )}
                </section>

                {/* Two-column live view: Transcript + Goal ledger */}
                <section className="grid grid-cols-1 gap-5 lg:grid-cols-2">
                  <div
                    data-testid="phone-page-transcript"
                    className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm"
                  >
                    <h2 className="text-sm font-semibold text-slate-900">实时通话逐字稿</h2>
                    {!callStatus || callStatus.messages.length === 0 ? (
                      <p className="mt-6 text-center text-sm text-slate-400">
                        拨号接通后，这里将每 2 秒同步一次双边对话。
                      </p>
                    ) : (
                      <div className="mt-4 max-h-96 space-y-3 overflow-y-auto pr-1">
                        {callStatus.messages.map((m, idx) => {
                          const isAgent = m.role !== "user";
                          return (
                            <div
                              key={m.id || idx}
                              className={`flex flex-col ${isAgent ? "items-end" : "items-start"}`}
                            >
                              <span className="mb-1 text-[11px] text-slate-400">
                                {isAgent ? "AI 采购" : "对方"}
                                {m.interrupted ? " · 被打断" : ""}
                              </span>
                              <div
                                className={`max-w-[85%] rounded-2xl px-3.5 py-2 text-sm leading-relaxed ${
                                  isAgent
                                    ? "bg-slate-900 text-white"
                                    : "border border-slate-200 bg-slate-50 text-slate-800"
                                }`}
                              >
                                {m.text}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  <div
                    data-testid="phone-page-goals"
                    className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm"
                  >
                    <div className="flex items-center justify-between">
                      <h2 className="text-sm font-semibold text-slate-900">Goal 目标实时进度</h2>
                      <span className="text-xs font-medium tabular-nums text-slate-500">
                        {answeredCount} / {selectedGoalRows.length} 已完成
                      </span>
                    </div>
                    <div className="mt-4 max-h-96 space-y-2.5 overflow-y-auto pr-1">
                      {selectedGoalRows.map((row) => {
                        const live = liveGoalsMap.get(row.id);
                        const st = goalStatusText(live?.status || "pending");
                        return (
                          <div
                            key={row.id}
                            className="rounded-xl border border-slate-200/70 bg-slate-50/50 p-3"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-sm font-medium text-slate-900">{row.label}</span>
                              <span
                                className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ${st.cls}`}
                              >
                                {st.label}
                              </span>
                            </div>
                            <p className="mt-1 text-xs text-slate-500">
                              {live?.value != null && String(live.value).trim()
                                ? `提取值：${String(live.value)}`
                                : `参考问法：${row.question}`}
                            </p>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </section>
              </div>
            )}

            {/* STEP 3: Review & Export */}
            {step === "review" && (
              <div className="mt-6 space-y-5">
                <section className="rounded-2xl border border-slate-200/80 bg-white p-6 shadow-sm">
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                    <div>
                      <h2 className="text-base font-semibold text-slate-900">本通录音与复盘</h2>
                      <p className="mt-1 text-xs text-slate-500">
                        {sessionId ? `通话编号：${sessionId}` : "当前会话尚未拨号；你可直接前往全部通话汇总页查看历史记录。"}
                      </p>
                    </div>
                    <Link
                      href="/consult-v2/calls"
                      className="inline-flex items-center justify-center rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white transition hover:bg-slate-800"
                    >
                      打开全部通话汇总表 →
                    </Link>
                  </div>

                  {sessionId && (
                    <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50 p-4">
                      <div className="flex items-center justify-between">
                        <span className="text-sm font-medium text-slate-900">通话录音</span>
                        <a
                          href={`/api/inquiry-v2/calls/${encodeURIComponent(sessionId)}/recording?download=1`}
                          className="text-xs font-medium text-blue-600 hover:text-blue-700"
                        >
                          下载 WAV
                        </a>
                      </div>
                      <audio
                        controls
                        preload="none"
                        src={`/api/inquiry-v2/calls/${encodeURIComponent(sessionId)}/recording`}
                        className="mt-3 w-full"
                      />
                    </div>
                  )}

                  {callStatus && callStatus.messages.length > 0 && (
                    <div className="mt-5">
                      <h3 className="text-sm font-medium text-slate-900">对话逐字稿</h3>
                      <div className="mt-3 space-y-2.5">
                        {callStatus.messages.map((m, idx) => (
                          <div
                            key={m.id || idx}
                            className="rounded-lg border border-slate-100 bg-slate-50/70 px-3.5 py-2 text-sm text-slate-700"
                          >
                            <span className="mr-2 text-xs font-medium text-slate-400">
                              {m.role === "user" ? "对方" : "AI"}
                            </span>
                            {m.text}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </section>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
