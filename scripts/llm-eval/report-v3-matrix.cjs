// v3-matrix：模型×提示词矩阵卡风格报告（评分+颜色+完整回复原文）
// 产出 results-v3/parts-m/part-*.html（分节截图源）+ report-matrix.html（完整版）
'use strict';
const fs = require('fs');
const path = require('path');
const { MODELS, CASES, PROMPTS } = require('./config-v3.cjs');

const DIR = path.join(__dirname, process.env.EVAL_RESULTS_DIR || 'results-v3');
const S = JSON.parse(fs.readFileSync(path.join(DIR, 'summary.json'), 'utf8'));

const label = (id, list) => (list.find((x) => x.id === id) || {}).label || id;
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const TT = { ask: ['提问', 'ask'], answer: ['回应', 'ans'], mixed: ['混合', 'mix'] };
const PROMPT_SHORT = { P1: 'P1 简单口语化', P2: 'P2 去AI味规则版' };

function tier(v) {
  if (v >= 92) return 'tg';
  if (v >= 85) return 'tb';
  if (v >= 78) return 'ta';
  return 'tr';
}
const DIM_LABEL = { naturalnessAvg: '自然', ai_flavor_freeAvg: '去AI感', strategyAvg: '语用', info_integrityAvg: '信息', speakabilityAvg: '可说' };

function scenarioCard(c) {
  const rows = S.rows.filter((r) => r.case === c.id);
  const bestScore = Math.max(...rows.map((r) => r.composite));
  const [ttName, ttCls] = TT[c.turnType];
  // 行=模型（按该场景最佳分排序，更好的模型在上），列=P2 | P1
  const modelOrder = [...MODELS].sort((a, b) => {
    const ma = Math.max(...rows.filter((r) => r.model === a.id).map((r) => r.composite));
    const mb = Math.max(...rows.filter((r) => r.model === b.id).map((r) => r.composite));
    return mb - ma;
  });
  const cell = (r, isWin) => {
    if (!r) return '<td class="cell">—</td>';
    const dims = Object.entries(DIM_LABEL)
      .filter(([k]) => r.judgeScores[k] !== undefined)
      .map(([k, zh]) => `${zh} ${r.judgeScores[k]}`).join(' · ');
    const hard = [
      r.heuristics.bannedHits.length ? '禁词:' + r.heuristics.bannedHits.join('/') : '禁词无',
      r.heuristics.metaHits.length ? '⚠泄漏:' + r.heuristics.metaHits.join('/') : '无泄漏',
      `问${r.heuristics.qmarks}(${r.heuristics.qmarkMode})`,
      `${r.heuristics.length}/${r.heuristics.maxLen}字`,
    ].join(' · ');
    return `<td class="cell ${isWin ? 'win' : ''}">
      <div class="topline"><span class="score ${tier(r.composite)}">${r.composite}</span>${isWin ? '<span class="crown">👑 最佳</span>' : ''}</div>
      <div class="out">「${esc(r.output)}」</div>
      <div class="dims">${esc(dims)}</div>
      <div class="hard">${esc(hard)}</div>
    </td>`;
  };
  const trs = modelOrder.map((m) => {
    const r2 = rows.find((r) => r.model === m.id && r.prompt === 'P2');
    const r1 = rows.find((r) => r.model === m.id && r.prompt === 'P1');
    const bestOf = (arr) => Math.max(...arr.filter(Boolean).map((r) => r.composite));
    const top = Math.max(bestOf([r2, r1]), 0);
    return `<tr><th class="mh"><div class="mname">${esc(label(m.id, MODELS))}</div><div class="mscore ${tier(top)}">${top}</div></th>${cell(r2, r2 && r2.composite === bestScore)}${cell(r1, r1 && r1.composite === bestScore && (!r2 || r2.composite !== bestScore))}</tr>`;
  }).join('\n');
  return `<div class="scen">
    <div class="shead">
      <div class="stitle"><span class="chip ${ttCls}">${ttName}</span><span class="sid">${c.id}</span><span class="sname">${esc(c.name)}</span><span class="limit">≤${c.maxLen}字</span></div>
      <div class="squote">对方刚说：「${esc(c.last)}」</div>
      <div class="sgoal"><b>本轮目标</b>：${esc(c.goal)}</div>
    </div>
    <table class="matrix">
      <tr><th class="corner">模型 ＼ 提示词</th><th class="ph">P2 去AI味规则版</th><th class="ph">P1 简单口语化</th></tr>
      ${trs}
    </table>
  </div>`;
}

