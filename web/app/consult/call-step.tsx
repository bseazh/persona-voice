"use client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  ArrowLeft, ArrowRight, Check, Circle, CircleAlert, CircleCheck, CircleDot, Keyboard, ListChecks, Mic, Minus, Phone, PhoneOff, Send, ShieldCheck,
} from "lucide-react";
import { api, Badge, Banner, Body, Btn, Empty, KV, PageHd, Panel, Segmented, fmtDuration, icon } from "./ui";
import { phoneRule, type CallTemplate, type TaskCard } from "@/lib/templates";
import type { OutlineProgress, QuestionOutline } from "@/lib/outline";
import type { DialPayload, Draft, Mode, Route } from "./types";
import VoiceRoom from "./voice-room";
import Diagnostics from "./diagnostics";
import { CHECK_LABEL, STEP_NO, type LineStatus } from "./shell";

const ROUTES: { value: Route; label: string; desc: string }[] = [
  { value: "pipeline-minimax", label: "MiniMax 流式语音", desc: "逐句合成，可以直接开口打断；moss 音色" },
  { value: "qwen-realtime", label: "Qwen 全双工", desc: "听和说一体，接话最快；克隆音色" },
];
const MODES: { value: Mode; label: string; icon: ReactNode; start: string }[] = [
  { value: "phone", label: "电话拨打", icon: <Phone {...icon(16)} />, start: "开始拨打" },
  { value: "voice", label: "语音演练", icon: <Mic {...icon(16)} />, start: "开始语音演练" },
  { value: "text", label: "文字演练", icon: <Keyboard {...icon(16)} />, start: "开始文字演练" },
];
const MODE_NOTE: Record<Mode, string> = {
  phone: "通过网关手机真实呼出，对方手机会响，来电显示为 SIM 卡号码。单通最长 10 分钟，剩 40 秒自动收尾。",
  voice: "不打电话：你扮演供应商开口说话，AI 用麦克风和你对话。用来先听音色、试流程。",
  text: "不打电话：你扮演供应商打字输入，AI 文字回复。最快走通一遍完整流程。",
};

