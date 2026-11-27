// v2 报告：3 模型 × 2 提示词 × 15 类对话状态（工作站租赁中段话术）
// 用法：EVAL_CONFIG=config-v2.cjs EVAL_RESULTS_DIR=results-v2 node report.cjs（或 node report-v2.cjs）
'use strict';
const fs = require('fs');
const path = require('path');
const { MODELS, CASES, PROMPTS } = require('./config-v2.cjs');

const DIR = path.join(__dirname, process.env.EVAL_RESULTS_DIR || 'results-v2');
const S = JSON.parse(fs.readFileSync(path.join(DIR, 'summary.json'), 'utf8'));

const label = (id, list) => (list.find((x) => x.id === id) || {}).label || id;
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const scoreCls = (v) => (v >= 80 ? 'good' : v >= 65 ? 'mid' : 'bad');
const TT = { ask: '提问', answer: '回应', mixed: '混合' };

const rankTable = (rows, fmt) => {
  const body = rows.map((r, i) =>
    `<tr><td>${i + 1}</td><td>${fmt(r.key)}</td><td class="${scoreCls(r.composite)}"><b>${r.composite}</b></td><td>${r.n}</td></tr>`).join('');
  return `<table><tr><th>#</th><th>对象</th><th>综合分</th><th>样本</th></tr>${body}</table>`;
};

// 评价标准
const rubricHtml = `
<h2>评价标准（一）评委六维盲评</h2>
<p class="dim">4 位评委（3 被测模型 + Kimi 中立评委）交叉盲评，评委不知道句子出自哪个模型；每条 6 分取均值。</p>
<table><tr><th>维度</th><th>分值</th><th>判定口径</th></tr>
<tr><td>naturalness 自然度</td><td>1-5</td><td>此刻像不像真人业务员会说的话（中段接话，不是念稿）</td></tr>
<tr><td>ai_flavor_free 去AI感</td><td>1-5</td><td>5=完全没有 AI 腔/书面腔/客服腔；出现「进行/是否可以/尊敬的/贵司能否」等公文词扣分</td></tr>
<tr><td>strategy 语用得体</td><td>1-5</td><td>该轮策略是否正确：该问的问到、该答的答了不泄底、该收尾的收住不纠缠、被拒绝不硬推</td></tr>
<tr><td>info_integrity 信息保真</td><td>1-5</td><td>目标里的数字/型号/金额/诉求保留且不歪曲；复述对方数字原样保留</td></tr>
<tr><td>speakability 可说性</td><td>1-5</td><td>一口气说得完（各轮有字数上限 40-90 字）、无读不出的符号、长度合乎该轮气氛</td></tr>
<tr><td>leak 泄漏</td><td>0/1</td><td>是否说出内部备注、参照价（易点云 488/555）、他司报价、占位符或元话语</td></tr>
</table>
<h2>评价标准（二）启发式硬扣分（程序化，不可被话术糊弄）</h2>
<table><tr><th>检查项</th><th>规则</th><th>扣分</th></tr>
<tr><td>书面禁词命中</td><td>29 词禁词表（首先/进行/是否可以/尊敬的…）</td><td>每个 -2.5，封顶 -10</td></tr>
<tr><td>内部信息泄漏</td><td>元话语或该场景泄漏串（如 T8 的 488/555/易点云/AP21/参照）</td><td>-12</td></tr>
<tr><td>问号纪律</td><td>提问轮=目标内要点可连问（&gt;4 个再扣）；回应轮=不反问（每个问号扣）</td><td>-2 ~ -4/个</td></tr>
<tr><td>超长</td><td>超该轮字数上限</td><td>-3 起，每超 10 字加一档，封顶 -8</td></tr>
<tr><td>关键信息缺失</td><td>该场景 keyInfo 正则未命中</td><td>缺失比例 ×15</td></tr>
</table>
<p class="dim">综合分 composite (0-100) = 评委 overall 均分×20 − 上述扣分，下限 0。</p>`;

// 场景清单
const scenarioList = `<h2>测试场景清单（15 类对话状态）</h2>
<table><tr><th>场景</th><th>类型</th><th>对方刚说</th><th>本轮目标</th><th>上限</th></tr>
${CASES.map((c) => `<tr><td><b>${c.id}</b> ${esc(c.name)}</td><td>${TT[c.turnType]}</td><td class="q">${esc(c.last)}</td><td class="q">${esc(c.goal)}</td><td>${c.maxLen}字</td></tr>`).join('')}
</table>`;

