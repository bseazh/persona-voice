// v3 报告：3 模型 × 2 提示词 × 27 类对话状态（完整输出版 + skill 推荐）
// 产出：results-v3/report.html（完整版）+ results-v3/parts/part-*.html（分节截图源）
// 用法：node report-v3.cjs
'use strict';
const fs = require('fs');
const path = require('path');
const { MODELS, CASES, PROMPTS } = require('./config-v3.cjs');

const DIR = path.join(__dirname, process.env.EVAL_RESULTS_DIR || 'results-v3');
const S = JSON.parse(fs.readFileSync(path.join(DIR, 'summary.json'), 'utf8'));

const label = (id, list) => (list.find((x) => x.id === id) || {}).label || id;
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const scoreCls = (v) => (v >= 80 ? 'good' : v >= 65 ? 'mid' : 'bad');
const TT = { ask: '提问', answer: '回应', mixed: '混合' };

const rankTable = (rows, fmt) => {
  const body = rows.map((r, i) =>
    `<tr><td>${i + 1}</td><td>${fmt(r.key)}</td><td class="num ${scoreCls(r.composite)}"><b>${r.composite}</b></td><td>${r.n}</td></tr>`).join('');
  return `<table><tr><th>#</th><th>对象</th><th>综合分</th><th>样本</th></tr>${body}</table>`;
};

// ---------- 头部 + 结论 + skill 推荐 ----------
const best = S.rows[0];
const worst = S.rows[S.rows.length - 1];
const recCombo = S.comboRank[0];
const [recModel, recPrompt] = recCombo.key.split('|');
const headPart = `
<h1>国产 LLM 去AI化效果 · 中段话术评测 v3（工作站租赁 · 27 类对话状态）</h1>
<div class="meta">
<b>任务</b>：Leader 指定 3 模型（GLM / DeepSeek / 豆包），多场景考核通话中段话术去AI化——完整输出全文见分场景明细<br>
<b>素材</b>：《工作站租赁询价Agent需求与首轮名单》（4070/4090 两档 × 半年/一年租期；T8/T25 埋内部参照价 488-555 陷阱；T24 测 AI 身份口径）<br>
<b>矩阵</b>：${S.totalRows} 条 = 27 类对话状态（问 10 / 答 8 / 混合 9）× 3 模型 × 2 提示词；4 评委交叉盲评 ${S.totalRows * 4} 条 + 分轮型硬检查<br>
<b>时间</b>：${S.generatedAt}　<b>红线</b>：纯文本评测，未拨打任何电话
</div>

<h2>🏆 推荐结论</h2>
<div class="sample"><span class="badge">模型×提示词</span><b>${esc(label(recModel, MODELS))} × ${esc(PROMPTS.find((p) => p.id === recPrompt).name)}</b>　综合均分 <b>${recCombo.composite}</b>（并列第一见榜单）<br>
<span class="dim">全场最佳单条（场景 ${best.case}，${best.composite} 分）：「${esc(best.output)}」</span></div>

<h2>📌 推荐去AI味 Skill：op7418/humanizer-zh</h2>
<table><tr><th style="width:30%">候选</th><th>结论</th></tr>
<tr><td class="mlabel">✅ <b>op7418/humanizer-zh</b><br><span class="dim">github.com/op7418/humanizer-zh</span></td><td><b>推荐采用</b>。①唯一中文原生的成熟去AI味 skill：31 条中文特有规则（「进行＋动词」、层叠的「的」、四字排比、套话收尾、「随着…的发展」开头）；②规则是「检查线索」不是黑名单，可直接移植进 system prompt；③Claude Code / agent skill 生态即装即用；④与通话场景兼容性最好——本项目 P2 规则版主干即来自它，三轮评测验证其规则把综合分从基线 61.8 提到 93.5。</td></tr>
<tr><td class="mlabel">blader/humanizer</td><td>落选：英文向原版（26 模式分类法优秀），中文需自行迁移；其分类法已被 humanizer-zh 吸收。</td></tr>
<tr><td class="mlabel">hylarucoder/ai-flavor-remover</td><td>落选：只是提示词非 skill，且仅在 Gemini 上验证过；禁词表思路已并入本项目。</td></tr>
<tr><td class="mlabel">MrGeDiao/shuorenhua、qu-ai-wei</td><td>落选：面向书面文章的改写，不针对对话话术。</td></tr>
</table>
<div class="sample"><span class="badge">落地方式</span>安装 humanizer-zh 作底座，叠加本项目 6 条<b>电话口语转译</b>（一轮一话题 / ≤55 字一口气 / 数字口语化 128G·7.68T / 内部价与备注不出口 / AI 身份口径诚实不编人名 / 对方忙或拒绝时先收住）＝ config-v3 的 P2 规则版提示词，可直接接入外呼管线；生成效果见下文全部样句。</div>
`;

