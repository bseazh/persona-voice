# 工作站租赁询价 Agent：GitHub 最新方案调研

> 调研日期：2026-11-26｜方法：GitHub 全网搜索（外呼/语音 agent/深度调研/线索生成/结构化抽取等 12 组关键词）+ 8 个最相关仓库克隆源码级深挖
> 需求来源：《工作站租赁询价Agent需求与首轮名单.docx》（2026-11-25）+ 客户需求提取

## 0. 需求链条拆解

客户需求：**AI 搜供应商电话 → 主动致电 → 按脚本核配置（低配 4070/高配 4090 两档）→ 问月租/半年租/一年租含税报价+押金/交期/保修 → 回填可比价明细表（Excel/CSV）**。首轮 4 家名单已给（优易/联想DaaS/易点云/信安云），要求来源网址+查询日期可追溯，纯销售代理/云算力/仅售机分别标记。

拆成五个能力环节：

| # | 环节 | 需要什么 | GitHub 有没有现成的 |
| --- | --- | --- | --- |
| ① | 供应商发现 | 中文搜索+官网抓取+电话提取+去重+标记 | ❌ 无直接可用；gpt-researcher/OpenOutreach 可借链路 |
| ② | 批量外呼编排 | 名单→并发拨→状态跟踪→未接回拨 | ⚠️ 模式可抄（bolna 的闭源、phoneflow 的批呼）；调度要自建 |
| ③ | 单通对话内核 | 电话拨号+脚本对话+挂断/转接 | ✅ 我们已有 LiveKit+网关；tetratensor 仓库模式同构可抄 |
| ④ | 对话中核价 | 两档配置×租期逐项问+复合输入拆分 | ✅ 前期调研已覆盖（Rasa slot 双通道/bolna graph 边抽取） |
| ⑤ | 报价回填与验收 | transcript→四格报价→CSV→抽查追溯 | ✅ bolna extraction 模式 + pydantic/instructor 底座 |

**总结论：没有任何单一仓库能直接解决这个需求（国内电话线路+租赁询价场景太垂直），但每个环节都有活跃的开源实现可以抄模式。最贴合的三件是：bolna（外呼引擎+通话后抽取）、phoneflow（LiveKit 之上的批呼+成本账本，2026 新项目）、tetratensor/LiveKit-Outbound-Caller（与我们的网关手机架构完全同构的外呼内核）。**

---

## 1. 供应商发现环节

### gpt-researcher（assafelovic，⭐30.9k，2026-11-23 活跃）
- **怎么做**：Planner 生成研究问题 → 并行「检索→爬取→摘要+来源追踪」→ Publisher 聚合去重产出带引用报告；另有 LangGraph 多 agent 版（researcher/writer/reviewer/fact_checker 等 14 角色）。数据源抽象在 `gpt_researcher/retrievers/`，用 `RETRIEVER=` 环境变量切换——**内置博查（bocha，中文搜索引擎）**、bing、duckduckgo、google、exa、searx 等；scrapers 支持 beautiful_soup/firecrawl/browser（JS 渲染）。
- **对租赁询价**：直接跑「深圳工作站租赁供应商调研」可行：`RETRIEVER=bocha,bing,duckduckgo`，报告自带来源 URL（满足 docx 的「来源网址」字段）。
- **要改的**：① 结构化字段（官网/电话/有无实体租赁）抽取需在 scraper 后自加；② 报告默认不标抓取日期（需 prompt 要求）；③ 单次约 $0.4/5 分钟，逐供应商批量要自加循环去重；④ 企查查类站点反爬，需 browser scraper 或人工兜底。

### OpenOutreach（eracle，⭐3.8k，2026-11-20 活跃）
- **怎么做**（B2B 线索链路，本仓库是编排器，核心在 openoutfind 子包）：
  1. LLM 把产品描述（两段 prose：卖什么+卖给谁）变成首批搜索词
  2. **bandit 式关键词游走**：按每词「命中数×合格数」决定下一个查询（`core/pipeline/walk.py`）
  3. **Search / Page / PageLead 三表落库**：记录哪个查询词、哪一页带来该线索——来源追溯的模板（`core/models.py:13-115`）
  4. LLM 逐个对照 ICP 判定并写 reason，384 维嵌入+高斯过程主动学习决定下一个判谁；合成「理想画像」冷启动
  5. 置信门限只对最佳线索花钱验证；Deal 状态机 QUALIFIED→…→RESOLVED（`deal.py:70-75`）
  6. Company 用规范化 key 去重；**被拒线索留库永不导出**；CSV 按固定列导出
