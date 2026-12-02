"use client";

/**
 * Route B · V2 白名单真机试拨面板（M8）
 *
 * 复用现有 LiveKit + Asterisk + 安卓 SIM 网关，但强制走 V2 大脑（Goal Manager + 动态追问）。
 * 安全护栏：服务端校验 /consult 管理员 Cookie，且硬锁白名单（默认仅允许 19221659824）。
 */
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  buildRehearsalScript,
  buildRehearsalScripts,
  goalStatusBadge,
} from "@/lib/inquiry-v2/rehearsal";
import { buildTranscriptMarkdown, downloadTextFile } from "@/lib/inquiry-v2/report-export";
import type { BuyerFactsView, CallResultView, CallTaskView } from "@/lib/inquiry-v2/types";

const BUYER_FACTS_FIELDS: { key: keyof BuyerFactsView; label: string; placeholder: string }[] = [
  { key: "quantity", label: "数量", placeholder: "低配 2 台 + 高配 1 台" },
  { key: "rental_plan", label: "租期计划", placeholder: "先租半年，效果好续租一年" },
  { key: "need_by", label: "到位时间", placeholder: "2 周内到位" },
  { key: "usage", label: "用途", placeholder: "机器人仿真与 AI 模型训练" },
  { key: "spec_floor", label: "配置下限", placeholder: "低配 64G/2T；高配 128G/4T，可接受准新机" },
  { key: "delivery_invoice", label: "交付开票", placeholder: "深圳南山，13% 专票" },
];

interface PhoneReadinessState {
  dial_enabled?: boolean;
  gateway_online?: boolean;
  busy?: boolean;
  reason?: string;
  whitelist?: string[];
  error?: string;
}

