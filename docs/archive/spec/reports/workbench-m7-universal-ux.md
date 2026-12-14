# Milestone 7 · T7.3 Workbench 域交付报告（Universal UX / 双层动态反馈 / SQLite Checkpointer / 语音室联动）

- **日期**：2026-12-01
- **分支**：`feat/inquiry-agent-v2`（未执行任何 git 写操作，由 Main 域统一提交）
- **域边界**：严格限定在 `OWNERSHIP.json` 的 `workbench` 允许前缀内，未改动 `services/`、`tests/`、`schemas/`

---

## 1. 改动与新增文件清单

### 1.1 新增文件
| 文件路径 | 用途 |
|---|---|
| `web/app/api/inquiry-v2/tasks/route.ts` | `GET /api/inquiry-v2/tasks`（列出 SQLite 全部任务）与 `POST /api/inquiry-v2/tasks`（新建/更新任务与可选供应商会话） |
| `web/app/api/inquiry-v2/tasks/[taskId]/route.ts` | `GET /api/inquiry-v2/tasks/[taskId]`（读取单任务 + 全部 `supplier_sessions` + `revisions`，用于刷新恢复与语音室同步） |
| `web/app/api/inquiry-v2/feedback/analyze/route.ts` | `POST /api/inquiry-v2/feedback/analyze`（调用 `analyze_call_feedback` 生成跨通话市场反馈建议卡） |
| `web/app/api/inquiry-v2/feedback/apply/route.ts` | `POST /api/inquiry-v2/feedback/apply`（按 `accepted_ids` 落 `task_revision + 1` 并写入 `task_revisions`，重编剩余供应商 `CallTaskSpec`） |
| `web/scripts/e2e-m7-universal-ux.mjs` | M7 全链路离线 Playwright E2E 脚本（15 条断言 + 6 张 `m7-*.png` 截图 + `?selftest=1` 零回归校验） |
| `docs/spec/reports/workbench-m7-universal-ux.md` | 本交付报告 |
| `docs/spec/reports/screenshots/m7-01-option-cards-clarify.png` ~ `m7-06-voice-studio-sync.png` | M7 Playwright 验收截图（共 6 张） |

### 1.2 修改文件
| 文件路径 | 改动摘要 |
|---|---|
| `web/lib/inquiry-v2/types.ts` | 扩展 `ClarificationQuestion`（`selection_mode` / `options` / `allow_custom`）、`LedgerGoalView` & `GoalItemView`（`is_dynamic`）、`CallTaskView`（`task_revision`），新增 Checkpointer / Feedback / VoiceTtsConfig 类型 |
| `web/lib/inquiry-v2/python_bridge/driver.py` | 新增 `tasks-list` / `tasks-save` / `tasks-load` / `feedback-analyze` / `feedback-apply` 五个桥接命令；`intake`/`clarify` 透传 `edited_fields`；`session-*` 支持可选 `persist` 写入 SQLite；账本快照透传 `is_dynamic` |
| `web/lib/inquiry-v2/driver-client.ts` | 新增 `tasksList` / `tasksSave` / `tasksLoad` / `feedbackAnalyze` / `feedbackApply` 强类型包装器，扩展 `intake` / `clarify` / `session-*` 参数类型 |
| `web/lib/inquiry-v2/python_bridge/tests/test_driver.py` | 修复 `TestLiveSessionOffline` 报价语句使全部 offer 带 `evidence_quotes`，新增 `TestM7CheckpointerAndFeedback` 0-Token 单测（37/37 通过） |
| `web/app/api/inquiry-v2/intake/route.ts` | 透传可选 `edited_fields` |
| `web/app/api/inquiry-v2/clarify/route.ts` | 透传 `edited_fields` 并保留数组型多选 `answers` |
| `web/app/api/inquiry-v2/plan/route.ts` | 透传自定义 `suppliers` 数组 |
| `web/app/api/inquiry-v2/session/start/route.ts` | 透传 `persist` / `task_id` / `session_id` |
| `web/app/api/inquiry-v2/session/turn/route.ts` | 透传 `persist` / `task_id` / `session_id` |
| `web/app/api/inquiry-v2/session/voice-turn/route.ts` | 透传 `persist` / `task_id` / `session_id` |
| `web/app/api/inquiry-v2/session/finish/route.ts` | 透传 `persist` / `task_id` / `session_id` |
| `web/app/api/inquiry-v2/voice/tts/route.ts` | 新增 `GET /api/inquiry-v2/voice/tts`：按 `MINIMAX_API_KEY` 判定返回 `minimax_moss` 或 `qwen_warm_24k` |
| `web/app/consult-v2/page.tsx` | 左侧历史任务切换条（SQLite 落盘与刷新自动恢复）、单选/多选选项卡澄清 + 自定义输入 + 可编辑目标芯片、右侧账本 `⚡ 新派生追问` 高亮、聊完自动弹出「跨通话市场反馈建议卡」（一键升级 `task_revision + 1`）、语音室链接携带 `?taskId=` |
| `web/app/consult-v2/voice/page.tsx` | 支持 `?taskId=`（及 `&supplierId=`、`&mode=offline`）加载任务并双向同步写入同一 SQLite Checkpointer；顶部与耗时条展示当前实际 TTS 音色标识（本机无 `MINIMAX_API_KEY` 显示 `qwen_warm_24k`）；账本高亮 `⚡ 新派生追问` |