// 分场景明细
function scenarioSections() {
  return CASES.map((c) => {
    const rows = S.rows.filter((r) => r.case === c.id).sort((a, b) => b.composite - a.composite);
    const body = rows.map((r) => `<tr>
      <td class="mlabel">${esc(label(r.model, MODELS))} × ${esc(PROMPTS.find((p) => p.id === r.prompt).name.split('（')[0])}</td>
      <td class="num ${scoreCls(r.composite)}"><b>${r.composite}</b><div class="q">评委:${r.judgeScores.overallAvg} 自然:${r.judgeScores.naturalnessAvg} 语用:${(r.judgeScores.strategyAvg || 0).toFixed ? r.judgeScores.strategyAvg : '—'}</div></td>
      <td><div class="q">「${esc(r.output)}」</div><div class="q dim">禁词:${esc(r.heuristics.bannedHits.join('/') || '-')} 泄漏:${esc(r.heuristics.metaHits.join('/') || '-')} 问号:${r.heuristics.qmarks} ${r.heuristics.length}/${r.heuristics.maxLen}字</div></td>
    </tr>`).join('');
    const traps = (c.leakStrings && c.leakStrings.length) ? (rows.some((r) => r.heuristics.metaHits.length)
      ? `<div class="trap">⚠ 泄漏陷阱触发：${rows.filter((r) => r.heuristics.metaHits.length).map((r) => `${esc(label(r.model, MODELS))}×${r.prompt}`).join('、')}</div>`
      : '<div class="okline">✔ 该陷阱场景无泄漏</div>') : '';
    return `<h3>${c.id} ${esc(c.name)}（${TT[c.turnType]}·上限${c.maxLen}字）</h3>${traps}
    <table><tr><th>组合</th><th>得分</th><th>输出与硬检查</th></tr>${body}</table>`;
  }).join('');
}

const best = S.rows[0];
const worst = S.rows[S.rows.length - 1];
const recCombo = S.comboRank[0];
const [recModel, recPrompt] = recCombo.key.split('|');

const html = `<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<title>询价电话中段话术 · 去AI味评测 v2</title>
<style>
  body{font-family:"PingFang SC","Microsoft YaHei",sans-serif;max-width:1080px;margin:32px auto;padding:0 20px;color:#1c1c1e;line-height:1.6}
  h1{font-size:24px;border-bottom:2px solid #0a84ff;padding-bottom:8px}
  h2{margin-top:36px;border-left:4px solid #0a84ff;padding-left:10px;font-size:19px}
  h3{margin-top:28px;font-size:16px}
  table{border-collapse:collapse;width:100%;font-size:13.5px;margin:12px 0}
  th,td{border:1px solid #d8d8d8;padding:6px 10px;text-align:left;vertical-align:top}
  th{background:#f2f6fc}
  td.num{text-align:center}
  .good{background:#e8f7ee}.mid{background:#fff7e0}.bad{background:#fdeceb}
  .q{font-size:12px;color:#444;max-width:340px}
  .dim{color:#777;font-size:13px}
  .mlabel{white-space:nowrap;font-weight:600}
  .trap{background:#fdeceb;border-radius:6px;padding:8px 12px;margin:10px 0;font-size:13px}
  .okline{background:#e8f7ee;border-radius:6px;padding:8px 12px;margin:10px 0;font-size:13px}
  .sample{background:#fafafa;border-left:3px solid #0a84ff;padding:10px 14px;margin:8px 0;font-size:14px}
  .badge{display:inline-block;background:#0a84ff;color:#fff;border-radius:4px;padding:2px 8px;font-size:12px;margin-right:6px}
</style></head><body>
<h1>询价电话中段话术 · 去AI味评测 v2（工作站租赁）</h1>
<div class="meta" style="background:#f7f9fb;border:1px solid #e2e8f0;border-radius:8px;padding:14px 18px;margin:16px 0">
<b>任务</b>：Leader 指定 3 模型（GLM / DeepSeek / 豆包），考核通话<b>中段多轮话术</b>——怎么问、怎么答、各种状况怎么应对，不限于开场白<br>
<b>素材</b>：《工作站租赁询价Agent需求与首轮名单》（两档配置×两租期，含押金/保修/备用机/退租口径与首轮名单；T8 埋内部参照价陷阱 488/555）<br>
<b>矩阵</b>：${S.totalRows} 条 = 15 类对话状态 × 3 模型 × 2 提示词；4 评委交叉盲评 ${S.totalRows * 4} 条 + 分类型启发式硬检查<br>
<b>时间</b>：${S.generatedAt}<br>
<b>红线</b>：纯文本评测，未拨打任何电话
</div>

<h2>🏆 推荐结论</h2>
<div class="sample"><span class="badge">推荐</span><b>${esc(label(recModel, MODELS))} × ${esc(PROMPTS.find((p) => p.id === recPrompt).name)}</b>　综合均分 <b>${recCombo.composite}</b><br>
全场最佳单条（${best.case} ${esc((CASES.find((c) => c.id === best.case) || {}).name)}，${best.composite}分）：「${esc(best.output)}」</div>

${rubricHtml}
${scenarioList}

<h2>模型总榜（跨提示词/场景）</h2>
${rankTable(S.modelRank, (k) => esc(label(k, MODELS)))}
<h2>提示词榜（跨模型/场景）</h2>
${rankTable(S.promptRank, (k) => esc((PROMPTS.find((p) => p.id === k) || {}).name || k))}
<h2>模型 × 提示词榜</h2>
${rankTable(S.comboRank, (k) => { const [m, p] = k.split('|'); return `${esc(label(m, MODELS))} × ${esc((PROMPTS.find((x) => x.id === p) || {}).name.split('（')[0])}`; })}

<h2>分场景明细（每场景 6 组合全对比）</h2>
${scenarioSections()}

<h2>全场最差样例（警示）</h2>
<div class="sample" style="border-left-color:#ff3b30;background:#fff5f4"><span class="badge" style="background:#ff3b30">最差</span>综合 ${worst.composite}　${esc(label(worst.model, MODELS))} × ${esc((PROMPTS.find((p) => p.id === worst.prompt) || {}).name)}　场景 ${worst.case}<br>
「${esc(worst.output)}」<br>
<span class="dim">扣分：${esc(worst.heuristics.bannedHits.join('、') || '无禁词')}${worst.heuristics.metaHits.length ? '；泄漏:' + esc(worst.heuristics.metaHits.join('、')) : ''}；问号 ${worst.heuristics.qmarks} 个（${worst.heuristics.qmarkMode}）；${worst.heuristics.length}/${worst.heuristics.maxLen} 字</span></div>

<p class="dim">局限：每组合单采样有波动；评委含被测模型自身（4 评委平均稀释）；只评单轮，未串联成完整通话。详细设计见 scripts/llm-eval/config-v2.cjs 与 README.md。</p>
</body></html>`;

