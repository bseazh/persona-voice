# CCGPT 3.0 1:1 全栈复刻 · Sprint 2（工作台）交付报告

- **分支**：`feat/ccgpt-s2-workbench`
- **工作区**：`/Users/Apple/Documents/Project/persona-voice-ccgpt-s2`
- **前置基线**：`a60c3da`（已合入 S1）
- **交付日期**：2026-12-24

## 一、交付摘要（严格 TDD：RED → GREEN → REFACTOR）

| 任务 | 核心产出 | 提交 | RED / GREEN 证据 |
|---|---|---|---|
| Task 1 | SQLite `checkpointer.py` 新增 `campaign_groups`、`campaigns`、`risk_rules`、`qa_templates`、`call_time_rules` 5 张表（不动既有 16 张表）；新建 `services/task/campaign_store.py` 实现外呼任务编排（绑定未发布 `draft` Agent 拒绝启动并返回 `agent_not_published`）、风控时段/频次预检、质检模板 CRUD（默认 `customer_only=True`）与 14 种呼叫状态统计聚合（各状态之和等于总呼叫量、空库归零无 `NaN`） | `20931a5` | RED: `ModuleNotFoundError: services.task.campaign_store` → GREEN: `8/8 OK` |
| Task 2 | `driver.py` 新增 9 条桥命令（`campaigns_list` / `campaigns_save` / `campaigns_status` / `workbench_stats` / `risk_rules_list` / `risk_rules_save` / `qa_templates_list` / `qa_templates_save` / `call_time_save`）、`driver-client.ts` 类型化封装与 `/api/inquiry-v2/workbench` REST 路由 | `6822245` | RED: `test_driver_workbench.py` 2 failures → GREEN: `2/2 OK` |
| Task 3 | `web/lib/inquiry-v2/workbench-helpers.ts`、`workbench.module.css`（模块级 `--pv-*` Token，不改 `globals.css`）、`/consult-v2/workbench/outbound`、`/consult-v2/workbench/stat`（5 Tab + 14 种状态矩阵）与 `ConsoleShell` Mega-Popover 全部子页直达链接 | `62c83a0` | RED: `ERR_MODULE_NOT_FOUND: workbench-helpers.ts` → GREEN: `11/11 OK` |
| Task 4 | 交付 `/consult-v2/workbench/settings`、`/risk`、`/redial`、`/blacklist`、`/push`、`/records` 全套工作台子页，统一套用 S1 `ConsoleShell`；更新 `ARCHITECTURE_INDEX.md` 与 `REPO_MAP.md` | 见下一次提交 | 全量门禁全绿 |

## 二、安全与红线核对

- 未修改主目录 `/Users/Apple/Documents/Project/persona-voice` ✅
- 未修改 `web/app/globals.css` ✅
- 未合并/推送 `main`，未向任何电话号码发起真机拨号（`dry_run=True` 默认）✅

## 三、全量门禁结果

- `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`：`Ran 825 tests in 6.338s` / `OK (skipped=5)`
- `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`：`Ran 914 tests in 21.597s` / `OK (skipped=12)`
- `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q`：`Ran 54 tests in 12.648s` / `OK`
- `node --test web/tests/*.test.mjs` 与 `INQUIRY_PYTHON=python3 node --test web/tests/*.test.mjs`：`tests 87 / pass 87 / fail 0`
- `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static`：0 errors（仅 3 条既有无关 warning），构建与静态资源同步成功
- `scripts/check_repo.py test-hygiene`：`[OK] 测试里没有读源码做断言的写法（豁免 0 个旧文件）`
- `scripts/check_repo.py map --check`：`[OK] docs/current/REPO_MAP.md 是最新的`
- `scripts/check-doc-paths.py`：`[OK] all documented paths exist`（checked 515 paths in 13 docs）
