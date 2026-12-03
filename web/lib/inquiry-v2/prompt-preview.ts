/**
 * M10 · 话术与问题配置台纯逻辑（前端预览渲染 / 默认配置 / 体积护栏）。
 *
 * 预览结构与后端 prompt_builder._render_from_prompt_config 对齐（100% 透明）；
 * 纯函数，web/tests/m10-prompt-config.test.mjs 离线覆盖。
 * M9-G：① 去 AI 味默认规则 + few-shot 示例（与 profile 同步）② quick_screen
 * 「30 秒初筛 + 导流微信」模式预览 ③ localStorage 话术带基线指纹，任务默认话术
 * 更新后自动失效，不再被浏览器里的旧话术悄悄覆盖。
 */
import type { BuyerFactsView, CallTaskView, PromptConfigView } from "./types";

export const PROMPT_CFG_STORAGE_KEY = "m10-phone-prompt-config";

export const DEFAULT_OPENING_TEMPLATE =
  "喂你好，请问你们这边工作站出租吗？";

/** M9-G quick_screen：与后端 prompt_builder.QUICK_SCREEN_BLOCK 逐字一致。 */
export const QUICK_SCREEN_BLOCK_LINES = [
  "【本通模式：30 秒初筛 + 导流微信】",
  "目标 30 秒内结束，只确认三件事：①租不租 ②大概月租区间（两档各一句，有区间就行）③加微信发配置单。" +
    "现货、交期、售后、半年租、年租这些一概不追问；三件拿到、对方不耐烦或表示要挂，就道谢一句并立刻调用 end_call 挂断，不恋战。",
];

