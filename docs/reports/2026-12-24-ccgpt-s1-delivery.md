# CCGPT 3.0 1:1 全栈复刻 · Sprint 1 交付报告

- **工作树**：`/Users/Apple/Documents/Project/persona-voice-ccgpt-s1`
- **分支**：`feat/ccgpt-s1-agents-and-shell`（基于 `c08f98f`，未改动主仓库 `/Users/Apple/Documents/Project/persona-voice`，未合并或推送 `main`，未拨打任何真机号码）
- **日期**：2026-12-24

## 1. 交付内容与提交记录

1. **`eaff79c` — SQLite 一等智能体存储与模板克隆**
   - [`services/task/runtime/checkpointer.py`](../../services/task/runtime/checkpointer.py)：复用既有 SQLite 数据库新增 `agent_groups` 与 `agents` 两张表（共 16 张表，既有 14 张表零破坏），补齐 CRUD 与模块级包装函数。
   - [`services/task/agent_store.py`](../../services/task/agent_store.py)：实现 `AgentRecord`、`AgentStore`（自动初始化 `default` 分组、只读克隆 `profiles/*.json` 模板、离线一句话需求直创 `create_from_request`、空开场白禁止发布 `opening_template_required`、`system_prompt <= 1,200` 字预算校验、`compile_agent_to_call_spec`）。
   - [`tests/inquiry/test_checkpointer.py`](../../tests/inquiry/test_checkpointer.py)、[`tests/inquiry/test_ccgpt_s1_agent_store.py`](../../tests/inquiry/test_ccgpt_s1_agent_store.py)：10 条单测覆盖建表、CRUD、模板克隆、一句话直创、发布守卫与编译输出。

2. **`bbb72d8` — Python Bridge 与 Next.js REST API**
   - [`services/task/agent_store.py`](../../services/task/agent_store.py)：在 `save_agent` 中同样强制 `status == "published"` 时校验非空开场白，防止绕过 `publish_agent` 门禁。
   - [`web/lib/inquiry-v2/python_bridge/driver.py`](../../web/lib/inquiry-v2/python_bridge/driver.py)、[`web/lib/inquiry-v2/driver-client.ts`](../../web/lib/inquiry-v2/driver-client.ts)：注册并类型化 8 个指令（`agents_list`、`agents_get`、`agents_save`、`agents_clone_template`、`agents_publish`、`agents_delete`、`agent_groups_list`、`agent_groups_save`）。
   - [`web/app/api/inquiry-v2/agents/route.ts`](../../web/app/api/inquiry-v2/agents/route.ts)、[`web/app/api/inquiry-v2/agents/[agentId]/route.ts`](../../web/app/api/inquiry-v2/agents/%5BagentId%5D/route.ts)：提供 `GET/POST/PUT/PATCH/DELETE` 接口（400 参数/开场白校验错误，404 未找到）。
   - [`web/lib/inquiry-v2/python_bridge/tests/test_driver_agents.py`](../../web/lib/inquiry-v2/python_bridge/tests/test_driver_agents.py)：3 条桥接测试覆盖列表、克隆、保存、发布门禁与删除。

3. **`e9f93b6` — `80px` SVG 图标轨 + Mega-Popover 壳子 + 新首页直出 `/consult-v2`**
   - [`web/lib/inquiry-v2/agent-workbench-helpers.ts`](../../web/lib/inquiry-v2/agent-workbench-helpers.ts)：纯 TypeScript 辅助函数（`buildMegaNavGroups`、`buildHomeKpiCards`、`checkPromptBudget`、`clampAdvancedVoiceConfig`、`togglePresetSelection`）。
   - [`web/lib/inquiry-v2/crm-helpers.ts`](../../web/lib/inquiry-v2/crm-helpers.ts)、[`web/tests/ccgpt-crm-ui.test.mjs`](../../web/tests/ccgpt-crm-ui.test.mjs)：清理旧「任务台」文案。
   - [`web/app/consult-v2/console-shell.tsx`](../../web/app/consult-v2/console-shell.tsx)、[`web/app/consult-v2/console-shell.module.css`](../../web/app/consult-v2/console-shell.module.css)：升级为 `80px` `#EBEBEB` 线性 SVG 图标轨 + 悬停/点击/键盘（`Enter`/`Escape`）二级 Mega-Popover（首页 / 工作台 / 智能体 / CRM / 底部线路·通知），零第三方品牌名/Logo，零 `globals.css` 修改。
   - [`web/app/consult-v2/page.tsx`](../../web/app/consult-v2/page.tsx)、[`web/app/consult-v2/home/page.tsx`](../../web/app/consult-v2/home/page.tsx)、[`web/app/consult-v2/home/home.module.css`](../../web/app/consult-v2/home/home.module.css)：删除全部 3,122 行旧版任务台，直接渲染新首页（HTTP 200 直出，无重定向），支持呼出 6 卡 / 呼入 9 卡切换与一句话直创智能体跳 `/consult-v2/agents/[id]`。

4. **`832dceb` — 智能体列表 + 模板弹窗 + 三栏 6-Tab 编辑器 + 旧页套壳**
   - [`web/app/consult-v2/agents/page.tsx`](../../web/app/consult-v2/agents/page.tsx)、[`web/app/consult-v2/agents/agents.module.css`](../../web/app/consult-v2/agents/agents.module.css)：左侧分组树（含内联新建分组）、搜索与状态/方向筛选、智能体列表与 `+ 创建智能体` 模态框（空白呼出/呼入、克隆 `profiles/*.json`、一句话创建）。
   - [`web/app/consult-v2/agents/[agentId]/page.tsx`](../../web/app/consult-v2/agents/%5BagentId%5D/page.tsx)、[`web/app/consult-v2/agents/[agentId]/editor.module.css`](../../web/app/consult-v2/agents/%5BagentId%5D/editor.module.css)：`64px` 顶栏 + `53px` 6-Tab（`基础 / 技能 / 知识 / 分析 / 流程 / 高级`）+ `459fr : 439fr : 256fr` 三栏编辑器 + `1,200` 字系统头实时预算 + `clampAdvancedVoiceConfig` 语音高级参数 + 全高 `文本测试` 抽屉直连 `/api/inquiry-v2/eval` + `发布` 按钮。
   - [`web/app/consult-v2/phone/page.tsx`](../../web/app/consult-v2/phone/page.tsx)、[`web/app/consult-v2/calls/page.tsx`](../../web/app/consult-v2/calls/page.tsx) 接入新版 `ConsoleShell`；[`web/app/consult-v2/eval/page.tsx`](../../web/app/consult-v2/eval/page.tsx) 清理未用 `Link` 导入。
   - 同步更新 [`docs/ARCHITECTURE_INDEX.md`](../ARCHITECTURE_INDEX.md) 与 [`docs/current/REPO_MAP.md`](../current/REPO_MAP.md)。

## 2. 验收门禁结果（最终提交前全量复跑）

- `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`：通过（`Ran 821 tests`, `OK (skipped=5)`）
- `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`：通过（`Ran 910 tests`, `OK (skipped=12)`）
- `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q`：通过（`Ran 52 tests`, `OK`）
- `node --test web/tests/*.test.mjs` 与 `INQUIRY_PYTHON=python3 node --test web/tests/*.test.mjs`：通过（`84/84` pass）
- `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static`：通过（0 lint errors，构建与 standalone 静态资源同步成功）
- `.venv-agent/bin/python scripts/check_repo.py test-hygiene`、`scripts/check_repo.py map --check`、`scripts/check-doc-paths.py`：全部 `[OK]`
