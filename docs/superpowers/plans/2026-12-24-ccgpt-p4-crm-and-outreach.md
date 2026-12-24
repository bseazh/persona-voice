# CCGPT P4：CRM 公海 + 定时重呼 + 企微/短信触达闭环 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 完成云蝠智能 CCGPT 3.0 的外围运营与客户闭环：以 **「Adapter 接口 + 本地 SQLite/PG + Mock 驱动」** 方式落地 **CRM 数据公海**、**D 级忙线定时重呼调度器**、**企微/短信/Webhook 异步通知**、**4 策略转人工队列**、**知识库改进候选池**，以及 Next.js 管理页（`/consult-v2/crm`）。

**Architecture:** 所有第三方通道（企微机器人/服务号、挂机短信、真实 SIP 转人工）全部定义统一 Protocol Adapter，默认装配 `Mock*Adapter` 并记录完整审计流水到 SQLite（复用 `services/task/runtime/checkpointer.py` 加表）；填入对应环境变量即可零改代码切换真通道。定时重呼严格遵守静默时段、黑名单与最大重试次数限制，绝不自动外呼未授权陌生号码。

**Tech Stack:** Python 3.11+、Pydantic v2、SQLite、Next.js 15、TypeScript、Node test runner。

**Spec:** `docs/superpowers/plans/2026-12-24-ccgpt-full-alignment-roadmap.md`

## Global Constraints

- 默认全部走 Mock Adapter + 本地落库，无第三方 Key 100% 跑通所有测试和演示。
- 定时重呼调度器默认开启 `dry_run=True` 安全闸门，未经用户明确授权与白名单放行绝不真实发起外呼。
- 遵循黑名单优先原则：黑名单号码在导入、入队、重呼调度三个阶段一律拦截。
- 复用现有 SQLite `services/task/runtime/checkpointer.py` 与 PG `web/lib/consultation.ts`，不新建第三套数据库。
- 改 `web/` 必须同步 `.next/standalone/.next/static`。

## Review Focus

- 重复导入同一手机号到 CRM 公海时必须按规范化手机号去重，不丢历史跟进备注与 A–F 意向。
- 黑名单号码即使被质检为 D 级忙线，定时重呼调度器也绝不能为其创建重呼任务。
- 超过静默时段（如 21:00–09:00）的重呼任务必须自动顺延到次日可呼窗口，不能半夜拨号。
- 企微/短信/Webhook 发送失败必须重试上限后记录失败状态，绝不抛出未捕获异常影响通话收尾。
- 知识库改进候选池里的问题未经人工点击「审核发布」，绝不能直接污染线上 RAG 知识库。

---

## File Structure

