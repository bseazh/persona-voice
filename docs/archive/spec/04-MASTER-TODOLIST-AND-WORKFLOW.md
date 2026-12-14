# 任务驱动总控 TodoList 与 PRD→SPEC 开发全流程（04-MASTER-TODOLIST-AND-WORKFLOW）

> 更新：2026-11-30 ｜ 军团主控机：`ssh haizhao`（`/Users/haizhao/project/phone`，CLI：`cc-d`）  
> 核心回答：**“我们现在走到哪了？下一步具体做什么？每个域按什么流程开发和验收？”**

---

## 一、标准开发闭环流程（PRD → SPEC → 编码 → 门禁 → 合并）

所有需求必须严格走以下 6 步，**禁止跳过 SPEC 直接让无头 AI 盲写代码**：

```text
1. 用户向 Main 域提需求
        ↓
2. Main 域对照《用户端认知地图》定位阶段，必要时更新 M0 Schema（仅 Main 域可改）
        ↓
3. Main 域拆出子域任务卡写入 docs/spec/tasks/<domain>.md，并推送 feat/inquiry-agent-v2
        ↓
4. Main 域通过 `scripts/legion-tmux.sh dispatch <domain> "..."` 唤醒对应 Worktree 的 cc-d
        ↓
5. 子域 cc-d 编码 → 强制跑 `bash scripts/ci-inquiry-v2.sh --domain <domain>` → 写交付报告到 docs/spec/reports/ → push 分支
        ↓
6. Main 域审报告 → 跑全量回归与 L1 Demo → `git merge --no-ff wt/<domain>` → 更新本 TodoList 并向你汇报
```

---

## 二、全局任务驱动 TodoList（实时状态）

### ✅ Milestone 0 · V2 骨架与规格冻结（已完成）
- [x] **T0.1** 仓库边界隔离与历史实验降噪（[REPO_BOUNDARY.md](REPO_BOUNDARY.md)）
- [x] **T0.2** 总控模块地图与多 Worktree 分域规范（[00-MODULE-MAP.md](00-MODULE-MAP.md)）
- [x] **T0.3** M0 通用业务协议 + 工作站租赁/空压机双 Profile（[M0-schemas.md](M0-schemas.md)）
- [x] **T0.4** M1 精简确定性 Goal Manager（6 状态 + 多 Offer 隔离 + Tier 0–4 无权重选择器）
- [x] **T0.5** M2/M3/M4(最小版)/M6 代码落地 + L1 12 场景全绿（20/20）+ 离线端到端 Demo 跑通

### ✅ Milestone 1 · 无头军团落户 `haizhao` & L1 真实大模型端到端跑通（2026-11-30 全部完成）
- [x] **T1.1** 落盘认知地图、总 TodoList、`OWNERSHIP.json`、Main/Worker Skill、Tmux 与门禁脚本（commit `e9bee4e`）
- [x] **T1.2** `feat/inquiry-agent-v2` 已推送 GitHub；`/Users/haizhao/project/phone` 下 4 个 Worktree、共享 `.venv-agent` 与 `.env` 就绪，`inquiry-legion` Tmux 军团 6 窗口运行
- [x] **T1.3（`wt-brain`，merge `c193abc`）** L1 真实大模型压测跑通：qwen-flash 真实 AI-vs-AI 12 场景 **11/12（91.7%）**，基线 2/12 → 八轮提示词/hybrid grounding 迭代 → 11/12；**三红线零违规**（0 虚构报价 / 0 预算泄露 / 0 越权下单）；extractor 均延迟 ~6-7s/轮、responder ~2-3s/轮；报告 [brain-m1-live-l1.md](reports/brain-m1-live-l1.md)（含逐场景延迟表与 JSON 产物）
- [x] **T1.4（`wt-orchestrator`，merge `b1ffe01`）** `intake.py` 新增 `parse_requirement_llm()` LLM 澄清解析（离线确定性解析保留、多轮澄清、`clarifications ≤ 3`）；`grounded_verifier.py` 补齐 `invoice_type/payment_terms/stock_quantity/earliest_ship_date` 原话核验；+29 个 0-Token 跨场景用例；报告 [orchestrator-m1-intake-verifier.md](reports/orchestrator-m1-intake-verifier.md)
- 合并后 Main 域全局门禁 `ci-inquiry-v2.sh --domain main --skip-diff` 4/4 全绿

