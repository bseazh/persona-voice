// 时延基准 v1：3 模型 × 5 条件（典型轮/长上下文/超长上下文/长输出/并发压力）
// 指标：TTFT_any（首 chunk）、TTFT_content（首可见内容，语音场景用户感知）、总时延、吐字速度 tok/s、reasoning 占用
// 全部走流式 SSE（真实语音管线形态）。纯文本基准，不拨打任何电话。
'use strict';
const fs = require('fs');
const path = require('path');
const { API_URL, API_KEY, MODELS } = require('./config-v3.cjs');

const DIR = path.join(__dirname, process.env.EVAL_RESULTS_DIR || 'results-v3');
const OUT = path.join(DIR, 'latency.jsonl');
const MODELS3 = MODELS; // GLM / DeepSeek / 豆包
const SYS_P2 = require('./config-v3.cjs').PROMPTS.find((p) => p.id === 'P2').system;

// ---------- 条件输入构造 ----------
// 真实对话素材（取自 v3 生成结果，保证真实性）
function loadRealTurns() {
  const f = path.join(DIR, 'generations.jsonl');
  const rows = fs.readFileSync(f, 'utf8').trim().split('\n').map((l) => { try { return JSON.parse(l); } catch { return null; } }).filter(Boolean);
  return rows.filter((r) => !r.error).map((r) => r.output);
}
const TURNS = loadRealTurns();
const pad = (arr, n) => Array.from({ length: n }, (_, i) => arr[i % arr.length]);

function historyBlock(nTurns) {
  const t = pad(TURNS, nTurns);
  const lines = [];
  for (let i = 0; i < nTurns; i++) lines.push(i % 2 === 0 ? `供应商：${t[i]}` : `你：${t[i]}`);
  return lines.join('\n');
}
// KB 风格填充块（模拟检索注入的资料长度）
const KB_BLOCK = `【内部资料·检索注入】塔式工作站企业租赁常见条款：1) 经营性租赁通常含设备送装与租期内保修，押金按设备价值的 10%-20% 收取，退机验收后 7-15 个工作日退还；2) GPU 型号按实供代差报价，4090 与 4070 价差通常在 40%-80%；3) 提前退租一般按剩余租期的 20%-50% 收违约金，或按已履行租期重算月单价；4) 续租优先按原合同价顺延，行情上涨时部分供应商上调 5%-15%；5) 企业客户可开 13% 增值税专用发票，含税报价需确认是否含运费与上门安装；6) 备用机政策：故障停机超 24 小时可申请同档或降档备用机，运费由责任方承担；7) 系统与软件：可预装 Ubuntu 24.04 或 Windows11 Pro，阵列与网卡驱动调试一般免费一次；8) 交付：深圳本地现货 1-3 个工作日，调货 7-30 天；9) 最低起租量：单台可租，季度以上租期月单价更低；10) 设备来源：全新采购或租期回收机，租用机需在合同中注明使用时长与成色标准。`;
const CONFIG_BLOCK = `【本轮询价配置】低配：RTX 4070 12GB 显卡；高配：RTX 4090 24GB；两档均需 128GB（4×32GB DDR5-5600）内存、1TB M.2 系统盘、另配 4TB 3.5 寸 SATA 机械盘与 7.68TB 企业级 SATA SSD、四口网卡；参考机型联想 ThinkStation P3（750W/1100W）或戴尔 Precision 3680；深圳交付，租期半年或一年两档，月付或一次付清。`;

