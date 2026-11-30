// 飞书多维表格「询价任务管理」的字段结构：页面展示、同步脚本、建表三处共用这一份数据。
// 任务表一个「公司 × 品类」一行；通话记录表一通电话里聊到的每个型号一行（没聊到型号也是一行）。
//
// O1（M4）已对齐真实多维表格：
// - FEISHU_BASE_URL 指向 wiki 知识库 base `XBONb47rFaqrYosUpmRc6GoSnsg`（不再是旧 base/RyDcb6yP…）。
// - tasks/calls 为真实表 ID（tbl…），feishuTableUrl() 即多维表格直达链接。
// - 文本列约定：各 Section 中 type 为 "text" 的字段即多维表格的文本列——写表脚本一律写
//   字符串（空值写 ""，不写 null）；datetime 列写毫秒时间戳；select 列写 options 内的原文。
export type FeishuField = { name: string; type: "text" | "phone" | "url" | "select" | "multi" | "datetime" | "number" | "checkbox" | "attachment" | "auto" | "created" | "updated"; options?: string[]; primary?: boolean };
export type FeishuSection = { title: string; note: string; fields: FeishuField[] };

export const FEISHU_BASE_URL = "https://zhihui-ai.feishu.cn/wiki/XBONb47rFaqrYosUpmRc6GoSnsg";
export const FEISHU_TABLES = {
  tasks: { id: "tblgJXe661oktyPF", name: "询价任务" },
  calls: { id: "tblrHHOr4kI7ISqh", name: "通话记录" },
};
export const feishuTableUrl = (which: "tasks" | "calls") =>
  FEISHU_BASE_URL + (FEISHU_TABLES[which].id ? "?table=" + FEISHU_TABLES[which].id : "");

export const CATEGORIES = ["并联机械臂", "真空与阀", "输送带与支架", "直线模组", "相机与照明", "红外与面阵", "整机光选", "研发计算设备", "负压风选", "创新产线MVP", "工具与配件", "未指定"];
export const TASK_STATUS = ["待拨", "拨打中", "已打完", "待补联系方式", "暂缓", "已归档"];
export const CALL_RESULTS = ["已沟通", "约回电", "未接", "错号", "明确拒绝", "未拨打"];
export const INTENT = ["有意向", "待跟进", "无意向", "拒绝", "未明"];
export const LEAD_TYPES = ["可借测", "可比价", "待技术确认", "无意向", "未判定"];
export const WECHAT = ["已约定", "对方提出未确认", "未提及"];
export const QUOTE_STAGE = ["初步单价范围", "需看图纸后详细报价", "已给完整报价", "未报价"];
export const MATERIALS = ["CAD 图纸", "需求样式", "样品", "规格书", "其他"];
export const STD_CUSTOM = ["标准款", "定制款", "部分定制", "未明确"];

const text = (name: string): FeishuField => ({ name, type: "text" });
const phone = (name: string): FeishuField => ({ name, type: "phone" });
const select = (name: string, options: string[]): FeishuField => ({ name, type: "select", options });
const multi = (name: string, options: string[]): FeishuField => ({ name, type: "multi", options });
const when = (name: string): FeishuField => ({ name, type: "datetime" });
const num = (name: string): FeishuField => ({ name, type: "number" });
const check = (name: string): FeishuField => ({ name, type: "checkbox" });
const file = (name: string): FeishuField => ({ name, type: "attachment" });
const auto = (name: string): FeishuField => ({ name, type: "auto" });
const url = (name: string): FeishuField => ({ name, type: "url" });
const created = (name: string): FeishuField => ({ name, type: "created" });
const updated = (name: string): FeishuField => ({ name, type: "updated" });

