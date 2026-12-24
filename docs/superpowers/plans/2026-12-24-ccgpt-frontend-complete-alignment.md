# CCGPT 3.0 全站前端彻底对齐计划（移除旧版任务台 + 补齐三栏智能体工作台）

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task. Strictly follow `superpowers:test-driven-development` (RED → GREEN → REFACTOR) and `superpowers:systematic-debugging`. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 彻底告别旧版 `/consult-v2/page.tsx`（3,122 行遗留任务台），将整个 `web/app/consult-v2/` **100% 统一为 CCGPT 3.0 浅色工作台 UI 体系**（严格遵循 `docs/design/ccgpt-design-system.md`）：
1. 删除/重定向旧版任务台：访问 `/consult-v2` 直接进入新首页（或直接以新首页作为 `/consult-v2` 入口，不再出现旧版任务表单）。
2. 补齐 CCGPT 3.0 最核心的缺失页面：**`/consult-v2/agent` 三栏智能体工作台**（左栏 Prompt 编辑器 + 字数统计 + AI 优化/热词抽取；中栏 开场白[预设/实时切换] / 结束语 / 无回应；右栏 对话预设 / ASR / LLM / TTS / 语音测试），把原 `/consult-v2` 的「需求解析 → 创建/编辑任务 → 选模板 → 预览提示词」能力优雅迁入新版。
3. 把 **`/consult-v2/phone`**、**`/consult-v2/calls`** 全面接入 **`ConsoleShell`**（统一 `80px` 折叠侧栏 + 干净 `24×24` SVG 线性图标），消除两套 UI 割裂感。

**Architecture:** 复用所有已上线后端与 Python Bridge API（`/api/inquiry-v2/intake`、`/profiles`、`/tasks`、`/prompt-preview`、`/skills`、`/plugins`、`/eval`、`/qa`、`/crm`、`/phone/*`、`/calls/*`），**零后端破坏**。前端样式统一使用 CSS Modules + `docs/design/ccgpt-design-system.md` 的 `--pv-*` Token，绝不改 `globals.css`。

**Tech Stack:** Next.js 15 standalone、React 19、TypeScript、CSS Modules、Node test runner。

**Spec:**
- 设计系统规范：`docs/design/ccgpt-design-system.md`
- 线上基线：`origin/main@2bfa969`（`CI` ✅、`Test and deploy` ✅，线上地址 `https://phone.hehaizhao.site`）

## Global Constraints

1. **彻底移除旧版任务台 UI**：`ConsoleShell` 侧栏中删除「任务台」旧入口，`/consult-v2` 直接重定向/渲染全新 CCGPT 风格首页（且保留 `.github/workflows/deploy.yml` 末尾 `curl --fail https://phone.hehaizhao.site/consult-v2` 返回 HTTP 200）。
2. **保留所有真实后端 API 调用**：原 `/consult-v2/page.tsx` 里用到的 `/api/inquiry-v2/intake`、`/tasks`、`/profiles`、`/prompt-preview` 必须在 `/consult-v2/home` 与 `/consult-v2/agent` 中无缝承接，不丢任何功能。
3. **统一视觉语言**：全站 6 个工作台页面（`首页` / `智能体工作台` / `电话测试` / `通话记录` / `对比质检` / `技能市场` / `公海触达`）必须全部套在 `ConsoleShell` 内，左侧统一使用 crisp `24×24` SVG 线性图标（替换 Unicode 字符）。
4. **测试与构建红线**：严禁破坏既有 `web/tests/*.test.mjs`；所有新增纯函数走 TDD；完成后必跑 `node --test web/tests/*.test.mjs` + `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static` + `scripts/check_repo.py map --check` + `scripts/check-doc-paths.py`。
5. **安全红线**：绝不向陌生号码外呼；在独立分支开发验收通过后再合并 `main`。

## Review Focus

1. **`/consult-v2` 入口 HTTP 200 检查**：部署脚本 `deploy.yml` 会执行 `curl --fail https://phone.hehaizhao.site/consult-v2`，因此必须用**直接渲染 `Home` 组件**（而不是 307/308 重定向，除非确认 `-L`）保证无 `-L` 时也直接返回 `200 OK`！
2. **从首页带参创建智能体**：在首页输入框填需求点「开始创建智能体 →」，必须把 `?prompt=...` 准确带到 `/consult-v2/agent` 并自动触发 `/api/inquiry-v2/intake`（失败时优雅提示可手动编辑）。
3. **三栏编辑器字数预算提示**：左栏 Prompt 编辑器实时显示字数并按 `<= 1,200` 字（我方精简系统头铁律）显示绿色安全态 / 橙色超限提示，绝不卡死输入。
4. **`/consult-v2/phone` 与 `/consult-v2/calls` 内部交互零回归**：套上 `ConsoleShell` 后，白名单拨号、挂断、录音播放、跳句回放、白盒账单、SVG 雷达图全部正常工作，无横向滚动条溢出。
5. **静态资源与 lint**：移除旧 `web/app/consult-v2/page.tsx`（3,122 行）后确认无悬空引用、`eval/page.tsx` 顺手清掉未使用的 `Link` warning。

