"use client";
import { useEffect, useState } from "react";
import { api, Badge, Btn, Card, fmtDuration, fmtTime, Table, type Column } from "./ui";
import type { SessionSummary } from "./task-pool";
import type { SessionDetail } from "./call-monitor";
import Diagnostics from "./diagnostics";

type InquiryReport = {
  summary: string; call_record: { result: string; note: string }; products: Record<string, string>[];
  delivery: Record<string, string>; followups: Record<string, string>; limits: string; lead_type?: string; written_quote?: boolean;
};
const RESULT_TONE: Record<string, "ok" | "warn" | "err" | undefined> = { 已沟通: "ok", 约回电: "warn", 未接: undefined, 错号: "err", 明确拒绝: "err" };

export function Reports({ sessions, selected, onSelect, onRefresh }: {
  sessions: SessionSummary[]; selected: string | null; onSelect: (id: string | null) => void; onRefresh: () => void;
}) {
  const [detail, setDetail] = useState<SessionDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  useEffect(() => {
    if (!selected) { setDetail(null); return; }
    api("session?id=" + selected).then(setDetail).catch(() => setDetail(null));
  }, [selected, sessions]);
  const tpl = detail?.template;
  const report = (detail?.report || null) as InquiryReport | { summary?: string; limitations?: string; next_steps?: string[] } | null;
  const chatReport = report as { summary?: string; limitations?: string; next_steps?: string[] } | null;
  const cols = (c?: Column[]) => c || [];
  const dl = (id: string) => "/api/consult/export?id=" + id + "&kind=";
  async function mark(patch: { lead_type?: string; written_quote?: boolean }) {
    if (!detail) return;
    setBusy(true);
    try { await api("report-lead", { id: detail.id, ...patch }); await Promise.all([api("session?id=" + detail.id).then(setDetail), Promise.resolve(onRefresh())]); }
    catch (e) { setMsg((e as Error).message); }
    finally { setBusy(false); }
  }
  function copyRow() {
    if (!detail || !report) return;
    const r = report as InquiryReport;
    const row = [detail.title, r.call_record?.result, r.call_record?.note, r.summary, ...(r.products || []).map((p) => `${p.brand_model} ${p.unit_price}`), r.followups?.callback, r.lead_type || ""].join("\t");
    navigator.clipboard?.writeText(row).then(() => setMsg("已复制为一行，可直接粘贴到飞书任务表。"), () => setMsg("复制失败"));
  }
  return (
    <div className="cw-page">
      <h1>回传记录</h1>
      <p className="cw-sub">每通电话的四段式回传；未聊到的项保持「待确认」，线索类型和「已收书面报价」只能人工标记。</p>
      {msg && <p className="cw-notice cw-notice-ok">{msg}</p>}
      <div className="cw-reports">
        <Card className="cw-report-list">
          {!sessions.length ? <p className="cw-muted">还没有通话记录。</p> : sessions.map((s) => (
            <button key={s.id} className={"cw-list-it" + (s.id === selected ? " on" : "")} onClick={() => onSelect(s.id)}>
              <div>
                <b>{s.title}</b>
                <div className="cw-meta">{fmtTime(s.created_at)} · {fmtDuration(s.duration_ms)} · {s.result || (s.status === "active" ? "进行中" : "已结束")}{s.report_status === "ready" ? "" : s.status === "closed" ? " · 报告生成中" : ""}</div>
              </div>
              <Badge tone={s.lead_type ? "ok" : RESULT_TONE[s.result]}>{s.lead_type || s.result || (s.status === "active" ? "进行中" : "待回传")}</Badge>
            </button>
          ))}
        </Card>
        <div>
          {!detail ? <Card><p className="cw-muted">选择左侧一通电话查看回传。</p></Card> : (
            <>
              <Card className="cw-report-hd" title={detail.title} extra={<>
                {tpl?.kind === "inquiry" && report && (
                  <>
                    <select className="cw-select" value={(report as InquiryReport).lead_type || ""} disabled={busy} onChange={(e) => mark({ lead_type: e.target.value })}>
                      <option value="">标记线索类型…</option>
                      {(tpl.report?.leadTypes || []).map((t) => <option key={t} value={t}>{t}</option>)}
                    </select>
                    <Btn onClick={copyRow}>写回飞书（复制一行）</Btn>
                  </>
                )}
                <a className="cw-btn" href={dl(detail.id) + "report"} download>下载回传</a>
                <a className="cw-btn cw-btn-quiet" href={dl(detail.id) + "transcript"} download>完整转录</a>
              </>}>
                <p className="cw-summary">{report?.summary || (detail.status === "active" ? "通话进行中。" : detail.report_status === "failed" ? "报告生成失败，请稍后重试。" : "报告生成中…")}</p>
                {detail.template.task && (
                  <div className="cw-meta">任务卡：{Object.entries(detail.template.task).filter(([, v]) => v).map(([k, v]) => `${k} ${v}`).slice(0, 6).join(" · ")}</div>
                )}
              </Card>
              {tpl?.kind === "inquiry" && report ? (
                <>
                  <Card title="① 通话记录">
                    <div className="cw-ro"><span>结果</span><span><Badge tone={RESULT_TONE[(report as InquiryReport).call_record?.result]}>{(report as InquiryReport).call_record?.result || "已沟通"}</Badge> {(report as InquiryReport).call_record?.note || ""}</span></div>
                    <div className="cw-ro"><span>拨打号码</span><span className="cw-mono">{detail.phone_number || "—"}</span></div>
                    <div className="cw-ro"><span>通话时间</span><span>{fmtTime(detail.created_at)} · {fmtDuration(detail.duration_ms)}</span></div>
                  </Card>
                  <Card title={<>② 产品与报价 <span className="cw-muted">一型号一行</span></>}>
                    <Table columns={cols(tpl.report?.products)} rows={(report as InquiryReport).products || []} />
                  </Card>
                  <div className="cw-grid2">
                    <Card title="③ 交付与服务"><KV cols={cols(tpl.report?.delivery)} row={(report as InquiryReport).delivery} /></Card>
                    <Card title="④ 后续动作">
                      <KV cols={cols(tpl.report?.followups)} row={(report as InquiryReport).followups} />
                      <label className="cw-check" style={{ marginTop: 8 }}>
                        <input type="checkbox" checked={!!(report as InquiryReport).written_quote} disabled={busy} onChange={(e) => mark({ written_quote: e.target.checked })} />
                        已收书面报价（仅人工勾选，不从对话推断）
                      </label>
                    </Card>
                  </div>
                  <p className="cw-muted">{(report as InquiryReport).limits}</p>
                </>
              ) : report ? (
                <>
                  <Card title="摘要"><p className="cw-summary">{report.summary}</p></Card>
                  {!!chatReport?.next_steps?.length && <Card title="下一步"><ul>{chatReport.next_steps.map((s) => <li key={s}>{s}</li>)}</ul></Card>}
                  <p className="cw-muted">{chatReport?.limitations}</p>
                </>
              ) : null}
              <details className="cw-fold"><summary>运行诊断与审计事件</summary><Diagnostics id={detail.id} closed={detail.status !== "active"} /></details>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
function KV({ cols, row }: { cols: Column[]; row?: Record<string, string> }) {
  return (
    <div>
      {cols.map((c) => (
        <div key={c.key} className="cw-ro"><span>{c.label}</span>{row?.[c.key] ? <span>{row[c.key]}</span> : <span className="cw-na">待确认</span>}</div>
      ))}
    </div>
  );
}
