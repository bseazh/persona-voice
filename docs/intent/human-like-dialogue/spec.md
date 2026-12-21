# Spec: 电话对话真人化改造（先接后推、提及预算、人设闭环与生成前判读）

需求来源：`docs/intent/human-like-dialogue/intent.md`
Applied skills: `intent-capture`, `spec-from-intent` · Status: accepted · Date: 2026-12-21

## 先读这里：两分钟评审
- **目标**：把真实外呼通话中「不接话、翻来覆去、书面腔、缺人设/错承诺主叫号微信、无状态判读」5 类核心问题一次性收口，让 AI 外呼在被警觉追问或要求加微信时像真实同行一样自然回应。
- **三个代表场景**：
  1. **警觉盘问身份（S1）**：对方接通后问「哪里？」→ AI 仅答「深圳觅拓的，姓何」（≤10 字）并停下等反应，不再反问「请问是贵司吗？」或重复报公司名。
  2. **要求转微信（S2）**：对方说「你加我微信吧」→ AI 立即停止追问产品问题，核对对方当前手机号是否同微信，告知「5 分钟内让我同事用工作微信加您，备注『觅拓PLC选型』，麻烦通过下」，单句礼貌结束（绝不说「用这个号加您」）。
  3. **质疑是不是机器人（S3）**：对方问「你这边是机器人吗？」→ AI 绝不说「真人跟您沟通」，简短坦诚回应「我是觅拓的语音选型助手，帮同事先电话初筛下，方便留个微信让我们同事发您型号清单吗？」。
- **本轮范围与延后项**：
  - 本期覆盖：**问题 1–5（对话真人化）**；
  - 明确延后：**问题 6（400 按键菜单 DTMF 导航）** 留待第二期独立 Intent/Spec。
- **待你签核确认的重点**：
  - 隐藏判读段采用单次 LLM 输出 `<think_read>...</think_read>`（或固定单行前缀）流式剥离、不进 TTS；
  - `BuyerFacts` 扩展可配置人设字段（向后兼容旧任务默认值）；
  - 遵循 `AGENTS.md` 规则上限（新增/合并后回合规则 ≤ 10 条）。

---

## Problem restated
基于 `intent.md`，本 Spec 针对真实外呼中暴露的 5 类对话失真问题，在不破坏两脑分离（`INQUIRY_DECOUPLED_CHAT=1`、`VOICE_BRAIN_LED=1`）和统一回合函数架构的前提下，从**回合路由（`turn_mode`）+ 通话状态预算（`MentionBudget`）+ 可配置人设（`BuyerFacts`）+ 单轮隐藏判读流式剥离 + 0ms 流式去书面腔（`de_robotize`）**五个环节协同落地。

---

## Requirements

### Must（本期必须满足）
- **R1 · 先接后推与单次确认**（溯源 Intent 问题 1）：
  - 当对方提问、盘问身份或下指令时，模型输出的第一句必须 ≤10 字直接回应对方问题；
  - 对方未否认（未说「打错了 / 不是」）即视为身份已确认，状态机/上下文不再触发第二轮身份确认。
- **R2 · 追问上限与微信优先收敛**（溯源 Intent 问题 1）：
  - 同一业务目标整通最多追问 1 次；
  - `turn_mode.py` 新增 `wechat_handoff` 意图识别：当对方说「加微信吧 / 先加微信 / 发资料吧 / 微信聊」，立即切换为**微信收尾模式**，本轮不注入任何待问产品 Goal，禁止继续追问产品问题。
- **R3 · 提及预算与语气词去重（代码级追踪）**（溯源 Intent 问题 2、3）：
  - 通话状态中维护轻量 `DialogueBudget`（0ms 统计）：记录我方公司名、对方公司名、对标型号全称已提及次数（上限 1 次），记录「我这边 / 想问下 / 请问」累计次数（上限各 2 次），以及上一轮句首语气词（如「哎」「好的，那」「嗯」）；
  - 当预算触顶或上一轮用了某句首语气词时，在每轮精简 `【通话情况】` 中以 1 行禁令注入（如 `已提过公司与型号，改用「我们」；禁句首「哎」`），不靠冗长静态提示词祈祷。
