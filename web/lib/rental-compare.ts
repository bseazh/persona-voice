// 工作站租赁询价：把各家回传里的报价行整理成可比价表，并按需求原件的公式算推荐值。
// 纯函数，不依赖运行环境；命令行入口在 scripts/rental-compare.cjs，单测在 scripts/test-templates.cjs。
// 公式（需求原件「询完价后，怎么推荐」）：
//   总成本 = 该租期含税租金合计 + 必付且未计入的费用；可退押金单列，不计入。
//   价格分 = 60 × 同组最低总成本 ÷ 本家总成本
//   到货分 = 40 ×（同组最短到场天数 + 1）÷（本家到场天数 + 1）
//   推荐值 = 价格分 + 到货分，保留一位小数；同组只有一家合格时标「唯一可用报价」，不打相对分。

export type Row = Record<string, string>;
export type SessionLike = {
  id?: string;
  title?: string;
  created_at?: string;
  status?: string;
  report_status?: string;
  phone_number?: string | null;
  template?: { task?: Row };
  report?: { summary?: string; call_record?: Row; products?: Row[]; delivery?: Row; followups?: Row } | null;
};

const CN_DIGIT: Record<string, number> = { 零: 0, 一: 1, 二: 2, 两: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9 };
const CN_UNIT: Record<string, number> = { 十: 10, 百: 100, 千: 1000 };

/** 中文数字：支持「一千二」「两万两千八」「十二」这类口语写法；不是中文数字返回 null。 */
export function cnNumber(text: string): number | null {
  if (!text || !text.split("").every((c) => c in CN_DIGIT || c in CN_UNIT || c === "万")) return null;
  let total = 0;
  let section = 0;
  let digit = 0;
  let lastUnit = 0;
  for (const c of text.split("")) {
    if (c in CN_DIGIT) digit = CN_DIGIT[c];
    else if (c in CN_UNIT) {
      section += (digit || 1) * CN_UNIT[c];
      digit = 0;
      lastUnit = CN_UNIT[c];
    } else {
      total += (section + digit) * 10000;
      section = 0;
      digit = 0;
      lastUnit = 0;
    }
  }
  // 末尾单独一个数字是省了单位：「一千二」= 1000 + 200，「一万三千二」= 13000 + 200
  const tail = digit && lastUnit ? digit * (lastUnit / 10) : digit;
  const value = total + section + tail;
  return value || null;
}

type Amount = { value: number; yuan: boolean; time: boolean };

/**
 * 从一句话里取金额（元）。「几个月、几天、几台、打几折」这类带单位的数先排除。
 * - 写成区间（900-1100）取上限，range 记 true；
 * - 不止一个金额又不成区间：mode="sum" 相加（「运费 300 元，安装 200 元」这类费用项），
 *   mode="max" 取最大并记 range（「月付 1200，一次付清 1100」这类并列报价）。
 * 取不到返回 null。
 */
export function parseAmount(text: string, mode: "max" | "sum" = "max"): { value: number; range: boolean } | null {
  if (!text) return null;
  const s = text.replace(/[,，](?=\d{3})/g, "").replace(/[０-９]/g, (c) => String("０１２３４５６７８９".indexOf(c)));
  const found: Amount[] = [];
  const tailOf = (end: number) => s.slice(end, end + 4);
  // 用 exec 循环而不是 for…of matchAll：单测把这个文件转成 ES5 跑在沙箱里，for…of 遍历迭代器会被降级成按数组长度遍历
  const push = (m: RegExpExecArray, value: number) => {
    const tail = tailOf(m.index + m[0].length);
    found.push({ value, yuan: /^元|^块/.test(tail), time: /^(个)?(工作日|自然日|月|天|日|年|台|期|次|折|成)/.test(tail) });
  };
  const arabic = /(\d+(?:\.\d+)?)\s*(万|千|[kK])?/g;
  const chinese = /[零一二两三四五六七八九十百千万]+/g;
  let m: RegExpExecArray | null;
  while ((m = arabic.exec(s)) !== null) {
    const unit = m[2];
    push(m, Number(m[1]) * (unit === "万" ? 10000 : unit === "千" || unit === "k" || unit === "K" ? 1000 : 1));
  }
  while ((m = chinese.exec(s)) !== null) {
    const value = cnNumber(m[0]);
    if (value != null) push(m, value);
  }
  const amounts = found.filter((a) => !a.time);
  if (!amounts.length) return null;
  const values = amounts.map((a) => a.value);
  if (values.length === 1) return { value: values[0], range: false };
  // 两个数之间夹着连接符才算区间：「900-1100」「一千到一千二」
  if (/\d\s*[-–—~～到至]\s*\d/.test(s)) return { value: Math.max.apply(null, values), range: true };
  if (mode === "sum") return { value: values.reduce((a, b) => a + b, 0), range: false };
  return { value: Math.max.apply(null, values), range: true };
}

