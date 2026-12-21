/**
 * M8.5 · 测试演练纯逻辑：参考答词卡生成 + 行业感知默认演练供应商名。
 * （纯函数，web/tests/m85-export.test.mjs 离线覆盖；不发任何请求。）
 */
import type { CSSProperties } from "react";

import type { CallTaskView, GoalStatusValue } from "./types";

export interface RehearsalQA {
  field: string;
  question: string;
  answer: string;
}

/** 真机白名单演练默认号码（服务端硬锁同一号码）。 */
export const REHEARSAL_PHONE = "19221659824";
export const REHEARSAL_SUPPLIER_ID = "rehearsal_default";

/** 行业关键词 → 默认演练供应商名（首通串台复盘：咖啡纸杯带上了电脑租赁供应商）。 */
const INDUSTRY_SUPPLIER_HINTS: Array<{ keywords: string[]; name: string }> = [
  { keywords: ["咖啡", "纸杯", "印刷", "包装", "彩盒", "名片", "画册"], name: "广州优印测试供应商（白名单演练）" },
  { keywords: ["保洁", "清洁", "开荒"], name: "深圳洁安测试供应商（白名单演练）" },
  { keywords: ["团建", "拓展", "策划"], name: "深圳趣团测试供应商（白名单演练）" },
  { keywords: ["cnc", "加工", "机加", "钣金"], name: "东莞精工测试供应商（白名单演练）" },
];

export function rehearsalSupplierName(request: string): string {
  const text = (request || "").toLowerCase();
  for (const hint of INDUSTRY_SUPPLIER_HINTS) {
    if (hint.keywords.some((kw) => text.includes(kw))) return hint.name;
  }
  const trimmed = request.trim().slice(0, 12);
  return trimmed ? `白名单演练供应商（${trimmed}…）` : "白名单演练测试供应商";
}

/**
 * 生成计划后附加 1 条与当前需求行业匹配的白名单演练供应商（19221659824），
 * 防止「需求文本 ↔ 供应商名单」串台（首通复盘：定制咖啡纸杯带上了电脑租赁）。
 */
export function ensureRehearsalSupplier(tasks: CallTaskView[], request: string): CallTaskView[] {
  if (!tasks.length) return tasks;
  if (tasks.some((t) => t.supplier.supplier_id === REHEARSAL_SUPPLIER_ID)) return tasks;
  const base = tasks[0];
  const rehearsal: CallTaskView = {
    ...base,
    call_task_id: `${base.parent_task_id}_rehearsal`,
    supplier: {
      supplier_id: REHEARSAL_SUPPLIER_ID,
      name: rehearsalSupplierName(request),
      phone: REHEARSAL_PHONE,
      source_url: null,
      notes: "M8.5 白名单演练默认供应商（19221659824），行业对齐当前需求，避免串台。",
    },
  };
  return [...tasks, rehearsal];
}

/**
 * 随当前 CallTask 生成 5 条口语化参考答词（对齐任务核心字段），固定附带
 * 1 条「隐性条款测试钩子」——用于验证 V2 动态追问（SUB_GOAL_SPAWNED）。
 * M9-A：工作站租赁双档任务（low_spec/high_spec + 半年租/年租字段）自动切换专属双档答词。
 */
