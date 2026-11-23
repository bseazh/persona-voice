"use client";
import { useEffect, useState } from "react";
import { api, Badge, Btn, Drawer, Field, Notice } from "./ui";
import type { CallTemplate } from "@/lib/templates";
import type { LineStatus } from "./shell";

type Speech = { configured: boolean; workspace?: string; voice?: string; speech_rate?: number; asr_test?: { ok: boolean; at?: string } | null; tts_test?: { ok: boolean; at?: string } | null };

// 线路与模型是服务端事实，页面只展示；能改的只有语音凭据/音色/语速和模板。
export function SettingsDrawer({ open, onClose, line, llm, templates, onSaved }: {
  open: boolean; onClose: () => void; line: LineStatus | null; llm: string; templates: CallTemplate[]; onSaved: () => void;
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
      setMsg({ t: "ok", s: "已保存，下一次通话生效。" });
      onSaved();
    } catch (e) { setMsg({ t: "err", s: (e as Error).message }); }
    finally { setBusy(false); }
  }
  async function test(kind: "asr" | "tts") {
    setBusy(true); setMsg(null);
    try {
      if (kind === "tts") {
        const r = await fetch("/api/consult/test-tts", { method: "POST", headers: { "X-Consultation": "1" } });
        if (!r.ok) throw Error((await r.json()).error || "合成失败");
        const blob = await r.blob();
        new Audio(URL.createObjectURL(blob)).play().catch(() => {});
        setMsg({ t: "ok", s: "TTS 测试通过，正在播放示例。" });
      } else {
        setMsg({ t: "ok", s: "ASR 测试需要在「语音」里上传一段录音（演示前已验证可跳过）。" });
      }
    } catch (e) { setMsg({ t: "err", s: (e as Error).message }); }
    finally { setBusy(false); }
  }
  return (
    <Drawer open={open} onClose={onClose} title="设置"
      footer={<><Btn onClick={onClose}>关闭</Btn><Btn kind="pri" onClick={save} disabled={busy || (!key && !speech?.configured)}>保存语音设置</Btn></>}>
      {msg && <Notice tone={msg.t === "ok" ? "ok" : "err"}>{msg.s}</Notice>}
      <details className="cw-grp" open>
        <summary>电话线路</summary>
        <div className="cw-ro"><span>网关手机</span><span>k60-test（唯一）{line?.online ? <Badge tone="ok">在线</Badge> : <Badge tone="err">离线</Badge>}</span></div>
        <div className="cw-ro"><span>SIM 槽位 / 主叫</span><span>SIM {line?.sim ?? 2} · {line?.caller || "由实体 SIM 决定"}</span></div>
        <div className="cw-ro"><span>允许号码</span><span className="cw-mono">{(line?.numbers || []).join(", ") || "未读取"}</span></div>
        <div className="cw-ro"><span>单通上限</span><span>{line?.max_seconds || 600} 秒（收尾预留 40 秒）</span></div>
        <div className="cw-ro"><span>线路检查</span><span>
          <ul className="cw-checks">{(line?.checks || []).map((c) => <li key={c.id} className={c.ok ? "ok" : "bad"}>{c.ok ? "✓" : "✕"} {c.label}<small>{c.detail}</small></li>)}</ul>
        </span></div>
        <p className="cw-muted">线路由服务端 .env 与 Asterisk 路由决定，页面只读；新增号码需同步 dialplan。网关恢复需在服务器运行 <code>scripts/gateway-check.py --cold-restart</code>（USB 连手机）。</p>
      </details>
      <details className="cw-grp">
        <summary>语音</summary>
        <Field label="默认路线"><select disabled><option>MiniMax 流式 · 千问 ASR + 对话模型 + MiniMax TTS</option><option>Qwen 原生全双工</option></select></Field>
        <Field label="千问 Key" hint={speech?.configured ? "已配置；留空保持不变" : "尚未配置"}>
          <input type="password" value={key} onChange={(e) => setKey(e.target.value)} placeholder={speech?.configured ? "••••••••（不修改请留空）" : "粘贴千问 API Key"} autoComplete="off" />
        </Field>
        <Field label="业务空间"><input value={workspace} onChange={(e) => setWorkspace(e.target.value)} placeholder="llm- 开头，留空用官方入口" /></Field>
        <Field label="音色"><input value={voice} onChange={(e) => setVoice(e.target.value)} placeholder="克隆音色 ID，留空用服务端默认" /></Field>
        <Field label="语速"><input value={rate} onChange={(e) => setRate(e.target.value)} placeholder="1.2" /></Field>
        <div className="cw-ro"><span>测试</span><span className="cw-row">
          <Badge tone={speech?.asr_test?.ok ? "ok" : "warn"}>ASR {speech?.asr_test?.ok ? "已通过" : "未测试"}</Badge>
          <Badge tone={speech?.tts_test?.ok ? "ok" : "warn"}>TTS {speech?.tts_test?.ok ? "已通过" : "未测试"}</Badge>
          <Btn kind="quiet" onClick={() => test("tts")} disabled={busy}>播放 TTS</Btn>
        </span></div>
      </details>
      <details className="cw-grp">
        <summary>模型</summary>
        <div className="cw-ro"><span>对话 / 清单 / 报告</span><span>{llm}</span></div>
        <div className="cw-ro"><span>修改方式</span><span className="cw-muted">服务端 .env（LLM_MODEL / DEEPSEEK_BASE_URL），不在页面修改</span></div>
      </details>
      <details className="cw-grp">
        <summary>模板管理（{templates.length}）</summary>
        {templates.map((t) => (
          <div key={t.id} className="cw-tpl">
            <b>{t.title}</b> {t.custom ? <Badge tone="acc">自定义</Badge> : <Badge>内置 v{t.version}</Badge>}
            <div className="cw-muted">
              {t.kind === "inquiry" ? `${t.steps.length} 步 · ${Object.keys(t.cards).length} 组提问卡 · ${t.objections.length} 条口径 · 人物「${t.persona.name}」` : "浏览器语音 / 文字演练"}
            </div>
          </div>
        ))}
        <p className="cw-muted">在任务池改完清单后可「保存为模板」；步骤、口径、红线在 web/lib/templates.ts 维护。</p>
      </details>
      <details className="cw-grp">
        <summary>飞书任务池</summary>
        <div className="cw-ro"><span>多维表格</span><span><a href="https://zhihui-ai.feishu.cn/base/RyDcb6yP6amvKEs4T7qcoq1enbh?table=tblYME0zV4cCfc2t7&view=vewXy2MmT3" target="_blank" rel="noreferrer">打开 ↗</a></span></div>
        <div className="cw-ro"><span>写入方式</span><span className="cw-muted">阶段 A：回传页「写回飞书」复制表格行后粘贴；阶段 B 接入自建应用后自动写入</span></div>
      </details>
    </Drawer>
  );
}
