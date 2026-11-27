// 时延报告：KPI + TTFT 对比 + 长上下文趋势 + 长输出吞吐 + 并发压力（纯 CSS 图表）
// 产出 results-v3/parts-l/part-*.html + report-latency.html
'use strict';
const fs = require('fs');
const path = require('path');
const { MODELS } = require('./config-v3.cjs');

const DIR = path.join(__dirname, process.env.EVAL_RESULTS_DIR || 'results-v3');
const rows = fs.readFileSync(path.join(DIR, 'latency.jsonl'), 'utf8').trim().split('\n')
  .map((l) => { try { return JSON.parse(l); } catch { return null; } }).filter((r) => r && r.ok);

const label = (id) => (MODELS.find((m) => m.id === id) || {}).label || id;
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const MODEL_COLOR = { 'glm-5.3-flash': '#0a84ff', 'DeepSeek-V4.1-Flash-1017': '#30b15c', 'doubao-seed-2-0-mini-260428': '#c47312' };

const by = (pred) => rows.filter(pred);
const med = (a) => { const s = a.filter(Number.isFinite).sort((x, y) => x - y); return s.length ? s[Math.floor(s.length / 2)] : NaN; };
const mx = (a) => { const s = a.filter(Number.isFinite); return s.length ? Math.max(...s) : NaN; };
const K_LABEL = { A: '典型短轮', B: '长上下文', C: '超长上下文', D: '长输出生成', E: '并发压力' };

// 条件聚合（A-D）
function agg(kind, model) {
  const rs = by((r) => r.kind === kind && r.model === model && r.conc === undefined);
  const tc = rs.map((r) => r.ttftContent);
  const ta = rs.map((r) => r.ttftAny);
  return {
    n: rs.length,
    ttftP50: med(tc), ttftMax: mx(tc),
    ttftAnyP50: med(ta),
    totalP50: med(rs.map((r) => r.total)),
    tps: med(rs.map((r) => r.tps)),
    reason: med(rs.map((r) => r.reasoningChars)),
    promptTok: med(rs.map((r) => r.promptTok)),
    outChars: med(rs.map((r) => r.outChars)),
  };
}

const barChart = (title, note, groups) => {
  // groups: [{name, bars:[{label,color,val,text}]}]
  const maxV = Math.max(...groups.flatMap((g) => g.bars.map((b) => b.val)), 1);
  return `<div class="chart"><div class="ctitle">${title}</div><div class="cnote">${note}</div>` +
    groups.map((g) => `<div class="grp"><div class="gname">${g.name}</div>` +
      g.bars.map((b) => `<div class="brow"><span class="blab" style="color:${b.color}">${b.label}</span>` +
        `<div class="btrack"><div class="bfill" style="width:${Math.max(2, (b.val / maxV) * 100)}%;background:${b.color}"></div></div>` +
        `<span class="bval">${b.text}</span></div>`).join('') + '</div>').join('') + '</div>';
};

// 模型色
const C = (id) => MODEL_COLOR[id] || '#888';
const mIds = MODELS.map((m) => m.id);

// 图1：TTFT_content 各条件 p50（A-D）
const ttftGroups = ['A', 'B', 'C', 'D'].map((k) => ({
  name: `${k} ${K_LABEL[k]}`,
  bars: mIds.map((m) => { const a = agg(k, m); return { label: label(m), color: C(m), val: a.ttftP50 || 0, text: `${a.ttftP50}ms (最差 ${a.ttftMax})` }; }),
}));
// 图2：首 chunk vs 首内容（reasoning 隐藏耗时）A 条件
const gapGroups = [{
  name: '典型短轮：首chunk vs 首可见内容',
  bars: mIds.flatMap((m) => {
    const a = agg('A', m);
    return [
      { label: `${label(m)} 首chunk`, color: '#9db4d0', val: a.ttftAnyP50 || 0, text: `${a.ttftAnyP50}ms` },
      { label: `${label(m)} 首内容`, color: C(m), val: a.ttftP50 || 0, text: `${a.ttftP50}ms${a.reason > 200 ? `（先思考${a.reason}字）` : ''}` },
    ];
  }),
}];
// 图3：长输出吞吐（D）：总时延 + tps
const tpGroups = mIds.map((m) => {
  const a = agg('D', m);
  return { name: label(m), bars: [
    { label: '总时延', color: C(m), val: a.totalP50 || 0, text: `${a.totalP50}ms` },
    { label: '吐字速度', color: '#7a5af8', val: (a.tps || 0) * 40, text: `${a.tps} tok/s（×40 归一显示）` },
  ] };
});
// 图4：并发压力（E）：c=1/5/10 TTFT p50
const concGroups = mIds.map((m) => ({
  name: label(m),
  bars: [1, 5, 10].map((c) => {
    const rs = by((r) => r.kind === 'E' && r.model === m && r.conc === c);
    const v = med(rs.map((r) => r.ttftContent));
    return { label: `并发 ${c} 路`, color: C(m), val: v || 0, text: `${v}ms（n=${rs.length}）` };
  }),
}));

