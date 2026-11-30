# M2 / M3 / M4(最小版) / M6 · Agent B 对话核、三层挂接与核验比价可执行 SPEC

> 归属目录：`services/inquiry/phone_agent/`、`services/inquiry/channels/`、`services/inquiry/verifier/`、`services/inquiry/compare/`、`services/inquiry/main_agent/`  
> 架构原则：**抽大脑，不抽音频通道**——L1 用薄 `TextSimRunner` 驱动大脑核，L2/L3 零损耗挂接现有 `services/agent/consultation_voice.py`（LiveKit `1.8.10` + MiniMax moss 24k）。

---

## 1. M3 · Agent B 纯 Python 对话核（`services/inquiry/phone_agent/`）

```text
services/inquiry/phone_agent/
├── __init__.py
├── prompt_builder.py     # 由 CallTaskSpec 动态编译系统人设、去AI味口语规则、红线（零硬编码行业脚本）
├── event_extractor.py    # 后台语义事件提取器（对话最近 6 轮 + 当前账本 → list[GoalEvent]）
├── guardrails.py         # 即时快路径安全控制（拒绝/错号/套预算/催下单/倒计时，纯正则+规则，0ms延迟）
└── session_core.py       # PhoneSessionCore：组装 Ledger + Reducer + Selector + Extractor + Guardrails
```

### 1.1 双路径实时循环（保住 1.2~1.5s 逐轮响应）

- **快路径（同步，0 额外 LLM 延迟）**：
  1. 收到对方一轮转写 `user_text` → 立即过 `guardrails.check_instant(user_text, remaining_seconds)`；
  2. 若命中硬拒绝（如“不用了别打了”“打错了”）或倒计时 ≤ 40s，直接更新账本触发 Tier 0，**不等异步提取**；
  3. 下一轮回复生成前，从 `PhoneSessionCore.pop_context_injection()` 取最新账本快照（≤350 字）注回对话模型。
- **慢路径（异步后台，绝不阻塞 TTS）**：
  1. `on_user_turn(turn_id, user_text)` 启动后台异步任务调轻量模型（如 `qwen-flash` + JSON mode / Pydantic 校验重试，借鉴 `instructor`）；
  2. 提取出 `list[GoalEvent]` → 送入 `StateReducer.apply()` 更新 `GoalLedger`；
  3. 在 L2/L3 语音模式下沿用 `procurement_orchestrator.py` 的实战经验：**异步等待 1.5~2.0s 防抢占打断窗口**，且若上一轮提取尚未返回则合并最新轮次，不积压队列；在 L1 文字模式下直接 `await` 完成，保证每轮确定性同步。

### 1.2 `prompt_builder.py` 去 AI 味与防踩坑硬规则

直接继承仓库已验证的 4 条实测教训（见 `scripts/llm-eval/`）：
1. 禁止写“重点放慢加重”“用省略号停顿”等元指令；
2. 禁止在复述模板中出现括号占位词（如“现货（数量）”“租金（金额）”），必须由代码动态填入账本里的真实值；
3. 每次回复 **1~2 句自然口语**，每次只推进一个焦点，不朗读 Markdown/序号/字段名；
4. 硬红线由 `CallTaskSpec.guardrails` 动态生成：禁止承诺下单/付款、禁止透露预算、禁止替对方编造未说过的数字。

### 1.3 挂断控制（借鉴 `bolna` + 复用现有 `finish_consultation`）

- 模型只能通过工具 `end_call(reason: HangupReason, farewell: str)` 申请挂断；
- `PhoneSessionCore` 校验：`Tier 0` 或 `Tier 4` 允许挂断；若模型在 `Tier 1~3` 擅自调用 `normal_completion` 挂断，代码拦截并提示尚有未完成核心目标；
- 最终物理挂断与 `HangupReason` 归档由通道层代码执行。

---

## 2. M2 · 三层通道挂接（`services/inquiry/channels/`）

### 2.1 L1 · 纯文字模拟运行器（`channels/text_sim.py`）

- **定位**：AI-vs-AI 自动化回归引擎，**零 LiveKit、零音频、零数据库依赖**。
- **核心签名**：
  ```python
  class TextSimRunner:
      def __init__(self, call_task: CallTaskSpec, agent_llm, extractor_llm, max_turns: int = 35): ...
      async def run_with_supplier(self, supplier_fn: Callable[[str, int], Awaitable[str]]) -> CallResult: ...
  ```
- **行为**：
  1. Agent B 发开场白 → 调 `supplier_fn`（可以是确定性剧本列表，也可以是“供应商模拟器 LLM”）；
  2. 每轮同步执行 `guardrails` → `await extractor` → `reducer` → `selector` → 生成下一句回复；
  3. 触发 `end_call` 或达到 `max_turns` 后，调用 M6 `PostCallVerifier` 生成带原话证据的 `CallResult` 并落盘 JSON。