function buildInput(kind) {
  const sys = SYS_P2;
  let user = '';
  if (kind === 'A') {
    user = `【通话对象】供应商租赁业务员\n【之前的对话】\n供应商：你好，优易电脑租赁。\n你：您好，我们是觅拓的，想租台工作站放深圳现场用。\n供应商：可以啊，企业租没问题，您说下具体需求。\n【对方刚说】可以啊，企业租没问题，您说下具体需求。\n【内部备注（绝不可以说出口）】无\n【这一轮的目标】一句话讲两档配置：低配 4070 12G、高配 4090 24G，都要 128G 内存、三块盘、四口网卡，租半年或一年；问能配哪档。\n【本轮字数上限】55 字\n请写出这一轮你说的话，只输出这句话本身。`;
  } else if (kind === 'B' || kind === 'C') {
    const turns = kind === 'B' ? 14 : 40;
    const kb = kind === 'C' ? KB_BLOCK.repeat(3) : KB_BLOCK;
    user = `${CONFIG_BLOCK}\n${kb}\n【通话对象】供应商租赁业务员\n【之前的完整对话】\n${historyBlock(turns)}\n【对方刚说】那个，你们到底要哪一档？定了我好去库房看货。\n【内部备注（绝不可以说出口）】网页参照价 488-555 元/月。\n【这一轮的目标】回答对方：我们两档都要报，先按 4090 档给个含税月租和押金口径，今天内给答复就行。\n【本轮字数上限】55 字\n请写出这一轮你说的话，只输出这句话本身。`;
  } else if (kind === 'D') {
    user = `【通话对象】供应商租赁业务员\n【之前的对话】\n${historyBlock(8)}\n【对方刚说】行，那今天先这样，你要的数我回去算一下。\n【这一轮的目标】通话收尾：请对方回头发一份 250-350 字的完整汇总，包含两档配置、半年与一年两档月租、押金与退还、附加费用、保修与备用机政策的完整复述，发给对方确认。\n【本轮字数上限】400 字\n请写出这一轮你要说的话（长输出，用于测吞吐），直接输出全文。`;
  } else if (kind === 'E') {
    return buildInput('A'); // 并发压力复用典型轮
  }
  return [
    { role: 'system', content: sys },
    { role: 'user', content: user },
  ];
}