### ✅ Milestone 2 · L2 网页 LiveKit 语音联调与交付补齐（2026-11-30 全部完成）
- [x] **T2.1（`wt-brain`，merge `f2acd4e`）** L2 语音路径端到端闭环：extractor 全程异步旁路（回复 <0.1s 返回，不等提取）；**关键工程发现：qwen3 默认 thinking 使首包延迟放大 ~20 倍，显式关闭后 responder 首包 p50=1.87s 达标**（p95=3.43s 未达，归因服务端 TTFT 抖动 + 长 prompt prefill，已列 M3 前改进）；ASR 热词真实音频往返「四零七零→4070」等 7/7 + 口语修复 5/5；barge-in 打断不丢账；脚本驱动完整通话四格表数字全对 + 三红线 0 违规；报告 [brain-m2-livekit-l2.md](reports/brain-m2-livekit-l2.md)
- [x] **T2.2（`wt-orchestrator`，merge `fb10d02`）** 飞书多维表格写入层 `compare/feishu_writer.py`（字段镜像 `feishu-schema.ts`）+ 一条命令自动出表 `main_agent/auto_report.py` + 17 个 0-token 用例；真实探测确认凭证缺位，按分级验收 B 交付，**用户开通 5 步清单见报告 §3**；报告 [orchestrator-m2-feishu-writer.md](reports/orchestrator-m2-feishu-writer.md)
- [x] **T2.3（`wt-discovery`，merge `c69d3a3`）** 五步供应商发现流水线（搜索→正文剪枝→号码核验→去重留痕→封闭 4 类）+ 三表 ledger 可回溯 + 35 个 fixture 用例 + 「引擎零场景词」源码红线自检；SerpApi 凭证就绪后即升级 A 级验收（预算 <$0.5/任务）；报告 [discovery-m2-supplier-pipeline.md](reports/discovery-m2-supplier-pipeline.md)
- 合并后 Main 域全局门禁 `ci-inquiry-v2.sh --domain main --skip-diff` 4/4 全绿；**跨域待用户办理**：飞书凭证（orchestrator 报告 §3）、SerpApi 凭证（discovery 报告 §2）、deepseek 402 欠费（.env 默认模型，brain 报告 §9.6）

### 🔥 Milestone 3 · 新版极简工作台 UI & L3 真实 SIM 首单交付（T3.1 已完成 · 2026-11-30）
- [x] **T3.1（`wt-workbench`，merge `0a32a3b`）** consult-v2 极简三栏任务工作台交付：左栏对话澄清（intake + ≤3 问多轮合并）/ 中栏授权执行（名单+红线面板+L1 离线演练 GoalState 进度）/ 右栏 GoalState 六状态卡 + 60/40 四格比价表 + 原话证据展开 + 待跟进清单；Next.js API 桥（`web/app/api/inquiry-v2/` 4 路由 → python driver，0-Token 确定性）；内置 `?selftest=1` 自测钩子 13/13 通过；lint 0 error + build 成功（老 `/consult` 回归完好，两套页面并存）；16 个桥单测 + 域门禁 4/4 全绿；报告 [workbench-m3-consult-v2.md](reports/workbench-m3-consult-v2.md)
### ✅ Milestone 4 · 活 Agent 双视角自由交互 + 零部署网页语音 + 跨场景动态 Schema（2026-11-30 无人值守全部完成 · SPEC 见 [M4-live-agent-and-web-voice.md](M4-live-agent-and-web-voice.md)）
- [x] **T4.1（`wt-orchestrator`，merge `51f6024` 之前为独立提交 `367ce06`）** `parse_requirement_universal()` 三路径动态编译（Profile 命中 0-token → offline 确定性模板 → live 真 LLM 现场编译 + Pydantic 严格校验 + 1 次错误回喂 + 双失败兜底）+ `publish_call_results_to_feishu()` 一键写表（缺凭证 dry-run 优雅降级）；+14 个 0-token 用例；真实 qwen-flash 实测保洁/CNC 两个全新行业一次通过（8~9s，产物直喂 `GoalLedger`）；报告 [orchestrator-m4-dynamic-schema-feishu.md](reports/orchestrator-m4-dynamic-schema-feishu.md)
- [x] **T4.2 + O4（`wt-brain`，merge `6bf50f2`）** `LiveSessionState` JSON 往返 + start/step/finish（live/offline 双模式）+ `web_voice_bridge`（千问 ASR+热词 / MiniMax moss 24k 缺 key 自动 qwen TTS 降级 / 单次 voice_turn 分段耗时）；**O4 首包 P95 3.43s → 0.435s**（prompt 瘦身 + turns 12→8）；冒烟抓修跨轮 anchor 序列化真 bug + 回归用例；报告 [brain-m4-live-session-voice.md](reports/brain-m4-live-session-voice.md)
- [x] **T4.3 + O1（`wt-workbench`）** `/consult-v2` 真活 Agent 双视角工作台（顶栏活/离线切换 · 名单三源 · 自由聊天+快捷胶囊 · 🎤 按住说话+静音断句+自动播报 · AI 自动对打 · 六状态账本实时跳动 · 一键写飞书）+ 8 条新 API 路由（driver 4→12 子命令）；`?selftest=1` 13→**19/19 全绿**；桥单测 16→**35**；lint/build 0 error；**O1** `feishu-schema.ts` 对齐 wiki base + 真实表 ID；报告 [workbench-m4-live-voice-ui.md](reports/workbench-m4-live-voice-ui.md)
- 合并后 Main 域全局门禁 150 tests OK + web lint/build 0 error；**OWNERSHIP.json 放开 brain/orchestrator `tests/inquiry/` 通用前缀**（M4/M5 两轮同因卡门禁的滞后修复）

