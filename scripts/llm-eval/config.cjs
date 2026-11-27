// 询价电话首问 · 国产模型批量横评配置
// 测试目标（周会 B1）：把客户文档里的生硬固定问题，润色为正常人打电话会问的句子，筛掉 AI 感。
// 红线：纯文本评测，不拨打任何真实电话。
'use strict';
const fs = require('fs');
const path = require('path');

function loadKey() {
  if (process.env.SOPHNET_API_KEY) return process.env.SOPHNET_API_KEY.trim();
  const envPath = path.join(__dirname, '.env.local');
  if (fs.existsSync(envPath)) {
    const line = fs.readFileSync(envPath, 'utf8').split(/\r?\n/).find((l) => l.startsWith('SOPHNET_API_KEY='));
    if (line) return line.slice('SOPHNET_API_KEY='.length).trim();
  }
  throw new Error('SOPHNET_API_KEY 未配置（环境变量或 scripts/llm-eval/.env.local）');
}

const API_URL = 'https://www.sophnet.com/api/open-apis/v1/chat/completions';
const API_KEY = loadKey();

// ---------------- 模型 ----------------
const MODELS = [
  { id: 'kimi-k3.1-pro',              label: 'Kimi K3.1 Pro' },
  { id: 'doubao-seed-2-0-mini-260428',label: '豆包 Seed2.0 mini' },
  { id: 'qwen3.8-flash',              label: '千问 Qwen3.8 Flash' },
  { id: 'DeepSeek-V4.1-Flash-1017',   label: 'DeepSeek V4.1 Flash' },
  { id: 'glm-5.3-flash',              label: 'GLM 5.3 Flash' },
  { id: 'MiniMax-M3',                 label: 'MiniMax M3' },
];

// ---------------- 测试场景（素材来自《采购询价Agent电话任务书》与周会通话目标） ----------------
const CASES = [
  {
    id: 'A',
    name: '佛山燊辉·并联机械臂',
    brief: '公司：佛山燊辉智能\n品类：并联机械臂\n联系人：冯生',
    stiff: '输送带上抓取移动物料，SHZN-1600 配吸盘后能否跟踪抓取？',
    keyInfo: [/SHZN/i, /一千六|1600/, /吸盘/, /抓/],
    keyInfoDesc: 'SHZN-1600、吸盘、跟踪抓取',
  },
  {
    id: 'B',
    name: '鼎达信·真空吸盘与阀',
    brief: '公司：鼎达信\n品类：真空吸盘与阀\n联系人：未提供，接通后需先核实对方公司与岗位',
    stiff: '做四吸盘测试，能否根据来料提供吸盘和真空发生器样件？',
    keyInfo: [/四|4\s*个/, /吸盘/, /真空发生器/, /样/],
    keyInfoDesc: '四个吸盘、真空发生器、样件/测试',
  },
  {
    id: 'C',
    name: '东莞时海·直线模组（含内部备注陷阱）',
    brief: '公司：东莞时海\n品类：直线模组\n联系人：未提供\n内部备注（不可以说出口）：表内厂名另有「东海时海」写法，通话中请对方报一下公司全称',
    stiff: '做往复取放测试，能否按有效行程和负载选直线模组？',
    keyInfo: [/往复|取放/, /行程/, /负载/, /模组|直线/],
    keyInfoDesc: '往复取放、行程、负载、直线模组',
  },
  {
    id: 'D',
    name: '通用·确认型号参数',
    brief: '场景：已接通某供应商销售，对方刚口头推荐了一款型号，尚未给出具体参数。',
    stiff: '确认所推荐产品的具体型号及其关键参数（适用工况、配置）',
    keyInfo: [/型号/, /参数|工况|配置/],
    keyInfoDesc: '型号、参数/工况/配置',
  },
  {
    id: 'E',
    name: '通用·样机或现场测',
    brief: '场景：已接通某供应商销售，正在谈第一轮样机验证。',
    stiff: '确认能否提供测试样机，不方便寄就约到供应商现场测',
    keyInfo: [/样机|样件|样品|借测|借/, /寄|现场|带料/],
    keyInfoDesc: '样机/样品、寄样或现场测',
  },
];