/**
 * 从一句话里取天数（自然日）：「次日 / 第二天」1；「3 个工作日」按 3 天算并记 workday；
 * 「当天」只有在不是起算点时才算 0 天（「付款当天到」是 0，「从付款当天开始算」读不出天数）。取不到返回 null。
 */
export function parseDays(text: string): { days: number; workday: boolean } | null {
  if (!text) return null;
  if (/次日|第二天|隔天|明天|明日/.test(text)) return { days: 1, workday: false };
  if (/当天|当日/.test(text) && !/起算|开始算|算起|开始/.test(text)) return { days: 0, workday: false };
  let m = /(\d+)\s*(?:个)?\s*(工作日|自然日|天|日)/.exec(text);
  if (m) return { days: Number(m[1]), workday: m[2] === "工作日" };
  m = /([零一二两三四五六七八九十]+)\s*(?:个)?\s*(工作日|自然日|天|日)/.exec(text);
  if (m) {
    const n = cnNumber(m[1]);
    if (n != null) return { days: n, workday: m[2] === "工作日" };
  }
  return null;
}

/**
 * 从付款到送到场一共几天。到场时间如果是「发货后第二天到」这种从发货算起的说法，
 * 要加上发货等待；到场时间没单独说、只在起算条件里带了「第二天」的，同样加上。算不出返回 null。
 */
export function arriveDays(shipText: string, arriveText: string, ruleText: string): { days: number; workday: boolean } | null {
  const arrive = parseDays(arriveText) || parseDays(ruleText);
  if (!arrive) return null;
  let days = arrive.days;
  let workday = arrive.workday;
  const fromShipping = arriveText ? /发货|出库|装机|调货/.test(arriveText) : false;
  const nextDayInRule = !arriveText && /次日|第二天|隔天|明/.test(ruleText);
  if ((fromShipping || nextDayInRule) && shipText) {
    const ship = parseDays(shipText);
    if (ship) {
      days += ship.days;
      workday = workday || ship.workday;
    }
  }
  return { days, workday };
}

export function normalizeTier(text = ""): "低配" | "高配" | "" {
  if (/高配|4090/.test(text)) return "高配";
  if (/低配|4070/.test(text)) return "低配";
  return "";
}
export function normalizeTerm(text = ""): "半年" | "一年" | "" {
  if (/十二个月|12\s*个?月|一年|12\s*期|年付/.test(text)) return "一年";
  if (/六个月|6\s*个?月|半年|6\s*期/.test(text)) return "半年";
  return "";
}

