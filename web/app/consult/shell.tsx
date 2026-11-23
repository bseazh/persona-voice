"use client";
import type { ReactNode } from "react";

export type LineStatus = {
  online?: boolean;
  busy?: boolean;
  status_available?: boolean;
  sim?: number | string;
  caller?: string;
  numbers?: string[];
  max_seconds?: number;
  dial_enabled?: boolean;
  reason?: string;
  checks?: { id: string; label: string; ok: boolean; detail: string }[];
  checked_at?: string;
};
export type Page = "pool" | "call" | "reports";

export function Shell({
  page, onNav, line, llm, templateTitle, counts, onSettings, onLogout, children,
}: {
  page: Page;
  onNav: (p: Page) => void;
  line: LineStatus | null;
  llm: string;
  templateTitle: string;
  counts: { pool: number; reports: number };
  onSettings: () => void;
  onLogout: () => void;
  children: ReactNode;
}) {
  const agent = line?.checks?.find((c) => c.id === "agent")?.ok;
  const mask = (n?: string) => (n ? n.replace(/^(\d{3})\d{4}(\d{4})$/, "$1****$2") : "—");
  return (
    <div className="cw cw-shell">
      <header className="cw-top">
        <div className="cw-brand">
          PERSONA<small>询价工作台</small>
        </div>
        <div className="cw-pills">
          <span className={"cw-pill " + (line?.online ? "ok" : line ? "err" : "")}>
            <i />{line ? (line.online ? "网关在线" : "网关离线") : "检查中"}
          </span>
          <span className="cw-pill">
            <i />SIM {line?.sim ?? "—"} · {mask(line?.caller)}
          </span>
          <span className={"cw-pill " + (line?.busy ? "warn" : "ok")}>
            <i />{line?.busy ? "线路占用" : "线路空闲"}
          </span>
          <span className={"cw-pill " + (agent ? "ok" : "err")}>
            <i />{agent ? "Agent 运行" : "Agent 异常"}
          </span>
        </div>
        <div className="cw-top-right">
          <span className="cw-muted">对话模型 {llm} · 模板 {templateTitle}</span>
          <button className="cw-icon" title="设置" aria-label="设置" onClick={onSettings}>⚙</button>
          <button className="cw-btn cw-btn-quiet cw-btn-sm" onClick={onLogout}>退出</button>
        </div>
      </header>
      <aside className="cw-side">
        <button className={"cw-nav" + (page === "pool" ? " on" : "")} onClick={() => onNav("pool")}>
          任务池{counts.pool > 0 && <span className="cw-cnt">{counts.pool}</span>}
        </button>
        <button className={"cw-nav" + (page === "call" ? " on" : "")} onClick={() => onNav("call")}>拨打</button>
        <button className={"cw-nav" + (page === "reports" ? " on" : "")} onClick={() => onNav("reports")}>
          回传记录{counts.reports > 0 && <span className="cw-cnt">{counts.reports}</span>}
        </button>
        <div className="cw-side-foot">
          单通上限 {Math.round((line?.max_seconds || 600) / 60)} 分钟
          <br />收尾预留 40 秒
        </div>
      </aside>
      <main className="cw-main">{children}</main>
    </div>
  );
}