### 🔥 Milestone 5 · 四大自动化测试集、合成音频闭环与自检自愈（无人值守第 2 站 · SPEC 见 [M5-adversarial-eval-and-audio-regression.md](M5-adversarial-eval-and-audio-regression.md)）
- [x] **T5.1（`wt-brain`，merge `d8e7deb`）** 25 场景地狱级对抗集第七轮全量 **25/25 = 100%**（门禁 ≥92%），幻觉报价 = 0、三红线 = 0；历轮对抗驱动引擎加固 E1–E12（evidence 净化/早期轮重放丢弃/中文金额归一/替代多槽位等）；成本 ¥0.0901/113 调用；报告 [brain-m5-adversarial-audio.md](reports/brain-m5-adversarial-audio.md)
- [x] **T5.2（`wt-orchestrator`，merge `51f6024`）** 4 大全新跨行业盲测 **4/4 全过**（C01 保洁动态 7 字段 / C02 CNC 8 字段 / C03 空压机 Profile 命中 / C04 团建 8 字段，真实 qwen-flash 编译+对话+grounded 断言）；**发现并修复 verifier 域 canonical 字段白名单这一真跨行业硬编码**（动态字段 grounded 原话透传，canonical 场景零变化）；零硬编码门禁 8 行业词 grep 0 命中常驻 CI；串行限速 + 成本 ¥0.059/22 调用；报告 [orchestrator-m5-cross-industry-feishu.md](reports/orchestrator-m5-cross-industry-feishu.md)
- [x] **T5.3（`wt-brain`，同上）** 合成音频闭环 **专业词 18/18 = 100%**（门禁 ≥95%）、回复音频全部合法、**LLM 首包 P95 = 729ms**（门禁 ≤2.0s）；MINIMAX_API_KEY 缺失走 qwen TTS fallback 并如实分列 requested/actual；ASR≈1.0s / TTS≈1.0s 分段延迟落表；成本 ¥0.0646
- [x] **T5.4（`wt-orchestrator`，同上）** 飞书幂等：Mock 6 用例（复合键 `(任务编号,公司,型号)` 幂等、缺字段填「待确认」、缺凭证降级）+ **真实 `[AUTOTEST]` 写→读回逐字核验→删→读回零残留**四步闭环（`reczz28fzSQ306KZ`，finally 兜底删除）

### 🔥 Milestone 6 · Playwright 浏览器 E2E 验收、O3 清理与总战报（无人值守第 3 站 · SPEC 见 [M6-playwright-e2e-and-polish.md](M6-playwright-e2e-and-polish.md)）
- [x] **T6.1（`wt-workbench`）** Playwright chromium headless（1600×1000 @2x）跑通 5 条 E2E 用例 **19 项断言全绿**（01 离线自测 19/19·1395ms / 02 活文字 3 轮+账本已答×5 / 03 保洁动态 Schema 0 显卡字样 / 04 语音控件 Mock 链路 ASR-LLM-TTS 分段耗时+真实播放 / 05 一键写飞书 dry-run 0 行真实写表+0 JS 报错），高清截图落盘 `docs/spec/reports/screenshots/01..05-*.png`；报告 [workbench-m6-playwright-e2e.md](reports/workbench-m6-playwright-e2e.md)
- [x] **T6.2（Main 域）** O3 已修复（commit `5eab5f4`，CI 第 4 步 demo 产物落盘 `/tmp/inquiry-ci-smoke`，跑完全量门禁工作区零污染）；统一总战报 [AUTONOMOUS-M4-M6-SUMMARY.md](reports/AUTONOMOUS-M4-M6-SUMMARY.md)（成本账本/指标总表/冻结项/开箱指引）+ 3 张 HTML 信息图渲染 PNG + 图文版发布飞书 Wiki，已推送 `origin/feat/inquiry-agent-v2`

