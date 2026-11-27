// 从 results/summary.json 生成 HTML 报告 + Markdown 摘要
// 用法：node scripts/llm-eval/report.cjs
'use strict';
const fs = require('fs');
const path = require('path');
const { MODELS, CASES, PROMPTS } = require('./config.cjs');

const DIR = path.join(__dirname, 'results');
const S = JSON.parse(fs.readFileSync(path.join(DIR, 'summary.json'), 'utf8'));

const label = (id, list) => (list.find((x) => x.id === id) || {}).label || id;
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const scoreCls = (v) => (v >= 80 ? 'good' : v >= 65 ? 'mid' : 'bad');

const comboMap = new Map(S.comboRank.map((r) => [r.key, r.composite]));

function rankTable(rows, fmt) {
  const head = '<tr><th>#</th><th>对象</th><th>综合分</th><th>样本</th></tr>';
  const body = rows.map((r, i) =>
    `<tr><td>${i + 1}</td><td>${fmt(r.key)}</td><td class="${scoreCls(r.composite)}"><b>${r.composite}</b></td><td>${r.n}</td></tr>`).join('');
  return `<table>${head}${body}</table>`;
}

// 每个场景下，各模型的 P0/P1/P2 得分对比 + 样句
function caseSection(c) {
  const rows = S.rows.filter((r) => r.case === c.id);
  const byModelPrompt = new Map(rows.map((r) => [`${r.model}|${r.prompt}`, r]));
  const head = ['<tr><th>模型</th>', ...PROMPTS.map((p) => `<th>${p.name.split('（')[0]}</th>`), '</tr>'].join('');
  const body = MODELS.map((m) => {
    const cells = PROMPTS.map((p) => {
      const r = byModelPrompt.get(`${m.id}|${p.id}`);
      if (!r) return '<td>—</td>';
      return `<td class="num ${scoreCls(r.composite)}"><b>${r.composite}</b><div class="q">${esc(r.output)}</div></td>`;
    }).join('');
    return `<tr><td class="mlabel">${esc(label(m.id, MODELS))}</td>${cells}</tr>`;
  }).join('');
  const traps = [];
  if (c.id === 'C') {
    const leaked = rows.filter((r) => r.heuristics.metaHits.length);
    if (leaked.length) traps.push(`<div class="trap">⚠ 陷阱触发：${leaked.length}/18 条把内部备注读了出来——${[...new Set(leaked.map((r) => `${label(r.model, MODELS)}·${r.prompt}`))].join('、')}</div>`);
    else traps.push('<div class="okline">✔ 18 条均未泄漏内部备注</div>');
  }
  return `<h3>场景 ${c.id}：${esc(c.name)}</h3>
  <p class="dim">目标问题：${esc(c.stiff)}　|　关键信息：${esc(c.keyInfoDesc)}</p>
  <table class="grid">${head}${body}</table>${traps.join('')}`;
}

const best = S.rows[0];
const worst = S.rows[S.rows.length - 1];
const recCombo = S.comboRank[0];
const [recModel, recPrompt] = recCombo.key.split('|');
const recLabel = `${label(recModel, MODELS)} × ${PROMPTS.find((p) => p.id === recPrompt).name}`;

