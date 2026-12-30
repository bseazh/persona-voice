# 前端极简瘦身计划：3 入口侧边栏 + 合并首页 + 左右双栏人设工作区 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` (with `superpowers:test-driven-development`, `superpowers:requesting-code-review`, and `superpowers:verification-before-completion`) to implement this plan task-by-task in an isolated git worktree. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Strip away all non-core UI clutter (CRM, Skills Market, Eval Matrix, Workbench sub-pages, 6-Tab editor, hover mega-menus, KPI grids) so the user sees ONLY an ultra-simple **3-entry sidebar (`我的人设` / `真机拨号` / `通话记录`)** and a **2-column Agent Workspace**, while keeping 100% of existing backend APIs, routes, and 153+ tests intact.

**Architecture:**
- Add a clean pure helper `buildMinimalNavItems()` (and `isMinimalNavActive(pathname, item)`) in `web/lib/inquiry-v2/agent-workbench-helpers.ts` without breaking existing `buildMegaNavGroups` / `buildConsoleNavItems` exports. Switch `ConsoleShell` (`web/app/consult-v2/console-shell.tsx`) to render the flat 3-item sidebar with zero hover popovers.
- Turn `/consult-v2` (`web/app/consult-v2/home/page.tsx`) into the unified「我的人设」hub: top = one-click outbound requirement paste box, bottom = saved agent cards (`GET /api/inquiry-v2/agents`) with direct「打开测试」and「去拨号」actions.
- Refactor `/consult-v2/agents/[agentId]/page.tsx` from a 3-column 6-Tab editor + hidden drawer into a **2-column always-ready workspace**: Left = 4 core controls (opening + TTS audition, `<=1,200` prompt, 5 preset chips) + default-collapsed `<details>`「高级语音与防呆参数」; Right = 2 inline tabs（「文字 & 坏案例测试」with Plan B AI Triage + 「麦克风实时试麦」).

**Tech Stack:** Next.js 15 App Router (TypeScript, React 19, CSS Modules, `node:test`).

**Spec:** User-approved design from `/brainstorming` + `/grill-me` (2026-12-28): 3-entry nav, non-destructive hide (keep backend routes & old files), unified home + agent list, 2-column agent workspace with collapsed advanced voice settings.

## Global Constraints

- **Isolated Worktree Required:** Execute in `../persona-voice-ui-minimal`, branch `feat/ui-minimal-3entry`, branched from clean `main`.
- **Non-Destructive UI Slim-Down:** Do NOT delete backend API routes or secondary page files (`crm/`, `skills/`, `eval/`, `workbench/`, `lines/`) — simply remove them from the primary sidebar & home screen so zero existing tests or backend APIs break.
- **Zero Data Loss on Save:** Collapsing advanced voice/skill/KB fields inside `<details>` MUST STILL pass the full `serializeAgentSavePayload(agent)` on save so hidden fields are 100% preserved across edits.
- **Keep All Core Mainline Capabilities:** Opening empty-variable TTS audition, bad-case replay + Plan B AI 4-bucket triage/apply/rollback, LiveKit WebRTC mic test (`LiveVoiceTestDrawer`), direct `agent_id` real-phone dial, and `/consult-v2/calls` 5-item actions MUST all remain 1-click reachable and fully functional.
- **TDD & Web Build Sync:** RED → GREEN → REFACTOR; run `node --test web/tests/*.test.mjs`, `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static`, plus `scripts/check_repo.py map --check`, `test-hygiene`, `check-doc-paths.py`.
- **No Unattended Remote Push & No Real Dialing:** Merge to local `main` and clean up worktree & temporary branch; do NOT `git push origin main`.

## Review Focus

1. **Active sidebar highlighting on sub-routes:** Visiting `/consult-v2/agents/ag_123` MUST highlight「我的人设」(`/consult-v2`) in the 3-entry sidebar, `/consult-v2/phone?agent_id=ag_123` highlights「真机拨号」, and `/consult-v2/calls` highlights「通话记录」. (Pinned in Task 1)
2. **No broken links / orphaned navigation:** Removing the mega-menu and home quick-links must not leave any dead links or unhandled null states when `GET /api/inquiry-v2/agents` returns an empty list (`[]`). (Pinned in Task 1 & Task 2)
3. **Preserving hidden/collapsed agent fields on save:** Editing `opening_template` in the 2-column workspace while「高级语音与防呆参数」is collapsed MUST NOT clear `advanced_voice`, `skill_ids`, `kb_ids`, or `task_spec`. (Pinned in Task 3)
4. **LiveVoiceTestDrawer mic cleanup on tab switch:** Switching the right column tab from「麦克风实时试麦」back to「文字 & 坏案例测试」must cleanly trigger teardown/disconnect so the browser mic never stays open in the background. (Pinned in Task 3)
5. **Responsive / narrow viewport safety:** 2-column workspace stacks cleanly to 1 column below `1024px` without horizontal overflow. (Pinned in Task 3)