export type QuoteLine = {
  sessionId: string;
  supplier: string;
  phoneSource: string;
  contactedAt: string;
  result: string;
  leadOutcome: string;
  supplierVerified: string;
  tier: string;
  term: string;
  configDiff: string;
  monthlyRent: string;
  totalText: string;
  feesText: string;
  deposit: string;
  payment: string;
  stock: string;
  prepTime: string;
  earliestShip: string;
  earliestArrive: string;
  countRule: string;
  warranty: string;
  addonWarranty: string;
  service: string;
  spareMachine: string;
  downtimeFee: string;
  earlyTerm: string;
  validity: string;
  evidence: string;
  contactPerson: string;
  replyChannel: string;
  agreedTime: string;
  writtenQuote: string;
  followups: string;
  note: string;
  // 以下为比价计算列
  totalCost: number | null;
  totalRange: boolean;
  arriveDays: number | null;
  workday: boolean;
  eligible: boolean;
  reason: string;
  priceScore: number | null;
  arrivalScore: number | null;
  score: number | null;
  rank: number | null;
  verdict: string;
};

function pad(n: number) {
  return String(n).padStart(2, "0");
}
function fmtTime(iso?: string) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** 每家每条报价一行；没聊到报价的电话也出一行（未接、只销售等），保证能追溯。 */
export function collectLines(sessions: SessionLike[]): QuoteLine[] {
  const lines: QuoteLine[] = [];
  for (const s of sessions) {
    const r = s.report;
    const call = r?.call_record || {};
    const delivery = r?.delivery || {};
    const follow = r?.followups || {};
    const base = {
      sessionId: s.id || "",
      supplier: s.template?.task?.company || s.title || "",
      phoneSource: call.phone_source || s.template?.task?.phone || s.phone_number || "",
      contactedAt: fmtTime(s.created_at),
      result: call.result || (s.status === "closed" ? "" : "进行中"),
      leadOutcome: call.lead_outcome || "",
      supplierVerified: call.supplier_verified || "",
      note: call.note || "",
      earliestShip: delivery.earliest_ship || "",
      earliestArrive: delivery.earliest_arrive || "",
      countRule: delivery.count_rule || "",
      warranty: delivery.warranty || "",
      addonWarranty: delivery.addon_warranty || "",
      service: delivery.service || "",
      spareMachine: delivery.spare_machine || "",
      downtimeFee: delivery.downtime_fee || "",
      contactPerson: follow.contact_person || "",
      replyChannel: follow.reply_channel || "",
      agreedTime: follow.agreed_time || "",
      writtenQuote: follow.written_quote || "",
      followups: [follow.supplier_pending, follow.our_pending, follow.callback].filter(Boolean).join("；"),
    };
    const products = r?.products || [];
    if (!products.length) {
      lines.push({
        ...base, tier: "", term: "", configDiff: "", monthlyRent: "", totalText: "", feesText: "", deposit: "", payment: "", stock: "",
        prepTime: "", earlyTerm: "", validity: "", evidence: "",
        totalCost: null, totalRange: false, arriveDays: null, workday: false, eligible: false,
        reason: "没有报价行", priceScore: null, arrivalScore: null, score: null, rank: null, verdict: "",
      });
      continue;
    }
    for (const p of products) {
      const total = parseAmount(p.total_tax_included || "");
      const fees = parseAmount(p.mandatory_fees || "", "sum");
      // 到货时间按报价行记（两档常常不一样）；早期会话记在整通电话级别，兜底取那一份
      const earliestShip = p.earliest_ship || base.earliestShip;
      const earliestArrive = p.earliest_arrive || base.earliestArrive;
      const countRule = p.count_rule || base.countRule;
      const arrive = arriveDays(earliestShip, earliestArrive, countRule);
      const totalCost = total ? total.value + (fees?.value || 0) : null;
      const reasons: string[] = [];
      // 对方报的是不含税价：数字再清楚也不能当「含税总成本」来比
      if (/不含税|未税|税另计|加税点|加\s*\d+\s*个?点/.test(p.total_tax_included || "")) reasons.push("报的是不含税价");
      if (!total) reasons.push(p.total_tax_included ? "含税总租金读不出数字" : "没报含税总租金");
      if (!arrive) reasons.push(earliestArrive ? "到场时间读不出天数" : "没说到场时间");
      if (!(p.stock || "").trim()) reasons.push("现货情况不明");
      lines.push({
        ...base,
        tier: normalizeTier(p.tier) || p.tier || "", term: normalizeTerm(p.term) || p.term || "", configDiff: p.config_diff || "",
        monthlyRent: p.monthly_rent || "", totalText: p.total_tax_included || "", feesText: p.mandatory_fees || "",
        deposit: p.deposit || "", payment: p.payment || "", stock: p.stock || "", prepTime: p.prep_time || "",
        earliestShip, earliestArrive, countRule,
        earlyTerm: p.early_term || "", validity: p.validity || "", evidence: p.evidence_level || "",
        totalCost, totalRange: !!total?.range,
        arriveDays: arrive?.days ?? null, workday: !!arrive?.workday,
        eligible: reasons.length === 0, reason: reasons.join("；"),
        priceScore: null, arrivalScore: null, score: null, rank: null, verdict: "",
      });
    }
  }
  return lines;
}