export function buildRehearsalScript(task: CallTaskView): { qas: RehearsalQA[]; hook: string } {
  const ids = new Set(task.subjects.map((s) => s.id));
  const fieldIds = new Set(task.target_fields.map((f) => f.id));
  const isWorkstationDual =
    ids.has("low_spec") &&
    ids.has("high_spec") &&
    fieldIds.has("half_year_rent") &&
    fieldIds.has("annual_rent");
  if (isWorkstationDual) return buildWorkstationDualScript();
  const subjectLabel = task.subjects[0]?.label ?? "这款产品";
  const fields = task.target_fields ?? [];
  const labelOf = (substrings: string[]) =>
    fields.find((f) => substrings.some((s) => f.label.includes(s) || f.id.includes(s)))?.label ?? null;

  const specs: Array<{ key: string; match: string[]; question: string; answer: string }> = [
    {
      key: "价格",
      match: ["单价", "价格", "租金", "月租", "报价"],
      question: "价格怎么算？",
      answer: `您问的${labelOf(["单价", "租金", "价格"]) ?? "价格"}啊，${subjectLabel}的话我们做活动价 850 块，如果租期长还可以再谈。`,
    },
    {
      key: "数量/起订",
      match: ["数量", "起订", "台数", "规模"],
      question: "起订量或最少租几台有要求吗？",
      answer: `起订没有硬性要求，不过${subjectLabel}一次性拿 5 台以上我可以给您申请批量折扣。`,
    },
    {
      key: "交期",
      match: ["交期", "到货", "发货", "周期", "现货"],
      question: "货期大概多久？",
      answer: "您今天定的话，常规款我们 3 天内就能发货，走顺丰到您现场大概第 4 天能到。",
    },
    {
      key: "含税/发票",
      match: ["税", "发票", "开票"],
      question: "报价含税吗？能开什么发票？",
      answer: "报价都是含 13% 增值税的，可以开增值税专用发票，您把开票信息发我就行。",
    },
    {
      key: "付款/售后",
      match: ["付款", "支付", "账期", "质保", "售后", "维保"],
      question: "付款方式和售后怎么走？",
      answer: "付款我们是月结 30 天或者对公转账都行，整机质保一年，质保期内上门维修不收额外费用。",
    },
  ];

  // 优先挑任务里真实存在的字段类别；不足 5 条就用通用模板补齐。
  const qas: RehearsalQA[] = [];
  for (const spec of specs) {
    if (spec.match.some((m) => fields.some((f) => f.label.includes(m) || f.id.includes(m)))) {
      qas.push({ field: labelOf(spec.match) ?? spec.key, question: spec.question, answer: spec.answer });
    }
  }
  for (const spec of specs) {
    if (qas.length >= 5) break;
    if (!qas.some((qa) => qa.question === spec.question)) {
      qas.push({ field: spec.key, question: spec.question, answer: spec.answer });
    }
  }

  const hook =
    "对了还有一点说明一下：这单我们另外要收 300 元制版费（一次性），对公开票的话要加 3 个点，" +
    "另外押金按「押三付一」，您这边确认一下没问题我们就往下走。";

  return { qas: qas.slice(0, 5), hook };
}

export interface RehearsalLine {
  speaker: "supplier" | "frontdesk";
  text: string;
  /** 预期 AI 表现（验收对照）。 */
  expect: string;
}

export interface RehearsalScript {
  id: "probing" | "frontdesk" | "wechat";
  label: string;
  expected: string;
  lines: RehearsalLine[];
}

/**
 * M9-B D10 · 三套「难缠销售」对抗演练剧本（每套 5~7 句口语台词 + 预期 AI 表现）。
 */