// ===== 第 4 步（拨打前）：确认怎么打 =====
export function CallStart({ draft, templates, line, busy, onStart, onBack }: {
  draft: Draft; templates: CallTemplate[]; line: LineStatus | null; busy: boolean;
  onStart: (p: DialPayload) => void; onBack: () => void;
}) {
  const [mode, setMode] = useState<Mode>("phone");
  const [route, setRoute] = useState<Route>("pipeline-minimax");
  const [consent, setConsent] = useState(false);
  const tpl = templates.find((t) => t.id === draft.templateId);
  const task = draft.task;
  if (!tpl || !task) return (
    <div className="cw-page">
      <Empty icon={<Phone {...icon(32)} />} title="还没有准备好的任务"
        action={<Btn onClick={onBack}><ArrowLeft {...icon(16)} />回到第 1 步填写任务</Btn>}>
        拨打要用第 1–3 步准备好的任务卡和问题清单。先贴一段任务描述并解析。
      </Empty>
    </div>
  );
  const outline = draft.outline;
  // 号码格式跟模板走：采购询价只收手机号；工作站租赁还收座机和 400。
  // 这里只管格式；号码能不能拨出去，还取决于拨号控制台、拨号计划和网关 App 各自的放行名单。
  const phone = phoneRule(tpl);
  const phoneOk = phone.test(task.phone || "");
  const lineReady = !!line?.dial_enabled;
  const cur = MODES.find((m) => m.value === mode)!;
  const reasons: string[] = [];
  if (mode === "phone") {
    if (!phoneOk) reasons.push(`这个任务没有有效的号码（${phone.error}）：真实拨打需要先回第 2 步补上。`);
    else if (!lineReady) reasons.push("线路还没就绪（见下方检查项）。可以先做文字演练，把流程走通。");
    else if (!consent) reasons.push("勾选授权后才会真的拨出去。");
  }
  const canStart = reasons.length === 0 && !busy;
  const start = () => {
    if (!canStart) return;
    onStart({ mode, template: tpl.id, task, outline: outline || undefined, number: task.phone, voiceRoute: route,
      title: `${task.company} · ${task.category || tpl.scenario?.categoryFallback || "品类待定"}` });
  }
  return (
    <div className="cw-page">
      <PageHd step={STEP_NO.call} title="确认一下，然后开打"
        lead="选一种方式。真实拨打会打给对方；两种演练都不打出去，用来先走通流程、听音色、试问答。"
        actions={<Btn kind="quiet" onClick={onBack}><ArrowLeft {...icon(16)} />上一步</Btn>} />
      <div className="cw-cols">
        <div className="cw-stack">
          <Panel title="这通电话">
            <Body>
              <KV items={[
                { k: "打给", v: task.company },
                { k: "联系人", v: task.contact, na: "未提供，通话开场核实" },
                { k: "电话", v: <span className="cw-mono">{task.phone}</span>, na: "没有号码" },
                { k: "品类", v: task.category, na: "未指定，开场先问主营" },
                { k: "首问", v: task.first_question },
                { k: "问题清单", v: outline ? `${outline.questions.length} 题` : "", na: "还没生成" },
              ]} />
            </Body>
          </Panel>

          <Panel title="怎么打">
            <Body>
              <div className="cw-field">
                <label>方式</label>
                <Segmented value={mode} onChange={setMode} options={MODES.map((m) => ({ value: m.value, label: m.label, icon: m.icon }))} disabled={busy} />
                <div className="cw-hint">{MODE_NOTE[mode]}</div>
              </div>
              <div className="cw-field" style={{ marginTop: 18 }}>
                <label>语音路线</label>
                <div className="cw-row" style={{ alignItems: "stretch" }}>
                  {ROUTES.map((r) => (
                    <label key={r.value} className="cw-radio-card" style={{ flex: "1 1 260px" }}>
                      <input type="radio" name="route" value={r.value} checked={route === r.value} onChange={() => setRoute(r.value)} disabled={busy} />
                      <span><b>{r.label}</b><small>{r.desc}</small></span>
                    </label>
                  ))}
                </div>
              </div>

              {mode === "phone" && (
                <>
                  <div className="cw-field" style={{ marginTop: 18 }}>
                    <label>线路检查</label>
                    <ul className="cw-ready">
                      {(line?.checks || []).map((c) => (
                        <li key={c.id} className={c.ok ? "ok" : "bad"}>
                          {c.ok ? <CircleCheck {...icon(17)} /> : <CircleAlert {...icon(17)} />}
                          <span><b>{CHECK_LABEL[c.id] || c.label}</b>{!c.ok && c.detail && <small>{c.detail}</small>}</span>
                          <Badge tone={c.ok ? "ok" : "err"}>{c.ok ? "正常" : "未就绪"}</Badge>
                        </li>
                      ))}
                      {!line && <li><Circle {...icon(17)} /><span>正在读取线路状态…</span></li>}
                    </ul>
                  </div>
                  <div className="cw-field" style={{ marginTop: 18 }}>
                    <label>授权</label>
                    {phoneOk ? (
                      <label className="cw-check">
                        <input type="checkbox" checked={consent} disabled={busy} onChange={(e) => setConsent(e.target.checked)} />
                        我确认现在拨打 {task.phone}（真实呼出，对方手机会接到电话）
                      </label>
                    ) : <Banner tone="err">没有有效的 11 位手机号。回第 2 步补上号码，或改用演练。</Banner>}
                  </div>
                </>
              )}
            </Body>
            <div className="cw-panel-ft">
              <div className="cw-page-ft-notes">
                {reasons.map((r) => <span key={r} className="cw-err-text">{r}</span>)}
                {!reasons.length && <span>{mode === "phone" ? "拨通后转到实时对话页，左边逐句转写，右边清单进度。" : "演练同样会走完整的清单流程，结束后生成回传。"}</span>}
              </div>
              <Btn kind="pri" size="lg" onClick={start} disabled={!canStart}>{cur.icon}{busy ? "正在发起…" : cur.start}</Btn>
            </div>
          </Panel>
        </div>

        <div className="cw-stack cw-aside">
          <Panel>
            <div className="cw-aside-title"><ListChecks {...icon(16)} />清单预览</div>
            {!outline ? <Body><p className="cw-muted">清单还没生成。</p></Body> : (
              <ul>
                {outline.questions.map((q, i) => (
                  <li key={q.id + i} className="cw-redline">
                    <span className="cw-mono" style={{ marginTop: 3 }}>{String(i + 1).padStart(2, "0")}</span>
                    <div><b style={{ fontWeight: i === 0 || i === outline.questions.length - 1 ? 600 : 500 }}>{q.goal}</b></div>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <Panel>
            <div className="cw-aside-title"><ShieldCheck {...icon(16)} />通话红线</div>
            <Body><p style={{ fontSize: 13.5, lineHeight: 1.65, color: "var(--ink-2)" }}>
              {tpl.redlines.length} 条。AI 只提问、记录、要资料；不报价、不承诺、不说预算。对方问预算或催着答应，一律「跟项目组核对后答复」。第 3 步可看全部。
            </p></Body>
          </Panel>
        </div>
      </div>
    </div>
  );
}

// ===== 第 4 步（通话中 / 结束后）：实时对话与清单进度 =====
export type Message = { id: string; role: string; text: string; created_at: string; interrupted?: boolean };
export type SessionDetail = {
  id: string; title: string; status: string; mode: Mode | string; voice_state?: string | null; phone_state?: string | null;
  created_at: string; ended_at?: string | null; duration_ms?: number | null; report_status: string; report?: unknown;
  template: Partial<CallTemplate> & { task?: TaskCard; outline?: QuestionOutline };
  outline_progress?: OutlineProgress[];
  messages?: Message[];
  persona?: string;
  phone_number?: string | null;
};
const PHONE_LABEL: Record<string, string> = { submitting: "提交拨号", queued: "排队中", dialing: "呼叫中", connected: "已接通", uncertain: "拨号待确认", ended: "已结束", failed: "未接通" };
const VOICE_LABEL: Record<string, string> = { ready: "等待连接麦克风", connecting: "连接中", active: "通话中", ending: "正在结束", ended: "已结束" };
const PROG_ICON: Record<string, ReactNode> = {
  answered: <CircleCheck {...icon(18)} />, partial: <CircleDot {...icon(18)} />, pending: <Circle {...icon(18)} />, skipped: <Minus {...icon(18)} />,
};
const PROG_LABEL: Record<string, string> = { answered: "已答", partial: "答了一部分", pending: "还没问", skipped: "拒答或跳过" };

export function CallMonitor({ current, busy, onEnd, onHangup, onSend, onReport }: {
  current: SessionDetail | null; busy: boolean; onEnd: () => void; onHangup: () => void; onSend: (text: string) => void; onReport: (id: string) => void;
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
          api("events?id=" + id) as Promise<{ kind: string; payload: Record<string, unknown>; created_at: string }[]>,
        ]);
        if (!stop) { setMessages(m || []); setEvents(e || []); }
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
  const talking = active && (phone === "connected" || voice === "active" || current?.mode === "text");
  const stage = current?.mode === "phone" ? PHONE_LABEL[phone || current.phone_state || ""] || "准备拨号" : VOICE_LABEL[voice || current?.voice_state || ""] || "准备中";
  const modeLabel = current?.mode === "phone" ? `电话拨打 ${current.phone_number || ""}` : current?.mode === "voice" ? "语音演练" : "文字演练";

  if (!current) return (
    <div className="cw-page">
      <Empty icon={<PhoneOff {...icon(32)} />} title="现在没有进行中的通话">
        发起电话或演练后，实时对话和清单进度会显示在这里。
      </Empty>
    </div>
  );
  return (
    <div className="cw-page">
      <div className="cw-live-hd">
        <div className="cw-live-title">
          <span className={"cw-live-dot" + (talking ? " pulse" : "")} aria-hidden="true" />
          <div>
            <h1>{current.title}</h1>
            <p className="cw-muted" style={{ marginTop: 2 }}>{modeLabel} · {persona}{tpl?.task?.category ? ` · ${tpl.task.category}` : ""}</p>
          </div>
        </div>
        <div className="cw-row">
          <Badge tone={active ? (talking ? "ok" : "warn") : ""}>{active ? stage : "已结束"}</Badge>
          <span className="cw-timer">{elapsed ? fmtDuration(elapsed) : "--:--"}<small> / 10:00</small></span>
          {active ? (
            <>
              <Btn onClick={onEnd} disabled={busy}><Check {...icon(16)} />结束并生成回传</Btn>
              <Btn kind="danger" onClick={onHangup} disabled={busy}><PhoneOff {...icon(16)} />立即挂断</Btn>
            </>
          ) : (
            <Btn kind="pri" onClick={() => onReport(current.id)}>查看回传报告<ArrowRight {...icon(16)} /></Btn>
          )}
        </div>
      </div>

      <div className="cw-live">
        <Panel title={active ? "实时对话" : "对话记录"}>
          {current.mode === "voice" && active && (
            <div style={{ padding: "16px 22px 0" }}><VoiceRoom id={current.id} ending={current.voice_state === "ending"} /></div>
          )}
          <div className="cw-transcript" ref={box}>
            {messages.length === 0 && (
              <p className="cw-muted" style={{ margin: "auto" }}>
                {current.mode === "phone" ? (phone === "connected" ? "已接通，等对方开口…" : "电话还没接通。") : current.mode === "text" ? "AI 会先开口核实身份；你扮演供应商，在下面输入对方说的话。" : "还没有对话。"}
              </p>
            )}
            {messages.map((m) => {
              const ai = m.role === "assistant";
              return (
                <div key={m.id} className={ai ? "cw-msg ai" : "cw-msg them"}>
                  <div className="cw-msg-who"><b>{ai ? persona : inquiry ? "对方" : "你"}</b><time>{new Date(m.created_at).toLocaleTimeString("zh-CN", { hour12: false })}</time></div>
                  <div className="cw-msg-bubble">{m.text}{m.interrupted && <span className="cw-muted">（这句被打断，没说完）</span>}</div>
                </div>
              );
            })}
          </div>
          {current.mode === "text" && active && (
            <div className="cw-panel-ft" style={{ background: "transparent" }}>
              <textarea className="cw-textarea cw-grow" rows={2} value={text} aria-label="输入对方说的话"
                placeholder={inquiry ? "你扮演供应商，输入对方说的话；回车发送" : "输入你想说的话；回车发送"}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && text.trim()) { e.preventDefault(); onSend(text.trim()); setText(""); } }} />
              <Btn kind="pri" onClick={() => { if (text.trim()) { onSend(text.trim()); setText(""); } }} disabled={busy || !text.trim()}><Send {...icon(16)} />发送</Btn>
            </div>
          )}
        </Panel>

        <Panel title={<>清单进度<span className="cw-muted">{done} / {progress.length || "—"}</span></>} className="cw-prog">
          <Body>
            <div className="cw-bar"><i style={{ transform: progress.length ? `scaleX(${done / progress.length})` : "scaleX(0)" }} /></div>
            {progress.length === 0 ? <p className="cw-muted">{inquiry ? "这通电话没有问题清单。" : "自由对话没有清单。"}</p> : (
              <div className="cw-prog-list">
                {progress.map((p) => (
                  <div key={p.id} className={"cw-prog-it " + p.status}>
                    {PROG_ICON[p.status] || PROG_ICON.pending}
                    <div>
                      <div className="cw-prog-goal"><b>{p.id}</b>{p.goal}<span className="cw-muted"> · {PROG_LABEL[p.status] || p.status}</span></div>
                      {p.evidence && <div className="cw-ev">对方原话：{p.evidence}</div>}
                    </div>
                  </div>
                ))}
              </div>
            )}
            <p className="cw-hint" style={{ marginTop: 12 }}>每一题的判定来自后台逐轮核对对方原话，不是 AI 自己说的。</p>
          </Body>
        </Panel>
      </div>

      <details className="cw-fold" style={{ marginTop: 18 }}>
        <summary>运行诊断（维护用）</summary>
        <div className="cw-fold-bd"><Diagnostics id={current.id} closed={!active} /></div>
      </details>
    </div>
  );
}
