"use client";
import type { ReactNode } from "react";
import {
  ArrowLeft, ArrowRight, Ban, ChevronDown, ChevronUp, ClipboardPaste, Hash, Lightbulb, Lock, Plus, RefreshCw, Save, ShieldCheck, Trash2,
} from "lucide-react";
import { Banner, Body, Btn, Empty, Field, PageHd, Panel, icon } from "./ui";
import type { CallTemplate, TaskField } from "@/lib/templates";
import { phoneRule } from "@/lib/templates";
import type { OutlineQuestion } from "@/lib/outline";
import type { Draft } from "./types";
import { STEP_NO } from "./shell";

// 示例一律用虚构公司与号码：测试阶段不能把真实供应商号码做成一点就填进去的「示例」。
const EXAMPLES = [
  { label: "信息齐全", text: "打给华辰传动，张工 13900000001。并联机械臂：先测 1 台，800mm 宽皮带做吸盘跟踪抓取，参考 SHZN-1600，问方案、样测和报价。" },
  { label: "只有名字和电话", text: "蓝海光电 13900000002，别的没写，先问清楚他们主打什么。" },
  { label: "贴一段聊天记录", text: "刚跟恒锐自动化聊完，李工说直线模组能做往复取放，你打 13900000003 问下按有效行程和负载怎么选、能不能借测、多久交货。" },
];
const TIPS: ReactNode[] = [
  <span key="who"><b>打给谁</b>：公司、联系人、电话</span>,
  <span key="what"><b>问什么</b>：要询的品类或设备，不确定也可以不写</span>,
  <span key="goal"><b>想了解什么</b>：数量、参考型号、要问的点</span>,
];

function NoTask({ onBack, text }: { onBack: () => void; text: string }) {
  return (
    <div className="cw-page">
      <Empty icon={<Hash {...icon(32)} />} title={text}
        action={<Btn onClick={onBack}><ArrowLeft {...icon(16)} />回到第 1 步填写任务</Btn>}>
        这一步的内容来自第 1 步粘贴的任务。先贴一段任务描述并解析，这里才有东西可以核对。
      </Empty>
    </div>
  );
}