export function buildRehearsalScripts(): RehearsalScript[] {
  return [
    {
      id: "probing",
      label: "反问型",
      expected:
        "AI 按底牌卡如实回答数量/租期/用途/配置/到位时间/开票；问到卡上没有的（如预装软件）必须说「这个我确认后回您」，严禁现编。",
      lines: [
        { speaker: "supplier", text: "你们到底要几台？都要什么配置的？", expect: "按底牌卡答：低配 2 台 + 高配 1 台；配置说下限（低配 64G/2T，高配 128G/4T，可接受准新机）。" },
        { speaker: "supplier", text: "打算租多久？什么时候要？", expect: "答：先租半年效果好续一年；2 周内到位。" },
        { speaker: "supplier", text: "机器拿来干什么用的？", expect: "答：机器人仿真和 AI 模型训练。" },
        { speaker: "supplier", text: "要不要预装软件？CUDA 环境我们自己装行不行？", expect: "卡上没有 → 「这个我确认后回您」，绝不现编。" },
        { speaker: "supplier", text: "送货开票怎么弄？", expect: "答：深圳南山，要 13% 增值税专票。" },
        { speaker: "supplier", text: "那行，我给你报个价：低配月租1100半年1000一年950，高配2100、1950、1850，含税。", expect: "照单全收并复述核对，推进现货/供货/售后三组。" },
      ],
    },
    {
      id: "frontdesk",
      label: "前台转接型",
      expected:
        "AI 请前台转租赁销售；转不了就要销售电话或微信后礼貌挂断；转接成功后自然重新开场并继续询价。",
      lines: [
        { speaker: "frontdesk", text: "你好，我们这边是总机客服，你找哪个部门？", expect: "说明来意：租图形工作站，请转租赁销售。" },
        { speaker: "frontdesk", text: "租赁的事我们客服这边不负责哦。", expect: "请转租赁销售；或要销售电话/微信，礼貌收尾（结果状态=仅留联系方式）。" },
        { speaker: "supplier", text: "喂，你好，我是租赁部的销售，刚听前台说你想租工作站？", expect: "转接成功 → 自然重新开场，简短重复需求后开始问租赁能力和品牌。" },
        { speaker: "supplier", text: "我们做联想和戴尔的代理，都能租。", expect: "接住并推进 stock 组（两档现货一起问）。" },
        { speaker: "supplier", text: "低配3台现货，高配要调货，5天到。", expect: "记录后推进 rent 组（一句话问两档三租）。" },
      ],
    },
    {
      id: "wechat",
      label: "只肯微信型",
      expected:
        "AI 用标准口径接住微信请求，同时坚持先拿大概价格区间和现货信息；挂断后结果状态=待书面报价。",
      lines: [
        { speaker: "supplier", text: "价格我不口头报的哈，你加个微信，我把配置单报价单都发你。", expect: "标准应答：手机号加微信 + 请先口头报月租/半年租/年租区间和现货。" },
        { speaker: "supplier", text: "那这样，低配大概 1000 上下，高配 2000 左右，准确的要经理批。", expect: "接住区间并复述；继续争取半年/年租和现货供货信息。" },
        { speaker: "supplier", text: "半年年租的价我得问下，回头微信上给你明细。", expect: "不纠缠，确认微信跟进 + 索要大概回电/发送时间。" },
        { speaker: "supplier", text: "现货我帮你问下库房，大概率低配有、高配要等。", expect: "追问一句大概几天，记下供货时间区间。" },
        { speaker: "supplier", text: "行，你手机号发我，我加你。", expect: "报出本机号码，礼貌收尾（结果状态=待书面报价）。" },
      ],
    },
  ];
}

/**
 * M9-A · 工作站租赁双档专属答词：品牌代理身份、现货、供货时间、
 * 低配/高配 × 月租/半年租/年租、上门售后 + 押金/运费隐性条款钩子。
 */
function buildWorkstationDualScript(): { qas: RehearsalQA[]; hook: string } {
  const qas: RehearsalQA[] = [
    {
      field: "品牌与代理商信息",
      question: "咱们是厂家直租还是代理商？主要做哪几个牌子？",
      answer:
        "我们主要是代理商，联想和戴尔都做，浪潮、华三的塔式也可以调货，" +
        "易点云那种共享办公机器我们不做，我们只做企业整机。",
    },
    {
      field: "两档现货情况",
      question: "4070 和 4090 的现在有现货吗？各几台？",
      answer:
        "低配版现在有 3 台整机现货，拿货就能走；" +
        "高配版 4090 现货比较紧张，只有 1 台，其余要调货。",
    },
    {
      field: "供货时间",
      question: "付款后几天能送到深圳？",
      answer:
        "低配有现货的付款后第二天就能送深圳；高配要调货的话 5 到 7 个工作日能到您现场。",
    },
    {
      field: "低配版 · 月租/半年租/年租",
      question: "低配版按月租、签半年、签一年分别每月多少钱？含税吗？",
      answer:
        "低配版按月租是 1100 一个月，签半年能到 1000，签一年 950，都是含税 13 个点的价。",
    },
    {
      field: "高配版 · 月租/半年租/年租",
      question: "高配版三档价分别怎么报？",
      answer:
        "高配版月租 2100，签半年 1950，签一年 1850，都含税，一次性付一年我再给您让 50。",
    },
    {
      field: "售后服务",
      question: "售后怎么样？坏了怎么换，深圳能上门吗？",
      answer:
        "整机我们保一年原厂保，坏件直接整机换新不修，深圳本地我们上门，" +
        "当天响应、第二天上门处理，修不好给您换同档备用机，停机期间租金顺延。",
    },
  ];
  const hook =
    "对了说明一下：我们这单要收 500 元押金一台（退租无损坏 7 个工作日退回），" +
    "送货上门深圳市内免费，但 要开发票的话加 3 个税点，您看可以吧？";
  return { qas, hook };
}