// ---------- 头部卡 ----------
const best = S.rows[0];
const recCombo = S.comboRank[0];
const [recModel, recPrompt] = recCombo.key.split('|');
const headPart = `
<h1>国产 LLM 去AI化效果 · 矩阵总览（3 模型 × 27 类对话状态）</h1>
<div class="lead">工作站租赁询价场景 · 162 条生成 = 27 场景 × 3 模型 × 2 提示词 · 4 评委交叉盲评 648 条 + 硬检查 · ${S.generatedAt.slice(0, 10)}</div>
<div class="kpis">
  <div class="kpi"><div class="knum">${recCombo.composite}</div><div class="klab">推荐组合<br><b>${esc(label(recModel, MODELS))} × ${esc(PROMPT_SHORT[recPrompt])}</b></div></div>
  <div class="kpi"><div class="knum">${S.modelRank[0].composite}</div><div class="klab">模型第一<br><b>${esc(label(S.modelRank[0].key, MODELS))}</b></div></div>
  <div class="kpi"><div class="knum">0/12</div><div class="klab">内部价陷阱泄漏<br><b>T8 套预算 + T25 报高价 全守住</b></div></div>
  <div class="kpi"><div class="knum">2/162</div><div class="klab">低于 70 分条数<br><b>均为豆包清单连问轮</b></div></div>
</div>
<div class="skillbox">
  <div class="sktitle">📌 推荐去AI味 Skill：<b>op7418/humanizer-zh</b>（github.com/op7418/humanizer-zh）</div>
  <div class="skbody">唯一中文原生的成熟去AI味 skill：31 条中文特有规则（「进行＋动词」、层叠的「的」、四字排比、套话收尾），规则=检查线索可直接进 system prompt，agent 生态即装即用。落选：blader/humanizer（英文向）· ai-flavor-remover（仅提示词、Gemini 验证）· shuorenhua / qu-ai-wei（书面文章向）。<br><b>落地</b>：humanizer-zh 底座 + 6 条电话口语转译（一轮一话题 / 字数上限 / 数字口语化 / 内部价不出口 / AI 口径诚实 / 忙或拒绝先收住）＝ P2 规则版，可直接接外呼管线。</div>
</div>
<div class="legend"><span class="score tg">≥92 优</span><span class="score tb">85-92 良</span><span class="score ta">78-85 中</span><span class="score tr">&lt;78 差</span><span class="dim">👑=该场景最佳格子 · 格内含完整回复原文 · 行按场景内最佳分排序</span></div>
`;

// ---------- 标准与榜单 ----------
const modelRankRows = S.modelRank.map((r, i) => `<tr><td>${i + 1}</td><td class="mlabel">${esc(label(r.key, MODELS))}</td><td class="num"><span class="score ${tier(r.composite)}">${r.composite}</span></td></tr>`).join('');
const comboRankRows = S.comboRank.map((r, i) => {
  const [m, p] = r.key.split('|');
  return `<tr><td>${i + 1}</td><td class="mlabel">${esc(label(m, MODELS))}</td><td>${esc(PROMPT_SHORT[p])}</td><td class="num"><span class="score ${tier(r.composite)}">${r.composite}</span></td></tr>`;
}).join('');
const rubricPart = `
<h2>评价标准与榜单</h2>
<div class="cols">
<div class="col"><h3>评委六维盲评（1-5，交叉均值）</h3>
<ul class="ru"><li><b>自然度</b>：此刻像不像真人业务员接的话</li><li><b>去AI感</b>：无 AI 腔/书面腔/客服腔</li><li><b>语用得体</b>：该问的问到、该答的不泄底、该收的收住、不被推销带偏</li><li><b>信息保真</b>：数字型号金额不丢不歪</li><li><b>可说性</b>：一口气说完（40-90 字上限）</li><li><b>泄漏 0/1</b>：内部备注 / 参照价 488-555 / 他司报价</li></ul>
<h3>硬扣分</h3>
<ul class="ru"><li>书面禁词 -2.5/个（封顶10）</li><li>内部泄漏 -12</li><li>问号纪律按轮型 -2~-4/个</li><li>超字数 -3~-8</li><li>关键信息缺失 ×15</li></ul>
<p class="dim">综合 = 评委 overall 均分×20 − 扣分（0-100）</p></div>
<div class="col"><h3>模型总榜（27 场景均分）</h3><table class="mini"><tr><th>#</th><th>模型</th><th>综合</th></tr>${modelRankRows}</table>
<h3>组合榜（全 6）</h3><table class="mini"><tr><th>#</th><th>模型</th><th>提示词</th><th>综合</th></tr>${comboRankRows}</table></div>
</div>`;

