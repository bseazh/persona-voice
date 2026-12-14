# Milestone 4 · 活 Agent 双视角自由交互与零部署网页语音 SPEC（M4-live-agent-and-web-voice）

> 更新：2026-12-01 ｜ 来源：`/grill-me` 98% 全分支对齐确认  
> 核心目标：**彻底告别 `/consult-v2` 的写死剧本录播**，升级为**真正由大模型驱动、跨行业零代码、支持你在网页上自由文字对话 + 开口语音模拟打电话（零 LiveKit/Asterisk 折腾）+ 实时看 GoalState 跳动 + 一键写飞书**的完整活 Agent 工作台。

---

## 1. 对齐确认的 5 条产品与架构北极星

1. **最终形态**：全自主双 Agent 闭环（一句话需求 → 澄清授权 → 自主寻源 → 自然对话/外呼 + 动态管目标 → 原话比价表与飞书交付，跨行业不改代码）。
2. **网页活交互视角**：全流程双视角自由对练——左栏你演「买家」给真 Agent A 自由提需求；中/右栏你演「供应商」自由打字或开口说话与真 Agent B 实时对打（同时保留一键切换「AI 扮供应商自动对打」与 `?selftest=1` 0-Token 回归）。
3. **L2 零部署轻量网页语音**：浏览器麦克风录音（按住说话 / 点击开始+静音自动断句）→ 千问 ASR（过 `asr_hotwords.py` 纠偏）→ **同一套 V2 真大脑（`LLM + Goal Manager`）** → `MiniMax moss 24k` 音频返回浏览器自动播放。**不依赖 LiveKit / Asterisk / SIM 网关**，本机浏览器打开就能聊。
4. **跨场景通用性（Profile 优先 + 未知行业动态编译）**：命中内置 Profile（工作站租赁、空压机采购）时复用高精度模板；输入仓库未预写的全新行业需求（如办公室保洁、CNC 定制加工）时，由真 LLM 现场动态编译合法的 `InquiryTaskSpec` + `FieldSpec` 列表并展示给用户确认修改。
5. **闭环与真机边界**：
   - 名单三源：首轮种子 / M5 自主寻源 / 手动添加测试供应商；
   - 交付闭环：聊完一键生成真实核验比价表 + 一键写入飞书多维表格；
   - **L3 真机拨打 `19221659824` 与真实供应商外呼留作独立下一阶段（Milestone 5）**，本轮绝不触发真实拨号。

---

## 2. 分域任务拆解与接口契约（严格按 `OWNERSHIP.json` 并行）

### 2.1 T4.1（`wt-orchestrator`）· 跨场景动态 Schema 编译 + 飞书一键写表接口

- **目录**：`services/inquiry/main_agent/`、`services/inquiry/compare/`、`tests/inquiry/`
- **交付能力**：
  1. **动态行业编译（`main_agent/intake.py`）**：
     - 新增 `parse_requirement_universal(user_text, *, mode="live"|"offline", user_overrides=None) -> IntakeResult`：
       - 先判定是否命中已有 Profile（`workstation_rental` / `equipment_purchase`）；
       - 未命中时（`mode="live"`）调用真 LLM 按 M0 `InquiryTaskSpec` + `FieldSpec` 契约现场生成至少 1 个 `SubjectSpec` 和 4~8 个带 `depends_on`、`order`、`scope` 的 `FieldSpec`，并用 Pydantic 校验 + 1 次错误回喂重试；
       - 返回 `IntakeResult`（含 `clarification_questions <= 3`、`spec`、`matched_profile: str | None`）。
  2. **飞书一键交付函数（`main_agent/auto_report.py`）**：
     - 暴露 `publish_call_results_to_feishu(inquiry_spec, call_results, ranked_rows) -> dict`：
       - 调用已打通的 `compare/feishu_writer.py` 将本次活对话产生的真实 `CallResult` 与任务行写入 `.env` 指定的飞书多维表格（`LARK_APP_TOKEN` / `LARK_TASKS_TABLE_ID` / `LARK_CALLS_TABLE_ID`）；
       - 返回 `{ok, tasks_written, calls_written, wiki_url}`；未配置凭证时优雅降级返回明确提示，不抛未捕获异常。
