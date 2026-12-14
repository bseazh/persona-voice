# 通用询价 Agent · 总控模块地图与多 AI 军团协作指南（00-MODULE-MAP）

> 更新：2026-11-28 ｜ 架构策略：**策略 B（先借壳升级核心，单线穿通骨架 → 再放多 Worktree 并行扩肉）**  
> 最小闭环目标：**工作站租赁询价**在 **L1（纯文字 AI-vs-AI 模拟）+ L2（网页 LiveKit 语音模拟）** 端到端跑通，并输出四格含税报价 + 60/40 推荐值比价表。

---

## 1. 架构核心原则（4 条铁律）

1. **抽大脑，不抽音频通道**：`services/inquiry/` 是**零 LiveKit 依赖的纯 Python 对话大脑核**。L1 用薄 `TextSimRunner` 直接驱动大脑核；L2（网页语音）和 L3（真 SIM 电话）复用现有 LiveKit `ConsultationAssistant`（保住 1.2~1.5s 逐轮延迟）。
2. **模型管语义，代码管状态**：LLM 只负责两件事——① 生成自然口语回复；② 吐出带原话证据的有限语义事件 `GoalEvent`。账本更新、依赖级联、下一目标选择（Tier 0–4）、红线拦截、挂断执行全部由确定性 Python 代码控制。
3. **契约先行（Contract-First）**：`M0 Schemas` 是所有模块与多 AI 军团的**唯一真相源**，冻结后仅 Main 域可修改。
4. **单线穿通再放军团**：Phase 1 先单分支跑通 Walking Skeleton（M0 → M1 → M2/M3 → L1 压测 → L2 接入），验证核心状态机与延迟无误后，Phase 2 再释放多个无头 Claude Code Worktree 并行扩展 Agent A、寻源、比价/飞书、三栏工作台。

---

## 2. 全景模块地图（M0 – M7 + T）

```text
                       ┌──────────────────────────────────────────┐
                       │    M0 · 通用业务协议层 (services/inquiry/ │  ← 唯一契约，先冻结
                       │         schemas/ + profiles/)            │
                       └────────────────────┬─────────────────────┘
                                            │
         ┌──────────────────┬───────────────┴───────────────┬──────────────────┐
         ▼                  ▼                               ▼                  ▼
  ┌─────────────┐    ┌─────────────┐                 ┌─────────────┐    ┌─────────────┐
  │ M1 · Goal   │    │ M2 · 通道   │                 │ M4 · Agent A│    │ M5 · 供应商 │
  │ Manager     │    │ 挂接层      │                 │ 主任务编排  │    │ 发现与核验  │
  │ (6态+多Offer│    │ L1 TextSim  │                 │ (澄清/计划/ │    │ (搜/抓/验/  │
  │  +Tier 0-4) │    │ L2/L3 LK桥  │                 │  审批/决策) │    │  去重留痕)  │
  └──────┬──────┘    └──────┬──────┘                 └──────┬──────┘    └──────┬──────┘
         └────────┬─────────┘                               └────────┬─────────┘
                  ▼                                                  ▼
           ┌─────────────┐                                    ┌─────────────┐
           │ M3 · Agent B│ ◀──────── CallTaskSpec ─────────── │ M6 · 话后   │
           │ 对话执行核  │ ───────── CallResult ────────────▶ │ 核验/比价/  │
           │ (5阶段+双路 │                                    │ 飞书交付    │
           │  +硬护栏)   │                                    └──────┬──────┘
           └──────┬──────┘                                           │
                  │                                                  ▼
                  ▼                                           ┌─────────────┐
           ┌─────────────┐                                    │ M7 · 工作台 │
           │ T · 三层    │                                    │ UI (Phase 2)│
           │ 自动化测试  │                                    └─────────────┘
           └─────────────┘
```

### 模块清单与阶段归属

