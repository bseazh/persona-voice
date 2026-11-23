"use client";
import { useMemo, useState } from "react";
import { api, Badge, Btn, Card, Field, Notice, uuid, STATUS_LABEL } from "./ui";
import type { CallTemplate, TaskCard } from "@/lib/templates";
import type { QuestionOutline, OutlineQuestion } from "@/lib/outline";

export type Mode = "phone" | "voice" | "text";
export type DialPayload = { mode: Mode; template: string; task: TaskCard; outline: QuestionOutline; title: string; number: string; voiceRoute: "pipeline-minimax" | "qwen-realtime" };
export type SessionSummary = {
  id: string; title: string; status: string; mode: string; created_at: string; duration_ms: number | null;
  template_id: string; kind: string; persona: string; company: string; category: string; result: string; lead_type: string; report_status: string;
};

const ROUTES: Record<string, string> = { "pipeline-minimax": "MiniMax 流式", "qwen-realtime": "Qwen 全双工" };

export function TaskPool({ templates, recent, busy, onDial, onOpen }: {
  templates: CallTemplate[]; recent: SessionSummary[]; busy: boolean;
  onDial: (p: DialPayload) => void; onOpen: (id: string) => void;
}) {
  const inquiry = templates.filter((t) => t.kind === "inquiry");
  const [templateId, setTemplateId] = useState(inquiry[0]?.id || "");
  const tpl = useMemo(() => inquiry.find((t) => t.id === templateId) || inquiry[0], [inquiry, templateId]);
  const [mode, setMode] = useState<Mode>("phone");
  const [route, setRoute] = useState<DialPayload["voiceRoute"]>("pipeline-minimax");
  const [text, setText] = useState("");
  const [task, setTask] = useState<TaskCard | null>(null);
  const [outline, setOutline] = useState<QuestionOutline | null>(null);
  const [parsing, setParsing] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);
  const [hint, setHint] = useState("");
  const [number, setNumber] = useState("");
  const [consent, setConsent] = useState(false);

  async function parse() {
    if (!tpl || !text.trim()) return;
    setParsing(true); setErrors([]); setHint("");
    try {
      const r = await api("task-parse", { text, template: tpl.id });
      setTask(r.task);
      setNumber(r.task.phone || "");
      setErrors(r.errors || []);
      const o = await api("outline-generate", { template: tpl.id, task: r.task }).catch(() => null);
      setOutline(o?.outline || tpl.outline || null);
      if (!o) setHint("问题清单生成失败，可改用模板默认清单或重试。");
    } catch (e) { setErrors([(e as Error).message]); }
    finally { setParsing(false); }
  }
  async function regenerate() {
    if (!tpl || !task) return;
    setParsing(true);
    try { const o = await api("outline-generate", { template: tpl.id, task }); setOutline(o.outline); }
    catch (e) { setHint((e as Error).message); }
    finally { setParsing(false); }
  }
  function updateQ(i: number, patch: Partial<OutlineQuestion>) {
    setOutline((o) => (o ? { ...o, questions: o.questions.map((q, j) => (j === i ? { ...q, ...patch } : q)) } : o));
  }
  function moveQ(i: number, d: -1 | 1) {
    setOutline((o) => {
      if (!o) return o;
      const q = [...o.questions]; const j = i + d; if (j < 0 || j >= q.length) return o;
      [q[i], q[j]] = [q[j], q[i]]; return { ...o, questions: q };
    });
  }
  function addQ() {
    setOutline((o) => (o ? { ...o, questions: [...o.questions, { id: "S" + (o.questions.length + 1), goal: "新问题", ask_variants: ["怎么问？"], followup: "" }] } : o));
  }
  const draftErrors = useMemo(() => {
    if (!task || !tpl) return [];
    const e: string[] = [];
    for (const f of tpl.taskFields) if (f.required && !(task[f.key] || "").trim()) e.push("请填写" + f.label);
    if (mode === "phone" && task.phone && !/^1[0-9]{10}$/.test(task.phone)) e.push("电话需为 11 位手机号");
    return e;
  }, [task, tpl, mode]);
  const ready = !!task && !!tpl && draftErrors.length === 0 && (mode !== "phone" || (consent && !busy));
  function dial() {
    if (!task || !tpl) return;
    onDial({ mode, template: tpl.id, task, outline: outline || undefined as unknown as QuestionOutline, title: `${task.company} · ${task.category || "品类待定"}`, number: task.phone, voiceRoute: route });
  }
  async function saveTemplate() {
    if (!tpl || !outline) return;
    const name = prompt("模板名称（同品类可复用这份清单）", `${task?.category || "询价"} · 自定义清单`);
    if (!name) return;
    try {
      await api("templates/save", { base: tpl.id, name, outline, persona: { name: tpl.persona.name } });
      setHint("已保存为模板，可在右上角 ⚙ → 模板管理 查看。");
    } catch (e) { setHint((e as Error).message); }
  }
  function copyForFeishu() {
    if (!task) return;
    const lines = [task.company, task.contact, task.phone, task.category, task.quantity, task.first_question, task.channel, task.last_record].filter(Boolean);
    navigator.clipboard?.writeText(lines.join("\t")).then(() => setHint("已复制为制表符分隔的一行，可直接粘贴到飞书任务表。"), () => setHint("复制失败，请手动选择。"));
  }

  return (
    <div className="cw-page">
      <h1>任务池</h1>
      <p className="cw-sub">粘贴一段任务描述，系统解析任务卡与问题清单；过目、改完后拨打或演练。任务池本身在飞书多维表格维护。</p>

      <Card title="新建任务" extra={<>
        <select value={templateId} onChange={(e) => { setTemplateId(e.target.value); setTask(null); setOutline(null); }} className="cw-select">
          {inquiry.map((t) => <option key={t.id} value={t.id}>模板：{t.title}</option>)}
        </select>
      </>}>
        <textarea className="cw-textarea" rows={4} value={text} onChange={(e) => setText(e.target.value)}
          placeholder={"例：打给佛山燊辉智能，冯生 18925966706。并联机械臂：先测 1 台，800mm 皮带做吸盘跟踪抓取，参考 SHZN-1600，问方案、样测和报价。"} />
        <div className="cw-row" style={{ marginTop: 10 }}>
          <Btn kind="pri" onClick={parse} disabled={parsing || !text.trim() || !tpl}>{parsing ? "解析中…" : task ? "重新解析" : "解析任务"}</Btn>
          <span className="cw-muted">只提取你写明的内容，不猜测；解析后所有字段可改。</span>
        </div>

        {task && tpl && (
          <div className="cw-grid2" style={{ marginTop: 16 }}>
            <div>
              <h3 className="cw-h3">任务卡 <Badge tone="acc">可修改</Badge></h3>
              {tpl.taskFields.map((f) => (
                <Field key={f.key} label={f.label + (f.required ? " *" : "")}>
                  {f.key === "category" ? (
                    <select value={task[f.key] || ""} onChange={(e) => setTask({ ...task, [f.key]: e.target.value })} className="cw-select">
                      <option value="">不确定（通话中先问主营）</option>
                      {tpl.categories.map((c) => <option key={c} value={c}>{c}</option>)}
                    </select>
                  ) : f.kind === "textarea" ? (
                    <textarea className="cw-textarea" rows={2} maxLength={f.max} value={task[f.key] || ""} placeholder={f.placeholder} onChange={(e) => setTask({ ...task, [f.key]: e.target.value })} />
                  ) : (
                    <input className="cw-input" type={f.kind === "tel" ? "tel" : "text"} maxLength={f.max} value={task[f.key] || ""} placeholder={f.placeholder} onChange={(e) => setTask({ ...task, [f.key]: e.target.value })} />
                  )}
                </Field>
              ))}
              {!task.channel && <Notice>未填收件渠道：收尾时会询问对方方便的渠道，由采购负责人对接。</Notice>}
              {task.last_record && <Notice tone="ok">已带上次记录：通话会优先补缺项、核有效期。</Notice>}
            </div>
            <div>
              <h3 className="cw-h3">问题清单 <Badge tone="acc">可编辑</Badge>
                <span className="cw-row" style={{ float: "right" }}>
                  <Btn kind="quiet" onClick={addQ} disabled={!outline}>＋</Btn>
                  <Btn kind="quiet" onClick={regenerate} disabled={parsing}>↻ 重新生成</Btn>
                </span>
              </h3>
              {!outline ? <p className="cw-muted">解析后自动生成；S1 核实身份与收尾复述固定不可删。</p> : outline.questions.map((q, i) => {
                const fixed = i === 0 || i === outline.questions.length - 1;
                return (
                  <div key={q.id + i} className={"cw-q" + (fixed ? " lock" : "")}>
                    <span className="cw-q-no">{q.id}</span>
                    <div className="cw-q-body">
                      <input className="cw-input cw-input-sm" value={q.goal} onChange={(e) => updateQ(i, { goal: e.target.value })} />
                      <input className="cw-input cw-input-sm cw-q-ask" value={q.ask_variants[0] || ""} onChange={(e) => updateQ(i, { ask_variants: [e.target.value] })} placeholder="口语问法" />
                    </div>
                    <span className="cw-q-ops">
                      <Btn kind="quiet" onClick={() => moveQ(i, -1)} disabled={fixed || i === 1} aria-label="上移">↑</Btn>
                      <Btn kind="quiet" onClick={() => moveQ(i, 1)} disabled={fixed || i === outline.questions.length - 2} aria-label="下移">↓</Btn>
                      {!fixed && <Btn kind="quiet" onClick={() => setOutline({ ...outline, questions: outline.questions.filter((_, j) => j !== i) })} aria-label="删除">✕</Btn>}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {(errors.length > 0 || hint) && (
          <div style={{ marginTop: 12 }}>
            {errors.map((e) => <Notice key={e} tone="err">{e}</Notice>)}
            {hint && <Notice tone="ok">{hint}</Notice>}
          </div>
        )}

        {task && (
          <div className="cw-actions">
            <div className="cw-row">
              <select value={mode} onChange={(e) => setMode(e.target.value as Mode)} className="cw-select">
                <option value="phone">电话拨打（SIM 2 拨出）</option>
                <option value="voice">网页语音演练</option>
                <option value="text">文字演练</option>
              </select>
              <select value={route} onChange={(e) => setRoute(e.target.value as DialPayload["voiceRoute"])} className="cw-select">
                {Object.entries(ROUTES).map(([k, v]) => <option key={k} value={k}>路线：{v}</option>)}
              </select>
              {mode === "phone" && <label className="cw-check"><input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />授权拨打 {number || task.phone}（真实呼出，单通上限 10 分钟）</label>}
            </div>
            <div className="cw-row">
              <Btn kind="pri" onClick={dial} disabled={!ready}>{mode === "phone" ? "▶ 立即拨打" : mode === "voice" ? "▶ 开始语音演练" : "▶ 开始文字演练"}</Btn>
              <Btn onClick={copyForFeishu}>复制一行写回飞书</Btn>
              <Btn onClick={saveTemplate} disabled={!outline}>保存为模板</Btn>
            </div>
            {draftErrors.map((e) => <span key={e} className="cw-muted cw-err-text">{e}</span>)}
          </div>
        )}
      </Card>

      <Card title="最近任务" extra={<a className="cw-muted" href="https://zhihui-ai.feishu.cn/base/RyDcb6yP6amvKEs4T7qcoq1enbh?table=tblYME0zV4cCfc2t7&view=vewXy2MmT3" target="_blank" rel="noreferrer">在飞书多维表格中打开 ↗</a>}>
        {!recent.length ? <p className="cw-muted">还没有任务。</p> : (
          <div className="cw-list">
            {recent.slice(0, 12).map((s) => (
              <button key={s.id} className="cw-list-it" onClick={() => onOpen(s.id)}>
                <div>
                  <b>{s.title}</b>
                  <div className="cw-meta">{s.mode === "phone" ? "电话" : s.mode === "voice" ? "语音演练" : "文字演练"} · {new Date(s.created_at).toLocaleString("zh-CN", { hour12: false })} · {s.result || STATUS_LABEL[s.status] || s.status}</div>
                </div>
                <Badge tone={s.status === "active" ? "warn" : s.lead_type ? "ok" : undefined}>{s.status === "active" ? "进行中" : s.lead_type || s.result || "已结束"}</Badge>
              </button>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
export { uuid };
