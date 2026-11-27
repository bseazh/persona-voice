"use client";
import { Fragment, useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { CircleAlert, CircleCheck, Info, TriangleAlert } from "lucide-react";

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
export const uuid = () =>
  crypto.randomUUID
    ? crypto.randomUUID()
    : "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
        const n = (Math.random() * 16) | 0;
        return (c === "x" ? n : (n & 3) | 8).toString(16);
      });
export const cx = (...parts: Array<string | false | null | undefined>) => parts.filter(Boolean).join(" ");
/** 统一图标线宽：整套界面只用 1.75px 单线图标。 */
export const icon = (size: number) => ({ size, strokeWidth: 1.75 } as const);

// ===== 按钮 =====
export type BtnKind = "pri" | "sec" | "quiet" | "danger" | "link";
export const btnClass = (kind: BtnKind = "sec", size?: "sm" | "lg", extra?: string) =>
  cx("cw-btn", kind !== "sec" && "cw-btn-" + kind, size === "sm" && "cw-btn-sm", size === "lg" && "cw-btn-lg", extra);
export function Btn({ kind = "sec", size, icon: lead, className, children, ...rest }: {
  kind?: BtnKind; size?: "sm" | "lg"; icon?: ReactNode; children: ReactNode;
} & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button {...rest} type={rest.type || "button"} className={btnClass(kind, size, className)}>
      {lead}
      {children}
    </button>
  );
}

// ===== 标签 / 横幅 =====
export type Tone = "" | "ok" | "warn" | "err" | "acc" | "info" | "ink";
export function Badge({ children, tone = "", icon: lead }: { children: ReactNode; tone?: Tone; icon?: ReactNode }) {
  return <span className={cx("cw-badge", tone && "cw-badge-" + tone)}>{lead}{children}</span>;
}
export function Banner({ children, tone = "info" }: { children: ReactNode; tone?: "ok" | "warn" | "err" | "info" }) {
  const Icon = tone === "ok" ? CircleCheck : tone === "err" ? CircleAlert : tone === "warn" ? TriangleAlert : Info;
  return (
    <div className={"cw-banner cw-banner-" + tone} role={tone === "err" ? "alert" : "status"}>
      <Icon {...icon(16)} />
      <div className="cw-grow">{children}</div>
    </div>
  );
}

// ===== 面板 =====
export function Panel({ title, tools, children, foot, className }: {
  title?: ReactNode; tools?: ReactNode; children: ReactNode; foot?: ReactNode; className?: string;
}) {
  return (
    <section className={cx("cw-panel", className)}>
      {(title || tools) && (
        <div className="cw-panel-hd">
          {title ? <h2>{title}</h2> : <span />}
          {tools && <div className="cw-panel-tools">{tools}</div>}
        </div>
      )}
      {children}
      {foot && <div className="cw-panel-ft">{foot}</div>}
    </section>
  );
}
export function Body({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("cw-panel-bd", className)}>{children}</div>;
}

// ===== 表单 =====
export function Field({ label, required, found, hint, error, children }: {
  label: string; required?: boolean; found?: boolean; hint?: ReactNode; error?: string; children: ReactNode;
}) {
  return (
    <div className={cx("cw-field", error && "is-missing")}>
      <label>
        {label}
        {required && <em aria-hidden="true">*</em>}
        {found && <span className="cw-tagfound">已识别</span>}
      </label>
      {children}
      {error ? <div className="cw-hint err">{error}</div> : hint ? <div className="cw-hint">{hint}</div> : null}
    </div>
  );
}

// ===== 分段选择 =====
export function Segmented<T extends string>({ value, onChange, options, disabled }: {
  value: T; onChange: (v: T) => void; disabled?: boolean;
  options: { value: T; label: string; icon?: ReactNode }[];
}) {
  return (
    <div className="cw-seg" role="tablist">
      {options.map((o) => (
        <button key={o.value} role="tab" type="button" aria-selected={o.value === value} disabled={disabled}
          className={o.value === value ? "on" : ""} onClick={() => onChange(o.value)}>
          {o.icon}{o.label}
        </button>
      ))}
    </div>
  );
}

