# CCGPT P4 收官：CRM 公海 + 触达闭环 + 统一 80px 侧栏壳子与新首页 TDD 详尽实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task. Strictly follow `superpowers:test-driven-development` (RED → GREEN → REFACTOR) and `superpowers:systematic-debugging`. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 完成 CCGPT 3.0 全四层对齐的最后一环：
1. **后端运营闭环**：CRM 数据公海（去重/黑名单/A–F 回写）、D 级定时重呼调度器（静默时段 + 黑名单 + `dry_run=True` 安全闸门）、企微/短信/Webhook 异步通知 Adapter（Mock 默认）、4 策略转人工坐席路由器、知识库改进候选审核池。
2. **统一前端产品壳子**：严格按 `docs/design/ccgpt-design-system.md` 构建共享 **`80px` 折叠侧栏壳子（`ConsoleShell`）**、全新轻盈首页 **`/consult-v2/home`**（Hero + 呼出/呼入切换 + 9 张 A–F KPI 横滑卡 + 一句话需求输入卡）、**`/consult-v2/crm`** 4 Tab 管理页，并把 P3 `/consult-v2/eval`、P2 `/consult-v2/skills`、`/consult-v2/calls`、`/consult-v2/phone` 统一挂进侧栏形成完整一体化工作台。

**Architecture:** 复用现有 SQLite `services/task/runtime/checkpointer.py` 新增 `crm_leads`、`crm_blacklist`、`redial_jobs`、`outreach_logs`、`kb_candidates` 五张表（不动 P1/P2/P3 既有表）；第三方通道（企微/短信/Webhook）一律走 Protocol Adapter + Mock 默认驱动，填环境变量即可切换真通道；前端全部通过 CSS Modules 使用 `--pv-*` Token，绝不修改 `globals.css`，保留现有 `/consult-v2/page.tsx` 旧任务页不被破坏。

**Tech Stack:** Python 3.11+、unittest、Pydantic v2、SQLite、Next.js 15 standalone、TypeScript、CSS Modules、Node test runner。

**Spec:**
- 总路线图：`docs/superpowers/plans/2026-12-24-ccgpt-full-alignment-roadmap.md`
- 视觉设计规范：`docs/design/ccgpt-design-system.md`
- 前置基线：`main@bb9596d`（已合并 Phase 0 + P3 + P1 + P2，892 Python + 46 桥 + 72 Node 全绿）

## Global Constraints

1. **存储单一来源**：复用 SQLite `services/task/runtime/checkpointer.py` 加表（5 张新表，不动 `inquiry_tasks`/`supplier_sessions`/`task_revisions`/`qa_reports`/`eval_runs`/`supplier_memories`/`skill_groups`/`skill_items`/`plugin_configs`）。
2. **外呼安全红线**：定时重呼调度器默认 `dry_run=True`；黑名单号码在导入、入队、重呼调度三个阶段一律硬拦截；未经用户明确授权绝不拨打任何真实电话。
3. **第三方通道零依赖离线可测**：企微/短信/Webhook 默认走 Mock Adapter 并落 `outreach_logs`，无 Key 时 100% 跑通所有单测与网页演示，失败异常隔离不中断调用方。
4. **UI 设计系统与不破旧原则**：`ConsoleShell`、`home`、`crm` 严格遵循 `docs/design/ccgpt-design-system.md` 的 `--pv-*` Token（CSS Modules 局部作用域，绝不改 `globals.css`）；保留现有 `/consult-v2/page.tsx` 旧表单功能完好无损。
5. **测试卫生与发布红线**：严格 RED → GREEN → REFACTOR；禁止切源码式测试；改 `web/` 必跑 `lint` + `build` + 同步 `.next/standalone/.next/static`；严禁推 `main`。

## Review Focus

1. **重复导入与手机号规范化**：`"+86 138-0000-0000"` 与 `"13800000000"` 导入 CRM 公海必须识别为同一号码，去重且保留已有备注与 A–F 意向。
2. **黑名单三道硬防线**：黑名单号码在 `import_leads` 时记 `blocked`、在 `schedule_from_qa(grade="D")` 时绝不创建 `redial_jobs`、在 `claim_due_jobs` 再次复检剔除。
3. **静默时段顺延**：晚上 `22:30` 或凌晨 `07:15` 触发的 D 级重呼任务必须顺延至最近可呼窗口 `09:00` 之后，绝不能半夜拨号。
4. **KB 候选防污染**：未人工点击 `approve` 的候选问题绝不能出现在 `list_published_kb()` 返回结果中。
5. **通知隔离与首页空数据降级**：某个通知 Adapter 抛异常时其余渠道仍正常执行并落库；首页 KPI 在数据库空表时全部安全显示 `0` / `--`，绝不出现 `NaN` 或白屏报错。

