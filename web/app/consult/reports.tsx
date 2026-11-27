"use client";
import { useEffect, useState, type ReactNode } from "react";
import { Circle, CircleCheck, CircleDot, CloudUpload, FileText, MessageSquareText, Minus, RefreshCw } from "lucide-react";
import { api, Badge, Banner, Body, Btn, Empty, KV, KVGrid, Panel, Segmented, kvFrom, fmtDuration, fmtTime, icon } from "./ui";
import type { SessionSummary } from "./types";
import type { Message, SessionDetail } from "./call-step";
import Diagnostics from "./diagnostics";
import { STEP_NO } from "./shell";

type InquiryReport = {
  summary: string;
  call_record: Record<string, string>;
  products: Record<string, string>[];
  delivery: Record<string, string>;
  followups: Record<string, string>;
  limits: string;
  lead_type?: string;
  written_quote?: boolean;
};
const RESULT_TONE: Record<string, "ok" | "warn" | "err" | undefined> = { 已沟通: "ok", 约回电: "warn", 未接: undefined, 错号: "err", 明确拒绝: "err" };
const MODE_LABEL: Record<string, string> = { phone: "电话拨打", voice: "语音演练", text: "文字演练" };
const PROG_ICON: Record<string, ReactNode> = {
  answered: <CircleCheck {...icon(16)} />, partial: <CircleDot {...icon(16)} />, pending: <Circle {...icon(16)} />, skipped: <Minus {...icon(16)} />,
};
const PROG_LABEL: Record<string, string> = { answered: "已答", partial: "答了一部分", pending: "没问到", skipped: "拒答或跳过" };
const dl = (id: string, kind: "report" | "transcript") => "/api/consult/export?id=" + id + "&kind=" + kind;

