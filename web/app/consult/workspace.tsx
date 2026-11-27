"use client";
import "./workspace.css";
import { useCallback, useEffect, useState } from "react";
import { X } from "lucide-react";
import { Shell, type LineStatus, type StepState } from "./shell";
import { Settings, type SettingsTab } from "./settings";
import { StepFields, StepFill, StepOutline } from "./task-flow";
import { CallMonitor, CallStart, type SessionDetail } from "./call-step";
import { Pool } from "./pool";
import { Reports } from "./reports";
import { Banner, Btn, Field, Sheet, api, icon, uuid } from "./ui";
import { validateTask, type CallTemplate } from "@/lib/templates";
import type { Draft, DialPayload, Page, SessionSummary } from "./types";

type Me = { authenticated: boolean; llm: string; templates: CallTemplate[] };
const PAGES: Page[] = ["fill", "fields", "outline", "call", "pool", "report"];
/** 旧链接用的是 page=pool / page=reports，兼容进来。 */
const LEGACY: Record<string, Page> = { pool: "fill", reports: "report", call: "call", sessions: "pool" };
const EMPTY_DRAFT: Draft = { templateId: "", text: "", task: null, outline: null, outlineStale: false, touched: [] };

function readUrl() {
  if (typeof window === "undefined") return { page: "fill" as Page, id: null as string | null };
  const q = new URLSearchParams(location.search);
  const raw = q.get("step") || q.get("page") || "fill";
  return { page: (PAGES.includes(raw as Page) ? raw : LEGACY[raw] || "fill") as Page, id: q.get("id") };
}