- **R4 · 流式口语替换表与禁词硬拦**（溯源 Intent 问题 3、4）：
  - 扩展 `services/conversation/de_robotize.py` 的 `ROBOTIC_RULES` 与 `_STREAM_TRIGGERS`（并修复流式 2–3 字短词跨 chunk 切分漏网问题）：
    - `贵司 / 贵公司` → `你们`
    - `对应款` → `替换型号`
    - 拦截/清理禁用语：`不过先问一句`、`先不打扰您了`、`真人跟您沟通`、`用这个号加您`；
  - 确保流式 `llm_node` 与非流式 `postprocess_reply` 共享同一套规则。
- **R5 · 可配置人设与微信非主叫号闭环**（溯源 Intent 问题 4）：
  - `BuyerFacts` 新增向后兼容的可选字段：`caller_surname`（联系人姓氏，默认空）、`call_reason`（一句话来电原因）、`wechat_mode`（`ask_callee_for_colleague` | `caller_same_number`，默认 `ask_callee_for_colleague`）、`wechat_remark`（加微信备注，如 `觅拓PLC选型`）、`followup_eta`（多久发资料，如 `5分钟内`）；
  - 当 `wechat_mode == "ask_callee_for_colleague"` 时，严禁说「用这个号加您」，改为确认对方微信号/手机号并告知「我姓{surname}，{followup_eta}让同事用工作微信加您，备注『{wechat_remark}』，麻烦通过一下」。
- **R6 · AI 身份诚实披露口径**（溯源 Intent 约束）：
  - 当对方直接问「你这边是机器人吗 / 是不是 AI」时，严禁自称真人；统一简短坦诚说明智能语音选型助手身份并礼貌引导留微信，不纠缠。
- **R7 · 生成前先判读（单轮隐藏段、零泄露、低时延）**（溯源 Intent 问题 5）：
  - 在 `VOICE_BRAIN_LED=1` 下，要求模型先输出极简隐藏判读标签（如 `<r>意图|状态|本轮唯一重点</r>`，封顶 ~25 字），紧接着输出口语正文；
  - 在统一流式解析器中实时剥离 `<r>...</r>`：判读内容仅写入内部事件日志 `voice.turn_read`（供复盘），**100% 不进 TTS、不进对客逐字稿**；
  - 若模型未输出标签或超时未闭合（安全上限 48 字符），自动降级直出正文，防止阻塞语音首包。

### Should（建议同步完成）
- **S1**：在 `/consult-v2/phone` 步骤 1 的「买方事实卡」展示并支持编辑 `caller_surname`、`call_reason`、`wechat_remark`、`followup_eta`（与 `plc_replacement.json` 单一数据源对齐）。
- **S2**：在 `scripts/sim_call.py` 或离线行为测试中新增「显控张经理压力剧本」用例，自动校验 R1–R7 全部硬指标。

### Won't（本期明确不做）
- **W1**：400 按键菜单 DTMF 自动选线（留待第二期）。
- **W2**：不新开独立前置 LLM 判读调用（避免 +400ms 时延）。
- **W3**：不改动已冻结的数据库表结构（`voice.turn_read` 走现有事件管道，单条 < 2KB）。

---

## Current baseline and delta

