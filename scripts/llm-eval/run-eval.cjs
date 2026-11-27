// 询价电话首问 · 批量横评主脚本
// 用法：
//   node scripts/llm-eval/run-eval.cjs            # 生成 + 盲评 + 汇总（断点续跑）
//   node scripts/llm-eval/run-eval.cjs gen        # 只跑生成
//   node scripts/llm-eval/run-eval.cjs judge      # 只跑盲评
//   node scripts/llm-eval/run-eval.cjs report     # 只重算汇总（不调 API）
// 纯文本评测，不拨打任何电话。
'use strict';
const fs = require('fs');
const path = require('path');
const CFG = require(path.join(__dirname, process.env.EVAL_CONFIG || './config.cjs'));
const {
  API_URL, API_KEY, MODELS, CASES, PROMPTS,
  buildMessages, judgeMessages, textOf, heuristics, composite,
} = CFG;
const JUDGES = CFG.JUDGES || MODELS;

const DIR = path.join(__dirname, process.env.EVAL_RESULTS_DIR || 'results');
const GEN_FILE = path.join(DIR, 'generations.jsonl');
const JUDGE_FILE = path.join(DIR, 'judgments.jsonl');
const SUMMARY_FILE = path.join(DIR, 'summary.json');
const CONCURRENCY = Number(process.env.EVAL_CONCURRENCY || 6);

fs.mkdirSync(DIR, { recursive: true });

// ---------- jsonl 读写 ----------
function readJsonl(file) {
  if (!fs.existsSync(file)) return [];
  return fs.readFileSync(file, 'utf8').split(/\r?\n/).filter(Boolean).map((l) => {
    try { return JSON.parse(l); } catch { return null; }
  }).filter(Boolean);
}
function appendJsonl(file, obj) {
  fs.appendFileSync(file, JSON.stringify(obj) + '\n');
}
const loadMap = (file, keyFn) => {
  const m = new Map();
  for (const row of readJsonl(file)) if (row && !row.error) m.set(keyFn(row), row);
  return m;
};