export const TASK_SECTIONS: FeishuSection[] = [
  { title: "是谁、问什么", note: "录入任务时填", fields: [
    { name: "公司名", type: "text", primary: true },
    auto("任务编号"),
    select("品类", CATEGORIES),
    text("联系人及岗位"),
    phone("接听电话"),
    text("对方微信号"),
    text("号码备注"),
    text("首问"),
    text("数量"),
    text("参考型号"),
    text("验证目标"),
    text("背景要点"),
    text("上次记录"),
    select("资料渠道", ["微信", "邮箱", "待对方确认", "未定"]),
  ] },
  { title: "怎么安排", note: "排期与负责人", fields: [
    select("任务来源", ["客户线索表", "Leader 指派", "自行补充", "其他"]),
    select("优先级", ["高", "中", "低"]),
    text("负责人"),
    when("计划拨打时间"),
    select("任务状态", TASK_STATUS),
    num("拨打次数"),
  ] },
  { title: "进展", note: "由通话回传汇总，取最近一通", fields: [
    when("最近通话时间"),
    select("通话结果", CALL_RESULTS),
    select("意向", INTENT),
    select("线索类型", LEAD_TYPES),
    select("加微信", WECHAT),
    text("对方微信号"),
    select("报价阶段", QUOTE_STAGE),
    check("已收书面报价"),
    multi("待发对方的材料", MATERIALS),
    text("下一步动作"),
    when("回访时间"),
    text("通话摘要"),
  ] },
  { title: "留存", note: "最近一通电话的两份文件", fields: [
    file("逐字稿"), file("回传报告"), url("工作台链接"), text("备注"),
  ] },
  { title: "系统", note: "自动记录", fields: [created("创建时间"), updated("更新时间")] },
];

export const CALL_SECTIONS: FeishuSection[] = [
  { title: "通话记录", note: "这通电话本身", fields: [
    { name: "公司", type: "text", primary: true },
    auto("通话编号"),
    text("任务编号"),
    phone("拨打号码"),
    text("联系人及岗位"),
    text("对方身份核验"),
    select("通话方式", ["电话", "语音演练", "文字演练"]),
    when("通话时间"),
    num("通话时长（秒）"),
    select("结果", CALL_RESULTS),
    select("意向", INTENT),
    text("约回电 / 转接说明"),
  ] },
  { title: "产品与报价", note: "一个型号一行；电话阶段只要初步单价范围", fields: [
    select("品类", CATEGORIES),
    text("品牌及完整型号"),
    select("标准款 / 定制款", STD_CUSTOM),
    text("数量及单位"),
    text("关键参数、单位及工况"),
    text("配置和缺项"),
    text("样测条件（时间、费用、押金、归还）"),
    select("报价阶段", QUOTE_STAGE),
    text("初步单价范围（币种、是否含税）"),
    text("税率"),
    text("运费及其他费用"),
    text("合计"),
    text("有效期"),
  ] },
  { title: "配套服务与交付", note: "借样、带料到厂、样机周期、售后", fields: [
    text("可否借样 / 寄样测试"),
    text("可否带料到贵司场地测试"),
    text("样机到货周期"),
    text("现货或定制"),
    text("交期起算"),
    text("预计发货及到货"),
    text("质保主体及期限"),
    text("售后规则（联调、响应、费用）"),
  ] },
  { title: "后续动作", note: "加微信、发图纸、回访", fields: [
    select("加微信约定", WECHAT),
    text("对方微信号"),
    multi("待发对方的材料", MATERIALS),
    text("口头答复或书面资料"),
    text("待收对方的资料及渠道"),
    text("供应商待答"),
    text("我方待补"),
    text("负责人"),
    when("具体回访时间"),
  ] },
  { title: "人工标记", note: "只能由人标记，不从对话推断", fields: [
    select("线索类型", LEAD_TYPES), check("已收书面报价"),
  ] },
  { title: "留存", note: "这通电话的两份文件", fields: [
    text("通话摘要"), file("逐字稿"), file("回传报告"), url("工作台链接"), text("限制声明"),
  ] },
  { title: "系统", note: "自动记录", fields: [created("创建时间"), updated("更新时间")] },
];

export const allFields = (sections: FeishuSection[]) => sections.flatMap((s) => s.fields);
export const FIELD_TYPE_LABEL: Record<FeishuField["type"], string> = {
  text: "文本", phone: "电话", url: "链接", select: "单选", multi: "多选", datetime: "日期时间", number: "数字",
  checkbox: "勾选", attachment: "附件", auto: "自动编号", created: "创建时间", updated: "更新时间",
};
