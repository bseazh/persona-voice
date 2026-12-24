# CCGPT 3.0 1:1 全栈复刻总蓝图（5 大核心模块 · 4 个垂直 Sprint）

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to execute each Sprint plan sequentially in its own isolated branch/worktree.

**Goal:** 在守住 `persona-voice` 底层核心优势（**两脑分离 + `GoalLedger` 目标账本 + 精简系统头 `<= 1,200` 字 + 0ms 去机器腔 + 白盒逐轮回放 + `SkillEngine` + Asterisk/LiveKit 真机网关**）的基础上，前后端同步步进，**1:1 复刻 `agent.ccgpt.net` 的 5 大核心业务模块**，彻底淘汰旧版 3,122 行 `/consult-v2/page.tsx` 任务台。

**Scope（已通过 `/grill-me` 对齐锁定）：**
- **纳入的 5 大核心模块**：
  1. **首页（`/consult-v2`）**：`80px` 紧凑 SVG 图标轨 + 悬浮二级 Mega-Popover 导航、Hero、呼出（6 指标）/呼入（9 指标）切换与横滑 KPI 卡、中央一句话生成 AI 员工框（直创 Agent）。
  2. **大模型 3.0 智能体（`/consult-v2/agents/*`）**：一等实体 `Agent`（`profiles/*.json` 作为内置模板库克隆）+ 智能体列表（分组树 + 模板库弹窗）+ **三栏 6-Tab 编辑器**（`基础 / 技能 / 知识 / 分析 / 流程 / 高级` + 顶栏 `文本测试` 抽屉直连 P3 6×6 对比台 + `语音测试` + `发布`）+ 知识库 + 组件库（5 Tab）+ 意向标签库。
  3. **工作台（`/consult-v2/workbench/*`）**：外呼任务（绑定 1 个 Agent + N 条公海/白名单线索）、呼出记录（融合 `/calls` 跳句/耗时/雷达图）、定时重呼、推送转接、黑名单、风控策略、呼叫设置（质检模板/打分/呼叫时间）、统计看板（5 Tab + 14 种呼叫状态矩阵）。
  4. **CRM（`/consult-v2/crm/*`）**：数据公海高级筛选（包含/不包含、预设筛选、保存筛选、排重、自动分配）、我的线索/签约客户阶段推进、数据中心（业务简报 8 指标 + 销售漏斗 + 预警）。
  5. **线路与网关体检（`/consult-v2/lines`）**：融合现有 `/phone` 白名单拨号与 Asterisk/Android SIM 网关五层体检、并发与默认线路管理。
- **显式砍掉不背的历史/外围包袱**：小模型 1.0/2.0、第三方外链线索挖掘（`jingxiansuo.com` iframe）、多租户余额充值账单、OEM 白标。

---

## 统一数据模型（全部复用现有 SQLite `services/task/runtime/checkpointer.py`）

| 实体层 | 表名 | 与现有体系的关系 |
|---|---|---|
| **模板库（只读内置）** | `services/task/profiles/*.json` | 官方内置行业模板；点「使用」克隆为可编辑 `agents` 记录 |
| **一等智能体（S1 新增）** | `agent_groups`, `agents` | 保存提示词、`opening`、`conversation_presets`、绑定技能/知识库/质检模板、高级语音参数、`status(draft/published)`；通话时编译为 `CallTaskSpec` 跑两脑分离引擎 |
| **知识库（S3 新增）** | `knowledge_bases`, `kb_items` | 按分组管理 QA 与文档切片，并承接 P4 `kb_candidates` 审核通过项 |
| **呼叫任务与风控（S2 新增）** | `campaign_groups`, `campaigns`, `risk_rules`, `qa_templates`, `call_time_rules` | 每个 `campaign` 绑定 1 个 `agent_id` + N 条公海/白名单线索 + 重呼/时间/风控策略 |
| **CRM 阶段与漏斗（S4 扩展）** | 扩展 `crm_leads`（`stage`, `owner`, `follow_status`, `saved_filters` 表） | 在 P4 已落地的 5 张 CRM 表上平滑加列/加表，零破坏 |

---

## 4 个全栈垂直 Sprint 路线图

| Sprint | 计划文档 | 核心交付 | 建议分支 | 前置依赖 |
|---|---|---|---|---|
| **S1** | [2026-12-24-ccgpt-s1-agents-and-shell.md](./2026-12-24-ccgpt-s1-agents-and-shell.md) | `80px` SVG 图标轨 + 悬浮二级 Mega-Popover + 删旧任务台 + 新首页 `/consult-v2` + `agents` 后端 CRUD + 智能体列表/模板弹窗 + **三栏 6-Tab 编辑器** + `文本测试` 抽屉 | `feat/ccgpt-s1-agents-and-shell` | `main@413f149` |
| **S2** | [2026-12-24-ccgpt-s2-workbench-and-stats.md](./2026-12-24-ccgpt-s2-workbench-and-stats.md) | 后端 `campaigns`/`risk_rules`/`qa_templates` + 14 种状态聚合 + `/workbench/outbound`、`/records`、`/stat`、`/settings`、`/redial`、`/blacklist`、`/push`、`/risk` | `feat/ccgpt-s2-workbench` | S1 合入 `main` |
| **S3** | [2026-12-24-ccgpt-s3-knowledge-tools-lines.md](./2026-12-24-ccgpt-s3-knowledge-tools-lines.md) | 后端 `knowledge_bases`/`kb_items` + 意向标签库 + 线路体检汇总 + `/agents/knowledge`、`/agents/tools`（5 Tab 升级）、`/agents/intentions`、`/lines`（融合 `/phone`） | `feat/ccgpt-s3-kb-tools-lines` | S2 合入 `main` |
| **S4** | [2026-12-24-ccgpt-s4-crm-upgrade.md](./2026-12-24-ccgpt-s4-crm-upgrade.md) | CRM 高级筛选（包含/不包含/预设/保存筛选）+ 线索阶段推进（公海→我的线索→签约）+ 数据中心（8 指标简报/漏斗/预警）+ `/crm/pool`、`/crm/leads`、`/crm/report` | `feat/ccgpt-s4-crm-upgrade` | S3 合入 `main` |

---

## 全局约束（所有 Sprint 必守）
1. **设计系统**：所有页面严格采用 `docs/design/ccgpt-design-system.md` 的 `--pv-*` Token 与 CSS Modules 局部隔离，绝不改 `globals.css`，绝不使用第三方品牌名/Logo。
2. **线上探针**：`/consult-v2` 必须直接渲染新首页返回 **HTTP 200**（满足 `deploy.yml` 的 `curl --fail https://phone.hehaizhao.site/consult-v2`）。
3. **两脑分离与精简系统头**：智能体编辑页默认提示词预算 `<= 1,200` 字（支持实时计数与超限提示），底层真机通话继续走两脑分离 + `GoalLedger` + `SkillEngine`。
4. **TDD 与门禁**：每个 Task 严格 RED → GREEN → REFACTOR；禁止切源码式测试；每次合入前必跑 Python 全量 + 桥测试 + Node 单测 + `web` lint/build/standalone 同步 + 三项仓库卫生检查；严禁向陌生号码拨号。