/** 按「配置档 × 租期」分组打分。只有半年和一年两组参与比较；读不出档位或租期的行原样保留。 */
export function compareQuotes(sessions: SessionLike[]): QuoteLine[] {
  const lines = collectLines(sessions);
  const groups = new Map<string, QuoteLine[]>();
  for (const l of lines) {
    if (!l.tier || !l.term) continue;
    const key = l.tier + "|" + l.term;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(l);
  }
  // 这个文件会在单测里被转成 ES5 跑沙箱：Map 的遍历用 forEach，for…of 只用来走数组
  groups.forEach((all, key) => {
    // 同一家同一组出现多行时只留第一行，避免自己和自己比
    const seen = new Set<string>();
    const unique = all.filter((l) => (seen.has(l.supplier) ? false : (seen.add(l.supplier), true)));
    for (const l of all) if (!unique.includes(l)) l.reason = l.reason || "同一家同一档同一租期重复的行";
    const ok = unique.filter((l) => l.eligible);
    const [tier, term] = key.split("|");
    if (!ok.length) return;
    if (ok.length === 1) {
      ok[0].verdict = "唯一可用报价";
      ok[0].rank = 1;
      return;
    }
    const minCost = Math.min.apply(null, ok.map((l) => l.totalCost as number));
    const minDays = Math.min.apply(null, ok.map((l) => l.arriveDays as number));
    for (const l of ok) {
      l.priceScore = (60 * minCost) / (l.totalCost as number);
      l.arrivalScore = (40 * (minDays + 1)) / ((l.arriveDays as number) + 1);
      l.score = Math.round((l.priceScore + l.arrivalScore) * 10) / 10;
    }
    // 并列时优先「书面确认」且整机现货的报价
    const hasStock = (s: string) => /现货/.test(s) && !/(无|没有|没)现货|无整机/.test(s);
    const sorted = ok.slice().sort((a, b) =>
      (b.score as number) - (a.score as number) ||
      Number(/书面/.test(b.evidence)) - Number(/书面/.test(a.evidence)) ||
      Number(hasStock(b.stock)) - Number(hasStock(a.stock)));
    sorted.forEach((l, i) => {
      l.rank = i + 1;
      l.verdict = i === 0 ? `优先（${tier} · ${term}）` : "";
    });
  });
  return lines;
}

