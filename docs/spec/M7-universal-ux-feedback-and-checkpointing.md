# Milestone 7 · 通用体验、双层动态反馈闭环与持久化记忆 SPEC（M7-universal-ux-feedback-and-checkpointing）

> 更新：2026-12-01 ｜ 来源：`/grill-me` 98% 对齐确认（暂不碰真实 SIM 电话，聚焦网页通用 Agent 完整体验）  
> 借鉴范式：**CopilotKit / Generative UI（结构化选项澄清卡片）** + **LangGraph Checkpointer（零配置 SQLite 持久化与断点续聊）** + **OpenAI Agents SDK（双层动态反馈与任务版本升级）**

---

## 1. 四大核心升级目标

| # | 能力 | 解决什么痛点 | 核心模块 |
|---|---|---|---|
| **1** | **选项卡式反问确认 + 可编辑目标芯片** | 澄清区不再是简陋文本框；任何新行业需求都能弹出 3~4 个点选按钮（单选/多选 + 自定义），选完实时刷新目标清单并允许用户勾选/删改/手加想问的字段 | `intake.py` + `/consult-v2` + `/consult-v2/voice` |
| **2** | **双层动态反馈闭环（通话内 + 跨通话）** | ① **通话内**：对方冒出隐性费用/限制（如“另收 800 管理费”“押三付一”）时，自动派生新子目标并在右侧高亮“⚡新派生追问”；② **跨通话**：聊完一家后，Agent A 自动总结新市场情报（如多家主推 5080），弹选项卡片问用户“是否同步加进后续供应商清单”，点确认即升级 `task_revision + 1` | `goal_manager/` + `main_agent/feedback_advisor.py` |
| **3** | **零配置 SQLite Checkpointer（刷新不丢）** | 对话和账本不再只存浏览器内存；自动落盘 `data/inquiry-v2.db`，支持刷新页面不丢进度、左侧历史任务列表随时切换不同行业任务、断点续聊 | `services/inquiry/runtime/checkpointer.py` |
| **4** | **MiniMax `moss` 真音色接入 & 语音室整合** | 本地 `/consult-v2/voice` 已实现 16k WAV 直编 + Node 直连千问 ASR + 常驻暖启动 `tts_daemon.py` + 分句并行 TTS + 免按键 VAD 打断；补齐 `.env` 的 `MINIMAX_API_KEY` + `MINIMAX_VOICE` 即可无缝切换真 `moss 24k` 音色（并支持在语音调试页查看当前实际音色与热词命中） | `tts_daemon.py` + `web_voice_bridge.py` + `/consult-v2/voice` |

---

## 2. 分域任务拆解与接口契约

### 2.1 Wave 0（Main 域 · 先冻结 M0 增量字段）

在 `services/inquiry/schemas/` 做最小向后兼容扩展（全部带默认值，不破坏现有单测）：
1. `GoalEventType` 新增 `SUB_GOAL_SPAWNED = "SUB_GOAL_SPAWNED"`；
2. `GoalEvent` 新增可选字段 `spawn_label: str | None = None`、`spawn_question_hint: str | None = None`；
3. `GoalInstance` 新增 `is_dynamic: bool = False`（标识通话内动态派生出的追问子目标）。

---

### 2.2 Wave 1（`wt-brain` + `wt-orchestrator` 完全并行）

#### T7.1（`wt-brain`）· 通话内动态派生子目标 + 流畅语音室回归
- **目录**：`services/inquiry/goal_manager/`、`services/inquiry/phone_agent/`、`services/inquiry/channels/`、`tests/inquiry/`
- **交付**：
  1. `GoalLedger.add_dynamic_goal(offer_id, field_id, label, question_hint, evidence)` + `StateReducer` 处理 `SUB_GOAL_SPAWNED`：
     - 同一 `offer_id` 下动态子目标上限 3 条（防无限派生发散）；
     - 优先级设为 `REQUIRED`，在 `Tier 2`（当前 Offer 就近补齐）自动被下轮优先追问；
  2. `event_extractor.py` 识别计划外隐性条款/限制（如“另收管理费/装机费”“押三付一”“只能顺丰到付”“需签最低两年代维”），发射 `SUB_GOAL_SPAWNED` 事件；
  3. 同步确保 `web_voice_bridge.py` 也兼容 `MINIMAX_VOICE`（不止 `MINIMAX_VOICE_ID`）和 `MINIMAX_TTS_SPEED`。
- **验收**：0-Token 单测覆盖动态子目标派生、上限 3 条防发散、Tier 2 优先追问与核销；真实 LLM 冒烟验证 1 通含隐性费用的对话成功派生并追问。

