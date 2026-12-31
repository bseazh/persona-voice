# 仓库文件地图

> 由 `python scripts/check_repo.py map` 生成，不要手改。增删文件、改了模块说明或测试的 import 后重新生成；`python scripts/check_repo.py map --check` 不过就是过期了。
>
> 统计口径：「用例数」是静态数出来的 `test_` 函数 / `test(...)` 调用个数，也就是定义了多少条；整个类在 `setUpClass` 里被跳过时，它里面的用例不计入 unittest 的 `Ran`（只计入 skipped），所以两者会差几条。「引用它的测试」是静态分析 import 得出的，只说明测试代码引用了这个文件，**不等于执行覆盖**；从包的出口导入的算在它转发出来的实现文件上；按路径加载的，靠由 `__file__` 拼出来的路径或 `spec_from_file_location` 的参数认。
>
> 每个模块管什么以 AGENTS.md 第 6 节为准；文件级职责与提示词归属见 `docs/ARCHITECTURE_INDEX.md`。没写模块说明的 `__init__.py` 不列。

## 1. 源码文件与说明

### scripts（45 个）

| 文件 | 说明 |
|---|---|
| `scripts/ab_eval.py` | P2: 四组 A/B 对比评测（批次 3），输出 Markdown 对比表。 |
| `scripts/check-doc-paths.py` | 检查文档里写的仓库路径是否还存在（B7）。 |
| `scripts/check_repo.py` | 仓库文件地图：生成、过期检查、测试卫生检查。 |
| `scripts/ci-inquiry-v2.sh` | （无说明） |
| `scripts/configure-openviking.py` | Retrieve an existing cloud library key through authenticated official ve CLI. |
| `scripts/configure-sip-route.py` | Create the loopback-only inbound trunk and named voice Agent dispatch. |
| `scripts/deploy-server.sh` | （无说明） |
| `scripts/dial-v2-selftest.py` | Server-side whitelist self-call: login → readiness → dial → transcript + audit timeline. |
| `scripts/eval_dialogue_metrics.py` | 通话对话度量脚本（brain-led-dialogue 第 0 步 / 0.4，plan A1）。 |
| `scripts/eval_e2e_adversarial_arena.py` | R9 端到端多轮对抗与极端打断评测场 + 100 分制双轨打分引擎。 |
| `scripts/eval_hard_scenarios.py` | 30 个真实外呼难场景回归评测集（打断 / 连喂 / 已联系 / 催微信 / 红线 / 拒绝）。 |
| `scripts/eval_r5_pitfalls.py` | R5 踩坑原句逐句探针（R5 vs R6 前后对比专用）。 |
| `scripts/eval_r8_robustness_probe.py` | R8 健壮性探针：R7 翻车的 5 个真实场景（线上 qwen-plus + 通用模板回放）。 |
| `scripts/eval_turn_metrics.py` | 四类痛点指标脚本（Phase 0 / 0.1，FR-005）。 |
| `scripts/export-latency-evidence.py` | Export only timing evidence, never phone numbers, message text or credentials. |
| `scripts/gateway-check.py` | Desktop gateway checks. --recover restarts available Shizuku/SIP, never dials. |
| `scripts/inspect_call_trace.py` | 全链路白盒回放：一通电话，一轮一卡，「喂了什么 → 吐了什么 → 为什么这么说」。 |
| `scripts/latency_report.py` | P1-1b: turn_latency 汇总报告。 |
| `scripts/legion-setup.sh` | （无说明） |
| `scripts/legion-tmux.sh` | （无说明） |
| `scripts/llm_ttft_bench.py` | R4 LLM TTFT benchmark: current model vs candidates, 8 turns each, pick best P95. |
| `scripts/observe-sip-test.py` | Observe a new SIP test room for 45s; never dial or record raw audio. |
| `scripts/open-phone-console.sh` | （无说明） |
| `scripts/precache-opening-audio.py` | Pre-render the fixed opening line into the opening-audio cache (M9-G task 3). |
| `scripts/quickstart-check.sh` | Quick Start 一键体检（buyer-talk）：判断「现在能不能跑一通电话」。 |
| `scripts/quickstart-dial.sh` | Quick Start 第 3 步：拨出验证（全自动）与接听验证（半自动，人拨一下）。 |
| `scripts/quickstart-setup.sh` | Quick Start 第 1 步：环境搭建（buyer-talk）。 |
| `scripts/r9_make_charts.py` | R9 报告图表生成：2 张高清 2x PNG（9 大分类前后对比 + 7 维能力 + 典型对抗赛逐轮拆解）。 |
| `scripts/render-asterisk-allowlist.py` | 按白名单生成 Asterisk 拨号计划（FR-008 / 决策 D-003）。 |
| `scripts/report-phone-latency.py` | Report measured turns without treating overlapping provider metrics as additive. |
| `scripts/run-inquiry-v2-demo.py` | End-to-end Walking Skeleton Demo for Universal Inquiry Agent V2 (Workstation Rental L1). |
| `scripts/setup-consultation.py` | Run as ubuntu on the server once; preserves existing secrets and application data. |
| `scripts/setup-phone-console.py` | Provision private console on the server; no call is made. |
| `scripts/setup-selfhost.py` | Run on the deployment host with sudo; secrets never go to stdout. |
| `scripts/setup-sip-bridge.py` | Run with sudo on Tencent. Add an isolated SIP bridge; never dial a phone. |
| `scripts/sim_call.py` | 模拟通话命令行（buyer-talk 2.8，SPEC N3）。 |
| `scripts/sim_replay_metrics.py` | 台词本回放硬指标脚本（tracka-hangup-fix Task 2，评分改为硬指标为主）。 |
| `scripts/sync-openviking-config.py` | Copy the selected official CLI config into ignored runtime env, without printing it. |
| `scripts/test-workspace-tts.py` | Private subprocess: JSON credential on stdin; WAV on stdout; no secret logging. |
| `scripts/validate-phone-bridge.py` | Server-only real SIP/LiveKit integration test. No SIM recipient is dialed. |
| `scripts/voice_chain_connectivity_quick.py` | Browser-free voice-chain verification for the MiniMax pipeline route. |
| `scripts/yunfu_eval.py` | 云蝠对话基准统一评测入口（Task 6）：双轨多轮 + 单轮快照快回归 + 防过拟合报告。 |
| `scripts/yunfu_ingest.py` | 云蝠对话基准 —— 素材目录加载、去重过滤、分层抽样、防泄漏切分与转写/抽取流水线。 |
| `scripts/打开电话控制台.command` | （无说明） |
| `scripts/检查恢复手机网关.command` | （无说明） |

### scripts/archive（10 个）

| 文件 | 说明 |
|---|---|
| `scripts/archive/analyze-procurement-audio.py` | Transcribe user-supplied procurement recording, retaining private chunk evidence. |
| `scripts/archive/probe-baidu-realtime.py` | Real Lite API smoke test with locally synthesized speech; no phone call. |
| `scripts/archive/probe-minimax-realtime.py` | Feasibility probe for the MiniMax Realtime (S2S) and bidi T2A WebSocket APIs. |
| `scripts/archive/probe-procurement-evidence.py` | Replay saved real evidence to measure extraction/cache, not cloud latency. |
| `scripts/archive/probe-qwen-knowledge-tool.py` | Real Qwen tool -> result -> spoken response probe; no telephone or RAG claim. |
| `scripts/archive/render-procurement-knowledge.py` | Render the reviewed, source-cited RAG demo corpus into a matching PDF. |
| `scripts/archive/report-baidu-call.py` | Summarize provider-reported tokens and separately labelled latency boundaries. |
| `scripts/archive/report-baidu-tts-budget.mjs` | Offline estimate from private phone captures. Never exports transcript text. |
| `scripts/archive/report-mimo-call.py` | Read private benchmark JSON; print numeric-only latency and usage summary. |
| `scripts/archive/validate-procurement-corpus.py` | Exercise the real production retrieval adapter against six brochure models. |

### services/agent（LiveKit 实时语音 Agent）（16 个）

| 文件 | 说明 |
|---|---|
| `services/agent/agent.py` | （无说明） |
| `services/agent/consultation_voice.py` | LiveKit consultation with durable outbox, playback transcripts and explicit ending. |
| `services/agent/dtmf.py` | 双通道 DTMF 发键器：支持 LiveKit RFC 4733 与带内双音多频（ITU-T Q.23 Inband PCM）。 |
| `services/agent/filler_audio.py` | 0ms pre-cached PCM vocal filler pool (R5). |
| `services/agent/minimax_tts.py` | MiniMax bidi streaming TTS (t2a_v2_bidi) for the pipeline voice route. |
| `services/agent/opening_audio.py` | Pre-rendered opening audio: 0 ms TTFB + stable pronunciation (M9-G task 3). |
| `services/agent/phone_transcript.py` | Ephemeral phone conversation view; no audio or text is written to logs. |
| `services/agent/preflight.py` | Bounded speculative hints; never convert an interim transcript to a final one. |
| `services/agent/procurement_knowledge.py` | Scoped, read-only OpenViking cloud retrieval for procurement voice sessions. |
| `services/agent/qwen_streaming_stt.py` | Duplex Qwen ASR using the official DashScope websocket SDK. |
| `services/agent/qwen_stt.py` | DashScope batch ASR; LiveKit supplies VAD-based streaming adaptation. |
| `services/agent/room_kind.py` | 真机房间分类（Phase 0 / FR-010）。 |
| `services/agent/runtime_overrides.py` | CCGPT P2: Runtime dynamic parameter override controller with safe clamping. |
| `services/agent/silence_watchdog.py` | 静音看门狗：双方都不出声时到点主动出声（brain-led 第 2 步 / 2.4）。 |
| `services/agent/turn_profile.py` | Versioned local endpointing profiles; never manufacture ASR final transcripts. |
| `services/agent/wait_for_hello.py` | Wait-for-Hello 开场窗口：接通后先给对方窗口期说「喂」，避免与对方第一声撞车。 |

### services/conversation（通话循环与通话档案）（21 个）

| 文件 | 说明 |
|---|---|
| `services/conversation/__init__.py` | services/conversation：通话循环公共底座（Phase 1，FR-001~FR-004、FR-006、FR-007）。 |
| `services/conversation/archive.py` | 通话归档：超大内容落文件、挂断时写一条归档事件（FR-008 / FR-009）。 |
| `services/conversation/brain.py` | Phase 1 公共底座：主脑统一成可替换的调用接口（FR-002，D-001）。 |
| `services/conversation/call_loop.py` | 文字侧整通循环（buyer-talk 2.3）：开场 → 对方一句 → advance_turn 一轮 → … → 结束。 |
| `services/conversation/call_state.py` | 一通电话的唯一权威状态（CallState）与不可变接通配置（CallSettings）。 |
| `services/conversation/context.py` | Phase 1 公共底座：统一上下文拼装 + 三处共用参数（FR-003 / FR-007）。 |
| `services/conversation/de_robotize.py` | 0ms 机器人腔实时口语替换 + 跨通话口头禅频次统计（去 AI 味双保险）。 |
| `services/conversation/eval_script_store.py` | 坏案例台词本存储与判分（Core-4Loop 契约 #1 · W1 Day 2）。 |
| `services/conversation/ivr.py` | IVR / 400 总机自动按键导航状态机（0ms 纯 Python，零 LiveKit 依赖）。 |
| `services/conversation/live_session.py` | Stateful turn-by-turn live session engine for the stateless Next.js routes (M4-T4.2). |
| `services/conversation/livekit_adapter.py` | L2/L3 zero-overhead LiveKit adapter replacing ProcurementOrchestrator (M2). |
| `services/conversation/prompt_builder.py` | Unified chat-brain phone-inquiry system prompt from CallTaskSpec. |
| `services/conversation/rules.py` | 回合规则清单 + 声明式 SkillEngine + 回合策略逻辑（Phase 1 公共底座，FR-001/FR-006）。 |
| `services/conversation/scoring.py` | 通话自评与防自嗨 A–F 质检引擎（FR-018 / CCGPT P3）。 |
| `services/conversation/simulated_call.py` | 模拟通话（buyer-talk 2.4–2.7）：供应商客户端、记录器、检查项、评审、写输出。 |
| `services/conversation/skill_registry.py` | CCGPT P2: Extensible 22x34 typed Skill Trigger/Action Registry & default outbound templates. |
| `services/conversation/supplier_memory.py` | 供应商跨通记忆接口（FR-018 / CCGPT P1）。 |
| `services/conversation/text_sim.py` | L1 pure-text simulation channel for fast AI-vs-AI end-to-end testing (M2). |
| `services/conversation/tts_normalize.py` | TTS spoken-form normalization (M9-D task 3). |
| `services/conversation/turn.py` | Phase 1 公共底座：统一回合函数（FR-001，D-001 三层中的前两层）。 |
| `services/conversation/web_voice_bridge.py` | Zero-deploy lightweight web voice bridge (M4-T4.2). |