export function Reports({ sessions, selected, onSelect, onRefresh }: {
  sessions: SessionSummary[]; selected: string | null; onSelect: (id: string | null) => void; onRefresh: () => void;
}) {
  const [detail, setDetail] = useState<SessionDetail & { archive?: { dir: string; at: string } | null; feishu?: { at: string } | null } | null>(null);
  const [tab, setTab] = useState<"report" | "transcript">("report");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  // 选中的会话：先读一次；通话刚结束、回传还在生成时每 3 秒重读，直到报告就绪（否则页面会一直停在「正在整理」）。
  const reportPending = !!detail && detail.status === "closed" && detail.report_status !== "ready";
  useEffect(() => {
    setMsg("");
    if (!selected) { setDetail(null); return; }
    let stop = false;
    api("session?id=" + selected).then((d) => { if (!stop) { setDetail(d); setTab("report"); } }).catch(() => { if (!stop) setDetail(null); });
    return () => { stop = true; };
  }, [selected]);
  useEffect(() => {
    if (!selected || !reportPending) return;
    let stop = false;
    const t = setInterval(() => {
      api("session?id=" + selected).then((d) => { if (!stop) setDetail(d); }).catch(() => {});
    }, 3000);
    return () => { stop = true; clearInterval(t); };
  }, [selected, reportPending]);
  const reload = async () => {
    if (!selected) return;
    const [d] = await Promise.all([api("session?id=" + selected), onRefresh()]);
    setDetail(d);
  };
  const tpl = detail?.template;
  const inquiry = tpl?.kind === "inquiry";
  const report = detail?.report as InquiryReport | { summary?: string; limitations?: string; next_steps?: string[] } | null | undefined;
  const r = (inquiry ? report : null) as InquiryReport | null | undefined;
  const chat = report as { summary?: string; limitations?: string; next_steps?: string[] } | null | undefined;
  const cols = (c?: { key: string; label: string }[]) => c || [];

  async function mark(patch: { lead_type?: string; written_quote?: boolean }) {
    if (!detail) return;
    setBusy(true);
    try { await api("report-lead", { id: detail.id, ...patch }); await reload(); }
    catch (e) { setMsg((e as Error).message); }
    finally { setBusy(false); }
  }
  // 文字演练没有线路回调来触发回传（电话和语音演练是后端回调生成的）：
  // 打开一通已结束、回传还没生成的会话时，这里补发一次生成请求；失败后可以手动重来。
  const [requested, setRequested] = useState("");
  const reportState = detail?.report_status;
  const sessionState = detail?.status;
  useEffect(() => {
    if (!selected || sessionState !== "closed" || !reportState || reportState === "ready" || reportState === "generating" || requested === selected) return;
    setRequested(selected);
    api("report", { id: selected }).catch((e) => setMsg((e as Error).message));
  }, [selected, sessionState, reportState, requested]);
  async function regenerate() {
    if (!detail) return;
    setBusy(true); setMsg("");
    try { await api("report", { id: detail.id }); await reload(); }
    catch (e) { setMsg((e as Error).message); }
    finally { setBusy(false); }
  }
  function copyTranscript() {
    if (!detail) return;
    const speaker = (detail.template as { persona?: { name?: string } } | undefined)?.persona?.name || "AI";
    const text = (detail.messages || []).map((m) => `${m.role === "assistant" ? speaker : "对方"}：${m.text}`).join("\n");
    navigator.clipboard?.writeText(text).then(() => setMsg("逐字稿已复制。"), () => setMsg("复制失败，请用下载。"));
  }
  const inquiryList = sessions.filter((s) => s.kind === "inquiry");
  const others = sessions.filter((s) => s.kind !== "inquiry");
  const item = (s: SessionSummary) => (
    <button key={s.id} type="button" className={"cw-call-it" + (s.id === selected ? " on" : "")} onClick={() => onSelect(s.id)}>
      <b>{s.company || s.title}</b>
      <Badge tone={s.status === "active" ? "warn" : s.lead_type ? "ok" : RESULT_TONE[s.result]}>{s.status === "active" ? "进行中" : s.lead_type || s.result || "已结束"}</Badge>
      <span className="cw-meta">{fmtTime(s.created_at)} · 通话 {fmtDuration(s.duration_ms)}{s.report_status !== "ready" && s.status === "closed" ? " · 回传生成中" : ""}</span>
    </button>
  );
  const summary = r?.summary || (detail?.status === "active" ? "通话进行中，结束后生成回传。" : detail?.report_status === "failed" ? "回传生成失败：点「重新生成」再试一次。" : "正在整理这通电话的回传…");
  const progress = detail?.outline_progress || [];

  return (
    <div className="cw-page">
      <div className="cw-page-hd">
        <div>
          <div className="cw-eyebrow">第 {STEP_NO.report} 步 / 共 6 步</div>
          <h1>逐字稿与回传</h1>
          <p className="cw-lead">每通电话留下两份东西：一句没改的逐字稿，和一份四段式回传。它们单独归档，并作为附件进飞书「通话记录」表。</p>
        </div>
      </div>
      {msg && <div style={{ marginBottom: 14 }}><Banner tone="info">{msg}</Banner></div>}
      <div className="cw-reports">
        <Panel title={<>通话记录<span className="cw-muted">{inquiryList.length} 通</span></>}>
          {!sessions.length ? <Body><p className="cw-muted">还没有通话。完成一次拨打或演练后，这里会出现第一份逐字稿和回传。</p></Body> : (
            <div className="cw-call-list">
              {inquiryList.map(item)}
              {!!others.length && (
                <details className="cw-fold" style={{ margin: 14 }}>
                  <summary>其他类型的会话（{others.length}）</summary>
                  <div className="cw-fold-bd">{others.map(item)}</div>
                </details>
              )}
            </div>
          )}
        </Panel>

        <div className="cw-stack">
          {!detail ? (
            <Panel><Empty icon={<FileText {...icon(32)} />} title="选一通电话查看">
              左边列出每一通电话。点开后这里是回传报告和逐字稿，可以下载，也能看到是否已写入飞书。
            </Empty></Panel>
          ) : (
            <>
              <div className="cw-report-hd">
                <div className="cw-grow">
                  <h1>{inquiry ? detail.title : detail.title}
                    {r?.call_record?.result && <Badge tone={RESULT_TONE[r.call_record.result]}>{r.call_record.result}</Badge>}
                    {r?.lead_type && <Badge tone="ok">{r.lead_type}</Badge>}
                  </h1>
                  <p className="cw-muted" style={{ marginTop: 6 }}>
                    {MODE_LABEL[detail.mode] || detail.mode} · {fmtTime(detail.created_at)} · 通话 {fmtDuration(detail.duration_ms)}
                    {detail.phone_number ? ` · 拨打 ${detail.phone_number}` : ""}
                  </p>
                  <p className="cw-summary">{chat?.summary || summary}</p>
                </div>
                <div className="cw-row">
                  {reportState === "failed" && <Btn kind="quiet" onClick={() => void regenerate()} disabled={busy}><RefreshCw {...icon(16)} />重新生成</Btn>}
                  <a className="cw-btn" href={dl(detail.id, "report")} download><FileText {...icon(16)} />回传报告</a>
                  <a className="cw-btn" href={dl(detail.id, "transcript")} download><MessageSquareText {...icon(16)} />逐字稿</a>
                </div>
              </div>
              <Segmented value={tab} onChange={setTab} options={[
                { value: "report", label: "回传报告", icon: <FileText {...icon(16)} /> },
                { value: "transcript", label: "逐字稿", icon: <MessageSquareText {...icon(16)} /> },
              ]} />

              {tab === "transcript" ? (
                <Panel title="逐字稿（一字未改）" tools={<Btn size="sm" kind="quiet" onClick={copyTranscript}>复制全文</Btn>}>
                  <div className="cw-transcript static">
                    {!(detail.messages || []).length && <p className="cw-muted">这通电话没有留下文字。</p>}
                    {(detail.messages || []).map((m: Message) => (
                      <div key={m.id} className={m.role === "assistant" ? "cw-msg ai" : "cw-msg them"}>
                        <div className="cw-msg-who"><b>{m.role === "assistant" ? (tpl?.persona?.name || "AI") : "对方"}</b><time>{new Date(m.created_at).toLocaleTimeString("zh-CN", { hour12: false })}</time></div>
                        <div className="cw-msg-bubble">{m.text}{m.interrupted && <span className="cw-muted">（这句被打断，没说完）</span>}</div>
                      </div>
                    ))}
                  </div>
                </Panel>
              ) : inquiry && r ? (
                <>
                  {!!progress.length && (
                    <Panel title={<>清单完成情况<span className="cw-muted">{progress.filter((p) => p.status === "answered" || p.status === "partial").length} / {progress.length} 题</span></>}>
                      <Body>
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
                      </Body>
                    </Panel>
                  )}

                  <Panel title={<><span className="cw-sec-no">1</span>通话记录</>}>
                    <Body><KV items={[
                      { k: "结果", v: r.call_record?.result },
                      { k: "对方身份（自述公司、岗位）", v: r.call_record?.supplier_verified },
                      { k: "约回电 / 转接说明", v: r.call_record?.note },
                    ]} /></Body>
                  </Panel>

                  <Panel title={<><span className="cw-sec-no">2</span>产品与报价<span className="cw-muted">一型号一块 · 电话阶段拿到的是初步范围</span></>}>
                    {!r.products?.length ? <Body><p className="cw-muted">这通电话没有聊到具体型号。</p></Body> : (
                      <Body>
                        {r.products.map((p, i) => (
                          <div className="cw-prod" key={i}>
                            <div className="cw-prod-hd">
                              <b>{p.brand_model || "型号未明确"}</b>
                              {p.std_or_custom && <Badge>{p.std_or_custom}</Badge>}
                              {p.quote_stage && <Badge tone="acc">{p.quote_stage}</Badge>}
                            </div>
                            <KVGrid items={kvFrom(cols(tpl?.report?.products).filter((c) => !["brand_model", "std_or_custom", "quote_stage"].includes(c.key)), p)} />
                          </div>
                        ))}
                      </Body>
                    )}
                  </Panel>

                  <div className="cw-grid2">
                    <Panel title={<><span className="cw-sec-no">3</span>配套服务与交付</>}><Body><KV items={kvFrom(cols(tpl?.report?.delivery), r.delivery)} /></Body></Panel>
                    <Panel title={<><span className="cw-sec-no">4</span>后续动作</>}><Body><KV items={kvFrom(cols(tpl?.report?.followups), r.followups)} /></Body></Panel>
                  </div>

                  <div className="cw-grid2">
                    <Panel title="人工标记">
                      <Body>
                        <div className="cw-field">
                          <label>线索类型</label>
                          <select className="cw-select" value={r.lead_type || ""} disabled={busy} onChange={(e) => void mark({ lead_type: e.target.value })}>
                            <option value="">未判定</option>
                            {(tpl?.report?.leadTypes || []).map((t) => <option key={t} value={t}>{t}</option>)}
                          </select>
                          <div className="cw-hint">由人判断，不从对话里推断。</div>
                        </div>
                        <label className="cw-check" style={{ marginTop: 14 }}>
                          <input type="checkbox" checked={!!r.written_quote} disabled={busy} onChange={(e) => void mark({ written_quote: e.target.checked })} />
                          已收到书面报价
                        </label>
                      </Body>
                    </Panel>
                    <Panel title="留存与归档">
                      <Body>
                        <div className="cw-arch">
                          <a className="cw-arch-it" href={dl(detail.id, "transcript")} download>
                            <MessageSquareText /><div><b>逐字稿</b><p>一字未改的对话文字</p></div>
                          </a>
                          <a className="cw-arch-it" href={dl(detail.id, "report")} download>
                            <FileText /><div><b>回传报告</b><p>四段式整理结果</p></div>
                          </a>
                        </div>
                        <KV className="cw-kv" items={[
                          { k: "单独归档", v: detail.archive ? `已归档 · ${fmtTime(detail.archive.at)}` : "", na: detail?.status === "active" ? "通话结束后自动归档" : "待归档（运行一次同步即可补上）" },
                          { k: "归档位置", v: detail.archive?.dir },
                          { k: "写入飞书", v: detail.feishu ? <span className="cw-row"><CloudUpload {...icon(15)} />已写入「通话记录」表 · {fmtTime(detail.feishu.at)}</span> : "", na: "待写入：运行同步后，两份文件作为附件进表" },
                        ]} />
                      </Body>
                    </Panel>
                  </div>
                  <p className="cw-muted">{r.limits}</p>
                </>
              ) : chat ? (
                <>
                  <Panel title="摘要"><Body><p className="cw-summary">{chat.summary}</p></Body></Panel>
                  {!!chat.next_steps?.length && <Panel title="下一步"><Body><ul className="cw-steps-list">{chat.next_steps.map((s) => <li key={s}><span>·</span><span>{s}</span></li>)}</ul></Body></Panel>}
                  <p className="cw-muted">{chat.limitations}</p>
                </>
              ) : (
                <Panel><Body><p className="cw-muted">{summary}</p></Body></Panel>
              )}

              <details className="cw-fold">
                <summary>运行诊断（维护用）</summary>
                <div className="cw-fold-bd"><Diagnostics id={detail.id} closed={detail.status !== "active"} /></div>
              </details>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