// ---------- OpenAI 兼容调用 ----------
async function chat(model, messages, { timeoutMs = 120000 } = {}) {
  let lastErr;
  for (let attempt = 1; attempt <= 4; attempt++) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await fetch(API_URL, {
        method: 'POST',
        signal: ctrl.signal,
        headers: {
          Authorization: `Bearer ${API_KEY}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ model, messages, stream: false }),
      });
      clearTimeout(timer);
      if (res.status === 429 || res.status >= 500) {
        lastErr = new Error(`HTTP ${res.status}`);
      } else if (!res.ok) {
        const body = await res.text().catch(() => '');
        throw new Error(`HTTP ${res.status}: ${body.slice(0, 200)}`);
      } else {
        const data = await res.json();
        const msg = data.choices && data.choices[0] && data.choices[0].message;
        const content = textOf(msg && msg.content);
        if (!content) throw new Error('empty content');
        return content;
      }
    } catch (e) {
      clearTimeout(timer);
      lastErr = e;
    }
    if (attempt < 4) await new Promise((r) => setTimeout(r, attempt * 2000));
  }
  throw lastErr || new Error('unknown error');
}

// ---------- 并发池 ----------
async function pool(items, concurrency, worker) {
  let i = 0;
  const runners = Array.from({ length: Math.min(concurrency, items.length) }, async () => {
    while (i < items.length) {
      const idx = i++;
      await worker(items[idx], idx);
    }
  });
  await Promise.all(runners);
}

// ---------- 阶段 1：生成 ----------
async function phaseGen() {
  const done = loadMap(GEN_FILE, (r) => r.key);
  const tasks = [];
  for (const c of CASES) for (const m of MODELS) for (const p of PROMPTS) {
    const key = `${c.id}|${m.id}|${p.id}`;
    if (!done.has(key)) tasks.push({ key, c, m, p });
  }
  console.log(`[gen] 共 ${tasks.length} 条待生成（已完成 ${done.size}）`);
  let ok = 0, fail = 0;
  await pool(tasks, CONCURRENCY, async (t) => {
    try {
      const output = await chat(t.m.id, buildMessages(t.p, t.c));
      appendJsonl(GEN_FILE, { key: t.key, case: t.c.id, model: t.m.id, prompt: t.p.id, output, ts: Date.now() });
      ok++;
      process.stdout.write(`[gen] ok(${ok}) fail(${fail}) ${t.key}\n`);
    } catch (e) {
      fail++;
      appendJsonl(GEN_FILE, { key: t.key, case: t.c.id, model: t.m.id, prompt: t.p.id, error: String(e.message || e).slice(0, 300), ts: Date.now() });
      console.log(`[gen] FAIL ${t.key}: ${e.message}`);
    }
  });
  console.log(`[gen] 完成：成功 ${ok}，失败 ${fail}`);
}

// ---------- 阶段 2：盲评（6 评委交叉，评委不知道产出模型） ----------
async function phaseJudge() {
  const gens = loadMap(GEN_FILE, (r) => r.key);
  const done = loadMap(JUDGE_FILE, (r) => r.key);
  const tasks = [];
  for (const g of gens.values()) {
    if (g.error) continue;
    const c = CASES.find((x) => x.id === g.case);
    for (const jm of JUDGES) {
      const key = `${g.key}|by:${jm.id}`;
      if (!done.has(key)) tasks.push({ key, g, c, jm });
    }
  }
  console.log(`[judge] 共 ${tasks.length} 条待盲评（已完成 ${done.size}）`);
  let ok = 0, fail = 0;
  await pool(tasks, CONCURRENCY, async (t) => {
    try {
      const raw = await chat(t.jm.id, judgeMessages(t.c, t.g.output));
      const m = raw.match(/\{[\s\S]*\}/);
      if (!m) throw new Error('no json in judge output');
      const s = JSON.parse(m[0]);
      const num = (v, lo, hi) => Math.max(lo, Math.min(hi, Number(v) || 0));
      const scores = {};
      for (const k of ['naturalness', 'ai_flavor_free', 'strategy', 'info_integrity', 'speakability']) {
        if (s[k] !== undefined) scores[k] = num(s[k], 1, 5);
      }
      scores.leak = num(s.leak, 0, 1);
      scores.overall = num(s.overall, 1, 5);
      appendJsonl(JUDGE_FILE, {
        key: t.key, genKey: t.g.key, judge: t.jm.id,
        scores,
        comment: String(s.comment || '').slice(0, 60),
        ts: Date.now(),
      });
      ok++;
      if (ok % 20 === 0) console.log(`[judge] ok=${ok} fail=${fail}`);
    } catch (e) {
      fail++;
      appendJsonl(JUDGE_FILE, { key: t.key, genKey: t.g.key, judge: t.jm.id, error: String(e.message || e).slice(0, 200), ts: Date.now() });
    }
  });
  console.log(`[judge] 完成：成功 ${ok}，失败 ${fail}`);
}

// ---------- 阶段 3：汇总 ----------
function phaseSummary() {
  const gens = loadMap(GEN_FILE, (r) => r.key);
  const judges = readJsonl(JUDGE_FILE).filter((r) => r && r.scores);
  const byGen = new Map();
  for (const j of judges) {
    if (!byGen.has(j.genKey)) byGen.set(j.genKey, []);
    byGen.get(j.genKey).push(j);
  }
  const rows = [];
  for (const g of gens.values()) {
    if (g.error) continue;
    const c = CASES.find((x) => x.id === g.case);
    const h = heuristics(c, g.output);
    const js = byGen.get(g.key) || [];
    const dimKeys = [...new Set(js.flatMap((j) => Object.keys(j.scores || {})))].filter((k) => k !== 'leak');
    const avg = (k) => (js.length ? js.reduce((a, b) => a + (b.scores[k] || 0), 0) / js.length : 0);
    const judgeScores = {
      count: js.length,
      overallAvg: +avg('overall').toFixed(2),
      leakAny: js.some((j) => j.scores.leak === 1),
    };
    for (const k of dimKeys) judgeScores[k + 'Avg'] = +avg(k).toFixed(2);
    const cmp = composite(judgeScores, h);
    const comments = js.map((j) => j.comment).filter(Boolean);
    rows.push({
      key: g.key, case: g.case, caseName: c.name, model: g.model, prompt: g.prompt,
      output: g.output, heuristics: h, judgeScores,
      base: cmp.base, penalty: cmp.penalty, composite: cmp.composite,
      comments: [...new Set(comments)].slice(0, 6),
    });
  }
  const avgBy = (rows, fn) => {
    const m = new Map();
    for (const r of rows) {
      const k = fn(r);
      if (!m.has(k)) m.set(k, []);
      m.get(k).push(r.composite);
    }
    return [...m.entries()]
      .map(([k, arr]) => ({ key: k, composite: +(arr.reduce((a, b) => a + b, 0) / arr.length).toFixed(1), n: arr.length }))
      .sort((a, b) => b.composite - a.composite);
  };
  const summary = {
    generatedAt: new Date().toISOString(),
    totalRows: rows.length,
    modelRank: avgBy(rows, (r) => r.model),
    promptRank: avgBy(rows, (r) => r.prompt),
    comboRank: avgBy(rows, (r) => `${r.model}|${r.prompt}`),
    caseRank: avgBy(rows, (r) => r.case),
    rows: rows.sort((a, b) => b.composite - a.composite),
  };
  fs.writeFileSync(SUMMARY_FILE, JSON.stringify(summary, null, 2));
  console.log(`[summary] ${rows.length} 条 → ${path.relative(process.cwd(), SUMMARY_FILE)}`);
  // 快速预览
  console.log('\n=== 模型榜（跨提示词/场景均分） ===');
  for (const r of summary.modelRank) console.log(`  ${r.key.padEnd(30)} ${r.composite}`);
  console.log('\n=== 模型×提示词榜 ===');
  for (const r of summary.comboRank.slice(0, 10)) console.log(`  ${r.key.padEnd(50)} ${r.composite}`);
}

(async () => {
  const phase = (process.argv[2] || 'all').toLowerCase();
  const t0 = Date.now();
  if (phase === 'all' || phase === 'gen') await phaseGen();
  if (phase === 'all' || phase === 'judge') await phaseJudge();
  if (phase === 'all' || phase === 'judge' || phase === 'report') phaseSummary();
  console.log(`全部完成，耗时 ${((Date.now() - t0) / 1000).toFixed(0)}s`);
})().catch((e) => { console.error('FATAL', e); process.exit(1); });
