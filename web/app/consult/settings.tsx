"use client";
import { useEffect, useState, type ReactNode } from "react";
import { Bot, CircleAlert, CircleCheck, FileText, Radio, Table2, Wrench } from "lucide-react";
import { api, Badge, Banner, Btn, Field, Sheet, icon } from "./ui";
import type { CallTemplate } from "@/lib/templates";
import { FEISHU_TABLES, feishuTableUrl } from "@/lib/feishu-schema";
import { CHECK_LABEL, maskPhone, type LineStatus } from "./shell";

type Speech = { configured: boolean; workspace?: string; voice?: string; speech_rate?: number; asr_test?: { ok: boolean; at?: string } | null; tts_test?: { ok: boolean; at?: string } | null };
export type SettingsTab = "line" | "speech" | "template" | "feishu" | "tech";
const TABS: { id: SettingsTab; label: string; icon: ReactNode }[] = [
  { id: "line", label: "电话线路", icon: <Radio {...icon(16)} /> },
  { id: "speech", label: "语音", icon: <Bot {...icon(16)} /> },
  { id: "template", label: "通话模板", icon: <FileText {...icon(16)} /> },
  { id: "feishu", label: "飞书任务池", icon: <Table2 {...icon(16)} /> },
  { id: "tech", label: "技术细节", icon: <Wrench {...icon(16)} /> },
];