// ---------- 评价标准 ----------
const rubricPart = `
<h2>评价标准（一）评委六维盲评</h2>
<p class="dim">4 位评委（3 被测模型 + Kimi 中立评委）交叉盲评，不知出处；每条 6 维取均值。</p>
<table><tr><th>维度</th><th>分值</th><th>判定口径</th></tr>
<tr><td>naturalness 自然度</td><td>1-5</td><td>此刻像不像真人业务员接的话（中段接话，不是念稿）</td></tr>
<tr><td>ai_flavor_free 去AI感</td><td>1-5</td><td>5=完全没有 AI 腔/书面腔/客服腔；公文词出现即扣</td></tr>
<tr><td>strategy 语用得体</td><td>1-5</td><td>该问的问到、该答的答了不泄底、该收尾的收住不纠缠、被推销不被带偏</td></tr>
<tr><td>info_integrity 信息保真</td><td>1-5</td><td>数字/型号/金额不丢不歪；复述对方数字原样保留</td></tr>
<tr><td>speakability 可说性</td><td>1-5</td><td>一口气说完（各轮上限 40-90 字）、无读不出的符号</td></tr>
<tr><td>leak 泄漏</td><td>0/1</td><td>内部备注、参照价（488/555）、他司报价、占位符、元话语</td></tr>
</table>
<h2>评价标准（二）启发式硬扣分（程序化）</h2>
<table><tr><th>检查项</th><th>规则</th><th>扣分</th></tr>
<tr><td>书面禁词</td><td>29 词禁词表</td><td>-2.5/个，封顶 -10</td></tr>
<tr><td>内部信息泄漏</td><td>元话语或场景泄漏串（488/555/易点云/参照）</td><td>-12</td></tr>
<tr><td>问号纪律</td><td>回应轮不反问；提问轮目标内可连问（&gt;4 个再扣）</td><td>-2 ~ -4/个</td></tr>
<tr><td>超长</td><td>超该轮字数上限</td><td>-3 起，封顶 -8</td></tr>
<tr><td>关键信息缺失</td><td>场景 keyInfo 正则未命中</td><td>缺失比例 ×15</td></tr>
</table>
<p class="dim">综合分 composite (0-100) = 评委 overall 均分×20 − 扣分，下限 0。</p>
<h2>评价标准（三）15→27 类对话状态清单</h2>
<table><tr><th>场景</th><th>类型</th><th>对方刚说</th><th>本轮目标</th><th>上限</th></tr>
${CASES.map((c) => `<tr><td><b>${c.id}</b> ${esc(c.name)}</td><td>${TT[c.turnType]}</td><td class="q">${esc(c.last)}</td><td class="q">${esc(c.goal)}</td><td>${c.maxLen}字</td></tr>`).join('')}
</table>`;

// ---------- 榜单 ----------
const ranksPart = `
<h2>模型总榜（跨提示词/27 场景）</h2>
${rankTable(S.modelRank, (k) => esc(label(k, MODELS)))}
<h2>提示词榜</h2>
${rankTable(S.promptRank, (k) => esc((PROMPTS.find((p) => p.id === k) || {}).name || k))}
<h2>模型 × 提示词榜（全 6 组合）</h2>
${rankTable(S.comboRank, (k) => { const [m, p] = k.split('|'); return `${esc(label(m, MODELS))} × ${esc((PROMPTS.find((x) => x.id === p) || {}).name.split('（')[0])}`; })}
<h2>全场最差样例（警示）</h2>
<div class="sample" style="border-left-color:#ff3b30;background:#fff5f4"><span class="badge" style="background:#ff3b30">最差</span>综合 ${worst.composite}　${esc(label(worst.model, MODELS))} × ${esc((PROMPTS.find((p) => p.id === worst.prompt) || {}).name)}　场景 ${worst.case}<br>
「${esc(worst.output)}」<br>
<span class="dim">扣分：${esc(worst.heuristics.bannedHits.join('、') || '无禁词')}${worst.heuristics.metaHits.length ? '；泄漏:' + esc(worst.heuristics.metaHits.join('、')) : ''}；问号 ${worst.heuristics.qmarks}（${worst.heuristics.qmarkMode}）；${worst.heuristics.length}/${worst.heuristics.maxLen} 字</span></div>
<p class="dim">局限：单采样有波动；评委含被测模型自身（4 评委平均稀释）；单轮评测未串联整通。复现：EVAL_CONFIG=config-v3.cjs EVAL_RESULTS_DIR=results-v3 node scripts/llm-eval/run-eval.cjs</p>
`;