- Create: `services/delivery/crm_store.py` — CRM 公海（线索 CRUD、手机号规范化去重、A–F 意向与自定义字段回写、黑名单、多维筛选）+ 知识库改进候选池。
- Create: `services/delivery/redial_scheduler.py` — D 级定时重呼调度器（重试上限、退避间隔、静默时段顺延、黑名单硬拦截、`dry_run` 安全闸门）。
- Create: `services/delivery/outreach_adapters.py` — 统一 Adapter：`WebhookNotifier`、`WeComNotifier`、`SmsSender`（含挂机短信模板渲染），默认 Mock 实现 + env 切换真 HTTP。
- Create: `services/delivery/handoff_router.py` — 4 策略转人工坐席路由器（`fixed` 固定顺序 / `queue` 排队顺序 / `round_robin` 平均 / `idle` 空闲时间 + 生效时间窗）。
- Modify: `services/task/runtime/checkpointer.py` — 新增 `crm_leads`、`crm_blacklist`、`redial_jobs`、`outreach_logs`、`kb_candidates` 五张表。
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py` — 暴露 `crm_list`, `crm_import`, `crm_blacklist_toggle`, `redial_list`, `outreach_send_test`, `kb_candidates_list`, `kb_candidate_review`。
- Create: `web/app/api/inquiry-v2/crm/route.ts` & `web/app/consult-v2/crm/page.tsx` — CRM 公海、重呼队列、触达日志与 KB 候选池审核工作台。
- Test: `tests/inquiry/test_ccgpt_p4_crm_and_redial.py`、`tests/inquiry/test_ccgpt_p4_outreach_and_handoff.py`、`web/tests/ccgpt-crm-ui.test.mjs`。

---

### Task 1: CRM 公海、黑名单与知识库改进候选池

**Files:**
- Create: `services/delivery/crm_store.py`
- Modify: `services/task/runtime/checkpointer.py`
- Test: `tests/inquiry/test_ccgpt_p4_crm_and_redial.py`

**Interfaces:**
- Produces: `CrmStore.import_leads(rows) -> ImportResult(inserted, deduped, blocked)`
- Produces: `CrmStore.apply_qa_result(phone, qa_report) -> None`（回写 A–F 意向、标签、原因与抽取字段）
- Produces: `CrmStore.add_kb_candidate(question, session_id) -> None` / `review_kb_candidate(candidate_id, action: Literal["approve", "reject"]) -> None`

- [ ] **Step 1: Write failing tests** covering 手机号去重保留历史、黑名单拦截、A–F 回写、KB 候选未审核前不进入 `list_published_kb()`。
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Implement SQLite tables and `CrmStore`.**
- [ ] **Step 4: Run test to verify pass.**
- [ ] **Step 5: Commit**
  `git commit -m "feat(crm): add lead pool dedup, blacklist, QA writeback, and KB candidate review store"`

---

### Task 2: D 级定时重呼调度器（静默时段 + 黑名单 + `dry_run` 闸门）

**Files:**
- Create: `services/delivery/redial_scheduler.py`
- Test: `tests/inquiry/test_ccgpt_p4_crm_and_redial.py`

**Interfaces:**
- Produces: `RedialPolicy(max_retries=3, delay_minutes=120, quiet_start_hour=21, quiet_end_hour=9, dry_run=True)`
- Produces: `RedialScheduler.schedule_from_qa(phone, grade, *, now) -> RedialJob | None`
- Produces: `RedialScheduler.claim_due_jobs(now) -> list[RedialJob]`

- [ ] **Step 1: Write failing tests**:
  - `grade == "D"` 创建重呼任务；`grade in ("A", "C", "E", "F")` 不创建；
  - 黑名单号码和已达 `max_retries` 号码不创建；
  - 夜间 22:00 触发自动顺延到次日 09:00 之后。
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Implement `RedialScheduler`.**
- [ ] **Step 4: Run test to verify pass.**
- [ ] **Step 5: Commit**
  `git commit -m "feat(redial): add D-grade scheduled redialer with quiet hours and blacklist guard"`

---

### Task 3: 企微 / 短信 / Webhook 通知 Adapter + 4 策略转人工路由器

**Files:**
- Create: `services/delivery/outreach_adapters.py`
- Create: `services/delivery/handoff_router.py`
- Test: `tests/inquiry/test_ccgpt_p4_outreach_and_handoff.py`

**Interfaces:**
- Produces: `OutreachDispatcher.dispatch(event: Literal["A_intent", "B_intent", "call_finished", "hangup_sms"], payload) -> list[DispatchRecord]`（默认 Mock 落 `outreach_logs` 表，零异常隔离）
- Produces: `HandoffRouter.select_agent(agents: list[AgentSeat], *, strategy: Literal["fixed", "queue", "round_robin", "idle"], now) -> AgentSeat | None`

- [ ] **Step 1: Write failing tests**:
  - Mock 通知器成功写日志；注入抛异常 Adapter 时不中断其他通知器与主流程；
  - 4 种转人工路由策略（`fixed` / `queue` / `round_robin` / `idle`）在生效时间窗内外分别返回正确坐席或 `None`。
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Implement `outreach_adapters.py` and `handoff_router.py`.**
- [ ] **Step 4: Run test to verify pass.**
- [ ] **Step 5: Commit**
  `git commit -m "feat(outreach): add pluggable WeCom/SMS/Webhook adapters and 4-strategy handoff router"`

---

### Task 4: Python Bridge + Next.js `/consult-v2/crm` 运营闭环页

**Files:**
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py`
- Create: `web/app/api/inquiry-v2/crm/route.ts`
- Create: `web/app/consult-v2/crm/page.tsx`
- Test: `web/tests/ccgpt-crm-ui.test.mjs`

**Interfaces:**
- Consumes: Task 1–3 via Bridge (`crm_list`, `crm_import`, `crm_blacklist_toggle`, `redial_list`, `outreach_send_test`, `kb_candidates_list`, `kb_candidate_review`)
- Produces: `/consult-v2/crm` 页面，含 4 个 Tab：`公海线索`、`定时重呼队列`、`触达日志（企微/短信/Webhook）`、`知识库候选审核`。

- [ ] **Step 1: Write failing Node tests** validating CRM filter query builder, CSV import normalization, and KB review action payload.
- [ ] **Step 2: Run Node test to verify failure.**
- [ ] **Step 3: Implement bridge handlers, API route, and `/consult-v2/crm/page.tsx`.**
- [ ] **Step 4: Run full repo gates:**
  - `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`
  - `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q`
  - `node --test web/tests/*.test.mjs && (cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static)`
  - `.venv-agent/bin/python scripts/check_repo.py test-hygiene && .venv-agent/bin/python scripts/check_repo.py map && .venv-agent/bin/python scripts/check-doc-paths.py`
- [ ] **Step 5: Update `docs/ARCHITECTURE_INDEX.md` and commit.**
  `git commit -m "feat(web): add /consult-v2/crm lead pool, redial queue, outreach logs, and KB review UI"`
