"use client";
import { useEffect, useRef, useState } from "react";
import { api, Badge, Btn, Card, fmtDuration } from "./ui";
import type { CallTemplate, TaskCard } from "@/lib/templates";
import type { OutlineProgress, QuestionOutline } from "@/lib/outline";
import type { DialPayload, Mode } from "./task-pool";
import VoiceRoom from "./voice-room";
import Diagnostics from "./diagnostics";

export type Message = { id: string; role: string; text: string; created_at: string; interrupted?: boolean };
export type SessionDetail = {
  id: string; title: string; status: string; mode: Mode; voice_state?: string | null; phone_state?: string | null;
  created_at: string; ended_at?: string | null; duration_ms?: number | null; report_status: string; report?: unknown;
  template: Partial<CallTemplate> & { task?: TaskCard; outline?: QuestionOutline };
  outline_progress?: OutlineProgress[];
  persona?: string;
  phone_number?: string | null;
};
const PHONE_LABEL: Record<string, string> = { submitting: "提交拨号", queued: "排队中", dialing: "呼叫中", connected: "已接通", uncertain: "拨号待确认", ended: "已结束", failed: "未接通" };
const VOICE_LABEL: Record<string, string> = { ready: "等待连接麦克风", connecting: "连接中", active: "通话中", ending: "正在结束", ended: "已结束" };

export function CallMonitor({ current, busy, onEnd, onHangup, onSend, onAbort }: {
  current: SessionDetail | null; busy: boolean; onEnd: () => void; onHangup: () => void; onSend: (text: string) => void; onAbort: () => void;
}) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [events, setEvents] = useState<{ kind: string; payload: Record<string, unknown>; created_at: string }[]>([]);
  const box = useRef<HTMLDivElement>(null);
  const active = current?.status === "active";
  const tpl = current?.template;
  const inquiry = tpl?.kind === "inquiry";
  const persona = tpl?.persona?.name || "AI";
  useEffect(() => {
    if (!current) { setMessages([]); setEvents([]); return; }
    const id = current.id;
    let stop = false;
    async function read() {
      try {
        const [m, e] = await Promise.all([
          api("session?id=" + id).then((v) => v.messages as Message[]),
          api("events?id=" + id).then((v) => v as { kind: string; payload: Record<string, unknown>; created_at: string }[]),
        ]);
        if (!stop) { setMessages(m); setEvents(e); }
      } catch { /* 下一轮重试 */ }
    }
    void read();
    const t = setInterval(read, active ? 1500 : 8000);
    return () => { stop = true; clearInterval(t); };
  }, [current?.id, active]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { box.current?.scrollTo(0, box.current.scrollHeight); }, [messages]);
  const phone = events.findLast((e) => e.kind === "phone.state")?.payload?.state as string | undefined;
  const voice = events.findLast((e) => e.kind === "voice.state")?.payload?.state as string | undefined;
  const connectedAt = events.find((e) => e.kind === "phone.state" && e.payload.state === "connected");
  const elapsed = !current ? null : current.ended_at ? current.duration_ms : connectedAt ? Date.now() - new Date(connectedAt.created_at as string).getTime() : null;
  const progress = current?.outline_progress || [];
  const done = progress.filter((p) => p.status === "answered" || p.status === "partial").length;
  const stage = current?.mode === "phone" ? PHONE_LABEL[phone || current.phone_state || ""] || "准备拨号" : VOICE_LABEL[voice || current?.voice_state || ""] || "准备中";

  if (!current) return <div className="cw-page"><Card><p className="cw-muted">没有进行中的通话。到「任务池」解析一个任务后点「立即拨打」，或从最近任务打开。</p></Card></div>;
  return (
    <div className="cw-page">
      <>
        <Card className="cw-call-hd">
          <div className="cw-row cw-between">
            <div>
              <h1>{current.title}</h1>
              <div className="cw-sub">
                {current.id.slice(0, 8)}… · {current.mode === "phone" ? `拨出 ${current.phone_number}` : current.mode === "voice" ? "网页语音演练" : "文字演练"} · 人物「{persona}」
                {tpl?.task?.category && <> · 品类 {tpl.task.category}</>}
              </div>
            </div>
            <div className="cw-row">
              <Badge tone={active ? (phone === "connected" || voice === "active" ? "ok" : "warn") : ""}>{active ? "● " + stage : "已结束"}</Badge>
              <span className="cw-timer">{elapsed ? fmtDuration(elapsed) : "--:--"} / 10:00</span>
              {active ? (
                <>
                  <Btn onClick={onEnd} disabled={busy}>结束并生成回传</Btn>
                  <Btn kind="danger" onClick={onHangup} disabled={busy}>立即挂断</Btn>
                </>
              ) : (
                <Btn kind="pri" onClick={() => (location.href = "/consult?page=reports&id=" + current.id)}>查看回传报告 →</Btn>
              )}
            </div>
          </div>
        </Card>
        <div className="cw-call">
          <Card title={current.mode === "phone" ? "实时对话" : "对话"}>
            {current.mode === "voice" && active && <VoiceRoom id={current.id} ending={current.voice_state === "ending"} />}
            <div className="cw-transcript" ref={box}>
              {messages.length === 0 && <p className="cw-muted">{current.mode === "phone" ? (phone === "connected" ? "等待对方开口…" : "电话尚未接通。") : "还没有对话。"}</p>}
              {messages.map((m) => (
                <div key={m.id} className={"cw-msg " + (m.role === "assistant" ? "ai" : "")}>
                  <span className="cw-who">{m.role === "assistant" ? persona : inquiry ? "对方" : "你"}</span>
                  <p>{m.text}{m.interrupted && <small className="cw-muted">（被打断）</small>}</p>
                </div>
              ))}
            </div>
            {current.mode === "text" && active && (
              <div className="cw-compose">
                <textarea className="cw-textarea" rows={2} value={text} onChange={(e) => setText(e.target.value)} placeholder={inquiry ? "扮演供应商，输入对方说的话…" : "输入你想说的…"} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && text.trim()) { e.preventDefault(); onSend(text.trim()); setText(""); } }} />
                <Btn kind="pri" onClick={() => { if (text.trim()) { onSend(text.trim()); setText(""); } }} disabled={busy || !text.trim()}>发送</Btn>
              </div>
            )}
            {current.mode === "voice" && active && <Btn kind="quiet" onClick={onAbort}>异常时强制结束</Btn>}
          </Card>
          <Card title={<>清单进度 <span className="cw-muted">{done} / {progress.length || "—"}</span></>} className="cw-prog">
            <div className="cw-bar"><i style={{ width: progress.length ? (done / progress.length) * 100 + "%" : 0 }} /></div>
            {progress.length === 0 ? <p className="cw-muted">{inquiry ? "本通没有问题清单。" : "自由对话没有清单。"}</p> : progress.map((p) => (
              <div key={p.id} className={"cw-prog-it " + p.status}>
                <span className="cw-prog-st">{p.status === "answered" ? "✓" : p.status === "partial" ? "◐" : p.status === "skipped" ? "–" : "○"}</span>
                <div>
                  {p.id} {p.goal}
                  {p.evidence && <div className="cw-ev">对方：{p.evidence}</div>}
                </div>
              </div>
            ))}
            <p className="cw-muted" style={{ marginTop: 10 }}>进度由编排层每轮核对注入（flow.updated），不是模型自述。</p>
          </Card>
        </div>
        <details className="cw-fold">
          <summary>运行诊断与审计事件</summary>
          <Diagnostics id={current.id} closed={!active} />
        </details>
      </>
    </div>
  );
}
export type { DialPayload };
