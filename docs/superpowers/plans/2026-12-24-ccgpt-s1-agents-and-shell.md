# CCGPT S1：80px 悬浮二级导航壳 + 新首页 + 一等智能体后端与三栏 6-Tab 编辑器 TDD 详尽实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task. Strictly follow `superpowers:test-driven-development` (RED → GREEN → REFACTOR) and `superpowers:systematic-debugging`. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 交付全栈 1:1 复刻的第一块核心基石：
1. 后端正式建立一等实体 **`agents` / `agent_groups`**（复用 SQLite `checkpointer.py`），支持从 `profiles/*.json` 官方模板库克隆、一句话需求生成直接创建 Agent、编辑保存与发布状态切换。
2. 前端 **彻底删除 3,122 行旧版 `/consult-v2/page.tsx`**，1:1 复刻 CCGPT **`80px` 紧凑 SVG 图标轨 + 悬浮二级 Mega-Popover 导航壳**，让新首页直接接管 `/consult-v2`（HTTP 200），并交付 **`/consult-v2/agents`（分组树 + 模板库弹窗）** 与 **`/consult-v2/agents/[id]`（三栏 6-Tab 编辑器 + 顶栏 `文本测试` 抽屉直连 P3 6×6 对比与质检）**。

**Architecture:** 复用 SQLite `services/task/runtime/checkpointer.py` 新增 `agent_groups` 与 `agents` 两张表；新建 `services/task/agent_store.py` 封装模板克隆、Prompt 预算校验、Draft/Published 切换与 `compile_agent_to_call_spec`；经 `driver.py` 暴露 `agents_*` 命令与 `/api/inquiry-v2/agents` REST 路由；前端 CSS Modules 严格遵循 `docs/design/ccgpt-design-system.md`。

**Tech Stack:** Python 3.11+、Pydantic v2、SQLite、Next.js 15 standalone、React 19、TypeScript、CSS Modules、Node test runner。

**Spec:**
- 总蓝图：`docs/superpowers/plans/2026-12-24-ccgpt-fullstack-v3-roadmap.md`
- 视觉设计规范：`docs/design/ccgpt-design-system.md`

## Global Constraints

1. `/consult-v2` 必须直接渲染新首页返回 HTTP 200（不可 307/308 重定向，保证 `deploy.yml` 探针通过）；保留 `/consult-v2/home` 复用同组件。
2. 严禁修改 `web/app/globals.css`；严禁出现第三方品牌名/Logo。
3. `agents` 编排的静态系统提示词默认预算 `<= 1,200` 字；底层仍 100% 兼容 `CallTaskSpec` 与两脑分离。
4. 现有路由 `/consult-v2/phone`、`/consult-v2/calls`、`/consult-v2/eval`、`/consult-v2/skills`、`/consult-v2/crm` 保持可用且全部挂入新版 `ConsoleShell` 悬浮二级导航。
5. 严格 RED → GREEN → REFACTOR；无第三方 Key 离线 100% 绿灯；绝不向陌生号码拨号或推 `main`。

## Review Focus

1. **模板克隆隔离性**：从 `workstation_rental_dual` 或 `plc_replacement` 克隆出的新 Agent 编辑保存后，绝不能修改磁盘上的 `services/task/profiles/*.json` 源文件。
2. **空白名称 / 超长名称 / 非法 direction**：`create_agent` 收到空名称、超 80 字或非法 `direction`（非 `outbound`/`inbound`）必抛 `ValueError`。
3. **发布前置校验**：`opening_template` 为空时尝试把 Agent 状态切为 `published`，必须拒绝并返回明确错误 `opening_template_required`（对齐 `agent.py` D14 铁律）。
4. **悬浮 Mega-Popover 键盘与鼠标可用性**：点击或悬停一级图标均可展开二级菜单，点击任意子项正确跳转并自动收起弹窗，无遮挡主内容区。
5. **三栏编辑器内嵌 `文本测试` 抽屉**：在 `/consult-v2/agents/[id]` 点顶栏「文本测试」直接拉出右侧全高抽屉，带入当前 Agent 的 Prompt 与模型，调用 `/api/inquiry-v2/eval` 离线跑通，不丢失编辑区未保存内容。

---

## File Structure