// KPI 卡（A 条件）
const kpiCards = mIds.map((m) => {
  const a = agg('A', m);
  const d = agg('D', m);
  const worst = mIds.map((x) => ({ x, v: agg('A', x).ttftP50 })).sort((p, q) => p.v - q.v)[0];
  const rank = worst.x === m ? 1 : (mIds.map((x) => ({ x, v: agg('A', x).ttftP50 })).sort((p, q) => p.v - q.v)[1].x === m ? 2 : 3);
  return `<div class="kpi"><div class="mhead" style="color:${C(m)}">${esc(label(m))}</div>
  <div class="kv">典型轮首内容 <b>${a.ttftP50}ms</b> <span class="dim">第${rank}名</span></div>
  <div class="kv">典型轮总时延 <b>${a.totalP50}ms</b></div>
  <div class="kv">吐字速度 <b>${d.tps} tok/s</b></div>
  <div class="kv">长上下文首内容 <b>${agg('C', m).ttftP50}ms</b>（8K tok）</div>
  <div class="kv">并发10路首内容 <b>${med(by((r) => r.kind === 'E' && r.model === m && r.conc === 10).map((r) => r.ttftContent))}ms</b></div>
  ${a.reason > 200 ? `<div class="kwarn">⚠ 先思考 ${a.reason} 字才出正文</div>` : '<div class="kok">✔ 无隐藏思考耗时</div>'}</div>`;
}).join('');

const listPart = `
<h1>速度测试 · 3 模型生成时延（语音通话视角）</h1>
<div class="lead">sophnet API 流式（SSE）实测 · ${rows.length} 次调用 · ${new Date().toISOString().slice(0, 10)}。核心指标 <b>TTFT 首内容时延</b> = 请求发出 → 第一个可见正文字符，即语音通话里「对方说完话 → AI 开始出声」的等待。</div>
<div class="kpis">${kpiCards}</div>
<h2>① 首内容时延 TTFT（核心指标，越低越好）</h2>
${barChart('各条件 TTFT（p50，括号内为最差值）', 'A 典型短轮≈0.9K tok 入参；B≈3K；C≈8K（整份任务书+资料注入+40轮历史）；D 长输出 250-350 字', ttftGroups)}
${barChart('隐藏思考耗时（首 chunk vs 首内容）', '差值 = 模型先输出 reasoning 不出正文的时间，语音场景用户全程在等', gapGroups)}
<h2>② 长上下文与长输出</h2>
${barChart('输入长度对首内容时延的影响（p50）', '预填充（读上下文）耗时随输入增大', ['A', 'B', 'C'].map((k) => ({
  name: `${k} ${K_LABEL[k]}（入参≈${agg(k, mIds[0]).promptTok || '—'} tok）`,
  bars: mIds.map((m) => { const a = agg(k, m); return { label: label(m), color: C(m), val: a.ttftP50 || 0, text: `${a.ttftP50}ms` }; }),
})))}
${barChart('长输出生成（D 条件：250-350 字汇总）', '吐字速度决定长话说完的时长', tpGroups)}
<h2>③ 并发压力（模拟多路通话同时跑）</h2>
${barChart('并发 1 / 5 / 10 路时 TTFT（p50）', '单账号平台限并发约 10 路；观察排队与劣化', concGroups)}
<h2>④ 结论（结合 v3 质量分）</h2>
<div id="concl"></div>
`;