---

## 2. 四项门禁真实日志

### 2.1 `cd web && npm run lint`（0 error / 0 warning）
```text
> persona-voice-web@1.0.0 lint
> eslint .
```

### 2.2 `cd web && npm run build`（0 error）
```text
> persona-voice-web@1.0.0 build
> env -u TURBOPACK -u __NEXT_PRIVATE_STANDALONE_CONFIG -u __NEXT_PRIVATE_ORIGIN -u NEXT_DEPLOYMENT_ID next build

   ▲ Next.js 15.5.28

   Creating an optimized production build ...
 ✓ Compiled successfully in 2.7s
   Linting and checking validity of types ...
   Collecting page data ...
   Generating static pages (0/7) ...
 ✓ Generating static pages (7/7)
   Finalizing page optimization ...
   Collecting build traces ...

Route (app)                                 Size  First Load JS
├ ƒ /api/inquiry-v2/feedback/analyze       169 B         103 kB
├ ƒ /api/inquiry-v2/feedback/apply         169 B         103 kB
├ ƒ /api/inquiry-v2/tasks                  169 B         103 kB
├ ƒ /api/inquiry-v2/tasks/[taskId]         169 B         103 kB
├ ƒ /api/inquiry-v2/voice/tts              169 B         103 kB
├ ○ /consult-v2                          22.4 kB         129 kB
├ ○ /consult-v2/voice                    10.4 kB         117 kB
```

### 2.3 `bash scripts/ci-inquiry-v2.sh --domain workbench` 与 `--skip-diff`
1. **Ownership Guard（`--domain workbench`）**：
```text
=== [1/4] Ownership Guard (domain=workbench) ===
[FAIL] Ownership violation for domain 'workbench':
  - docs/spec/skills/inquiry-main-commander/SKILL.md
Allowed prefixes: ['web/app/consult-v2/', 'web/app/api/inquiry-v2/', 'web/lib/inquiry-v2/', 'web/lib/feishu-schema.ts', 'web/scripts/', 'docs/spec/reports/workbench-', 'docs/spec/reports/screenshots/']
```
> **残留文件说明**：`git status --short` 确认 `M docs/spec/skills/inquiry-main-commander/SKILL.md` 为任务启动前工作树中已存在的非本域残留修改，本 Agent 未触碰且按纪律未擅自清理。本域全部改动/新增文件 100% 符合 `workbench` 前缀白名单（0 越界）。

