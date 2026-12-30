# 仓库架构文件索引与提示词归属规范

> **第一原则：如无必要、勿增实体。**  
> 新增功能或修问题前，先查本索引——能归入已有模块绝不新开碎文件；新增/合并/删除核心文件必须同步更新本表。

---

## 一、提示词与话术 3 点归属（严禁散落硬编码）

全仓面向供应商的话术与提示词**只允许存在于以下 3 个合法位置**，其余文件禁止新增业务话术或书面腔（如「贵司」「用这个号加您」）：

| 归属层 | 唯一权威文件 | 负责什么 |
|---|---|---|
| **1. 业务目标与场景准则** | `services/task/profiles/*.json` 与 `services/task/profiles/packs/*.md` | 业务档案定义核心 Goal / 买方人设；热插拔 Markdown 提示词包（如 `packs/spoken_base.md` 通用口语底座、`packs/workstation_rental_dual.md` 云蝠规范人设）直接驱动主脑 |
| **2. 静态系统提示词** | `services/conversation/prompt_builder.py` | 唯一主脑系统头拼装（身份 + 标的 + 非空人设底牌 + 护栏 + 档案偏好/准则，整通 ≤1,200 字） |
| **3. 统一上下文与事实卡** | `services/conversation/context.py` | 唯一 4 槽位装配 Deep Module（`assemble_turn_context` / `AssembledTurnContext`）与单次扫描结构化事实卡 `SituationCard`（含原 `turn_mode.py` 的 `DialogueBudget` 提及预算；`turn_mode.py` 已于 2026-12-22 合并删除） |

> 兜底：若需要 0ms 实时口语清洗与 `<r>...</r>` 隐藏判读剥离，统一放 `services/conversation/de_robotize.py`；线路保护固定短句（如 3 次连喂挂断）统一放 `services/conversation/rules.py`。

---

## 二、核心文件职责速查表

### 1. 大脑前一步：需求解析与任务编译（`services/task/`）
| 文件 | 一句话职责 |
|---|---|
| `services/task/main_agent/intake.py` | 自由文本需求解析与 DeepSeek 动态编译（含去 AI 味口语约束、核心 Goal 校验、联系人姓氏人设提取、`extract_asr_hotwords` 自动热词抽取） |
| `services/task/main_agent/compiler.py` | 将 `InquiryTaskSpec` + 供应商列表编译为逐通 `CallTaskSpec` |
| `services/task/schemas/buyer_facts.py` | 买方反问底牌与人设契约（姓氏、来电原因、同事加微信模式、备注、时效） |
| `services/task/schemas/prompt_config.py` | 档案 `guidelines` / `preferences` / 模块化 `conversation_presets` / `skill_overrides` 契约 |
| `services/task/profiles/plc_replacement.json` | PLC 国产替代场景档案（核心 Goal + 默认人设 + 8 条准则） |
| `services/task/profiles/workstation_rental_dual.json` | 工作站双档租赁场景档案 |
| `services/task/runtime/checkpointer.py` | SQLite 询价任务队列、演练会话、P3 质检/对比矩阵（`qa_reports`、`eval_runs`）、P1 跨通记忆（`supplier_memories`）、P2 Skill/插件配置（`skill_groups`、`skill_items`、`plugin_configs`）与 P4 CRM/重呼/触达/KB 审核（`crm_leads`、`crm_blacklist`、`redial_jobs`、`outreach_logs`、`kb_candidates`）；Core-4Loop 增量 `eval_scripts`（坏案例台词本）与 `agent_versions`（人设版本快照，方案 B 回滚用） |
| `services/task/agent_store.py` | CCGPT S1 一等公民智能体与分组持久化（`agent_groups`/`agents` 表、内置 `profiles/*.json` 模板克隆、发布前置校验） |
| `services/task/campaign_store.py` | CCGPT S2 外呼任务编排（未发布 `draft` Agent 拒绝启动）、14 种呼叫状态统计聚合、风控时段/频次预检与质检模板 CRUD（`campaign_groups`/`campaigns`/`risk_rules`/`qa_templates`/`call_time_rules`） |
| `services/task/knowledge_store.py` | CCGPT S3 知识库分组、QA 与中文句界长文档自动切片（≤500 字/50 字重叠）、离线检索（含 P4 已审核 `kb_candidates`）、意向标签组与提示词模板 CRUD（`knowledge_bases`/`kb_items`/`intention_groups`/`prompt_templates`） |