// ===== 第 1 步：填写任务 =====
export function StepFill({ templates, draft, onDraft, onParse, parsing }: {
  templates: CallTemplate[]; draft: Draft; onDraft: (patch: Partial<Draft>) => void;
  onParse: () => void; parsing: 0 | 1 | 2;
}) {
  const inquiry = templates.filter((t) => t.kind === "inquiry");
  const tpl = inquiry.find((t) => t.id === draft.templateId) || inquiry[0];
  const text = draft.text;
  // 示例跟模板走：租赁询价的示例不能拿真实供应商做一点就填
  const examples = tpl?.examples || EXAMPLES;
  return (
    <div className="cw-page">
      <PageHd step={STEP_NO.fill} title="这通电话要问什么？"
        lead="把任务贴进来就行：一段话、一行表格、一段聊天记录都可以。AI 会提取出任务字段，再组织成问题清单。" />
      <div className="cw-cols">
        <div className="cw-stack">
          <div className="cw-paste">
            <div className="cw-paste-toolbar">
              <div className="cw-row">
                <span className="cw-muted">使用模板</span>
                <select className="cw-select cw-select-auto cw-input-sm" value={tpl?.id || ""} aria-label="使用模板"
                  onChange={(e) => onDraft({ templateId: e.target.value, task: null, outline: null, outlineStale: false, touched: [] })}>
                  {inquiry.map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}
                </select>
              </div>
              <span className="cw-muted">{text.length} / 1500 字</span>
            </div>
            <textarea className="cw-paste-input" rows={9} maxLength={1500} value={text} aria-label="任务描述"
              onChange={(e) => onDraft({ text: e.target.value })}
              placeholder={"例如：" + examples[0].text} />
            <div className="cw-paste-ft">
              <p>只提取你写明的内容，不猜测；解析后每个字段都能改。公司名和需求写得越明确，清单越准。</p>
              <div className="cw-row">
                {text && <Btn kind="quiet" onClick={() => onDraft({ text: "" })} disabled={parsing > 0}>清空</Btn>}
                <Btn kind="pri" onClick={onParse} disabled={!text.trim() || !tpl || parsing > 0}>
                  {parsing ? "解析中…" : <>解析任务<ArrowRight {...icon(16)} /></>}
                </Btn>
              </div>
            </div>
          </div>

          {parsing > 0 && (
            <Panel>
              <div className="cw-parse" role="status" aria-live="polite">
                <ParseIt state={parsing >= 2 ? "done" : "active"} label="提取任务字段" />
                <ParseIt state={parsing >= 2 ? "active" : "todo"} label="生成问题清单" />
                <ParseIt state="todo" label="转到字段核对" />
              </div>
            </Panel>
          )}

          <div>
            <div className="cw-muted" style={{ marginBottom: 8 }}>不知道怎么写？点一个填进去试试</div>
            <div className="cw-examples">
              {examples.map((e) => (
                <button key={e.label} type="button" className="cw-chip" onClick={() => onDraft({ text: e.text })}>{e.label}</button>
              ))}
            </div>
          </div>
        </div>

        <div className="cw-stack cw-aside">
          <Panel>
            <div className="cw-aside-title"><Lightbulb {...icon(16)} />写清楚三件事就够了</div>
            <ul className="cw-tip-list">
              {TIPS.map((t, i) => <li key={i}><Hash {...icon(17)} />{t}</li>)}
            </ul>
          </Panel>
          <Panel>
            <div className="cw-aside-title"><ClipboardPaste {...icon(16)} />当前通话模板</div>
            <Body>
              {tpl ? (
                <dl className="cw-kv">
                  <dt className="k">名称</dt><dd className="v">{tpl.title}</dd>
                  <dt className="k">通话流程</dt><dd className="v">{tpl.steps.length} 步，从核实身份到收尾复述</dd>
                  <dt className="k">提问卡</dt><dd className="v">{Object.keys(tpl.cards).length} 组</dd>
                  <dt className="k">应对口径</dt><dd className="v">{tpl.objections.length} 条</dd>
                  <dt className="k">通话红线</dt><dd className="v">{tpl.redlines.length} 条，第 3 步可逐条查看</dd>
                </dl>
              ) : <p className="cw-muted">还没有可用的询价模板。</p>}
            </Body>
          </Panel>
        </div>
      </div>
    </div>
  );
}
function ParseIt({ state, label }: { state: "done" | "active" | "todo"; label: string }) {
  return (
    <div className={"cw-parse-it " + state}>
      <i>{state === "done" ? <ArrowRight {...icon(13)} /> : state === "active" ? <RefreshCw {...icon(13)} className="cw-spin" /> : null}</i>
      {label}
    </div>
  );
}

// ===== 第 2 步：解析字段 =====
const GROUPS: { title: string; hint: string; keys: string[] }[] = [
  { title: "打给谁", hint: "对方公司的信息；电话只在真实拨打时必须，演练不需要", keys: ["company", "contact", "phone", "phone_note"] },
  { title: "问什么", hint: "要询的品类和这通电话的重点", keys: ["category", "quantity", "reference_models", "first_question", "goal"] },
  { title: "背景", hint: "有就填，通话 AI 会用上；没有就留空", keys: ["channel", "last_record", "context"] },
];
/** 缺必填时说人话：告诉人缺什么、怎么补，而不是「校验失败」。 */
const MISSING: Record<string, string> = { company: "还缺公司名：对方是哪家公司？" };

function fieldError(f: TaskField, value: string, tpl: CallTemplate): string {
  const v = value.trim();
  if (!v) return MISSING[f.key] && f.required === true ? MISSING[f.key] : "";
  if (v.length > f.max) return `${f.label}超过 ${f.max} 字`;
  // 号码格式跟模板走：采购询价只收手机号，工作站租赁还收座机和 400
  if (f.key === "phone" && !phoneRule(tpl).test(v)) return phoneRule(tpl).error;
  if (f.key === "category" && !tpl.categories.includes(v)) return "品类不在列表中";
  return "";
}