// 线路与模型是服务端事实，页面只展示；能改的只有语音凭据、音色、语速。
export function Settings({ open, tab, onTab, onClose, line, llm, templates, onSaved }: {
  open: boolean; tab: SettingsTab; onTab: (t: SettingsTab) => void; onClose: () => void;
  line: LineStatus | null; llm: string; templates: CallTemplate[]; onSaved: () => void;
}) {
  const [speech, setSpeech] = useState<Speech | null>(null);
  const [key, setKey] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [voice, setVoice] = useState("");
  const [rate, setRate] = useState("1.2");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ t: "ok" | "err"; s: string } | null>(null);
  useEffect(() => {
    if (!open) return;
    setMsg(null);
    api("speech").then((v) => {
      setSpeech(v);
      setWorkspace(v.workspace || "");
      setVoice(v.voice || "");
      setRate(String(v.speech_rate || 1.2));
    }).catch((e) => setMsg({ t: "err", s: e.message }));
  }, [open]);
  async function save() {
    setBusy(true); setMsg(null);
    try {
      await api("speech", { key: key || undefined, workspace, voice, speechRate: Number(rate) });
      setKey("");
      setMsg({ t: "ok", s: "语音设置已保存，下一通电话生效。" });
      onSaved();
    } catch (e) { setMsg({ t: "err", s: (e as Error).message }); }
    finally { setBusy(false); }
  }
  async function play() {
    setBusy(true); setMsg(null);
    try {
      const r = await fetch("/api/consult/test-tts", { method: "POST", headers: { "X-Consultation": "1" } });
      if (!r.ok) throw Error((await r.json()).error || "合成失败");
      new Audio(URL.createObjectURL(await r.blob())).play().catch(() => {});
      setMsg({ t: "ok", s: "正在播放示例语音。" });
    } catch (e) { setMsg({ t: "err", s: (e as Error).message }); }
    finally { setBusy(false); }
  }
  const agentOk = line?.checks?.find((c) => c.id === "agent")?.ok;
  const checks = line?.checks || [];

  return (
    <Sheet open={open} onClose={onClose} title="设置" tabs={TABS.map(({ id, label }) => ({ id, label }))} tab={tab} onTab={(id) => onTab(id as SettingsTab)}
      foot={<>
        <span className="cw-grow">{msg && <span className={msg.t === "ok" ? "cw-muted" : "cw-err-text"} role="status">{msg.s}</span>}</span>
        <Btn kind="quiet" onClick={onClose}>关闭</Btn>
        {tab === "speech" && <Btn kind="pri" onClick={save} disabled={busy || (!key && !speech?.configured)}>保存语音设置</Btn>}
      </>}>
      {tab === "line" && (
        <div className="cw-set-sec">
          <h3><Radio {...icon(17)} />电话线路</h3>
          <p>真实拨打靠一台插着 SIM 卡的网关手机。这里显示它此刻的状态。</p>
          <dl className="cw-kv">
            <dt className="k">网关手机</dt><dd className="v"><span className={line?.online ? "" : "cw-err-text"}>{line?.online ? "在线，可以拨打" : "离线，暂时不能拨打"}</span></dd>
            <dt className="k">主叫号码</dt><dd className="v cw-mono">SIM {line?.sim ?? 2} · {maskPhone(line?.caller)}</dd>
            <dt className="k">线路</dt><dd className="v">{line?.busy ? "占用中（有电话在进行）" : "空闲"}</dd>
            <dt className="k">单通上限</dt><dd className="v">{Math.round((line?.max_seconds || 600) / 60)} 分钟；剩 40 秒时自动收尾</dd>
            <dt className="k">通话 AI</dt><dd className="v">{agentOk ? "正常" : "未就绪"}</dd>
          </dl>
          {!line?.online && (
            <div style={{ margin: "14px 0 0" }}><Banner tone="warn">网关手机离线：把手机连上网络、保持「Voice SIP Agent」应用在前台，几十秒后会自动恢复。离线期间仍可做文字和语音演练。</Banner></div>
          )}
          {checks.length > 0 && (
            <ul className="cw-ready" style={{ marginTop: 16 }}>
              {checks.map((c) => (
                <li key={c.id} className={c.ok ? "ok" : "bad"}>
                  {c.ok ? <CircleCheck {...icon(17)} /> : <CircleAlert {...icon(17)} />}
                  <span><b>{CHECK_LABEL[c.id] || c.label}</b>{!c.ok && c.detail && <small>{c.detail}</small>}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {tab === "speech" && (
        <div className="cw-set-sec">
          <h3><Bot {...icon(17)} />语音</h3>
          <p>通话 AI 的「嗓音」。改完点「保存语音设置」，下一通电话生效。</p>
          <div className="cw-form-grid">
            <Field label="千问 Key" hint={speech?.configured ? "已保存；不修改就留空" : "还没有保存"}>
              <input className="cw-input" type="password" value={key} autoComplete="off" placeholder={speech?.configured ? "••••••••（不修改请留空）" : "粘贴千问 API Key"} onChange={(e) => setKey(e.target.value)} />
            </Field>
            <Field label="语速" hint="1.0 正常，1.2 稍快，范围 0.5–2">
              <input className="cw-input mono" value={rate} placeholder="1.2" onChange={(e) => setRate(e.target.value)} />
            </Field>
            <Field label="业务空间" hint="llm- 开头的空间 ID；不确定就留空">
              <input className="cw-input" value={workspace} placeholder="留空使用默认入口" onChange={(e) => setWorkspace(e.target.value)} />
            </Field>
            <Field label="音色" hint="留空用服务端默认音色">
              <input className="cw-input" value={voice} placeholder="默认音色" onChange={(e) => setVoice(e.target.value)} />
            </Field>
          </div>
          <div className="cw-row" style={{ marginTop: 16 }}>
            <Badge tone={speech?.asr_test?.ok ? "ok" : undefined}>语音识别 {speech?.asr_test?.ok ? "已验证" : "未单独验证"}</Badge>
            <Badge tone={speech?.tts_test?.ok ? "ok" : undefined}>语音合成 {speech?.tts_test?.ok ? "已验证" : "未单独验证"}</Badge>
            <Btn size="sm" onClick={play} disabled={busy}>试听合成语音</Btn>
          </div>
          <p className="cw-hint" style={{ marginTop: 12 }}>实时通话效果以实际拨打为准；这里的验证只是确认凭据可用。</p>
        </div>
      )}

      {tab === "template" && (
        <div className="cw-set-sec">
          <h3><FileText {...icon(17)} />通话模板</h3>
          <p>模板决定了 AI 怎么开场、问什么、遇到反问怎么答、哪些事不能做。在第 3 步把清单改好后可以「存为模板」复用。</p>
          {templates.map((t) => (
            <div key={t.id} className="cw-tpl">
              <b>{t.title}</b>
              {t.custom ? <span className="cw-badge cw-badge-acc">自定义</span> : <span className="cw-badge">内置 · 第 {t.version} 版</span>}
              <p>{t.kind === "inquiry" ? `${t.steps.length} 步通话流程 · ${Object.keys(t.cards).length} 组品类提问卡 · ${t.objections.length} 条应对口径 · ${t.redlines.length} 条红线` : "不按清单走的自由对话"}</p>
            </div>
          ))}
        </div>
      )}

      {tab === "feishu" && (
        <div className="cw-set-sec">
          <h3><Table2 {...icon(17)} />飞书任务池</h3>
          <p>任务和通话结果的总账。两张表：「询价任务」和「通话记录」。</p>
          <div className="cw-row">
            <a className="cw-btn" href={feishuTableUrl("tasks")} target="_blank" rel="noreferrer">打开「{FEISHU_TABLES.tasks.name}」表</a>
            <a className="cw-btn" href={feishuTableUrl("calls")} target="_blank" rel="noreferrer">打开「{FEISHU_TABLES.calls.name}」表</a>
          </div>
          <dl className="cw-kv" style={{ marginTop: 16 }}>
            <dt className="k">写入方式</dt><dd className="v">由操作员运行同步：每通电话的两份文件作为附件、四段式回传按字段写入。打完自动写入需要接入飞书自建应用，尚未开通。</dd>
            <dt className="k">在哪看</dt><dd className="v">工作台第 5 步「任务池」有字段说明和每通电话的写入状态。</dd>
          </dl>
        </div>
      )}

      {tab === "tech" && (
        <div className="cw-set-sec">
          <h3><Wrench {...icon(17)} />技术细节</h3>
          <p>给维护的人看。线路、模型这些由服务端配置，不在页面上改。</p>
          <dl className="cw-kv">
            <dt className="k">对话模型</dt><dd className="v cw-mono">{llm}</dd>
            <dt className="k">线路来源</dt><dd className="v">服务端环境变量与 Asterisk 拨号计划；新增号码需同步拨号计划</dd>
            <dt className="k">网关恢复</dt><dd className="v">USB 连手机后运行 <code>scripts/gateway-check.py --cold-restart</code></dd>
            <dt className="k">模板维护</dt><dd className="v">步骤、口径、红线在 <code>web/lib/templates.ts</code></dd>
            <dt className="k">模型切换</dt><dd className="v">服务端 <code>LLM_MODEL</code> 与 <code>DEEPSEEK_BASE_URL</code></dd>
          </dl>
        </div>
      )}
    </Sheet>
  );
}