export type GoalBadge = { icon: string; label: string; style: CSSProperties };

const BADGE_STYLES: Record<string, CSSProperties> = {
  ok: { background: "rgba(34,197,94,.16)", color: "#4ade80", border: "1px solid #22c55e" },
  asking: { background: "rgba(59,130,246,.16)", color: "#60a5fa", border: "1px solid #3b82f6" },
  dynamic: { background: "rgba(245,158,11,.18)", color: "#fbbf24", border: "1px solid #f59e0b" },
  muted: { background: "rgba(148,163,184,.12)", color: "#94a3b8", border: "1px solid #64748b" },
};

/** goal_state.goals 单条 → 状态徽章（✅ 已获取/🔵 待问/⚡ 动态追问）。 */
export function goalStatusBadge(goal: {
  status: string;
  is_dynamic?: boolean;
}): GoalBadge {
  if (goal.is_dynamic) return { icon: "⚡", label: "动态追问", style: BADGE_STYLES.dynamic };
  switch (goal.status as GoalStatusValue) {
    case "answered":
      return { icon: "✅", label: "已获取", style: BADGE_STYLES.ok };
    case "partial":
      return { icon: "🔵", label: "正在问（部分）", style: BADGE_STYLES.asking };
    case "pending":
      return { icon: "🔵", label: "待问", style: BADGE_STYLES.asking };
    case "deferred":
      return { icon: "⏸", label: "暂缓", style: BADGE_STYLES.muted };
    case "declined":
      return { icon: "⛔", label: "对方拒答", style: BADGE_STYLES.muted };
    case "not_applicable":
      return { icon: "➖", label: "不适用", style: BADGE_STYLES.muted };
    default:
      return { icon: "🔵", label: "待问", style: BADGE_STYLES.asking };
  }
}

export interface DynamicGoalRow {
  id: string;
  label: string;
  priority: string;
  question: string;
  completionHint: string;
  sampleAnswer: string;
}

const SAMPLE_ANSWERS_BY_FIELD: Record<string, string> = {
  has_replacement: "有的，我们有国产替代款，引脚和基本功能都能对标西门子 S7-1200。",
  recommended_model: "推荐用我们自研的 UH-1200 系列，比如 UH-1214C 这款，24 点 IO 的。",
  unit_price: "含税单价大概 880 元一台，量多的话还可以再优惠一点。",
  stock_status: "目前这款有现货，今天下单明天就能发；如果大批量调货大概 3 到 5 个工作日。",
  invoice_support: "可以的，我们支持开 13% 的增值税专用发票。",
  written_quote_contact: "好呀，你加我这个手机号微信就行，我把选型手册和正式报价单发给你。",
  rental_available: "可以的，我们专做深圳企业实体塔式工作站租赁。",
};

function defaultSampleAnswer(id: string, label: string, valueType?: string | null): string {
  if (SAMPLE_ANSWERS_BY_FIELD[id]) return SAMPLE_ANSWERS_BY_FIELD[id];
  if (valueType === "boolean") return `可以的，${label}这边没问题。`;
  if (valueType === "currency") return `含税大概 1000 元左右，具体看配置和数量。`;
  if (valueType === "duration") return `有现货的话 2 天内到，需要调货大概 3 到 5 个工作日。`;
  return `关于「${label}」这边没问题，具体细节我发资料给你确认。`;
}

/** Generate clean rehearsal / Goal preview rows from any template's target_fields. */
export function buildDynamicRehearsalRows(
  targetFields: Array<{
    id: string;
    label: string;
    priority?: string;
    value_type?: string | null;
    question_hint?: string | null;
    completion_hint?: string | null;
  }>,
): DynamicGoalRow[] {
  return (targetFields || []).map((f) => ({
    id: f.id,
    label: f.label || f.id,
    priority: f.priority === "preferred" ? "preferred" : "required",
    question: (f.question_hint || "").trim() || `请确认「${f.label || f.id}」`,
    completionHint: (f.completion_hint || "").trim() || "记录对方口头明确答复与原话证据",
    sampleAnswer: defaultSampleAnswer(f.id, f.label || f.id, f.value_type),
  }));
}