### services/delivery（核验与交付）（10 个）

| 文件 | 说明 |
|---|---|
| `services/delivery/__init__.py` | services/delivery：核验与交付（Phase 7，FR-017 搬目录）。 |
| `services/delivery/compare/__init__.py` | Public exports for M6 comparison engine & M2/T2.2 Feishu publishing layer. |
| `services/delivery/compare/feishu_writer.py` | Feishu bitable publishing layer for inquiry comparison results (M2/T2.2). |
| `services/delivery/compare/rental_compare.py` | Deterministic 60/40 workstation rental comparison engine & CSV/Markdown exporter (M6). |
| `services/delivery/crm_store.py` | CCGPT P4 CRM Lead Pool, Blacklist, QA Writeback, KB Candidate Review, and Dashboard KPI Store. |
| `services/delivery/handoff_router.py` | CCGPT P4 4-strategy human agent handoff router (fixed / queue / round_robin / idle). |
| `services/delivery/outreach_adapters.py` | CCGPT P4 pluggable outreach notification adapters (WeCom / SMS / Webhook) with Mock defaults. |
| `services/delivery/redial_scheduler.py` | CCGPT P4 D-grade scheduled redialer with quiet-hour deferral, blacklist guard, and dry_run gate. |
| `services/delivery/verifier/__init__.py` | Public exports for M6 post-call grounded verifier. |
| `services/delivery/verifier/grounded_verifier.py` | Post-call grounded verifier converting GoalLedger + transcript into verified CallResult (M6). |

### services/ledger（记账脑）（13 个）

| 文件 | 说明 |
|---|---|
| `services/ledger/__init__.py` | services/ledger：记账脑（Phase 7，FR-017 搬目录）。 |
| `services/ledger/goal_manager/__init__.py` | Public exports for M1 Goal Manager. |
| `services/ledger/goal_manager/completion.py` | Deterministic call completion and hangup permission checker (M1). |
| `services/ledger/goal_manager/ledger.py` | Goal ledger with multi-Offer isolation and dynamic alternative slots (M1). |
| `services/ledger/goal_manager/reducer.py` | Deterministic state reducer consuming GoalEvents (M1). |
| `services/ledger/goal_manager/selector.py` | Deterministic Tier 0-4 next-goal selector (zero weighted scoring formula) (M1). |
| `services/ledger/goal_manager/snapshot.py` | Compact Chinese call-situation renderer for the unified chat brain. |
| `services/ledger/phone_agent/__init__.py` | Public exports for M3 Agent B pure-Python dialogue core. |
| `services/ledger/phone_agent/asr_hotwords.py` | Rental-domain ASR hotwords and transcript normalization (T2.1). |
| `services/ledger/phone_agent/event_extractor.py` | Background semantic GoalEvent extractors (real LLM + deterministic offline heuristic) (M3). |
| `services/ledger/phone_agent/guardrails.py` | Instant 0ms fast-path guardrails for Agent B (M3). |
| `services/ledger/phone_agent/quick_screen.py` | M9-G task 4: 「30 秒初筛 + 导流微信」light outbound mode (``call_mode="quick_screen"``). |
| `services/ledger/phone_agent/session_core.py` | Pure-Python PhoneSessionCore orchestrating GoalManager, Guardrails, and Extractor (M3). |

### services/phone-console（拨号控制台）（2 个）

| 文件 | 说明 |
|---|---|
| `services/phone-console/managed_calls.py` | Durable, idempotent AMI origination, backed by the shared PostgreSQL store. AMI and HTTP both remain loopback-only. |
| `services/phone-console/server.py` | Private, SSH-tunnel-only console. Never expose this listener through Caddy. |

### services/task（询价任务）（22 个）

| 文件 | 说明 |
|---|---|
| `services/task/__init__.py` | services/task：询价任务（Phase 7，FR-017 搬目录）。 |
| `services/task/agent_store.py` | First-class Agent & AgentGroup SQLite store (CCGPT S1). |
| `services/task/campaign_store.py` | CCGPT S2: Outbound Campaign orchestration, 14-outcome stats, Risk Control, Call Time & QA Templates. |
| `services/task/knowledge_store.py` | CCGPT S3 Knowledge Base, Sentence-Boundary Document Chunker, Intention Tag Groups, and Prompt Templates. |
| `services/task/main_agent/__init__.py` | Public exports for M4 Agent A intake & M2/T2.2 auto Feishu reporting. |
| `services/task/main_agent/auto_report.py` | One-command publish pipeline: finished CallResult -> Feishu bitable (M2/T2.2). |
| `services/task/main_agent/compiler.py` | Agent A CallTaskSpec compiler & first-round supplier seed list (M4). |
| `services/task/main_agent/feedback_advisor.py` | Cross-call market feedback advisor for Agent A (M7 · T7.2). |
| `services/task/main_agent/intake.py` | Agent A requirement intake: deterministic offline parsing + optional LLM clarification (M4/T1.4). |
| `services/task/runtime/__init__.py` | Runtime persistence & checkpointing utilities for Inquiry Agent v2 (M7). |
| `services/task/runtime/checkpointer.py` | Zero-config SQLite Checkpointer for Inquiry Agent v2 (M7 · T7.2). |
| `services/task/schemas/__init__.py` | Public exports for M0 universal inquiry schemas. |
| `services/task/schemas/buyer_facts.py` | Buyer facts card (M9-B): honest answers when the supplier asks back. |
| `services/task/schemas/call_result.py` | Structured call result and offer quote schemas (M0). |
| `services/task/schemas/call_task.py` | Single-call delegation specification from Agent A to Agent B (M0). |
| `services/task/schemas/enums.py` | Core enums for the Universal Inquiry Agent (M0). |
| `services/task/schemas/field_spec.py` | Dynamic target field specification (M0). |
| `services/task/schemas/goal_event.py` | Semantic goal event and ledger instance schemas (M0). |
| `services/task/schemas/inquiry_task.py` | Global inquiry task specification owned by Agent A (M0). |
| `services/task/schemas/prompt_config.py` | Declarative talk-track & question config (M10 task 1). |
| `services/task/tools/__init__.py` | Supplier discovery toolkit (M5). |
| `services/task/tools/discovery.py` | M5 · Supplier discovery pipeline (T2.3). |

### web（4 个）

| 文件 | 说明 |
|---|---|
| `web/components/consult-v2/LiveVoiceTestDrawer.tsx` | （无说明） |
| `web/components/consult-v2/voice-test-helpers.ts` | 麦克风实时测试抽屉的纯助手（W1 Day 3 · Module 2B）。 |
| `web/eslint.config.mjs` | （无说明） |
| `web/next.config.mjs` | @type {import('next').NextConfig} |

### web/app/api/consult（2 个）

| 文件 | 说明 |
|---|---|
| `web/app/api/consult/events/route.ts` | 路由 /api/consult/events：GET |
| `web/app/api/consult/feishu-pending/route.ts` | 路由 /api/consult/feishu-pending：GET |

### web/app/api/consult-agent（1 个）

| 文件 | 说明 |
|---|---|
| `web/app/api/consult-agent/route.ts` | 路由 /api/consult-agent：POST |

### web/app/api/consult-phone（1 个）

| 文件 | 说明 |
|---|---|
| `web/app/api/consult-phone/route.ts` | 路由 /api/consult-phone：POST |

### web/app/api/inquiry-v2（43 个）

| 文件 | 说明 |
|---|---|
| `web/app/api/inquiry-v2/agents/[agentId]/route.ts` | 路由 /api/inquiry-v2/agents/[agentId]：GET、PUT、PATCH、DELETE |
| `web/app/api/inquiry-v2/agents/route.ts` | 路由 /api/inquiry-v2/agents：GET、POST |
| `web/app/api/inquiry-v2/calls/[callId]/recording/route.ts` | 路由 /api/inquiry-v2/calls/[callId]/recording：GET |
| `web/app/api/inquiry-v2/calls/[callId]/route.ts` | 路由 /api/inquiry-v2/calls/[callId]：GET |
| `web/app/api/inquiry-v2/calls/route.ts` | 路由 /api/inquiry-v2/calls：GET |
| `web/app/api/inquiry-v2/clarify/route.ts` | 路由 /api/inquiry-v2/clarify：POST |
| `web/app/api/inquiry-v2/compare/route.ts` | 路由 /api/inquiry-v2/compare：POST |
| `web/app/api/inquiry-v2/crm/route.ts` | 路由 /api/inquiry-v2/crm：GET、POST |
| `web/app/api/inquiry-v2/discover/route.ts` | 路由 /api/inquiry-v2/discover：POST |
| `web/app/api/inquiry-v2/eval-scripts/route.ts` | 路由 /api/inquiry-v2/eval-scripts：GET、POST |
| `web/app/api/inquiry-v2/eval/route.ts` | 路由 /api/inquiry-v2/eval：GET、POST |
| `web/app/api/inquiry-v2/feedback/analyze/route.ts` | 路由 /api/inquiry-v2/feedback/analyze：POST |
| `web/app/api/inquiry-v2/feedback/apply/route.ts` | 路由 /api/inquiry-v2/feedback/apply：POST |
| `web/app/api/inquiry-v2/intake/route.ts` | 路由 /api/inquiry-v2/intake：POST |
| `web/app/api/inquiry-v2/intentions/route.ts` | 路由 /api/inquiry-v2/intentions：GET、POST |
| `web/app/api/inquiry-v2/knowledge/route.ts` | 路由 /api/inquiry-v2/knowledge：GET、POST |
| `web/app/api/inquiry-v2/login/logout/route.ts` | 路由 /api/inquiry-v2/login/logout：POST |
| `web/app/api/inquiry-v2/login/route.ts` | 路由 /api/inquiry-v2/login：GET、POST |
| `web/app/api/inquiry-v2/phone/dial/route.ts` | 路由 /api/inquiry-v2/phone/dial：POST |
| `web/app/api/inquiry-v2/phone/hangup/route.ts` | 路由 /api/inquiry-v2/phone/hangup：POST |
| `web/app/api/inquiry-v2/phone/readiness/route.ts` | 路由 /api/inquiry-v2/phone/readiness：GET |
| `web/app/api/inquiry-v2/phone/status/route.ts` | 路由 /api/inquiry-v2/phone/status：GET |
| `web/app/api/inquiry-v2/plan/route.ts` | 路由 /api/inquiry-v2/plan：POST |
| `web/app/api/inquiry-v2/plugins/route.ts` | 路由 /api/inquiry-v2/plugins：GET、POST |
| `web/app/api/inquiry-v2/profiles/route.ts` | 路由 /api/inquiry-v2/profiles：GET |
| `web/app/api/inquiry-v2/prompt-preview/route.ts` | 路由 /api/inquiry-v2/prompt-preview：POST |
| `web/app/api/inquiry-v2/publish-feishu/route.ts` | 路由 /api/inquiry-v2/publish-feishu：POST |
| `web/app/api/inquiry-v2/qa/route.ts` | 路由 /api/inquiry-v2/qa：POST |
| `web/app/api/inquiry-v2/queue/next/route.ts` | 路由 /api/inquiry-v2/queue/next：GET |
| `web/app/api/inquiry-v2/run/route.ts` | 路由 /api/inquiry-v2/run：POST |
| `web/app/api/inquiry-v2/session/finish/route.ts` | 路由 /api/inquiry-v2/session/finish：POST |
| `web/app/api/inquiry-v2/session/start/route.ts` | 路由 /api/inquiry-v2/session/start：POST |
| `web/app/api/inquiry-v2/session/turn/route.ts` | 路由 /api/inquiry-v2/session/turn：POST |
| `web/app/api/inquiry-v2/session/voice-turn/route.ts` | 路由 /api/inquiry-v2/session/voice-turn：POST |
| `web/app/api/inquiry-v2/skills/route.ts` | 路由 /api/inquiry-v2/skills：GET、POST |
| `web/app/api/inquiry-v2/supplier-script/route.ts` | 路由 /api/inquiry-v2/supplier-script：POST |
| `web/app/api/inquiry-v2/tasks/[taskId]/route.ts` | 路由 /api/inquiry-v2/tasks/[taskId]：GET |
| `web/app/api/inquiry-v2/tasks/route.ts` | 路由 /api/inquiry-v2/tasks：GET、POST |
| `web/app/api/inquiry-v2/voice/asr/route.ts` | 路由 /api/inquiry-v2/voice/asr：POST |
| `web/app/api/inquiry-v2/voice/clone/route.ts` | 路由 /api/inquiry-v2/voice/clone：POST |
| `web/app/api/inquiry-v2/voice/token/route.ts` | 路由 /api/inquiry-v2/voice/token：POST |
| `web/app/api/inquiry-v2/voice/tts/route.ts` | 路由 /api/inquiry-v2/voice/tts：GET、POST |
| `web/app/api/inquiry-v2/workbench/route.ts` | 路由 /api/inquiry-v2/workbench：GET、POST |