/** 由 CallTask 的 target_fields 生成默认问题清单（全部勾选）。 */
export function defaultPromptConfigForTask(task: CallTaskView): PromptConfigView {
  return {
    decision_mode: "llm_driven",
    opening_template: DEFAULT_OPENING_TEMPLATE,
    style_rules: [
      "长句变短句，问什么答什么：每句尽量 10 到 20 字，一轮最多一两句（通常不超过 35 字），说完立刻停下听对方讲；对方问什么就先直接答什么，不铺垫、不一次甩一堆问题。",
      "绝不死板背稿，被打断就灵活接话：对方一插话或反问（如『哪里？』『什么事？』『喂？』），立刻停下原话头，顺着对方刚说的话先自然接一句（比如『哎对，我觅拓这边的』『哦是这样』），严禁从头重念开场白。",
      "说话自然大白话，绝不硬凑语气词：严禁每句前后硬塞『哎对』『哈』『呀』，尤其严禁在问号后面拼语气词（如『？哈』）；去掉『请问/贵司/服务』等书面词，直接说大白话（如『那深圳这边现在有现货吗？』）。仅在真正需要思考或转折时，可偶尔使用声学标签 (emm) 或句中微停顿 <#0.25#>（不能放句首句尾、不要每句都加），把自然过渡交给语音合成层。",
      "不用书面腔和客服腔：不说『首先/其次/此外/另外/总之/基于/针对/以便/进行/烦请/是否可以/贵司』，不说『请问您是否方便』这种公文问法；不排比，不说『不是…而是…』，不堆客套话。",
      "禁止 Markdown/序号/字段名/括号说明；复述只说对方真实报过的数字，不编造。",
      "交期一律说『付款后X天到』，全程不说『下单』『锁单』。",
      "任务里的参考机型/默认交期/预估价只是内部参考，严禁『标准XX是XX对吧』式诱导反问，一律开放式请教真实值，对方亲口报数后才可复述核对。",
      "对方报出价格、交期、现货或售后时顺口接一句『行』『明白』『嗯嗯』再往下；对方说『没听清』『喂』时别说『好，我记一下』，直接换句更短的话把重点重说一遍。",
      "显卡型号直接写数字『4070』『4090』（不要写成『四千零七十』），口头不带书面『级』字：说『4070 的』『4090 的』，不说『RTX 4070 级』；金额按口语说（1200 说『一千二』）。",
      "示例（只学语气和节奏，内容不照抄）· 问价：✅『哎对，那 4070 和 4090 的，月租大概多少钱呀？』 ❌『针对两档配置，烦请告知相应月租报价及其含税情况。』",
      "示例 · 被打断/问哪位：✅『哦对对，我深圳觅拓这边的，想问下工作站能租吗？』 ❌『您好，请问你们这边工作站出租吗？我们想租几台带 4070 和 4090 的。』",
      "示例 · 思考过渡：✅『嗯，我想想啊，我们大概先租半年，两周内要到位。』 ❌『根据我方采购计划，预计租期为半年，需在两周内交付。』",
      "示例 · 导流微信：✅『行，那您加我微信发我就行，就这个手机号。』 ❌『烦请您通过微信将配置单发送至本人，以便进行后续确认。』",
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

/**
 * M9-G quick_screen 核心字段（与后端 quick_screen_core_fields 同规则）：
 * ① supplier 级布尔能力项 ② 第一个必填价格项 ③ 书面报价/联系方式渠道。
 */
export function quickScreenCoreFieldIds(task: CallTaskView): string[] {
  const fields = [...(task.target_fields ?? [])].sort(
    (a, b) => (a.order ?? 100) - (b.order ?? 100) || a.id.localeCompare(b.id),
  );
  const core = new Set<string>();
  const capability = fields.find(
    (f) => f.scope === "supplier" && (f.depends_on?.length ?? 0) === 0 && f.value_type === "boolean",
  );
  if (capability) core.add(capability.id);
  const price = fields.find((f) => f.value_type === "currency" && (f.priority ?? "required") === "required");
  if (price) core.add(price.id);
  for (const f of fields) {
    const id = f.id.toLowerCase();
    if (
      id.startsWith("written_quote") ||
      id.includes("contact") ||
      id.includes("wechat") ||
      ["微信", "报价单", "联系方式"].some((h) => f.label.includes(h))
    ) {
      core.add(f.id);
    }
  }
  return [...core];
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
  const quickScreen = task.call_mode === "quick_screen";
  if (quickScreen) {
    lines.push(...QUICK_SCREEN_BLOCK_LINES);
    lines.push("");
  }
  lines.push("【说话风格】");
  for (const r of cfg.style_rules) lines.push(`- ${r}`);
  lines.push("");
  lines.push("【意外与边界应对】");
  for (const r of cfg.contingency_rules) lines.push(`- ${r}`);
  lines.push("");
  lines.push("【要问的问题清单（按真人聊天节奏自然问完即可，顺序由你把握）】");
  const core = new Set(quickScreen ? quickScreenCoreFieldIds(task) : []);
  const deferredByMode: string[] = [];
  const askable: { label: string; hint: string }[] = [];
  for (const q of cfg.question_items) {
    if (!q.enabled) continue;
    if (quickScreen && !core.has(q.id)) {
      deferredByMode.push(q.label);
    } else {
      askable.push({ label: q.label, hint: q.hint });
    }
  }
  if (quickScreen) {
    // 核心字段没有 question_items 条目时（如微信发报价单）从 target_fields 补上
    const covered = new Set(
      cfg.question_items.filter((q) => q.enabled && core.has(q.id)).map((q) => q.id),
    );
    for (const f of [...(task.target_fields ?? [])].sort((a, b) => a.order - b.order)) {
      if (core.has(f.id) && !covered.has(f.id)) askable.push({ label: f.label, hint: f.question_hint ?? "" });
    }
  }
  for (const q of askable) lines.push(`- ${q.label}${q.hint ? `（参考问法：${q.hint}）` : ""}`);
  for (const q of cfg.question_items) {
    if (q.enabled || deferredByMode.includes(q.label)) continue;
    lines.push(`- （用户已关闭，不要问：${q.label}）`);
  }
  for (const label of deferredByMode) lines.push(`- （初筛模式不问，留给微信跟进：${label}）`);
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

// ---- localStorage 话术：带基线指纹，任务默认话术更新后自动失效 -------------

/** djb2 — 够用的短指纹（非安全用途），只用于判断「任务默认话术是否变过」。 */
function fingerprint(text: string): string {
  let hash = 5381;
  for (let i = 0; i < text.length; i += 1) hash = ((hash << 5) + hash + text.charCodeAt(i)) >>> 0;
  return hash.toString(36);
}

/** 任务自带话术优先，其次前端默认生成 —— 与页面初始化逻辑一致。 */
export function taskPromptConfigBase(task: CallTaskView): PromptConfigView {
  return task.prompt_config ?? defaultPromptConfigForTask(task);
}

export function promptConfigFingerprint(task: CallTaskView): string {
  return fingerprint(JSON.stringify(taskPromptConfigBase(task)));
}

/** 存入 localStorage 的信封：{ v, base: 基线指纹, cfg }。 */
export function serializePromptConfig(task: CallTaskView, cfg: PromptConfigView): string {
  return JSON.stringify({ v: 1, base: promptConfigFingerprint(task), cfg });
}

export interface StoredPromptConfig {
  cfg: PromptConfigView;
  /** true = 用的是浏览器里保存的版本 */
  fromStorage: boolean;
  /** true = 存在旧版本但已失效（基线话术变过 / 旧格式），调用方可提示并清理 */
  stale: boolean;
}

/**
 * 读 localStorage 里的配置台话术。只有「保存时的任务默认话术」与当前任务默认话术
 * 一致才沿用；否则（profile 更新、任务切换、M10 旧格式裸对象）视为过期，回退到
 * 任务默认话术 —— 避免浏览器里的旧话术悄悄覆盖新上线的话术。
 */
export function loadStoredPromptConfig(task: CallTaskView, raw: string | null): StoredPromptConfig {
  const base = taskPromptConfigBase(task);
  if (!raw) return { cfg: base, fromStorage: false, stale: false };
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return { cfg: base, fromStorage: false, stale: true };
  }
  if (
    parsed &&
    typeof parsed === "object" &&
    (parsed as { v?: unknown }).v === 1 &&
    typeof (parsed as { base?: unknown }).base === "string" &&
    (parsed as { cfg?: unknown }).cfg &&
    typeof (parsed as { cfg?: unknown }).cfg === "object"
  ) {
    const envelope = parsed as { v: 1; base: string; cfg: PromptConfigView };
    if (envelope.base === promptConfigFingerprint(task)) {
      return { cfg: envelope.cfg, fromStorage: true, stale: false };
    }
    return { cfg: base, fromStorage: false, stale: true };
  }
  return { cfg: base, fromStorage: false, stale: true };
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