---

## File Structure

- Modify: `services/task/runtime/checkpointer.py` — 新增 `crm_leads`、`crm_blacklist`、`redial_jobs`、`outreach_logs`、`kb_candidates` 五张表及 CRUD。
- Create: `services/delivery/crm_store.py` — `normalize_phone`、`CrmStore`（公海导入去重、黑名单、A–F 质检回写、多维筛选、KB 候选池审核）。
- Create: `services/delivery/redial_scheduler.py` — `RedialPolicy`、`RedialScheduler`（D 级调度、静默时段顺延、重试上限、黑名单硬拦截、`dry_run` 闸门）。
- Create: `services/delivery/outreach_adapters.py` — `WebhookNotifier`、`WeComNotifier`、`SmsSender` Protocol + Mock 默认实现 + `OutreachDispatcher`（异常隔离与落库）。
- Create: `services/delivery/handoff_router.py` — 4 策略转人工坐席路由器（`fixed` / `queue` / `round_robin` / `idle` + 生效时间窗）。
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py` — 注册 `crm_list`, `crm_import`, `crm_blacklist_toggle`, `redial_list`, `outreach_send_test`, `kb_candidates_list`, `kb_candidate_review`, `dashboard_kpi`。
- Modify: `web/lib/inquiry-v2/driver-client.ts` & `web/lib/inquiry-v2/types.ts` — 类型化封装。
- Create: `web/app/api/inquiry-v2/crm/route.ts` — CRM/重呼/触达/KB 候选/首页 KPI REST API。
- Create: `web/lib/inquiry-v2/crm-helpers.ts` — 纯函数（CSV 解析与手机号规范化、筛选 query 构造、KPI 卡片数组塑形、侧栏导航配置）。
- Create: `web/app/consult-v2/console-shell.module.css` & `web/app/consult-v2/console-shell.tsx` — 共享 `80px` 折叠侧栏壳子（严格遵循 `ccgpt-design-system.md`）。
- Create: `web/app/consult-v2/home/home.module.css` & `web/app/consult-v2/home/page.tsx` — CCGPT 风格轻盈新首页（Hero + 呼出/呼入切换 + 9 张 A–F KPI 横滑卡 + 一句话需求输入卡）。
- Create: `web/app/consult-v2/crm/crm.module.css` & `web/app/consult-v2/crm/page.tsx` — 4 Tab 运营闭环页（`公海线索`、`定时重呼队列`、`触达日志`、`知识库候选审核`）。
- Modify: `web/app/consult-v2/eval/page.tsx`、`web/app/consult-v2/skills/page.tsx` — 接入 `ConsoleShell` 共享侧栏壳子。
- Modify: `web/app/consult-v2/calls/page.tsx`、`web/app/consult-v2/phone/page.tsx` — 仅在顶栏补齐一致的导航链接（保持内部既有布局零破坏）。
- Test: `tests/inquiry/test_ccgpt_p4_crm_and_redial.py`、`tests/inquiry/test_ccgpt_p4_outreach_and_handoff.py`、`web/lib/inquiry-v2/python_bridge/tests/test_driver_crm.py`、`web/tests/ccgpt-crm-ui.test.mjs`。

---

### Task 1: SQLite 5 张表 + `CrmStore`（公海去重/黑名单/A–F 回写/KB 候选池）

**Files:**
- Modify: `services/task/runtime/checkpointer.py`
- Create: `services/delivery/crm_store.py`
- Test: `tests/inquiry/test_ccgpt_p4_crm_and_redial.py`

**Interfaces:**
- Produces: `normalize_phone(raw: str) -> str`
- Produces: `CrmStore.import_leads(rows: list[dict]) -> ImportResult(inserted, deduped, blocked)`
- Produces: `CrmStore.apply_qa_result(phone: str, *, grade: str, tags: list[str], reason_summary: str, extracted_fields: dict | None = None) -> dict`
- Produces: `CrmStore.add_kb_candidate(question: str, *, session_id: str = "", answer_draft: str = "") -> dict`
- Produces: `CrmStore.review_kb_candidate(candidate_id: str, action: Literal["approve", "reject"]) -> dict`
- Produces: `CrmStore.list_published_kb() -> list[dict]`
- Produces: `CrmStore.compute_dashboard_kpis(*, direction: Literal["outbound", "inbound"] = "outbound") -> dict`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败测试 `tests/inquiry/test_ccgpt_p4_crm_and_redial.py`**
  - `test_normalize_phone_strips_country_code_spaces_and_dashes`
  - `test_import_leads_dedups_and_blocks_blacklist`（导入 `"+86 138-0000-0000"` + `"13800000000"` + 黑名单号 → `inserted==1`, `deduped==1`, `blocked==1`）
  - `test_apply_qa_result_preserves_existing_notes_and_updates_grade`
  - `test_kb_candidate_hidden_until_approved_and_rejected_never_published`
  - `test_dashboard_kpis_empty_db_returns_zero_counts_for_a_to_f`
- [ ] **Step 2: 跑测试确认 RED**
- [ ] **Step 3: 实现 5 张表 DDL（确保每个 `CREATE TABLE` 完整闭合 `);`）与 `CrmStore`。**
- [ ] **Step 4: 跑测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(crm): add lead pool dedup, blacklist, QA writeback, and KB candidate review store"`