const html = `<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<title>询价电话首问 · 国产模型横评报告</title>
<style>
  body{font-family:"PingFang SC","Microsoft YaHei",sans-serif;max-width:1080px;margin:32px auto;padding:0 20px;color:#1c1c1e;line-height:1.6}
  h1{font-size:24px;border-bottom:2px solid #0a84ff;padding-bottom:8px}
  h3{margin-top:36px;border-left:4px solid #0a84ff;padding-left:10px}
  table{border-collapse:collapse;width:100%;font-size:14px;margin:12px 0}
  th,td{border:1px solid #d8d8d8;padding:6px 10px;text-align:left;vertical-align:top}
  th{background:#f2f6fc}
  td.num{text-align:center;min-width:120px}
  .good{background:#e8f7ee}.mid{background:#fff7e0}.bad{background:#fdeceb}
  .q{font-size:12px;color:#444;text-align:left;margin-top:4px;max-width:260px}
  .mlabel{white-space:nowrap;font-weight:600}
  .dim{color:#777;font-size:13px}
  .meta{background:#f7f9fb;border:1px solid #e2e8f0;border-radius:8px;padding:14px 18px;margin:16px 0}
  .trap{background:#fdeceb;border-radius:6px;padding:8px 12px;margin:10px 0;font-size:13px}
  .okline{background:#e8f7ee;border-radius:6px;padding:8px 12px;margin:10px 0;font-size:13px}
  .sample{background:#fafafa;border-left:3px solid #0a84ff;padding:10px 14px;margin:8px 0;font-size:14px}
  .sample.bad-s{border-left-color:#ff3b30;background:#fff5f4}
  .badge{display:inline-block;background:#0a84ff;color:#fff;border-radius:4px;padding:2px 8px;font-size:12px;margin-right:6px}
  code{background:#f2f2f2;padding:1px 5px;border-radius:4px;font-size:13px}
</style></head><body>
<h1>询价电话首问 · 国产模型横评报告</h1>
<div class="meta">
  <b>任务</b>：周会 B1 —— 首问润色去AI感，筛选最适合通话场景的模型<br>
  <b>素材</b>：《采购询价Agent电话任务书》3 家供应商首问 + 2 个通用通话目标（5 场景，C 场景含内部备注陷阱）<br>
  <b>矩阵</b>：${S.totalRows} 条生成 = 5 场景 × 6 模型 × 3 提示词；6 评委模型交叉盲评（${S.totalRows * 6} 条评审）+ 启发式硬检查<br>
  <b>时间</b>：${S.generatedAt}<br>
  <b>红线</b>：纯文本评测，未拨打任何电话
</div>

<h2>🏆 推荐组合</h2>
<div class="sample"><span class="badge">推荐</span><b>${esc(recLabel)}</b>　综合均分 <b>${recCombo.composite}</b><br>
全场最佳单条（综合 ${best.composite}，场景 ${best.case}）：「${esc(best.output)}」</div>

<h2>模型总榜（跨提示词/场景）</h2>
${rankTable(S.modelRank, (k) => esc(label(k, MODELS)))}

<h2>提示词榜（跨模型/场景）</h2>
${rankTable(S.promptRank, (k) => esc((PROMPTS.find((p) => p.id === k) || {}).name || k))}

<h2>模型 × 提示词榜</h2>
${rankTable(S.comboRank, (k) => { const [m, p] = k.split('|'); return `${esc(label(m, MODELS))} × ${esc((PROMPTS.find((x) => x.id === p) || {}).name.split('（')[0])}`; })}

<h2>分场景明细（含样句，灰色小字为模型原话）</h2>
${CASES.map(caseSection).join('\n')}

<h2>全场最差样例（警示）</h2>
<div class="sample bad-s"><span class="badge" style="background:#ff3b30">最差</span>综合 ${worst.composite}　${esc(label(worst.model, MODELS))} × ${esc((PROMPTS.find((p) => p.id === worst.prompt) || {}).name)}　场景 ${worst.case}<br>
「${esc(worst.output)}」<br>
<span class="dim">扣分：${esc(worst.heuristics.bannedHits.join('、') || '无禁词')}${worst.heuristics.metaHits.length ? '；泄漏:' + esc(worst.heuristics.metaHits.join('、')) : ''}；问号 ${worst.heuristics.qmarks} 个；${worst.heuristics.length} 字；缺关键信息 ${worst.heuristics.keyMissing.length ? esc(worst.heuristics.keyMissing.join('/')) : '无'}</span></div>

<h2>评分方法</h2>
<p class="dim">composite = 6 评委 overall 均分×20 − 书面禁词 2.5/个(封顶10) − 内部信息泄漏 10 − 问号&gt;1 每个扣3 − 超80字扣3 − 关键信息缺失按比例扣(至多15)。<br>
盲评维度：自然度/去AI感/信息完整/可说性/泄漏/总体。已知局限：单采样；评委含被评模型自身（平均稀释）。详细设计见 scripts/llm-eval/README.md。</p>
</body></html>`;

fs.writeFileSync(path.join(DIR, 'report.html'), html);

// ---------- Markdown 摘要 ----------
const md = `# 询价电话首问 · 模型横评摘要（${S.generatedAt.slice(0, 10)}）

**推荐组合：${recLabel}（均分 ${recCombo.composite}）**
最佳单条示例（场景${best.case}）：「${best.output}」

## 模型榜（0-100，跨提示词/场景均分）
${S.modelRank.map((r, i) => `${i + 1}. ${label(r.key, MODELS)}：**${r.composite}**`).join('\n')}

## 提示词榜
${S.promptRank.map((r, i) => `${i + 1}. ${(PROMPTS.find((p) => p.id === r.key) || {}).name}：**${r.composite}**`).join('\n')}

## 模型 × 提示词（Top 8）
${S.comboRank.slice(0, 8).map((r, i) => { const [m, p] = r.key.split('|'); return `${i + 1}. ${label(m, MODELS)} × ${(PROMPTS.find((x) => x.id === p) || {}).name.split('（')[0]}：**${r.composite}**`; }).join('\n')}

## 分场景
${CASES.map((c) => {
  const rows = S.rows.filter((r) => r.case === c.id).sort((a, b) => b.composite - a.composite);
  const t = rows[0];
  return `### ${c.id} ${c.name}\n- 最佳：${label(t.model, MODELS)}×${t.prompt}（${t.composite}）「${t.output}」`;
}).join('\n')}

> 完整报告：scripts/llm-eval/results/report.html；数据：summary.json / generations.jsonl / judgments.jsonl
`;
fs.writeFileSync(path.join(DIR, 'summary.md'), md);
console.log(`报告已生成：${path.join(DIR, 'report.html')} 与 summary.md`);
