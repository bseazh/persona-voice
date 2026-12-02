/**
 * M9-C · 预设询价场景（工作台与真机测试专页共用，避免两处文案漂移）。
 */

/** 一期 A 主链条：工作站租赁低配/高配双档询价（8 项核心信息一键填入）。 */
export const WORKSTATION_DUAL_SCENARIO =
  "帮我在深圳找企业塔式工作站租赁供应商（联想、浪潮、华为、华三、戴尔、惠普、易点云这类品牌/代理商都可以），" +
  "要低配版和高配版两档一起询价：每档分别问手里有没有整机现货、供货时间（付款后几天到深圳）、" +
  "月租、半年租、年租三个价（含税），以及售后服务怎么样（坏件怎么换、多久响应、能否上门）。" +
  "不核对详细硬件参数，先跑通询价主链条。";

export interface ScenarioPreset {
  id: string;
  label: string;
  text: string;
}

export const SCENARIO_PRESETS: ScenarioPreset[] = [
  {
    id: "workstation_dual",
    label: "工作站租赁 · 低配/高配双档询价（联想/浪潮/华为/华三/戴尔/惠普/易点云）",
    text: WORKSTATION_DUAL_SCENARIO,
  },
];