### 🔥 Milestone 7 · 通用体验、双层动态反馈闭环与持久化记忆（✅ 2026-12-01 模式 B 蜂群并行完成 · SPEC 见 [M7-universal-ux-feedback-and-checkpointing.md](M7-universal-ux-feedback-and-checkpointing.md)）
- [x] **T7.0（Main 域 · Wave 0，commit `2af174c`）** 冻结 M0 增量契约：`GoalEventType.SUB_GOAL_SPAWNED`、`GoalEvent.spawn_label/spawn_question_hint`、`GoalInstance.is_dynamic`；`test_schemas.py` 5→**9 passed**
- [x] **T7.1（`wt-brain` · Wave 1，commit `6a6229e`）** 通话内动态派生子目标（`add_dynamic_goal` 每 Offer 上限 3 条防发散、Tier 2 动态优先追问与核销）+ 事件提取器 5 类隐性条款规则/LLM 双通道（管理费/装机费/押三付一/顺丰到付/最低租期）+ `web_voice_bridge.py` 兼容 `MINIMAX_VOICE` 别名与 `MINIMAX_TTS_SPEED`；新增单测 26/26 + 回归 12/12；qwen 真实 LLM 冒烟成功派生「管理费」追问（¥0.0027）；报告 [brain-m7-dynamic-subgoal.md](reports/brain-m7-dynamic-subgoal.md)
- [x] **T7.2（`wt-orchestrator` · Wave 1，commit `e3a27b6`）** 选项卡式结构化澄清（`selection_mode/options/allow_custom` + `edited_fields`，覆盖未知行业）+ 跨通话反馈顾问 `feedback_advisor.py`（`analyze_call_feedback`/`apply_feedback_suggestions` → `task_revision + 1` 并重编译）+ 零配置 SQLite Checkpointer（3 表 CRUD + `INQUIRY_DB_PATH` 覆写 + 断点恢复）；新增单测 22 + 回归 30 = **52/52**；博查真实寻源 **A 级**（8 家带号码供应商 ≥5）；顺带修复 `.gitignore` `runtime/` 误伤 `services/inquiry/runtime/` Python 包（根锚定）；报告 [orchestrator-m7-options-feedback-sqlite.md](reports/orchestrator-m7-options-feedback-sqlite.md)
- [x] **T7.3（`wt-workbench` · Wave 2）** 4 条新 API 路由（`tasks`/`tasks/[taskId]`/`feedback/analyze`/`feedback/apply`）+ `/consult-v2` 左侧 SQLite 历史任务栏·刷新恢复·单/多选选项卡澄清卡·可编辑目标芯片·`⚡新派生追问` 高亮·跨通话反馈建议卡一键同步 + `/consult-v2/voice?taskId=` 双向持久化联动 + TTS 音色标识（`qwen_warm_24k`/`minimax_moss`）；lint/build **0 error**；Playwright E2E（离线 0-Token）**15/15 PASS + 自测 19/19 + 0 JS 报错**，6 张截图落盘 [screenshots/](reports/screenshots/)（m7-01~06）；报告 [workbench-m7-universal-ux.md](reports/workbench-m7-universal-ux.md)
- 合并后 Main 域全局门禁：`ci-inquiry-v2.sh --domain main` **214 tests OK（skipped=5）** + 基线 9 + 模板 17 + 离线 E2E smoke 全过；真 `moss 24k` 音色仅需用户在 `.env` 填 `MINIMAX_API_KEY`/`MINIMAX_VOICE`/`MINIMAX_TTS_SPEED` 三行即生效

### ⏭️ Milestone 8 · L3 真实 SIM 外呼验收与首单交付（人工授权门禁）
- [ ] **T8.1（原 T7.1 · Main 域 + 人工授权）** 先拨白名单测试号 `19221659824` 真机演练 → 确认后放行首轮直拨供应商号码 → 首单真实外呼交付飞书比价表（**严禁无头 AI 自动执行**）

### 📋 其余非阻塞优化项
- [ ] **O2（`wt-orchestrator`）** 逐字稿附件真传：按飞书 drive 上传拿 `file_token` 后写 attachment 列

---

## 三、现阶段你具体要做什么？（3 步极简动作）

环境初始化完成后，你只需要在 `haizhao` 上做 3 件事：
1. **拉起军团 Tmux**：`ssh haizhao` 后执行 `bash /Users/haizhao/project/phone/persona-voice/scripts/legion-tmux.sh start`
2. **只和 `main` 窗口对话**：进入 Window 0 (`main`)，对 `cc-d` 说：
   > “请按 `.claude/skills/inquiry-main-commander/SKILL.md` 启动 Milestone 1，先派发 `docs/spec/tasks/brain.md` 和 `docs/spec/tasks/orchestrator.md` 给对应子域跑起来。”
3. **只看结果与验收报告**：等子域 Push 并生成 `docs/spec/reports/*.md` 后，由 Main 域自动跑 `ci-inquiry-v2.sh` 审核合并并向你汇报最终 L1 真实模型比价效果。