// ===== 键值 =====
export type KVItem = { k: string; v?: ReactNode | null; na?: string };
export function KV({ items, empty = "待确认", className }: { items: KVItem[]; empty?: string; className?: string }) {
  return (
    <dl className={cx("cw-kv", className)}>
      {items.map((it) => {
        const blank = it.v === undefined || it.v === null || (typeof it.v === "string" && !it.v.trim());
        return (
          <Fragment key={it.k}>
            <dt className="k">{it.k}</dt>
            <dd className={cx("v", blank && "na")}>{blank ? it.na ?? empty : it.v}</dd>
          </Fragment>
        );
      })}
    </dl>
  );
}
/** 按模板回传列把一行数据铺成键值对；没聊到的列显示为占位而不是消失。 */
export function kvFrom(cols: { key: string; label: string }[], row?: Record<string, string> | null): KVItem[] {
  return cols.map((c) => ({ k: c.label, v: row?.[c.key] }));
}
/** 三列并排的键值（产品行这类短字段用）。 */
export function KVGrid({ items, empty = "待确认" }: { items: KVItem[]; empty?: string }) {
  return (
    <div className="cw-kv-3">
      {items.map((it) => {
        const blank = it.v === undefined || it.v === null || (typeof it.v === "string" && !it.v.trim());
        return (
          <div key={it.k} className={blank ? "na" : undefined}>
            <span className="k">{it.k}</span>
            <span className="v">{blank ? it.na ?? empty : it.v}</span>
          </div>
        );
      })}
    </div>
  );
}

// ===== 页头：第几步、标题、一句说明、次要操作 =====
export const TOTAL_STEPS = 6;
export function PageHd({ step, title, lead, actions }: { step: number; title: ReactNode; lead?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="cw-page-hd">
      <div>
        <div className="cw-eyebrow">第 {step} 步 / 共 {TOTAL_STEPS} 步</div>
        <h1>{title}</h1>
        {lead ? <p className="cw-lead">{lead}</p> : null}
      </div>
      {actions ? <div className="cw-page-hd-actions">{actions}</div> : null}
    </div>
  );
}

// ===== 空状态 =====
export function Empty({ icon: lead, title, children, action }: { icon: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="cw-empty">
      {lead}
      <b>{title}</b>
      {children ? <p>{children}</p> : null}
      {action}
    </div>
  );
}

// ===== 表格 =====
export type Column<T> = { key: keyof T | string; label: string; className?: string; render?: (row: T) => ReactNode };
export function Table<T extends { id: string }>({ columns, rows, onRow, activeId, empty = "还没有记录。" }: {
  columns: Column<T>[]; rows: T[]; onRow?: (row: T) => void; activeId?: string | null; empty?: string;
}) {
  if (!rows.length) return <p className="cw-muted" style={{ padding: 18 }}>{empty}</p>;
  return (
    <div className="cw-table-wrap">
      <table className="cw-table">
        <thead>
          <tr>{columns.map((c) => <th key={String(c.key)}>{c.label}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className={cx(onRow && "cw-click", r.id === activeId && "on")} onClick={onRow ? () => onRow(r) : undefined}>
              {columns.map((c) => {
                const raw = (r as Record<string, unknown>)[String(c.key)];
                const text = typeof raw === "string" ? raw.trim() : "";
                return (
                  <td key={String(c.key)} className={cx(c.className, !text && !c.render && "na")}>
                    {c.render ? c.render(r) : text || "—"}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ===== 右侧设置面板 =====
export function Sheet({ open, onClose, title, tabs, tab, onTab, children, foot }: {
  open: boolean; onClose: () => void; title: ReactNode; tabs?: { id: string; label: string }[];
  tab?: string; onTab?: (id: string) => void; children: ReactNode; foot?: ReactNode;
}) {
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null; // 关闭即卸载：不存在「透明但仍拦截点击」的层
  return (
    <>
      <div className="cw-scrim" onClick={onClose} aria-hidden="true" />
      <aside className="cw-sheet" role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : "设置"}>
        <div className="cw-sheet-hd">
          <h2>{title}</h2>
          <button ref={closeRef} type="button" className="cw-btn cw-btn-quiet cw-btn-sm cw-btn-icon" onClick={onClose} aria-label="关闭设置">
            <svg {...icon(18)} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeLinecap="round"><path d="M18 6 6 18M6 6l12 12" /></svg>
          </button>
        </div>
        {tabs && (
          <div className="cw-sheet-tabs" role="tablist">
            {tabs.map((t) => (
              <button key={t.id} role="tab" type="button" aria-selected={t.id === tab} className={t.id === tab ? "on" : ""} onClick={() => onTab?.(t.id)}>{t.label}</button>
            ))}
          </div>
        )}
        <div className="cw-sheet-bd">{children}</div>
        {foot && <div className="cw-sheet-ft">{foot}</div>}
      </aside>
    </>
  );
}

export function useToggle(initial = false): [boolean, () => void] {
  const [v, setV] = useState(initial);
  return [v, () => setV((x) => !x)];
}
export const fmtTime = (iso?: string | null) => (iso ? new Date(iso).toLocaleString("zh-CN", { hour12: false }) : "—");
export const fmtClock = (iso?: string | null) => (iso ? new Date(iso).toLocaleTimeString("zh-CN", { hour12: false }) : "");
export const fmtDuration = (ms?: number | null) => {
  if (!ms && ms !== 0) return "—";
  const s = Math.round(ms / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
};
export const STATUS_LABEL: Record<string, string> = { active: "进行中", closed: "已结束", reported: "已回传" };