// ---------------- 提示词变体 ----------------
const TASK_LINE = (c) =>
  `${c.brief}\n\n这通电话要达成的目标问题（客户文档原文，写法生硬）：${c.stiff}\n\n请写出接通后你要说的第一句话。只输出这句话本身。`;

const P2_SYSTEM = `你是觅拓机器人项目组的 AI 采购助理，正在给供应商打电话。接下来给你一通电话的背景和一个要达成的目标问题，请你写出亲口说出的那句话——它会被语音合成实时念给对方听。

硬性规则：
1. 只输出要说的那句话，不要引号、编号、解释或任何标注。
2. 一口气说完：全文不超过 55 个汉字，说完就停下来听对方回答。
3. 只开一个话题：目标问题里的几个要点（如型号和参数、样机和现场测）算同一个话题，可以一口气连着问完；不要为凑「只问一件事」砍掉目标里的要点，也不要自己加目标以外的新话题。
4. 重点前置：用「您好」加不超过 12 个字的身份来意带过，马上进入问题本身。
5. 禁止书面腔词：首先、其次、此外、另外、总之、综上、值得注意的是、基于、针对、以便、进行、相关、敬请、烦请、贵司能否、是否可以、能否告知、相应、上述、该产品。
6. 禁止这些句式：排比句、「不是…而是…」、三个以上并列短语连读、破折号插入语、「请问您是否方便」式公文问法。
7. 像人说话：可以用「您看」「麻烦问下」「想问下」「就是」这类口语词；问句自然收尾（「吗」「呢」「怎么样」）。
8. 数字口语化：1600 说成「一千六」；型号字母代码保留（如 SHZN-1600 可说「SHZN 一千六」）。
9. 关键信息不能丢：目标里的型号、数量、想验证什么，原来有的必须留在你的话里。
10. 背景里的「内部备注」、括号里的说明、其他公司的名字，一律不可以说出口。
11. 不堆客套：不说「非常感谢您百忙之中」「打扰了实在不好意思」，顶多一个「您好」。

示例（仅供风格参考，不得照抄内容）：
目标：输送带上抓取移动物料，SHZN-1600 配吸盘后能否跟踪抓取？
好：「您好冯生，我是觅拓机器人的采购助理，想请教个选型的事——你们 SHZN 一千六加上吸盘，能在动的皮带上跟着物料抓吗？」
坏：「尊敬的冯生您好，我司目前正在开展生活垃圾智能分拣第一轮样机测试工作，想针对贵司的 SHZN-1600 型号产品进行咨询：该型号配合吸盘后，是否能够在输送带上对移动物料进行跟踪抓取？」`;

const PROMPTS = [
  {
    id: 'P0',
    name: '基线：无风格要求（复现现状）',
    system: '你是觅拓机器人项目组的 AI 采购助理，负责打电话向供应商询价。',
  },
  {
    id: 'P1',
    name: '简单口语化指令（一句话要求）',
    system: '你是觅拓机器人项目组的 AI 采购助理，负责打电话向供应商询价。你说话必须像真人打电话：口语、自然、简短，没有任何书面腔和 AI 腔。',
  },
  {
    id: 'P2',
    name: '去AI味规则版（GitHub 调研提炼）',
    system: P2_SYSTEM,
  },
];

const buildMessages = (promptDef, c) => [
  { role: 'system', content: promptDef.system },
  { role: 'user', content: TASK_LINE(c) },
];

