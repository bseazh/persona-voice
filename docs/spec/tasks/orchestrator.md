# 子域任务卡：Orchestrator & Report 域（Milestone 7 · T7.2）

- **所属分支**：`wt/orchestrator`
- **必读 SPEC**：`docs/spec/M7-universal-ux-feedback-and-checkpointing.md` 第 2.2 节（T7.2）
- **前置**：等待 Main 域先合入 Wave 0 后 `git rebase origin/feat/inquiry-agent-v2`

## 任务目标
1. 升级 `services/inquiry/main_agent/intake.py`：`ClarificationQuestion` 输出结构化选项卡（`selection_mode: single|multi`, `options: list[str]`, `allow_custom: true`），并支持接收 `edited_fields` 增删目标字段；
2. 新建 `services/inquiry/main_agent/feedback_advisor.py`：实现 `analyze_call_feedback()`（从已完成通话提炼替代型号/隐性费用/缺货等新情报卡片）与 `apply_feedback_suggestions()`（升级 `task_revision + 1` 并更新未聊供应商任务）；
3. 新建零配置 SQLite Checkpointer `services/inquiry/runtime/checkpointer.py`（`data/inquiry-v2.db`，支持 `INQUIRY_DB_PATH` 覆写，提供 task/session/revision 持久化与断点恢复）。

## 验收与交付
1. 补充 0-Token 单元测试覆盖选项卡、跨通话反馈升级与 SQLite 持久化恢复；
2. 跑通 `bash scripts/ci-inquiry-v2.sh --domain orchestrator`；
3. 输出交付报告 `docs/spec/reports/orchestrator-m7-options-feedback-sqlite.md` 并 `git push origin wt/orchestrator`。
