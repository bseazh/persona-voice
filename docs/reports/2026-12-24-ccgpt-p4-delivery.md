# CCGPT P4 收官交付报告

- **日期**：2026-12-24
- **独立 Worktree**：`/Users/Apple/Documents/Project/persona-voice-p4-crm-shell`
- **分支**：`feat/ccgpt-p4-crm-and-shell`（基于 `main@bb9596d` + P4 计划 commit `7f77788`）
- **安全红线**：未修改主目录 `/Users/Apple/Documents/Project/persona-voice`，未合并/推送 `main`，未向任何号码发起真机拨号。

## 一、交付内容总览

### Task 1 · SQLite 5 张表 + `CrmStore`（`20f9d83`）
- 复用现有 `services/task/runtime/checkpointer.py` 新增 5 张表：`crm_leads`、`crm_blacklist`、`redial_jobs`、`outreach_logs`、`kb_candidates`（P1/P2/P3 既有 9 张表零改动，每个 `CREATE TABLE` 均以 `);` 闭合）。
- 新增 `services/delivery/crm_store.py`：`normalize_phone`、`CrmStore`（公海导入去重、黑名单增删查、A–F 质检结果回写且保留历史备注、KB 候选池人工审核发布、空库安全降级 KPI 汇总）。

### Task 2 · D 级定时重呼调度器（`92d2bc3`）
- 新增 `services/delivery/redial_scheduler.py`：`RedialPolicy(max_retries=3, delay_minutes=120, quiet_start_hour=21, quiet_end_hour=9, dry_run=True)` 与 `RedialScheduler`。
- 仅 `grade="D"` 创建任务；`21:00–09:00` 静默时段自动顺延至 `>= 09:00`；黑名单三道硬拦截（导入 `blocked`、入队拒建、`claim_due_jobs` 复检剔除）；默认 `dry_run=True`。

### Task 3 · 企微/短信/Webhook 通知 Adapter + 4 策略转人工路由器（`6853674`）
- 新增 `services/delivery/outreach_adapters.py`：`WebhookNotifier` / `WeComNotifier` / `SmsSender` Protocol + Mock 默认实现 + `OutreachDispatcher`（异常隔离并落 `outreach_logs`）。
- 新增 `services/delivery/handoff_router.py`：`AgentSeat`、`HandoffRouter`（支持 `fixed` / `queue` / `round_robin` / `idle` 与生效时间窗）。

### Task 4 · Python Bridge + REST API（`aed9ba9`）
- `web/lib/inquiry-v2/python_bridge/driver.py` 注册 8 条命令：`crm_list`、`crm_import`、`crm_blacklist_toggle`、`redial_list`、`outreach_send_test`、`kb_candidates_list`、`kb_candidate_review`、`dashboard_kpi`。
- `web/lib/inquiry-v2/driver-client.ts` 新增对应类型与封装。
- 新增 `web/app/api/inquiry-v2/crm/route.ts`。

### Task 5 · 共享 `80px` 侧栏壳子 `ConsoleShell` + 新首页 `/consult-v2/home`（`60d05ea`）
- 新增 `web/lib/inquiry-v2/crm-helpers.ts`（7 项侧栏导航、9 张 KPI 卡与空库降级、CSV 解析与手机号规范化、筛选 query 与 KB 审核 payload）。
- 新增 `web/app/consult-v2/console-shell.module.css` / `console-shell.tsx`（严格遵循 `docs/design/ccgpt-design-system.md` 的 `--pv-*` Token，绝不改 `globals.css`）。
- 新增 `web/app/consult-v2/home/home.module.css` / `page.tsx`（Hero + 渐变关键词 + 呼出/呼入胶囊切换 + 9 张 A–F KPI 横滑卡 + 一句话需求输入卡），保留原有 `/consult-v2/page.tsx` 完好无损。

### Task 6 · `/consult-v2/crm` 4 Tab 页 + 全站导航串联（`e96098d`）
- 新增 `web/app/consult-v2/crm/crm.module.css` / `page.tsx`（`公海线索`、`定时重呼队列`、`触达日志`、`知识库候选审核`）。
- 将 `/consult-v2/eval`、`/consult-v2/skills` 接入 `ConsoleShell`。
- 在 `/consult-v2/calls`、`/consult-v2/phone` 顶栏补齐 `首页` / `技能市场` / `公海触达` / `对比质检` 导航链接，保持内部布局零破坏。

## 二、TDD RED → GREEN 证据与全量门禁结果

| 检查项 | 结果 |
|---|---|
| Task 1 (`test_ccgpt_p4_crm_and_redial.py`) | RED: `ModuleNotFoundError: services.delivery.crm_store` → GREEN: `Ran 5 tests in 0.039s OK` |
| Task 2 (`test_ccgpt_p4_crm_and_redial.py`) | RED: `ModuleNotFoundError: services.delivery.redial_scheduler` → GREEN: `Ran 9 tests in 0.069s OK` |
| Task 3 (`test_ccgpt_p4_outreach_and_handoff.py`) | RED: `ModuleNotFoundError: services.delivery.handoff_router` → GREEN: `Ran 3 tests in 0.017s OK` |
| Task 4 (`test_driver_crm.py`) | RED: 3 failures (exit code 2, unregistered commands) → GREEN: `Ran 3 tests in 1.696s OK` |
| Task 5 (`web/tests/ccgpt-crm-ui.test.mjs`) | RED: `ERR_MODULE_NOT_FOUND: crm-helpers.ts` → GREEN: `4/4 pass` |
| `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q` | `Ran 815 tests in 6.064s` / `OK (skipped=5)` |
| `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q` | `Ran 904 tests in 21.240s` / `OK (skipped=12)` |
| `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q` | `Ran 49 tests in 6.834s` / `OK` |
| `node --test web/tests/*.test.mjs` | `tests 76` / `pass 76` / `fail 0` |
| `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static` | `0 errors`（4 warnings，其中 `eval/page.tsx` 的 `Link` 未用属于替换侧栏后的可忽略 warning），构建与静态资源同步成功 |
| `scripts/check_repo.py test-hygiene` | `[OK] 测试里没有读源码做断言的写法（豁免 0 个旧文件）` |
| `scripts/check_repo.py map --check` | `[OK] docs/current/REPO_MAP.md 是最新的` |
| `scripts/check-doc-paths.py` | `[OK] all documented paths exist` |

## 三、备注
- `tests/inquiry/test_checkpointer.py` 的表集合断言已同步更新包含 P4 新增的 5 张表（总计 14 张表）。
- `docs/current/REPO_MAP.md` 与 `docs/ARCHITECTURE_INDEX.md` 已同步更新。
