# 子域任务卡：Brain & QA 域（Milestone 7 · T7.1）

- **所属分支**：`wt/brain`
- **必读 SPEC**：`docs/spec/M7-universal-ux-feedback-and-checkpointing.md` 第 2.2 节（T7.1）
- **前置**：等待 Main 域先合入 Wave 0（M0 新增 `SUB_GOAL_SPAWNED` / `is_dynamic`）后 `git rebase origin/feat/inquiry-agent-v2`

## 任务目标
1. `GoalLedger.add_dynamic_goal()` + `StateReducer` 支持 `SUB_GOAL_SPAWNED`（每 Offer 上限 3 条动态子目标，防发散；Tier 2 优先追问）；
2. `event_extractor.py` 识别计划外隐性费用/限制（如管理费、装机费、押三付一、顺丰到付等）并触发 `SUB_GOAL_SPAWNED`；
3. `web_voice_bridge.py` 兼容 `MINIMAX_VOICE` 与 `MINIMAX_TTS_SPEED` 环境变量；
4. 补充 0-Token 单测与 1 轮真实 LLM 动态派生冒烟验证。

## 验收与交付
1. 跑通 `bash scripts/ci-inquiry-v2.sh --domain brain`；
2. 输出交付报告 `docs/spec/reports/brain-m7-dynamic-subgoal.md` 并 `git push origin wt/brain`。
