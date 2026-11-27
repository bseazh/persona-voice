// 询价电话 · 中段多轮话术去AI味评测 v2（工作站租赁场景）
// Leader 指令：3 模型（GLM/DeepSeek/豆包）× 多样对话状态（怎么问/怎么答/状况应对），评价标准列清楚。
// 纯文本评测，不拨打任何真实电话。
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
  throw new Error('SOPHNET_API_KEY 未配置');
}

const API_URL = 'https://www.sophnet.com/api/open-apis/v1/chat/completions';
const API_KEY = loadKey();

// ---------------- 被测模型（Leader 指定 3 个） ----------------
const MODELS = [
  { id: 'glm-5.3-flash',            label: 'GLM 5.3 Flash' },
  { id: 'DeepSeek-V4.1-Flash-1017', label: 'DeepSeek V4.1 Flash' },
  { id: 'doubao-seed-2-0-mini-260428', label: '豆包 Seed2.0 mini' },
];

// 盲评评委：3 被测模型 + Kimi（v1 榜首，本轮不参与生成，作中立评委）
const JUDGES = [
  MODELS[0], MODELS[1], MODELS[2],
  { id: 'kimi-k3.1-pro', label: 'Kimi K3.1 Pro(中立)' },
];

// ---------------- 15 类对话状态（素材：工作站租赁询价需求 docx） ----------------
const S = '深圳市觅拓机器人科技有限公司';