---

### Task 2: D 级定时重呼调度器（静默时段 + 黑名单 + `dry_run` 闸门）

**Files:**
- Create: `services/delivery/redial_scheduler.py`
- Test: `tests/inquiry/test_ccgpt_p4_crm_and_redial.py`

**Interfaces:**
- Produces: `RedialPolicy(max_retries=3, delay_minutes=120, quiet_start_hour=21, quiet_end_hour=9, dry_run=True)`
- Produces: `RedialScheduler.schedule_from_qa(phone: str, grade: str, *, now: datetime) -> RedialJob | None`
- Produces: `RedialScheduler.claim_due_jobs(now: datetime) -> list[RedialJob]`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 追加失败测试**
  - `test_redial_only_schedules_for_grade_d`（`A/B/C/E/F` 返回 `None`；`D` 返回 `status="scheduled"`, `dry_run=True`）
  - `test_redial_defers_quiet_hours_to_next_morning_09_00`（`22:30` 与 `07:15` 均顺延至当日/次日 `>= 09:00`）
  - `test_redial_blocks_blacklisted_and_max_retries_exceeded`
  - `test_claim_due_jobs_rechecks_blacklist_at_claim_time`
- [ ] **Step 2: 跑测试确认 RED**
- [ ] **Step 3: 实现 `RedialScheduler`。**
- [ ] **Step 4: 跑测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(redial): add D-grade scheduled redialer with quiet hours and blacklist guard"`

---

### Task 3: 企微 / 短信 / Webhook 通知 Adapter + 4 策略转人工路由器

**Files:**
- Create: `services/delivery/outreach_adapters.py`
- Create: `services/delivery/handoff_router.py`
- Test: `tests/inquiry/test_ccgpt_p4_outreach_and_handoff.py`

**Interfaces:**
- Produces: `OutreachDispatcher.dispatch(event: Literal["A_intent", "B_intent", "call_finished", "hangup_sms"], payload: dict) -> list[DispatchRecord]`
- Produces: `HandoffRouter.select_agent(agents: list[AgentSeat], *, strategy: Literal["fixed", "queue", "round_robin", "idle"], now: datetime) -> AgentSeat | None`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败测试 `tests/inquiry/test_ccgpt_p4_outreach_and_handoff.py`**
  - `test_outreach_dispatcher_mock_logs_and_isolates_failing_adapter`（注入抛 `RuntimeError` 的适配器 → 失败记录 `status="failed"`，其余适配器仍 `status="ok"`，不抛异常）
  - `test_handoff_router_fixed_queue_round_robin_idle`（精确断言 4 种策略各自挑中预期坐席）
  - `test_handoff_router_returns_none_outside_active_window`
- [ ] **Step 2: 跑测试确认 RED**
- [ ] **Step 3: 实现 `outreach_adapters.py` 与 `handoff_router.py`。**
- [ ] **Step 4: 跑测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(outreach): add pluggable WeCom/SMS/Webhook adapters and 4-strategy handoff router"`

---

### Task 4: Python Bridge + REST API（`/api/inquiry-v2/crm`）

