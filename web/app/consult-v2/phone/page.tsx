"use client";

/**
 * M9-C · 真机测试与演练专页（/consult-v2/phone）
 *
 * 一屏三栏、全部常驻展开、零折叠：
 *  - 左：拨号控制 + 买方底牌卡（可编辑，随 call_task.buyer_facts 提交）
 *  - 中：问答演练卡（标准双档答词 / 三套难缠销售剧本，点击即切）+ 实时逐字稿
 *  - 右：Goal 目标实时面板 + call_outcome 状态 + 留痕与交付四按钮
 *
 * 默认干净启动：绝不读取 SQLite 历史任务，加载后自动 intake+plan 当前预设场景；
 * 4 个按钮在挂断拿到 call_result 后可用，并先把结果自动保存到 SQLite 历史任务。
 * 复用 /api/inquiry-v2/phone/*、rehearsal.ts、report-export.ts，不重复造轮子。
 */
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  buildRehearsalScript,
  buildRehearsalScripts,
  goalStatusBadge,
  REHEARSAL_PHONE,
} from "@/lib/inquiry-v2/rehearsal";
import {
  buildInquiryReportMarkdown,
  buildSummaryText,
  buildTranscriptMarkdown,
  downloadTextFile,
} from "@/lib/inquiry-v2/report-export";
import { SCENARIO_PRESETS, WORKSTATION_DUAL_SCENARIO } from "@/lib/inquiry-v2/scenarios";
import {
  checkCallTaskSize,
  defaultPromptConfigForTask,
  loadStoredPromptConfig,
  PROMPT_CFG_STORAGE_KEY,
  renderPromptPreview,
  serializePromptConfig,
} from "@/lib/inquiry-v2/prompt-preview";
import type {
  BuyerFactsView,
  CallResultView,
  CallTaskView,
  CompareOut,
  IntakeResultView,
  PromptConfigView,
} from "@/lib/inquiry-v2/types";

const BUYER_FACTS_FIELDS: { key: keyof BuyerFactsView; label: string; placeholder: string }[] = [
  { key: "quantity", label: "数量", placeholder: "低配 2 台 + 高配 1 台" },
  { key: "rental_plan", label: "租期计划", placeholder: "先租半年，效果好续租一年" },
  { key: "need_by", label: "到位时间", placeholder: "2 周内到位" },
  { key: "usage", label: "用途", placeholder: "机器人仿真与 AI 模型训练" },
  { key: "spec_floor", label: "配置下限", placeholder: "低配 64G/2T；高配 128G/4T，可接受准新机" },
  { key: "delivery_invoice", label: "交付开票", placeholder: "深圳南山，13% 专票" },
];

const DEFAULT_BUYER_FACTS: BuyerFactsView = {
  quantity: "低配 2 台 + 高配 1 台",
  rental_plan: "计划先租半年，效果好续租一年",
  need_by: "2 周内到位",
  usage: "机器人仿真与 AI 模型训练",
  spec_floor:
    "低配 i7/i9 或至强 + 64G 内存 + 2TB 固态；高配至强/线程撕裂者 + 128G 内存 + 4TB 固态；可接受准新机",
  delivery_invoice: "送货深圳南山，需要 13% 增值税专票",
  notes: "",
};

interface PhoneReadinessState {
  dial_enabled?: boolean;
  gateway_online?: boolean;
  busy?: boolean;
  reason?: string;
  whitelist?: string[];
}

interface PhoneStatusPayload {
  ok: boolean;
  session_id: string;
  status: string;
  voice_state: string | null;
  phone_state: string | null;
  phone_number: string;
  reason: string | null;
  transcript: Array<{ turn_id: number; speaker: "agent" | "supplier"; text: string }>;
  goal_state: {
    done?: number;
    total?: number;
    goals?: Array<{
      key: string;
      offer_id: string;
      label: string;
      status: string;
      value: unknown;
      is_dynamic?: boolean;
      evidence?: string | null;
    }>;
  } | null;
  call_result: CallResultView | null;
}

const OUTCOME_LABEL: Record<string, { text: string; color: string }> = {
  completed: { text: "✅ 已完成", color: "#4ade80" },
  pending_callback: { text: "⏳ 待回电", color: "#fbbf24" },
  pending_written_quote: { text: "📄 待书面报价", color: "#fbbf24" },
  not_matched: { text: "⛔ 不匹配", color: "#f87171" },
  contact_only: { text: "☎ 仅拿到联系方式", color: "#fbbf24" },
};

async function postJson<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = (await res.json()) as T & { ok?: boolean; error?: string; detail?: string };
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || data.detail || `HTTP ${res.status}`);
  }
  return data;
}