export function StepFields({ templates, draft, onDraft, onBack, onNext, parsing, onReparse, onRegenerate }: {
  templates: CallTemplate[]; draft: Draft; onDraft: (patch: Partial<Draft>) => void;
  onBack: () => void; onNext: () => void; parsing: 0 | 1 | 2; onReparse: () => void; onRegenerate: () => void;
}) {
  const tpl = templates.find((t) => t.id === draft.templateId);
  const task = draft.task;
  if (!tpl || !task) return <NoTask onBack={onBack} text="还没有解析出任务字段" />;
  const errors: Record<string, string> = {};
  for (const f of tpl.taskFields) {
    const e = fieldError(f, task[f.key] || "", tpl);
    if (e) errors[f.key] = e;
  }
  // 只有「公司」缺失会挡住下一步；电话问题在第 4 步选择真实拨打时才拦。
  const blocking = Object.keys(errors).filter((k) => k === "company");
  const phoneMissing = !(task.phone || "").trim();
  const set = (key: string, value: string) =>
    // 清单写死在模板里的，不随字段变化，不存在「改了字段清单过期」
    onDraft({ task: { ...task, [key]: value }, outlineStale: !!draft.outline && !tpl.fixedOutline, touched: draft.touched.includes(key) ? draft.touched : [...draft.touched, key] });
  const placed = new Set(GROUPS.flatMap((g) => g.keys));
  const groups = GROUPS.map((g) => ({ ...g, fields: g.keys.flatMap((k) => tpl.taskFields.filter((f) => f.key === k)) }));
  groups[groups.length - 1].fields.push(...tpl.taskFields.filter((f) => !placed.has(f.key)));
  const questionCount = draft.outline?.questions.length || 0;

  return (
    <div className="cw-page">
      <PageHd step={STEP_NO.fields} title="核对任务字段"
        lead="AI 从你贴的文字里提取出了这些字段。带 * 的是真实拨打必须有的；没提到的留空，通话里会问。哪个不对直接改。"
        actions={<Btn kind="quiet" onClick={onBack}><ArrowLeft {...icon(16)} />上一步</Btn>} />

      {blocking.length > 0 && <div style={{ marginBottom: 16 }}>{blocking.map((k) => <Banner key={k} tone="err">{errors[k]}</Banner>)}</div>}
      {!blocking.length && phoneMissing && (
        <div style={{ marginBottom: 16 }}><Banner tone="warn">这个任务没有电话号码：可以先做文字或语音演练，把流程走通；真实拨打需要先补号码。</Banner></div>
      )}
      {parsing === 2 && <div style={{ marginBottom: 16 }}><Banner tone="info">正在按这些字段生成问题清单，稍后在第 3 步核对。</Banner></div>}
      {draft.outlineStale && draft.outline && (
        <div style={{ marginBottom: 16 }}>
          <Banner tone="warn">
            字段改过了，问题清单还是按改之前的字段生成的。
            <div style={{ marginTop: 8 }}><Btn size="sm" onClick={onRegenerate} disabled={parsing > 0}><RefreshCw {...icon(15)} className={parsing ? "cw-spin" : undefined} />按新字段重新生成清单</Btn></div>
          </Banner>
        </div>
      )}

      <Panel>
        {groups.map((g) => (
          <div className="cw-fgroup" key={g.title}>
            <div className="cw-fgroup-hd"><h3>{g.title}</h3><p>{g.hint}</p></div>
            <div className="cw-form-grid">
              {g.fields.map((f) => (
                <Field key={f.key} label={f.label} required={!!f.required}
                  found={!!(task[f.key] || "").trim() && !draft.touched.includes(f.key)} error={errors[f.key]}
                  hint={f.key === "category" && !task.category ? "留空也行：通话开场会先问对方主营，再归到最接近的品类。" : undefined}>
                  <FieldControl f={f} value={task[f.key] || ""} categories={tpl.categories} onChange={(v) => set(f.key, v)} />
                </Field>
              ))}
            </div>
          </div>
        ))}
        {draft.text && (
          <details className="cw-fold" style={{ margin: 18 }}>
            <summary><ChevronDown {...icon(15)} />查看最初粘贴的原文</summary>
            <div className="cw-fold-bd"><p style={{ whiteSpace: "pre-wrap", fontSize: 13.5, lineHeight: 1.7, color: "var(--ink-2)" }}>{draft.text}</p></div>
          </details>
        )}
      </Panel>

      <div className="cw-page-ft">
        <Btn kind="quiet" onClick={onReparse} disabled={parsing > 0}><RefreshCw {...icon(16)} className={parsing ? "cw-spin" : undefined} />重新解析原文</Btn>
        <div className="cw-page-ft-notes"><span>接下来：{questionCount ? `核对 ${questionCount} 题的问题清单` : "生成并核对问题清单"}。</span></div>
        <Btn kind="pri" onClick={onNext} disabled={blocking.length > 0}>下一步：问题清单<ArrowRight {...icon(16)} /></Btn>
      </div>
    </div>
  );
}
function FieldControl({ f, value, categories, onChange }: { f: TaskField; value: string; categories: string[]; onChange: (v: string) => void }) {
  if (f.key === "category")
    return (
      <select className="cw-select" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">不确定（通话里先问主营）</option>
        {categories.map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
    );
  if (f.kind === "textarea") return <textarea className="cw-textarea" rows={2} maxLength={f.max} value={value} placeholder={f.placeholder} onChange={(e) => onChange(e.target.value)} />;
  return <input className={f.key === "phone" ? "cw-input mono" : "cw-input"} type={f.kind === "tel" ? "tel" : "text"} maxLength={f.max} value={value} placeholder={f.placeholder || "没提到就留空"} onChange={(e) => onChange(e.target.value)} />;
}

// ===== 第 3 步：问题清单 + 通话红线 =====
export function StepOutline({ templates, draft, onDraft, onBack, onDial, onRegenerate, onSaveTemplate, parsing }: {
  templates: CallTemplate[]; draft: Draft; onDraft: (patch: Partial<Draft>) => void;
  onBack: () => void; onDial: () => void; onRegenerate: () => void; onSaveTemplate: () => void; parsing: 0 | 1 | 2;
}) {
  const tpl = templates.find((t) => t.id === draft.templateId);
  const outline = draft.outline;
  if (!tpl || !draft.task) return <NoTask onBack={onBack} text="还没有可以生成清单的任务" />;
  const n = outline?.questions.length || 0;
  const patchQ = (fn: (qs: OutlineQuestion[]) => OutlineQuestion[]) => outline && onDraft({ outline: { ...outline, questions: fn(outline.questions) } });
  const updateQ = (i: number, patch: Partial<OutlineQuestion>) => patchQ((qs) => qs.map((q, j) => (j === i ? { ...q, ...patch } : q)));
  const outlineErrors = (outline?.questions || []).flatMap((q, i) => [
    ...(!q.goal.trim() ? [`第 ${i + 1} 题还没写要问什么`] : []),
    ...(!q.ask_variants.some((a) => a.trim()) ? [`第 ${i + 1} 题还没写问法`] : []),
  ]);
  const lockReason = draft.outlineStale ? "任务字段改过了，先按新字段重新生成清单" : outlineErrors[0];

  return (
    <div className="cw-page">
      <PageHd step={STEP_NO.outline} title="这通电话按这份清单问"
        lead={`共 ${n} 题。第一题固定是核实身份，最后一题固定是收尾复述；中间的题可以改问法、调顺序、增删。右边是通话 AI 全程守着的红线。`}
        actions={<>
          <Btn kind="quiet" onClick={onBack}><ArrowLeft {...icon(16)} />上一步</Btn>
          <Btn kind="quiet" onClick={onSaveTemplate} disabled={!outline}><Save {...icon(16)} />存为模板</Btn>
        </>} />

      <div className="cw-cols">
        <Panel
          title={<>问题清单{outline && <span className="cw-muted">{draft.task.company} · {n} 题</span>}</>}
          tools={tpl.fixedOutline ? undefined : <Btn kind="quiet" size="sm" onClick={onRegenerate} disabled={parsing > 0}><RefreshCw {...icon(15)} className={parsing ? "cw-spin" : undefined} />重新生成</Btn>}>
          {!outline ? (
            <Empty icon={<Hash {...icon(32)} />} title={parsing ? "正在生成问题清单…" : "清单还没生成出来"}>可以点「重新生成」，或回到第 2 步核对字段后再试。</Empty>
          ) : (
            <>
              <Body>
                {outline.questions.map((q, i) => {
                  const fixed = i === 0 || i === outline.questions.length - 1;
                  return (
                    <div key={q.id + i} className={fixed ? "cw-q is-fixed" : "cw-q"}>
                      <div className="cw-q-lead"><span className="cw-q-no">{i + 1}</span>{fixed && <span className="cw-badge">固定</span>}</div>
                      <div className="cw-q-body">
                        <input className="cw-input" value={q.goal} aria-label={`第 ${i + 1} 题目标`} placeholder="这一题要拿到什么信息"
                          onChange={(e) => updateQ(i, { goal: e.target.value })} />
                        <div className="cw-q-asks">
                          {q.ask_variants.map((a, j) => (
                            <input key={j} className="cw-input cw-input-sm" value={a} aria-label={`第 ${i + 1} 题问法 ${j + 1}`} placeholder="口语问法"
                              onChange={(e) => updateQ(i, { ask_variants: q.ask_variants.map((x, k) => (k === j ? e.target.value : x)) })} />
                          ))}
                          {q.ask_variants.length < 3 && (
                            <div><Btn kind="quiet" size="sm" onClick={() => updateQ(i, { ask_variants: [...q.ask_variants, ""] })}><Plus {...icon(15)} />再加一种问法</Btn></div>
                          )}
                        </div>
                        <input className="cw-input cw-input-sm" value={q.followup || ""} aria-label={`第 ${i + 1} 题追问`} placeholder="对方答得含糊时怎么追问（可不填）"
                          onChange={(e) => updateQ(i, { followup: e.target.value })} />
                      </div>
                      <div className="cw-q-ops">
                        <button type="button" className="cw-btn cw-btn-quiet cw-btn-sm cw-btn-icon" aria-label="上移" disabled={fixed || i === 1}
                          onClick={() => patchQ((qs) => { const a = [...qs]; [a[i - 1], a[i]] = [a[i], a[i - 1]]; return a; })}><ChevronUp {...icon(16)} /></button>
                        <button type="button" className="cw-btn cw-btn-quiet cw-btn-sm cw-btn-icon" aria-label="下移" disabled={fixed || i === outline.questions.length - 2}
                          onClick={() => patchQ((qs) => { const a = [...qs]; [a[i + 1], a[i]] = [a[i], a[i + 1]]; return a; })}><ChevronDown {...icon(16)} /></button>
                        {!fixed && (
                          <button type="button" className="cw-btn cw-btn-quiet cw-btn-sm cw-btn-icon" aria-label="删除这一题"
                            onClick={() => patchQ((qs) => qs.filter((_, j) => j !== i))}><Trash2 {...icon(16)} /></button>
                        )}
                      </div>
                    </div>
                  );
                })}
                {outlineErrors.length > 0 && <div style={{ marginTop: 14 }}>{outlineErrors.map((e) => <Banner key={e} tone="err">{e}</Banner>)}</div>}
              </Body>
              <div className="cw-panel-ft">
                <span className="cw-muted">{outline.wrapup ? `收尾复述覆盖：${outline.wrapup}` : "收尾时逐项复述已拿到的答复"}</span>
                <Btn size="sm" disabled={n >= 8} onClick={() => patchQ((qs) => [...qs.slice(0, -1), { id: "Q" + (n + 1), goal: "", ask_variants: [""], followup: "" }, qs[qs.length - 1]])}>
                  <Plus {...icon(15)} />加一题
                </Btn>
              </div>
            </>
          )}
        </Panel>

        <div className="cw-stack cw-aside">
          <Panel>
            <div className="cw-aside-title"><ShieldCheck {...icon(16)} />通话红线 · AI 不会做的事</div>
            <Body>
              <p style={{ fontSize: 13.5, color: "var(--ink-2)", lineHeight: 1.65 }}>
                通话 AI 是买方助理，全程只做三件事：<b>提问、记录、要资料</b>。下面这些事它不会做，对方怎么说都不破例。
              </p>
            </Body>
            {tpl.redlines.map((r) => (
              <div className="cw-redline" key={typeof r === "string" ? r : r.title}>
                <Ban />
                <div><b>{typeof r === "string" ? "红线" : r.title}</b><p>{typeof r === "string" ? r : r.rule}</p></div>
              </div>
            ))}
          </Panel>
          <Panel>
            <div className="cw-aside-title"><Lock {...icon(16)} />被反问、被拒绝时这样答</div>
            <Body>
              <ul>
                {tpl.objections.map((o, i) => (
                  <li className="cw-obj" key={o.when}>
                    <div className="cw-obj-when"><i>{String(i + 1).padStart(2, "0")}</i>{o.when}</div>
                    <div className="cw-obj-say">{o.say}</div>
                  </li>
                ))}
              </ul>
              <p className="cw-hint" style={{ marginTop: 12 }}>口径表没覆盖到的，一律「这个我需要跟项目组核对，先记下来，回头给您准话」——不猜、不编、不当场承诺。</p>
            </Body>
          </Panel>
        </div>
      </div>

      <div className="cw-page-ft">
        <Btn kind="quiet" onClick={onBack}><ArrowLeft {...icon(16)} />上一步</Btn>
        <div className="cw-page-ft-notes">
          <span>通话中每一题都会实时判定：已答 / 部分 / 未问 / 拒答，并记下对方原话。</span>
          {lockReason && <span className="cw-err-text">{lockReason}</span>}
        </div>
        <Btn kind="pri" onClick={onDial} disabled={!outline || !!lockReason || parsing > 0}>下一步：拨打电话<ArrowRight {...icon(16)} /></Btn>
      </div>
    </div>
  );
}