### web/app（页面与布局）（29 个）

| 文件 | 说明 |
|---|---|
| `web/app/consult-v2/agents/[agentId]/page.tsx` | 页面 /consult-v2/agents/[agentId] |
| `web/app/consult-v2/agents/intentions/page.tsx` | 页面 /consult-v2/agents/intentions |
| `web/app/consult-v2/agents/knowledge/page.tsx` | 页面 /consult-v2/agents/knowledge |
| `web/app/consult-v2/agents/page.tsx` | 页面 /consult-v2/agents |
| `web/app/consult-v2/agents/tools/page.tsx` | 页面 /consult-v2/agents/tools |
| `web/app/consult-v2/calls/page.tsx` | 页面 /consult-v2/calls |
| `web/app/consult-v2/console-shell.tsx` | console-shell.tsx /consult-v2 |
| `web/app/consult-v2/crm/leads/page.tsx` | 页面 /consult-v2/crm/leads |
| `web/app/consult-v2/crm/page.tsx` | 页面 /consult-v2/crm |
| `web/app/consult-v2/crm/pool/page.tsx` | 页面 /consult-v2/crm/pool |
| `web/app/consult-v2/crm/report/page.tsx` | 页面 /consult-v2/crm/report |
| `web/app/consult-v2/eval/page.tsx` | 页面 /consult-v2/eval |
| `web/app/consult-v2/home/page.tsx` | 页面 /consult-v2/home |
| `web/app/consult-v2/lines/page.tsx` | 页面 /consult-v2/lines |
| `web/app/consult-v2/login/page.tsx` | 页面 /consult-v2/login |
| `web/app/consult-v2/page.tsx` | 页面 /consult-v2 |
| `web/app/consult-v2/phone/page.tsx` | 页面 /consult-v2/phone |
| `web/app/consult-v2/real-phone-panel.tsx` | real-phone-panel.tsx /consult-v2 |
| `web/app/consult-v2/skills/page.tsx` | 页面 /consult-v2/skills |
| `web/app/consult-v2/workbench/blacklist/page.tsx` | 页面 /consult-v2/workbench/blacklist |
| `web/app/consult-v2/workbench/outbound/page.tsx` | 页面 /consult-v2/workbench/outbound |
| `web/app/consult-v2/workbench/push/page.tsx` | 页面 /consult-v2/workbench/push |
| `web/app/consult-v2/workbench/records/page.tsx` | 页面 /consult-v2/workbench/records |
| `web/app/consult-v2/workbench/redial/page.tsx` | 页面 /consult-v2/workbench/redial |
| `web/app/consult-v2/workbench/risk/page.tsx` | 页面 /consult-v2/workbench/risk |
| `web/app/consult-v2/workbench/settings/page.tsx` | 页面 /consult-v2/workbench/settings |
| `web/app/consult-v2/workbench/stat/page.tsx` | 页面 /consult-v2/workbench/stat |
| `web/app/fonts.ts` | fonts.ts / |
| `web/app/layout.tsx` | 布局 / |

### web/lib（4 个）

| 文件 | 说明 |
|---|---|
| `web/lib/consultation.ts` | （无说明） |
| `web/lib/feishu-schema.ts` | 飞书多维表格「询价任务管理」的字段结构：页面展示、同步脚本、建表三处共用这一份数据。 |
| `web/lib/phone.ts` | （无说明） |
| `web/lib/qwen-asr.ts` | （无说明） |

### web/lib/inquiry-v2（23 个）