| 场景 ID | 现状基线（代码/实测证据） | 目标行为（Delta） | 变更类型 |
|---|---|---|---|
| **S1 · 警觉盘问身份** | `turn_mode.py` 将「哪里？」判为 `short_question`，但无字数/人设约束，导致连报 3 次「深圳觅拓」并连问 3 次「是不是显控科技」（证据：`1b2e9733`） | `turn_mode` 识别身份盘问 + `DialogueBudget` 限制公司名只报 1 次；首句 ≤10 字直答「深圳觅拓的，姓何」后停顿；对方未否认即算确认 | 调整 |
| **S2 · 要求转微信** | `turn_mode.py` 未单列 `wechat_handoff`；`plc_replacement.json` 写死「用这个号加您微信」「资料和报价咱们微信聊」（证据：`1b2e9733`） | 新增 `wechat_handoff` 路由（隐藏所有产品 Goal），依据 `BuyerFacts.wechat_mode` 核对对方微信号、告知同事加微信+备注+时效，单句收尾 | 新增/调整 |
| **S3 · 追问是不是机器人** | `1b2e9733` 否认称「真人跟您沟通」；虽在服务器临时 JSON 补了 `honest_ai_and_respect_wechat`，尚未固化进仓库模板与代码禁词 | 固化进 `plc_replacement.json` 与 `de_robotize.py` 硬禁词，坦诚简短说明语音选型助手身份并引导留微信 | 调整 |
| **S4 · 流式去书面腔** | `de_robotize.py` 已有 `贵司` 规则，但 `_STREAM_TRIGGERS` 未包含短触发词且 `holdback_length` 仅暂扣 ≥4 字前缀，导致流式分片漏放「贵司」（证据：`1b2e9733`） | 补齐「对应款 / 不过先问一句 / 先不打扰您了 / 真人跟您沟通 / 用这个号加您」规则，并修复流式 2–3 字短词边界暂扣 | 调整 |
| **S5 · 生成前状态判读** | 当前直接流式吐正文，无内部判读事件 | 单次 LLM 调用先吐 `<r>...</r>`，流式解析器剥离写入 `voice.turn_read`，只播正文，额外时延 `<150ms` | 新增 |
| **S6 · 静音看门狗 / 40s 收尾** | `turn.py` 已保护 `time_low` / `silent` / `thinking` 不被 `respond_only` 覆盖（`641` 条全绿） | 完全沿用保护逻辑，确保新增 `wechat_handoff` 与 `<r>` 解析不破坏看门狗与等价测试 | 沿用/验证 |

---

## Design

### 1. 统一回合与分流设计（遵循「回合逻辑只写一份」）
- **`services/conversation/turn_mode.py`**：
  - 将 `TurnMode` 扩展为 `Literal["respond_only", "wechat_handoff", "advance_goal"]`；
  - 新增 `_WECHAT_HANDOFF_RE`（匹配「加微信 / 先加微信 / 发微信 / 微信聊 / 发资料给我 / 微信发我」且不含「多少钱/有现货」等现场报价答复）；
  - 识别到 `wechat_handoff` 时返回极简 `【通话情况】\n本轮模式：转微信收尾...`（**不注入任何未答产品 Goal**），直接给出人设里的 `surname / wechat_remark / followup_eta` 引导核对微信号并单句结束。
- **`services/conversation/dialogue_budget.py`（或并入 `turn_mode.py` 保持精简）**：
  - 0ms 扫描 `core.turns` 中已有 `agent` 历史轮次，实时计算：
    - `mentioned_buyer` / `mentioned_supplier` / `mentioned_model`（bool，已提过即触发「改用『我们/咱们』，勿重复全称」）；
    - `phrase_counts`（「我这边」「想问下」「请问」，≥2 次触发禁用提示）；
    - `last_opener`（上一轮句首 1–3 字应答词，如「哎」「好的」「嗯」，本轮禁止连续复用）；
  - 输出压缩为 ≤1 行的紧凑提示，附在 `【通话情况】` 末尾（不膨胀上下文）。
- **规则条数收敛（满足 `AGENTS.md` ≤10 条）**：
  - 合并 `plc_replacement.json` 中重复的 `one_short_question` + `ack_then_ask` + `resume_after_interrupt` 为精简规则集，确保 `guidelines` 总数 ≤ 8 条、总提示词远低于 1,200 字。

### 2. 流式隐藏判读解析器（`services/conversation/stream_filter.py`）
- 供真机 `consultation_voice.py`（流式 chunk）与文字侧 `turn.py`（整句后处理）**共用同一份状态机**：
  - 状态：`INIT` → 若前几个字符以 `<r>`（或 `<` 前缀）开头进入 `IN_TAG`，累积到 `</r>` 结束并回调记录 `read_note`，后续全部 chunk 直接透传给 `de_robotize` + TTS；
  - 安全熔断：若未以 `<` 开头立即切换 `PASSTHROUGH`（0ms 零额外缓冲）；若 `IN_TAG` 超过 60 字符仍未见 `</r>`，强制降级直出避免卡死。
