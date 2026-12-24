# CCGPT S2：工作台全栈复刻（外呼任务 / 呼出记录 / 统计看板 / 呼叫设置 / 风控 / 重呼 / 黑名单 / 推送转接）TDD 计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task after S1 is merged into `main`.

**Goal:** 1:1 复刻 CCGPT 左侧「工作台」悬浮菜单下的全部核心经营页面与后端数据引擎：外呼任务管理（绑定 1 个 `Agent` + N 条公海/白名单线索）、呼出记录统一入口、**统计看板（5 Tab + 14 种呼叫状态矩阵）**、**呼叫设置（大模型质检模板编辑器 / 打分方案 / 呼叫时间）**、**风控策略**，并将已有的定时重呼、黑名单、推送转接按 CCGPT 独立子页规范落地到 `/consult-v2/workbench/*`。

**Architecture:** 复用 SQLite `checkpointer.py` 新增 `campaign_groups`、`campaigns`、`risk_rules`、`qa_templates`、`call_time_rules` 五张表；后端新建 `services/task/campaign_store.py` 负责外呼任务编排、14 种呼叫结果统计聚合、风控拦截校验与质检模板 CRUD；所有真机外呼仍严格受白名单与 `dry_run` 门禁保护。

**Tech Stack:** Python 3.11+、Pydantic v2、SQLite、Next.js 15、TypeScript、CSS Modules、Node test runner。

**Spec:** `docs/superpowers/plans/2026-12-24-ccgpt-fullstack-v3-roadmap.md`

## Global Constraints

1. 绝不自动向陌生号码发起真机外呼；新建 `campaign` 默认状态 `draft`，启动拨号前强制过风控 + 黑名单 + 白名单校验。
2. 14 种呼叫状态统计严格对齐 CCGPT 口径（`等待呼叫 / 呼叫成功 / 运营商拦截 / 拒接 / 无应答 / 空号 / 关机 / 停机 / 占线 / 呼入限制 / 欠费 / 黑名单 / 用户屏蔽 / 小助理`），空库全部归零无 `NaN`。
3. 所有 `/consult-v2/workbench/*` 页面统一使用 S1 的 `ConsoleShell` 与 `--pv-*` Token。

## Review Focus

1. **绑定未发布 Agent**：创建 `campaign` 时若所选 `agent_id` 尚为 `draft` 或不存在，必须拒绝启动并返回 `agent_not_published`。
2. **风控与呼叫时间窗**：配置每日呼叫时段（如 `09:00–12:00, 14:00–20:00`）与单号 7 天内最多呼叫 2 次，风控预检必须确定性拦下超频与非时段拨号。
3. **14 种状态聚合幂等**：统计看板按日/月/年与「是否包含测试任务」过滤时，各状态计数之和必须等于总呼叫量。

---

## Tasks（RED → GREEN → Commit）

### Task 1: SQLite 5 张表 + `services/task/campaign_store.py`（任务 / 风控 / 呼叫时间 / 质检模板 / 14 状态统计）
- **Tests:** `tests/inquiry/test_ccgpt_s2_workbench.py`
- **TDD Contract:**
  - `test_create_campaign_binds_agent_and_rejects_draft_on_start`
  - `test_risk_control_blocks_frequency_cap_and_outside_call_hours`
  - `test_stats_14_outcomes_sum_equals_total_and_respects_include_test_flag`
  - `test_qa_template_crud_preserves_customer_only_default`

### Task 2: Python Bridge + REST API（`/api/inquiry-v2/workbench`）
- **Tests:** `web/lib/inquiry-v2/python_bridge/tests/test_driver_workbench.py`
- **Bridge Commands:** `campaigns_list`, `campaigns_save`, `campaigns_status`, `workbench_stats`, `risk_rules_list`, `risk_rules_save`, `qa_templates_list`, `qa_templates_save`, `call_time_save`。

### Task 3: 前端 `/consult-v2/workbench/outbound`（外呼任务分组树 + 创建任务向导）& `/workbench/stat`（5 Tab + 14 状态矩阵）
- **Tests:** `web/tests/ccgpt-s2-ui.test.mjs`（14 状态矩阵行构造、时间粒度切换、创建任务向导校验）。

### Task 4: 前端 `/workbench/settings`（大模型质检模板/打分/呼叫时间）、`/workbench/risk`、`/workbench/redial`、`/workbench/blacklist`、`/workbench/push`、`/workbench/records`（复用 `/calls` 能力）
- 跑完全量 Python + 桥 + Node + lint + build + standalone 同步 + 三项卫生检查，输出 `docs/reports/2026-12-24-ccgpt-s2-delivery.md`。