| 文件 | 说明 |
|---|---|
| `web/lib/inquiry-v2/agent-workbench-helpers.ts` | Pure erasable TypeScript helpers for CCGPT S1 ConsoleShell Mega-Popover, |
| `web/lib/inquiry-v2/call-archive.ts` | FR-009 · 通话档案：溢出内容解析 + 六类记录拼装（纯函数，web/tests 离线覆盖）。 |
| `web/lib/inquiry-v2/calls-export.ts` | （无说明） |
| `web/lib/inquiry-v2/crm-helpers.ts` | Pure helper functions shared by ConsoleShell, /consult-v2/home, and /consult-v2/crm. |
| `web/lib/inquiry-v2/driver-client.ts` | Server-side bridge: spawn the python_bridge driver (offline, deterministic, 0-token). |
| `web/lib/inquiry-v2/eval-helpers.ts` | Pure erasable TypeScript helpers for /consult-v2/eval and /consult-v2/calls. |
| `web/lib/inquiry-v2/phone-guardrails.ts` | M8 Route B 安全护栏纯逻辑（服务端硬锁），供 /api/inquiry-v2/phone/* 路由复用。 |
| `web/lib/inquiry-v2/phone-presets.ts` | Approved whitelist directory labels & dynamic buyer-facts presentation helpers. |
| `web/lib/inquiry-v2/prompt-preview.ts` | M10 · 话术配置台纯逻辑（默认配置 / 体积护栏 / 指纹失效）。 |
| `web/lib/inquiry-v2/python_bridge/driver.py` | Workbench V2 bridge: Next.js API routes -> inquiry-v2 engine (M3 offline + M4 live). |
| `web/lib/inquiry-v2/python_bridge/tts_daemon.py` | Persistent warm TTS worker (JSON-lines over stdin/stdout) to eliminate cold Python/dashscope startup. |
| `web/lib/inquiry-v2/rehearsal.ts` | M8.5 · 测试演练纯逻辑：参考答词卡生成 + 行业感知默认演练供应商名。 |
| `web/lib/inquiry-v2/report-export.ts` | M8.5 · 询价结果导出与摘要格式化（纯函数，web/tests 离线覆盖）。 |
| `web/lib/inquiry-v2/s3-helpers.ts` | Pure erasable TypeScript helpers for CCGPT S3 pages: |
| `web/lib/inquiry-v2/s4-helpers.ts` | Pure erasable TypeScript helpers for CCGPT S4 CRM pages: |
| `web/lib/inquiry-v2/scenarios.ts` | M9-C · 预设询价场景（工作台与真机测试专页共用，避免两处文案漂移）。 |
| `web/lib/inquiry-v2/skill-helpers.ts` | Pure helper functions for /consult-v2/skills workbench (CCGPT P2). |
| `web/lib/inquiry-v2/task-queue.ts` | FR-014 · Phase 5 服务端任务队列：web 侧纯函数（与 driver.py 约定一一对应）。 |
| `web/lib/inquiry-v2/types.ts` | Shared view types between the consult-v2 workbench UI and the python_bridge driver. |
| `web/lib/inquiry-v2/voice-clone-core.ts` | MiniMax Voice Cloning core helpers (upload audio -> create cloned voice_id). |
| `web/lib/inquiry-v2/voice-token-core.ts` | 网页试麦令牌签发的可测试内核（W1 Day 3）：把房间创建接缝、房名前缀常量与 |
| `web/lib/inquiry-v2/voice-tts-worker.ts` | Persistent warm Python TTS worker pool (singleton per Node process). |
| `web/lib/inquiry-v2/workbench-helpers.ts` | Pure TypeScript helpers for CCGPT S2 Workbench UI (/consult-v2/workbench/*). |

### web/scripts（1 个）

| 文件 | 说明 |
|---|---|
| `web/scripts/e2e-m9c-phone-page.mjs` | M9-C 路由级冒烟：/consult-v2/phone 三栏专页（离线，不拨号）。 |

## 2. 源码文件 → 引用它的测试

| 源码文件 | 引用它的测试（用例数） |
|---|---|
| `services/agent/agent.py` | `tests/inquiry/test_m8_route_b.py`（10）、`tests/inquiry/test_r8_generic_architecture.py`（7）、`tests/inquiry/test_web_and_phone_parity.py`（8）、`tests/test_ccgpt_voice_pipeline.py`（13）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`tests/test_voice_post_call_qa.py`（7）、`tests/test_web_test_room_configuration.py`（10） |
| `services/agent/consultation_voice.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_presets.py`（9）、`tests/inquiry/test_conversation_rules.py`（24）、`tests/inquiry/test_conversation_turn.py`（14）、`tests/inquiry/test_filler_audio_r5.py`（14）、`tests/inquiry/test_ivr_dtmf.py`（25）、`tests/inquiry/test_llm_node_decision.py`（19）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m8_route_b.py`（10）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_phase0_benchmark_config.py`（6）、`tests/inquiry/test_phase0_config_fields.py`（8）、`tests/inquiry/test_phase3_ending_paths.py`（4）、`tests/inquiry/test_phase4_baseline.py`（3）、`tests/inquiry/test_r7_echo_and_turn_policy.py`（7）、`tests/inquiry/test_silence_watchdog_glue.py`（13）、`tests/inquiry/test_turn_equivalence.py`（4）、`tests/inquiry/test_voice_tuning_real_call.py`（5）、`tests/inquiry/test_w2_ivr_and_acoustic_guardrails.py`（8）、`tests/inquiry/test_web_and_phone_parity.py`（8）、`tests/test_ccgpt_p1_agent_adapters.py`（10）、`tests/test_ccgpt_voice_pipeline.py`（13）、`tests/test_voice_consultation.py`（5）、`tests/test_voice_post_call_qa.py`（7） |
| `services/agent/dtmf.py` | `tests/inquiry/test_ivr_dtmf.py`（25） |
| `services/agent/filler_audio.py` | `tests/inquiry/test_conversation_rules.py`（24）、`tests/inquiry/test_filler_audio_r5.py`（14）、`tests/test_ccgpt_p2_runtime_overrides.py`（4） |
| `services/agent/minimax_tts.py` | `tests/inquiry/test_voice_clone_tts_wiring.py`（3）、`tests/inquiry/test_web_and_phone_parity.py`（8）、`tests/test_ccgpt_p1_agent_adapters.py`（10）、`tests/test_minimax_tts.py`（12）、`tests/test_opening_audio.py`（10） |
| `services/agent/opening_audio.py` | `tests/inquiry/test_w2_ivr_and_acoustic_guardrails.py`（8）、`tests/inquiry/test_web_and_phone_parity.py`（8）、`tests/test_opening_audio.py`（10） |
| `services/agent/phone_transcript.py` | `tests/test_phone_transcript.py`（1） |
| `services/agent/preflight.py` | `tests/test_preflight.py`（9） |
| `services/agent/procurement_knowledge.py` | `tests/test_procurement_knowledge.py`（12） |
| `services/agent/qwen_streaming_stt.py` | `tests/test_agent_hotwords_forwarding.py`（15）、`tests/test_ccgpt_p1_agent_adapters.py`（10）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`tests/test_qwen_preflight.py`（2） |
| `services/agent/room_kind.py` | `tests/inquiry/test_phase0_room_kind.py`（24）、`tests/inquiry/test_web_and_phone_parity.py`（8）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`tests/test_voice_post_call_qa.py`（7）、`tests/test_web_test_room_configuration.py`（10） |
| `services/agent/runtime_overrides.py` | `tests/inquiry/test_w2_ivr_and_acoustic_guardrails.py`（8）、`tests/test_ccgpt_p2_runtime_overrides.py`（4） |
| `services/agent/silence_watchdog.py` | `tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_silence_watchdog.py`（8）、`tests/inquiry/test_silence_watchdog_glue.py`（13）、`tests/inquiry/test_turn_equivalence.py`（4）、`tests/inquiry/test_voice_tuning_real_call.py`（5） |
| `services/agent/turn_profile.py` | `tests/inquiry/test_conversation_rules.py`（24）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_r7_echo_and_turn_policy.py`（7） |
| `services/agent/wait_for_hello.py` | `tests/inquiry/test_conversation_rules.py`（24）、`tests/inquiry/test_llm_node_decision.py`（19） |
| `services/conversation/archive.py` | `tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/test_p0_stt_hotwords_and_qa.py`（7） |
| `services/conversation/brain.py` | `tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_conversation_rules.py`（24）、`tests/inquiry/test_conversation_stubs.py`（4）、`tests/inquiry/test_ec4c10af_fixes.py`（11）、`tests/inquiry/test_generic_dialogue_layer.py`（22）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_voice_tuning_real_call.py`（5）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`web/lib/inquiry-v2/python_bridge/tests/test_eval_and_preview_bridge.py`（20） |
| `services/conversation/call_loop.py` | `tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_yunfu_eval_runtime.py`（23） |
| `services/conversation/call_state.py` | `tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_ccgpt_skill_engine.py`（16）、`tests/inquiry/test_conversation_context.py`（13）、`tests/inquiry/test_ec4c10af_fixes.py`（11）、`tests/inquiry/test_llm_node_decision.py`（19）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/test_ccgpt_p1_agent_adapters.py`（10）、`tests/test_ccgpt_voice_pipeline.py`（13） |
| `services/conversation/context.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_conversation_context.py`（13）、`tests/inquiry/test_conversation_rules.py`（24）、`tests/inquiry/test_conversation_stubs.py`（4）、`tests/inquiry/test_conversation_turn.py`（14）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_ec4c10af_fixes.py`（11）、`tests/inquiry/test_generic_dialogue_layer.py`（22）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_prompt_preview_parity.py`（3）、`tests/inquiry/test_turn_equivalence.py`（4）、`tests/inquiry/test_turn_mode.py`（10）、`tests/inquiry/test_voice_tuning_real_call.py`（5）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`web/lib/inquiry-v2/python_bridge/tests/test_eval_and_preview_bridge.py`（20） |
| `services/conversation/de_robotize.py` | `tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ec4c10af_fixes.py`（11）、`tests/inquiry/test_generic_dialogue_layer.py`（22）、`tests/inquiry/test_hotplug_prompt_packs.py`（4）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_stream_filter.py`（7）、`tests/inquiry/test_turn_equivalence.py`（4）、`tests/inquiry/test_turn_policy_and_derobotize.py`（10）、`tests/inquiry/test_yunfu_eval_runtime.py`（23） |
| `services/conversation/eval_script_store.py` | `tests/inquiry/test_eval_script_store.py`（38）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`web/lib/inquiry-v2/python_bridge/tests/test_eval_and_preview_bridge.py`（20） |
| `services/conversation/ivr.py` | `tests/inquiry/test_ivr_dtmf.py`（25）、`tests/inquiry/test_w2_ivr_and_acoustic_guardrails.py`（8） |
| `services/conversation/live_session.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_phase2_eval_behavior.py`（13）、`tests/inquiry/test_turn_equivalence.py`（4） |
| `services/conversation/livekit_adapter.py` | `tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m8_route_b.py`（10）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_phase4_baseline.py`（3）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`tests/test_voice_post_call_qa.py`（7） |
| `services/conversation/prompt_builder.py` | `tests/inquiry/test_agent_intake_auto.py`（3）、`tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_ccgpt_presets.py`（9）、`tests/inquiry/test_conversation_turn.py`（14）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_ec4c10af_fixes.py`（11）、`tests/inquiry/test_filler_audio_r5.py`（14）、`tests/inquiry/test_first_round_refactor.py`（5）、`tests/inquiry/test_generic_dialogue_layer.py`（22）、`tests/inquiry/test_hotplug_prompt_packs.py`（4）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_opening_template_fallback.py`（10）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_r6_natural_dialog.py`（4）、`tests/inquiry/test_r8_generic_architecture.py`（7）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`tests/inquiry/test_turn_policy_and_derobotize.py`（10）、`tests/inquiry/test_voice_tuning_real_call.py`（5）、`tests/inquiry/test_web_and_phone_parity.py`（8）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_p0_stt_hotwords_and_qa.py`（7） |
| `services/conversation/rules.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_ccgpt_p2_skill_registry.py`（7）、`tests/inquiry/test_ccgpt_p3_compare_matrix.py`（11）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_skill_engine.py`（16）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_conversation_context.py`（13）、`tests/inquiry/test_conversation_rules.py`（24）、`tests/inquiry/test_conversation_stubs.py`（4）、`tests/inquiry/test_conversation_turn.py`（14）、`tests/inquiry/test_ec4c10af_fixes.py`（11）、`tests/inquiry/test_filler_audio_r5.py`（14）、`tests/inquiry/test_first_round_refactor.py`（5）、`tests/inquiry/test_generic_dialogue_layer.py`（22）、`tests/inquiry/test_llm_node_decision.py`（19）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_r7_echo_and_turn_policy.py`（7）、`tests/inquiry/test_r8_generic_architecture.py`（7）、`tests/inquiry/test_silence_watchdog_glue.py`（13）、`tests/inquiry/test_turn_policy_and_derobotize.py`（10）、`tests/inquiry/test_voice_tuning_real_call.py`（5）、`tests/inquiry/test_w2_ivr_and_acoustic_guardrails.py`（8）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`web/lib/inquiry-v2/python_bridge/tests/test_eval_and_preview_bridge.py`（20） |
| `services/conversation/scoring.py` | `tests/inquiry/test_ccgpt_p3_compare_matrix.py`（11）、`tests/inquiry/test_ccgpt_p3_qa_and_scoring.py`（9）、`tests/inquiry/test_conversation_stubs.py`（4） |
| `services/conversation/simulated_call.py` | `tests/inquiry/test_ccgpt_p3_compare_matrix.py`（11）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_eval_script_store.py`（38）、`tests/inquiry/test_generic_dialogue_layer.py`（22）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`web/lib/inquiry-v2/python_bridge/tests/test_eval_and_preview_bridge.py`（20） |
| `services/conversation/skill_registry.py` | `tests/inquiry/test_ccgpt_p2_skill_registry.py`（7）、`tests/inquiry/test_w2_ivr_and_acoustic_guardrails.py`（8） |
| `services/conversation/supplier_memory.py` | `tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_conversation_stubs.py`（4）、`tests/test_p0_stt_hotwords_and_qa.py`（7） |
| `services/conversation/text_sim.py` | `tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_l1_e2e.py`（21） |
| `services/conversation/tts_normalize.py` | `tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6） |
| `services/conversation/turn.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_conversation_context.py`（13）、`tests/inquiry/test_conversation_rules.py`（24）、`tests/inquiry/test_conversation_stubs.py`（4）、`tests/inquiry/test_conversation_turn.py`（14）、`tests/inquiry/test_ec4c10af_fixes.py`（11）、`tests/inquiry/test_generic_dialogue_layer.py`（22）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_phase2_eval_behavior.py`（13）、`tests/inquiry/test_plc_intake.py`（4）、`tests/inquiry/test_voice_tuning_real_call.py`（5）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`web/lib/inquiry-v2/python_bridge/tests/test_eval_and_preview_bridge.py`（20） |
| `services/conversation/web_voice_bridge.py` | `tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_voice_bridge_env.py`（9） |
| `services/delivery/compare/feishu_writer.py` | `tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_verifier_compare.py`（32） |
| `services/delivery/compare/rental_compare.py` | `tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_verifier_compare.py`（32） |
| `services/delivery/crm_store.py` | `tests/inquiry/test_ccgpt_p4_crm_and_redial.py`（9）、`tests/inquiry/test_ccgpt_p4_outreach_and_handoff.py`（3）、`tests/inquiry/test_ccgpt_s3_kb_and_intentions.py`（5）、`tests/inquiry/test_ccgpt_s4_crm_upgrade.py`（5）、`web/lib/inquiry-v2/python_bridge/tests/test_driver_crm.py`（4） |
| `services/delivery/handoff_router.py` | `tests/inquiry/test_ccgpt_p4_outreach_and_handoff.py`（3） |
| `services/delivery/outreach_adapters.py` | `tests/inquiry/test_ccgpt_p4_outreach_and_handoff.py`（3） |
| `services/delivery/redial_scheduler.py` | `tests/inquiry/test_ccgpt_p4_crm_and_redial.py`（9） |
| `services/delivery/verifier/grounded_verifier.py` | `tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_verifier_compare.py`（32） |
| `services/ledger/goal_manager/completion.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_goal_manager.py`（12）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_turn_mode.py`（10）、`tests/inquiry/test_verifier_compare.py`（32） |
| `services/ledger/goal_manager/ledger.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_first_round_refactor.py`（5）、`tests/inquiry/test_goal_manager.py`（12）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_plc_intake.py`（4）、`tests/inquiry/test_turn_mode.py`（10）、`tests/inquiry/test_turn_policy_and_derobotize.py`（10）、`tests/inquiry/test_verifier_compare.py`（32） |
| `services/ledger/goal_manager/reducer.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_first_round_refactor.py`（5）、`tests/inquiry/test_goal_manager.py`（12）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_turn_mode.py`（10）、`tests/inquiry/test_verifier_compare.py`（32） |
| `services/ledger/goal_manager/selector.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_goal_manager.py`（12）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_turn_mode.py`（10）、`tests/inquiry/test_verifier_compare.py`（32） |
| `services/ledger/goal_manager/snapshot.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_first_round_refactor.py`（5）、`tests/inquiry/test_goal_manager.py`（12）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_turn_mode.py`（10）、`tests/inquiry/test_verifier_compare.py`（32） |
| `services/ledger/phone_agent/asr_hotwords.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_conversation_context.py`（13）、`tests/inquiry/test_conversation_turn.py`（14）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_llm_node_decision.py`（19）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m8_route_b.py`（10）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_prompt_preview_parity.py`（3）、`tests/inquiry/test_silence_watchdog_glue.py`（13）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_voice_post_call_qa.py`（7） |
| `services/ledger/phone_agent/event_extractor.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_conversation_context.py`（13）、`tests/inquiry/test_conversation_turn.py`（14）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_llm_node_decision.py`（19）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m8_route_b.py`（10）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_prompt_preview_parity.py`（3）、`tests/inquiry/test_silence_watchdog_glue.py`（13）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_voice_post_call_qa.py`（7） |
| `services/ledger/phone_agent/guardrails.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_conversation_context.py`（13）、`tests/inquiry/test_conversation_turn.py`（14）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_llm_node_decision.py`（19）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m8_route_b.py`（10）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_prompt_preview_parity.py`（3）、`tests/inquiry/test_silence_watchdog_glue.py`（13）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_voice_post_call_qa.py`（7） |
| `services/ledger/phone_agent/quick_screen.py` | `tests/inquiry/test_m9g_naturalness.py`（6） |
| `services/ledger/phone_agent/session_core.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_conversation_context.py`（13）、`tests/inquiry/test_conversation_turn.py`（14）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_llm_node_decision.py`（19）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m8_route_b.py`（10）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_prompt_preview_parity.py`（3）、`tests/inquiry/test_silence_watchdog_glue.py`（13）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`tests/test_voice_post_call_qa.py`（7） |
| `services/phone-console/managed_calls.py` | `tests/test_phone_managed.py`（7） |
| `services/phone-console/server.py` | `tests/test_phone_console.py`（4） |
| `services/task/agent_store.py` | `tests/inquiry/test_agent_intake_auto.py`（3）、`tests/inquiry/test_ccgpt_s1_agent_store.py`（6）、`tests/inquiry/test_ccgpt_s2_workbench.py`（4）、`tests/inquiry/test_eval_script_store.py`（38）、`tests/inquiry/test_intake_llm_tune.py`（17）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`tests/inquiry/test_voice_clone_tts_wiring.py`（3）、`tests/inquiry/test_web_and_phone_parity.py`（8）、`tests/test_agent_hotwords_forwarding.py`（15）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`web/lib/inquiry-v2/python_bridge/tests/test_agent_compile_bridge.py`（7）、`web/lib/inquiry-v2/python_bridge/tests/test_eval_and_preview_bridge.py`（20） |
| `services/task/campaign_store.py` | `tests/inquiry/test_ccgpt_s2_workbench.py`（4）、`tests/inquiry/test_ccgpt_s4_crm_upgrade.py`（5） |
| `services/task/knowledge_store.py` | `tests/inquiry/test_ccgpt_s3_kb_and_intentions.py`（5） |
| `services/task/main_agent/auto_report.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_ccgpt_presets.py`（9）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_checkpointer.py`（4）、`tests/inquiry/test_conversation_context.py`（13）、`tests/inquiry/test_conversation_turn.py`（14）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_discovery.py`（35）、`tests/inquiry/test_ec4c10af_fixes.py`（11）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_filler_audio_r5.py`（14）、`tests/inquiry/test_first_round_refactor.py`（5）、`tests/inquiry/test_hotplug_prompt_packs.py`（4）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_llm_node_decision.py`（19）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m8_route_b.py`（10）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_phase4_baseline.py`（3）、`tests/inquiry/test_prompt_preview_parity.py`（3）、`tests/inquiry/test_r6_natural_dialog.py`（4）、`tests/inquiry/test_r8_generic_architecture.py`（7）、`tests/inquiry/test_silence_watchdog_glue.py`（13）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_task_queue.py`（24）、`tests/inquiry/test_turn_mode.py`（10）、`tests/inquiry/test_turn_policy_and_derobotize.py`（10）、`tests/inquiry/test_verifier_compare.py`（32）、`tests/inquiry/test_voice_tuning_real_call.py`（5）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`tests/test_voice_post_call_qa.py`（7） |
| `services/task/main_agent/compiler.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_ccgpt_presets.py`（9）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_checkpointer.py`（4）、`tests/inquiry/test_conversation_context.py`（13）、`tests/inquiry/test_conversation_turn.py`（14）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_discovery.py`（35）、`tests/inquiry/test_ec4c10af_fixes.py`（11）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_filler_audio_r5.py`（14）、`tests/inquiry/test_first_round_refactor.py`（5）、`tests/inquiry/test_hotplug_prompt_packs.py`（4）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_llm_node_decision.py`（19）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m8_route_b.py`（10）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_phase4_baseline.py`（3）、`tests/inquiry/test_plc_intake.py`（4）、`tests/inquiry/test_prompt_preview_parity.py`（3）、`tests/inquiry/test_r6_natural_dialog.py`（4）、`tests/inquiry/test_r8_generic_architecture.py`（7）、`tests/inquiry/test_silence_watchdog_glue.py`（13）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`tests/inquiry/test_task_queue.py`（24）、`tests/inquiry/test_turn_mode.py`（10）、`tests/inquiry/test_turn_policy_and_derobotize.py`（10）、`tests/inquiry/test_verifier_compare.py`（32）、`tests/inquiry/test_voice_tuning_real_call.py`（5）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`tests/test_voice_post_call_qa.py`（7） |
| `services/task/main_agent/feedback_advisor.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_ccgpt_presets.py`（9）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_checkpointer.py`（4）、`tests/inquiry/test_conversation_context.py`（13）、`tests/inquiry/test_conversation_turn.py`（14）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_discovery.py`（35）、`tests/inquiry/test_ec4c10af_fixes.py`（11）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_filler_audio_r5.py`（14）、`tests/inquiry/test_first_round_refactor.py`（5）、`tests/inquiry/test_hotplug_prompt_packs.py`（4）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_llm_node_decision.py`（19）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m8_route_b.py`（10）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_phase4_baseline.py`（3）、`tests/inquiry/test_prompt_preview_parity.py`（3）、`tests/inquiry/test_r6_natural_dialog.py`（4）、`tests/inquiry/test_r8_generic_architecture.py`（7）、`tests/inquiry/test_silence_watchdog_glue.py`（13）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_task_queue.py`（24）、`tests/inquiry/test_turn_mode.py`（10）、`tests/inquiry/test_turn_policy_and_derobotize.py`（10）、`tests/inquiry/test_verifier_compare.py`（32）、`tests/inquiry/test_voice_tuning_real_call.py`（5）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`tests/test_voice_post_call_qa.py`（7） |
| `services/task/main_agent/intake.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_call_archive.py`（33）、`tests/inquiry/test_ccgpt_p1_brain_voice.py`（12）、`tests/inquiry/test_ccgpt_presets.py`（9）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_checkpointer.py`（4）、`tests/inquiry/test_conversation_context.py`（13）、`tests/inquiry/test_conversation_turn.py`（14）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_discovery.py`（35）、`tests/inquiry/test_ec4c10af_fixes.py`（11）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_filler_audio_r5.py`（14）、`tests/inquiry/test_first_round_refactor.py`（5）、`tests/inquiry/test_hotplug_prompt_packs.py`（4）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_llm_node_decision.py`（19）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m8_route_b.py`（10）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_phase4_baseline.py`（3）、`tests/inquiry/test_plc_intake.py`（4）、`tests/inquiry/test_prompt_preview_parity.py`（3）、`tests/inquiry/test_r6_natural_dialog.py`（4）、`tests/inquiry/test_r8_generic_architecture.py`（7）、`tests/inquiry/test_silence_watchdog_glue.py`（13）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`tests/inquiry/test_task_queue.py`（24）、`tests/inquiry/test_turn_mode.py`（10）、`tests/inquiry/test_turn_policy_and_derobotize.py`（10）、`tests/inquiry/test_verifier_compare.py`（32）、`tests/inquiry/test_voice_tuning_real_call.py`（5）、`tests/inquiry/test_web_and_phone_parity.py`（8）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_p0_stt_hotwords_and_qa.py`（7）、`tests/test_voice_post_call_qa.py`（7） |
| `services/task/runtime/checkpointer.py` | `tests/inquiry/test_ccgpt_p2_skill_registry.py`（7）、`tests/inquiry/test_ccgpt_p3_compare_matrix.py`（11）、`tests/inquiry/test_ccgpt_s2_workbench.py`（4）、`tests/inquiry/test_checkpointer.py`（4）、`tests/inquiry/test_eval_script_store.py`（38）、`tests/inquiry/test_task_queue.py`（24） |
| `services/task/schemas/buyer_facts.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_ccgpt_s1_agent_store.py`（6）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_checkpointer.py`（4）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_discovery.py`（35）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_goal_manager.py`（12）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_plc_intake.py`（4）、`tests/inquiry/test_schemas.py`（9）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`tests/inquiry/test_task_queue.py`（24）、`tests/inquiry/test_verifier_compare.py`（32）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_agent_hotwords_forwarding.py`（15）、`tests/test_ccgpt_voice_pipeline.py`（13）、`tests/test_p0_stt_hotwords_and_qa.py`（7） |
| `services/task/schemas/call_result.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_ccgpt_s1_agent_store.py`（6）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_checkpointer.py`（4）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_discovery.py`（35）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_goal_manager.py`（12）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_plc_intake.py`（4）、`tests/inquiry/test_schemas.py`（9）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`tests/inquiry/test_task_queue.py`（24）、`tests/inquiry/test_verifier_compare.py`（32）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_agent_hotwords_forwarding.py`（15）、`tests/test_ccgpt_voice_pipeline.py`（13）、`tests/test_p0_stt_hotwords_and_qa.py`（7） |
| `services/task/schemas/call_task.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_ccgpt_s1_agent_store.py`（6）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_checkpointer.py`（4）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_discovery.py`（35）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_goal_manager.py`（12）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_ivr_dtmf.py`（25）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_plc_intake.py`（4）、`tests/inquiry/test_schemas.py`（9）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`tests/inquiry/test_task_queue.py`（24）、`tests/inquiry/test_verifier_compare.py`（32）、`tests/inquiry/test_web_and_phone_parity.py`（8）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_agent_hotwords_forwarding.py`（15）、`tests/test_ccgpt_voice_pipeline.py`（13）、`tests/test_p0_stt_hotwords_and_qa.py`（7） |
| `services/task/schemas/enums.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_ccgpt_s1_agent_store.py`（6）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_checkpointer.py`（4）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_discovery.py`（35）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_goal_manager.py`（12）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_plc_intake.py`（4）、`tests/inquiry/test_schemas.py`（9）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`tests/inquiry/test_task_queue.py`（24）、`tests/inquiry/test_verifier_compare.py`（32）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_agent_hotwords_forwarding.py`（15）、`tests/test_ccgpt_voice_pipeline.py`（13）、`tests/test_p0_stt_hotwords_and_qa.py`（7） |
| `services/task/schemas/field_spec.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_ccgpt_s1_agent_store.py`（6）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_checkpointer.py`（4）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_discovery.py`（35）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_goal_manager.py`（12）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_plc_intake.py`（4）、`tests/inquiry/test_schemas.py`（9）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`tests/inquiry/test_task_queue.py`（24）、`tests/inquiry/test_verifier_compare.py`（32）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_agent_hotwords_forwarding.py`（15）、`tests/test_ccgpt_voice_pipeline.py`（13）、`tests/test_p0_stt_hotwords_and_qa.py`（7） |
| `services/task/schemas/goal_event.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_ccgpt_s1_agent_store.py`（6）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_checkpointer.py`（4）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_discovery.py`（35）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_goal_manager.py`（12）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_plc_intake.py`（4）、`tests/inquiry/test_schemas.py`（9）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`tests/inquiry/test_task_queue.py`（24）、`tests/inquiry/test_verifier_compare.py`（32）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_agent_hotwords_forwarding.py`（15）、`tests/test_ccgpt_voice_pipeline.py`（13）、`tests/test_p0_stt_hotwords_and_qa.py`（7） |
| `services/task/schemas/inquiry_task.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_ccgpt_s1_agent_store.py`（6）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_checkpointer.py`（4）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_discovery.py`（35）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_goal_manager.py`（12）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_plc_intake.py`（4）、`tests/inquiry/test_schemas.py`（9）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`tests/inquiry/test_task_queue.py`（24）、`tests/inquiry/test_verifier_compare.py`（32）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_agent_hotwords_forwarding.py`（15）、`tests/test_ccgpt_voice_pipeline.py`（13）、`tests/test_p0_stt_hotwords_and_qa.py`（7） |
| `services/task/schemas/prompt_config.py` | `tests/inquiry/test_brain_led_dialogue.py`（19）、`tests/inquiry/test_ccgpt_presets.py`（9）、`tests/inquiry/test_ccgpt_s1_agent_store.py`（6）、`tests/inquiry/test_ccgpt_sim_scenarios.py`（7）、`tests/inquiry/test_ccgpt_slot4_and_turn.py`（8）、`tests/inquiry/test_checkpointer.py`（4）、`tests/inquiry/test_dialogue_profile.py`（28）、`tests/inquiry/test_discovery.py`（35）、`tests/inquiry/test_dynamic_subgoal.py`（17）、`tests/inquiry/test_feedback_advisor.py`（8）、`tests/inquiry/test_feishu_idempotency.py`（6）、`tests/inquiry/test_goal_manager.py`（12）、`tests/inquiry/test_intake_options.py`（10）、`tests/inquiry/test_l1_e2e.py`（21）、`tests/inquiry/test_livekit_adapter.py`（17）、`tests/inquiry/test_m10_llm_driven.py`（5）、`tests/inquiry/test_m85_hardening.py`（15）、`tests/inquiry/test_m9a.py`（7）、`tests/inquiry/test_m9b.py`（15）、`tests/inquiry/test_m9d.py`（23）、`tests/inquiry/test_m9g_naturalness.py`（6）、`tests/inquiry/test_main_agent.py`（30）、`tests/inquiry/test_p0_phone_dictation_and_guards.py`（10）、`tests/inquiry/test_plc_intake.py`（4）、`tests/inquiry/test_schemas.py`（9）、`tests/inquiry/test_simulated_call.py`（28）、`tests/inquiry/test_spider_robot_bracket_profile.py`（6）、`tests/inquiry/test_task_queue.py`（24）、`tests/inquiry/test_turn_mode.py`（10）、`tests/inquiry/test_verifier_compare.py`（32）、`tests/inquiry/test_yunfu_eval_runtime.py`（23）、`tests/test_agent_hotwords_forwarding.py`（15）、`tests/test_ccgpt_voice_pipeline.py`（13）、`tests/test_p0_stt_hotwords_and_qa.py`（7） |
| `services/task/tools/discovery.py` | `tests/inquiry/test_bocha_discovery.py`（3）、`tests/inquiry/test_discovery.py`（35）、`tests/inquiry/test_m9a.py`（7） |
| `web/app/api/consult-agent/route.ts` | `web/tests/consult-agent-route.test.mjs`（5） |
| `web/app/api/inquiry-v2/calls/[callId]/route.ts` | `web/tests/core-api-routes.test.mjs`（5） |
| `web/app/api/inquiry-v2/compare/route.ts` | `web/tests/core-api-routes.test.mjs`（5） |
| `web/app/api/inquiry-v2/eval-scripts/route.ts` | `web/tests/eval-scripts-route.test.mjs`（13）、`web/tests/voice-token-route.test.mjs`（15） |
| `web/app/api/inquiry-v2/intake/route.ts` | `web/tests/core-api-routes.test.mjs`（5） |
| `web/app/api/inquiry-v2/phone/dial/route.ts` | `web/tests/m8-phone-guardrails.test.mjs`（9）、`web/tests/phone-dial-agent-id.test.mjs`（23） |
| `web/app/api/inquiry-v2/phone/hangup/route.ts` | `web/tests/m8-phone-guardrails.test.mjs`（9）、`web/tests/phone-dial-agent-id.test.mjs`（23） |
| `web/app/api/inquiry-v2/phone/readiness/route.ts` | `web/tests/m8-phone-guardrails.test.mjs`（9） |
| `web/app/api/inquiry-v2/phone/status/route.ts` | `web/tests/m8-phone-guardrails.test.mjs`（9）、`web/tests/phone-dial-agent-id.test.mjs`（23） |
| `web/app/api/inquiry-v2/prompt-preview/route.ts` | `web/tests/core-api-routes.test.mjs`（5） |
| `web/app/api/inquiry-v2/qa/route.ts` | `web/tests/calls-closure-actions.test.mjs`（5） |
| `web/app/api/inquiry-v2/voice/token/route.ts` | `web/tests/voice-token-route.test.mjs`（15） |
| `web/app/api/inquiry-v2/voice/tts/route.ts` | `web/tests/opening-audition-route.test.mjs`（10） |
| `web/lib/inquiry-v2/agent-workbench-helpers.ts` | `web/tests/ccgpt-s1-ui.test.mjs`（8）、`web/tests/eval-scripts-route.test.mjs`（13）、`web/tests/minimal-nav-ui.test.mjs`（4）、`web/tests/opening-audition-route.test.mjs`（10）、`web/tests/p0-workbench-closure.test.mjs`（9）、`web/tests/voice-clone-route.test.mjs`（5） |
| `web/lib/inquiry-v2/call-archive.ts` | `web/tests/call-archive.test.mjs`（15）、`web/tests/ccgpt-eval-ui.test.mjs`（12）、`web/tests/p0-workbench-closure.test.mjs`（9） |
| `web/lib/inquiry-v2/calls-export.ts` | `web/tests/calls-closure-actions.test.mjs`（5）、`web/tests/calls-export.test.mjs`（4）、`web/tests/p0-workbench-closure.test.mjs`（9） |
| `web/lib/inquiry-v2/crm-helpers.ts` | `web/tests/ccgpt-crm-ui.test.mjs`（4） |
| `web/lib/inquiry-v2/driver-client.ts` | `web/tests/eval-scripts-route.test.mjs`（13）、`web/tests/opening-audition-route.test.mjs`（10）、`web/tests/phone-dial-agent-id.test.mjs`（23）、`web/tests/voice-token-route.test.mjs`（15） |
| `web/lib/inquiry-v2/eval-helpers.ts` | `web/tests/ccgpt-eval-ui.test.mjs`（12）、`web/tests/p0-workbench-closure.test.mjs`（9） |
| `web/lib/inquiry-v2/phone-guardrails.ts` | `web/tests/m8-phone-guardrails.test.mjs`（9） |
| `web/lib/inquiry-v2/phone-presets.ts` | `web/tests/call-archive.test.mjs`（15）、`web/tests/calls-closure-actions.test.mjs`（5）、`web/tests/p0-workbench-closure.test.mjs`（9）、`web/tests/phone-default-profile.test.mjs`（2）、`web/tests/phone-dial-agent-id.test.mjs`（23）、`web/tests/phone-presets.test.mjs`（4） |
| `web/lib/inquiry-v2/prompt-preview.ts` | `web/tests/m10-prompt-config.test.mjs`（4）、`web/tests/phone-presets.test.mjs`（4） |
| `web/lib/inquiry-v2/rehearsal.ts` | `web/tests/m85-export.test.mjs`（6）、`web/tests/m9a-dual-rehearsal.test.mjs`（2）、`web/tests/m9b-scripts.test.mjs`（1）、`web/tests/phone-presets.test.mjs`（4） |
| `web/lib/inquiry-v2/report-export.ts` | `web/tests/m85-export.test.mjs`（6） |
| `web/lib/inquiry-v2/s3-helpers.ts` | `web/tests/ccgpt-s3-ui.test.mjs`（3） |
| `web/lib/inquiry-v2/s4-helpers.ts` | `web/tests/ccgpt-s4-ui.test.mjs`（4） |
| `web/lib/inquiry-v2/skill-helpers.ts` | `web/tests/ccgpt-skills-ui.test.mjs`（4） |
| `web/lib/inquiry-v2/task-queue.ts` | `web/tests/task-queue.test.mjs`（6） |
| `web/lib/inquiry-v2/voice-clone-core.ts` | `web/tests/voice-clone-route.test.mjs`（5） |
| `web/lib/inquiry-v2/voice-token-core.ts` | `web/tests/voice-token-route.test.mjs`（15） |
| `web/lib/inquiry-v2/workbench-helpers.ts` | `web/tests/ccgpt-s2-ui.test.mjs`（3） |

## 3. 没有任何测试引用的源码文件

共 42 个（只列 services/、web/lib/、web/app/api/ 下的源码；`__init__.py` 和脚本不在此列）。

- `services/agent/qwen_stt.py`
- `web/app/api/consult-phone/route.ts`
- `web/app/api/consult/events/route.ts`
- `web/app/api/consult/feishu-pending/route.ts`
- `web/app/api/inquiry-v2/agents/[agentId]/route.ts`
- `web/app/api/inquiry-v2/agents/route.ts`
- `web/app/api/inquiry-v2/calls/[callId]/recording/route.ts`
- `web/app/api/inquiry-v2/calls/route.ts`
- `web/app/api/inquiry-v2/clarify/route.ts`
- `web/app/api/inquiry-v2/crm/route.ts`
- `web/app/api/inquiry-v2/discover/route.ts`
- `web/app/api/inquiry-v2/eval/route.ts`
- `web/app/api/inquiry-v2/feedback/analyze/route.ts`
- `web/app/api/inquiry-v2/feedback/apply/route.ts`
- `web/app/api/inquiry-v2/intentions/route.ts`
- `web/app/api/inquiry-v2/knowledge/route.ts`
- `web/app/api/inquiry-v2/login/logout/route.ts`
- `web/app/api/inquiry-v2/login/route.ts`
- `web/app/api/inquiry-v2/plan/route.ts`
- `web/app/api/inquiry-v2/plugins/route.ts`
- `web/app/api/inquiry-v2/profiles/route.ts`
- `web/app/api/inquiry-v2/publish-feishu/route.ts`
- `web/app/api/inquiry-v2/queue/next/route.ts`
- `web/app/api/inquiry-v2/run/route.ts`
- `web/app/api/inquiry-v2/session/finish/route.ts`
- `web/app/api/inquiry-v2/session/start/route.ts`
- `web/app/api/inquiry-v2/session/turn/route.ts`
- `web/app/api/inquiry-v2/session/voice-turn/route.ts`
- `web/app/api/inquiry-v2/skills/route.ts`
- `web/app/api/inquiry-v2/supplier-script/route.ts`
- `web/app/api/inquiry-v2/tasks/[taskId]/route.ts`
- `web/app/api/inquiry-v2/tasks/route.ts`
- `web/app/api/inquiry-v2/voice/asr/route.ts`
- `web/app/api/inquiry-v2/voice/clone/route.ts`
- `web/app/api/inquiry-v2/workbench/route.ts`
- `web/lib/consultation.ts`
- `web/lib/feishu-schema.ts`
- `web/lib/inquiry-v2/scenarios.ts`
- `web/lib/inquiry-v2/types.ts`
- `web/lib/inquiry-v2/voice-tts-worker.ts`
- `web/lib/phone.ts`
- `web/lib/qwen-asr.ts`

## 4. 测试文件清单（139 个文件，共 1461 条用例）

| 测试文件 | 用例数 | 引用的源码 |
|---|---|---|
| `tests/inquiry/test_agent_intake_auto.py` | 3 | `services/conversation/prompt_builder.py`、`services/task/agent_store.py` |
| `tests/inquiry/test_bocha_discovery.py` | 3 | `services/task/tools/discovery.py` |
| `tests/inquiry/test_brain_led_dialogue.py` | 19 | `services/agent/consultation_voice.py`、`services/conversation/context.py`、`services/conversation/live_session.py`、`services/conversation/prompt_builder.py`、`services/conversation/rules.py`、`services/conversation/turn.py`、`services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_call_archive.py` | 33 | `scripts/render-asterisk-allowlist.py`、`services/agent/consultation_voice.py`、`services/agent/silence_watchdog.py`、`services/conversation/archive.py`、`services/conversation/brain.py`、`services/conversation/context.py`、`services/conversation/de_robotize.py`、`services/conversation/live_session.py`、`services/conversation/rules.py`、`services/conversation/text_sim.py`、`services/conversation/turn.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_ccgpt_p1_brain_voice.py` | 12 | `services/conversation/archive.py`、`services/conversation/brain.py`、`services/conversation/call_state.py`、`services/conversation/context.py`、`services/conversation/rules.py`、`services/conversation/supplier_memory.py`、`services/conversation/turn.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_ccgpt_p2_skill_registry.py` | 7 | `services/conversation/rules.py`、`services/conversation/skill_registry.py`、`services/task/runtime/checkpointer.py` |
| `tests/inquiry/test_ccgpt_p3_compare_matrix.py` | 11 | `services/conversation/rules.py`、`services/conversation/scoring.py`、`services/conversation/simulated_call.py`、`services/task/runtime/checkpointer.py` |
| `tests/inquiry/test_ccgpt_p3_qa_and_scoring.py` | 9 | `services/conversation/scoring.py` |
| `tests/inquiry/test_ccgpt_p4_crm_and_redial.py` | 9 | `services/delivery/crm_store.py`、`services/delivery/redial_scheduler.py` |
| `tests/inquiry/test_ccgpt_p4_outreach_and_handoff.py` | 3 | `services/delivery/crm_store.py`、`services/delivery/handoff_router.py`、`services/delivery/outreach_adapters.py` |
| `tests/inquiry/test_ccgpt_presets.py` | 9 | `services/agent/consultation_voice.py`、`services/conversation/prompt_builder.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_ccgpt_s1_agent_store.py` | 6 | `services/task/agent_store.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_ccgpt_s2_workbench.py` | 4 | `services/task/agent_store.py`、`services/task/campaign_store.py`、`services/task/runtime/checkpointer.py` |
| `tests/inquiry/test_ccgpt_s3_kb_and_intentions.py` | 5 | `services/delivery/crm_store.py`、`services/task/knowledge_store.py` |
| `tests/inquiry/test_ccgpt_s4_crm_upgrade.py` | 5 | `services/delivery/crm_store.py`、`services/task/campaign_store.py` |
| `tests/inquiry/test_ccgpt_sim_scenarios.py` | 7 | `services/conversation/call_loop.py`、`services/conversation/context.py`、`services/conversation/rules.py`、`services/conversation/simulated_call.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_ccgpt_skill_engine.py` | 16 | `services/conversation/call_state.py`、`services/conversation/rules.py` |
| `tests/inquiry/test_ccgpt_slot4_and_turn.py` | 8 | `services/conversation/context.py`、`services/conversation/rules.py`、`services/conversation/turn.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_check_repo.py` | 25 | `scripts/check_repo.py` |
| `tests/inquiry/test_checkpointer.py` | 4 | `services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/runtime/checkpointer.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_conversation_context.py` | 13 | `services/conversation/call_state.py`、`services/conversation/context.py`、`services/conversation/rules.py`、`services/conversation/turn.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_conversation_rules.py` | 24 | `services/agent/consultation_voice.py`、`services/agent/filler_audio.py`、`services/agent/turn_profile.py`、`services/agent/wait_for_hello.py`、`services/conversation/brain.py`、`services/conversation/context.py`、`services/conversation/rules.py`、`services/conversation/turn.py` |
| `tests/inquiry/test_conversation_stubs.py` | 4 | `services/conversation/brain.py`、`services/conversation/context.py`、`services/conversation/rules.py`、`services/conversation/scoring.py`、`services/conversation/supplier_memory.py`、`services/conversation/turn.py` |
| `tests/inquiry/test_conversation_turn.py` | 14 | `services/agent/consultation_voice.py`、`services/conversation/context.py`、`services/conversation/prompt_builder.py`、`services/conversation/rules.py`、`services/conversation/turn.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_dialogue_metrics.py` | 16 | `scripts/eval_dialogue_metrics.py` |
| `tests/inquiry/test_dialogue_profile.py` | 28 | `services/conversation/context.py`、`services/conversation/prompt_builder.py`、`services/conversation/simulated_call.py`、`services/conversation/text_sim.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_discovery.py` | 35 | `services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py`、`services/task/tools/discovery.py` |
| `tests/inquiry/test_dynamic_subgoal.py` | 17 | `services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/ledger/phone_agent/event_extractor.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_ec4c10af_fixes.py` | 11 | `services/conversation/brain.py`、`services/conversation/call_state.py`、`services/conversation/context.py`、`services/conversation/de_robotize.py`、`services/conversation/prompt_builder.py`、`services/conversation/rules.py`、`services/conversation/turn.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_eot_service.py` | 7 | （未认出） |
| `tests/inquiry/test_eval_script_store.py` | 38 | `services/conversation/eval_script_store.py`、`services/conversation/simulated_call.py`、`services/task/agent_store.py`、`services/task/runtime/checkpointer.py` |
| `tests/inquiry/test_feedback_advisor.py` | 8 | `services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_feishu_idempotency.py` | 6 | `services/delivery/compare/feishu_writer.py`、`services/delivery/compare/rental_compare.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_filler_audio_r5.py` | 14 | `services/agent/consultation_voice.py`、`services/agent/filler_audio.py`、`services/conversation/prompt_builder.py`、`services/conversation/rules.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_first_round_refactor.py` | 5 | `services/conversation/prompt_builder.py`、`services/conversation/rules.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/snapshot.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_generic_dialogue_layer.py` | 22 | `services/conversation/brain.py`、`services/conversation/context.py`、`services/conversation/de_robotize.py`、`services/conversation/prompt_builder.py`、`services/conversation/rules.py`、`services/conversation/simulated_call.py`、`services/conversation/turn.py` |
| `tests/inquiry/test_goal_manager.py` | 12 | `services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_hotplug_prompt_packs.py` | 4 | `services/conversation/de_robotize.py`、`services/conversation/prompt_builder.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_intake_llm_tune.py` | 17 | `services/task/agent_store.py` |
| `tests/inquiry/test_intake_options.py` | 10 | `services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_ivr_dtmf.py` | 25 | `services/agent/consultation_voice.py`、`services/agent/dtmf.py`、`services/conversation/ivr.py`、`services/task/schemas/call_task.py` |
| `tests/inquiry/test_l1_e2e.py` | 21 | `services/conversation/live_session.py`、`services/conversation/livekit_adapter.py`、`services/conversation/text_sim.py`、`services/conversation/web_voice_bridge.py`、`services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_livekit_adapter.py` | 17 | `services/conversation/live_session.py`、`services/conversation/livekit_adapter.py`、`services/conversation/web_voice_bridge.py`、`services/delivery/compare/feishu_writer.py`、`services/delivery/compare/rental_compare.py`、`services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_llm_node_decision.py` | 19 | `services/agent/consultation_voice.py`、`services/agent/wait_for_hello.py`、`services/conversation/call_state.py`、`services/conversation/rules.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_m10_llm_driven.py` | 5 | `services/agent/consultation_voice.py`、`services/conversation/livekit_adapter.py`、`services/conversation/prompt_builder.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_m85_hardening.py` | 15 | `services/agent/consultation_voice.py`、`services/agent/turn_profile.py`、`services/conversation/livekit_adapter.py`、`services/conversation/prompt_builder.py`、`services/delivery/compare/feishu_writer.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_m8_route_b.py` | 10 | `services/agent/agent.py`、`services/agent/consultation_voice.py`、`services/conversation/livekit_adapter.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_m9a.py` | 7 | `services/agent/consultation_voice.py`、`services/conversation/prompt_builder.py`、`services/delivery/compare/rental_compare.py`、`services/delivery/verifier/grounded_verifier.py`、`services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py`、`services/task/tools/discovery.py` |
| `tests/inquiry/test_m9b.py` | 15 | `services/conversation/livekit_adapter.py`、`services/conversation/prompt_builder.py`、`services/delivery/compare/rental_compare.py`、`services/delivery/verifier/grounded_verifier.py`、`services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_m9d.py` | 23 | `services/agent/consultation_voice.py`、`services/conversation/livekit_adapter.py`、`services/conversation/prompt_builder.py`、`services/conversation/rules.py`、`services/conversation/tts_normalize.py`、`services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_m9g_naturalness.py` | 6 | `services/agent/consultation_voice.py`、`services/conversation/prompt_builder.py`、`services/conversation/tts_normalize.py`、`services/delivery/verifier/grounded_verifier.py`、`services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/quick_screen.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/profiles/workstation_rental_dual.json`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_main_agent.py` | 30 | `services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_opening_template_fallback.py` | 10 | `services/conversation/prompt_builder.py` |
| `tests/inquiry/test_p0_phone_dictation_and_guards.py` | 10 | `services/agent/consultation_voice.py`、`services/agent/silence_watchdog.py`、`services/conversation/brain.py`、`services/conversation/call_state.py`、`services/conversation/context.py`、`services/conversation/de_robotize.py`、`services/conversation/prompt_builder.py`、`services/conversation/rules.py`、`services/conversation/turn.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_phase0_benchmark_config.py` | 6 | `services/agent/consultation_voice.py` |
| `tests/inquiry/test_phase0_config_fields.py` | 8 | `services/agent/consultation_voice.py` |
| `tests/inquiry/test_phase0_room_kind.py` | 24 | `services/agent/room_kind.py` |
| `tests/inquiry/test_phase0_turn_metrics.py` | 10 | `scripts/eval_turn_metrics.py` |
| `tests/inquiry/test_phase2_eval_behavior.py` | 13 | `services/conversation/live_session.py`、`services/conversation/turn.py` |
| `tests/inquiry/test_phase3_ending_paths.py` | 4 | `services/agent/consultation_voice.py` |
| `tests/inquiry/test_phase4_baseline.py` | 3 | `services/agent/consultation_voice.py`、`services/conversation/livekit_adapter.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_plc_intake.py` | 4 | `services/conversation/turn.py`、`services/ledger/goal_manager/ledger.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_prompt_preview_parity.py` | 3 | `services/conversation/context.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`web/lib/inquiry-v2/python_bridge/driver.py` |
| `tests/inquiry/test_r6_natural_dialog.py` | 4 | `services/conversation/prompt_builder.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_r7_echo_and_turn_policy.py` | 7 | `services/agent/consultation_voice.py`、`services/agent/turn_profile.py`、`services/conversation/rules.py` |
| `tests/inquiry/test_r8_generic_architecture.py` | 7 | `services/agent/agent.py`、`services/conversation/prompt_builder.py`、`services/conversation/rules.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_schemas.py` | 9 | `services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_silence_watchdog.py` | 8 | `services/agent/silence_watchdog.py` |
| `tests/inquiry/test_silence_watchdog_glue.py` | 13 | `services/agent/consultation_voice.py`、`services/agent/silence_watchdog.py`、`services/conversation/rules.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_sim_replay_metrics.py` | 8 | `scripts/sim_replay_metrics.py` |
| `tests/inquiry/test_simulated_call.py` | 28 | `scripts/inspect_call_trace.py`、`services/conversation/call_loop.py`、`services/conversation/simulated_call.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_spider_robot_bracket_profile.py` | 6 | `services/conversation/eval_script_store.py`、`services/conversation/prompt_builder.py`、`services/conversation/simulated_call.py`、`services/task/agent_store.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_stream_filter.py` | 7 | `services/conversation/de_robotize.py` |
| `tests/inquiry/test_task_queue.py` | 24 | `services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/runtime/checkpointer.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py`、`web/lib/inquiry-v2/python_bridge/driver.py` |
| `tests/inquiry/test_turn_equivalence.py` | 4 | `services/agent/consultation_voice.py`、`services/agent/silence_watchdog.py`、`services/conversation/context.py`、`services/conversation/de_robotize.py`、`services/conversation/live_session.py` |
| `tests/inquiry/test_turn_mode.py` | 10 | `services/conversation/context.py`、`services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_turn_policy_and_derobotize.py` | 10 | `services/conversation/de_robotize.py`、`services/conversation/prompt_builder.py`、`services/conversation/rules.py`、`services/ledger/goal_manager/ledger.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_verifier_compare.py` | 32 | `services/delivery/compare/feishu_writer.py`、`services/delivery/compare/rental_compare.py`、`services/delivery/verifier/grounded_verifier.py`、`services/ledger/goal_manager/completion.py`、`services/ledger/goal_manager/ledger.py`、`services/ledger/goal_manager/reducer.py`、`services/ledger/goal_manager/selector.py`、`services/ledger/goal_manager/snapshot.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_voice_bridge_env.py` | 9 | `services/conversation/web_voice_bridge.py` |
| `tests/inquiry/test_voice_clone_tts_wiring.py` | 3 | `services/agent/minimax_tts.py`、`services/task/agent_store.py` |
| `tests/inquiry/test_voice_tuning_real_call.py` | 5 | `services/agent/consultation_voice.py`、`services/agent/silence_watchdog.py`、`services/conversation/brain.py`、`services/conversation/context.py`、`services/conversation/prompt_builder.py`、`services/conversation/rules.py`、`services/conversation/turn.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/inquiry/test_w2_ivr_and_acoustic_guardrails.py` | 8 | `services/agent/consultation_voice.py`、`services/agent/opening_audio.py`、`services/agent/runtime_overrides.py`、`services/conversation/ivr.py`、`services/conversation/rules.py`、`services/conversation/skill_registry.py` |
| `tests/inquiry/test_web_and_phone_parity.py` | 8 | `services/agent/agent.py`、`services/agent/consultation_voice.py`、`services/agent/minimax_tts.py`、`services/agent/opening_audio.py`、`services/agent/room_kind.py`、`services/conversation/prompt_builder.py`、`services/task/agent_store.py`、`services/task/main_agent/intake.py`、`services/task/schemas/call_task.py` |
| `tests/inquiry/test_yunfu_eval_runtime.py` | 23 | `scripts/yunfu_eval.py`、`services/conversation/call_loop.py`、`services/conversation/de_robotize.py`、`services/conversation/prompt_builder.py`、`services/conversation/rules.py`、`services/conversation/simulated_call.py`、`services/conversation/turn.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/inquiry/test_yunfu_ingest.py` | 28 | `scripts/yunfu_ingest.py` |
| `tests/test_agent_hotwords_forwarding.py` | 15 | `services/agent/qwen_streaming_stt.py`、`services/task/agent_store.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/test_ccgpt_p1_agent_adapters.py` | 10 | `services/agent/consultation_voice.py`、`services/agent/minimax_tts.py`、`services/agent/qwen_streaming_stt.py`、`services/conversation/call_state.py` |
| `tests/test_ccgpt_p2_runtime_overrides.py` | 4 | `services/agent/filler_audio.py`、`services/agent/runtime_overrides.py` |
| `tests/test_ccgpt_voice_pipeline.py` | 13 | `services/agent/agent.py`、`services/agent/consultation_voice.py`、`services/conversation/call_state.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/test_minimax_tts.py` | 12 | `services/agent/minimax_tts.py` |
| `tests/test_opening_audio.py` | 10 | `services/agent/minimax_tts.py`、`services/agent/opening_audio.py` |
| `tests/test_p0_stt_hotwords_and_qa.py` | 7 | `services/agent/agent.py`、`services/agent/qwen_streaming_stt.py`、`services/agent/room_kind.py`、`services/conversation/archive.py`、`services/conversation/brain.py`、`services/conversation/context.py`、`services/conversation/livekit_adapter.py`、`services/conversation/prompt_builder.py`、`services/conversation/rules.py`、`services/conversation/supplier_memory.py`、`services/conversation/turn.py`、`services/ledger/phone_agent/session_core.py`、`services/task/agent_store.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py`、`services/task/schemas/buyer_facts.py`、`services/task/schemas/call_result.py`、`services/task/schemas/call_task.py`、`services/task/schemas/enums.py`、`services/task/schemas/field_spec.py`、`services/task/schemas/goal_event.py`、`services/task/schemas/inquiry_task.py`、`services/task/schemas/prompt_config.py` |
| `tests/test_phone_console.py` | 4 | `services/phone-console/server.py` |
| `tests/test_phone_managed.py` | 7 | `services/phone-console/managed_calls.py` |
| `tests/test_phone_transcript.py` | 1 | `services/agent/phone_transcript.py` |
| `tests/test_preflight.py` | 9 | `services/agent/preflight.py` |
| `tests/test_procurement_knowledge.py` | 12 | `services/agent/procurement_knowledge.py` |
| `tests/test_qwen_preflight.py` | 2 | `services/agent/qwen_streaming_stt.py` |
| `tests/test_voice_consultation.py` | 5 | `services/agent/consultation_voice.py` |
| `tests/test_voice_post_call_qa.py` | 7 | `services/agent/agent.py`、`services/agent/consultation_voice.py`、`services/agent/room_kind.py`、`services/conversation/livekit_adapter.py`、`services/ledger/phone_agent/asr_hotwords.py`、`services/ledger/phone_agent/event_extractor.py`、`services/ledger/phone_agent/guardrails.py`、`services/ledger/phone_agent/session_core.py`、`services/task/main_agent/auto_report.py`、`services/task/main_agent/compiler.py`、`services/task/main_agent/feedback_advisor.py`、`services/task/main_agent/intake.py` |
| `tests/test_web_test_room_configuration.py` | 10 | `services/agent/agent.py`、`services/agent/room_kind.py` |
| `web/lib/inquiry-v2/python_bridge/tests/test_agent_compile_bridge.py` | 7 | `services/task/agent_store.py`、`web/lib/inquiry-v2/python_bridge/driver.py` |
| `web/lib/inquiry-v2/python_bridge/tests/test_driver.py` | 37 | `web/lib/inquiry-v2/python_bridge/driver.py` |
| `web/lib/inquiry-v2/python_bridge/tests/test_driver_agents.py` | 5 | `web/lib/inquiry-v2/python_bridge/driver.py` |
| `web/lib/inquiry-v2/python_bridge/tests/test_driver_crm.py` | 4 | `services/delivery/crm_store.py`、`web/lib/inquiry-v2/python_bridge/driver.py` |
| `web/lib/inquiry-v2/python_bridge/tests/test_driver_eval_qa.py` | 6 | `web/lib/inquiry-v2/python_bridge/driver.py` |
| `web/lib/inquiry-v2/python_bridge/tests/test_driver_s3.py` | 2 | `web/lib/inquiry-v2/python_bridge/driver.py` |
| `web/lib/inquiry-v2/python_bridge/tests/test_driver_skills.py` | 3 | `web/lib/inquiry-v2/python_bridge/driver.py` |
| `web/lib/inquiry-v2/python_bridge/tests/test_driver_workbench.py` | 2 | `web/lib/inquiry-v2/python_bridge/driver.py` |
| `web/lib/inquiry-v2/python_bridge/tests/test_eval_and_preview_bridge.py` | 20 | `services/conversation/brain.py`、`services/conversation/context.py`、`services/conversation/eval_script_store.py`、`services/conversation/rules.py`、`services/conversation/simulated_call.py`、`services/conversation/turn.py`、`services/task/agent_store.py`、`web/lib/inquiry-v2/python_bridge/driver.py` |
| `web/lib/inquiry-v2/python_bridge/tests/test_opening_preview_bridge.py` | 3 | `web/lib/inquiry-v2/python_bridge/driver.py` |
| `web/lib/inquiry-v2/python_bridge/tests/test_p0_bridge_fixes.py` | 7 | （未认出） |
| `web/tests/call-archive.test.mjs` | 15 | `web/lib/inquiry-v2/call-archive.ts`、`web/lib/inquiry-v2/phone-presets.ts` |
| `web/tests/calls-closure-actions.test.mjs` | 5 | `web/app/api/inquiry-v2/qa/route.ts`、`web/lib/inquiry-v2/calls-export.ts`、`web/lib/inquiry-v2/phone-presets.ts` |
| `web/tests/calls-export.test.mjs` | 4 | `web/lib/inquiry-v2/calls-export.ts` |
| `web/tests/ccgpt-crm-ui.test.mjs` | 4 | `web/lib/inquiry-v2/crm-helpers.ts` |
| `web/tests/ccgpt-eval-ui.test.mjs` | 12 | `web/lib/inquiry-v2/call-archive.ts`、`web/lib/inquiry-v2/eval-helpers.ts` |
| `web/tests/ccgpt-s1-ui.test.mjs` | 8 | `web/lib/inquiry-v2/agent-workbench-helpers.ts` |
| `web/tests/ccgpt-s2-ui.test.mjs` | 3 | `web/lib/inquiry-v2/workbench-helpers.ts` |
| `web/tests/ccgpt-s3-ui.test.mjs` | 3 | `web/lib/inquiry-v2/s3-helpers.ts` |
| `web/tests/ccgpt-s4-ui.test.mjs` | 4 | `web/lib/inquiry-v2/s4-helpers.ts` |
| `web/tests/ccgpt-skills-ui.test.mjs` | 4 | `web/lib/inquiry-v2/skill-helpers.ts` |
| `web/tests/consult-agent-route.test.mjs` | 5 | `web/app/api/consult-agent/route.ts` |
| `web/tests/core-api-routes.test.mjs` | 5 | `web/app/api/inquiry-v2/calls/[callId]/route.ts`、`web/app/api/inquiry-v2/compare/route.ts`、`web/app/api/inquiry-v2/intake/route.ts`、`web/app/api/inquiry-v2/prompt-preview/route.ts` |
| `web/tests/eval-scripts-route.test.mjs` | 13 | `web/app/api/inquiry-v2/eval-scripts/route.ts`、`web/lib/inquiry-v2/agent-workbench-helpers.ts`、`web/lib/inquiry-v2/driver-client.ts` |
| `web/tests/m10-prompt-config.test.mjs` | 4 | `web/lib/inquiry-v2/prompt-preview.ts` |
| `web/tests/m8-phone-guardrails.test.mjs` | 9 | `web/app/api/inquiry-v2/phone/dial/route.ts`、`web/app/api/inquiry-v2/phone/hangup/route.ts`、`web/app/api/inquiry-v2/phone/readiness/route.ts`、`web/app/api/inquiry-v2/phone/status/route.ts`、`web/lib/inquiry-v2/phone-guardrails.ts` |
| `web/tests/m85-export.test.mjs` | 6 | `web/lib/inquiry-v2/rehearsal.ts`、`web/lib/inquiry-v2/report-export.ts` |
| `web/tests/m9a-dual-rehearsal.test.mjs` | 2 | `web/lib/inquiry-v2/rehearsal.ts` |
| `web/tests/m9b-scripts.test.mjs` | 1 | `web/lib/inquiry-v2/rehearsal.ts` |
| `web/tests/minimal-nav-ui.test.mjs` | 4 | `web/lib/inquiry-v2/agent-workbench-helpers.ts` |
| `web/tests/opening-audition-route.test.mjs` | 10 | `web/app/api/inquiry-v2/voice/tts/route.ts`、`web/lib/inquiry-v2/agent-workbench-helpers.ts`、`web/lib/inquiry-v2/driver-client.ts` |
| `web/tests/p0-workbench-closure.test.mjs` | 9 | `web/components/consult-v2/voice-test-helpers.ts`、`web/lib/inquiry-v2/agent-workbench-helpers.ts`、`web/lib/inquiry-v2/call-archive.ts`、`web/lib/inquiry-v2/calls-export.ts`、`web/lib/inquiry-v2/eval-helpers.ts`、`web/lib/inquiry-v2/phone-presets.ts` |
| `web/tests/phone-default-profile.test.mjs` | 2 | `web/lib/inquiry-v2/phone-presets.ts` |
| `web/tests/phone-dial-agent-id.test.mjs` | 23 | `web/app/api/inquiry-v2/phone/dial/route.ts`、`web/app/api/inquiry-v2/phone/hangup/route.ts`、`web/app/api/inquiry-v2/phone/status/route.ts`、`web/lib/inquiry-v2/driver-client.ts`、`web/lib/inquiry-v2/phone-presets.ts` |
| `web/tests/phone-presets.test.mjs` | 4 | `web/lib/inquiry-v2/phone-presets.ts`、`web/lib/inquiry-v2/prompt-preview.ts`、`web/lib/inquiry-v2/rehearsal.ts` |
| `web/tests/task-queue.test.mjs` | 6 | `web/lib/inquiry-v2/task-queue.ts` |
| `web/tests/voice-clone-route.test.mjs` | 5 | `web/lib/inquiry-v2/agent-workbench-helpers.ts`、`web/lib/inquiry-v2/voice-clone-core.ts` |
| `web/tests/voice-token-route.test.mjs` | 15 | `web/app/api/inquiry-v2/eval-scripts/route.ts`、`web/app/api/inquiry-v2/voice/token/route.ts`、`web/components/consult-v2/voice-test-helpers.ts`、`web/lib/inquiry-v2/driver-client.ts`、`web/lib/inquiry-v2/voice-token-core.ts` |