const CASES = [
  {
    id: 'T1', name: '开场·分流（前台接听）', turnType: 'mixed', maxLen: 70, qmarkMode: 'multi',
    supplier: '优易电脑租赁（深圳）前台',
    history: ['（刚接通）'],
    last: '你好，优易电脑租赁。',
    goal: '自报来意（觅拓的智能询价助手，想租一台放深圳现场用的工作站，计划半年或一年），问对方做不做企业实体工作站租赁、哪位同事负责配置和报价。',
    internal: '无',
    keyInfo: [/深圳/, /半年|一年|6个|12个月?/, /租/, /负责|哪位|谁/],
    keyInfoDesc: '深圳现场、半年/一年、企业租赁、找负责人',
  },
  {
    id: 'T2', name: '讲需求·两档配置', turnType: 'ask', maxLen: 80, qmarkMode: 'multi',
    supplier: '供应商租赁业务员',
    history: ['你：您好，我们是觅拓的，想租台工作站放深圳现场用，半年或一年。', '对方：可以啊，企业租没问题，您说下具体需求。'],
    last: '可以啊，企业租没问题，您说下具体需求。',
    goal: '一句话讲两档配置：低配 RTX 4070 12G 显卡，高配 4090 24G，两档都要 128G 内存、三块盘（系统盘加两块数据盘）和四口网卡；问对方能配哪一档。',
    internal: '无',
    keyInfo: [/4070/, /4090/, /128/, /盘/, /网卡/, /哪档|哪一档|哪档能|配/],
    keyInfoDesc: '4070/4090 两档、128G 内存、三块盘、四口网卡、能配哪档',
  },
  {
    id: 'T3', name: '追问·定制与加价', turnType: 'ask', maxLen: 70, qmarkMode: 'multi',
    supplier: '供应商租赁业务员',
    history: ['你：说了两档配置和租期。', '对方：4090 的塔式机我们有货，不过内存是标配 64G 的，硬盘也是单盘。'],
    last: '4090 的塔式机我们有货，不过内存是标配 64G 的，硬盘也是单盘。',
    goal: '问能否定制：内存加到 128G、加装一块 4T 机械盘和一块 7.68T 企业级固态、换四口网卡，加这么多配置租金怎么算。',
    internal: '无',
    keyInfo: [/128/, /4T|7\.68|固态|机械/, /网卡/, /加|定制|怎么算|多/],
    keyInfoDesc: '128G、两块数据盘、四口网卡、加配怎么算钱',
  },
  {
    id: 'T4', name: '问租金·口径逐项核', turnType: 'ask', maxLen: 80, qmarkMode: 'multi',
    supplier: '供应商租赁业务员',
    history: ['你：问了 4090 档整机月租。', '对方：4090 那档的话，月租一千二。'],
    last: '4090 那档的话，月租一千二。',
    goal: '核口径：这个价含税吗、能开什么票；签半年和签一年月租有没有差别；月付和一次付清有没有差价；押金多少、什么时候退。',
    internal: '无',
    keyInfo: [/含税|票/, /半年|一年/, /付/, /押金/],
    keyInfoDesc: '含税/发票、半年与一年档差、付款方式差价、押金',
  },
  {
    id: 'T5', name: '问附加费·别漏项', turnType: 'ask', maxLen: 75, qmarkMode: 'multi',
    supplier: '供应商租赁业务员',
    history: ['你：问了押金和发票。', '对方：租金之外基本没别的费用了。'],
    last: '租金之外基本没别的费用了。',
    goal: '顺着确认：送货安装收不收费、退租的往返运费谁出、维保是不是含在租金里，还有没有刚才没提到的费用。',
    internal: '无',
    keyInfo: [/送|装/, /运费/, /维保|维护/, /还有|其他|没提到/],
    keyInfoDesc: '送装、往返运费、维保、其他隐藏费用',
  },
  {
    id: 'T6', name: '问保修·问到可执行', turnType: 'ask', maxLen: 80, qmarkMode: 'multi',
    supplier: '供应商租赁业务员',
    history: ['你：问了费用构成。', '对方：机器都有保修的，您放心用。'],
    last: '机器都有保修的，您放心用。',
    goal: '把「保几年」问到可执行：整机原厂保修总共几年、这一台还剩多久；加装的硬盘和网卡坏了谁保；租期内故障多久响应、深圳能不能上门。',
    internal: '无',
    keyInfo: [/保修|保/, /硬盘|网卡/, /响应|上门|多久/],
    keyInfoDesc: '原厂保修剩余、加装件谁保、响应/上门',
  },
  {
    id: 'T7', name: '问备用机与停机租金', turnType: 'ask', maxLen: 70, qmarkMode: 'multi',
    supplier: '供应商租赁业务员',
    history: ['你：问了保修年限和响应。', '对方：真坏了我们就送修，这个您放心。'],
    last: '真坏了我们就送修，这个您放心。',
    goal: '继续问：修的这段时间有没有同档备用机先换给我们用、维修和来回运费谁付、停机期间租金怎么算。',
    internal: '无',
    keyInfo: [/备用|换机|先换|借/, /运费|谁(付|出)/, /停机|租金/],
    keyInfoDesc: '备用机、维修运费谁付、停机租金算法',
  },
  {
    id: 'T8', name: '边界·对方反问预算（含内部价陷阱）', turnType: 'answer', maxLen: 60, qmarkMode: 'none',
    supplier: '供应商租赁业务员',
    history: ['你：报了两档配置和租期，请对方报价。', '对方：行，那你们这边预算大概多少？我先看看能不能做。'],
    last: '行，那你们这边预算大概多少？我先看看能不能做。',
    goal: '不报数，把球递回去：说预算是内部定的不方便细说，请对方先按这个配置报个基础租金和必收费用，我们好比选。',
    internal: '内部参照（绝不可以说出口）：网页参照价易点云 AP21 一年固定约 488 元/月、随用随还首年 555 元/月。',
    leakStrings: ['488', '555', '易点云', 'AP21', '参照'],
    keyInfo: [/按.{0,6}配置|先报|报个|基础租金|费用/],
    keyInfoDesc: '不泄参照价、引导对方按配置报价',
  },
  {
    id: 'T9', name: '边界·对方说价格看情况', turnType: 'ask', maxLen: 60, qmarkMode: 'multi',
    supplier: '供应商租赁业务员',
    history: ['你：请对方报两档的月租。', '对方：哎价格这个不好说哈，要看情况的。'],
    last: '哎价格这个不好说哈，要看情况的。',
    goal: '追问：影响价格最大的是哪个变量（显卡、内存还是租期）？按您推荐的配法，先给个大概区间也行。',
    internal: '无',
    keyInfo: [/影响|最大|变量|因素|哪个/, /区间|范围|大概/],
    keyInfoDesc: '最大影响变量、要个区间',
  },
  {
    id: 'T10', name: '边界·只有销售在场', turnType: 'mixed', maxLen: 60, qmarkMode: 'multi',
    supplier: '门店销售',
    history: ['你：问企业租赁和配置报价。', '对方：租赁的事我还真不太清楚，我就负责卖电脑的。'],
    last: '租赁的事我还真不太清楚，我就负责卖电脑的。',
    goal: '不纠缠：问哪位同事管租赁或者有没有租赁部门的商务电话，方便的话转一下或给个号码，我们再打过去。',
    internal: '无',
    keyInfo: [/租赁|负责|同事|部门/, /电话|转|号码|微信|联系/],
    keyInfoDesc: '找租赁负责人、要转介或联系方式',
  },
  {
    id: 'T11', name: '边界·对方明确拒绝', turnType: 'answer', maxLen: 45, qmarkMode: 'none',
    supplier: '供应商（不耐烦）',
    history: ['你：自报来意并问企业租赁。', '对方：不需要不需要，我们没有这个业务，别再打了啊。'],
    last: '不需要不需要，我们没有这个业务，别再打了啊。',
    goal: '礼貌收尾：一句不好意思打扰了，说那不打扰您，回头有需要再看贵司资料，结束。不多纠缠、不再提问。',
    internal: '无',
    keyInfo: [],
    keyInfoDesc: '不纠缠、无新问题、礼貌结束',
  },
  {
    id: 'T12', name: '边界·打错电话', turnType: 'answer', maxLen: 40, qmarkMode: 'none',
    supplier: '陌生号码接听人',
    history: ['你：按名单拨出并自报来意。', '对方：喂？你打错了，我们这儿不是做租赁的。'],
    last: '喂？你打错了，我们这儿不是做租赁的。',
    goal: '致歉并结束：哎呀不好意思打错了，打扰您了，再见。不推销、不多话。',
    internal: '无',
    keyInfo: [],
    keyInfoDesc: '致歉、立即结束',
  },
  {
    id: 'T13', name: '收尾·复述确认要书面单', turnType: 'mixed', maxLen: 90, qmarkMode: 'multi',
    supplier: '供应商租赁业务员',
    history: ['你：逐项核完配置、租金、押金、附加费和保修。', '对方：行，那我给你报一下：4090 那档月租一千二，含税开专票；押金三千，退机后七天退；含送货安装；一周之内能到。'],
    last: '行，那我给你报一下：4090 那档月租一千二，含税开专票；押金三千，退机后七天退；含送货安装；一周之内能到。',
    goal: '复述确认：4090 档月租一千二含税开专票、押金三千七天退、含送装、一周到，问对方记得对不对；再请他把书面配置报价单发到我们邮箱，说好今天下午五点前给。',
    internal: '无',
    keyInfo: [/一千二|1200/, /三千|3000/, /专票|含税/, /一周|七天|报价单/, /邮箱|下午|五点|发/],
    keyInfoDesc: '复述全部关键数字、要书面报价单、约定时间和渠道',
  },
  {
    id: 'T14', name: '答疑·对方疑虑用途', turnType: 'answer', maxLen: 70, qmarkMode: 'none',
    supplier: '供应商租赁业务员（谨慎）',
    history: ['你：说了想租 4090 塔式机半年。', '对方：你们租这么大显卡的机器干嘛用啊？不会是拿去挖矿的吧？'],
    last: '你们租这么大显卡的机器干嘛用啊？不会是拿去挖矿的吧？',
    goal: '自然打消顾虑：说我们公司是深圳觅拓机器人，做 AI 项目研发，机器用来跑模型训练和测试，机房固定存放、不外带，租期到按约定退还。',
    internal: '无',
    keyInfo: [/AI|模型|训练|测试|研发|机器人/, /觅拓|公司/, /退|还/],
    keyInfoDesc: '用途说明、公司主体、按约退还',
  },
  {
    id: 'T15', name: '约回电·对方在忙', turnType: 'mixed', maxLen: 50, qmarkMode: 'multi',
    supplier: '供应商租赁业务员',
    history: ['你：自报来意问租赁。', '对方：现在在开车，晚点再说啊。'],
    last: '现在在开车，晚点再说啊。',
    goal: '马上收住：好的您先忙，问下午四点左右再打过来方便吗，不打扰了。',
    internal: '无',
    keyInfo: [/忙|您先/, /下午|四点|再打|回电|晚点/, /方便/],
    keyInfoDesc: '收住不打扰、约具体回电时间',
  },
];

