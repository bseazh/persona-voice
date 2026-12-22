/**
 * Approved whitelist directory labels & dynamic buyer-facts presentation helpers.
 * Zero workstation-specific hardcoding for non-rental templates.
 */

export type LineType = "self" | "mobile" | "landline" | "400";

export interface WhitelistEntry {
  number: string;
  name: string;
  contact: string;
  lineType: LineType;
  note?: string;
}

export const APPROVED_WHITELIST_DIRECTORY: Record<string, WhitelistEntry> = {
  "19221659824": {
    number: "19221659824",
    name: "预演测试（本机）",
    contact: "你自己",
    lineType: "self",
    note: "建议外呼厂家前先拨一通验证话术与录音",
  },
  "13802559061": {
    number: "13802559061",
    name: "显控科技（深圳宝安）",
    contact: "张经理",
    lineType: "mobile",
    note: "手机直拨，推荐优先呼出",
  },
  "075526504053": {
    number: "075526504053",
    name: "亿维自动化（深圳南山）",
    contact: "业务咨询",
    lineType: "landline",
    note: "座机总机，如遇语音导航需人工转接",
  },
  "075586226822": {
    number: "075586226822",
    name: "合信技术（深圳南山）",
    contact: "总部转销售",
    lineType: "landline",
    note: "座机总机，如遇语音导航需人工转接",
  },
  "075526433338": {
    number: "075526433338",
    name: "雷赛智能（深圳南山）",
    contact: "总部转销售",
    lineType: "landline",
    note: "座机总机，如遇语音导航需人工转接",
  },
  "4007009997": {
    number: "4007009997",
    name: "英威腾（深圳光明）",
    contact: "工业自动化咨询",
    lineType: "400",
    note: "400 热线，如遇语音导航需人工转接",
  },
};

export function describeWhitelistNumber(number: string): WhitelistEntry {
  const clean = (number || "").replace(/\s+/g, "");
  if (APPROVED_WHITELIST_DIRECTORY[clean]) return APPROVED_WHITELIST_DIRECTORY[clean];
  if (/^400/.test(clean)) {
    return { number: clean, name: `400 热线`, contact: "", lineType: "400" };
  }
  if (/^0/.test(clean)) {
    return { number: clean, name: `座机总机`, contact: "", lineType: "landline" };
  }
  return { number: clean, name: `手机号码`, contact: "", lineType: "mobile" };
}

export function lineTypeBadge(lineType: LineType): string {
  switch (lineType) {
    case "self":
      return "预演自测";
    case "mobile":
      return "手机直拨";
    case "landline":
      return "总机（可能含导航）";
    case "400":
      return "400 热线（可能含导航）";
  }
}

const BUYER_FACT_LABELS: Record<string, string> = {
  company: "买方公司",
  caller_surname: "联系人姓氏",
  call_reason: "一句话来电原因",
  quantity: "数量",
  rental_plan: "租期计划",
  need_by: "到位时间",
  usage: "用途与场景",
  spec_floor: "规格参考",
  delivery_invoice: "交付与开票",
  wechat_mode: "加微信方式",
  wechat_remark: "加微信备注",
  followup_eta: "发资料时效",
  notes: "补充说明",
};

/**
 * Only show buyer facts that actually exist on the selected template
 * (plus notes if provided), avoiding rental-only labels on PLC templates.
 */
export function buyerFactEntriesForTemplate(
  facts: Record<string, unknown> | null | undefined,
): Array<{ key: string; label: string; value: string }> {
  if (!facts || typeof facts !== "object") return [];
  const entries: Array<{ key: string; label: string; value: string }> = [];
  for (const [key, raw] of Object.entries(facts)) {
    const value = typeof raw === "string" ? raw : raw == null ? "" : String(raw);
    if (!value.trim() && key !== "notes") continue;
    entries.push({
      key,
      label: BUYER_FACT_LABELS[key] || key,
      value,
    });
  }
  if (!entries.some((e) => e.key === "notes")) {
    entries.push({ key: "notes", label: "补充说明", value: "" });
  }
  return entries;
}