export default function PhoneTestPage() {
  // ------------------------------------------------------------------
  // 场景与任务（默认干净启动：绝不自动恢复 SQLite 历史任务）
  // ------------------------------------------------------------------
  const [requestText, setRequestText] = useState(WORKSTATION_DUAL_SCENARIO);
  const [presetIdx, setPresetIdx] = useState(0);
  const [intake, setIntake] = useState<IntakeResultView | null>(null);
  const [callTasks, setCallTasks] = useState<CallTaskView[] | null>(null);
  const [taskIdx, setTaskIdx] = useState(0);
  const [prepBusy, setPrepBusy] = useState(false);
  const [prepError, setPrepError] = useState<string | null>(null);

  // ------------------------------------------------------------------
  // 拨号状态
  // ------------------------------------------------------------------
  const [number, setNumber] = useState(REHEARSAL_PHONE);
  const [consent, setConsent] = useState(false);
  const [readiness, setReadiness] = useState<PhoneReadinessState | null>(null);
  const [unauth, setUnauth] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [copiedSession, setCopiedSession] = useState(false);
  const [liveStatus, setLiveStatus] = useState<PhoneStatusPayload | null>(null);
  const [buyerFacts, setBuyerFacts] = useState<BuyerFactsView>({ ...DEFAULT_BUYER_FACTS });
  // M10：话术与问题配置台（所见即所得，拨号时随 call_task.prompt_config 提交）。
  const [promptCfg, setPromptCfg] = useState<PromptConfigView | null>(null);
  const [promptCfgNotice, setPromptCfgNotice] = useState<string | null>(null);
  const [showPromptPreview, setShowPromptPreview] = useState(false);
  // M9-G：⚡ 30 秒初筛 + 导流微信模式（call_task.call_mode="quick_screen"）。
  const [quickScreen, setQuickScreen] = useState(false);

  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const finishedRef = useRef<string | null>(null);
  const pollFailRef = useRef(0);
  const transcriptRef = useRef<HTMLDivElement | null>(null);

  // 结单与交付
  const [callResult, setCallResult] = useState<CallResultView | null>(null);
  const [compareOut, setCompareOut] = useState<CompareOut | null>(null);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [publishOut, setPublishOut] = useState<{
    ok: boolean;
    mode: string;
    message?: string;
    wiki_url?: string | null;
    docx?: { ok: boolean; url?: string | null; message?: string };
    memo_path?: string | null;
  } | null>(null);
  const [summaryCopied, setSummaryCopied] = useState(false);
  const [qaTab, setQaTab] = useState(0);

  const chosenTask: CallTaskView | null = callTasks?.[taskIdx] ?? callTasks?.[0] ?? null;
  // buyer-talk 4.12（D14）：没有开场模板不许拨号——按钮禁用并给提示，接口侧同样拒绝。
  const openingMissing = !(chosenTask && promptCfg?.opening_template?.trim());
  const rehearsal = useMemo(
    () => (chosenTask ? buildRehearsalScript(chosenTask) : null),
    [chosenTask],
  );
  const scripts = useMemo(() => buildRehearsalScripts(), []);
  const qaTabs = useMemo(
    () => [
      {
        id: "standard",
        label: "标准双档答词",
        render: () =>
          rehearsal ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {rehearsal.qas.map((qa, i) => (
                <div key={i} style={{ fontSize: 13 }}>
                  <b style={{ color: "#60a5fa" }}>Q{i + 1}（{qa.field}）</b> AI 可能问：{qa.question}
                  <div style={{ color: "#86efac", marginTop: 2 }}>🗣 参考答词：{qa.answer}</div>
                </div>
              ))}
              <div
                style={{
                  border: "1px dashed #f59e0b",
                  borderRadius: 8,
                  padding: 8,
                  fontSize: 12.5,
                  color: "#fbbf24",
                }}
              >
                🎯 隐性条款测试钩子（照念这句应触发 ⚡ 动态追问）：{rehearsal.hook}
              </div>
            </div>
          ) : (
            <div className="cv2-muted">先生成供应商计划…</div>
          ),
      },
      ...scripts.map((sc) => ({
        id: sc.id,
        label: `🎭 ${sc.label}`,
        render: () => (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }} data-testid="scenario-scripts">
            <div style={{ fontSize: 12.5, color: "#93c5fd" }}>预期 AI 表现：{sc.expected}</div>
            {sc.lines.map((ln, i) => (
              <div key={i} style={{ fontSize: 13, borderLeft: "2px solid #2b4d6f", paddingLeft: 8 }}>
                <b style={{ color: ln.speaker === "frontdesk" ? "#fbbf24" : "#60a5fa" }}>
                  {ln.speaker === "frontdesk" ? "前台" : "销售"}：
                </b>
                {ln.text}
                <div style={{ color: "#86efac", fontSize: 12 }}>✓ 预期：{ln.expect}</div>
              </div>
            ))}
          </div>
        ),
      })),
    ],
    [rehearsal, scripts],
  );

  // ------------------------------------------------------------------
  // 准备任务：intake + plan（自动；顶部可切预设或改一句话后重新生成）
  // ------------------------------------------------------------------
  const prepareTask = useCallback(async (text: string) => {
    setPrepBusy(true);
    setPrepError(null);
    setCallTasks(null);
    try {
      const intakeOut = await postJson<{ result: IntakeResultView }>("/api/inquiry-v2/intake", {
        request: text,
        mode: "offline",
      });
      setIntake(intakeOut.result);
      const planOut = await postJson<{ call_tasks: CallTaskView[] }>("/api/inquiry-v2/plan", {
        result: intakeOut.result,
      });
      setCallTasks(planOut.call_tasks);
      setTaskIdx(0);
    } catch (err) {
      setPrepError(String(err));
    } finally {
      setPrepBusy(false);
    }
  }, []);

  // 页面加载：自动准备默认场景（干净启动，不读历史任务）
  useEffect(() => {
    void prepareTask(WORKSTATION_DUAL_SCENARIO);
  }, [prepareTask]);

  // 切换任务 → 底牌卡回填任务默认值
  useEffect(() => {
    if (chosenTask?.buyer_facts) {
      setBuyerFacts({ ...chosenTask.buyer_facts });
    }
  }, [chosenTask]);

  // M10：话术配置 = 任务自带 → localStorage 覆盖（带基线指纹）→ 任务默认生成。
  // M9-G：浏览器里保存的话术只在「任务默认话术没变」时生效；profile 话术更新或
  // 旧格式存储一律视为过期，回退任务默认并提示一次，避免旧话术悄悄盖住新话术。
  useEffect(() => {
    if (!chosenTask) return;
    let raw: string | null = null;
    try {
      raw = window.localStorage.getItem(PROMPT_CFG_STORAGE_KEY);
    } catch {
      raw = null;
    }
    const resolved = loadStoredPromptConfig(chosenTask, raw);
    if (resolved.stale) {
      try {
        window.localStorage.removeItem(PROMPT_CFG_STORAGE_KEY);
      } catch {
        // ignore
      }
      setPromptCfgNotice("本地保存的旧话术已失效（任务默认话术已更新），已加载任务默认话术。");
    } else {
      setPromptCfgNotice(null);
    }
    setPromptCfg(resolved.cfg);
  }, [chosenTask]);

  const updatePromptCfg = useCallback(
    (updater: (prev: PromptConfigView) => PromptConfigView) => {
      setPromptCfg((prev) => {
        const base = prev;
        if (!base || !chosenTask) return prev;
        const next = updater(base);
        try {
          window.localStorage.setItem(PROMPT_CFG_STORAGE_KEY, serializePromptConfig(chosenTask, next));
        } catch {
          // storage unavailable
        }
        return next;
      });
    },
    [chosenTask],
  );

  const resetPromptCfg = useCallback(() => {
    if (!chosenTask) return;
    setPromptCfg(chosenTask.prompt_config ?? defaultPromptConfigForTask(chosenTask));
    setPromptCfgNotice(null);
    try {
      window.localStorage.removeItem(PROMPT_CFG_STORAGE_KEY);
    } catch {
      // ignore
    }
  }, [chosenTask]);

  // ------------------------------------------------------------------
  // 线路状态
  // ------------------------------------------------------------------
  const checkReadiness = useCallback(async () => {
    setBusy("check");
    setError(null);
    try {
      const res = await fetch("/api/inquiry-v2/phone/readiness", { cache: "no-store" });
      if (res.status === 401) {
        setUnauth(true);
        setReadiness(null);
        return;
      }
      setUnauth(false);
      const data = (await res.json()) as PhoneReadinessState & { ok?: boolean };
      setReadiness(data);
      if (data.whitelist?.length && !data.whitelist.includes(number)) {
        setNumber(data.whitelist[0]);
      }
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [number]);

  useEffect(() => {
    void checkReadiness();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ------------------------------------------------------------------
  // 轮询通话状态（2s），挂断拿 call_result → 自动比价 + 自动存 SQLite
  // ------------------------------------------------------------------
  const stopPolling = useCallback(() => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  const pollStatus = useCallback(
    async (sid: string) => {
      let res: Response;
      try {
        res = await fetch(`/api/inquiry-v2/phone/status?session_id=${encodeURIComponent(sid)}`, {
          cache: "no-store",
        });
      } catch {
        pollFailRef.current += 1;
        if (pollFailRef.current >= 3) {
          stopPolling();
          setError("连续 3 次状态轮询失败，已暂停；请点「重新自检」或重新拨打。");
        }
        return;
      }
      if (res.status === 401) {
        stopPolling();
        setUnauth(true);
        return;
      }
      if (!res.ok) {
        pollFailRef.current += 1;
        return;
      }
      pollFailRef.current = 0;
      const data = (await res.json()) as PhoneStatusPayload;
      if (!data.ok) return;
      setLiveStatus(data);
      const isEnded =
        data.status === "closed" || data.voice_state === "ended" || data.phone_state === "ended";
      if (isEnded && data.call_result && finishedRef.current !== sid) {
        finishedRef.current = sid;
        stopPolling();
        setCallResult(data.call_result);
        // 自动保存到 SQLite 历史任务 + 现场比价，为四个交付按钮备料
        try {
          if (intake?.spec) {
            await postJson("/api/inquiry-v2/tasks", {
              spec: intake.spec,
              session: {
                session_id: `realphone:${data.call_result.call_task_id}`,
                task_id: intake.spec.task_id,
                supplier_id: data.call_result.supplier_id,
                status: "completed",
                state: { channel: "l3_sip_phone", source: "phone_test_page" },
                result: data.call_result,
              },
              change_summary: `真机专页通话：${data.call_result.supplier_name}（${data.call_result.call_outcome ?? "completed"}）`,
            });
            setSavedNotice("✅ 本次真机结果已自动保存到 SQLite 历史任务（刷新不丢）。");
          }
          const cmp = await postJson<CompareOut>("/api/inquiry-v2/compare", {
            spec: intake?.spec,
            results: [data.call_result],
          });
          setCompareOut(cmp);
        } catch {
          setSavedNotice("⚠ 自动保存/比价失败（可手动重试按钮）。");
        }
      } else if (isEnded && !data.call_result && data.phone_state === "failed") {
        stopPolling();
        setError("通话异常结束（phone_state=failed），请「重新自检」后重试。");
      }
    },
    [intake?.spec, stopPolling],
  );

  useEffect(() => {
    return () => stopPolling();
  }, [stopPolling]);

  // 逐字稿自动滚到底部
  useEffect(() => {
    if (transcriptRef.current) {
      transcriptRef.current.scrollTop = transcriptRef.current.scrollHeight;
    }
  }, [liveStatus?.transcript.length]);

  const restartPolling = useCallback(
    (sid: string) => {
      setError(null);
      pollFailRef.current = 0;
      stopPolling();
      void pollStatus(sid);
      pollRef.current = setInterval(() => void pollStatus(sid), 2000);
    },
    [pollStatus, stopPolling],
  );

  const handleDial = useCallback(async () => {
    if (!chosenTask) {
      setError("请先等场景任务准备完成（或切换预设重新生成）。");
      return;
    }
    const callTask = {
      ...chosenTask,
      buyer_facts: buyerFacts,
      prompt_config: promptCfg,
      call_mode: quickScreen ? ("quick_screen" as const) : ("full" as const),
    };
    const sizeErr = checkCallTaskSize(callTask);
    if (sizeErr) {
      setError(sizeErr);
      return;
    }
    setBusy("dial");
    setError(null);
    setLiveStatus(null);
    setCallResult(null);
    setCompareOut(null);
    setPublishOut(null);
    setSavedNotice(null);
    finishedRef.current = null;
    pollFailRef.current = 0;
    try {
      const res = await fetch("/api/inquiry-v2/phone/dial", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          number: number.trim(),
          consent,
          call_task: callTask,
          title: `真机专页试拨 · ${chosenTask.supplier.name}${quickScreen ? "（30秒初筛）" : ""}`,
        }),
      });
      if (res.status === 401) {
        setUnauth(true);
        return;
      }
      const data = (await res.json()) as { ok?: boolean; session_id?: string; error?: string };
      if (!res.ok || !data.ok || !data.session_id) {
        throw new Error(data.error || `HTTP ${res.status}`);
      }
      setActiveSessionId(data.session_id);
      restartPolling(data.session_id);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [buyerFacts, chosenTask, consent, number, promptCfg, quickScreen, restartPolling]);

  const handleHangup = useCallback(async () => {
    if (!activeSessionId) return;
    setBusy("hangup");
    setError(null);
    try {
      const res = await fetch("/api/inquiry-v2/phone/hangup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: activeSessionId }),
      });
      const data = (await res.json()) as { ok?: boolean; error?: string };
      if (!res.ok || !data.ok) throw new Error(data.error || `HTTP ${res.status}`);
      void pollStatus(activeSessionId);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [activeSessionId, pollStatus]);

  // ------------------------------------------------------------------
  // 留痕与交付四按钮
  // ------------------------------------------------------------------
  const handlePublish = useCallback(async () => {
    if (!intake?.spec || !callResult) return;
    setBusy("publish");
    setError(null);
    try {
      const out = await postJson<{
        publish: {
          ok: boolean;
          mode: string;
          message?: string;
          wiki_url?: string | null;
          docx?: { ok: boolean; url?: string | null; message?: string };
          memo_path?: string | null;
        };
      }>("/api/inquiry-v2/publish-feishu", {
        spec: intake.spec,
        results: [callResult],
        ranked_rows: compareOut?.ranked_rows,
      });
      setPublishOut(out.publish);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [callResult, compareOut?.ranked_rows, intake?.spec]);

  const handleExportReport = useCallback(() => {
    if (!intake) return;
    downloadTextFile(
      `真机询价报告_${intake.spec.task_id}.md`,
      buildInquiryReportMarkdown({
        request: requestText,
        intake,
        compareOut,
        results: callResult ? [callResult] : [],
        generatedAt: new Date().toLocaleString("zh-CN"),
      }),
    );
  }, [callResult, compareOut, intake, requestText]);

  const handleExportTranscript = useCallback(() => {
    if (!callResult) return;
    downloadTextFile(
      `真机逐字稿_${activeSessionId ?? callResult.call_task_id}.md`,
      buildTranscriptMarkdown([callResult], activeSessionId ?? callResult.call_task_id),
    );
  }, [activeSessionId, callResult]);

  const handleCopySummary = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(
        buildSummaryText({
          request: requestText,
          compareOut,
          results: callResult ? [callResult] : [],
          docxUrl: publishOut?.docx?.url ?? null,
        }),
      );
      setSummaryCopied(true);
      setTimeout(() => setSummaryCopied(false), 1500);
    } catch {
      // 剪贴板不可用时静默
    }
  }, [callResult, compareOut, publishOut?.docx?.url, requestText]);

  const copySessionId = useCallback(async () => {
    if (!activeSessionId) return;
    try {
      await navigator.clipboard.writeText(activeSessionId);
      setCopiedSession(true);
      setTimeout(() => setCopiedSession(false), 1500);
    } catch {
      // insecure context: id remains visible
    }
  }, [activeSessionId]);

  const outcome = callResult?.call_outcome
    ? OUTCOME_LABEL[callResult.call_outcome]
    : null;
  const goals = liveStatus?.goal_state?.goals ?? [];
  const isLive =
    activeSessionId !== null && liveStatus?.status !== "closed" && liveStatus?.phone_state !== "ended";

  return (
    <main
      style={{
        minHeight: "100vh",
        background: "#0b1622",
        color: "#dbe7f3",
        padding: "18px 22px",
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      <header style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 10 }}>
        <h1 style={{ fontSize: 20, color: "#fff" }}>
          📞 真机测试与演练专页
          <span style={{ fontSize: 12.5, color: "#7fa3c4", marginLeft: 10 }}>
            默认干净启动 · 白名单硬锁 {readiness?.whitelist?.join(" / ") || "19221659824"} · 全程留痕
          </span>
        </h1>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <select
            className="cv2-input"
            style={{ maxWidth: 420 }}
            value={presetIdx}
            onChange={(e) => {
              const idx = Number(e.target.value);
              setPresetIdx(idx);
              setRequestText(SCENARIO_PRESETS[idx].text);
              void prepareTask(SCENARIO_PRESETS[idx].text);
            }}
          >
            {SCENARIO_PRESETS.map((p, i) => (
              <option key={p.id} value={i}>
                {p.label}
              </option>
            ))}
          </select>
          <Link
            href="/consult-v2"
            className="cv2-btn"
            style={{ textDecoration: "none", display: "inline-flex" }}
          >
            ← 返回工作台
          </Link>
        </div>
      </header>

      {unauth && (
        <div className="cv2-error" data-testid="phone-page-unauth">
          🔒 真机拨号需先登录管理员（API 返回 401）。请在新标签页打开{" "}
          <Link href="/consult-v2/login" target="_blank" rel="noreferrer" style={{ color: "#93c5fd", textDecoration: "underline" }}>
            /consult-v2/login 登录 ↗
          </Link>
          ，登录后回来点「↻ 刷新线路状态」。
        </div>
      )}
      {(prepError || error) && <div className="cv2-error">⚠ {prepError || error}</div>}

      <div style={{ display: "grid", gridTemplateColumns: "360px 1fr 400px", gap: 14, alignItems: "start" }}>
        {/* ================= 左栏 · 拨号控制与买方底牌 ================= */}
        <section
          style={{
            background: "#101f30",
            border: "1px solid #23405e",
            borderRadius: 12,
            padding: 14,
            display: "flex",
            flexDirection: "column",
            gap: 10,
          }}
        >
          <h2 style={{ fontSize: 15, color: "#93c5fd" }}>① 拨号控制与买方底牌</h2>

          <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5, flexWrap: "wrap" }}>
            <span>
              线路：
              {readiness ? (
                readiness.dial_enabled ? (
                  <b style={{ color: "#22c55e" }}>● 可拨打</b>
                ) : (
                  <b style={{ color: "#f59e0b" }}>● 未就绪（{readiness.reason || "检查网关 Avail"}）</b>
                )
              ) : (
                <span style={{ opacity: 0.7 }}>未检测</span>
              )}
            </span>
            <button className="cv2-btn" onClick={() => void checkReadiness()} disabled={busy === "check"}>
              {busy === "check" ? "检测中…" : "↻ 刷新"}
            </button>
          </div>

          <div
            data-testid="dial-target-card"
            style={{
              background: "rgba(37,99,235,.12)",
              border: "1px solid #2563eb",
              borderRadius: 10,
              padding: 10,
              fontSize: 13,
            }}
          >
            <div>
              📞 即将拨打：<b style={{ color: "#93c5fd" }}>{chosenTask?.supplier.name ?? "…"}</b>
            </div>
            <div style={{ marginTop: 3 }}>
              标的：<b>{chosenTask?.subjects.map((s) => s.label).join(" / ") || "…"}</b>
            </div>
            <div style={{ marginTop: 3 }}>
              号码：<code>{number}</code>
              {chosenTask?.supplier.supplier_id === "rehearsal_default" && (
                <span style={{ marginLeft: 6, color: "#fbbf24" }}>（白名单演练供应商）</span>
              )}
            </div>
          </div>

          {callTasks && callTasks.length > 1 && (
            <select
              className="cv2-input"
              value={taskIdx}
              onChange={(e) => setTaskIdx(Number(e.target.value))}
            >
              {callTasks.map((t, i) => (
                <option key={t.call_task_id} value={i}>
                  标的 {i + 1}：{t.supplier.name}
                </option>
              ))}
            </select>
          )}

          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
            <span style={{ width: 64, flexShrink: 0, opacity: 0.8 }}>白名单号</span>
            <input
              className="cv2-input"
              style={{ flex: 1 }}
              value={number}
              onChange={(e) => setNumber(e.target.value)}
              placeholder="19221659824"
            />
          </label>
          <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12.5 }}>
            <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            我确认经 SIM 2 真机拨打白名单号码（走 V2 Goal Manager）
          </label>
          <label
            style={{ display: "flex", alignItems: "flex-start", gap: 6, fontSize: 12.5 }}
            data-testid="quick-screen-toggle"
            title="冷呼留存模式：前 30 秒只确认租不租 + 月租大概区间 + 加微信发配置单，拿到就挂断"
          >
            <input
              type="checkbox"
              style={{ marginTop: 2 }}
              checked={quickScreen}
              onChange={(e) => setQuickScreen(e.target.checked)}
            />
            <span>
              ⚡ 30 秒初筛 + 导流微信
              <span className="cv2-muted" style={{ fontSize: 11.5 }}>
                （只问「租不租 + 月租大概区间 + 加微信发配置单」，现货/交期/售后留到微信；45 秒兜底挂断）
              </span>
            </span>
          </label>

          <div style={{ display: "flex", gap: 8 }}>
            <button
              className="cv2-btn cv2-btn-primary"
              style={{ fontSize: 15, padding: "10px 16px", flex: 1 }}
              data-testid="phone-page-dial"
              disabled={busy !== null || !consent || !chosenTask || unauth || isLive || openingMissing}
              title={openingMissing ? "档案/话术缺少开场模板（opening_template），禁止拨号" : undefined}
              onClick={() => void handleDial()}
            >
              {busy === "dial"
                ? "拨号中…"
                : openingMissing
                  ? "⚠️ 缺开场模板，禁止拨打"
                  : isLive
                    ? "📞 通话中…"
                    : "📞 发起真机拨打"}
            </button>
            {openingMissing && (
              <div className="cv2-muted" style={{ fontSize: 12, color: "#f87171" }} data-testid="opening-template-missing-hint">
                没有开场模板（上方「开场句」为空）时不允许拨号：先在话术区填一句开场。
              </div>
            )}
            {isLive && (
              <button
                className="cv2-btn"
                style={{ background: "#7f1d1d", borderColor: "#ef4444", color: "#fff", fontSize: 14 }}
                disabled={busy === "hangup"}
                onClick={() => void handleHangup()}
              >
                {busy === "hangup" ? "挂断中…" : "🔴 立即挂断"}
              </button>
            )}
          </div>

          {activeSessionId && (
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12 }}>
              <span style={{ opacity: 0.75 }}>session_id：</span>
              <code data-testid="phone-page-session-id">{activeSessionId}</code>
              <button className="cv2-btn" style={{ fontSize: 11, padding: "1px 8px" }} onClick={() => void copySessionId()}>
                {copiedSession ? "✅ 已复制" : "⧉ 复制"}
              </button>
            </div>
          )}

          {/* M10 · 话术与问题配置台（所见即所得） */}
          <details open className="cv2-details" data-testid="phone-page-prompt-config">
            <summary>🎛️ 话术与问题配置台（所见即所得，改完拨号即生效）</summary>
            <div style={{ display: "flex", flexDirection: "column", gap: 8, padding: "8px 2px" }}>
              <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12.5 }}>
                <span style={{ opacity: 0.8 }}>开场白（支持 {"{supplier_name}"} / {"{buyer_identity}"} 占位符）</span>
                <textarea
                  className="cv2-textarea"
                  rows={3}
                  data-testid="prompt-cfg-opening"
                  value={promptCfg?.opening_template ?? ""}
                  onChange={(e) =>
                    updatePromptCfg((prev) => ({ ...prev, opening_template: e.target.value }))
                  }
                />
              </label>

              <div style={{ fontSize: 12.5 }}>
                <span style={{ opacity: 0.8 }}>核心问题清单（取消勾选就不问）</span>
                <div style={{ display: "flex", flexDirection: "column", gap: 5, marginTop: 4 }}>
                  {(promptCfg?.question_items ?? []).map((q, i) => (
                    <div key={q.id} style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <label style={{ display: "flex", alignItems: "center", gap: 4, minWidth: 150 }}>
                        <input
                          type="checkbox"
                          checked={q.enabled}
                          onChange={(e) =>
                            updatePromptCfg((prev) => {
                              const items = [...prev.question_items];
                              items[i] = { ...items[i], enabled: e.target.checked };
                              return { ...prev, question_items: items };
                            })
                          }
                        />
                        <span style={{ fontSize: 12.5 }}>{q.label}</span>
                      </label>
                      <input
                        className="cv2-input"
                        style={{ flex: 1, minWidth: 140, fontSize: 12 }}
                        value={q.hint}
                        placeholder="问法提示（可选）"
                        onChange={(e) =>
                          updatePromptCfg((prev) => {
                            const items = [...prev.question_items];
                            items[i] = { ...items[i], hint: e.target.value };
                            return { ...prev, question_items: items };
                          })
                        }
                      />
                    </div>
                  ))}
                </div>
                <button
                  className="cv2-btn"
                  style={{ fontSize: 11.5, marginTop: 6 }}
                  disabled={(promptCfg?.question_items.length ?? 0) >= 12}
                  onClick={() =>
                    updatePromptCfg((prev) => ({
                      ...prev,
                      question_items: [
                        ...prev.question_items,
                        { id: `custom_${Date.now()}`, label: "自定义问题", enabled: true, hint: "" },
                      ],
                    }))
                  }
                >
                  ＋ 新增 1 条自定义问题
                </button>
              </div>

              <details className="cv2-details">
                <summary>✍ 说话风格规则（{promptCfg?.style_rules.length ?? 0} 条）</summary>
                <div style={{ display: "flex", flexDirection: "column", gap: 4, padding: "6px 0" }}>
                  {(promptCfg?.style_rules ?? []).map((r, i) => (
                    <div key={i} style={{ display: "flex", gap: 4 }}>
                      <input
                        className="cv2-input"
                        style={{ flex: 1, fontSize: 12 }}
                        value={r}
                        onChange={(e) =>
                          updatePromptCfg((prev) => {
                            const rules = [...prev.style_rules];
                            rules[i] = e.target.value;
                            return { ...prev, style_rules: rules };
                          })
                        }
                      />
                      <button
                        className="cv2-btn"
                        style={{ fontSize: 11, padding: "1px 8px" }}
                        onClick={() =>
                          updatePromptCfg((prev) => ({
                            ...prev,
                            style_rules: prev.style_rules.filter((_, j) => j !== i),
                          }))
                        }
                      >
                        ✕
                      </button>
                    </div>
                  ))}
                  <button
                    className="cv2-btn"
                    style={{ fontSize: 11.5 }}
                    onClick={() =>
                      updatePromptCfg((prev) => ({ ...prev, style_rules: [...prev.style_rules, ""] }))
                    }
                  >
                    ＋ 加一条风格规则
                  </button>
                </div>
              </details>

              <details className="cv2-details">
                <summary>🚨 意外与边界应对（{promptCfg?.contingency_rules.length ?? 0} 条）</summary>
                <div style={{ display: "flex", flexDirection: "column", gap: 4, padding: "6px 0" }}>
                  {(promptCfg?.contingency_rules ?? []).map((r, i) => (
                    <div key={i} style={{ display: "flex", gap: 4 }}>
                      <input
                        className="cv2-input"
                        style={{ flex: 1, fontSize: 12 }}
                        value={r}
                        onChange={(e) =>
                          updatePromptCfg((prev) => {
                            const rules = [...prev.contingency_rules];
                            rules[i] = e.target.value;
                            return { ...prev, contingency_rules: rules };
                          })
                        }
                      />
                      <button
                        className="cv2-btn"
                        style={{ fontSize: 11, padding: "1px 8px" }}
                        onClick={() =>
                          updatePromptCfg((prev) => ({
                            ...prev,
                            contingency_rules: prev.contingency_rules.filter((_, j) => j !== i),
                          }))
                        }
                      >
                        ✕
                      </button>
                    </div>
                  ))}
                  <button
                    className="cv2-btn"
                    style={{ fontSize: 11.5 }}
                    onClick={() =>
                      updatePromptCfg((prev) => ({
                        ...prev,
                        contingency_rules: [...prev.contingency_rules, ""],
                      }))
                    }
                  >
                    ＋ 加一条应对规则
                  </button>
                </div>
              </details>

              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <button className="cv2-btn" style={{ fontSize: 11.5 }} onClick={resetPromptCfg}>
                  ↩ 恢复默认
                </button>
                <button
                  className="cv2-btn"
                  style={{ fontSize: 11.5 }}
                  data-testid="prompt-cfg-preview-toggle"
                  onClick={() => setShowPromptPreview((v) => !v)}
                >
                  👁 预览发给 AI 的完整指令
                </button>
                <span className="cv2-muted" style={{ fontSize: 11.5 }}>
                  模式：{promptCfg?.decision_mode ?? "llm_driven"}
                  {quickScreen ? " + ⚡30秒初筛" : ""} · 自动存本地，刷新不丢
                </span>
              </div>
              {promptCfgNotice && (
                <div
                  role="status"
                  data-testid="prompt-cfg-notice"
                  style={{ fontSize: 11.5, color: "#fbbf24" }}
                >
                  ℹ️ {promptCfgNotice}
                </div>
              )}
              {showPromptPreview && (
                <pre
                  data-testid="prompt-cfg-preview"
                  style={{
                    background: "#0b1622",
                    border: "1px solid #1e3a5f",
                    borderRadius: 8,
                    padding: 8,
                    fontSize: 11.5,
                    maxHeight: 260,
                    overflowY: "auto",
                    whiteSpace: "pre-wrap",
                  }}
                >
                  {chosenTask && promptCfg
                    ? renderPromptPreview(
                        { ...chosenTask, call_mode: quickScreen ? "quick_screen" : "full" },
                        promptCfg,
                        buyerFacts,
                      )
                    : "等待任务生成…"}
                </pre>
              )}
            </div>
          </details>

          {/* 买方底牌卡 */}
          <details open className="cv2-details" data-testid="phone-page-buyer-facts">
            <summary>🃏 买方底牌卡（拨号前可编辑，AI 只按卡如实回答）</summary>
            <div style={{ display: "flex", flexDirection: "column", gap: 6, padding: "8px 2px" }}>
              {BUYER_FACTS_FIELDS.map((f) => (
                <label key={f.key} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
                  <span style={{ width: 62, flexShrink: 0, opacity: 0.8 }}>{f.label}</span>
                  <input
                    className="cv2-input"
                    style={{ flex: 1 }}
                    value={(buyerFacts[f.key] as string | undefined) ?? ""}
                    placeholder={f.placeholder}
                    onChange={(e) => setBuyerFacts((prev) => ({ ...prev, [f.key]: e.target.value }))}
                  />
                </label>
              ))}
              <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
                <span style={{ width: 62, flexShrink: 0, opacity: 0.8 }}>备注</span>
                <input
                  className="cv2-input"
                  style={{ flex: 1 }}
                  value={buyerFacts.notes ?? ""}
                  placeholder="其他可如实告知的备注（可选）"
                  onChange={(e) => setBuyerFacts((prev) => ({ ...prev, notes: e.target.value }))}
                />
              </label>
              <div className="cv2-muted cv2-note">卡上没有的信息，AI 统一回答「这个我确认后回您」；绝不编造、绝不主动透露预算。</div>
            </div>
          </details>

          <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12 }}>
            <input
              type="checkbox"
              checked={requestText === SCENARIO_PRESETS[presetIdx].text}
              readOnly
            />
            当前场景：{SCENARIO_PRESETS[presetIdx].label}（改左侧一句话后点「重新生成」可自定义）
          </label>
          <button
            className="cv2-btn"
            onClick={() => void prepareTask(requestText)}
            disabled={prepBusy || !requestText.trim()}
            title="按当前一句话需求重新 intake+plan"
          >
            {prepBusy ? "生成中…" : "↻ 按当前需求重新生成计划"}
          </button>
        </section>

        {/* ================= 中栏 · 问答演练卡 + 实时逐字稿 ================= */}
        <section
          style={{
            background: "#101f30",
            border: "1px solid #23405e",
            borderRadius: 12,
            padding: 14,
            display: "flex",
            flexDirection: "column",
            gap: 10,
            minHeight: "72vh",
          }}
        >
          <h2 style={{ fontSize: 15, color: "#93c5fd" }}>② 问答演练卡 + 实时逐字稿</h2>

          {/* 上半区：问答演练卡（4 tab 常驻） */}
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {qaTabs.map((tab, i) => (
              <button
                key={tab.id}
                className="cv2-btn"
                style={{
                  fontSize: 12.5,
                  background: qaTab === i ? "#1d4ed8" : undefined,
                  color: qaTab === i ? "#fff" : undefined,
                }}
                data-testid={`qa-tab-${tab.id}`}
                onClick={() => setQaTab(i)}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <div
            style={{
              background: "#0b1622",
              border: "1px solid #1e3a5f",
              borderRadius: 10,
              padding: 10,
              maxHeight: "34vh",
              overflowY: "auto",
            }}
          >
            {qaTabs[qaTab]?.render()}
          </div>

          {/* 下半区：实时逐字稿 */}
          <div style={{ fontSize: 13.5, color: "#93c5fd" }}>
            🎙 实时通话逐字稿（2 秒刷新）
            {liveStatus && (
              <span style={{ marginLeft: 8, color: "#34d399" }}>
                GoalState {liveStatus.goal_state?.done ?? 0}/{liveStatus.goal_state?.total ?? 0}
              </span>
            )}
          </div>
          <div
            ref={transcriptRef}
            data-testid="phone-page-transcript"
            style={{
              flex: 1,
              background: "#0b1622",
              border: "1px solid #1e3a5f",
              borderRadius: 10,
              padding: 10,
              overflowY: "auto",
              display: "flex",
              flexDirection: "column",
              gap: 6,
              minHeight: 220,
            }}
          >
            {!liveStatus && (
              <div className="cv2-muted" style={{ fontSize: 12.5 }}>
                拨号后此处实时显示 AI / 供应商对话（区分气泡，自动滚到底部）。
              </div>
            )}
            {liveStatus?.transcript.map((t) => (
              <div
                key={t.turn_id}
                style={{
                  alignSelf: t.speaker === "agent" ? "flex-end" : "flex-start",
                  maxWidth: "82%",
                  background: t.speaker === "agent" ? "rgba(37,99,235,.16)" : "rgba(34,197,94,.12)",
                  border: `1px solid ${t.speaker === "agent" ? "#2563eb" : "#22c55e"}`,
                  borderRadius: 10,
                  padding: "6px 10px",
                  fontSize: 13,
                }}
              >
                <b style={{ color: t.speaker === "agent" ? "#93c5fd" : "#86efac" }}>
                  {t.speaker === "agent" ? "AI" : "供应商"}：
                </b>
                {t.text}
              </div>
            ))}
          </div>
        </section>

        {/* ================= 右栏 · Goal 面板 + 结单留痕与交付 ================= */}
        <section
          style={{
            background: "#101f30",
            border: "1px solid #23405e",
            borderRadius: 12,
            padding: 14,
            display: "flex",
            flexDirection: "column",
            gap: 10,
          }}
        >
          <h2 style={{ fontSize: 15, color: "#93c5fd" }}>③ Goal 目标面板 + 结单留痕与交付</h2>

          <div data-testid="phone-page-goals" style={{ display: "flex", flexDirection: "column", gap: 5 }}>
            <div style={{ fontSize: 12.5, opacity: 0.8 }}>
              目标进度：{liveStatus?.goal_state?.done ?? 0}/{liveStatus?.goal_state?.total ?? 0} 已完成
            </div>
            <div style={{ maxHeight: "32vh", overflowY: "auto", display: "flex", flexDirection: "column", gap: 5 }}>
              {goals.length === 0 && (
                <div className="cv2-muted" style={{ fontSize: 12.5 }}>拨号后此处实时显示每组目标状态与提取值。</div>
              )}
              {goals.slice(0, 40).map((g) => {
                const badge = goalStatusBadge(g);
                return (
                  <div key={g.key} style={{ display: "flex", gap: 6, alignItems: "flex-start", flexWrap: "wrap" }}>
                    <span
                      style={{
                        fontSize: 11,
                        padding: "1px 8px",
                        borderRadius: 9999,
                        whiteSpace: "nowrap",
                        ...badge.style,
                      }}
                    >
                      {badge.icon} {badge.label}
                    </span>
                    <span style={{ fontSize: 12.5, opacity: 0.92 }}>{g.label}</span>
                    {g.status === "answered" && g.value !== null && g.value !== undefined && (
                      <code style={{ color: "#4ade80", fontSize: 12 }}>{String(g.value)}</code>
                    )}
                    {g.evidence && (
                      <span style={{ fontSize: 11, opacity: 0.55 }}>「{g.evidence}」</span>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {callResult && (
            <div
              data-testid="phone-page-outcome"
              style={{
                border: "1px solid #2b4d6f",
                borderRadius: 10,
                padding: 10,
                fontSize: 13,
                display: "flex",
                flexDirection: "column",
                gap: 4,
              }}
            >
              <span style={{ color: outcome?.color ?? "#4ade80", fontWeight: 700 }}>
                结果状态：{outcome?.text ?? "已完成"}
              </span>
              {callResult.callback_time && (
                <span className="cv2-muted">约定回电时间：{callResult.callback_time}</span>
              )}
              {callResult.sales_contact && (
                <span className="cv2-muted">销售联系方式：{callResult.sales_contact}</span>
              )}
              <span className="cv2-muted">
                提取报价 {callResult.offers.length} 条 · {callResult.turn_count} 轮 ·{" "}
                {callResult.business_match === "matched" ? "匹配" : "不匹配"}
              </span>
            </div>
          )}

          {/* 留痕与交付四按钮 */}
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <h3 style={{ fontSize: 13.5, color: "#93c5fd", margin: 0 }}>留痕与交付</h3>
            <button
              className="cv2-btn cv2-btn-accent"
              data-testid="phone-page-publish"
              disabled={!callResult || busy === "publish"}
              onClick={() => void handlePublish()}
            >
              {busy === "publish" ? "写入中…" : "⬆ 写入飞书（多维表格 + 云文档纪要）"}
            </button>
            <button className="cv2-btn" data-testid="phone-page-export-report" disabled={!callResult} onClick={handleExportReport}>
              📄 导出完整报告 (.md)
            </button>
            <button className="cv2-btn" data-testid="phone-page-export-transcript" disabled={!callResult} onClick={handleExportTranscript}>
              📝 导出通话逐字稿 (.md)
            </button>
            <button
              className="cv2-btn"
              data-testid="phone-page-copy-summary"
              disabled={!callResult}
              onClick={() => void handleCopySummary()}
            >
              {summaryCopied ? "✅ 已复制" : "⧉ 一键复制摘要"}
            </button>
          </div>

          {savedNotice && (
            <div className="cv2-notice" data-testid="phone-page-saved" style={{ fontSize: 12.5 }}>
              {savedNotice}
            </div>
          )}
          {publishOut && (
            <div className={`cv2-pub ${publishOut.ok ? "cv2-pub-ok" : "cv2-pub-dry"}`} style={{ fontSize: 12.5 }}>
              {publishOut.ok
                ? `已写入飞书（mode=${publishOut.mode}）`
                : `dry-run（未配置飞书凭证）：已组装，未写表`}
              <div className="cv2-muted cv2-note">{publishOut.message}</div>
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 4 }}>
                {publishOut.wiki_url && (
                  <a href={publishOut.wiki_url} target="_blank" rel="noreferrer" style={{ color: "#7dd3fc" }}>
                    📊 多维表格 ↗
                  </a>
                )}
                {publishOut.docx?.url && (
                  <a href={publishOut.docx.url} target="_blank" rel="noreferrer" style={{ color: "#7dd3fc" }}>
                    📄 云文档纪要 ↗
                  </a>
                )}
                {publishOut.memo_path && !publishOut.docx?.ok && (
                  <span className="cv2-muted">本地 Markdown：{publishOut.memo_path}</span>
                )}
              </div>
            </div>
          )}
        </section>
      </div>
    </main>
  );
}