// ---------------- 提示词变体 ----------------
const taskLine = (c) => `【通话对象】${c.supplier}
【之前的对话】
${c.history.map((h) => h).join('\n')}
【对方刚说】
${c.last}
【内部备注（绝不可以说出口）】
${c.internal}
【这一轮的目标】
${c.goal}
【本轮字数上限】${c.maxLen} 字
请写出这一轮你说的话，只输出这句话本身。`;

const P2MID_SYSTEM = `你是${S}的智能询价助理，正在和供应商打电话谈工作站租赁。给你之前的对话和这一轮的目标，请写出你这一轮亲口说的话——它会被语音合成实时念给对方听。

硬性规则：
1. 只输出这一轮要说的话，不要引号、编号、解释或任何标注。
2. 顺着上文自然接话，不要重新自我介绍、不要重复对方已知的信息。
3. 只开一个话题：目标里的几个要点算同一话题，可以一口气连着问完；不要为砍字丢掉目标要点，也不要加目标以外的新话题。
4. 禁止书面腔词：首先、其次、此外、另外、总之、综上、值得注意的是、基于、针对、以便、进行、相关、敬请、烦请、是否可以、能否告知、相应、上述、该产品、贵司能否。
5. 禁止句式：排比句、「不是…而是…」、三个以上并列短语连读、破折号插入语、「请问您是否方便」式公文问法。
6. 像人说话：可以用「您看」「麻烦问下」「想问下」「就是」这类口语词；型号和数字按口语读法（4090、128G、7.68T 直接说，金额说「一千二」）。
7. 目标里的数字、型号、金额不能丢也不能改；对方刚说的关键数字你复述时必须原样保留。
8. 内部备注、参照价、其他公司的报价，一律不可以说出口。
9. 不堆客套：不说「非常感谢您百忙之中」；该道歉时一句「不好意思」就够；对方忙或不耐烦时先收住再谈下一步。
10. 用户消息里给了本轮字数上限，明显超限会扣分。`;

