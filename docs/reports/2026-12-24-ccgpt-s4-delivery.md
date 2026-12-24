# CCGPT 3.0 1:1 全栈复刻 · Sprint 4 交付报告

- **日期**：2026-12-24
- **独立 Worktree**：`/Users/Apple/Documents/Project/persona-voice-ccgpt-s4`
- **分支**：`feat/ccgpt-s4-crm-upgrade`（基于 `main@568c51d`）
- **安全红线**：未修改主目录 `/Users/Apple/Documents/Project/persona-voice`，未合并/推送 `main`，未向任何电话号码发起真机拨号。

## 一、交付内容总览

### Task 1 · SQLite 幂等迁移 + `CrmStore` 扩展（`f610fed`）
- 在 `services/task/runtime/checkpointer.py` 对旧版 `crm_leads` 实现幂等列迁移（自动检测缺列再 `ALTER TABLE ADD COLUMN` 补 `stage`/`owner`/`follow_status`/`group_id`/`region`/`carrier`/`industry`，绝不丢既有数据），并新增 `crm_saved_filters` 与 `crm_follow_logs` 两张表（既有 25 张表零破坏，同步更新 `tests/inquiry/test_checkpointer.py`）。
- 在 `services/delivery/crm_store.py` 扩展：
  - `filter_leads` / `save_filter` / `list_filters` / `run_saved_filter`：基于字段白名单 + 参数化 SQL 的 `包含 / 不包含` 组合筛选（零字符串拼接），支持保存为命名筛选器并一键回放。
  - `update_stage` / `list_follow_logs`：合法阶段流转（`pool → following → quoted/signed/return_to_pool`），每次流转写入 `crm_follow_logs` 审计，非法流转抛 `ValueError("invalid_stage_transition")`。
  - `compute_crm_report`：8 项业务简报指标、业务预警（待跟进/预计成交/即将掉保）、销售漏斗与业绩目标进度条，空库状态下全归零无除零与无 `NaN`。
  - `push_to_campaign`：批量推入 S2 `campaign`，自动过滤黑名单并返回 `{added, skipped_blacklist}`。

### Task 2 · Python Bridge + REST API 扩展（`da279f1`）
- `web/lib/inquiry-v2/python_bridge/driver.py` 新增 7 条命令：`crm_filter_run`、`crm_filter_save`、`crm_filter_list`、`crm_stage_update`、`crm_follow_logs`、`crm_report`、`crm_push_to_campaign`。
- `web/lib/inquiry-v2/driver-client.ts` 与 `web/app/api/inquiry-v2/crm/route.ts` 补齐类型封装与 `GET/POST` 分发，P4 既有单测 100% 绿灯。

### Task 3 & Task 4 · 前端 3 大 CRM 升级页 + `ConsoleShell` 菜单串联
- 新增 `web/lib/inquiry-v2/s4-helpers.ts` 与模块级 CSS `web/app/consult-v2/crm/s4.module.css`（严格 `--pv-*` Token，不改 `globals.css`）。
- `/consult-v2/crm/pool`：数据公海高级筛选（`包含 / 不包含`）、命名筛选器保存/回放、排重检测、勾选批量推入外呼任务。
- `/consult-v2/crm/leads`：我的线索 / 签约客户双 Tab、左侧客户分组树、右侧线索详情抽屉（阶段推进与跟进记录时间线）。
- `/consult-v2/crm/report`：数据中心 3 Tab（数据看板 / 业务排名 / 客户画像）、8 项业务简报、业务预警、SVG 销售漏斗与业绩进度条。
- 在 `web/lib/inquiry-v2/agent-workbench-helpers.ts` 将上述 3 页全部挂入 `ConsoleShell` 的 `CRM` 悬浮二级菜单，并同步更新 `web/tests/ccgpt-s1-ui.test.mjs`。

## 二、TDD RED → GREEN 证据与全量门禁结果

| 检查项 | 结果 |
|---|---|
| Task 1 (`test_ccgpt_s4_crm_upgrade.py`) | RED: missing columns & `AttributeError: update_stage/compute_crm_report` → GREEN: `Ran 18 tests in 0.250s OK`（含 checkpointer 与 P4 回归） |
| Task 2 (`test_driver_crm.py`) | RED: `TestDriverCrmS4` exit code 2 (unregistered commands) → GREEN: `Ran 4 tests in 4.001s OK` |
| Task 3 (`web/tests/ccgpt-s4-ui.test.mjs`) | RED: `ERR_MODULE_NOT_FOUND: s4-helpers.ts` → GREEN: `4/4 pass` |
| `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q` | `Ran 835 tests in 6.184s` / `OK (skipped=5)` |
| `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q` | `Ran 924 tests in 21.938s` / `OK (skipped=12)` |
| `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q` | `Ran 57 tests in 17.311s` / `OK` |
| `node --test web/tests/*.test.mjs` | `tests 94` / `pass 94` / `fail 0` |
| `INQUIRY_PYTHON=python3 node --test web/tests/*.test.mjs` | `tests 94` / `pass 94` / `fail 0` |
| `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static` | `0 errors`（3 条既有 warning，零新增 warning），28/28 静态页全部生成并同步 standalone |
| `scripts/check_repo.py test-hygiene` | `[OK] 测试里没有读源码做断言的写法（豁免 0 个旧文件）` |
| `scripts/check_repo.py map --check` | `[OK] docs/current/REPO_MAP.md 是最新的` |
| `scripts/check-doc-paths.py` | `[OK] all documented paths exist`（538 paths in 13 docs） |

## 三、备注
- `tests/inquiry/test_checkpointer.py` 的表集合断言已同步更新包含 S4 新增的 2 张表（总计 27 张表）。
- `docs/current/REPO_MAP.md` 与 `docs/ARCHITECTURE_INDEX.md` 已同步更新。