- **验收标准**：
  - 0-Token 单测覆盖未知行业（如「深圳办公室每日保洁月度报价」）动态编译合法 `InquiryTaskSpec`（Mock LLM 返回 JSON → Pydantic 校验通过 + 可直接喂给 `GoalLedger.from_call_task()`）；
  - 真实 LLM 实测至少 1 个全新行业需求（非工作站/非空压机）生成合法动态目标列表。

---

### 2.2 T4.2（`wt-brain`）· 活对话会话引擎 + 零部署轻量网页语音桥 + O4 延迟优化

- **目录**：`services/inquiry/channels/`、`services/inquiry/phone_agent/`、`tests/inquiry/`
- **交付能力**：
  1. **有状态逐轮活会话驱动（`channels/live_session.py`）**：
     - 提供可 JSON 往返序列化的 `LiveSessionState`（包含 `call_task`, `ledger`, `transcript`, `turns`, `turn_id`, `started_at`, `mode`），方便 Next.js 无状态 API 路由每轮传入/传出：
       - `start_live_session(call_task, mode="live"|"offline") -> {state, opening_text, directive, goal_state}`
       - `step_live_session(state, supplier_text, remaining_seconds=None) -> {state, agent_reply, directive, goal_state, hangup_reason, can_finish, guardrails_triggered}`
       - `finish_live_session(state) -> {call_result, goal_state}`
     - 支持 `mode="live"`（真 LLM `OpenAICompatibleResponder` + `OpenAICompatibleExtractor`，默认关闭 thinking 降延迟）与 `mode="offline"`（确定性单测与 CI 回归）。
  2. **零部署轻量网页语音桥（`channels/web_voice_bridge.py`）**：
     - `transcribe_web_audio(audio_bytes, mime_type="audio/webm") -> {text, raw_text, hotword_fixes}`：
       - 复用 `.env` 里的千问 ASR（或兼容 HTTP ASR 接口，必要时用 `ffmpeg` 转 16k WAV）识别浏览器录制的语音，并自动经过 `phone_agent/asr_hotwords.py` 纠偏专业词（`4070`/`4090`/`7.68TB`/`DDR5-5600`）；
     - `synthesize_web_audio(text) -> {audio_base64, mime_type, duration_ms}`：
       - 调用 MiniMax T2A HTTP/WebSocket 接口，固定使用已验证的 **`moss` 音色、24k 采样率、语速 1.2**，返回 MP3/WAV 的 base64 供浏览器 `<audio>` 直接播放；
     - `voice_turn(state, audio_bytes, mime_type) -> {transcript_text, agent_reply, audio_base64, audio_mime, state, goal_state, latency_ms}`：单次调用完成「听 → 想 + 记账 → 说」，记录各段耗时（ASR / LLM / TTS）。
  3. **同步收掉 O4（降延迟）**：
     - 精简 `prompt_builder.py` 冗长重复描述，并将 responder 上下文窗口收紧至最近 8 轮，确保 `qwen-flash`（关闭 thinking）首包延迟 P95 ≤ 2.0s。
- **验收标准**：
  - 0-Token 单测覆盖 `LiveSessionState` 跨轮序列化/反序列化、红线拦截、乱序回答、替代型号单列与 `web_voice_bridge` Mock 往返；
  - 真实模型冒烟验证 `start → 3 轮自由对话 → finish` 全通且单轮延迟统计写入报告。

---

### 2.3 T4.3（`wt-workbench`）· `/consult-v2` 升级为「活 Agent + 网页语音 + 三源名单 + 一键飞书」+ O1