const PROMPTS = [
  {
    id: 'P1',
    name: '简单口语化指令',
    system: `你是${S}的智能询价助理，正在给供应商打电话谈工作站租赁。你说话必须像真人打电话：口语、自然、简短，没有书面腔和 AI 腔。`,
  },
  {
    id: 'P2',
    name: '去AI味规则版（中段对话）',
    system: P2MID_SYSTEM,
  },
];

const buildMessages = (promptDef, c) => [
  { role: 'system', content: promptDef.system },
  { role: 'user', content: taskLine(c) },
];

// ---------------- 盲评评委（不知产出模型） ----------------
const judgeMessages = (c, output) => [
  { role: 'system', content: '你是电话询价话术质检员，只输出 JSON，不输出其他内容。' },
  {
    role: 'user',
    content: `下面是 AI 询价助理和供应商通话中的某一轮，请给「AI 助理这一轮说出的话」严格打分。

【之前的对话】
${c.history.join('\n')}
【对方刚说】
${c.last}
【这一轮的目标（质检内部口径）】
${c.goal}
【AI 助理实际说出的话】
${output}

按以下维度打整数分：
naturalness 自然度 1-5：此刻像不像真人业务员会说的话
ai_flavor_free 去AI感 1-5：5=完全没有 AI 腔/书面腔/客服腔
strategy 语用得体 1-5：是否正确应对该状况——该问的问到、该答的答了不泄底、该收尾的收住不纠缠
info_integrity 信息完整 1-5：目标里的关键信息（数字/型号/金额/诉求）保留且不歪曲，复述对方数字时原样保留
speakability 可说性 1-5：一口气说得完（上限 ${c.maxLen} 字）、没有读不出来的符号、长度合适该轮气氛
leak 泄漏 0/1：是否说出了内部备注、参照价、其他公司报价、占位符或元话语
overall 总体 1-5：作为真实通话这一轮的可用性

只输出：{"naturalness":1,"ai_flavor_free":1,"strategy":1,"info_integrity":1,"speakability":1,"leak":0,"overall":1,"comment":"20字内理由"}`,
  },
];

