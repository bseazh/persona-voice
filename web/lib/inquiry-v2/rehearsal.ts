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

/**
 * M9-A · 工作站租赁双档专属答词：品牌代理身份、现货、供货时间、
 * 低配/高配 × 月租/半年租/年租、上门售后 + 押金/运费隐性条款钩子。
 */
function buildWorkstationDualScript(): { qas: RehearsalQA[]; hook: string } {
  const qas: RehearsalQA[] = [
    {
      field: "品牌与代理商信息",
      question: "咱们是厂家直租还是代理商？主要做哪几家品牌？",
      answer:
        "我们主要是代理商，联想和戴尔都做，浪潮、华三的塔式也可以调货，" +
        "易点云那种共享办公机器我们不做，我们只做企业整机。",
    },
    {
      field: "两档现货情况",
      question: "低配版（4070 级）和高配版（4090 级）手里有整机现货吗？各几台？",
      answer:
        "低配版现在有 3 台整机现货，拿货就能走；" +
        "高配版 4090 现货比较紧张，只有 1 台，其余要调货。",
    },
    {
      field: "供货时间",
      question: "供货时间大概多久？付款后几天能送到深圳现场？",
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
      question: "售后服务怎么样？坏件怎么换、多久响应，深圳能上门吗？",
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