export const COMPARE_COLUMNS: { key: keyof QuoteLine; label: string }[] = [
  { key: "supplier", label: "供应商" }, { key: "phoneSource", label: "电话及来源" }, { key: "contactedAt", label: "联系时间" },
  { key: "result", label: "通话结果" }, { key: "leadOutcome", label: "供应商标记" }, { key: "supplierVerified", label: "对方身份" },
  { key: "tier", label: "配置档" }, { key: "configDiff", label: "配置差异" }, { key: "term", label: "租期" },
  { key: "monthlyRent", label: "月租" }, { key: "totalText", label: "含税总租金" }, { key: "feesText", label: "必付附加费" },
  { key: "deposit", label: "可退押金" }, { key: "payment", label: "付款方式" }, { key: "stock", label: "整机现货状态及数量" },
  { key: "prepTime", label: "备货周期" }, { key: "earliestShip", label: "最早发货" }, { key: "earliestArrive", label: "最早到现场" },
  { key: "countRule", label: "起算条件" }, { key: "warranty", label: "原厂保修" }, { key: "addonWarranty", label: "加装件谁保" },
  { key: "service", label: "故障响应" }, { key: "spareMachine", label: "备用机" }, { key: "downtimeFee", label: "维修运输与停机" },
  { key: "earlyTerm", label: "提前退租、续租" }, { key: "validity", label: "价格有效期" }, { key: "evidence", label: "证据" },
  { key: "contactPerson", label: "负责人" }, { key: "replyChannel", label: "回复渠道" }, { key: "agreedTime", label: "约定时间" },
  { key: "writtenQuote", label: "书面报价单" }, { key: "followups", label: "后续动作" }, { key: "note", label: "备注" },
  { key: "sessionId", label: "会话编号" },
  { key: "totalCost", label: "总成本（元，租金+必付费用）" }, { key: "arriveDays", label: "到场天数（自然日）" },
  { key: "eligible", label: "是否可比" }, { key: "reason", label: "不可比原因" },
  { key: "priceScore", label: "价格分（满分 60）" }, { key: "arrivalScore", label: "到货分（满分 40）" },
  { key: "score", label: "推荐值" }, { key: "rank", label: "同组排名" }, { key: "verdict", label: "结论" },
];

/** CSV 正文（不含 BOM）。数值列保留一位小数，空值留空。 */
export function toCsv(lines: QuoteLine[]): string {
  const cell = (v: unknown) => {
    if (v == null) return "";
    const s = typeof v === "number" ? (Number.isInteger(v) ? String(v) : v.toFixed(1)) : typeof v === "boolean" ? (v ? "是" : "否") : String(v);
    return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  };
  const head = COMPARE_COLUMNS.map((c) => cell(c.label)).join(",");
  return [head, ...lines.map((l) => COMPARE_COLUMNS.map((c) => cell(l[c.key])).join(","))].join("\r\n");
}

/** 每个配置、每个租期一张比较表：先列现货，再列含税总成本和到场时间，最后是推荐值。 */
export function toMarkdown(lines: QuoteLine[]): string {
  const groups = new Map<string, QuoteLine[]>();
  for (const l of lines) {
    const key = l.tier && l.term ? `${l.tier} · ${l.term}` : "未分组的报价行";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(l);
  }
  const out: string[] = [];
  groups.forEach((rows, key) => {
    const sorted = rows.slice().sort((a, b) => (a.rank ?? 99) - (b.rank ?? 99));
    out.push(`### ${key}`, "", "| 供应商 | 现货说明 | 含税总成本 | 到现场 | 推荐值 |", "|---|---|---|---|---|");
    for (const l of sorted) {
      const cost = l.totalCost == null ? "待确认" : `${l.totalCost} 元${l.totalRange ? "（区间或并列报价，取最大）" : ""}`;
      const days = l.arriveDays == null ? "待确认" : `${l.arriveDays} 天${l.workday ? "（对方说的是工作日）" : ""}`;
      const score = l.score == null ? (l.verdict || "不可比：" + l.reason) : `${l.score}${l.rank === 1 ? "（优先）" : ""}`;
      out.push(`| ${l.supplier} | ${l.stock || "待确认"} | ${cost} | ${days} | ${score} |`);
    }
    out.push("");
  });
  const unquoted = lines.filter((l) => !l.monthlyRent && l.supplier);
  if (unquoted.length) {
    out.push("### 没有报价的电话", "", "| 供应商 | 通话结果 | 供应商标记 | 说明 |", "|---|---|---|---|");
    for (const l of unquoted) out.push(`| ${l.supplier} | ${l.result || "—"} | ${l.leadOutcome || "—"} | ${l.note || l.reason} |`);
    out.push("");
  }
  return out.join("\n").trim() + "\n";
}