### 2. 对话循环与回合引擎（`services/conversation/`）
| 文件 | 一句话职责 |
|---|---|
| `services/conversation/turn.py` | 统一回合函数（`plan_turn` / `prepare_brain_led_messages` / `begin_turn` / `finish_turn` / `run_turn` / `advance_turn`，含 `hangup` 0ms 静音挂断与 Slot 4 `pending_attention` 落地）；文字侧白盒：决策留痕写 `core.turn_trace`，轮末 `flush_text_turn_outputs` 把每次主脑调用的输出发成快照 |
| `services/conversation/context.py` | **统一 4 槽位装配 Deep Module**（`assemble_turn_context` / `AssembledTurnContext`：固定 `TaskBrief`/`DialogueHistory`/`SituationCard`/`LineEvent`，含单次消费 Slot 4 `【本轮注意】` + LiveKit/OpenAI 双薄 Adapter）；单次扫描 `SituationCard`（合并原 `turn_mode.py` 的 `DialogueBudget`）；白盒快照 `summarize_chat_context` 与文字侧 `emit_text_turn_context` / `record_text_turn_output` / `flush_text_turn_outputs` / `emit_text_canned_turn` |
| `services/conversation/de_robotize.py` | 输出流统一清洗与物理护栏：默认 `minimal` 仅做舞台说明括号剥离、换行规整、`<r>...</r>` 隐藏判读剥离与 0ms `guard_fabricated_contact` 防编造号码锁（旧 18 条嘴替正则已归档至 `docs/archive/legacy-robotic-regex-rules.md`，仅 `VOICE_CLEAN_MODE=legacy` 显式回滚用） |
| `services/conversation/rules.py` | 9 条回合规则清单、全局阈值常量、零 LiveKit 声明式 `SkillEngine`（`on_opening_asr`/`on_user_asr`/`on_barge_in`/`on_timer`/`on_ai_output` + 可选 `skill_registry` 查找）与 `TurnPolicyEngine` |
| `services/conversation/skill_registry.py` | CCGPT P2 可扩展 6 类 22 触发器 × 6 类 34 动作注册表、Pydantic 校验、8 个默认外呼技能模板与 `PluginSpec` Mock 执行器 |
| `services/conversation/prompt_builder.py` | 唯一主脑静态系统提示词拼装（≤1,200 字预算，支持模块化 `conversation_presets` 渲染，仅保留主脑主导唯一路径）；`render_opening_template`（真机与文字侧共用开场白渲染） |
| `services/conversation/call_state.py` | 唯一权威 `CallState`（含 `pending_attention` / `last_disposition` / `canned_played_this_turn` / `caller_profile` / `backchannel_count` / `tts_chars_total` / `tts_cost_cny_est`）、`CallerProfile` / `infer_caller_profile` 与不可变 `CallSettings.from_env()`（含 `opening_lead_silence_s` / `barge_in_guard_s` / `backchannel_enabled` / `backchannel_max_chars` / `vad_timeout_s` / `enable_turn_read_tag` 等开关，回合代码零裸 `os.getenv`） |
| `services/conversation/archive.py` | 通话档案：超大内容落文件、挂断归档；**白盒回放** `build_turn_trace` / `render_turn_trace`（含单轮 `asr_latency_ms`）与 `summarize_call_telemetry`（汇总 `tts_chars_total` / `tts_cost_cny_est`，与 TS `call-archive.ts` 对齐） |
| `services/conversation/supplier_memory.py` | 跨通供应商记忆（`SupplierMemory` / `get(phone, *, task_id=None)` / `record(...)`，接入 SQLite `supplier_memories`，支持 TTL 过期与异常 0ms 降级） |
| `services/conversation/brain.py` | LLM 主脑调用抽象（LiveKit 与 OpenAI 兼容 SSE 共用接口） |
| `services/conversation/live_session.py` | 无状态 Web/评测逐轮会话引擎（委托 `turn.advance_turn`） |
| `services/conversation/text_sim.py` / `call_loop.py` | 文字演练与整通循环入口（支持 `opening_asr_line` 开场并行小助理拦截 `END_OPENING_ASSISTANT`）；主脑出口（`OpenAICompatibleResponder.reply`）剥 `<r>` 隐藏判读、去机器腔、埋白盒快照 |
| `services/conversation/simulated_call.py` | 离线模拟通话（AI 演供应商，命令 `scripts/sim_call.py`）；`ScriptedSupplier` / `load_script_config` 支持 `opening_asr` 与台词本，`check_whitebox_hard_rules` 对 `policy_action="hangup"` 静音挂断豁免，每通落 `trace-*.json`；支持 `run_comparison_matrix`（6×6 对比矩阵）与 `simulate_boundary_event`（边界事件模拟） |
| `services/conversation/scoring.py` | 通话多维打分与防自嗨 A–F 质检（`CallScore` / `score_call` / `QaReport` / `evaluate_call_qa` / `format_tagged_transcript`：仅依据 `<CUSTOMER>` 原话分级、前置过滤与 ≤3 标签硬截断） |
| `services/conversation/eval_script_store.py` | 坏案例台词本存储与判分（Core-4Loop 契约 #1，接入 SQLite `eval_scripts` 表）：`EvalScriptStore` CRUD、`extract_from_call` 只取 customer 轮次、`evaluate_script_expectations` 自动判分（PASS/FAIL + diff）与 `export_sim_call_json`（`sim_call.py --script-file` 100% 兼容）；方案 B 四桶分诊（`diagnose_bad_case` / `apply_triage_suggestion` / `rollback_agent_version`）与 `agent_versions` 版本快照已接入 |

