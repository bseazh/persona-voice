# Zcode 深度架构审查与全链路白盒监控任务书

> 适用工具/技能：`/improve-codebase-architecture` + `/codebase-interview`  
> 目标仓库：`/Users/Apple/Documents/Project/persona-voice`  
> 背景：2026-12-21 完成 3 通真实供应商外呼后，暴露出「会话内容效果差、不接对方的话、翻来覆去、不像真人」的问题，更深层的工程痛点是：**开发与 Leader 都无法一眼看清到底哪一层在真实管控上下文，以及为什么各种规则/状态机/Goal 凑在一起却管控不住对话效果，同时又不希望靠越来越多行业硬编码打补丁。**

---

## 一、必须先读的事实证据（绝对路径）

1. 仓库约定入口：`/Users/Apple/Documents/Project/persona-voice/AGENTS.md`
2. 架构索引：`/Users/Apple/Documents/Project/persona-voice/docs/ARCHITECTURE_INDEX.md`
3. 3 通真实通话全链路事件日志（PG `consult_events` 导出）：`/Users/Apple/Documents/Project/persona-voice/docs/reports/2026-12-22-full-chain-audit/call-events-dump.md`
4. 3 通真实通话录音归档与逐字稿：`/Users/Apple/Documents/Project/persona-voice/data/call-archives/2026-12-21-plc-suppliers/README.md`
5. Leader 复盘后的对话真人化 Intent 与 Spec：
   - `/Users/Apple/Documents/Project/persona-voice/docs/intent/human-like-dialogue/intent.md`
   - `/Users/Apple/Documents/Project/persona-voice/docs/intent/human-like-dialogue/spec.md`

---

## 二、审查任务 1：用 `/improve-codebase-architecture` + `/codebase-interview` 查清「谁在真实管控上下文」

请对以下真实热路径文件做一次彻底的架构体检，并回答 4 个核心问题（**严禁空泛抽象，必须给出真实调用链与行号证据**）：

- 核心热路径：
  - `/Users/Apple/Documents/Project/persona-voice/services/agent/agent.py`
  - `/Users/Apple/Documents/Project/persona-voice/services/agent/consultation_voice.py`（注意 `llm_node_legacy` 与 `llm_node_unified` 双入口差异！）
  - `/Users/Apple/Documents/Project/persona-voice/services/conversation/turn.py`
  - `/Users/Apple/Documents/Project/persona-voice/services/conversation/turn_mode.py`
  - `/Users/Apple/Documents/Project/persona-voice/services/conversation/rules.py`
  - `/Users/Apple/Documents/Project/persona-voice/services/conversation/context.py`
  - `/Users/Apple/Documents/Project/persona-voice/services/conversation/prompt_builder.py`
  - `/Users/Apple/Documents/Project/persona-voice/services/conversation/de_robotize.py`
  - `/Users/Apple/Documents/Project/persona-voice/services/ledger/goal_manager/`

### 必须查清的 4 个问题
1. **权责与真实生效地图**：在当前线上环境变量（`INQUIRY_DECOUPLED_CHAT=1`、`VOICE_BRAIN_LED=1`）下，**Brain（主脑）、状态机（TurnPolicyEngine / IvrNavigator）、规则（guidelines）、人设（BuyerFacts）、GoalLedger（记账脑）、后处理（de_robotize / repeat_guard）** 到底谁在真正起作用？哪些模块/分支已经是僵尸代码、重复双写（如 `llm_node_legacy` vs `llm_node_unified`）或互相打架？
2. **上下文失控的真正根因**：为什么线上改了提示词或加了规则，模型依然「不接对方的话、连续三轮问同一件事、翻来覆去报公司名」？请从 `chat_ctx` 实际消息序列、system 消息注入位置与覆盖机制、`GoalLedger` 滞后更新、并行提取与主脑生成的竞态四个角度定位根因。
3. **如何避免「越写越死板的行业硬编码」**：我们不希望靠写死大量行业正则/话术补丁来控对话（那样无法跨行业通用）。请给出**通用、低耦合、单一权威来源**的架构收敛方案（例如：清晰分层「会话状态感知 → 回合目标选择 → 最小上下文组装 → 极简口语生成」，每个职责只在一处生效，且保持规则总数 ≤10 条）。
4. **访谈对齐（`/codebase-interview`）**：发现需要架构取舍或产品边界拍板的地方，先用决策树逐点向我确认，达成一致后再动手改代码。

---

## 三、审查任务 2：先落地「全链路白盒监控（White-box Observability）」

在做任何大规模对话逻辑重构前，**必须先把黑盒变白盒**，让每一通电话的每一轮都能 100% 还原因果：

1. **新增单轮白盒快照事件 `voice.turn_context_snapshot`**（写入现有事件管道 `journal.emit`，受 20KB 单条上限约束，大文本截断或存文件引用）：
   - 每轮进入 LLM 前记录：
     - `turn_id`、`entry`（`legacy` / `unified`）、`user_text`
     - `policy_action` / `policy_reason`（来自 `TurnPolicyEngine`）
     - `turn_mode` / `turn_mode_reason`（`respond_only` / `advance_goal` / `ivr`）
     - `system_messages_injected`：本轮实际在 `chat_ctx` 中生效的 `【通话情况】` 与 `【本轮准则】` 全文、以及 `repeat_guard` 是否触发
     - `chat_ctx_summary`：本轮发给 LLM 的消息总条数、最近 4 轮角色与字数
     - `goal_pending_before`：本轮生成前 `GoalLedger` 认为还缺哪些字段
   - 每轮 LLM 生成与后处理后关联同一 `turn_id` 记录：
     - `raw_llm_text` vs `de_robotized_text`（及命中的 `robotic_hits`）vs `tts_played_text`
     - `goal_updated_after`：本轮后台 `GoalLedger` 提取后实际更新了哪些字段（及耗时）
2. **提供一键白盒回放工具 + 工作台透视**：
   - 新增 CLI 脚本（如 `scripts/inspect_call_trace.py <session_id>`）按 `turn_id` 顺序打印「一轮一卡」因果白盒视图（无需手写 SQL 拼 28 种事件）；
   - 并在 `/consult-v2/calls` 抽屉中支持查看每轮的 `turn_mode`、实际注入的系统上下文与后处理差异。
3. **验收硬指标**：
   - 全量 Python 回归（`.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`）全绿，不新增切源码式测试；
   - `web/` 改动跑通 `node --test web/tests/*.test.mjs`、`npm run lint`、`npm run build` 并同步 standalone 静态资源；
   - 在白名单测试号 `19221659824` 上实测 1 通，用 `inspect_call_trace.py` 导出完整白盒逐轮账单，做到「每一句话为什么这么说，都能在日志里 100% 溯源」。
