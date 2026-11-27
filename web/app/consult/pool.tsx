"use client";
import { useState } from "react";
import { ArrowUpRight, Download, Table2 } from "lucide-react";
import { Badge, Body, Btn, PageHd, Panel, Segmented, Table, btnClass, fmtDuration, fmtTime, icon, type Column } from "./ui";
import { CALL_SECTIONS, FEISHU_TABLES, FIELD_TYPE_LABEL, TASK_SECTIONS, allFields, feishuTableUrl, type FeishuField, type FeishuSection } from "@/lib/feishu-schema";
import type { SessionSummary } from "./types";
import { STEP_NO } from "./shell";

const MODE_LABEL: Record<string, string> = { phone: "电话", voice: "语音演练", text: "文字演练" };
const RESULT_TONE: Record<string, "ok" | "warn" | "err" | undefined> = { 已沟通: "ok", 约回电: "warn", 未接: undefined, 错号: "err", 明确拒绝: "err" };

function Schema({ sections }: { sections: FeishuSection[] }) {
  return (
    <div className="cw-schema">
      {sections.map((s) => (
        <div className="cw-schema-col" key={s.title}>
          <h3>{s.title}<span className="cw-muted" style={{ fontWeight: 400, marginLeft: 8 }}>{s.fields.length} 项</span></h3>
          <p>{s.note}</p>
          <div className="cw-schema-tags">
            {s.fields.map((f: FeishuField) => (
              <span key={f.name} title={f.options ? f.name + "：" + f.options.join(" / ") : f.name}>
                {f.name}<small style={{ marginLeft: 5, color: "var(--ink-4)" }}>{FIELD_TYPE_LABEL[f.type]}</small>
              </span>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

/** 把通话记录导出成 CSV，列顺序与飞书「通话记录」表一致，可直接导入。 */
function exportCsv(sessions: SessionSummary[]) {
  const head = allFields(CALL_SECTIONS).filter((f) => f.type !== "attachment" && f.type !== "auto" && f.type !== "created" && f.type !== "updated").map((f) => f.name);
  const cell = (v: unknown) => {
    const s = v == null ? "" : String(v);
    return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  };
  const pick: Record<string, (s: SessionSummary) => unknown> = {
    公司: (s) => s.company, 任务编号: (s) => s.id.slice(0, 8), 拨打号码: (s) => s.phone_masked, 联系人及岗位: (s) => s.contact,
    通话方式: (s) => MODE_LABEL[s.mode] || s.mode, 通话时间: (s) => fmtTime(s.created_at), "通话时长（秒）": (s) => s.duration_ms == null ? "" : Math.round(s.duration_ms / 1000),
    结果: (s) => s.result, 品类: (s) => s.category, 报价阶段: (s) => s.quote_stage, "加微信约定": (s) => s.wechat, 线索类型: (s) => s.lead_type,
  };
  const rows = sessions.filter((s) => s.kind === "inquiry").map((s) => head.map((h) => cell(pick[h] ? pick[h](s) : "")));
  const csv = "\ufeff" + [head.map(cell).join(","), ...rows.map((r) => r.join(","))].join("\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  a.download = "通话记录-" + new Date().toISOString().slice(0, 10) + ".csv";
  a.click();
  URL.revokeObjectURL(a.href);
}

export function Pool({ sessions, onOpen }: { sessions: SessionSummary[]; onOpen: (id: string) => void }) {
  const [tab, setTab] = useState<"tasks" | "calls">("tasks");
  const inquiry = sessions.filter((s) => s.kind === "inquiry");
  const done = inquiry.filter((s) => s.status !== "active" && s.report_status === "ready");
  const pendingSync = done.filter((s) => !s.feishu);
  const tasks = [...new Set(inquiry.map((s) => s.company + "·" + s.category))].length;
  const columns: Column<SessionSummary>[] = [
    { key: "result", label: "结果", render: (s) => <Badge tone={s.status === "active" ? "warn" : RESULT_TONE[s.result]}>{s.status === "active" ? "进行中" : s.lead_type || s.result || (s.status === "closed" ? "生成回传中" : "—")}</Badge> },
    { key: "company", label: "公司", className: "wrap", render: (s) => <><b>{s.company || s.title}</b><div className="cw-muted">{s.category || "品类待定"}</div></> },
    { key: "contact", label: "联系人", render: (s) => s.contact || "—" },
    { key: "phone_masked", label: "电话", className: "mono", render: (s) => s.phone_masked || "—" },
    { key: "mode", label: "方式", render: (s) => MODE_LABEL[s.mode] || s.mode },
    { key: "quote_stage", label: "报价阶段", render: (s) => s.quote_stage || "—" },
    { key: "wechat", label: "加微信", render: (s) => s.wechat ? <Badge tone="acc">{s.wechat}</Badge> : "—" },
    { key: "created_at", label: "时间", render: (s) => <>{fmtTime(s.created_at)}<div className="cw-muted">{s.status === "active" ? "进行中" : `通话 ${fmtDuration(s.duration_ms)}`}</div></> },
    { key: "feishu", label: "飞书", render: (s) => s.feishu ? <Badge tone="ok">已写入</Badge> : done.includes(s) ? <Badge tone="warn">待写入</Badge> : "—" },
  ];
  return (
    <div className="cw-page">
      <PageHd step={STEP_NO.pool} title="任务池：所有任务和结果在一处"
        lead="飞书多维表格是任务的总账：谁要打、问什么、打到哪一步、结果如何。下面是表格的字段结构，以及本工作台里每通电话的写入状态。" />

      <div className="cw-feishu">
        <div className="cw-feishu-main">
          <span className="cw-feishu-icon"><Table2 {...icon(22)} /></span>
          <div>
            <h2>飞书多维表格 · 询价任务管理</h2>
            <p>「询价任务」一个公司一个品类一行；「通话记录」每通电话聊到的每个型号一行，并带着那通电话的逐字稿与回传报告两份附件。</p>
          </div>
        </div>
        <div className="cw-feishu-links">
          <a className={btnClass("sec")} href={feishuTableUrl("tasks")} target="_blank" rel="noreferrer">打开「{FEISHU_TABLES.tasks.name}」表<ArrowUpRight {...icon(16)} /></a>
          <a className={btnClass("sec")} href={feishuTableUrl("calls")} target="_blank" rel="noreferrer">打开「{FEISHU_TABLES.calls.name}」表<ArrowUpRight {...icon(16)} /></a>
        </div>
      </div>

      <div className="cw-stack" style={{ marginTop: 20 }}>
        <Panel>
          <Body>
            <div className="cw-stat-row">
              <div><b>{tasks}</b><span>个任务</span></div>
              <div><b>{done.length}</b><span>通已出回传</span></div>
              <div><b>{pendingSync.length}</b><span>通待写入飞书</span></div>
              <div><b>{allFields(TASK_SECTIONS).length}</b><span>项 · 询价任务表字段</span></div>
              <div><b>{allFields(CALL_SECTIONS).length}</b><span>项 · 通话记录表字段</span></div>
            </div>
          </Body>
        </Panel>

        <Panel title="表里有哪些字段"
          tools={<Segmented value={tab} onChange={setTab} options={[{ value: "tasks", label: "询价任务" }, { value: "calls", label: "通话记录" }]} />}>
          <Schema sections={tab === "tasks" ? TASK_SECTIONS : CALL_SECTIONS} />
        </Panel>

        <Panel title="工作台里的通话" tools={<Btn size="sm" onClick={() => exportCsv(sessions)} disabled={!inquiry.length}><Download {...icon(15)} />导出通话记录 CSV</Btn>}>
          {!inquiry.length ? (
            <Body><p className="cw-muted">还没有通话。完成第 1–4 步后，每通电话会出现在这里，并带上飞书写入状态。</p></Body>
          ) : (
            <Table columns={columns} rows={inquiry} onRow={(s) => onOpen(s.id)} />
          )}
        </Panel>

        <Panel title="逐字稿和回传报告怎么进飞书">
          <Body>
            <ol className="cw-steps-list">
              <li><span className="cw-mono" style={{ marginTop: 2 }}>01</span><span>每通电话结束，工作台把<b>逐字稿</b>和<b>回传报告</b>各存成一份文件，单独归档；第 6 步可以在线看、可以下载。</span></li>
              <li><span className="cw-mono" style={{ marginTop: 2 }}>02</span><span>运行一次同步：两份文件作为<b>附件</b>、四段式回传按字段，一起写进「通话记录」表；「询价任务」表同步更新状态与进展。</span></li>
              <li><span className="cw-mono" style={{ marginTop: 2 }}>03</span><span>在表里点开附件即可查看。打完自动同步需要接入飞书自建应用，目前尚未开通；现在由操作员运行同步。</span></li>
            </ol>
          </Body>
        </Panel>
      </div>
    </div>
  );
}