### 3. 记账脑、语音网关与交付（`services/ledger/`、`services/agent/`、`services/delivery/`）
| 文件 | 一句话职责 |
|---|---|
| `services/ledger/phone_agent/session_core.py` | 会话核心状态与记账提取编排；`trace_hook`（文字侧白盒回调，默认 None 不记）与 `turn_trace`（本轮决策留痕） |
| `services/ledger/phone_agent/event_extractor.py` | 并发记账提取器（从对方原话抽取报价/现货/专票等事实） |
| `services/ledger/goal_manager/ledger.py` / `snapshot.py` | 目标账本状态机与 `render_call_situation` 事实快照（已记到 / 账本记到第 N 句 / 后续确认）；「还没聊到」清单已删（2026-12-22），「你已问过什么」由 `context.render_situation_message` 追加 |
| `services/agent/opening_audio.py` | 开场白预缓存 MiniMax TTS 与 0.8s 静音前导拼接（磁盘仅缓存裸 TTS WAV，支持跨 `opening_lead_silence_s` 复用） |
| `services/agent/runtime_overrides.py` | CCGPT P2 运行时动态热切控制器（安全钳制 `max_pause_ms`/`vad_threshold`/`tts_speed`/`tts_volume` 与模型/音色/ASR 热切） |
| `services/agent/filler_audio.py` | 0ms 预缓存微垫音池 `FillerAudioPool` 与单技能 `SkillAudioVariantPool`（上限 100 变体、防连重） |
| `services/agent/agent.py` | LiveKit 房间入口、ASR/TTS/VAD/Wait-for-Hello 装配、开场不可打断期间并行 `on_opening_asr` 小助理拦截（`F_assistant`） |
| `services/agent/qwen_streaming_stt.py` | Qwen 流式 STT 与可插拔 ASR Adapter（`AsrAdapterInfo` / `create_asr_adapter`，支持 `qwen` / `tencent_8k` / `funasr` / `mock` + 热词与 `asr_latency_ms` 记录） |
| `services/agent/minimax_tts.py` | MiniMax 双向流式 TTS、`TtsOptions` 延迟开关（`numeric_normalization` / `dynamic_sound_tags`）与 `estimate_tts_cost_cny` 成本估算 |
| `services/agent/consultation_voice.py` | 真机实时语音 `llm_node`（唯一入口，流式剥离 `<r>` + 去书面腔 + 静音看门狗 + 挂断兜底 + 2s 启播防误打断/`<=2` 字听讲词过滤 + 垫音同步与异步 VAD 超时保护 + `run_with_loading_voice` 加载中语音 + `BackchannelController` 倾听附和）；每轮进/出 LLM 各写一条白盒快照 `turn_context_snapshot` / `turn_output_snapshot` |
| `services/delivery/verifier/grounded_verifier.py` | 防幻觉终检（逐字稿证据校验） |
| `services/delivery/crm_store.py` | CCGPT P4/S4 CRM 公海线索去重/黑名单/A–F 质检回写/KB 候选审核池与首页 KPI；S4 扩展 `crm_leads` 幂等迁移、包含/不包含参数化高级筛选与命名筛选器、线索阶段流转与 `crm_follow_logs` 审计、8 指标数据中心聚合与批量推入外呼任务（自动剔除黑名单） |
| `services/delivery/redial_scheduler.py` | CCGPT P4 D 级定时重呼调度器（21:00–09:00 静默时段顺延、黑名单硬拦截、默认 `dry_run=True`） |
| `services/delivery/outreach_adapters.py` | CCGPT P4 企微/短信/Webhook 异步通知 Protocol Adapter（Mock 默认驱动与异常隔离） |
| `services/delivery/handoff_router.py` | CCGPT P4 4 策略转人工坐席路由器（`fixed`/`queue`/`round_robin`/`idle` + 生效时间窗） |