- **目录**：`web/app/consult-v2/`、`web/app/api/inquiry-v2/`、`web/lib/inquiry-v2/`、`web/lib/feishu-schema.ts`
- **新增 / 升级 API 路由**：
  - `POST /api/inquiry-v2/intake`：支持 `mode: "live" | "offline"`（默认 `live`，`?selftest=1` 仍走 `offline` 保证 0-Token 确定性回归）；
  - `POST /api/inquiry-v2/discover`：调用 M5 `discovery.py` 按需求搜索候选供应商（或回退种子名单）；
  - `POST /api/inquiry-v2/session/start`、`POST /api/inquiry-v2/session/turn`、`POST /api/inquiry-v2/session/finish`：驱动 `LiveTurnSession` 实时多轮文字对话；
  - `POST /api/inquiry-v2/session/voice-turn`：接收浏览器麦克风音频（multipart/form-data 或 base64），调 `web_voice_bridge.voice_turn()` 返回识别文本 + AI 回复文本 + MiniMax 音频 base64 + 最新 `goal_state` + 耗时；
  - `POST /api/inquiry-v2/publish-feishu`：一键将本次比价结果写入飞书多维表格并返回可点击链接。
- **三栏 UI 升级要点**：
  1. **顶栏模式切换**：`活交互（真大模型）` / `离线自测（0-Token）`，保留右上角 `▶ 一键端到端自测` 与 `?selftest=1` 全部断言通过；
  2. **左栏（买家视角）**：输入任意自由需求（支持工作站租赁 / 空压机 / 全新未知行业）→ 展示动态编译出的 `SubjectSpec` 与 `FieldSpec` 目标清单（可确认澄清）；
  3. **中栏（名单三源 + 实时对练聊天窗）**：
     - 名单来源切换：`首轮 4 家种子` / `自主寻源（M5）` / `+ 手动添加测试供应商`；
     - 选中任意一家供应商后，进入**实时多轮聊天窗**：
       - **文字模式**：底部自由输入框（你扮演供应商想怎么答就怎么答），附带「快捷填入测试句」下拉胶囊（如：标准报价 / 未税800 / 4090无货推5080 / 反套预算 / 催付定金）；
       - **🎤 网页语音模式**：一键「按住说话 / 点击开始对话（静音自动发送）」，浏览器 `MediaRecorder` 录音 → 自动显示你的识别文字 → 自动播放 AI 的 MiniMax `moss` 回复语音 + 显示 ASR/LLM/TTS 耗时；
       - 保留「AI 扮供应商自动跑完」切换按钮；
  4. **右栏（实时 GoalState + 比价 + 一键飞书）**：
     - 每聊完一轮，右侧 6 状态 Goal Manager 账本实时高亮变化项；
     - 点击「结束本通并核验」→ 实时生成/刷新四格 60/40 比价表、原话证据展开、待跟进清单，并展示 **`一键写入飞书多维表格`** 按钮与写入后的直达链接。
  5. **同步收掉 O1**：更新 `web/lib/feishu-schema.ts` 的 `FEISHU_BASE_URL` 与 `FEISHU_TABLES.tasks/calls.id` 对齐真实表。
- **验收标准**：
  - `cd web && npm run lint && npm run build` 0 error；
  - `?selftest=1` 离线 13/13 断言保持全绿，且新增活会话桥单测全部通过。

---

## 3. 多域并行依赖与合并顺序

```text
Wave 1（完全并行，零目录冲突）：
  ├── wt-orchestrator：T4.1（动态跨场景编译 + publish_to_feishu）
  └── wt-brain：T4.2（live_session.py + web_voice_bridge.py + O4 降延迟）
         ↓ （两者合并回 feat/inquiry-agent-v2 后）
Wave 2：
  └── wt-workbench：T4.3（/consult-v2 活文字 + 🎤 网页语音 + 名单三源 + 一键写飞书 + O1）
```