| 模块 | 目录位置 | Phase 1（Walking Skeleton · 最小闭环） | Phase 2（军团并行扩肉） | 对应 SPEC 文档 |
|---|---|---|---|---|
| **M0 · 通用协议** | `services/inquiry/schemas/`<br>`services/inquiry/profiles/` | ✅ 全量冻结：`InquiryTaskSpec` / `FieldSpec` / `CallTaskSpec` / `GoalEvent` / `Offer` / `CallResult` + 工作站租赁 Profile | 补充工业设备采购 / 企业服务 Profile 做跨场景盲测 | [M0-schemas.md](M0-schemas.md) |
| **M1 · Goal Manager** | `services/inquiry/goal_manager/` | ✅ 全量实现：6 状态账本 + 多 Offer 隔离 + State Reducer + 依赖级联 + Tier 0–4 选择器 + Completion Checker | 仅按 L1/L2 实测反馈微调规则，不改接口 | [M1-goal-manager.md](M1-goal-manager.md) |
| **M2 · 通道挂接** | `services/inquiry/channels/`<br>`services/agent/agent.py`（开关接线） | ✅ L1 `TextSimRunner` + L2 `LiveKitGoalAdapter`（复用现有 `consultation_voice.py`） | L3 放行服务器四层号码白名单（座机/400） | [M2-M3-agent-b-and-channels.md](M2-M3-agent-b-and-channels.md) |
| **M3 · Agent B 核心** | `services/inquiry/phone_agent/` | ✅ 5 阶段提示词组装 + 双路径异步事件提取 + 硬护栏（拒答/禁泄预算/禁下单/倒计时）+ `end_call` 挂断枚举 | 结合 L2 真人语音实测优化口语热词与打断衔接 | [M2-M3-agent-b-and-channels.md](M2-M3-agent-b-and-channels.md) |
| **M4 · Agent A 编排** | `services/inquiry/main_agent/` | ✅ 最小版 CLI/API：接收自然语言 → 澄清 2–3 个关键缺口 → 编译 `InquiryTaskSpec` + `CallTaskSpec` | 完整任务循环：多供应商调度、失败补问、持久化 PostgreSQL | Phase 2 细化（接口已在 M0 冻结） |
| **M5 · 供应商发现** | `services/inquiry/tools/discovery.py` | ⏭️ 先用首轮 4~14 家名单 JSON Stub 占位 | 接入搜索 + `crawl4ai` 正文剪枝 + 三表留痕与封闭标签 | Phase 2 细化（接口已在 M0 冻结） |
| **M6 · 核验与比价** | `services/inquiry/verifier/`<br>`services/inquiry/compare/` | ✅ 话后 Grounded 核验（原话校验）+ 工作站租赁 60/40 推荐值 + 四格 CSV/Markdown 输出 | 接入 `lark-cli` / 飞书多维表格自动回写 + 通用比价策略 | [M2-M3-agent-b-and-channels.md](M2-M3-agent-b-and-channels.md)（含核验与比价契约） |
| **M7 · 任务工作台** | `web/app/consult/` | ⏭️ **策略 B 暂不动 UI**，借壳现有工作台语音房间 + CLI 跑通 L1/L2 | 重构为三栏任务工作台（任务列表 / Agent A 对话 / 动态状态与授权面板） | Phase 2 细化 |
| **T · 三层测试集** | `tests/inquiry/` | ✅ M1 纯函数单测（25+ 用例）+ L1 AI-vs-AI 自动化剧本（12~20 个场景）+ L2 语音验收清单 | L3 真机白名单首单验收 + 跨场景盲测 | [02-TEST-SPEC-3LAYERS.md](02-TEST-SPEC-3LAYERS.md) |

---

## 3. 开源参考映射表（精简版，零冗余拉仓）

基于已有 [租赁询价Agent-11仓库源码走读.md](../rental-inquiry/调研/租赁询价Agent-11仓库源码走读.md) 与本地 `.venv-agent` 已安装源码，各模块精确参考点如下：

