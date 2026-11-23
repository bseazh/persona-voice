"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import ProjectForm from "./project-form";
import { procurementId } from "@/lib/procurement";
import { inquiryId, inquiryCategories } from "@/lib/inquiry";

type TaskCard = {
  company: string; contact: string; phone: string; phone_note: string;
  category: string; first_question: string; context: string;
};
type Line = {
  voice_route: string;
  caller: string;
  sim: number;
  recipient: string;
  numbers: string[];
  max_seconds: number;
  dial_enabled: boolean;
  reason: string;
  checked_at: string;
  checks: { id: string; label: string; ok: boolean; detail: string }[];
};
async function request(path: string, body?: object) {
  const r = await fetch("/api/consult/" + path, {
    method: body ? "POST" : "GET",
    headers: body
      ? { "Content-Type": "application/json", "X-Consultation": "1" }
      : {},
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  const v = await r.json();
  if (!r.ok) throw Error(v.error || "请求失败");
  return v;
}
export default function PhoneDial({
  onStarted,
}: {
  onStarted: (id: string) => Promise<unknown>;
}) {
  const [line, setLine] = useState<Line | null>(null),
    [number, setNumber] = useState(""),
    [brief, setBrief] = useState(""),
    [useOutline, setUseOutline] = useState(true),
    [taskText, setTaskText] = useState(""),
    [task, setTask] = useState<TaskCard | null>(null),
    [taskBusy, setTaskBusy] = useState(false),
    [taskError, setTaskError] = useState(""),
    [title, setTitle] = useState("电话自由对话");
  const [voiceRoute, setVoiceRoute] = useState("pipeline");
  const [businessTemplate,setBusinessTemplate]=useState(procurementId);
  const [project,setProject]=useState<Record<string,string>>({});
  const [consent, setConsent] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const pending = useRef<{
    requestId: string;
    number: string;
    title: string;
    voiceRoute: string;
    template: string;
    project: Record<string,string>;
    task?: TaskCard;
    brief: string;
    useOutline: boolean;
  } | null>(null);
  const initializedRecipient = useRef(false);
  const refresh = useCallback(async () => {
    try {
      const next = await request("line?route=" + voiceRoute);
      setLine(next);
      if (!initializedRecipient.current) {
        setNumber((current) => current || next.recipient);
        initializedRecipient.current = true;
      }
      setError("");
    } catch (e) {
      setLine(null);
      setError(String(e));
    }
  }, [voiceRoute]);
  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), 10000);
    return () => clearInterval(timer);
  }, [refresh]);
  async function parseTask() {
    setTaskBusy(true);
    setTaskError("");
    try {
      const r = await request("inquiry-parse", { text: taskText });
      const t = r.task as TaskCard;
      setTask(t);
      if (t.phone) setNumber(t.phone);
    } catch (e) {
      setTaskError(e instanceof Error ? e.message : String(e));
    } finally {
      setTaskBusy(false);
    }
  }
  async function dial() {
    if (
      !pending.current &&
      !confirm(
        `将通过 SIM 2 拨打 ${number}，最长约 180 秒。确认接听方已准备好？`,
      )
    )
      return;
    setBusy(true);
    setError("");
    pending.current ??= { requestId: crypto.randomUUID(), number, title, voiceRoute,template:businessTemplate,project:{...project},...(businessTemplate===inquiryId && task ? {task} : {}),brief,useOutline };
    const payload = pending.current;
    try {
      const result = await request("phone-dial", {
        ...payload,
        brief,
        sim: 2,
        consent,
      });
      await onStarted(result.id);
      pending.current = null;
    } catch (e) {
      setError(
        (e instanceof Error ? e.message : String(e)) +
          "。重试将使用同一请求编号，不会重复拨号。",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="cw-kicker">PHONE CONSULTATION</div>
      <h1>拨打咨询电话</h1>
      <p>检查线路 → 拨打 → 实时对话 → 结束归档。管理接口仅服务器本机可访问。</p>
      <div className="cw-grid">
        <section>
          <h2>咨询与接听方</h2>
          <label>语音路线
            <select value={voiceRoute} disabled={busy || !!pending.current}
              onChange={(e) => { setLine(null); setVoiceRoute(e.target.value); }}>
              <option value="pipeline">原路线 · ASR + DeepSeek + TTS</option>
              <option value="pipeline-mimo">新路线 · 千问 ASR + DeepSeek + MiMo TTS</option>
              <option value="pipeline-mimo-all">实验路线 · MiMo ASR + DeepSeek + MiMo TTS</option>
              <option value="pipeline-minimax">新路线 · 千问 ASR + DeepSeek + MiniMax 流式 TTS</option>
              <option value="qwen-realtime">新路线 · Qwen 原生全双工（试用）</option>
              <option value="minimax-realtime">试用 · MiniMax 端到端全双工</option>
              <option value="doubao-realtime">新路线 · 豆包 Seeduplex 全双工（待验收）</option>
              <option value="baidu-realtime">新路线 · 百度 Lite（接通后请先说话）</option>
            </select>
          </label>
          <label>
            咨询模板
            <select value={businessTemplate} onChange={e=>setBusinessTemplate(e.target.value)} disabled={busy || !!pending.current}>
              <option value={procurementId}>采购供应商沟通 v1</option>
              <option value={inquiryId}>询价任务 · 分拣产线首轮询价</option>
              <option value="free-chat-v1">自由对话测试 v1</option>
            </select>
          </label>
          {businessTemplate===procurementId && <ProjectForm value={project} onChange={setProject} disabled={busy || !!pending.current}/>}
          {businessTemplate===inquiryId && (
            <div>
              <label>
                粘贴询价任务（一段话即可：公司、联系人电话、品类、要问什么）
                <textarea
                  value={taskText}
                  rows={4}
                  maxLength={1500}
                  disabled={busy || taskBusy || !!pending.current}
                  onChange={(e) => setTaskText(e.target.value)}
                  placeholder="例：打给佛山燊辉智能，冯生 18925966706，并联机械臂。先测 1 台，在 800mm 皮带做吸盘跟踪抓取，参考 SHZN-1600，问方案和报价。"
                />
              </label>
              <button type="button" onClick={() => void parseTask()}
                disabled={taskBusy || taskText.trim().length < 10 || busy || !!pending.current}>
                {taskBusy ? "解析中…" : "AI 生成任务卡"}
              </button>
              {taskError && <small>{taskError}</small>}
              {task && (
                <div>
                  <small>任务卡已生成（可修改，拨号前请过目）：</small>
                  <label>公司<input value={task.company} disabled={busy || !!pending.current} onChange={(e) => setTask({ ...task, company: e.target.value })} /></label>
                  <label>联系人<input value={task.contact} disabled={busy || !!pending.current} onChange={(e) => setTask({ ...task, contact: e.target.value })} /></label>
                  <label>品类
                    <select value={task.category} disabled={busy || !!pending.current} onChange={(e) => setTask({ ...task, category: e.target.value })}>
                      <option value="">未指定</option>
                      {inquiryCategories.map((c) => <option key={c} value={c}>{c}</option>)}
                    </select>
                  </label>
                  <label>首问<textarea value={task.first_question} rows={2} maxLength={120} disabled={busy || !!pending.current} onChange={(e) => setTask({ ...task, first_question: e.target.value })} /></label>
                  <label>背景要点<textarea value={task.context} rows={3} maxLength={600} disabled={busy || !!pending.current} onChange={(e) => setTask({ ...task, context: e.target.value })} /></label>
                  <small>号码备注：{task.phone_note || "无"}；接听号码已自动填充，可修改。</small>
                </div>
              )}
            </div>
          )}
          <small>内容只作为通话资料；模型根据真实回答生成报告。</small>
          <label>
            咨询标题
            <input
              value={title}
              disabled={busy || !!pending.current}
              onChange={(e) => setTitle(e.target.value)}
            />
          </label>
          <label>
            接听号码
            <input
              inputMode="tel"
              value={number}
              disabled={busy || !!pending.current}
              onChange={(e) => setNumber(e.target.value.replace(/\s/g, ""))}
            />
          </label>
          <label>
            今日通话要点（选填；粘贴今天要讲的内容，AI 将按要点提问）
            <textarea
              value={brief}
              rows={3}
              maxLength={2000}
              disabled={busy || !!pending.current}
              onChange={(e) => setBrief(e.target.value)}
              placeholder="例如：今天重点谈交期能否压缩、密封加强版的加价……"
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={useOutline}
              disabled={busy || !!pending.current}
              onChange={(e) => setUseOutline(e.target.checked)}
            />{" "}
            动态问题大纲（LLM 按要点生成个性化问题清单；失败自动回退固定六问）
          </label>
          <p>配置主叫：{line?.caller || "未读取"} · SIM 2（逻辑槽位 1）；实际号码以 SIM 和接听端来电显示为准</p>
          <small>
            主叫号码由实体 SIM 决定。网页不远程切换卡槽。允许号码：
            {line?.numbers.join("、") || "等待服务器检查"}
          </small>
          <label>
            <input
              type="checkbox"
              checked={consent}
              disabled={busy}
              onChange={(e) => setConsent(e.target.checked)}
            />
            我已获得拨号授权；AI 开场将说明文字保存并征求参与同意。
          </label>
          <button
            disabled={
              busy ||
              !consent ||
              (businessTemplate===inquiryId && (!task || !task.company || !/^1[0-9]{10}$/.test(task.phone || number))) ||
              (!pending.current &&
                (!line?.dial_enabled || line.voice_route !== voiceRoute || (!line.numbers.includes(number) && businessTemplate!==inquiryId)))
            }
            onClick={() => void dial()}
          >
            {busy
              ? "正在提交…"
              : pending.current
                ? "查询或重试同一请求"
                : "拨打并进入实时对话"}
          </button>
          {error && (
            <p role="alert" className="cw-error">
              {error}
            </p>
          )}
        </section>
        <section>
          <h2>拨打前检查</h2>
          {line?.checks.map((check) => (
            <div key={check.id} className="cw-check">
              <strong>
                {check.ok ? "✓" : "○"} {check.label}
              </strong>
              <p>{check.detail}</p>
            </div>
          ))}
          <p>{line?.reason || "正在读取线路状态…"}</p>
          <small>
            检查通过不代表运营商或模型不会临时失败；完整链路以实际通话为准。最长{" "}
            {line?.max_seconds || 180} 秒。
          </small>
          <button
            className="cw-secondary"
            disabled={busy}
            onClick={() => void refresh()}
          >
            重新检查
          </button>
        </section>
      </div>
    </>
  );
}