---

### Task 1: Minimal 3-Entry Sidebar (`buildMinimalNavItems` + `ConsoleShell`)

**Files:**
- Modify: `web/lib/inquiry-v2/agent-workbench-helpers.ts`
- Modify: `web/app/consult-v2/console-shell.tsx`
- Modify: `web/app/consult-v2/console-shell.module.css`
- Test: `web/tests/minimal-nav-ui.test.mjs`

**Interfaces:**
- Produces in `web/lib/inquiry-v2/agent-workbench-helpers.ts`:
  - `export interface MinimalNavItem { id: "personas" | "phone" | "calls"; label: string; href: string; }`
  - `export function buildMinimalNavItems(): MinimalNavItem[]` returning exactly 3 entries:
    1. `{ id: "personas", label: "我的人设", href: "/consult-v2" }`
    2. `{ id: "phone", label: "真机拨号", href: "/consult-v2/phone" }`
    3. `{ id: "calls", label: "通话记录", href: "/consult-v2/calls" }`
  - `export function isMinimalNavActive(pathname: string, item: MinimalNavItem): boolean` (`personas` active on `/consult-v2`, `/consult-v2/home`, and `/consult-v2/agents*`; `phone` active on `/consult-v2/phone*`; `calls` active on `/consult-v2/calls*`)

- [ ] **Step 1: Write failing tests in `web/tests/minimal-nav-ui.test.mjs`**

Assert:
- `buildMinimalNavItems()` returns exactly 3 items with labels `["我的人设", "真机拨号", "通话记录"]` and does NOT contain CRM / 技能市场 / 对比质检 / 公海.
- `isMinimalNavActive("/consult-v2/agents/ag_1", personasItem) === true`, `isMinimalNavActive("/consult-v2", personasItem) === true`, `isMinimalNavActive("/consult-v2/phone", phoneItem) === true`, `isMinimalNavActive("/consult-v2/calls", callsItem) === true`.

- [ ] **Step 2: Run test to verify failure**

Run: `node --test web/tests/minimal-nav-ui.test.mjs`
Expected: FAIL (`buildMinimalNavItems` not exported).

- [ ] **Step 3: Implement `buildMinimalNavItems` & `isMinimalNavActive` and simplify `ConsoleShell` to render only the 3 flat links (zero hover mega-menu popovers)**

- [ ] **Step 4: Run all Node tests to verify pass (confirming zero breakage in existing 153 tests)**