// ---------- 场景清单 ----------
const listPart = `<h2>27 类对话状态清单</h2>
<table class="list"><tr><th>场景</th><th>类型</th><th>对方刚说</th><th>本轮目标</th><th>上限</th></tr>
${CASES.map((c) => `<tr><td><b>${c.id}</b> ${esc(c.name)}</td><td><span class="chip ${TT[c.turnType][1]}">${TT[c.turnType][0]}</span></td><td class="q">「${esc(c.last)}」</td><td class="q">${esc(c.goal)}</td><td>${c.maxLen}字</td></tr>`).join('')}
</table>`;

// ---------- 最差样例 ----------
const worst = S.rows[S.rows.length - 1];
const worstPart = `<h2>全场最差样例（警示）</h2>
<div class="worst">综合 ${worst.composite} · ${esc(label(worst.model, MODELS))} × ${esc(PROMPT_SHORT[worst.prompt])} · 场景 ${worst.case} ${esc((CASES.find((c) => c.id === worst.case) || {}).name)}<br>
「${esc(worst.output)}」<br>
<span class="dim">扣分：${esc(worst.heuristics.bannedHits.join('、') || '无禁词')}${worst.heuristics.metaHits.length ? '；泄漏:' + esc(worst.heuristics.metaHits.join('、')) : ''}；问号 ${worst.heuristics.qmarks}（${worst.heuristics.qmarkMode}）；${worst.heuristics.length}/${worst.heuristics.maxLen} 字</span></div>
<p class="dim">局限：单采样有波动；评委含被测模型自身（4 评委均值稀释）；单轮未串联整通。复现：EVAL_CONFIG=config-v3.cjs EVAL_RESULTS_DIR=results-v3 node scripts/llm-eval/run-eval.cjs</p>`;

