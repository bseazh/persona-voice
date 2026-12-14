# 子域任务卡：Workbench 域（Milestone 7 · T7.3 · Wave 2，待 T7.1 & T7.2 合并后启动）

- **所属分支**：`wt/workbench`
- **必读 SPEC**：`docs/spec/M7-universal-ux-feedback-and-checkpointing.md` 第 2.3 节（T7.3）

## 任务目标
1. 新增 API 路由：`web/app/api/inquiry-v2/tasks/route.ts`、`tasks/[taskId]/route.ts`、`feedback/analyze/route.ts`、`feedback/apply/route.ts` 桥接 SQLite Checkpointer 与跨通话反馈顾问；
2. 升级 `/consult-v2`：
   - 左侧新增历史任务列表（刷新页面自动从 SQLite 恢复任务与对话进度，支持多行业任务切换）；
   - 澄清区升级为单选/多选选项卡卡片 + 自定义输入 + 可勾选/增删的目标芯片；
   - 右侧账本高亮展示 `⚡ 新派生追问`（`is_dynamic=True`）；每聊完一家弹出「跨通话市场反馈建议卡」支持一键同步到后续供应商；
3. 联动 `/consult-v2/voice` 独立流畅语音调试页：支持带 `taskId` 跳转并双向写入同一个 SQLite Checkpointer；
4. 扩展 Playwright E2E 脚本覆盖选项卡澄清、刷新恢复、动态派生、跨通话反馈与语音室联动，截图落盘 `docs/spec/reports/screenshots/`。

## 验收与交付
1. 跑通 `cd web && npm run lint && npm run build` 和 `bash scripts/ci-inquiry-v2.sh --domain workbench`；
2. 输出交付报告 `docs/spec/reports/workbench-m7-universal-ux.md` 并 `git push origin wt/workbench`。