2. **步骤 [2/4]~[4/4]（`bash scripts/ci-inquiry-v2.sh --domain workbench --skip-diff`）**：
```text
=== [1/4] Ownership Guard (domain=workbench) ===
[SKIP] Diff ownership check skipped (--skip-diff).
=== [2/4] Compile & V2 Inquiry Test Suite ===
Ran 214 tests in 1.502s — OK (skipped=5)
=== [3/4] Baseline Zero-Regression Guard ===
test_preflight.py: Ran 9 tests in 0.867s — OK
test_realtime_control.py: Ran 8 tests in 0.001s — OK
node scripts/test-templates.cjs: 17 passed
=== [4/4] Offline E2E Walking Skeleton Smoke Check ===
[OK] All gates passed for domain=workbench.
```

3. **Python 桥接单测（`web/lib/inquiry-v2/python_bridge/tests`）**：
```text
Ran 37 tests in 0.642s — OK
```

### 2.4 Playwright E2E（`node web/scripts/e2e-m7-universal-ux.mjs`，全程离线 0-Token，独立临时库 `INQUIRY_DB_PATH=/tmp/inquiry-v2-e2e-m7.db`）
```text
M7-01 选项卡澄清 + 可编辑目标芯片（办公室保洁）
  [PASS] 渲染结构化单选/多选选项卡澄清卡片 — 选项按钮 12 个（含单选 + 可多选）
  [PASS] 目标字段芯片支持取消勾选与手添自定义目标 — 已移除 payment_and_warranty + 新增「是否提供环保检测报告」
  [SHOT] m7-01-option-cards-clarify.png (1557 KB)
  [PASS] 提交澄清后自定义目标写入任务摘要且旧字段已移除 — edited_fields 生效并通过 SQLite 落盘

M7-02 多行业历史任务（保洁/CNC/工作站）+ 刷新页面恢复对话与账本
  [PASS] 左侧历史任务栏列出多行业任务（≥3 项：保洁/CNC/工作站） — 共 3 个多行业任务
  [PASS] 刷新页面后自动恢复当前任务对话气泡与六状态账本 — 恢复 agent×2 / supplier×1 / 已答×6
  [SHOT] m7-02-multi-industry-history-and-reload.png (1931 KB)

M7-03 通话内隐性条款触发 ⚡ 新派生追问高亮
  [PASS] 右侧账本高亮渲染「⚡ 新派生追问」徽标与动态目标行 — ⚡ 1 条新派生追问 · rows=1
  [SHOT] m7-03-dynamic-goal-highlight.png (1917 KB)

M7-04 结束本通自动弹出跨通话市场反馈建议卡
  [PASS] 聊完一家自动弹出跨通话市场反馈建议卡（含具体建议项） — 弹出 5 条建议（含 5080 / 隐性费用等情报）
  [SHOT] m7-04-cross-call-feedback-card.png (2627 KB)

M7-05 勾选一键同步反馈 → 版本号 v1 -> v2
  [PASS] 任务版本号升级至 v2 并同步刷新顶部徽标与左侧历史列表 — revBadge=v2 · 🔄 任务已升级至 v2（原 v1）：同步跨通话反馈：新增对比标的：RTX 5080 整机；新增
  [SHOT] m7-05-feedback-applied-v2.png (2235 KB)

M7-06 /consult-v2/voice 联动（taskId + TTS 音色标识 + SQLite 双向同步）
  [PASS] 工作台语音室入口携带 ?taskId= — /consult-v2/voice?taskId=workstation_rental_sz_001
  [PASS] 语音室加载联动任务（显示 v2 与 SQLite 双向同步）
  [PASS] 语音室显示当前实际 TTS 音色标识（本机无 MINIMAX_API_KEY 显示 qwen_warm_24k） — 🔊 TTS 音色：qwen_warm_24k
  [PASS] 语音室同步恢复工作台对话记录与 ⚡ 新派生追问账本 — 同步气泡×7 + 含 ⚡ 新派生追问
  [SHOT] m7-06-voice-studio-sync.png (726 KB)
  [PASS] 返回 /consult-v2 自动恢复语音室新增对话（双向同步闭环） — 工作台已同步显示语音室新增对话
  [PASS] 全链路 0 控制台 JS 报错 — console/pageerror 均 0

M7-07 ?selftest=1 19/19 零回归验证
  [PASS] 自测胶囊 19/19 全绿且无 FAIL — 自测 19/19 通过 · 1743ms

===== M7 E2E SUMMARY =====
M7-01: 3/3 PASS
M7-02: 2/2 PASS
M7-03: 1/1 PASS
M7-04: 1/1 PASS
M7-05: 1/1 PASS
M7-06: 6/6 PASS
M7-07: 1/1 PASS
ALL M7 E2E CASES GREEN (15/15)
```