- 流式 `de_robotize` 短词边界：对 `贵司`、`对应款` 等 2–3 字高频禁词，在 `holdback_length` 中补充精确 1–2 字安全后缀暂扣（仅匹配尾字为 `贵`、`对`、`真` 等极少字符），消除跨 chunk 漏网。

### 3. 可配置人设契约（`BuyerFacts`）
- 在 `services/task/schemas/buyer_facts.py` 的 `BuyerFacts` 中追加 5 个带默认值的可选字段：
  - `caller_surname: str = ""`
  - `call_reason: str = ""`
  - `wechat_mode: Literal["ask_callee_for_colleague", "caller_same_number"] = "ask_callee_for_colleague"`
  - `wechat_remark: str = ""`
  - `followup_eta: str = ""`
- `prompt_builder.py` 将非空人设字段拼入底牌段（不新增硬编码行业词）；`plc_replacement.json` 配置觅拓默认示例值且支持在 `/consult-v2/phone` 修改。

### 4. 错误与边界处理
- 对方说「加微信吧」同时报了价格（如「880 一台，你加我微信吧」）：先让并行 `GoalLedger` 记下 880，再由 `wechat_handoff` 顺畅收尾，不丢业务数据。
- 对方拒绝加微信且不想聊：走正常礼貌挂断，不死缠。
- 对方说「打错了」：明确否认身份，礼貌道歉挂断（不适用「未否认即确认」）。
- 隐藏判读标签残缺（模型偶尔输出半截 `<r>...`）：熔断器兜底，且对客逐字稿落库前做一次正则清洗，保证用户和客户侧永不见到 `<r>` 标记。

---

## Policy application

| 政策 / 约定来源 | 结论 | 依据 / 说明 |
|---|---|---|
| `AGENTS.md` §4 铁律（白名单、无长稿、无背景音、必跑回归） | 满足 | 自测仅用 `19221659824`；提示词保持精简；不启用背景音 |
| `AGENTS.md` §5 重构约定（回合逻辑一份、规则 ≤10、无切源码测试） | 满足 | `turn_mode` + `stream_filter` 为真机/文字共用模块；`guidelines` 合并后 ≤8 条；全部通过接口行为单测验证 |
| 真实外呼诚实披露与主叫号微信约束 | 满足 | 严禁自称真人；`wechat_mode` 默认 `ask_callee_for_colleague`，不承诺用主叫 SIM 号加微信 |

## Flagged concerns
- **[需确认 · 黄金基准更新]**：`turn_equivalence_golden.json` 覆盖 11 个固定剧本，本次新增 `DialogueBudget` 提示行和 `wechat_handoff` 路由后，需在确认差异符合预期后按 `TURN_EQUIV_RECORD=1` 同步更新对应黄金快照（同时保持 `legacy == unified` 100% 一致）。

---

## Acceptance criteria
1. **单元测试**：
   - `tests/inquiry/test_turn_mode.py` 覆盖 `wechat_handoff`、身份盘问、`DialogueBudget` 提及次数与句首语气词去重；
   - 新增 `tests/inquiry/test_stream_filter.py` 覆盖 `<r>...</r>` 正常流式剥离、跨 chunk 切分、无标签直通、超长熔断，以及 `贵司 / 对应款 / 真人跟您沟通 / 用这个号加您` 跨 chunk 拦截；
   - 全量 `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q` 全部通过；
   - `web/` 改动通过 `node --test web/tests/*.test.mjs`、`npm run lint`、`npm run build` 及 standalone 静态同步。
2. **难场景回归**：`.venv-agent/bin/python scripts/eval_hard_scenarios.py` 正常通过且无回退。
3. **真机复演（白名单 `19221659824`）**：按「显控张经理压力剧本」（`哪里？` → `你们是哪里？` → `你是机器人吗？` → `加微信吧`）实测 1 通：
   - 首句 ≤10 字直答身份；
   - 0 次「贵司 / 对应款 / 真人跟您沟通 / 用这个号加您」；
   - 被要求加微信后 0 次追问产品，准确核对微信号并说明同事添加+备注+时效；
   - 逐字稿与录音中 0 次泄露 `<r>` 判读文本，TTFT 增加 `<150ms`。

## Open questions
- 无阻塞性未决问题（觅拓默认姓氏/备注/时效在控制台可随时改写）。