- **对租赁询价**：① 「纯代理/云算力/仅售机」标记 = 它的封闭 Outcome 词表模式；② Search/PageLead 三表正对 docx 的「保存来源网址和查询日期」；③ 规范化 key 去重扩成「公司名+电话」双键；④ enrichment provider 六名字接口（NAME/is_configured/start/poll_once…）可直接换成高德/百度地图/1688 数据源。
- **不适用**：对象是「人」（LinkedIn），无电话字段；付费步是邮箱验证；邮件通道与电话外呼不对应。

### 抓取底座：crawl4ai（⭐87.8k，Apache，可自托管）/ firecrawl（⭐209k）+ 地图线索模式
- Google Maps scraper 类仓库（GMapsScraper ⭐87：名称/电话/网址/评分批量提取）证明「地图 POI → 线索表」模式成熟；**国内对应物是高德/百度地图 POI + 官网抓取**，无现成高质量 repo，需自写薄层（高德 POI API 返回电话字段）。

---

## 2. 批量外呼编排环节

### bolna（bolna-ai，⭐834，2026-11-25 活跃）—— 最完整的开源外呼引擎
- **数据模型**（`bolna/models.py`）：`AgentModel`(L1092) = name + `tasks[]`；`Task`(L1085) = task_type（conversation/extraction/summarization/notification/webhook）+ ToolsConfig + ConversationConfig（hangup_after_silence、voicemail、call_terminate 上限）。
- **对话引擎**：`agent_type` 含 graph_agent——`GraphNode`+`GraphEdge`(L687)，边条件 llm/expression/unconditional/event；**`GraphEdge.parameters` 声明「转移时收集的字段」→ 边即结构化抽取点**（graph_agent.py:1128）。工具：api_tools + 内置 `end_call`（constants.py:371，含 reason 参数）+ `transfer_call`（防重入 guard）+ web_search；`HangupReason` 细分 12 种挂断原因（enums.py:211）。
- **通话后抽取（核心可抄）**：后置 extraction task 把用户自定义 `extraction_json`（字段 schema）填进 `EXTRACTION_PROMPT`（prompts.py:4），通话结束拿全量 transcript 生成 `extracted_data` JSON（task_manager.py:3186-3233）；per-call output 报文含 transcript/hangup_detail/extracted_data/全链路延迟。**回填表格在闭源 server，引擎只吐 JSON。**
- **电话抽象**：TelephonyProvider 枚举含 twilio/exotel/plivo/**sip-trunk**/freeswitch；sip_trunk.py 是 Asterisk chan_websocket(ulaw) 实现——**原生可接 SIP 网关**。
- **关键局限**：README 明确 campaign/号码池/Dashboard 在闭源 bolna-server——**批量调度要自建**（我们已有任务池，正好承接）。

### phoneflow（getphoneflow，⭐94，2026-05 新项目，活跃）—— LiveKit 之上的低代码外呼平台
- **怎么做**：React Flow canvas，节点仅 `conversation`（instructions + endCall/extractVariables/transferCall/工具/知识库）和 `end` 两类；边条件 prompt/expression/always。运行时是 **LiveKit Agents worker**：每个节点的边编译成动态 LLM 工具 `notify_condition_N_met`；`extract_variables` 按 zod 动态生成参数 schema；切节点=updateInstructions+updateTools（flow/agent.ts:60-276）。**outbound = agent dispatch + `sip.createSipParticipant`**（lib/livekit.ts:255-295），批呼=CSV 收件人（含每号码变量）→ worker 循环触发。
- **成本账本（独家）**：calls 表按通话存 stt/llm/tts/telephony/platform/total 六列 numeric(12,6)，按时长×价目估算（db/schema/calls.ts:60-65）。
- **对租赁询价**：与我们的 LiveKit 架构直接同构，「配置→运行时图」几乎可整体移植；extract_variables 工具化=逐项核价的回填机制；六列成本账本直接建表。

### AgentLine（AgentLineHQ，⭐64，2026-06 新项目）—— 「电话=MCP 工具」薄层
- FastAPI 路由用 FastAPI-MCP 按 operation_id **自动转成 MCP 工具**挂 `/mcp`（main.py:196-370）：make_outbound_call / get_call_transcript / push_call_context（通话中注入上下文）/ poll_events；CallRequest 支持**每次通话覆盖 system_prompt**（models/call.py:8-17）——正好承载「每家供应商定制脚本」。电话通道经 SignalWire/Twilio/Telnyx 的 TwiML `<Connect><Stream>` 回自建管线。
- 可抄：MCP 化封装法、per-call prompt 覆盖、事件信箱。不适用：转写是自由文本、无结构化提取、无成本字段。