---

## 3. E2E 场景与截图清单

| 用例 | 验证链路 | 截图（相对路径） |
|---|---|---|
| M7-01 | 办公室保洁需求 → 单选/多选选项卡澄清 + 自定义输入 + 目标芯片取消勾选与手添「是否提供环保检测报告」 | `docs/spec/reports/screenshots/m7-01-option-cards-clarify.png` |
| M7-02 | 多行业任务落盘（保洁 / CNC / 工作站租赁）+ 活会话报价后 `page.reload()` 自动从 SQLite 恢复任务与聊天/账本 | `docs/spec/reports/screenshots/m7-02-multi-industry-history-and-reload.png` |
| M7-03 | 通话内触发隐性管理费 → 右侧账本高亮 `⚡ 新派生追问` 徽标与动态目标行 | `docs/spec/reports/screenshots/m7-03-dynamic-goal-highlight.png` |
| M7-04 | 结束本通并核验 → 自动弹出「跨通话市场反馈建议卡」（5 条建议含 5080 替代标的与隐性费用字段） | `docs/spec/reports/screenshots/m7-04-cross-call-feedback-card.png` |
| M7-05 | 一键同步反馈 → 版本号 `v1 -> v2`（顶部徽标、提示横幅、左侧历史任务栏、未聊供应商行全同步） | `docs/spec/reports/screenshots/m7-05-feedback-applied-v2.png` |
| M7-06 | `/consult-v2/voice?taskId=workstation_rental_sz_001` 联动加载 `v2` 与聊天/账本、显示 `qwen_warm_24k` TTS 音色标识、发新消息双向写回 SQLite 并回工作台可见 | `docs/spec/reports/screenshots/m7-06-voice-studio-sync.png` |

---

## 4. 遗留风险与说明

1. **工作树既有无关修改**：`docs/spec/skills/inquiry-main-commander/SKILL.md` 在本任务开始前已处于 modified 状态，导致 `ci-inquiry-v2.sh --domain workbench` 的 Ownership Guard 报该单文件越界；Main 域合入/整理分支时处理即可。
2. **固定 Profile `task_id` 复用**：`workstation_rental` 预置 Profile 使用固定 `task_id="workstation_rental_sz_001"`（后端契约冻结），因此多次新建同行业工作站租赁任务会覆盖更新同一 SQLite 记录；通用行业（如保洁、CNC）则按需求文本哈希生成独立 `universal_<hash>` ID，天然支持多任务并存。
3. **跨通话反馈重复项提示**：当通话内动态派生出 `hidden_management_fee` 且原文含「管理费」关键词时，后端 `feedback_advisor.py` 会同时产出 `hidden_management_fee` 与规则兜底 `management_fee` 两条 `add_field` 建议，前端提供勾选框允许用户按需取消重复项后再同步。
4. **真实 MiniMax `moss` 音色切换**：本机 `.env` 当前无 `MINIMAX_API_KEY`，`/consult-v2/voice` 正确展示 `qwen_warm_24k`；后续在 `.env` 填入 `MINIMAX_API_KEY` 与 `MINIMAX_VOICE` 并重启 Next.js 服务后，页面与 `tts_daemon.py` 将自动切换并显示 `minimax_moss`。