const HEAD = `<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8"><title>3 模型生成时延测试</title>
<style>
  body{font-family:"PingFang SC","Microsoft YaHei",sans-serif;max-width:1120px;margin:28px auto;padding:0 18px;color:#1c1c1e;line-height:1.55}
  h1{font-size:23px;border-bottom:2px solid #ff9500;padding-bottom:8px}
  h2{margin-top:28px;border-left:4px solid #ff9500;padding-left:10px;font-size:17.5px}
  .lead{color:#667;font-size:13px;margin:8px 0 14px}
  .kpis{display:flex;gap:12px;margin:14px 0}
  .kpi{flex:1;background:#fffaf2;border:1px solid #f2e3c8;border-radius:10px;padding:10px 14px}
  .mhead{font-weight:800;font-size:15px;margin-bottom:6px}
  .kv{font-size:12.5px;color:#445;margin:3px 0}
  .kv b{font-size:13.5px}
  .kwarn{font-size:11.5px;color:#c0392b;background:#fde8e8;border-radius:6px;padding:3px 8px;margin-top:6px}
  .kok{font-size:11.5px;color:#0a7d43;background:#e5f6ec;border-radius:6px;padding:3px 8px;margin-top:6px}
  .chart{background:#fbfcfe;border:1px solid #e6e9ee;border-radius:10px;padding:14px 16px;margin:14px 0}
  .ctitle{font-weight:800;font-size:14px;margin-bottom:2px}
  .cnote{font-size:11.5px;color:#8a8f98;margin-bottom:10px}
  .grp{margin:10px 0 14px}
  .gname{font-size:12.5px;font-weight:700;color:#333;margin-bottom:4px}
  .brow{display:flex;align-items:center;gap:8px;margin:3px 0}
  .blab{font-size:11.5px;width:150px;text-align:right;white-space:nowrap;font-weight:600}
  .btrack{flex:1;background:#f0f2f5;border-radius:6px;height:16px;overflow:hidden}
  .bfill{height:100%;border-radius:6px}
  .bval{font-size:11.5px;width:190px;color:#333;font-variant-numeric:tabular-nums}
  table.mini{border-collapse:collapse;width:100%;font-size:12.5px;margin:8px 0}
  table.mini th,table.mini td{border:1px solid #e3e6ea;padding:5px 8px}
  table.mini th{background:#fff7e8}
  .dim{color:#8a8f98;font-size:12px}
</style></head><body>`;
const TAIL = '</body></html>';

fs.writeFileSync(path.join(DIR, 'report-latency.html'), HEAD + listPart + TAIL);
const partsDir = path.join(DIR, 'parts-l');
fs.rmSync(partsDir, { recursive: true, force: true });
fs.mkdirSync(partsDir, { recursive: true });
const names = ['l1-kpi-ttft', 'l2-long', 'l3-conc'];
// 切片：头部+KPI+图1 / 图2-3(长上下文+吞吐) / 图4并发+结论占位
const html = fs.readFileSync(path.join(DIR, 'report-latency.html'), 'utf8');
const h2Split = html.split('<h2>');
const headKpi = h2Split[0] + '<h2>' + h2Split[1].slice(0, h2Split[1].indexOf('</h2>') + 5); // h1 + lead + kpis + h2① 标题
// 简化：三个 part 手工组装
const part1 = HEAD + h2Split[0] + `<h2>① 首内容时延 TTFT（核心指标，越低越好）</h2>` + barChart('各条件 TTFT（p50，括号内为最差值）', 'A 典型短轮≈0.9K tok 入参；B≈3K；C≈8K（整份任务书+资料注入+40轮历史）；D 长输出 250-350 字', ttftGroups) + barChart('隐藏思考耗时（首 chunk vs 首内容）', '差值 = 模型先输出 reasoning 不出正文的时间，语音场景用户全程在等', gapGroups) + TAIL;
const part2 = HEAD + `<h2>② 长上下文与长输出</h2>` + barChart('输入长度对首内容时延的影响（p50）', '预填充（读上下文）耗时随输入增大', ['A', 'B', 'C'].map((k) => ({
  name: `${k} ${K_LABEL[k]}（入参≈${agg(k, mIds[0]).promptTok || '—'} tok）`,
  bars: mIds.map((m) => { const a = agg(k, m); return { label: label(m), color: C(m), val: a.ttftP50 || 0, text: `${a.ttftP50}ms` }; }),
}))) + barChart('长输出生成（D 条件：250-350 字汇总）', '吐字速度决定长话说完的时长', tpGroups) + TAIL;
const part3 = HEAD + `<h2>③ 并发压力（模拟多路通话同时跑）</h2>` + barChart('并发 1 / 5 / 10 路时 TTFT（p50）', '单账号平台限并发约 10 路；观察排队与劣化', concGroups) + `<div id="concl"></div>` + TAIL;
fs.writeFileSync(path.join(partsDir, 'l1-kpi-ttft.html'), part1);
fs.writeFileSync(path.join(partsDir, 'l2-long.html'), part2);
fs.writeFileSync(path.join(partsDir, 'l3-conc.html'), part3);
console.log('时延报告与 3 个 part 已生成于', DIR);