### TEN-framework（⭐11.2k，活跃）—— 中文社区语音 agent 框架
- Extension（STT/LLM/TTS/VAD 独立组件）→ 声明式 Graph → Packages；TMAN Designer 可视化画布。**官方外呼示例** `ai_agents/agents/examples/voice-assistant-sip-twilio/`：REST 控制层（POST /api/calls 创建外呼/DELETE 挂断/webhook 回调）+ Twilio SIP 8kHz 音频流。
- 可抄：外呼 REST 控制层换 prompt 即跑；TMAN Designer 思路做询价进度可视化。国内落地需自建 SIP 网关（同我们现状）。

---

## 3. 单通外呼内核环节（与现有网关手机架构对照）

### LiveKit-Outbound-Caller-Voice-Agent（tetratensor，⭐19）—— 与我们最同构
- **怎么做**：`outbound-trunk-example.json` 定义 SIP trunk（address/主叫号/auth）→ worker 以 agent_name 注册 → `lk dispatch create --metadata "+被叫号"` → entrypoint 取 metadata 调 `ctx.api.sip.create_sip_participant` 拨号（agent.py:105-112）→ 30s 轮询 `sip.callStatus` 区分 **active/拒接/未接**（:120-139）；工具挂 end_call/confirm_appointment/**detected_answering_machine（留言检测挂断）**；CLI 带 healthcheck（校验 env）/prewarm（预载 VAD 降首包延迟）。
- **关键点**：trunk address 可指向**任意 SIP 网关**而非必须 Twilio——和我们的网关手机架构完全同构，照抄它的「dispatch→拨号→callStatus 轮询→分类结局」即可。

### leads-reactivation-with-AI-Voice-Agent（kaymen99，⭐59）—— 编排层模式
- 号码表按状态过滤 → 串行循环外呼 → **leadID 随通话携带、事后凭 ID 回填** → 自建 Pydantic schema（summary + interested 三档 + justification）LLM 结构化提取 → 10 字段按表头回写 Sheets/Airtable；endedReason（未接通/结束原因）独立字段落表。
- 局限：强绑 Vapi/Retell/Twilio，无并发无重拨；但「循环+凭 ID 回填」模式通用。

### contact-center（caoliang1918，⭐656，中文 freeswitch，2025-03 停更）—— 国内呼叫中心表设计参考
- FreeSWITCH 纯媒体层 + Java ESL 事件驱动（控制面/媒体面分离，与 LiveKit 思路同构）。**话单三表模型最有参考价值**：`cc_call_log`（一通一行 + `follow_data` 4096 随路 JSON）+ `cc_call_device`（每设备振铃/桥接分时刻 + ring_cause 回铃音识别）+ `cc_call_detail`（流程轨迹），外加 `cc_call_speech_text` 落 ASR 全文——这是「询价通话审计+报价回填」表设计的直接模板（call_log 加 JSON 随路数据承载报价字段）。
- 不适用：README 宣称的「任务外呼」批量拨叫在闭源商业版，开源部分只有坐席点击外呼；话术是传统 IVR XML，无 LLM；已停更，不做基座。

---

## 4. 报价回填与验收环节

| 工具 | 作用 | 状态 |
| --- | --- | --- |
| bolna extraction task | `extraction_json` schema → 全量 transcript → `extracted_data`（缺项可要求填「待确认」） | 模式可直接移植成我们任务池的回传逻辑 |
| instructor（⭐14.1k）/ pydantic-ai（⭐21.4k，已含 realtime voice） | transcript→Pydantic schema JSON 的通用底座；报价行模型（供应商/档位/租期/月租/含税/押金/交期/保修/跟进状态） | 成熟稳定 |
| 飞书多维表格（已建 RyDcb6yP6 任务池+回传） | 回填落库 + 导出 CSV | 已有，加「租赁模式」字段组即可 |

验收按 τ²-bench 思路（前期调研结论）：**只定义金标准业务终态**（四格报价齐+可追溯），不比对对话文本；缺项填「待确认」+原因；区分网页参考/电话口报/书面确认三档证据。

---

## 5. 与现有 persona-voice 资产的衔接（哪些已有、哪些借、哪些自建）

| 环节 | 现状 | 借 GitHub | 需自建 |
| --- | --- | --- | --- |
| 供应商搜索 | 无 | gpt-researcher（bocha 中文检索）+ OpenOutreach 链路表设计 | 名单表字段/标签（对齐 docx）+ 高德/官网抓取薄层 |
| 批量调度 | 任务池+飞书多维表格已建 | phoneflow 批呼循环+成本六列账本 | 名单→dispatch 循环、限速、重拨状态机 |
| 拨号内核 | LiveKit+网关手机已有 | tetratensor 的 callStatus 轮询/留言检测/结局分类 | 少量：接通分类字段补齐 |
| 对话脚本 | 询价模板 templates.ts（标准/定制/借样带料/加微信）已随 daa838a | bolna graph「边即抽取点」；B2 边界口径（end_call 工具+复合输入拆分） | 租赁模式话术四段（开场分流/核配置/问价/售后）+租赁分支 |
| 报价回填 | 四段回传已有 | bolna extraction_json 模式 + instructor | 租赁报价 schema（两档×两租期四格） |
| 验收 | 16 条测试样例+红线（只打测试号） | τ²-bench 业务终态验收 | 抽查追溯流程（录音+转写+来源 URL+回填行） |

## 6. 明天跑通第一单的最小路径（建议）

1. **搜索**（半天）：跑 gpt-researcher（RETRIEVER=bocha）生成「深圳工作站租赁」调研报告 → 人工/LLM 抽取补充名单至 8-10 家 → 建名单表（dedupe_key=公司名+电话，source_url/query_date/标记词表）
2. **话术**（半天）：docx 四段脚本落成租赁模板（沿用 B2 边界口径：能租/只销售/缺货/未接通/拒绝五分支 + 复合输入拆分 + end_call 工具）
3. **回填 schema**（2 小时）：Pydantic 模型 `RentalQuote{tier, term, monthly, total, tax_included, deposit, lead_time, warranty, status="待确认"}`，转写后抽取写回飞书表格
4. **外呼**（已有链路）：任务模式拨号打 4 家名单，接通分类（接通/拒接/未接/留言）按 tetratensor 模式落字段
5. **验收**：抽查 1 个完整报价+1 项配置替代+1 条未接通记录，均能回溯（录音+转写+回填行）

> ⚠️ 两条红线不变：测试阶段真实外呼只打已确认测试号；首轮名单是客户明确给的供应商电话，正式拨打前需客户确认授权。

## 附：候选仓库元数据（2026-11-26 实测）

| 仓库 | Stars | 最近推送 | 一句话定位 |
| --- | --- | --- | --- |
| firecrawl/firecrawl | 209,720 | 2026-11-25 | 知识基础设施：搜索/抓取/550+ 数据源 |
| unclecode/crawl4ai | 87,861 | 2026-11-23 | Apache 开源 LLM 友好爬虫，可自托管 |
| assafelovic/gpt-researcher | 30,905 | 2026-11-23 | 自主深度调研 agent（含中文 bocha 检索） |
| pydantic/pydantic-ai | 21,383 | 2026-11-25 | Python agent 框架，typed 端到端 |
| langchain-ai/open_deep_research | 12,675 | 2026-08-10 | LangChain 深度调研 |
| TEN-framework/ten-framework | 11,244 | 2026-11-25 | 中文社区语音 agent 框架（有 SIP 外呼示例） |
| 567-labs/instructor | 14,142 | 2026-11-19 | LLM 结构化输出 |
| eracle/OpenOutreach | 3,840 | 2026-11-20 | B2B 线索生成链路（搜索→判定→触达） |
| bolna-ai/bolna | 834 | 2026-11-25 | 开源外呼语音 AI 引擎（campaign 闭源） |
| caoliang1918/contact-center | 656 | 2025-03 停更 | 国内 freeswitch 呼叫中心（表设计参考） |
| getphoneflow/phoneflow | 94 | 2026-11-24 | LiveKit 之上低代码外呼平台（2026 新） |
| AgentLineHQ/AgentLine | 64 | 2026-10-21 | 电话=MCP 工具薄 API 层（2026 新） |
| kaymen99/leads-reactivation | 59 | 2024-12 | Vapi/Retell 外呼+事后抽取样例 |
| tetratensor/LiveKit-Outbound-Caller | 19 | 2025-09 | LiveKit SIP 外呼内核 demo（与我们同构） |
| vocode-dev/vocode-core | 已 404 | — | 已下架（原 ⭐8k 级外呼框架，退场信号） |