interface PhoneStatusPayload {
  ok: boolean;
  session_id: string;
  status: string;
  voice_state: string | null;
  phone_state: string | null;
  phone_number: string;
  reason: string | null;
  transcript: Array<{ turn_id: number; speaker: "agent" | "supplier"; text: string; interrupted?: boolean }>;
  goal_state: {
    done?: number;
    total?: number;
    business_match?: string;
    offer_labels?: Record<string, string>;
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

export function RealPhonePanel({
  callTasks,
  onCallFinished,
  stale = false,
}: {
  callTasks: CallTaskView[] | null;
  onCallFinished?: (
    result: CallResultView,
    autoFeishu: boolean,
    goalState?: PhoneStatusPayload["goal_state"],
  ) => void;
  /** M8.5 防串台：需求文本与供应商计划失配时由工作台传入，锁拨号 + 提示。 */
  stale?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [readiness, setReadiness] = useState<PhoneReadinessState | null>(null);
  const [unauth, setUnauth] = useState(false);
  const [number, setNumber] = useState("19221659824");
  const [taskIdx, setTaskIdx] = useState(0);
  const [consent, setConsent] = useState(false);
  const [autoFeishu, setAutoFeishu] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [liveStatus, setLiveStatus] = useState<PhoneStatusPayload | null>(null);
  const [phoneIssue, setPhoneIssue] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const finishedReportedRef = useRef<string | null>(null);
  const pollFailCountRef = useRef(0);
  // M9-B：买方底牌卡（拨号前可编辑，随 call_task.buyer_facts 提交）+ 剧本切换。
  const [buyerFacts, setBuyerFacts] = useState<BuyerFactsView>({});
  const [scriptTab, setScriptTab] = useState<number | null>(null);

  // M8.5：当前选中任务 → 演练答词卡（5 条参考答词 + 1 条隐性条款钩子）。
  const chosenTask: CallTaskView | null = callTasks?.[taskIdx] ?? callTasks?.[0] ?? null;
  const rehearsal = useMemo(
    () => (chosenTask ? buildRehearsalScript(chosenTask) : null),
    [chosenTask],
  );
  const scripts = useMemo(() => buildRehearsalScripts(), [chosenTask]);

  // 切换任务/首次拿到任务时，用任务自带底牌卡初始化编辑值。
  useEffect(() => {
    if (chosenTask?.buyer_facts) {
      setBuyerFacts({ ...chosenTask.buyer_facts });
    }
  }, [chosenTask?.call_task_id, chosenTask?.buyer_facts]);

  const checkReadiness = useCallback(async () => {
    setBusy("check");
    setError(null);
    setUnauth(false);
    setPhoneIssue(null);
    try {
      const res = await fetch("/api/inquiry-v2/phone/readiness", { cache: "no-store" });
      if (res.status === 401) {
        setUnauth(true);
        setReadiness(null);
        return;
      }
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
        pollFailCountRef.current += 1;
        if (pollFailCountRef.current >= 3) {
          stopPolling();
          setPhoneIssue("连续 3 次状态轮询失败（网络或服务异常），已暂停轮询。请点击「重试轮询」恢复，或「重新自检」检查线路。");
        }
        return;
      }
      if (res.status === 401) {
        stopPolling();
        setUnauth(true);
        return;
      }
      if (!res.ok) {
        pollFailCountRef.current += 1;
        if (pollFailCountRef.current >= 3) {
          stopPolling();
          setPhoneIssue(`状态轮询连续失败（HTTP ${res.status}），已暂停轮询。请点击「重试轮询」恢复。`);
        }
        return;
      }
      pollFailCountRef.current = 0;
      let data: PhoneStatusPayload;
      try {
        data = (await res.json()) as PhoneStatusPayload;
      } catch {
        return;
      }
      if (!data.ok) return;
      setLiveStatus(data);

      if (data.phone_state === "failed") {
        setPhoneIssue(
          `通话异常结束（phone_state=failed${data.reason ? ` · ${data.reason}` : ""}）。请「重新自检」确认网关 Avail 后重试。`,
        );
      }

      const isEnded = data.status === "closed" || data.voice_state === "ended" || data.phone_state === "ended";
      if (isEnded && data.call_result && finishedReportedRef.current !== sid) {
        finishedReportedRef.current = sid;
        stopPolling();
        onCallFinished?.(data.call_result, autoFeishu, data.goal_state ?? undefined);
      } else if (isEnded && !data.call_result && data.phone_state === "failed") {
        stopPolling();
      }
    },
    [autoFeishu, onCallFinished, stopPolling],
  );

  const restartPolling = useCallback(
    (sid: string) => {
      setPhoneIssue(null);
      setError(null);
      pollFailCountRef.current = 0;
      stopPolling();
      void pollStatus(sid);
      pollRef.current = setInterval(() => void pollStatus(sid), 2000);
    },
    [pollStatus, stopPolling],
  );

  const copySessionId = useCallback(async () => {
    if (!activeSessionId) return;
    try {
      await navigator.clipboard.writeText(activeSessionId);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // clipboard unavailable (e.g. insecure context); session id remains visible to copy manually
    }
  }, [activeSessionId]);

  useEffect(() => {
    return () => stopPolling();
  }, [stopPolling]);

  const handleDial = useCallback(async () => {
    if (!callTasks?.length) {
      setError("请先在左栏完成需求解析并生成供应商计划，再发起 V2 真机试拨。");
      return;
    }
    const chosen = callTasks[taskIdx] || callTasks[0];
    setBusy("dial");
    setError(null);
    setPhoneIssue(null);
    setLiveStatus(null);
    finishedReportedRef.current = null;
    pollFailCountRef.current = 0;
    try {
      const res = await fetch("/api/inquiry-v2/phone/dial", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          number: number.trim(),
          consent,
          call_task: { ...chosen, buyer_facts: buyerFacts },
          title: `V2 真机试拨 · ${chosen.supplier.name}`,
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
      setCopied(false);
      restartPolling(data.session_id);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [buyerFacts, callTasks, consent, number, restartPolling, taskIdx]);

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
      if (!res.ok || !data.ok) {
        throw new Error(data.error || `HTTP ${res.status}`);
      }
      void pollStatus(activeSessionId);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [activeSessionId, pollStatus]);

  return (
    <div className="cv2-card" style={{ borderColor: "#2563eb" }}>
      <div
        className="cv2-card-head"
        style={{ display: "flex", justifyContent: "space-between", alignItems: "center", cursor: "pointer" }}
        onClick={() => {
          const next = !open;
          setOpen(next);
          if (next && !readiness && !unauth) void checkReadiness();
        }}
      >
        <span>📞 路线 B · V2 真机试拨（白名单锁死 19221659824）</span>
        <span style={{ fontSize: 12, opacity: 0.75 }}>{open ? "收起 ▲" : "展开 ▼"}</span>
      </div>

      {open && (
        <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 8 }}>
          {unauth && (
            <div className="cv2-error">
              公网安全护栏：真机拨号需先登录管理员账号（API 返回 401）。请在新标签页打开{" "}
              <Link href="/consult" target="_blank" rel="noreferrer" style={{ color: "#93c5fd", textDecoration: "underline" }}>
                /consult 登录管理员 ↗
              </Link>
              ，登录完成后回到本页点「↻ 刷新线路状态」即可继续。
            </div>
          )}

          {error && <div className="cv2-error">⚠ {error}</div>}

          {phoneIssue && (
            <div className="cv2-error" data-testid="phone-issue">
              ⚠ {phoneIssue}
              <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
                <button className="cv2-btn" onClick={() => void checkReadiness()} disabled={busy === "check"}>
                  {busy === "check" ? "自检中…" : "↻ 重新自检"}
                </button>
                {activeSessionId && (
                  <button className="cv2-btn" onClick={() => restartPolling(activeSessionId)}>
                    ↻ 重试轮询
                  </button>
                )}
              </div>
            </div>
          )}

          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 12.5 }}>
            <span>
              线路状态：
              {readiness ? (
                readiness.dial_enabled ? (
                  <b style={{ color: "#22c55e" }}>● 网关在线可拨打</b>
                ) : (
                  <b style={{ color: "#f59e0b" }}>● 未就绪（{readiness.reason || "请检查网关 Avail"}）</b>
                )
              ) : (
                <span style={{ opacity: 0.7 }}>未检测</span>
              )}
            </span>
            <button className="cv2-btn" onClick={() => void checkReadiness()} disabled={busy === "check"}>
              {busy === "check" ? "检测中…" : "↻ 刷新线路状态"}
            </button>
          </div>

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <input
              className="cv2-input"
              style={{ width: 170 }}
              value={number}
              onChange={(e) => setNumber(e.target.value)}
              placeholder="白名单号码 19221659824"
            />
            {callTasks && callTasks.length > 0 && (
              <select
                className="cv2-input"
                style={{ flex: 1, minWidth: 160 }}
                value={taskIdx}
                onChange={(e) => setTaskIdx(Number(e.target.value))}
              >
                {callTasks.map((t, i) => (
                  <option key={t.call_task_id} value={i}>
                    模拟标的：{t.supplier.name}
                  </option>
                ))}
              </select>
            )}
          </div>

          <label className="cv2-auth">
            <input
              type="checkbox"
              checked={consent}
              onChange={(e) => setConsent(e.target.checked)}
            />
            我确认经 SIM 2 真机拨打白名单号码（{number}），走 V2 Goal Manager + MiniMax moss 24k
          </label>

          <label className="cv2-auth">
            <input
              type="checkbox"
              checked={autoFeishu}
              onChange={(e) => setAutoFeishu(e.target.checked)}
            />
            挂断并核验后自动写入飞书多维表格
          </label>

          {stale && (
            <div className="cv2-error" data-testid="panel-stale">
              🔒 防串台锁定：需求文本已变更但供应商计划仍是旧需求生成的，请回工作台重新「生成供应商计划」。
            </div>
          )}

          {chosenTask && (
            <div
              data-testid="dial-target"
              style={{
                background: "rgba(37,99,235,.12)",
                border: "1px solid #2563eb",
                borderRadius: 8,
                padding: "8px 10px",
                fontSize: 12.5,
              }}
            >
              📞 即将拨打：<b style={{ color: "#93c5fd" }}>{chosenTask.supplier.name}</b>
              <span style={{ margin: "0 6px" }}>·</span>
              标的：<b>{chosenTask.subjects.map((s) => s.label).join(" / ") || chosenTask.objective.slice(0, 20)}</b>
              <span style={{ margin: "0 6px" }}>·</span>
              号码 <code>{number}</code>
              {chosenTask.supplier.supplier_id === "rehearsal_default" && (
                <span style={{ marginLeft: 8, color: "#fbbf24" }}>（白名单演练默认供应商）</span>
              )}
            </div>
          )}

          {/* M9-B：买方底牌卡（拨号前可编辑；被反问时 AI 只按卡如实回答） */}
          <details className="cv2-details" data-testid="buyer-facts-card">
            <summary>🃏 买方底牌卡（被反问时 AI 只按卡如实回答；可编辑）</summary>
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
              <div className="cv2-muted cv2-note">
                卡上没有的信息，AI 会统一回答「这个我确认后回您」；绝不编造，也绝不主动透露预算。
              </div>
            </div>
          </details>

          {rehearsal && (
            <details className="cv2-details" data-testid="rehearsal-card">
              <summary>
                📝 测试演练答词卡 & 实时问题状态（{rehearsal.qas.length} 问 + 1 条隐性条款钩子）
              </summary>
              <div style={{ display: "flex", flexDirection: "column", gap: 8, padding: "8px 2px" }}>
                {/* M9-B：三套难缠销售剧本（置顶显眼位置） */}
                <div data-testid="scenario-scripts" style={{ borderBottom: "1px solid #1e3a5f", paddingBottom: 8 }}>
                  <div style={{ fontSize: 12, color: "#93c5fd", marginBottom: 4 }}>
                    🎭 三套难缠销售对抗剧本（点下面任意一套展开演练台词）：
                  </div>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    {scripts.map((sc, i) => (
                      <button
                        key={sc.id}
                        className="cv2-btn"
                        style={{
                          fontSize: 12,
                          padding: "3px 10px",
                          background: scriptTab === i ? "#1d4ed8" : undefined,
                          color: scriptTab === i ? "#fff" : undefined,
                        }}
                        onClick={() => setScriptTab(scriptTab === i ? null : i)}
                      >
                        🎭 {sc.label}
                      </button>
                    ))}
                  </div>
                  {scriptTab !== null && scripts[scriptTab] && (
                    <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 8 }}>
                      <div style={{ fontSize: 12, color: "#93c5fd" }}>
                        预期 AI 表现：{scripts[scriptTab].expected}
                      </div>
                      {scripts[scriptTab].lines.map((ln, i) => (
                        <div key={i} style={{ fontSize: 12.5, borderLeft: "2px solid #2b4d6f", paddingLeft: 8 }}>
                          <b style={{ color: ln.speaker === "frontdesk" ? "#fbbf24" : "#60a5fa" }}>
                            {ln.speaker === "frontdesk" ? "前台" : "销售"}：
                          </b>
                          {ln.text}
                          <div style={{ color: "#86efac", fontSize: 11.5 }}>✓ 预期：{ln.expect}</div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {rehearsal.qas.map((qa, i) => (
                  <div key={i} style={{ fontSize: 12.5 }}>
                    <span>
                      <b style={{ color: "#60a5fa" }}>Q{i + 1}（{qa.field}）</b> AI 可能问：{qa.question}
                    </span>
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
            </details>
          )}

          <div style={{ display: "flex", gap: 8 }}>
            <button
              className="cv2-btn cv2-btn-primary"
              disabled={busy !== null || !consent || !callTasks?.length || stale}
              onClick={() => void handleDial()}
            >
              {busy === "dial" ? "拨号中…" : "📞 发起 V2 真机试拨"}
            </button>
            {activeSessionId && liveStatus?.status !== "closed" && (
              <button
                className="cv2-btn"
                style={{ background: "#7f1d1d", borderColor: "#ef4444", color: "#fff" }}
                disabled={busy === "hangup"}
                onClick={() => void handleHangup()}
              >
                {busy === "hangup" ? "挂断中…" : "■ 立即挂断"}
              </button>
            )}
          </div>

          {liveStatus && (
            <div
              style={{
                background: "#07131d",
                border: "1px solid #1e3a5f",
                borderRadius: 8,
                padding: 10,
                fontSize: 12.5,
                display: "flex",
                flexDirection: "column",
                gap: 6,
              }}
            >
              <div>
                <strong>通话状态：</strong>
                {liveStatus.phone_state || liveStatus.voice_state || liveStatus.status} · 号码{" "}
                <code>{liveStatus.phone_number}</code>
                {liveStatus.goal_state && (
                  <span style={{ marginLeft: 10, color: "#34d399" }}>
                    GoalState: {liveStatus.goal_state.done ?? 0}/{liveStatus.goal_state.total ?? 0}
                  </span>
                )}
              </div>
              {activeSessionId && (
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <span style={{ opacity: 0.75 }}>session_id：</span>
                  <code data-testid="phone-session-id">{activeSessionId}</code>
                  <button
                    className="cv2-btn"
                    style={{ fontSize: 11, padding: "1px 8px" }}
                    onClick={() => void copySessionId()}
                  >
                    {copied ? "✅ 已复制" : "⧉ 复制（排查日志用）"}
                  </button>
                </div>
              )}
              {liveStatus.goal_state?.goals && liveStatus.goal_state.goals.length > 0 && (
                <div data-testid="live-goals" style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  <span style={{ opacity: 0.7 }}>
                    实时问题状态（{liveStatus.goal_state.done ?? 0}/{liveStatus.goal_state.total ?? 0} 已完成）：
                  </span>
                  <div style={{ maxHeight: 170, overflowY: "auto", display: "flex", flexDirection: "column", gap: 4 }}>
                    {liveStatus.goal_state.goals.slice(0, 30).map((g) => {
                      const badge = goalStatusBadge(g);
                      return (
                        <div key={g.key} style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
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
                          <span style={{ opacity: 0.92 }}>{g.label}</span>
                          {g.status === "answered" && g.value !== null && g.value !== undefined && (
                            <code style={{ color: "#4ade80" }}>{String(g.value)}</code>
                          )}
                          {g.evidence && (
                            <span style={{ opacity: 0.55, fontSize: 11 }}>「{g.evidence}」</span>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
              {liveStatus.transcript.length > 0 && (
                <div style={{ maxHeight: 160, overflowY: "auto", display: "flex", flexDirection: "column", gap: 4 }}>
                  {liveStatus.transcript.map((t) => (
                    <div key={t.turn_id}>
                      <b style={{ color: t.speaker === "agent" ? "#4ade80" : "#60a5fa" }}>
                        {t.speaker === "agent" ? "AI" : "接听方"}：
                      </b>
                      {t.text}
                    </div>
                  ))}
                </div>
              )}
              {liveStatus.call_result && (
                <div style={{ color: "#86efac", display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                  <span>
                    ✅ 已完成 Grounded 核验：提取 {liveStatus.call_result.offers.length} 条报价，已同步至右侧比价表。
                    {liveStatus.call_result.call_outcome === "pending_callback" && (
                      <span style={{ color: "#fbbf24" }}> ⏳ 待回电{liveStatus.call_result.callback_time ? `（${liveStatus.call_result.callback_time}）` : ""}</span>
                    )}
                    {liveStatus.call_result.call_outcome === "pending_written_quote" && (
                      <span style={{ color: "#fbbf24" }}> 📄 待书面报价</span>
                    )}
                    {liveStatus.call_result.call_outcome === "contact_only" && (
                      <span style={{ color: "#fbbf24" }}> ☎ 仅留联系方式</span>
                    )}
                  </span>
                  <button
                    className="cv2-btn"
                    style={{ fontSize: 11, padding: "2px 8px" }}
                    onClick={() =>
                      downloadTextFile(
                        `逐字稿_${liveStatus.phone_number}_${liveStatus.session_id}.md`,
                        buildTranscriptMarkdown([liveStatus.call_result!], liveStatus.session_id),
                      )
                    }
                  >
                    📝 导出该通逐字稿
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
