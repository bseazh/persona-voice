# CCGPT S4：CRM 完整升级（公海高级筛选 / 线索阶段推进 / 数据中心漏斗）TDD 计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task after S3 is merged into `main`.

**Goal:** 在 P4 已有基础 CRM 表（`crm_leads` / `crm_blacklist` / `redial_jobs` / `outreach_logs` / `kb_candidates`）之上，1:1 补齐 CCGPT 完整 CRM 三大页面与后端能力：
1. **数据公海（`/consult-v2/crm/pool`）**：高级筛选（`包含 / 不包含` 逻辑、预设筛选、保存筛选条件、排重检测、批量分配/批量推入外呼任务、自动分配规则）。
2. **客户管理（`/consult-v2/crm/leads`）**：`我的线索` / `签约客户` 双视图 + 左侧客户分组树 + 销售阶段推进（`公海 → 跟进中 → 已报价 → 签约 → 退回公海`）+ 跟进记录时间线。
3. **数据中心（`/consult-v2/crm/report`）**：3 Tab（`数据看板 / 业务排名 / 客户画像`），含 **8 项业务简报指标**、**业务预警**（待跟进/预计成交/即将掉保）、**销售漏斗**与业绩目标进度条。

**Architecture:** 复用 SQLite `checkpointer.py` 平滑扩展 `crm_leads`（兼容旧表自动 `ALTER TABLE ADD COLUMN` 补 `stage`, `owner`, `follow_status`, `group_id`, `region`, `carrier`, `industry`）并新增 `crm_saved_filters` 与 `crm_follow_logs` 两张表；保持 P4 全部单测 100% 绿灯。

**Tech Stack:** Python 3.11+、Pydantic v2、SQLite、Next.js 15、TypeScript、CSS Modules、Node test runner。

**Spec:** `docs/superpowers/plans/2026-12-24-ccgpt-fullstack-v3-roadmap.md`

## Global Constraints

1. 旧 SQLite 数据库升级必须幂等安全（自动检测缺列再 `ALTER TABLE`，不丢任何既有线索数据）。
2. `包含 / 不包含` 高级筛选必须使用参数化 SQL，严禁字符串拼接造成 SQL 注入。
3. 数据中心空库状态下 8 项简报、预警与漏斗转化率全部安全返回 `0` / `0%`，零除零异常与零 `NaN`。

## Review Focus

1. **包含 vs 不包含组合筛选**：筛选「包含标签=现货 且 不包含意向=E/F」必须精确过滤，且保存为命名筛选器后可一键回放。
2. **阶段合法流转与审计**：每条线索从 `pool` → `following` → `signed` 或 `return_to_pool` 都必须写入 `crm_follow_logs`，支持按线索查看完整跟进记录。
3. **批量推入外呼任务**：从公海勾选中 N 条线索一键推入 S2 的 `campaign` 时，必须自动过滤黑名单号码并返回 `{added, skipped_blacklist}`。

---

## Tasks（RED → GREEN → Commit）

### Task 1: SQLite 幂等迁移 + `CrmStore` 高级筛选 / 阶段推进 / 8 指标数据中心聚合
- **Tests:** `tests/inquiry/test_ccgpt_s4_crm_upgrade.py`
- **TDD Contract:**
  - `test_migrate_legacy_crm_leads_table_preserves_existing_rows`
  - `test_advanced_filter_include_and_exclude_with_saved_filter_roundtrip`
  - `test_lead_stage_transition_writes_follow_log_and_updates_funnel_counts`
  - `test_crm_report_empty_db_returns_zero_funnel_without_div_by_zero`
  - `test_batch_push_leads_to_campaign_skips_blacklist`

### Task 2: Python Bridge + REST API 扩展（`/api/inquiry-v2/crm` 新增 `filter_save`, `stage_update`, `follow_logs`, `report`, `push_to_campaign`）
- **Tests:** `web/lib/inquiry-v2/python_bridge/tests/test_driver_crm.py`（追加 S4 用例）

### Task 3: 前端 `/consult-v2/crm/pool`（高级筛选 + 排重 + 批量推任务）& `/consult-v2/crm/leads`（我的线索/签约客户 + 阶段抽屉）
- **Tests:** `web/tests/ccgpt-s4-ui.test.mjs`

### Task 4: 前端 `/consult-v2/crm/report`（业务简报 8 指标 + 预警 + SVG 销售漏斗 + 业绩进度条）
- 跑完全量 Python + 桥 + Node + lint + build + standalone 同步 + 三项卫生检查，输出 `docs/reports/2026-12-24-ccgpt-s4-delivery.md`。
