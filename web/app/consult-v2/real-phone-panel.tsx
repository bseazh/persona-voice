"use client";

/**
 * Route B · V2 白名单真机试拨面板（M8）
 *
 * 复用现有 LiveKit + Asterisk + 安卓 SIM 网关，但强制走 V2 大脑（Goal Manager + 动态追问）。
 * 安全护栏：服务端校验 /consult 管理员 Cookie，且硬锁白名单（默认仅允许 19221659824）。
 */
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import type { CallResultView, CallTaskView } from "@/lib/inquiry-v2/types";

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
}: {
  callTasks: CallTaskView[] | null;
  onCallFinished?: (result: CallResultView, autoFeishu: boolean) => void;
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

  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const finishedReportedRef = useRef<string | null>(null);

  const checkReadiness = useCallback(async () => {
    setBusy("check");
    setError(null);
    setUnauth(false);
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
      try {
        const res = await fetch(`/api/inquiry-v2/phone/status?session_id=${encodeURIComponent(sid)}`, {
          cache: "no-store",
        });
        if (!res.ok) return;
        const data = (await res.json()) as PhoneStatusPayload;
        if (!data.ok) return;
        setLiveStatus(data);

        const isEnded = data.status === "closed" || data.voice_state === "ended" || data.phone_state === "ended";
        if (isEnded && data.call_result && finishedReportedRef.current !== sid) {
          finishedReportedRef.current = sid;
          stopPolling();
          onCallFinished?.(data.call_result, autoFeishu);
        } else if (isEnded && !data.call_result && data.phone_state === "failed") {
          stopPolling();
        }
      } catch {
        // transient poll error; keep polling
      }
    },
    [autoFeishu, onCallFinished, stopPolling],
  );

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
    setLiveStatus(null);
    finishedReportedRef.current = null;
    try {
      const res = await fetch("/api/inquiry-v2/phone/dial", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          number: number.trim(),
          consent,
          call_task: chosen,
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
      stopPolling();
      void pollStatus(data.session_id);
      pollRef.current = setInterval(() => void pollStatus(data.session_id!), 2000);
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [callTasks, consent, number, pollStatus, stopPolling, taskIdx]);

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
              公网安全护栏：真机拨号需先登录管理员账号。请先打开{" "}
              <Link href="/consult" style={{ color: "#93c5fd", textDecoration: "underline" }}>
                /consult 登录管理员
              </Link>{" "}
              后再回来点「刷新线路状态」。
            </div>
          )}

          {error && <div className="cv2-error">⚠ {error}</div>}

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

          <div style={{ display: "flex", gap: 8 }}>
            <button
              className="cv2-btn cv2-btn-primary"
              disabled={busy !== null || !consent || !callTasks?.length}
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
                <div style={{ color: "#86efac" }}>
                  ✅ 已完成 Grounded 核验：提取 {liveStatus.call_result.offers.length} 条报价，已同步至右侧比价表。
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