---

## File Structure

- Modify: `web/lib/inquiry-v2/crm-helpers.ts` — 更新 `buildConsoleNavItems()`：去掉旧「任务台」，换成全新 7 项导航（`首页 /consult-v2`、`智能体 /consult-v2/agent`、`电话测试 /consult-v2/phone`、`通话记录 /consult-v2/calls`、`对比质检 /consult-v2/eval`、`技能市场 /consult-v2/skills`、`公海触达 /consult-v2/crm`）。
- Modify: `web/app/consult-v2/console-shell.tsx` & `console-shell.module.css` — 升级为 crisp `24×24` SVG 线性图标 + 顶部统一面包屑/操作栏，对齐 CCGPT 80px 侧栏质感。
- Modify: `web/app/consult-v2/page.tsx` — **彻底删除 3,122 行旧版任务台**，直接渲染全新 CCGPT 风格首页组件（保证 `/consult-v2` HTTP 200 直出）；`web/app/consult-v2/home/page.tsx` 复用同一组件（保持旧书签 `/consult-v2/home` 同样可用）。
- Create: `web/lib/inquiry-v2/agent-workbench-helpers.ts` — 三栏工作台纯函数（Prompt 字数健康度校验、开场白模式切换、预设开关合并、引擎参数钳制）。
- Create: `web/app/consult-v2/agent/agent.module.css` & `web/app/consult-v2/agent/page.tsx` — **CCGPT 3.0 风格三栏智能体工作台**（`459fr : 439fr : 256fr` 栅格 + 顶部 `64px` 头 + 6 个 Tab 快捷跳 `基础 / 技能 / 知识 / 分析 / 流程 / 高级`，直通 `/consult-v2/skills`、`/consult-v2/eval`、`/consult-v2/phone`）。
- Modify: `web/app/consult-v2/phone/page.tsx` & `web/app/consult-v2/calls/page.tsx` — 包裹 `ConsoleShell`，移除旧的顶部孤立导航条。
- Modify: `web/app/consult-v2/eval/page.tsx` — 清理未使用的 `Link` import。
- Test: `web/tests/ccgpt-frontend-alignment.test.mjs`（更新 `ccgpt-crm-ui.test.mjs` 导航断言）。

---

### Task 1: 升级 `ConsoleShell` 为 SVG 线性图标 + 替换导航（移除旧「任务台」）

**Files:**
- Modify: `web/lib/inquiry-v2/crm-helpers.ts`
- Modify: `web/app/consult-v2/console-shell.tsx`
- Modify: `web/app/consult-v2/console-shell.module.css`
- Modify: `web/tests/ccgpt-crm-ui.test.mjs`

**TDD Boundary Contract:**
- [ ] **Step 1: 更新 `ccgpt-crm-ui.test.mjs` 断言**：`buildConsoleNavItems()` 返回 7 项，首项 `href === "/consult-v2"` (`首页`)，第二项 `href === "/consult-v2/agent"` (`智能体`)，且不包含旧文案 `"任务台"`。
- [ ] **Step 2: 跑 `node --test web/tests/ccgpt-crm-ui.test.mjs` 确认 RED。**
- [ ] **Step 3: 更新 `crm-helpers.ts` 与 `console-shell.tsx`（内置 7 枚极简 `24×24` SVG stroke 线性图标，零第三方图标库依赖）。**
- [ ] **Step 4: 跑 Node 测试确认 GREEN。**
- [ ] **Step 5: 提交**
  `git commit -m "feat(web): upgrade ConsoleShell with SVG icons and replace legacy task nav"`

---

### Task 2: 彻底删除旧版 `/consult-v2/page.tsx`（3,122 行），新首页直接接管 `/consult-v2`

**Files:**
- Modify: `web/app/consult-v2/home/page.tsx`（按钮与表单提交改为跳转 `/consult-v2/agent?prompt=...` 或 `/consult-v2/agent?profile=...`）
- Modify: `web/app/consult-v2/page.tsx`（删除 3,122 行旧版代码，直接 re-export 新首页组件，保证 `curl https://phone.hehaizhao.site/consult-v2` 返回 HTTP 200）
- Modify: `web/tests/ccgpt-frontend-alignment.test.mjs`