### 3.1 自测与回放脚本（`scripts/`）
| 脚本 | 一句话职责 |
|---|---|
| `scripts/inspect_call_trace.py` | 一通电话的白盒逐轮账单：按轮打印「对方原话 → 回合策略/模式 → 注入的 system 全文 → 主脑原话 → 送 TTS → 实际播出 → 账本滞后」（PG 或 `--events-file`） |
| `scripts/sim_call.py` / `scripts/eval_hard_scenarios.py` | 模拟通话自测 / 30 题难场景回归（见 AGENTS.md §3）；`--script-file` 用 `scripts/sim-scripts/` 里的台词本（三通真机电话中对方的原话）回放，`--supplier-name` 把档案任务绑到真实供应商 |

### 4. Web 工作台与桥接（`web/`）
| 文件 | 一句话职责 |
|---|---|
| `web/app/consult-v2/phone/page.tsx` | 真机测试专页（选模板/改人设/预览话术/白名单拨号/看逐字稿） |
| `web/lib/inquiry-v2/phone-presets.ts` | 白名单标签与动态买方事实卡字段映射 |
| `web/lib/inquiry-v2/types.ts` | 前后端共享契约类型镜像 |
| `web/lib/inquiry-v2/python_bridge/driver.py` | Next.js 与 Python `intake` / `live_session` / P3 质检与对比测试（`qa_analyze` / `eval_compare` / `eval_boundary_step` / `eval_scripts_list` / `eval_runs_list`）与坏案例台词本分诊闭环（`eval-scripts-list/save/export/run/diagnose/apply/rollback`，经 `_execute_script_simulation` 可替换钩子复跑）的桥接入口 |
| `web/lib/inquiry-v2/call-archive.ts` | 通话档案拼装（六类记录 + 溢出读回 + 气泡 `asr_latency_ms` + `telemetry` 成本/质检摘要 `summarizeArchiveTelemetry`）与白盒回放 `buildTurnTrace`（规则与 `archive.py` 一致，共用夹具 `tests/inquiry/l1_scenarios/turn_trace_fixture.json`） |
| `web/lib/inquiry-v2/eval-helpers.ts` | `/consult-v2/eval` 与 `/consult-v2/calls` 共用纯函数（6×6 截断、边界/对比 payload 构造、SVG 五维雷达坐标与渲染守卫 `shouldRenderRadarChart`、A–F 徽章映射、音频跳句时间戳与 TTS 成本格式化） |
| `web/app/api/inquiry-v2/qa/route.ts` / `eval/route.ts` | P3 质检接口（`POST /api/inquiry-v2/qa`）与对比矩阵/边界测试/剧本列表接口（`GET/POST /api/inquiry-v2/eval`） |
| `web/app/consult-v2/eval/page.tsx` | 对比测试与防自嗨质检工作台（6×6 对比矩阵、3 项边界事件模拟器、A–F 徽章与五维雷达图，模块级 `--pv-*` 浅色 Token） |
| `web/lib/inquiry-v2/skill-helpers.ts` | `/consult-v2/skills` 纯函数（AND/OR 触发组序列化、动作步骤重排、语义芯片 Token 映射与插件 payload 校验） |
| `web/app/api/inquiry-v2/skills/route.ts` / `plugins/route.ts` | P2 Skill 市场目录/配置接口与 Webhook/Client/MCP 插件保存及零网络 Mock 联调接口 |
| `web/app/consult-v2/skills/page.tsx` | CCGPT P2 可视化 Skill 市场与配置台（4 Tab：技能组与规则 / 22×34 能力市场 / 插件·MCP / 对话预设，模块级 `--pv-*` Token） |
| `web/lib/inquiry-v2/crm-helpers.ts` | `ConsoleShell` / `/consult-v2/home` / `/consult-v2/crm` 共用纯函数（7 项侧栏导航、9 张 KPI 卡、CSV 解析与手机号规范化） |
| `web/app/api/inquiry-v2/crm/route.ts` | CCGPT P4 CRM 公海/黑名单/重呼队列/触达日志/KB 审核/首页 KPI 接口（`GET/POST /api/inquiry-v2/crm`） |
| `web/app/consult-v2/console-shell.tsx` | 共享 `80px` 折叠侧栏壳子 + 悬浮 Mega-Popover 二级菜单（严格遵循 `ccgpt-design-system.md` `--pv-*` Token，统一挂载全站工作台） |
| `web/lib/inquiry-v2/agent-workbench-helpers.ts` | CCGPT S1 纯函数（5 组 Mega-Popover 导航、呼出 6 卡/呼入 9 卡 KPI、1,200 字提示词预算、高级语音参数钳制、发布就绪检查与编译预览；W1 Day 2 坏案例复跑 payload、单元格判分折算、四桶分诊卡视图） |
| `web/app/api/inquiry-v2/agents/route.ts` / `[agentId]/route.ts` | CCGPT S1 一等公民智能体与分组 REST 接口（列表/筛选/模板克隆/一句话生成/保存/发布/删除） |
| `web/app/consult-v2/page.tsx` | CCGPT S1 新首页（呼出/呼入切换 + KPI 卡片 + 一句话需求生成智能体草稿） |
| `web/app/consult-v2/agents/page.tsx` | CCGPT S1 智能体列表页（左侧分组树、筛选栏、列表操作、`+ 创建智能体` 四模式弹窗） |
| `web/app/consult-v2/agents/[agentId]/page.tsx` | CCGPT S1 三栏 6-Tab 智能体编辑器（`459fr:439fr:256fr`、6 个配置 Tab、编译预览、发布检查与全高`文本测试`抽屉（坏案例复跑 PASS/FAIL 判分与方案 B 四桶分诊卡）与`麦克风实时测试`抽屉入口） |
| `web/components/consult-v2/LiveVoiceTestDrawer.tsx` / `.module.css` / `voice-test-helpers.ts` | W1 Day 3 麦克风实时测试抽屉（WebRTC 直连真机 Agent 的 `web-test-*` 房间：phone-balanced 徽章「不拨号不扣费」、连接状态机、首包音频延迟、转写面板（DataReceived JSON / `TranscriptionReceived`，未认识形状一律忽略）、麦克风电平条；`teardown()` 唯一清理出口覆盖关闭/对端断开/卸载三路径，`epochRef` 作废在途异步，livekit-client 在点击链路动态 import）；纯助手（`mapVoiceConnectError` 错误映射、`nextVoiceSessionState` 会话状态机）放同级 `voice-test-helpers.ts`（node --test 类型剥离不处理 JSX）并从抽屉原样 re-export |
| `web/app/api/inquiry-v2/voice/token/route.ts` / `web/lib/inquiry-v2/voice-token-core.ts` | W1 Day 3 网页试麦令牌签发（真实桥 `agent-compile-spec` 编译已保存智能体 → `web-test-<uuid>` 房间 metadata 挂 `call_task_spec`（≤20KB 护栏）→ 铸 LiveKit 入房 JWT；校验顺序 agent_id_required 400 → livekit_not_configured 503 → agent_not_found / opening_template_required 400 → spec_too_large 400；`roomCreationSeam` 供单测短路 LiveKit 网络，全程不碰 SIP/Asterisk；Next 15 路由只许导出 HTTP 处理器，前缀常量/接缝/metadata 护栏住 `voice-token-core.ts` 供单测直测） |
| `web/lib/inquiry-v2/workbench-helpers.ts` | CCGPT S2 工作台纯函数（14 种呼叫状态矩阵构造、外呼任务草稿校验、呼叫时段格式化校验） |
| `web/app/api/inquiry-v2/workbench/route.ts` | CCGPT S2 工作台 REST 接口（`GET/POST /api/inquiry-v2/workbench`：任务/14 状态统计/风控/呼叫时段/质检模板） |
| `web/app/consult-v2/workbench/*` | CCGPT S2 工作台全套 8 个子页（`outbound`/`stat`/`settings`/`risk`/`redial`/`blacklist`/`push`/`records`），统一挂载 S1 `ConsoleShell` |
| `web/lib/inquiry-v2/s3-helpers.ts` | CCGPT S3 纯函数（中文句界切片预览、5 Tab 组件库计数、A–F 颜色配置、内网元信息 IP 拦截） |
| `web/app/api/inquiry-v2/knowledge/route.ts` / `intentions/route.ts` | CCGPT S3 知识库/切片/检索/提示词模板与意向标签组 REST 接口 |
| `web/app/consult-v2/agents/knowledge/page.tsx` / `tools/page.tsx` / `intentions/page.tsx` | CCGPT S3 知识库、5 Tab 组件库（技能/插件/提示词模板/音色/数据调用）、个人/公共 A–F 意向标签库 |
| `web/app/consult-v2/lines/page.tsx` | CCGPT S3 线路列表与五层放行体检页（直连 `/api/inquiry-v2/phone/readiness`） |
| `web/lib/inquiry-v2/s4-helpers.ts` | CCGPT S4 CRM 纯函数（包含/不包含筛选 spec 构造与摘要、阶段合法动作、分组树、SVG 销售漏斗行） |
| `web/app/consult-v2/crm/pool/page.tsx` / `leads/page.tsx` / `report/page.tsx` | CCGPT S4 数据公海（高级筛选/保存筛选/排重/批量推外呼任务）、客户管理（我的线索/签约客户/分组树/阶段抽屉）、数据中心（8 指标/预警/SVG 漏斗/业绩进度），统一挂载 `ConsoleShell` CRM 二级菜单 |
| `web/app/consult-v2/home/page.tsx` | CCGPT 风格轻盈新首页（Hero + 呼出/呼入切换 + 9 张 A–F KPI 横滑卡 + 一句话需求输入卡） |
| `web/app/consult-v2/crm/page.tsx` | CCGPT P4 CRM 与触达闭环 4 Tab 管理页（公海线索 / 定时重呼队列 / 触达日志 / 知识库候选审核） |
| `web/app/consult-v2/calls/page.tsx` | 通话记录页 + 抽屉（录音与点头像跳句回放 / 气泡 `asr_latency_ms` / 顶部 `tts_cost_cny_est` + A–F 徽章与 SVG 雷达图 + 实时质检 / 结论 / **白盒逐轮账单** / 逐字稿） |

---

## 三、防膨胀自查清单（每次改动前过一遍）
1. **真的需要新文件吗？** 优先把新逻辑并入上表职责最贴近的已有文件。
2. **新增的话术放对地方了吗？** 只进上面「提示词 3 点归属」之一，严禁散落写死在路由、脚本或业务函数里。
3. **模板是否只扣核心 Goal？** 不要在 `profiles/*.json` 或 `intake.py` 里写死过细的书面问法，留给主脑自然发散。
