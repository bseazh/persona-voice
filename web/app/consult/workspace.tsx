"use client";
import "./workspace.css";
import { useCallback, useEffect, useState } from "react";
import { Shell, type LineStatus, type Page } from "./shell";
import { SettingsDrawer } from "./settings-drawer";
import { TaskPool, type DialPayload, type SessionSummary } from "./task-pool";
import { CallMonitor, type SessionDetail } from "./call-monitor";
import { Reports } from "./reports";
import { api, uuid } from "./ui";
import type { CallTemplate } from "@/lib/templates";

type Me = { authenticated: boolean; llm: string; templates: CallTemplate[] };

export default function Workspace() {
  const [me, setMe] = useState<Me | null | "login">(null);
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [page, setPage] = useState<Page>(() => (typeof window === "undefined" ? "pool" : ((new URLSearchParams(location.search).get("page") as Page) || "pool")));
  const [currentId, setCurrentId] = useState<string | null>(() => (typeof window === "undefined" ? null : new URLSearchParams(location.search).get("id")));
  const [reportId, setReportId] = useState<string | null>(null);
  const [current, setCurrent] = useState<SessionDetail | null>(null);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [line, setLine] = useState<LineStatus | null>(null);
  const [settings, setSettings] = useState(false);
  const anyActive = sessions.some((s) => s.status === "active");

  const load = useCallback(async () => {
    try { setSessions(await api("sessions")); } catch { /* 未登录或网络抖动，下一轮再试 */ }
  }, []);
  useEffect(() => {
    api("me").then(setMe).catch(() => setMe("login"));
  }, []);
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
      try { const c = await api("session?id=" + currentId); if (!stop) setCurrent(c); } catch { /* retry */ }
    }
    void read();
    const t = setInterval(read, current?.status === "active" ? 4000 : 12000);
    return () => { stop = true; clearInterval(t); };
  }, [currentId, current?.status]);

  const nav = (p: Page, id?: string | null) => {
    setPage(p);
    if (id !== undefined) { setCurrentId(id); history.replaceState(null, "", "/consult?page=" + p + (id ? "&id=" + id : "")); }
  };
  async function login() {
    setBusy(true); setError("");
    try { await api("login", { password }); setMe(await api("me")); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function logout() { await api("logout", {}); setMe("login"); }
  async function dial(p: DialPayload) {
    setBusy(true); setError("");
    try {
      const base = { template: p.template, task: p.task, outline: p.outline || undefined, voiceRoute: p.voiceRoute, title: p.title };
      const r = p.mode === "phone"
        ? await api("phone-dial", { ...base, number: p.number, consent: true, sim: 2, requestId: uuid() })
        : await api("create", { ...base, mode: p.mode, consent: true });
      setCurrent(null);
      nav("call", r.id);
      await load();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function end() {
    if (!current) return;
    setBusy(true);
    try { await api("voice-end", { id: current.id }); } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  async function hangup() {
    if (!current) return;
    if (!confirm(current.mode === "phone" ? "立即挂断？结束语可能无法播放。" : "强制结束并归档？")) return;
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
  const openSession = (id: string) => {
    const s = sessions.find((x) => x.id === id);
    if (s?.status === "active") { nav("call", id); return; }
    setReportId(id);
    nav("reports", id);
  };

  if (me === "login" || me === null) return (
    <div className="cw cw-login-wrap">
      <form className="cw-login" onSubmit={(e) => { e.preventDefault(); void login(); }}>
        <div className="cw-brand">PERSONA<small>询价工作台</small></div>
        <h1>登录</h1>
        {error && <p role="alert" className="cw-error">{error}</p>}
        <input className="cw-input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="管理员密码" autoFocus />
        <button className="cw-btn cw-btn-pri" disabled={busy || !password}>{busy ? "登录中…" : "登录"}</button>
      </form>
    </div>
  );
  const templates = me.templates || [];
  const defaultTpl = templates.find((t) => t.kind === "inquiry");
  const counts = { pool: sessions.filter((s) => s.kind === "inquiry").length, reports: sessions.filter((s) => s.status !== "active").length };
  return (
    <Shell page={page} onNav={(p) => nav(p, p === "call" ? currentId : null)} line={line} llm={me.llm} templateTitle={defaultTpl?.title || "—"} counts={counts} onSettings={() => setSettings(true)} onLogout={logout}>
      {error && <p role="alert" className="cw-error" onClick={() => setError("")}>{error}</p>}
      {page === "pool" && <TaskPool templates={templates} recent={sessions} busy={busy} onDial={dial} onOpen={openSession} />}
      {page === "call" && <CallMonitor current={current} busy={busy} onEnd={end} onHangup={hangup} onSend={send} onAbort={hangup} />}
      {page === "reports" && <Reports sessions={sessions} selected={reportId || currentId} onSelect={(id) => { setReportId(id); nav("reports", id); }} onRefresh={load} />}
      <SettingsDrawer open={settings} onClose={() => setSettings(false)} line={line} llm={me.llm} templates={templates} onSaved={load} />
    </Shell>
  );
}
