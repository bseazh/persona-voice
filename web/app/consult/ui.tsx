"use client";
import { useState, type ReactNode } from "react";

export async function api(path: string, body?: unknown, method?: string) {
  const r = await fetch("/api/consult/" + path, {
    method: method || (body === undefined ? "GET" : "POST"),
    headers: body === undefined ? { "X-Consultation": "1" } : { "Content-Type": "application/json", "X-Consultation": "1" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const v = await r.json().catch(() => ({}));
  if (!r.ok) throw Error(v.error || "请求失败");
  return v;
}
export const uuid = () => (crypto.randomUUID ? crypto.randomUUID() : "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => { const n = (Math.random() * 16) | 0; return (c === "x" ? n : (n & 3) | 8).toString(16); }));

export function Btn({ children, kind = "", ...rest }: { children: ReactNode; kind?: "pri" | "danger" | "quiet" | "" } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button {...rest} className={"cw-btn " + (kind ? "cw-btn-" + kind : "")} disabled={rest.disabled}>
      {children}
    </button>
  );
}
export function Badge({ children, tone = "" }: { children: ReactNode; tone?: "ok" | "warn" | "err" | "acc" | "" }) {
  return <span className={"cw-badge" + (tone ? " cw-badge-" + tone : "")}>{children}</span>;
}
export function Card({ title, extra, children, className = "" }: { title?: ReactNode; extra?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={"cw-card " + className}>
      {(title || extra) && (
        <div className="cw-card-hd">
          <h2>{title}</h2>
          <div className="cw-row">{extra}</div>
        </div>
      )}
      {children}
    </section>
  );
}
export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <div className="cw-field">
      <label>{label}</label>
      <div>
        {children}
        {hint && <div className="cw-muted">{hint}</div>}
      </div>
    </div>
  );
}
export function Notice({ children, tone = "warn" }: { children: ReactNode; tone?: "warn" | "ok" | "err" }) {
  return <div className={"cw-notice cw-notice-" + tone}>{children}</div>;
}
export type Column = { key: string; label: string };
export function Table({ columns, rows, empty = "待确认" }: { columns: Column[]; rows: Record<string, unknown>[]; empty?: string }) {
  if (!rows.length) return <p className="cw-muted">本通电话没有聊到具体型号。</p>;
  return (
    <div className="cw-tscroll">
      <table className="cw-table">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key}>{c.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {columns.map((c) => {
                const v = r[c.key];
                return typeof v === "string" && v.trim() ? <td key={c.key}>{v}</td> : <td key={c.key} className="cw-na">{empty}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
export function Drawer({ open, onClose, title, footer, children }: { open: boolean; onClose: () => void; title: ReactNode; footer?: ReactNode; children: ReactNode }) {
  if (!open) return null;
  return (
    <>
      <div className="cw-mask" onClick={onClose} />
      <aside className="cw-drawer" role="dialog" aria-label={typeof title === "string" ? title : undefined}>
        <div className="cw-drawer-hd">
          <b>{title}</b>
          <Btn kind="quiet" onClick={onClose} aria-label="关闭">✕</Btn>
        </div>
        <div className="cw-drawer-bd">{children}</div>
        {footer && <div className="cw-drawer-ft">{footer}</div>}
      </aside>
    </>
  );
}
export function useToggle(initial = false): [boolean, () => void] {
  const [v, setV] = useState(initial);
  return [v, () => setV((x) => !x)];
}
export const fmtTime = (iso?: string | null) => (iso ? new Date(iso).toLocaleString("zh-CN", { hour12: false }) : "—");
export const fmtDuration = (ms?: number | null) => {
  if (!ms && ms !== 0) return "—";
  const s = Math.round(ms / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
};
export const STATUS_LABEL: Record<string, string> = { active: "进行中", closed: "已结束", reported: "已回传" };
