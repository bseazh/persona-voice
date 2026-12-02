/**
 * M10 · 话术与问题配置台纯逻辑（前端预览渲染 / 默认配置 / 体积护栏）。
 *
 * 预览结构与后端 prompt_builder._render_from_prompt_config 对齐（100% 透明）；
 * 纯函数，web/tests/m10-prompt-config.test.mjs 离线覆盖。
 */
import type { BuyerFactsView, CallTaskView, PromptConfigView } from "./types";

export const DEFAULT_OPENING_TEMPLATE =
  "你好，请问你们这边工作站出租吗？我们想租几台带 4070 和 4090 的，能做吗？";

/** 由 CallTask 的 target_fields 生成默认问题清单（全部勾选）。 */
export function defaultPromptConfigForTask(task: CallTaskView): PromptConfigView {
  return {
    decision_mode: "llm_driven",
    opening_template: DEFAULT_OPENING_TEMPLATE,
    style_rules: [
      "真人口语，一次一两句、只推进一个问题；对方一次答多项就先接住再顺着聊，不重复问。",
      "开场白播报过程中若被对方打断（如问『哪里？』『什么事？』），严禁从头重念开场白，直接一句话简短答复来意并继续。",
      "禁止 Markdown/序号/字段名；复述只说对方真实报过的数字，不编造。",
      "交期一律说『付款后X天到』，全程不说『下单』『锁单』。",
      "任务里的参考机型/默认交期/预估价只是内部参考，严禁『标准XX是XX对吧』式诱导反问，一律开放式请教真实值。",
      "只有在对方报出价格、交期、现货或售后等有效信息时才说『好，我记一下』『明白』『行』；对方说『没听清』『喂』或反问时直接简短重述重点，不要说『好，我记一下』；全程严禁说『让我想一下』等卡壳口癖。",
      "口头提到显卡档位时不要带书面『级』字（不要说『RTX 4070 级』『4090 级』），直接口语说『4070 的』和『4090 的』。",
    ],
    contingency_rules: [
      "对方说『打错了/不是这家公司/私人号码/不做这个』：立刻只说『不好意思打扰您了，祝您工作顺利，再见』并立即调用 end_call 挂断，绝不继续问业务。",
      "前台/客服接听：请对方转租赁销售；转不了就要销售电话或微信，然后礼貌挂断。",
      "加微信按现状动态说，整通电话最多说 1 次：价格/现货还没拿到时顺便请对方口头报区间和现货；已经报过就只说『好的，您直接搜我打过来的这个手机号加微信，把配置单发我就行』。",
      "对方不耐烦或表示已经回答过：立刻跳过该话题不再追问。",
      "对方说『我问下仓库，回头打给你』：先争取大概价格区间，再确认回电时间。",
      "对方说『我们只卖不租』：问一句是否知道做租赁的合作方，然后礼貌收尾。",
      "底牌卡外技术细节（预装软件/CUDA/操作系统/电源/机架等）：一律只回答『这个我跟技术同事确认后再回您』，严禁编造。",
    ],
    question_items: task.target_fields.map((f) => ({
      id: f.id,
      label: f.label,
      enabled: true,
      hint: f.question_hint ?? "",
    })),
  };
}

function renderOpening(template: string, task: CallTaskView): string {
  return template
    .replaceAll("{supplier_name}", task.supplier.name)
    .replaceAll("{buyer_identity}", task.buyer_identity);
}

/**
 * 近似后端 _render_from_prompt_config 的完整 Prompt 预览（所见即所得）。
 * 以 LLM 实收为准；此处用于拨号前 100% 透明检查。
 */
export function renderPromptPreview(task: CallTaskView, cfg: PromptConfigView, facts?: BuyerFactsView | null): string {
  const lines: string[] = [];
  lines.push(`你是${task.buyer_identity}，正给「${task.supplier.name}」打电话询价。`);
  lines.push(`目标：${task.objective}`);
  lines.push("核实标的：");
  for (const subj of task.subjects) {
    const req = Object.entries(subj.requirements || {})
      .map(([k, v]) => `${k}: ${v}`)
      .join("，");
    lines.push(`- ${subj.label}${req ? `：${req}` : ""}`);
  }
  lines.push("");
  lines.push("【开场（第一句）】");
  lines.push(renderOpening(cfg.opening_template, task));
  lines.push("");
  lines.push("【说话风格】");
  for (const r of cfg.style_rules) lines.push(`- ${r}`);
  lines.push("");
  lines.push("【意外与边界应对】");
  for (const r of cfg.contingency_rules) lines.push(`- ${r}`);
  lines.push("");
  lines.push("【要问的问题清单（按真人聊天节奏自然问完即可，顺序由你把握）】");
  for (const q of cfg.question_items) {
    if (q.enabled) {
      lines.push(`- ${q.label}${q.hint ? `（参考问法：${q.hint}）` : ""}`);
    } else {
      lines.push(`- （用户已关闭，不要问：${q.label}）`);
    }
  }
  if (facts) {
    lines.push("");
    lines.push("【对方反问时可如实回答的信息（底牌卡）】");
    for (const [k, v] of Object.entries(facts)) {
      if (typeof v === "string" && v.trim()) lines.push(`- ${k}：${v}`);
    }
    lines.push("- 铁律：卡上没有的一律「这个我确认后回您」，严禁编造；严禁主动透露预算。");
  }
  return lines.join("\n");
}

/**
 * dial 提交前的 20KB 体积护栏（与 /api/inquiry-v2/phone/dial 服务端校验一致）。
 * 返回 null=通过；否则返回超限提示文案。
 */
export const PROMPT_CALL_TASK_LIMIT_BYTES = 20 * 1024;

export function checkCallTaskSize(callTask: unknown): string | null {
  const size = JSON.stringify(callTask).length;
  if (size > PROMPT_CALL_TASK_LIMIT_BYTES) {
    return `call_task 体积 ${size} 字节超过 20KB 上限，请精简话术/规则内容`;
  }
  return null;
}
