# 前端极简 3 入口瘦身验收报告

- **日期：** 2026-12-28
- **分支：** `feat/ui-minimal-3entry`（独立 worktree `../persona-voice-ui-minimal`，基线 `bea2dc9`）
- **蓝图：** `docs/superpowers/plans/2026-12-28-ui-minimal-3entry-slimdown.md`

## 1. 交付任务与提交记录

| Task | 内容 | Commit |
|---|---|---|
| Task 1 | 3 入口极简侧边栏：`buildMinimalNavItems()` / `isMinimalNavActive()` 与 `ConsoleShell` 扁平化（`我的人设` / `真机拨号` / `通话记录`，移除悬停 mega-menu，保留旧导出与全部后端/二级路由文件）+ `web/tests/minimal-nav-ui.test.mjs` | `66122ee` |
| Task 2 | 合并「我的人设」首页（`web/app/consult-v2/home/page.tsx`）：移除外呼/呼入切换、CRM KPI 网格与 4 张次级快捷卡，顶部保留需求粘贴生成外呼人设，底部展示人设卡片网格（「打开测试」/「去拨号」）及空态/错误重试处理 + `formatPersonaCardMeta` 单测 | `4c6496b` |
| Task 3 | 双栏人设工作区（`web/app/consult-v2/agents/[agentId]/page.tsx`）：移除 6-Tab 切换，左栏 4 项核心控制（开场白+空变量 TTS 试听、`<=1,200` 字系统提示词、5 预设护栏、默认折叠 `<details>`「高级语音与防呆参数」），右栏常驻双页签（「文字 & 坏案例测试」含 Plan B 4 桶诊断与「麦克风实时试麦」），`<1024px` 自动单栏堆叠 | `56e2369` |
| Task 4 | 同步 `docs/current/REPO_MAP.md`、全分支独立 Code Review、全量门禁复跑、更新 `AGENTS.md` 网页测试基线计数（157）与本验收报告、合并回本地 `main` 并清理 worktree | `a0d68ae` 及本报告提交 |

## 2. 独立 Code Review 结论（5 项 Review Focus 全绿）

- **Whole-Branch Verdict：** `Ready to merge`（Critical: `0`，Important: `0`）。
- **5 项 Review Focus 核验：**
  1. **子路由高亮：** `/consult-v2/agents/ag_123` 高亮「我的人设」（`/consult-v2`），`/consult-v2/phone?agent_id=ag_123` 高亮「真机拨号」，`/consult-v2/calls` 高亮「通话记录」，且无前缀误匹配。
  2. **零空态崩溃：** `GET /api/inquiry-v2/agents` 返回 `[]` 或异常时，首页正常渲染空态/重试状态，`formatPersonaCardMeta` 对缺省字段安全兜底。
  3. **折叠高级参数保存不丢字段：** 折叠 `<details>` 时修改 `opening_template` 保存，仍通过 `serializeAgentSavePayload(agent)` 完整保留 `advanced_voice`、`skill_ids`、`kb_ids` 与 `task_spec`（已由 `web/tests/minimal-nav-ui.test.mjs` 锁定）。
  4. **切换试麦页签自动释放麦克风：** 从「麦克风实时试麦」切回「文字 & 坏案例测试」时置 `voiceDrawerOpen(false)`，驱动 `LiveVoiceTestDrawer` `useEffect` 执行 `teardown()`（停音轨、关 `AudioContext`、断开 LiveKit）。
  5. **窄屏响应式：** `.twoCols` 使用 `minmax(0, ...)` 并在 `<=1024px` 堆叠为 `1fr`，`.personaGrid` 按 `3 → 2 → 1` 自适应。
- **非破坏性保证：** 后端 API 路由与 `crm/`、`skills/`、`eval/`、`workbench/`、`lines/` 页面文件零删除。

## 3. 门禁与卫生检查结果

| 检查项 | 命令 | 实测结果 |
|---|---|---|
| Web Node 单测 | `node --test web/tests/*.test.mjs` | `# tests 157` / `# pass 157` / `# fail 0` |
| Web Lint | `cd web && npm run lint` | `0 errors`（3 条既有无关 warning） |
| Web 构建与静态同步 | `cd web && npm run build && cp -r .next/static .next/standalone/.next/static` | 构建成功且静态资源已同步 |
| Python 日常回归 | `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q` | `Ran 924 tests` / `OK (skipped=5)` |
| 三项仓库卫生 | `check_repo.py test-hygiene` / `check_repo.py map --check` / `check-doc-paths.py` | 全部 `[OK]`（0 豁免文件） |

## 4. 下一步

- 已合并至本地 `main`（**未执行 `git push origin main`**，未拨打任何电话），等待人工验收。