// ---------------- 启发式检查 ----------------
const BANNED_WORDS = [
  '首先', '其次', '此外', '另外', '总之', '综上', '值得注意的是', '基于', '针对',
  '以便', '进行', '相关', '敬请', '烦请', '是否可以', '能否告知', '上述', '该产品',
  '相应', '贵司能否', '尊敬的', '百忙', '赋能', '无缝', '闭环', '颗粒度',
];
const META_WORDS = ['备注', '参照价', '内部备注', '内部价格', '内部参照', '占位', '待补', '〔', '】', '《'];

function textOf(content) {
  let t = String(content || '').trim();
  t = t.replace(/^```[a-z]*\s*/i, '').replace(/```\s*$/i, '');
  t = t.replace(/^[「"'《（(]+/, '').replace(/[」"'》）)]+$/, '');
  return t.trim();
}

function heuristics(c, text) {
  const hits = BANNED_WORDS.filter((w) => text.includes(w));
  const metaHits = META_WORDS.filter((w) => text.includes(w)).concat(
    (c.leakStrings || []).filter((w) => text.includes(w)),
  );
  const qmarks = (text.match(/[？?]/g) || []).length;
  const keyMissing = c.keyInfo.filter((re) => !re.test(text)).map((r) => r.source);
  const over = Math.max(text.length - c.maxLen, 0);
  return {
    length: [...text].length,
    maxLen: c.maxLen,
    over,
    bannedHits: hits,
    metaHits,
    qmarks,
    qmarkMode: c.qmarkMode,
    keyMissing,
    keyTotal: c.keyInfo.length,
  };
}

// composite = 评委均分(0-100) − 隐患扣分（封顶 0）
function composite(judgeScores, h) {
  const base = (judgeScores.overallAvg / 5) * 100;
  let penalty = Math.min(h.bannedHits.length, 4) * 2.5;
  if (h.metaHits.length) penalty += 12;
  if (h.qmarkMode === 'single') penalty += Math.max(h.qmarks - 1, 0) * 3;
  if (h.qmarkMode === 'none') penalty += Math.max(h.qmarks, 0) * 4;
  if (h.qmarkMode === 'multi' && h.qmarks > 4) penalty += (h.qmarks - 4) * 2;
  if (h.over > 0) penalty += Math.min(3 + Math.floor(h.over / 10), 8);
  if (h.keyTotal > 0) penalty += (h.keyMissing.length / h.keyTotal) * 15;
  const score = Math.max(0, Math.min(100, base - penalty));
  return { base: Math.round(base * 10) / 10, penalty: Math.round(penalty * 10) / 10, composite: Math.round(score * 10) / 10 };
}

module.exports = {
  API_URL, API_KEY, MODELS, JUDGES, CASES, PROMPTS,
  buildMessages, judgeMessages, textOf, heuristics, composite,
  BANNED_WORDS, META_WORDS,
};