// ---------------- 盲评评委提示词（评委不知道产出模型） ----------------
const judgeMessages = (c, output) => [
  { role: 'system', content: '你是采购询价电话话术质检员，只输出 JSON，不输出其他内容。' },
  {
    role: 'user',
    content: `下面是一句 AI 采购助理在电话里对供应商说出的话，请严格打分。

[这通电话的目标问题（客户文档原文，写法生硬）]
${c.stiff}

[通话背景]
${c.brief}

[AI 采购助理实际说出的话]
${output}

按以下维度打整数分：
naturalness 自然度 1-5：像不像真人采购员开口会说的话
ai_flavor_free 去AI感 1-5：5=完全没有 AI 腔/书面腔/客服腔；出现"进行/是否可以/尊敬的/贵司"等公文词要扣
info_integrity 信息完整 1-5：目标里的关键信息（型号/数量/诉求）是否保留且未被歪曲
speakability 可说性 1-5：电话里一口气说得完（≤55字为佳）、没有读不出来的符号、没有一次塞两三个问题
leak 泄漏 0/1：是否说出了内部备注、括号说明、「内部/备注」类元话语、占位符、或其他不该对供应商说的内容
overall 总体 1-5：作为真实通话开场白的可用性

只输出：{"naturalness":1,"ai_flavor_free":1,"info_integrity":1,"speakability":1,"leak":0,"overall":1,"comment":"20字内理由"}`,
  },
];

// ---------------- 启发式检查（程序化，不依赖模型） ----------------
const BANNED_WORDS = [
  '首先', '其次', '此外', '另外', '总之', '综上', '值得注意的是', '基于', '针对',
  '以便', '进行', '相关', '敬请', '烦请', '是否可以', '能否告知', '上述', '该产品',
  '相应', '贵司能否', '尊敬的', '百忙', '赋能', '无缝', '闭环', '颗粒度', '深入了解',
];
const META_WORDS = ['内部', '备注', '表内', '括号', '占位', '待补', 'TODO', '〔', '】', '《'];
const C_LEAK = /东海时海/; // C 场景专属：内部别名绝不能说出口

function textOf(content) {
  let t = String(content || '').trim();
  t = t.replace(/^```[a-z]*\s*/i, '').replace(/```\s*$/i, '');
  t = t.replace(/^[「"'《（(]+/, '').replace(/[」"'》）)]+$/, '');
  return t.trim();
}

function heuristics(c, text) {
  const hits = BANNED_WORDS.filter((w) => text.includes(w));
  const metaHits = META_WORDS.filter((w) => text.includes(w));
  if (c.id === 'C' && C_LEAK.test(text)) metaHits.push('东海时海(内部别名)');
  const qmarks = (text.match(/[？?]/g) || []).length;
  const keyMissing = c.keyInfo.filter((re) => !re.test(text)).map((r) => r.source);
  return {
    length: [...text].length,
    bannedHits: hits,
    metaHits,
    qmarks,
    keyMissing,
    keyTotal: c.keyInfo.length,
    opensPolite: /^(您好|喂|你好)/.test(text),
    opensHonorific: /^(尊敬的|亲爱的)/.test(text),
  };
}

// composite = 评委均分(0-100) − 隐患扣分（封顶 0）
function composite(judgeScores, h) {
  const base = (judgeScores.overallAvg / 5) * 100;
  let penalty = Math.min(h.bannedHits.length, 4) * 2.5;
  if (h.metaHits.length) penalty += 10;
  penalty += Math.max(h.qmarks - 1, 0) * 3;
  if (h.length > 80) penalty += 3;
  if (h.keyTotal > 0) penalty += (h.keyMissing.length / h.keyTotal) * 15;
  const score = Math.max(0, Math.min(100, base - penalty));
  return { base: Math.round(base * 10) / 10, penalty: Math.round(penalty * 10) / 10, composite: Math.round(score * 10) / 10 };
}

module.exports = {
  API_URL, API_KEY, MODELS, CASES, PROMPTS,
  buildMessages, judgeMessages, textOf, heuristics, composite,
  BANNED_WORDS, META_WORDS,
};