| 开源项目 | 获取方式 | 借鉴的具体机制 | 落到我们的模块 | 明确不抄的部分 |
|---|---|---|---|---|
| **livekit-agents `1.8.10`** | 本地 `.venv-agent` 已安装 | `Agent.llm_node` 动态上下文注回、`@function_tool` 挂断工具、`TurnHandlingOptions` 打断配置 | **M2 / M3** | 不推翻现有 `consultation_voice.py` 语音管线 |
| **bolna** | 直接复用已有源码走读结论 | `end_call(reason)` 工具化 + 12 种 `HangupReason` 枚举；静默/时长硬护栏放代码层；话后 `extraction_json` 报文结构 | **M3 / M6** | **绝不引入为运行底座**（与 LiveKit 冲突） |
| **phoneflow** | 可选按需参考 `flow/agent.ts` | LiveKit 运行时按状态动态更新 instructions/tools；`calls` 六列成本账本表设计 | **M2 / M6** | 不抄其可视化画布编辑器 |
| **call-use / AgentLine** | 直接复用已有设计模式 | 把单通电话封装成独立异步任务（`CallTaskSpec` 入、`CallResult` 出，ID 全程携带） | **M0 / M4** | 不绑 Twilio / Vapi |
| **instructor / Pydantic v2** | 本地已装 `pydantic 2.14.2`，按需 `pip install instructor` | Schema 校验失败回喂重试；`strict=False` 保留缺项 `"待确认"` / `None` 语义 | **M0 / M3 / M6** | 不为单次抽取引入重型框架 |

---

## 4. 面向无头多 Claude Code 军团的协作与 Worktree 规范

### 4.1 阶段节奏：先单线，后军团

- **Phase 1（Walking Skeleton · 单线推进）**：
  - 仅在 `feat/inquiry-agent-v2` 单分支依次完成：`M0` → `M1` + 单测 → `M3 + L1 TextSimRunner` + 自动化剧本 → `M2 LiveKit 挂接（L2 网页语音）` → `M4 最小澄清 + M6 比价表`。
  - **里程碑标志**：终端一键跑通 `workstation_rental` 的 L1 12 场景全绿 + 浏览器进 LiveKit 房间真人语音跑完一通工作站租赁询价并导出四格比价 CSV。

- **Phase 2（多 Worktree 军团并行扩肉）**：
  - Walking Skeleton 合入 `feat/inquiry-agent-v2` 后，按 **1 Main 域 + 4 执行域** 开 Worktree 并行：

| 域 / Worktree 分支 | 独占可写目录（严禁越界） | 负责任务 | 不可修改区 |
|---|---|---|---|
| **Main 域**（`feat/inquiry-agent-v2`） | `docs/spec/`、`services/inquiry/schemas/` | 冻结/变更 M0 契约、审核各域交付报告、合并分支、跑全局回归 | — |
| **Brain & QA 域**（`wt-brain`） | `services/inquiry/goal_manager/`、`services/inquiry/phone_agent/`、`tests/inquiry/l1_scenarios/` | 扩充 L1 20+ 边界剧本、优化 GoalEvent 提取准确率与跨场景盲测 | 禁止改 `schemas/`、`web/`、`services/agent/` |
| **Orchestrator & Report 域**（`wt-orchestrator`） | `services/inquiry/main_agent/`、`services/inquiry/verifier/`、`services/inquiry/compare/` | 补齐 Agent A 完整多轮任务循环、飞书多维表格写入、通用比价 | 禁止改 `goal_manager/`、`web/` |
| **Discovery 域**（`wt-discovery`） | `services/inquiry/tools/discovery.py`、`tests/inquiry/test_discovery.py` | 接入自主供应商搜索、网页抓取、来源核验、去重留痕 | 禁止改 `schemas/`、`phone_agent/` |
| **Workbench 域**（`wt-workbench`） | `web/app/consult/`、`web/app/api/consult/` | 升级三栏工作台、接入 L1/L2 演练与实时 GoalState 面板 | 禁止改 `services/inquiry/` |

### 4.2 每个无头 Claude Code 的标准化交付包（Handoff Packet）

每次子域 Push 前，必须在 `docs/spec/reports/<domain>-<YYYYMMDD>-<topic>.md` 输出报告，固定 4 段：
1. **改动文件清单**：`git diff --stat` 输出，自检未触碰其他域目录；
2. **自动化测试实证**：粘贴实际执行的命令与真实输出（如 `Ran 28 tests in 0.14s - OK`），禁止只写“已测试”；
3. **M0 Schema 变更诉求**：若需要增改字段，在此列出提案交 Main 域裁决，严禁私自改 `schemas/`；
4. **已知风险与下一步**：未覆盖边界及对联调的影响。