export default function Workspace() {
  const [me, setMe] = useState<Me | null | "login">(null);
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [parsing, setParsing] = useState<0 | 1 | 2>(0);
  const [page, setPage] = useState<Page>(() => readUrl().page);
  const [currentId, setCurrentId] = useState<string | null>(() => readUrl().id);
  /** 发起通话后置位：第 4 步显示实时对话，直到用户主动离开这一步。 */
  const [inMonitor, setInMonitor] = useState(false);
  const [current, setCurrent] = useState<SessionDetail | null>(null);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [line, setLine] = useState<LineStatus | null>(null);
  const [settings, setSettings] = useState<{ open: boolean; tab: SettingsTab }>({ open: false, tab: "line" });
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveName, setSaveName] = useState("");
  const anyActive = sessions.some((s) => s.status === "active");

  const loadMe = useCallback(async () => {
    const m = (await api("me")) as Me;
    setMe(m);
    setDraft((d) => (d.templateId ? d : { ...d, templateId: (m.templates.find((t) => t.kind === "inquiry") || {}).id || "" }));
  }, []);
  const load = useCallback(async () => {
    try { setSessions(await api("sessions")); } catch { /* 未登录或网络抖动，下一轮再试 */ }
  }, []);
  useEffect(() => { loadMe().catch(() => setMe("login")); }, [loadMe]);
  // 线路轮询只在登录后启动：未登录时打 line 接口会刷 401。
  useEffect(() => {
    if (!me || me === "login") return;
    const poll = () => api("line").then(setLine).catch(() => {});
    void poll();
    const t = setInterval(poll, 10000);
    return () => clearInterval(t);
  }, [me]);
  useEffect(() => { if (me && me !== "login") void load(); }, [me, load]);
  useEffect(() => {
    if (!me || me === "login") return;
    const t = setInterval(load, anyActive ? 3000 : 15000);
    return () => clearInterval(t);
  }, [me, anyActive, load]);
  useEffect(() => {
    if (!currentId) { setCurrent(null); return; }
    let stop = false;
    async function read() {
      try { const c = await api("session?id=" + currentId); if (!stop) setCurrent(c); } catch { /* 下一轮重试 */ }
    }
    void read();
    const t = setInterval(read, current?.status === "active" ? 4000 : 12000);
    return () => { stop = true; clearInterval(t); };
  }, [currentId, current?.status]);
  useEffect(() => {
    if (!notice) return;
    const t = setTimeout(() => setNotice(""), 6000);
    return () => clearTimeout(t);
  }, [notice]);

  const templates = me && me !== "login" ? me.templates : [];
  const tpl = templates.find((t) => t.id === draft.templateId) || templates.find((t) => t.kind === "inquiry");
  const patch = (p: Partial<Draft>) => setDraft((d) => ({ ...d, ...p }));

  function nav(p: Page, id?: string | null) {
    setPage(p);
    if (p !== "call") setInMonitor(false);
    if (id !== undefined) setCurrentId(id);
    const q = new URLSearchParams({ step: p });
    const cid = id !== undefined ? id : currentId;
    if (cid && (p === "call" || p === "report")) q.set("id", cid);
    history.replaceState(null, "", "/consult?" + q.toString());
    document.getElementById("cw-main")?.scrollTo({ top: 0 });
  }
  async function login() {
    setBusy(true); setError("");
    try { await api("login", { password }); await loadMe(); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function logout() { await api("logout", {}); setMe("login"); setSessions([]); setLine(null); setDraft(EMPTY_DRAFT); }

  // ---- 第 1 步：解析 ----
  async function parseDraft() {
    if (!tpl || !draft.text.trim() || parsing) return;
    setParsing(1); setError("");
    try {
      const r = await api("task-parse", { text: draft.text, template: tpl.id });
      patch({ task: r.task, outline: null, outlineStale: false, touched: [] });
      nav("fields");
      setParsing(2);
      const o = await api("outline-generate", { template: tpl.id, task: r.task }).catch(() => null);
      patch({ outline: o?.outline || tpl.outline || null });
      if (!o) setNotice("问题清单这次没生成出来：可以在第 3 步点「重新生成」，或直接用模板默认清单。");
    } catch (e) {
      const m = (e as Error).message;
      setError(m.includes("公司名") ? "这段话里没认出公司名。请写明打给哪家公司，例如「打给华辰传动，张工 139…」。" : m);
    } finally { setParsing(0); }
  }
  async function regenerateOutline() {
    if (!tpl || !draft.task || parsing) return;
    setParsing(2); setError("");
    try { const o = await api("outline-generate", { template: tpl.id, task: draft.task }); patch({ outline: o.outline, outlineStale: false }); }
    catch (e) { setError((e as Error).message); }
    finally { setParsing(0); }
  }
  async function confirmSave() {
    if (!tpl || !draft.outline) return;
    setBusy(true);
    try {
      await api("templates/save", { base: tpl.id, name: saveName, outline: draft.outline, persona: { name: tpl.persona.name } });
      setSaveOpen(false);
      setNotice(`已存为模板「${saveName.trim()}」：下次在第 1 步的「使用模板」里能选到。`);
      await loadMe();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  // ---- 第 4 步：发起 ----
  async function dial(p: DialPayload) {
    setBusy(true); setError("");
    try {
      const base = { template: p.template, task: p.task, outline: p.outline || undefined, voiceRoute: p.voiceRoute, title: p.title };
      const r = p.mode === "phone"
        ? await api("phone-dial", { ...base, number: p.number, consent: true, sim: 2, requestId: uuid() })
        : await api("create", { ...base, mode: p.mode, consent: true });
      setCurrent(null);
      setInMonitor(true);
      nav("call", r.id);
      void load();
      // 文字演练：建好会话后让 AI 先开口（自我介绍 + 核实身份），用户接着扮演供应商。
      if (p.mode === "text") void api("turn", { id: r.id, text: null, requestId: uuid() }).catch((e) => setError((e as Error).message));
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function end() {
    if (!current) return;
    setBusy(true);
    try {
      // 文字演练走对话接口让 AI 说结束语并收尾；电话和语音演练走语音结束指令。
      if (current.mode === "text") await api("turn", { id: current.id, text: null, requestId: uuid(), finish: true });
      else await api("voice-end", { id: current.id });
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function hangup() {
    if (!current) return;
    if (!confirm(current.mode === "phone" ? "立即挂断？结束语可能来不及说完。" : "强制结束并归档？")) return;
    setBusy(true);
    try { await api(current.mode === "phone" ? "phone-hangup" : "voice-abort", { id: current.id }); } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function send(text: string) {
    if (!current) return;
    setBusy(true);
    try { await api("turn", { id: current.id, text, requestId: uuid() }); } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  function openSession(id: string) {
    if (sessions.find((x) => x.id === id)?.status === "active") { setInMonitor(true); nav("call", id); return; }
    nav("report", id);
  }

  if (me === null) return (
    <div className="cw cw-login-wrap">
      <div className="cw-brand"><span className="cw-brand-mark" aria-hidden="true">询价</span><span className="cw-brand-text"><b>PERSONA</b><small>正在打开工作台…</small></span></div>
    </div>
  );
  if (me === "login") return (
    <div className="cw cw-login-wrap">
      <form className="cw-login" onSubmit={(e) => { e.preventDefault(); void login(); }}>
        <div className="cw-brand">
          <span className="cw-brand-mark" aria-hidden="true">询价</span>
          <span className="cw-brand-text"><b>PERSONA</b><small>AI 询价电话工作台</small></span>
        </div>
        <h1>登录工作台</h1>
        <p>贴一段采购任务，AI 按清单打电话，留下逐字稿和回传。</p>
        {error && <Banner tone="err">{error}</Banner>}
        <Field label="管理员密码">
          <input className="cw-input" type="password" value={password} autoComplete="current-password" autoFocus
            onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <Btn type="submit" kind="pri" size="lg" disabled={busy || !password}>{busy ? "正在登录…" : "登录"}</Btn>
        <p className="cw-login-foot">内部使用 · 通话文字只保存在自己的服务器</p>
      </form>
    </div>
  );

  // ---- 流程导航的状态：已完成 / 当前 / 可进入 / 未解锁 ----
  const task = draft.task;
  const taskOk = !!task && !!tpl && validateTask(task, tpl, { requirePhone: false }).every((e) => e.includes("电话"));
  const showMonitor = inMonitor && !!currentId;
  const done: Record<Page, boolean> = {
    fill: !!task, fields: taskOk, outline: !!draft.outline && !draft.outlineStale,
    call: showMonitor && !!current && current.status !== "active", pool: false, report: false,
  };
  const locked: Record<Page, boolean> = { fill: false, fields: !task, outline: !task, call: !task && !currentId, pool: false, report: false };
  const stepState = Object.fromEntries(PAGES.map((p) => [p, p === page ? "current" : locked[p] ? "locked" : done[p] ? "done" : "open"])) as Record<Page, StepState>;
  const reportCount = sessions.filter((s) => s.kind === "inquiry" && s.status !== "active").length;
  const stepBadge = (p: Page) =>
    p === "report" && reportCount ? <span className="cw-badge">{reportCount}</span>
    : p === "call" && showMonitor && current?.status === "active" ? <span className="cw-badge cw-badge-warn">通话中</span> : null;
  const railTask = showMonitor && current
    ? { company: current.title, detail: current.mode === "phone" ? `电话拨打 ${current.phone_number || ""}` : current.mode === "voice" ? "语音演练" : "文字演练",
        step: current.status === "active" ? "通话进行中" : "通话已结束" }
    : task
    ? { company: task.company, detail: `${task.category || tpl?.scenario?.categoryFallback || "品类待定"}${task.phone ? " · " + task.phone.replace(/^(\d{3})\d{4}(\d{4})$/, "$1****$2") : " · 没有号码"}`,
        step: draft.outlineStale ? "字段改过，清单待重新生成" : draft.outline ? `问题清单 ${draft.outline.questions.length} 题，可以拨打` : parsing ? "正在生成问题清单" : "字段已解析" }
    : null;
  const openSettings = (tab?: string) => setSettings({ open: true, tab: (tab as SettingsTab) || "line" });

  return (
    <Shell onNav={(p) => nav(p, p === "call" ? currentId : null)} stepState={stepState} stepBadge={stepBadge}
      line={line} llm={me.llm} templateTitle={tpl?.title || "—"} task={railTask} onSettings={openSettings} onLogout={logout}>
      {page === "fill" && <StepFill templates={templates} draft={draft} onDraft={patch} onParse={() => void parseDraft()} parsing={parsing} />}
      {page === "fields" && (
        <StepFields templates={templates} draft={draft} onDraft={patch} parsing={parsing}
          onBack={() => nav("fill")} onNext={() => nav("outline")} onReparse={() => void parseDraft()} onRegenerate={() => void regenerateOutline()} />
      )}
      {page === "outline" && (
        <StepOutline templates={templates} draft={draft} onDraft={patch} parsing={parsing}
          onBack={() => nav("fields")} onDial={() => nav("call")} onRegenerate={() => void regenerateOutline()}
          onSaveTemplate={() => { setSaveName(`${task?.category || "询价"} · 自定义清单`); setSaveOpen(true); }} />
      )}
      {page === "call" && (showMonitor
        ? (current
          ? <CallMonitor current={current} busy={busy} onEnd={() => void end()} onHangup={() => void hangup()} onSend={(t) => void send(t)} onReport={(id) => nav("report", id || currentId)} />
          : <div className="cw-page"><div className="cw-skel" style={{ height: 120 }} /></div>)
        : <CallStart draft={draft} templates={templates} line={line} busy={busy} onStart={(p) => void dial(p)} onBack={() => nav("outline")} />)}
      {page === "pool" && <Pool sessions={sessions} onOpen={openSession} />}
      {page === "report" && <Reports sessions={sessions} selected={currentId} onSelect={(id) => nav("report", id)} onRefresh={load} />}
      <Settings open={settings.open} tab={settings.tab} onTab={(t) => setSettings({ open: true, tab: t })} onClose={() => setSettings((s) => ({ ...s, open: false }))}
        line={line} llm={me.llm} templates={templates} onSaved={load} />
      <Sheet open={saveOpen} onClose={() => setSaveOpen(false)} title="存为模板"
        foot={<><Btn kind="quiet" onClick={() => setSaveOpen(false)}>取消</Btn><Btn kind="pri" onClick={() => void confirmSave()} disabled={busy || !saveName.trim()}>保存模板</Btn></>}>
        <Field label="模板名称" hint="同品类的任务可以复用这份清单；步骤、口径、红线沿用当前模板">
          <input className="cw-input" value={saveName} maxLength={30} autoFocus onChange={(e) => setSaveName(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && saveName.trim()) void confirmSave(); }} />
        </Field>
      </Sheet>

      {(error || notice) && (
        <div className="cw-toast" role={error ? "alert" : "status"} onClick={() => { setError(""); setNotice(""); }}>
          <Banner tone={error ? "err" : "ok"}>{error || notice}</Banner>
          <button type="button" className="cw-btn cw-btn-quiet cw-btn-sm cw-btn-icon" aria-label="关闭提示"><X {...icon(16)} /></button>
        </div>
      )}
    </Shell>
  );
}