#### T7.2（`wt-orchestrator`）· 结构化澄清选项卡 + 跨通话反馈顾问 + SQLite Checkpointer
- **目录**：`services/inquiry/main_agent/`、`services/inquiry/runtime/`、`tests/inquiry/`
- **交付**：
  1. **结构化选项卡澄清（`main_agent/intake.py`）**：
     - `ClarificationQuestion` 扩展结构化选项：`selection_mode: "single" | "multi"`、`options: list[str]`（3~4 个精选选项）、`allow_custom: bool = True`；
     - 无论内置 Profile 还是全新未知行业（保洁/CNC/团建/任意输入），均输出带清晰选项的澄清卡片，且允许用户直接传 `edited_fields` 增删目标字段；
  2. **跨通话市场反馈顾问（`main_agent/feedback_advisor.py`）**：
     - `analyze_call_feedback(inquiry_spec, completed_results) -> list[FeedbackSuggestion]`；
     - 当已聊完的供应商出现计划外替代型号（如 5080）、普遍缺货或动态派生出的新隐性费用时，生成结构化建议卡片（`id`, `title`, `reason`, `action_type: "add_subject" | "add_field" | "relax_constraint"`, `payload`）；
     - `apply_feedback_suggestions(inquiry_spec, accepted_ids, suggestions) -> InquiryTaskSpec`：生成 `task_revision + 1` 的新版本任务并重新编译剩余未聊供应商的 `CallTaskSpec`；
  3. **零配置 SQLite Checkpointer（`runtime/checkpointer.py`）**：
     - 默认数据库路径 `data/inquiry-v2.db`（支持环境变量 `INQUIRY_DB_PATH` 覆写，单测用 `:memory:` 或 `/tmp`）；
     - 3 张表：`inquiry_tasks`（task_id, title, profile_id, revision, spec_json, updated_at）、`supplier_sessions`（session_id, task_id, supplier_id, status, state_json, result_json, updated_at）、`task_revisions`（id, task_id, revision, change_summary, created_at）；
     - 暴露 CRUD：`save_task` / `list_tasks` / `load_task` / `save_session` / `load_sessions` / `append_revision`。
- **验收**：0-Token 单测覆盖选项卡结构、跨通话反馈建议→版本 +1、SQLite Checkpointer 持久化与断点恢复。

---

### 2.3 Wave 2（`wt-workbench` · 前端整合 + Playwright E2E 回归）

#### T7.3（`wt-workbench`）· 选项卡澄清 UI + 双层反馈交互 + 左侧历史任务栏 + 语音室联动
- **新增 / 升级 API 路由**（`web/app/api/inquiry-v2/`）：
  - `GET/POST /api/inquiry-v2/tasks`、`GET /api/inquiry-v2/tasks/[taskId]`：接入 SQLite Checkpointer，刷新页面自动恢复当前任务与全部对话记录；
  - `POST /api/inquiry-v2/feedback/analyze`、`POST /api/inquiry-v2/feedback/apply`：聊完一家自动拉取跨通话反馈建议卡片，点「同步到后续供应商」升级版本号；
- **前端界面升级**（`/consult-v2` 与 `/consult-v2/voice`）：
  1. **左侧历史任务切换条**：随时新建任务或切回历史询价任务（工作站租赁 / 办公室保洁 / CNC 加工），刷新页面不丢任何聊天记录与账本；
  2. **选项卡式澄清卡片 + 可编辑目标芯片**：每个澄清问题渲染成直观的单选/多选卡片按钮 + 自定义输入；下方目标字段以芯片展示，支持勾选/移除或手添 1 条自定义目标；
  3. **实时动态反馈可视化**：通话中出现 `is_dynamic=True` 目标时，右侧账本高亮展示 **`⚡ 新派生追问`**；每聊完一家供应商，自动弹出 **跨通话市场反馈建议卡** 供一键勾选同步；
  4. **语音室 `/consult-v2/voice` 联动**：支持直接携带 `taskId` 从 `/consult-v2` 跳转进入语音调试室，对话记录与账本自动双向同步到同一个 SQLite Checkpointer，且显示当前实际 TTS 音色（`minimax_moss` vs `qwen_warm_24k`）。
- **验收**：`cd web && npm run lint && npm run build` 0 error + Playwright E2E 扩展覆盖「选项卡澄清 → 刷新页面恢复状态 → 动态派生追问高亮 → 跨通话反馈同步 → 语音调试室联动」，截图落盘并更新飞书 Wiki！

---

## 3. MiniMax `moss` 真音色生效清单（用户仅需填 2 行 `.env`）

代码（`web_voice_bridge.py` + `tts_daemon.py`）已内置优先调用 MiniMax `t2a_v2`。只需在本地和 `haizhao` 的 `.env` 中补充：
```env
MINIMAX_API_KEY=<你的 MiniMax API Key>
MINIMAX_VOICE=moss_audio_ce44fc67-7ce3-11f0-8de5-96e35d26fb85
MINIMAX_TTS_SPEED=1.2
```
填完重启本地 `next dev` 后，`/consult-v2/voice` 右下角耗时条会自动显示 `minimax_moss`，立即切为真 `moss 24k` 音色。