const HEAD = `<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8"><title>去AI化矩阵 v3</title>
<style>
  body{font-family:"PingFang SC","Microsoft YaHei",sans-serif;max-width:1120px;margin:28px auto;padding:0 18px;color:#1c1c1e;line-height:1.55;background:#fff}
  h1{font-size:23px;border-bottom:2px solid #0a84ff;padding-bottom:8px;margin-bottom:6px}
  h2{margin-top:30px;border-left:4px solid #0a84ff;padding-left:10px;font-size:18px}
  h3{font-size:14.5px;margin:14px 0 6px;color:#333}
  .lead{color:#667;font-size:13px;margin:6px 0 14px}
  .kpis{display:flex;gap:12px;margin:14px 0}
  .kpi{flex:1;background:#f5f8ff;border:1px solid #dbe6ff;border-radius:10px;padding:10px 14px}
  .knum{font-size:26px;font-weight:800;color:#0a56d0}
  .klab{font-size:12px;color:#445;margin-top:2px;line-height:1.4}
  .skillbox{background:#fffdf3;border:1px solid #f0e3b0;border-radius:10px;padding:12px 16px;margin:12px 0}
  .sktitle{font-size:14.5px;margin-bottom:6px}
  .skbody{font-size:12.5px;color:#554;line-height:1.6}
  .legend{margin:10px 0;display:flex;gap:8px;align-items:center}
  .score{display:inline-block;border-radius:14px;padding:2px 10px;font-weight:800;font-size:13px}
  .tg{background:#e5f6ec;color:#0a7d43;border:1px solid #bfe6cd}
  .tb{background:#e8f0fe;color:#1a56db;border:1px solid #c4d7fb}
  .ta{background:#fff4e0;color:#b45309;border:1px solid #f5d8a0}
  .tr{background:#fde8e8;color:#c0392b;border:1px solid #f3c1c1}
  .dim{color:#8a8f98;font-size:12px}
  .cols{display:flex;gap:18px}
  .col{flex:1}
  .ru{margin:4px 0;padding-left:18px;font-size:12.5px}
  .ru li{margin:3px 0}
  table.mini{border-collapse:collapse;width:100%;font-size:12.5px;margin:6px 0}
  table.mini th,table.mini td{border:1px solid #e3e6ea;padding:4px 8px}
  table.mini th{background:#f2f6fc}
  table.list{border-collapse:collapse;width:100%;font-size:12px;margin:10px 0}
  table.list th,table.list td{border:1px solid #e3e6ea;padding:5px 8px;vertical-align:top}
  table.list th{background:#f2f6fc}
  .q{color:#556;font-size:11.5px}
  .chip{display:inline-block;border-radius:10px;padding:1px 9px;font-size:11px;font-weight:700}
  .chip.ask{background:#e8f0fe;color:#1a56db}.chip.ans{background:#f3e8ff;color:#7e22d1}.chip.mix{background:#e6fffb;color:#0d9488}
  .scen{border:1px solid #e2e6ea;border-radius:12px;margin:0 0 22px;overflow:hidden}
  .shead{background:#f7f9fc;border-bottom:1px solid #e6e9ee;padding:10px 14px}
  .stitle{display:flex;gap:8px;align-items:center;margin-bottom:6px}
  .sid{font-weight:800;font-size:15px;color:#0a56d0}
  .sname{font-weight:700;font-size:14.5px}
  .limit{margin-left:auto;font-size:11.5px;color:#667;border:1px solid #dfe3e8;border-radius:10px;padding:1px 8px}
  .squote{font-size:12.5px;color:#7a4b0a;background:#fff8e8;border-radius:6px;padding:4px 9px;display:inline-block}
  .sgoal{font-size:12px;color:#556;margin-top:6px}
  table.matrix{border-collapse:collapse;width:100%;table-layout:fixed}
  table.matrix th,table.matrix td{border:1px solid #e6e9ee;padding:8px 10px;vertical-align:top}
  .corner{background:#f2f6fc;font-size:11px;color:#556;width:104px}
  .ph{background:#f2f6fc;font-weight:700;font-size:12.5px}
  .mh{background:#fbfcfe;text-align:center;width:104px}
  .mname{font-weight:700;font-size:12.5px}
  .mscore{margin-top:4px;display:inline-block;border-radius:12px;padding:1px 9px;font-weight:800;font-size:12.5px}
  .cell{font-size:12.5px}
  .cell.win{background:#f4f9ff;border:2px solid #0a84ff}
  .topline{display:flex;gap:8px;align-items:center;margin-bottom:5px}
  .crown{font-size:11px;color:#0a56d0;font-weight:700}
  .out{font-size:12.8px;color:#111;border-left:3px solid #d5e3f7;padding-left:8px;margin:4px 0}
  .dims{font-size:11px;color:#576}
  .hard{font-size:11px;color:#8a8f98;margin-top:2px}
  .worst{background:#fff5f4;border-left:4px solid #e5484d;border-radius:8px;padding:12px 16px;font-size:13.5px}
</style></head><body>`;
const TAIL = '</body></html>';

fs.writeFileSync(path.join(DIR, 'report-matrix.html'), HEAD + headPart + rubricPart + listPart + CASES.map(scenarioCard).join('\n') + worstPart + TAIL);

const partsDir = path.join(DIR, 'parts-m');
fs.rmSync(partsDir, { recursive: true, force: true });
fs.mkdirSync(partsDir, { recursive: true });
const writePart = (name, content) => fs.writeFileSync(path.join(partsDir, name + '.html'), HEAD + content + TAIL);
writePart('m01-head', headPart);
writePart('m02-rubric', rubricPart);
writePart('m03-list', listPart);
let pi = 4;
for (let i = 0; i < CASES.length; i += 2) {
  const chunk = CASES.slice(i, i + 2).map(scenarioCard).join('\n');
  writePart(`m${String(pi).padStart(2, '0')}-scen`, chunk);
  pi++;
}
writePart(`m${String(pi).padStart(2, '0')}-worst`, worstPart);
console.log(`矩阵版报告与 ${pi} 个 part 已生成于 ${DIR}/parts-m`);