- Modify: `services/task/runtime/checkpointer.py` — 新增 `agent_groups` 与 `agents` 表（总计 16 张表，更新 `test_checkpointer.py`）。
- Create: `services/task/agent_store.py` — `AgentRecord`, `AgentStore`（CRUD、分组管理、从 `profiles/*.json` 克隆模板、一句话需求直创、发布校验）。
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py` & `web/lib/inquiry-v2/driver-client.ts` — 注册 `agents_list`, `agents_get`, `agents_save`, `agents_clone_template`, `agents_publish`, `agents_delete`, `agent_groups_list`, `agent_groups_save`。
- Create: `web/app/api/inquiry-v2/agents/route.ts` & `web/app/api/inquiry-v2/agents/[agentId]/route.ts`。
- Create: `web/lib/inquiry-v2/agent-workbench-helpers.ts` — 导航 Mega-Popover 结构、呼出 6 指标 / 呼入 9 指标塑形、Prompt 预算检测、预设切换、高级参数钳制。
- Modify: `web/app/consult-v2/console-shell.tsx` & `console-shell.module.css` — 1:1 升级为 `80px` SVG 图标轨 + 悬浮二级 Mega-Popover（首页 / 工作台 / 智能体 / CRM / 底部线路·通知）。
- Modify: `web/app/consult-v2/page.tsx` & `web/app/consult-v2/home/page.tsx` — 彻底删除 3,122 行旧版任务台，直接渲染新版首页（支持呼出 6 卡 / 呼入 9 卡切换 + 一句话直创 Agent 跳 `/consult-v2/agents/[id]`）。
- Create: `web/app/consult-v2/agents/agents.module.css` & `web/app/consult-v2/agents/page.tsx` — 智能体列表页（左侧分组树 + 顶部筛选栏 + 数据表 + `+ 创建智能体` 模板库弹窗）。
- Create: `web/app/consult-v2/agents/[agentId]/editor.module.css` & `web/app/consult-v2/agents/[agentId]/page.tsx` — **1:1 三栏 6-Tab 智能体编辑器**（`基础 / 技能 / 知识 / 分析 / 流程 / 高级` + 顶栏 `文本测试` 抽屉 / `语音测试` / `发布`）。
- Modify: `web/app/consult-v2/phone/page.tsx`、`web/app/consult-v2/calls/page.tsx`、`web/app/consult-v2/eval/page.tsx` — 统一接入新版 `ConsoleShell` 并清掉未用 `Link`。
- Test: `tests/inquiry/test_ccgpt_s1_agent_store.py`、`web/lib/inquiry-v2/python_bridge/tests/test_driver_agents.py`、`web/tests/ccgpt-s1-ui.test.mjs`。

---

### Task 1: SQLite `agent_groups` / `agents` 表 + `AgentStore`（含模板克隆与发布校验）

**Files:**
- Modify: `services/task/runtime/checkpointer.py`
- Create: `services/task/agent_store.py`
- Modify: `tests/inquiry/test_checkpointer.py`
- Test: `tests/inquiry/test_ccgpt_s1_agent_store.py`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败测试 `tests/inquiry/test_ccgpt_s1_agent_store.py`**
  - `test_clone_from_builtin_profile_creates_draft_without_mutating_profile_file`（克隆 `workstation_rental_dual` → `status=="draft"`, 修改后原 JSON 文件 mtime/内容不变）
  - `test_create_agent_rejects_empty_name_or_invalid_direction`
  - `test_publish_requires_non_empty_opening_template`（空开场白发布抛 `ValueError("opening_template_required")`；补全后切为 `published`）
  - `test_create_agent_from_one_sentence_request_uses_offline_intake`
  - `test_group_filter_and_delete_roundtrip_in_memory`
- [ ] **Step 2: 跑测试确认 RED**
- [ ] **Step 3: 实现 SQLite 两张表与 `AgentStore`。**
- [ ] **Step 4: 跑测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(agents): add SQLite agent_groups/agents tables and AgentStore with template cloning"`

---

### Task 2: Python Bridge + REST API（`/api/inquiry-v2/agents` & `/agents/[agentId]`）

**Files:**
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py`
- Modify: `web/lib/inquiry-v2/driver-client.ts`
- Create: `web/app/api/inquiry-v2/agents/route.ts`
- Create: `web/app/api/inquiry-v2/agents/[agentId]/route.ts`
- Test: `web/lib/inquiry-v2/python_bridge/tests/test_driver_agents.py`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败测试 `test_driver_agents.py`**（覆盖 `agents_clone_template`、`agents_list`、`agents_save`、`agents_publish` 空开场白拒绝、`agents_delete`、`agent_groups_save`）。
- [ ] **Step 2: 跑 bridge 测试确认 RED**
- [ ] **Step 3: 实现 bridge 命令与两个 Next.js API 路由。**
- [ ] **Step 4: 跑 bridge 测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(bridge): expose first-class agents and agent_groups CRUD APIs"`