**Files:**
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py`
- Modify: `web/lib/inquiry-v2/driver-client.ts` & `web/lib/inquiry-v2/types.ts`
- Create: `web/app/api/inquiry-v2/crm/route.ts`
- Test: `web/lib/inquiry-v2/python_bridge/tests/test_driver_crm.py`

**Interfaces:**
- Bridge 命令：`crm_list`, `crm_import`, `crm_blacklist_toggle`, `redial_list`, `outreach_send_test`, `kb_candidates_list`, `kb_candidate_review`, `dashboard_kpi`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败测试 `test_driver_crm.py`**（覆盖导入去重、黑名单切换、重呼列表、Mock 触达测试、KB 审核、首页 KPI 空库返回）。
- [ ] **Step 2: 跑 bridge 测试确认 RED**
- [ ] **Step 3: 实现 bridge 分发、`driver-client.ts` 与 `web/app/api/inquiry-v2/crm/route.ts`。**
- [ ] **Step 4: 跑 bridge 测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(bridge): expose CRM, redial, outreach, KB review, and dashboard KPI APIs"`

---

### Task 5: 共享 `80px` 折叠侧栏壳子 `ConsoleShell` + 全新轻盈首页 `/consult-v2/home`

**Files:**
- Create: `web/lib/inquiry-v2/crm-helpers.ts`
- Create: `web/app/consult-v2/console-shell.module.css` & `web/app/consult-v2/console-shell.tsx`
- Create: `web/app/consult-v2/home/home.module.css` & `web/app/consult-v2/home/page.tsx`
- Test: `web/tests/ccgpt-crm-ui.test.mjs`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败 Node 测试 `web/tests/ccgpt-crm-ui.test.mjs`**
  - `buildConsoleNavItems`：包含 `首页 /consult-v2/home`、`任务台 /consult-v2`、`电话测试 /consult-v2/phone`、`通话记录 /consult-v2/calls`、`对比质检 /consult-v2/eval`、`技能市场 /consult-v2/skills`、`公海触达 /consult-v2/crm` 共 7 项
  - `buildDashboardKpiCards`：返回 9 张 KPI 卡（`总接通`、`平均通话时长`、`在岗数量`、`A级意向`–`F级意向`），空数据安全显示 `0` / `--` 无 `NaN`
  - `parseLeadsCsv`：解析并规范化手机号、过滤空行
  - `buildCrmFilterQuery` / `buildKbReviewPayload`
- [ ] **Step 2: 跑 Node 测试确认 RED**
- [ ] **Step 3: 实现 `ConsoleShell`（严格按 `ccgpt-design-system.md`：`80px` `#EBEBEB` 折叠轨、`#FFFFFF` 激活卡、`32px` 顶栏）与 `/consult-v2/home`（Hero + 渐变高亮 + `呼出 / 呼入` 单选胶囊 + 9 张 `170×148` KPI 横滑卡 + 一句话需求输入卡）。**
- [ ] **Step 4: 跑 Node 测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(web): add shared 80px ConsoleShell and CCGPT-styled /consult-v2/home dashboard"`

---

### Task 6: `/consult-v2/crm` 4 Tab 页 + 串连全站侧栏导航 + 全量门禁收官

**Files:**
- Create: `web/app/consult-v2/crm/crm.module.css` & `web/app/consult-v2/crm/page.tsx`
- Modify: `web/app/consult-v2/eval/page.tsx`、`web/app/consult-v2/skills/page.tsx`（接入 `ConsoleShell`）
- Modify: `web/app/consult-v2/calls/page.tsx`、`web/app/consult-v2/phone/page.tsx`（补齐统一导航链接，不动现有内部布局）

- [ ] **Step 1: 实现 `/consult-v2/crm/page.tsx`（4 个 Tab：`公海线索`、`定时重呼队列`、`触达日志（企微/短信/Webhook）`、`知识库候选审核`）。**
- [ ] **Step 2: 把 `eval`、`skills` 接入 `ConsoleShell`，并在 `calls`、`phone` 导航条补齐 `首页` / `公海触达` / `技能市场` / `对比质检` 链接。**
- [ ] **Step 3: 跑全量门禁：**
  - `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
  - `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`
  - `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q`
  - `node --test web/tests/*.test.mjs`
  - `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static`
  - `.venv-agent/bin/python scripts/check_repo.py test-hygiene`
  - `.venv-agent/bin/python scripts/check_repo.py map`（更新 `docs/ARCHITECTURE_INDEX.md` 并确认 `map --check` 通过）
  - `.venv-agent/bin/python scripts/check-doc-paths.py`
- [ ] **Step 4: 输出 `docs/reports/2026-12-24-ccgpt-p4-delivery.md` 并 `git push -u origin feat/ccgpt-p4-crm-and-shell`（绝不推 `main`、绝不拨号）。**