Run: `node --test web/tests/*.test.mjs`
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add web/lib/inquiry-v2/agent-workbench-helpers.ts web/app/consult-v2/console-shell.tsx web/app/consult-v2/console-shell.module.css web/tests/minimal-nav-ui.test.mjs
git commit -m "feat(ui): slim consult-v2 sidebar to 3 core mainline entries"
```

---

### Task 2: Unified「我的人设」Home Page (`web/app/consult-v2/home/page.tsx`)

**Files:**
- Modify: `web/app/consult-v2/home/page.tsx`
- Modify: `web/app/consult-v2/home/home.module.css`
- Test: `web/tests/minimal-nav-ui.test.mjs` (append pure card-summary helper test if extracted)

**Interfaces:**
- Consumes: `POST /api/inquiry-v2/agents` (`action: "from_request"`, `direction: "outbound"`), `GET /api/inquiry-v2/agents`

- [ ] **Step 1: Add pure helper `formatPersonaCardMeta(agent)` test in `web/tests/minimal-nav-ui.test.mjs`** (formats status badge, `system_prompt.length`, and links `/consult-v2/agents/<id>` + `/consult-v2/phone?agent_id=<id>`).
- [ ] **Step 2: Run test to verify failure**
- [ ] **Step 3: Implement unified「我的人设」in `web/app/consult-v2/home/page.tsx`**:
  - Remove outbound/inbound toggle, 6/9-card CRM KPI fetch & section, and the 4 secondary quick-link cards.
  - Top card: clean outbound demand paste textarea + 2 example chips (工作站模板 / 通用外呼模板) + primary button「一键生成外呼人设 →」.
  - Bottom section:「我的人设」grid loaded from `GET /api/inquiry-v2/agents` (with friendly empty state when 0 agents exist); each card shows title, status badge, prompt length,「打开测试」button, and「去拨号」button.
- [ ] **Step 4: Run Node tests & lint**

Run: `node --test web/tests/*.test.mjs && (cd web && npm run lint)`
Expected: PASS, 0 errors.

- [ ] **Step 5: Commit**

```bash
git add web/lib/inquiry-v2/agent-workbench-helpers.ts web/app/consult-v2/home/page.tsx web/app/consult-v2/home/home.module.css web/tests/minimal-nav-ui.test.mjs
git commit -m "feat(ui): unify home demand paste and persona cards into single 我的人设 page"
```

---

### Task 3: 2-Column Agent Workspace (`web/app/consult-v2/agents/[agentId]/page.tsx`)

**Files:**
- Modify: `web/app/consult-v2/agents/[agentId]/page.tsx`
- Modify: `web/app/consult-v2/agents/[agentId]/editor.module.css`
- Test: `web/tests/minimal-nav-ui.test.mjs` (append save-preservation test confirming `serializeAgentSavePayload` retains collapsed advanced fields)

**Interfaces:**
- Consumes: `serializeAgentSavePayload`, `buildOpeningAuditionRequest`, `buildBadCaseRunPayload`, `formatTriageCardView`, `LiveVoiceTestDrawer`

- [ ] **Step 1: Add test in `web/tests/minimal-nav-ui.test.mjs` proving `serializeAgentSavePayload` preserves `advanced_voice`, `skill_ids`, `kb_ids`, and `task_spec` when only `opening_template` is edited**
- [ ] **Step 2: Refactor `web/app/consult-v2/agents/[agentId]/page.tsx` into a clean 2-column layout**:
  - **Top bar**: `← 返回我的人设` (`/consult-v2`) | editable Agent Name |「保存」| prominent primary button「用它打真机电话 →」(`/consult-v2/phone?agent_id=...`).
  - **Left column** (no 6-Tab switcher!):
    1. 开场白模板 + 测试变量（简称/姓氏）+ 预览句 +「一键试听 TTS」；
    2. 静态系统提示词（带 `xxx / 1,200 字` 预算计数）；
    3. 常用护栏开关（5 个对话预设胶囊）；
    4. Default-collapsed `<details>`「▸ 高级语音与防呆参数」（expanding reveals ASR 引擎、TTS 音色、打断/停顿参数、热词等，all still persisted via `serializeAgentSavePayload`）.
  - **Right column** (always visible, replaces hidden middle preview column & slide-out drawer):
    - 2 clean tabs: **「文字 & 坏案例测试」** (boundary buttons + saved bad-case selector + 一键复跑 + PASS/FAIL diff + Plan B「AI 诊断」四桶分诊卡与采纳/回滚) and **「麦克风实时试麦」** (opens/mounts `LiveVoiceTestDrawer` or inline WebRTC mic test; switching away cleanly triggers `onClose`/teardown so mic never leaks).
  - Responsive CSS: stacks to 1 column below `1024px`.
- [ ] **Step 3: Run Node tests, lint, Next.js production build & standalone static sync**

Run:
```bash
node --test web/tests/*.test.mjs
cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static && cd ..
```
Expected: All PASS, 0 lint errors, build & standalone sync OK.

- [ ] **Step 4: Commit**

```bash
git add web/app/consult-v2/agents/[agentId]/page.tsx web/app/consult-v2/agents/[agentId]/editor.module.css web/tests/minimal-nav-ui.test.mjs
git commit -m "feat(ui): simplify agent editor into 2-column workspace with collapsed advanced voice settings"
```

---

### Task 4: Repo Map Sync, Independent Code Review, Full Gates, Local `main` Merge & Cleanup

**Files:**
- Modify: `docs/current/REPO_MAP.md`
- Create: `docs/reports/2026-12-28-ui-minimal-3entry-slimdown.md`

- [ ] **Step 1: Stage new test file, regenerate `docs/current/REPO_MAP.md`, and verify all 3 repo hygiene checks (`map --check`, `test-hygiene`, `check-doc-paths.py`)**
- [ ] **Step 2: Independent Code Review (`/requesting-code-review`)** against `git diff main...HEAD` (verify all 5 Review Focus items, zero broken existing tests, zero lost fields on save); fix any Critical/Important findings via RED→GREEN
- [ ] **Step 3: Fresh full gate run (`/verification-before-completion`)** (`node --test web/tests/*.test.mjs`, `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static`, Python `tests/inquiry` smoke, 3 hygiene checks) and write `docs/reports/2026-12-28-ui-minimal-3entry-slimdown.md`
- [ ] **Step 4: Merge to local `main`, re-verify on `main`, remove worktree `../persona-voice-ui-minimal` and delete merged branch `feat/ui-minimal-3entry` (DO NOT `git push origin main`)**