---

### Task 3: `80px` SVG 图标轨 + 悬浮 Mega-Popover `ConsoleShell` + 删旧任务台 + 新首页 `/consult-v2`

**Files:**
- Create: `web/lib/inquiry-v2/agent-workbench-helpers.ts`
- Modify: `web/lib/inquiry-v2/crm-helpers.ts`
- Modify: `web/app/consult-v2/console-shell.tsx` & `console-shell.module.css`
- Modify: `web/app/consult-v2/home/page.tsx` & `home.module.css`
- Modify: `web/app/consult-v2/page.tsx`（**删除全部 3,122 行旧代码**，直接导出新首页组件）
- Test: `web/tests/ccgpt-s1-ui.test.mjs` & `web/tests/ccgpt-crm-ui.test.mjs`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败 Node 测试 `web/tests/ccgpt-s1-ui.test.mjs`**
  - `buildMegaNavGroups()`：返回 5 组顶级导航（首页 / 工作台 / 智能体 / CRM / 底部线路）且每组含精确二级子路由（无旧「任务台」文案）
  - `buildHomeKpiCards("outbound", data)` 返回 **6 张呼出卡**（`总呼叫 / 总接通 / 接通率 / 获客成本 / 在岗数量 / 意向客户数量`）；`buildHomeKpiCards("inbound", data)` 返回 **9 张呼入卡**（`总接通 / 平均通话时长 / 在岗数量 / A-F 级意向`）
  - `checkPromptBudget(text)`：`<=1200` 字 `ok=true`，`>1200` 字 `ok=false`
  - `clampAdvancedVoiceConfig(...)`：钳制停顿 `300~2000ms`、打断 `200~1200ms`、起手保护 `0~5s`、前导静音 `0~3s`
- [ ] **Step 2: 跑 Node 测试确认 RED**
- [ ] **Step 3: 实现 `ConsoleShell`（内置 `24×24` SVG 线性图标 + 悬停/点击 Mega-Popover）、升级首页支持呼出/呼入不同指标卡 + 一句话直创 Agent 跳转 `/consult-v2/agents/[id]`，并替换 `web/app/consult-v2/page.tsx`。**
- [ ] **Step 4: 跑 Node 测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(web): replace legacy /consult-v2 with CCGPT home and 80px mega-popover ConsoleShell"`

---

### Task 4: 智能体列表 `/consult-v2/agents` + 模板弹窗 + 三栏 6-Tab 编辑器 `/consult-v2/agents/[agentId]`

**Files:**
- Create: `web/app/consult-v2/agents/agents.module.css` & `web/app/consult-v2/agents/page.tsx`
- Create: `web/app/consult-v2/agents/[agentId]/editor.module.css` & `web/app/consult-v2/agents/[agentId]/page.tsx`
- Modify: `web/app/consult-v2/phone/page.tsx`、`web/app/consult-v2/calls/page.tsx`、`web/app/consult-v2/eval/page.tsx`

- [ ] **Step 1: 实现 `/consult-v2/agents/page.tsx`**（左侧分组树 + 筛选栏 + 列表 + `+ 创建智能体` 模态框：空白呼出 / 空白呼入 / 从内置 `profiles/*.json` 模板克隆）。
- [ ] **Step 2: 实现 `/consult-v2/agents/[agentId]/page.tsx`**（严格对齐 `ccgpt-design-system.md` §4：顶部 `64px` 头 + 6 Tab `基础 / 技能 / 知识 / 分析 / 流程 / 高级` + `459fr : 439fr : 256fr` 三栏编辑区 + 顶栏 `文本测试` 全高右侧抽屉直连 `/api/inquiry-v2/eval` + `发布` 按钮）。
- [ ] **Step 3: 将 `/consult-v2/phone` 与 `/consult-v2/calls` 接入新版 `ConsoleShell` 并清掉 `eval/page.tsx` 未用 `Link`。**
- [ ] **Step 4: 跑全量门禁：**
  - `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`
  - `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q`
  - `node --test web/tests/*.test.mjs`
  - `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static`
  - `.venv-agent/bin/python scripts/check_repo.py test-hygiene && .venv-agent/bin/python scripts/check_repo.py map && .venv-agent/bin/python scripts/check-doc-paths.py`
- [ ] **Step 5: 提交交付报告 `docs/reports/2026-12-24-ccgpt-s1-delivery.md` 并 `git push -u origin feat/ccgpt-s1-agents-and-shell`。**