**TDD Boundary Contract:**
- [ ] **Step 1: 写纯函数测试 `buildAgentEntryHref({ prompt, profileId })`**：空参数返回 `/consult-v2/agent`，有 `prompt` 返回 URL 编码的 `/consult-v2/agent?prompt=...`。
- [ ] **Step 2: 跑测试确认 RED。**
- [ ] **Step 3: 实现 `buildAgentEntryHref`，替换 `web/app/consult-v2/page.tsx` 并更新 `home/page.tsx` 跳转目标。**
- [ ] **Step 4: 跑 Node 测试确认 GREEN。**
- [ ] **Step 5: 提交**
  `git commit -m "feat(web): remove legacy 3k-line task workbench and promote CCGPT home to /consult-v2"`

---

### Task 3: 新建 CCGPT 3.0 风格三栏智能体工作台 `/consult-v2/agent`

**Files:**
- Create: `web/lib/inquiry-v2/agent-workbench-helpers.ts`
- Create: `web/app/consult-v2/agent/agent.module.css`
- Create: `web/app/consult-v2/agent/page.tsx`
- Test: `web/tests/ccgpt-frontend-alignment.test.mjs`

**布局与能力（严格对齐 `docs/design/ccgpt-design-system.md` §4）：**
- 顶部 `64px` 头：返回首页 + 智能体名称 + 状态徽章 + `文本测试`（跳 `/consult-v2/eval`）+ `语音测试`（跳 `/consult-v2/phone`）+ `保存任务`（调 `/api/inquiry-v2/tasks`）。
- 6 个 Tab 条：`基础`（当前三栏）、`技能`（链接 `/consult-v2/skills`）、`分析`（链接 `/consult-v2/eval`）、`公海`（链接 `/consult-v2/crm`）、`通话`（链接 `/consult-v2/calls`）、`高级`（展示默认参数基准卡片）。
- 三栏主区域（`459fr : 439fr : 256fr`, `gap: 14px`）：
  - **左栏（Prompt 编辑器）**：支持需求一句话生成（调 `/api/inquiry-v2/intake`）+ 任务模板切换（调 `/api/inquiry-v2/profiles`）+ 系统提示词实时预览（调 `/api/inquiry-v2/prompt-preview`）+ 实时字数计数器（`<= 1,200` 字安全绿 / 超限橙色提醒）。
  - **中栏（基础配置）**：`开场白`（`预设 / 实时` 切换按钮 + 编辑框 + `0.8s` 静音前导开关）、`结束语` 摘要、`无回应 3 级阶梯` 摘要。
  - **右栏（引擎与预设）**：`对话预设`（`colloquial_short` / `confirm_key_facts` / `role_boundary` / `no_filler_stack` 勾选）、`ASR 引擎`（默认 `8kHz 电话专用` + 热词预览）、`LLM 参数`（`temp=0.1` / `10 轮` / `≤100 字` 只读基准卡）、`TTS 发音人`（MiniMax 开关 + 延迟透明说明）、`高级防呆开关`（`2s 起手保护` / `≤2 字语气词过滤` / `开场并行抓小助理`）。

**TDD Boundary Contract:**
- [ ] **Step 1: 写失败测试**：
  - `checkPromptBudget(text)`：`1195` 字返回 `{ ok: true, tone: "ok" }`，`1205` 字返回 `{ ok: false, tone: "warn" }`
  - `toggleConversationPreset(list, key)`：幂等增删，保持顺序
  - `clampVoiceTuning(input)`：`leadSilenceS ∈ [0, 3]`、`bargeInGuardS ∈ [0, 5]`、`maxPauseMs ∈ [300, 2000]`
- [ ] **Step 2: 跑测试确认 RED。**
- [ ] **Step 3: 实现 helper、`agent.module.css` 与 `agent/page.tsx`。**
- [ ] **Step 4: 跑 Node 测试确认 GREEN。**
- [ ] **Step 5: 提交**
  `git commit -m "feat(web): add CCGPT 3.0 three-column /consult-v2/agent workbench"`

---

### Task 4: `/consult-v2/phone` & `/consult-v2/calls` 全面套入 `ConsoleShell` + 清理 warning

**Files:**
- Modify: `web/app/consult-v2/phone/page.tsx`
- Modify: `web/app/consult-v2/calls/page.tsx`
- Modify: `web/app/consult-v2/eval/page.tsx`（移除未使用 `Link`）

- [ ] **Step 1: 用 `ConsoleShell` 包裹 `phone/page.tsx` 与 `calls/page.tsx`，移除旧顶栏孤立重复导航，保留内部全部交互逻辑不变。**
- [ ] **Step 2: 移除 `eval/page.tsx` 未使用的 `Link` import。**
- [ ] **Step 3: 跑全量门禁：**
  - `node --test web/tests/*.test.mjs`
  - `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static`
  - `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`
  - `.venv-agent/bin/python scripts/check_repo.py test-hygiene && .venv-agent/bin/python scripts/check_repo.py map && .venv-agent/bin/python scripts/check-doc-paths.py`
- [ ] **Step 4: 提交并推送分支**
  `git commit -m "feat(web): wrap phone and calls pages in unified ConsoleShell"`