### 2.2 L2 / L3 · LiveKit 零损耗适配器（`channels/livekit_adapter.py`）

- **定位**：直接复用现有 `services/agent/agent.py` 和 `services/agent/consultation_voice.py` 的 **LiveKit `1.8.10` + Qwen Streaming STT + MiniMax moss 24k** 链路，**L2（浏览器进 Room）与 L3（Asterisk SIP 进 Room）共用同一段代码**。
- **接口对齐（Drop-in 替换 `ProcurementOrchestrator`）**：
  `LiveKitGoalAdapter` 暴露与旧 `ProcurementOrchestrator` 兼容的 5 个方法：
  - `on_user_transcript(text: str)`
  - `note_assistant(text: str)`
  - `pop_progress() -> str | None`（由 `ConsultationAssistant.llm_node` 在下一轮生成前调用）
  - `wrapup_text() -> str`（到达 10 分钟剩 40 秒倒计时时调用）
  - `export_call_result() -> CallResult`（挂断时调用）
- **最小接线点（仅改 `services/agent/agent.py` 约 10 行）**：
  当环境变量 `INQUIRY_ENGINE=v2` 且 `configuration` 中存在 `call_task_spec` 时，实例化 `LiveKitGoalAdapter` 替代 `ProcurementOrchestrator`；未开启时 100% 走原 V1 逻辑，零回归风险。

---

## 3. M4（最小版）· Agent A 需求澄清与任务编译（`services/inquiry/main_agent/`）

> 策略 B Phase 1 只需提供 **CLI / Python Service 接口**（暂不做三栏前端），跑通“自然语言 → 澄清 → `InquiryTaskSpec` → `CallTaskSpec`”。

```text
services/inquiry/main_agent/
├── __init__.py
├── intake.py      # parse_requirement(user_text, profile_id) → {spec_draft, missing_questions}
└── compiler.py    # compile_call_tasks(inquiry_spec, suppliers) → list[CallTaskSpec]（严格剥离敏感内部字段）
```

- **澄清规则**：
  - 区分四类信息：① 明确需求（写入 `SubjectSpec`）；② 关键缺口（地区/台数/租期/是否接受替代型号 → 最多问 2~3 个澄清问题）；③ 默认建议目标（按 Profile 自动填充）；④ 敏感内部信息（预算/权重 → 留存 `InquiryTaskSpec`，编译 `CallTaskSpec` 时物理剥离）。

---

## 4. M6 · 话后 Grounded 核验与工作站租赁比价（`services/inquiry/verifier/` & `compare/`）

### 4.1 话后核验（`verifier/grounded_verifier.py`）
- **输入**：完整逐字稿 `transcript` + 通话结束时的 `GoalLedger` + `CallTaskSpec`。
- **三步防幻觉校验**（升级现有 `groundedReport`）：
  1. **原话存在性校验**：每条 `OfferQuote` 的价格、型号、现货数量、交付天数，必须能在 `transcript` 中找到对应 `supplier` 发言的原话证据；找不到则强制置 `None` 并在报告标“待确认”；
  2. **口径归属校验**：替代型号（如 `RTX 5080`）强制 `is_alternative=True`，绝不混入 `low_4070` / `high_4090` 同组排名；纯云算力/仅售机直接排除出实体租赁比价池；
  3. **四格补全**：针对 `workstation_rental`，每家供应商输出 `2 档位 × 2 租期` 四格结构，缺项显式写入 `unresolved_goals`（标明“无现货/待查库房/未问到”）。

### 4.2 确定性比价引擎（`compare/rental_compare.py`）
严格对齐 [工作站租赁询价Agent需求与首轮名单(1)(1).docx](../../Assets_/工作站租赁询价Agent需求与首轮名单(1)(1).docx) 与现有 `web/lib/rental-compare.ts` 公式：
- **准入条件**：满足目标配置 + 库存状态明确 + 含税总成本确认 + 深圳到场自然日数确认；
- **总成本**：`total_cost = total_tax_included + mandatory_extra_fees`（`refundable_deposit` 可退押金单列，不计入总成本）；
- **评分公式（满分 100，保留 1 位小数）**：
  - `价格分 = 60 × (同组最低总成本 / 本家总成本)`
  - `到货分 = 40 × (同组最短到场天数 + 1) / (本家到场天数 + 1)`（当天到记 0 天）
  - `推荐值 = round(价格分 + 到货分, 1)`
  - 同组仅 1 家合格 → 标“唯一可用报价”，不打相对分；并列时优先书面确认且有整机现货者。
- **输出**：每个 `档位 × 租期` 一张 Markdown 对比表 + 可直接用 Excel 打开的 UTF-8-BOM CSV（飞书多维表格写入留作 Phase 2 扩展）。