// ---------- 流式调用与计时 ----------
async function timedChat(model, messages, { timeoutMs = 180000 } = {}) {
  const t0 = Date.now();
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  let ttftAny = null, ttftContent = null, out = '', deltas = 0, reasoningChars = 0, usage = null, firstReasoning = null;
  try {
    const res = await fetch(API_URL, {
      method: 'POST', signal: ctrl.signal,
      headers: { Authorization: `Bearer ${API_KEY}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ model, messages, stream: true, stream_options: { include_usage: true } }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, idx).trim();
        buf = buf.slice(idx + 1);
        if (!line.startsWith('data:')) continue;
        const payload = line.slice(5).trim();
        if (payload === '[DONE]') continue;
        let j;
        try { j = JSON.parse(payload); } catch { continue; }
        if (j.usage) usage = j.usage;
        const d = j.choices && j.choices[0] && j.choices[0].delta;
        if (!d) continue;
        deltas++;
        if (ttftAny === null) ttftAny = Date.now() - t0;
        if (d.reasoning_content) { if (firstReasoning === null) firstReasoning = Date.now() - t0; reasoningChars += d.reasoning_content.length; }
        if (d.content) {
          if (ttftContent === null) ttftContent = Date.now() - t0;
          out += d.content;
        }
      }
    }
    clearTimeout(timer);
    const total = Date.now() - t0;
    const genMs = Math.max(total - (ttftContent ?? ttftAny ?? total), 1);
    return {
      model, ttftAny, ttftContent, firstReasoning, total,
      outChars: [...out].length, deltas, reasoningChars,
      approxTok: usage ? (usage.completion_tokens || null) : null,
      promptTok: usage ? (usage.prompt_tokens || null) : null,
      reasoningTok: usage && usage.completion_tokens_details ? (usage.completion_tokens_details.reasoning_tokens || 0) : null,
      tps: +(deltas / (genMs / 1000)).toFixed(1),
      ok: !!ttftContent,
    };
  } catch (e) {
    clearTimeout(timer);
    return { model, error: String(e.message || e).slice(0, 200), ok: false };
  }
}

// ---------- 执行计划 ----------
const PLAN = [];
for (const m of MODELS3) {
  for (let i = 0; i < 6; i++) PLAN.push({ kind: 'A', model: m.id, tag: `A${i + 1}` });
  for (let i = 0; i < 5; i++) PLAN.push({ kind: 'B', model: m.id, tag: `B${i + 1}` });
  for (let i = 0; i < 5; i++) PLAN.push({ kind: 'C', model: m.id, tag: `C${i + 1}` });
  for (let i = 0; i < 5; i++) PLAN.push({ kind: 'D', model: m.id, tag: `D${i + 1}` });
}

async function runPlan() {
  const done = new Set();
  if (fs.existsSync(OUT)) {
    for (const l of fs.readFileSync(OUT, 'utf8').split('\n').filter(Boolean)) {
      try { const r = JSON.parse(l); if (r && r.ok && !r.error) done.add(r.tag + '|' + r.model); } catch {}
    }
  }
  const tasks = PLAN.filter((t) => !done.has(t.tag + '|' + t.model));
  console.log(`[latency] 待跑 ${tasks.length}（已完成 ${done.size}）`);
  let i = 0, ok = 0, fail = 0;
  async function worker() {
    while (i < tasks.length) {
      const t = tasks[i++];
      const messages = buildInput(t.kind);
      const r = await timedChat(t.model, messages);
      r.kind = t.kind; r.tag = t.tag;
      fs.appendFileSync(OUT, JSON.stringify(r) + '\n');
      if (r.ok) { ok++; console.log(`[lat] ok=${ok} fail=${fail} ${t.kind} ${t.model} ttft=${r.ttftContent}ms total=${r.total}ms tps=${r.tps} reason=${r.reasoningChars}ch`); }
      else { fail++; console.log(`[lat] FAIL ${t.tag} ${t.model}: ${r.error}`); }
    }
  }
  await Promise.all(Array.from({ length: 4 }, worker));
  console.log(`[latency] 单流完成 ok=${ok} fail=${fail}`);
}

// 并发压力波：每模型 顺序6 + 并发5×2 + 并发10×1
async function runWaves() {
  const WAVE_TAG = (m, c, k, j) => `E|${m}|c${c}|${k}${j}`;
  const done = new Set();
  if (fs.existsSync(OUT)) {
    for (const l of fs.readFileSync(OUT, 'utf8').split('\n').filter(Boolean)) {
      try { const r = JSON.parse(l); if (r && r.ok && r.wave) done.add(r.wave); } catch {}
    }
  }
  for (const m of MODELS3) {
    // 顺序 6（基线，无并发）
    for (let j = 1; j <= 6; j++) {
      const tag = WAVE_TAG(m.id, 1, 's', j);
      if (done.has(tag)) continue;
      const r = await timedChat(m.id, buildInput('E'));
      r.kind = 'E'; r.tag = `E-s${j}`; r.wave = tag; r.conc = 1;
      fs.appendFileSync(OUT, JSON.stringify(r) + '\n');
      console.log(`[wave] ${m.id} c=1 #${j}: ttft=${r.ttftContent}ms`);
    }
    // 并发 5 × 2 波
    for (let w = 1; w <= 2; w++) {
      const jobs = Array.from({ length: 5 }, (_, k) => k + 1).filter((j) => !done.has(WAVE_TAG(m.id, 5, 'w' + w, j)));
      if (!jobs.length) continue;
      const rs = await Promise.all(jobs.map(async (j) => {
        const r = await timedChat(m.id, buildInput('E'));
        r.kind = 'E'; r.tag = `E-c5w${w}-${j}`; r.wave = WAVE_TAG(m.id, 5, 'w' + w, j); r.conc = 5;
        fs.appendFileSync(OUT, JSON.stringify(r) + '\n');
        return r;
      }));
      const okR = rs.filter((r) => r.ok);
      console.log(`[wave] ${m.id} c=5 wave${w}: ttft p50=${pct(okR.map((r) => r.ttftContent), 50)}ms max=${Math.max(...okR.map((r) => r.ttftContent))}ms`);
    }
    // 并发 10 × 1 波
    {
      const jobs = Array.from({ length: 10 }, (_, k) => k + 1).filter((j) => !done.has(WAVE_TAG(m.id, 10, 'w1', j)));
      if (jobs.length) {
        const rs = await Promise.all(jobs.map(async (j) => {
          const r = await timedChat(m.id, buildInput('E'));
          r.kind = 'E'; r.tag = `E-c10-${j}`; r.wave = WAVE_TAG(m.id, 10, 'w1', j); r.conc = 10;
          fs.appendFileSync(OUT, JSON.stringify(r) + '\n');
          return r;
        }));
        const okR = rs.filter((r) => r.ok);
        console.log(`[wave] ${m.id} c=10: ttft p50=${pct(okR.map((r) => r.ttftContent), 50)}ms max=${Math.max(...okR.map((r) => r.ttftContent))}ms`);
      }
    }
  }
}
function pct(arr, p) {
  const a = arr.filter(Number.isFinite).sort((x, y) => x - y);
  if (!a.length) return '-';
  return Math.round(a[Math.min(a.length - 1, Math.ceil((p / 100) * a.length) - 1)]);
}

(async () => {
  const phase = process.argv[2] || 'all';
  const t0 = Date.now();
  if (phase === 'all' || phase === 'plan') await runPlan();
  if (phase === 'all' || phase === 'waves') await runWaves();
  console.log(`全部完成 ${((Date.now() - t0) / 1000).toFixed(0)}s`);
})().catch((e) => { console.error('FATAL', e); process.exit(1); });