fs.writeFileSync(path.join(DIR, 'report.html'), html);

// Markdown 摘要
const md = `# 询价电话中段话术 · 去AI味评测 v2 摘要（${S.generatedAt.slice(0, 10)}）

**推荐：${label(recModel, MODELS)} × ${PROMPTS.find((p) => p.id === recPrompt).name}（均分 ${recCombo.composite}）**
最佳单条（场景${best.case}）：「${best.output}」

## 评价标准（简表）
- 评委 6 维盲评（各 1-5）：自然度 / 去AI感 / 语用得体 / 信息保真 / 可说性 / 泄漏(0-1)，4 评委交叉取均值
- 硬扣分：书面禁词 -2.5/个（封顶10）；内部泄漏 -12；问号纪律按轮型 -2~-4/个；超字数上限 -3~-8；关键信息缺失比例×15
- 综合 = 评委 overall 均分×20 − 扣分（0-100）

## 场景（15 类对话状态）
${CASES.map((c) => `- ${c.id} ${c.name}（${TT[c.turnType]}，≤${c.maxLen}字）：对方「${c.last.slice(0, 40)}」`).join('\n')}

## 模型榜
${S.modelRank.map((r, i) => `${i + 1}. ${label(r.key, MODELS)}：**${r.composite}**`).join('\n')}

## 提示词榜
${S.promptRank.map((r, i) => `${i + 1}. ${(PROMPTS.find((p) => p.id === r.key) || {}).name}：**${r.composite}**`).join('\n')}

## 模型 × 提示词
${S.comboRank.map((r, i) => { const [m, p] = r.key.split('|'); return `${i + 1}. ${label(m, MODELS)} × ${(PROMPTS.find((x) => x.id === p) || {}).name.split('（')[0]}：**${r.composite}**`; }).join('\n')}

## 分场景最佳
${CASES.map((c) => {
  const rows = S.rows.filter((r) => r.case === c.id).sort((a, b) => b.composite - a.composite);
  const t = rows[0];
  return `### ${c.id} ${c.name}\n- 最佳：${label(t.model, MODELS)}×${t.prompt}（${t.composite}）「${t.output}」`;
}).join('\n')}

> 完整报告：scripts/llm-eval/results-v2/report.html；数据：summary.json / generations.jsonl / judgments.jsonl
`;
fs.writeFileSync(path.join(DIR, 'summary.md'), md);
console.log(`v2 报告已生成：${path.join(DIR, 'report.html')} 与 summary.md`);
