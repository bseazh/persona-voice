"use client";
import type { ReactNode } from "react";
import { Bot, Check, LogOut, Mic, Radio, Settings, Wifi, WifiOff } from "lucide-react";
import { cx, icon } from "./ui";
import type { Page } from "./types";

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
export type StepState = "current" | "done" | "open" | "locked";

/** 六个步骤 = 左侧流程导航的顺序，也是业务顺序。 */
export const FLOW: { id: Page; no: number; title: string; desc: string }[] = [
  { id: "fill", no: 1, title: "填写任务", desc: "粘贴一段任务描述" },
  { id: "fields", no: 2, title: "解析字段", desc: "核对任务卡，缺什么补什么" },
  { id: "outline", no: 3, title: "问题清单", desc: "看清要问什么、不答什么" },
  { id: "call", no: 4, title: "拨打电话", desc: "按清单通话，实时看进度" },
  { id: "pool", no: 5, title: "任务池", desc: "飞书多维表格汇总" },
  { id: "report", no: 6, title: "逐字稿与回传", desc: "每通电话的留存与报告" },
];
export const STEP_NO: Record<Page, number> = { fill: 1, fields: 2, outline: 3, call: 4, pool: 5, report: 6 };

// 线路检查项的服务端文案偏维护口吻，这里换成使用者一眼能懂的名称。
export const CHECK_LABEL: Record<string, string> = {
  console: "拨号服务", gateway: "网关手机", idle: "线路空闲", agent: "通话 AI 服务",
  realtime: "实时语音", asr: "语音识别", tts: "语音合成", llm: "对话模型",
};
export const maskPhone = (n?: string | null) => (n ? n.replace(/^(\d{3})\d{4}(\d{4})$/, "$1****$2") : "—");

export function Shell({ onNav, stepState, stepBadge, line, llm, templateTitle, task, onSettings, onLogout, children }: {
  onNav: (p: Page) => void;
  stepState: Record<Page, StepState>;
  stepBadge?: (p: Page) => ReactNode;
  line: LineStatus | null;
  llm: string;
  templateTitle: string;
  task: { company: string; detail: string; step: string } | null;
  onSettings: (tab?: string) => void;
  onLogout: () => void;
  children: ReactNode;
}) {
  const agent = line?.checks?.find((c) => c.id === "agent")?.ok;
  return (
    <div className="cw cw-shell">
      <header className="cw-top">
        <div className="cw-brand">
          <span className="cw-brand-mark" aria-hidden="true">询价</span>
          <span className="cw-brand-text"><b>PERSONA</b><small>AI 询价电话工作台</small></span>
        </div>
        <div className="cw-status" aria-label="系统状态">
          <button type="button" className={cx("cw-stat", line ? (line.online ? "ok" : "err") : "")} onClick={() => onSettings("line")} title="网关手机：负责真实拨号，点开看线路详情">
            <i />
            {line?.online ? <Wifi {...icon(14)} /> : <WifiOff {...icon(14)} />}
            <span>{line ? (line.online ? "网关在线" : "网关离线") : "检查线路中"}</span>
          </button>
          <span className="cw-stat mono">SIM {line?.sim ?? 2} · {maskPhone(line?.caller)}</span>
          <button type="button" className={cx("cw-stat", line?.busy ? "warn" : "ok")} onClick={() => onSettings("line")} title="电话线路占用情况">
            <i /><Radio {...icon(14)} /><span>{line?.busy ? "线路占用" : "线路空闲"}</span>
          </button>
          <button type="button" className={cx("cw-stat", agent ? "ok" : "err")} onClick={() => onSettings("line")} title="通话 AI 服务状态">
            <i /><Bot {...icon(14)} /><span>{agent ? "通话 AI 正常" : "通话 AI 异常"}</span>
          </button>
        </div>
        <div className="cw-top-actions">
          <a className="cw-btn cw-btn-quiet cw-btn-sm" href="/consult-v2/voice" title="网页语音模拟通话：浏览器开麦直接测">
            <Mic {...icon(17)} /><span className="cw-btn-label">语音测试</span>
          </a>
          <button type="button" className="cw-btn cw-btn-quiet cw-btn-sm" onClick={() => onSettings("speech")} title="设置：线路、语音、模板、飞书">
            <Settings {...icon(17)} /><span className="cw-btn-label">设置</span>
          </button>
          <span className="cw-sep" aria-hidden="true" />
          <button type="button" className="cw-btn cw-btn-quiet cw-btn-sm" onClick={onLogout} title="退出登录">
            <LogOut {...icon(17)} /><span className="cw-btn-label">退出</span>
          </button>
        </div>
      </header>

      <aside className="cw-rail">
        <nav className="cw-flow" aria-label="询价流程">
          {FLOW.map((s) => {
            const st = stepState[s.id];
            const locked = st === "locked";
            return (
              <button key={s.id} type="button" aria-current={st === "current" ? "step" : undefined} disabled={locked}
                className={cx("cw-step", st === "current" && "is-current", st === "done" && "is-done")}
                onClick={() => onNav(s.id)}
                title={locked ? "先把前面的步骤完成" : undefined}>
                <span className="cw-step-no">{st === "done" ? <Check {...icon(15)} /> : s.no}</span>
                <span className="cw-step-text"><b>{s.title}</b><small>{s.desc}</small></span>
                {stepBadge?.(s.id)}
              </button>
            );
          })}
        </nav>
        <div className="cw-rail-foot">
          <div className="cw-taskcard">
            <small>当前任务</small>
            {task ? (
              <>
                <b>{task.company}</b>
                <p>{task.detail}</p>
                <p>进度：{task.step}</p>
              </>
            ) : (
              <>
                <b>还没有任务</b>
                <p>从第 1 步粘贴一段任务描述开始。</p>
              </>
            )}
          </div>
          <p className="cw-rail-meta">
            模板 <b>{templateTitle}</b><br />
            对话模型 <b>{llm}</b><br />
            单通上限 <b>{Math.round((line?.max_seconds || 600) / 60)} 分钟</b>，剩 40 秒自动收尾
          </p>
        </div>
      </aside>

      <main className="cw-main" id="cw-main">{children}</main>
    </div>
  );
}

