# CCGPT 3.0 1:1 全栈复刻 · Sprint 3 交付报告

- **日期**：2026-12-24
- **独立 Worktree**：`/Users/Apple/Documents/Project/persona-voice-ccgpt-s3`
- **分支**：`feat/ccgpt-s3-kb-tools-lines`（基于 `main@b2d7218`）
- **安全红线**：未修改主目录 `/Users/Apple/Documents/Project/persona-voice`，未合并/推送 `main`，未向任何电话号码发起真机拨号。

## 一、交付内容总览

### Task 1 · SQLite 4 张表 + `services/task/knowledge_store.py`（`bcb7c3c`）
- 复用现有 `services/task/runtime/checkpointer.py` 新增 4 张表（既有 21 张表零改动，每个 `CREATE TABLE` 均以 `);` 闭合）：`knowledge_bases`、`kb_items`、`intention_groups`、`prompt_templates`。
- 新建 `services/task/knowledge_store.py`：
  - `chunk_document`：优先按段落与中文句界（`。\n！？!?`）自动切片，单块 `<= 500` 字、相邻重叠 `50` 字，空/纯空白文档抛 `ValueError("empty_document")`。
  - `KnowledgeStore`：知识库分组 CRUD、QA 问答与文档切片写入、离线检索（同时命中手动 `kb_items` 与 P4 已审核通过的 `kb_candidates`，未审核项绝不返回）。
  - 意向标签组 CRUD（默认公共组 `default` 受保护禁止删除，抛 `ValueError("cannot_delete_default_group")`）。
  - 提示词模板 CRUD。

### Task 2 · Python Bridge + REST APIs（`9b4f6cb`）
- `web/lib/inquiry-v2/python_bridge/driver.py` 注册 13 条命令：`kb_list`、`kb_base_save`、`kb_base_delete`、`kb_item_add_qa`、`kb_item_add_doc`、`kb_item_delete`、`kb_search`、`intentions_list`、`intentions_save`、`intentions_delete`、`prompt_templates_list`、`prompt_templates_save`、`prompt_templates_delete`。
- `web/lib/inquiry-v2/driver-client.ts` 补齐类型与封装。
- 新增 `web/app/api/inquiry-v2/knowledge/route.ts` 与 `web/app/api/inquiry-v2/intentions/route.ts`。

### Task 3 · 知识库 / 组件库 5 Tab / 意向标签库（`886850e`）
- 新增 `web/lib/inquiry-v2/s3-helpers.ts`（句界切片预览、5 Tab 计数、A–F 颜色配置、内网元信息 IP 拦截 `isBlockedMetadataHost`、离线音色预设）与模块级 CSS `web/app/consult-v2/agents/s3.module.css`（严格 `--pv-*` Token，不改 `globals.css`）。
- `/consult-v2/agents/knowledge`：分组树、QA 问答、长文档切片导入与实时预览、离线检索测试。
- `/consult-v2/agents/tools`：5 Tab 组件库（`技能` / `插件` / `提示词模板` / `音色` / `数据调用`），无缝复用 P2 技能与插件、支持离线 Mock 音色试听与内网元信息 IP（如 `169.254.169.254`）硬拦截。
- `/consult-v2/agents/intentions`：个人/公共 A–F 意向标签组配置，默认公共组防删保护。

### Task 4 · `/consult-v2/lines` 线路与网关体检 + 导航串联
- 新增 `web/app/consult-v2/lines/page.tsx`：默认线路列表 + 五层放行体检矩阵，直接消费既有 `/api/inquiry-v2/phone/readiness` 并引导至白名单真机拨号台 `/consult-v2/phone`。
- 在 `web/lib/inquiry-v2/agent-workbench-helpers.ts` 更新 `ConsoleShell` 悬浮二级菜单（`智能体` 挂载 `知识库`/`组件库`/`意向标签`，`线路·通知` 挂载 `线路与网关体检`/`真机测试与拨号`），同步更新 `web/tests/ccgpt-s1-ui.test.mjs`。

## 二、TDD RED → GREEN 证据与全量门禁结果

| 检查项 | 结果 |
|---|---|
| Task 1 (`test_ccgpt_s3_kb_and_intentions.py`) | RED: `ModuleNotFoundError: services.task.knowledge_store` → GREEN: `Ran 5 tests in 0.039s OK` |
| Task 2 (`test_driver_s3.py`) | RED: 2 failures (exit code 2, unregistered commands) → GREEN: `Ran 2 tests in 2.090s OK` |
| Task 3 (`web/tests/ccgpt-s3-ui.test.mjs`) | RED: `ERR_MODULE_NOT_FOUND: s3-helpers.ts` → GREEN: `3/3 pass` |
| `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q` | `Ran 830 tests in 6.323s` / `OK (skipped=5)` |
| `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q` | `Ran 919 tests in 21.684s` / `OK (skipped=12)` |
| `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q` | `Ran 56 tests in 13.217s` / `OK` |
| `node --test web/tests/*.test.mjs` | `tests 90` / `pass 90` / `fail 0` |
| `INQUIRY_PYTHON=python3 node --test web/tests/*.test.mjs` | `tests 90` / `pass 90` / `fail 0` |
| `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static` | `0 errors`（3 条既有 warning，零新增 warning），25/25 静态页全部生成并同步 standalone |
| `scripts/check_repo.py test-hygiene` | `[OK] 测试里没有读源码做断言的写法（豁免 0 个旧文件）` |
| `scripts/check_repo.py map --check` | `[OK] docs/current/REPO_MAP.md 是最新的` |
| `scripts/check-doc-paths.py` | `[OK] all documented paths exist`（531 paths in 13 docs） |

## 三、备注
- `tests/inquiry/test_checkpointer.py` 的表集合断言已同步包含 S3 新增的 4 张表（总计 25 张表）。
- `docs/current/REPO_MAP.md` 与 `docs/ARCHITECTURE_INDEX.md` 已同步更新。