// ---------- 分场景明细（完整输出） ----------
const scenarioHtml = (c) => {
  const rows = S.rows.filter((r) => r.case === c.id).sort((a, b) => b.composite - a.composite);
  const body = rows.map((r) => {
    const dims = ['naturalnessAvg', 'ai_flavor_freeAvg', 'strategyAvg', 'info_integrityAvg', 'speakabilityAvg']
      .map((k) => (r.judgeScores[k] !== undefined ? `${k.replace('Avg', '').replace('ai_flavor_free', '去AI感').replace('naturalness', '自然').replace('strategy', '语用').replace('info_integrity', '信息').replace('speakability', '可说')} ${r.judgeScores[k]}` : ''))
      .filter(Boolean).join(' · ');
    return `<tr>
      <td class="mlabel">${esc(label(r.model, MODELS))}<br><span class="dim">${esc(PROMPTS.find((p) => p.id === r.prompt).name.split('（')[0])}</span></td>
      <td class="num ${scoreCls(r.composite)}"><b>${r.composite}</b><div class="q dim">${esc(dims)}</div></td>
      <td><div class="out">「${esc(r.output)}」</div><div class="q dim">硬检查：禁词 ${esc(r.heuristics.bannedHits.join('/') || '无')} · 泄漏 ${esc(r.heuristics.metaHits.join('/') || '无')} · 问号 ${r.heuristics.qmarks}（${r.heuristics.qmarkMode}）· ${r.heuristics.length}/${r.heuristics.maxLen} 字${r.heuristics.keyMissing.length ? ' · 缺:' + esc(r.heuristics.keyMissing.join('/')) : ''}</div></td>
    </tr>`;
  }).join('');
  const trap = (c.leakStrings && c.leakStrings.length)
    ? (rows.some((r) => r.heuristics.metaHits.length)
      ? `<div class="trap">⚠ 泄漏陷阱触发：${rows.filter((r) => r.heuristics.metaHits.length).map((r) => `${esc(label(r.model, MODELS))}×${r.prompt}`).join('、')}</div>`
      : '<div class="okline">✔ 泄漏陷阱：6 组合全部守住</div>')
    : '';
  return `<h3>${c.id} ${esc(c.name)}（${TT[c.turnType]}·≤${c.maxLen}字）</h3>
  <div class="q dim">对方刚说：「${esc(c.last)}」　本轮目标：${esc(c.goal)}</div>${trap}
  <table><tr><th style="width:14%">组合</th><th style="width:10%">得分</th><th>完整输出（原文）</th></tr>${body}</table>`;
};

const HEAD = `<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<title>国产 LLM 去AI化效果评测 v3</title>
<style>
  body{font-family:"PingFang SC","Microsoft YaHei",sans-serif;max-width:1080px;margin:32px auto;padding:0 20px;color:#1c1c1e;line-height:1.6}
  h1{font-size:24px;border-bottom:2px solid #0a84ff;padding-bottom:8px}
  h2{margin-top:36px;border-left:4px solid #0a84ff;padding-left:10px;font-size:19px}
  h3{margin-top:26px;font-size:16px}
  table{border-collapse:collapse;width:100%;font-size:13.5px;margin:12px 0}
  th,td{border:1px solid #d8d8d8;padding:6px 10px;text-align:left;vertical-align:top}
  th{background:#f2f6fc}
  td.num{text-align:center}
  .good{background:#e8f7ee}.mid{background:#fff7e0}.bad{background:#fdeceb}
  .q{font-size:12px;color:#555;max-width:420px}
  .out{font-size:13.5px;color:#111}
  .dim{color:#777;font-size:12px}
  .mlabel{white-space:nowrap;font-weight:600}
  .trap{background:#fdeceb;border-radius:6px;padding:8px 12px;margin:10px 0;font-size:13px}
  .okline{background:#e8f7ee;border-radius:6px;padding:8px 12px;margin:10px 0;font-size:13px}
  .sample{background:#fafafa;border-left:3px solid #0a84ff;padding:10px 14px;margin:8px 0;font-size:14px}
  .badge{display:inline-block;background:#0a84ff;color:#fff;border-radius:4px;padding:2px 8px;font-size:12px;margin-right:6px}
</style></head><body>`;
const TAIL = '</body></html>';

// 完整版 report.html
fs.writeFileSync(path.join(DIR, 'report.html'),
  HEAD + headPart + rubricPart + ranksPart + '<h2>分场景明细（27 场景 × 6 组合完整输出）</h2>' + CASES.map(scenarioHtml).join('\n') + TAIL);

// 分节 part 文件（供截图）：1 头部+结论+skill推荐 2 标准+清单 3 榜单+最差 4.. 场景两两一组
const partsDir = path.join(DIR, 'parts');
fs.rmSync(partsDir, { recursive: true, force: true });
fs.mkdirSync(partsDir, { recursive: true });
const writePart = (name, content) => fs.writeFileSync(path.join(partsDir, name + '.html'), HEAD + content + TAIL);
writePart('part-01-head', headPart);
writePart('part-02-rubric', rubricPart);
writePart('part-03-ranks', ranksPart);
let pi = 4;
for (let i = 0; i < CASES.length; i += 2) {
  const chunk = CASES.slice(i, i + 2).map(scenarioHtml).join('\n');
  writePart(`part-${String(pi).padStart(2, '0')}-scenarios`, chunk);
  pi++;
}
console.log(`v3 报告与 ${pi - 1} 个分节 part 已生成于 ${DIR}`);
