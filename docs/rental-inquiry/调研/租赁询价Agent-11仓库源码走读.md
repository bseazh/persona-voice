## 〇、怎么读这篇

这是《租赁询价 Agent：GitHub 方案调研与现阶段问题》的源码走读篇：11 个核心仓库全部 shallow clone 落地读代码（2026-11-25/26），每个仓库回答三个问题——**处理什么问题、代码里怎么处理的、我们抄什么**。带文件:行号证据，可复查。

![图0：11 个仓库总览地图](@./fig0-map.png)

## 一、外呼电话线（6 个仓库）

### 1. bolna（⭐834）——开源外呼引擎里机制最全的一个

**处理什么问题：** 外呼对话要「流程可控 + 字段能收 + 挂断可靠 + 结果结构化」四件事同时成立。

**怎么处理的（引擎数据流）：**

![图1：bolna 引擎内部数据流](@./fig11-bolna.png)

- **配置侧**：AgentModel = name + tasks[]（models.py:1092）；Task = task_type（conversation/extraction/summarization/notification/webhook）+ ToolsConfig（transcriber/llm_agent/synthesizer/api_tools）+ ConversationConfig。**静默挂断、留言检测、时长上限全部配置化，不靠 prompt**——护栏放代码层是它鲜明的立场。
- **graph 对话「边即抽取点」**：GraphEdge 边条件支持 llm/expression/unconditional/event，**GraphEdge.parameters 声明「转移时顺带收集的字段」→ 写入 node_extracted_data**（graph_agent.py:1128）——话题聊到哪块，那块的结构化字段当场落袋，不靠聊完凭记忆补。
- **挂断归代码**：平台注入 end_call(reason) 工具（constants.py:371），HangupReason 细分 12 种挂断原因（enums.py:211）；transfer_call 有 has_transfer 防重入。模型只能申请，引擎执行并归档。
- **通话后 extraction**：用户自定义 extraction_json（字段 schema）+ EXTRACTION_PROMPT → 通话结束拿全量 transcript 生成 extracted_data（task_manager.py:3186-3233）；per-call 输出报文含转写/hangup_detail/抽取结果/全链路延迟。
- **⚠ 边界**：开源部分只有引擎；**campaign 批量调度、号码池、Dashboard 全在闭源 bolna-server**（README:32-38）——批量名单管理要自建。电话通道枚举里有 **sip-trunk**（Asterisk chan_websocket 实现），可接自建网关。

**我们抄三件：** ① extraction prompt 模板模式；② end_call 工具定义 + 12 种挂断原因枚举；③ per-call 输出报文结构。

### 2. tetratensor / phoneflow / AgentLine / kaymen99——「电话打出去」的四种形态

![图2：四种形态对比](@./fig11-platforms.png)

**tetratensor/LiveKit-Outbound-Caller（⭐19，自建内核 demo）**
- **怎么处理**：worker 以 agent_name 注册 → dispatch 带 metadata（被叫号）→ entrypoint 调 create_sip_participant 拨出（agent.py:105-112）；30s 轮询 **sip.callStatus** 区分接通/拒接/未接/DTMF（:120-139）；挂 detected_answering_machine 留言机检测工具；CLI 带 healthcheck（校验 env）/prewarm（预载 VAD 降首包延迟）。
- **解决什么问题**：拨号状态是**轮询得出的代码事实**，不问模型；「留言机」这种分支有专门工具兜底。
- **对我们**：trunk 可指任意 SIP 网关，**与我们的网关手机架构完全同构**；接通分类字段直接照抄。

**phoneflow（⭐94，2026 新，LiveKit 低代码平台）**
- **怎么处理**：画布节点仅 conversation/end 两类；**每个节点的条件边编译成动态 LLM 工具 notify_condition_N_met**；extract_variables 按 zod 动态生成参数 schema（flow/agent.ts:108-213）；运行时就是 LiveKit Agents worker，切节点 = updateInstructions + updateTools 并过滤旧节点条件工具防污染（:225-276）；批呼 = CSV 名单（每号码带变量）循环触发；**calls 表六列成本账本**（stt/llm/tts/telephony/平台/合计，calls.ts:60-65）。
- **解决什么问题**：非工程师怎么搭话术流程（画布声明式）；一通话钱花在哪（逐通话分项记账）。
- **对我们**：「配置→运行时图」与我们架构同构可整体移植；成本账本直接建表。

**AgentLine（⭐64，2026 新，电话=MCP 工具薄层）**
- **怎么处理**：FastAPI-MCP 按 operation_id **把 REST 路由自动转成 MCP 工具**挂 /mcp（main.py:196-370）：make_outbound_call / get_call_transcript / push_call_context（通话中人工注入上下文）/ poll_events；CallRequest 支持**逐通话覆盖 system_prompt/voice/model**（models/call.py:8-17）；通道经 TwiML `Connect/Stream` 把媒体 WebSocket 回自建管线。
- **解决什么问题**：怎么让任意 LLM/编码 agent「会打电话」；每家供应商脚本不同怎么办（per-call prompt 覆盖）。

**kaymen99/leads-reactivation（⭐59，平台 API 编排样例）**
- **怎么处理**：CRM 按 Status=NEW 过滤号码 → 串行循环外呼（app.py:55-68）→ **leadID 塞进 assistant_overrides.variable_values 随通话携带** → webhook 收 end-of-call-report → **凭 leadID 回填**表格行；自建 Pydantic schema（summary+意向三档+justification）LLM 提取 → 10 字段 batchUpdate 回 Sheets，endedReason 独立字段落表。
- **解决什么问题**：「哪通电话」和「哪行结果」怎么对上（ID 全程携带）。
- **短板**：强绑 Vapi/Retell/Twilio，无并发无重拨——模式可抄，实现不抄。

### 3. contact-center（⭐656，中文，已停更）——传统呼叫中心的沉淀

![图3：话单三表与控制面/媒体面分离](@./fig11-contact.png)

- **怎么处理**：FreeSWITCH 只做媒体/SIP 层，Java 侧 fs-api 以 **ESL inbound 长连接**订阅事件、通道 park 后状态机驱动（FsListen.java:522），外呼即 Java 发起 originate（:424），自定义 SIP 头 V9-CALL-ID 关联话单——**控制面/媒体面分离，与 LiveKit 思路同构**。
- **最有价值的资产——话单三表**：cc_call_log（一通一行 + **follow_data 4096 字符随路 JSON** = 报价字段的现成容器 + answer_flag 四态接通标识）/ cc_call_device（每设备振铃/桥接**分时刻** + ring_cause **回铃音识别**）/ cc_call_detail（流程轨迹 transfer_type 1-10）+ cc_call_speech_text（**ASR 全文**，带 asrProduct 厂商字段）——「询价通话审计+回填」的表设计模板。
- **⚠ 不抄**：README 宣称的任务外呼批量拨叫在**闭源商业版**；话术=传统 IVR XML，无 LLM；ASR 走 MRCP 非流式；大半代码是 ACD/坐席状态机，对无人值守 AI 外呼冗余。

## 二、供应商搜索线（3 个仓库）

### 4. gpt-researcher（⭐30.9k）——自主调研 agent

![图4：一次调研的内部流水线](@./fig11-researcher.png)

- **处理什么问题**：「给我一份带来源的调研」= 计划→检索→抓取→压缩→写作五步自动化；人肉单查询会漏子话题。
- **怎么处理**：GPTResearcher（agent.py:42）组装五个技能组件；choose_agent 给查询匹配角色提示 → 首轮检索 → **LLM 生成子查询**（plan_research_outline，researcher.py:86-119）→ asyncio.gather 并发（每子查询：retriever 搜 URL → requires_scraping 判断 → browse_urls 抓取 → 压缩）→ **select_context 压缩**：总内容 <8000 字符全用，超了按 BM25 关键词排序（本地毫秒级，中文 unicode 分词）或向量阈值 0.35，每子查询留 10 段（context/select.py:53）→ 带引用写报告（来源 URL 自动附）。
- **两个关键抽象**：retriever 换源 = **RETRIEVER 环境变量**（内置 bocha 博查中文；自定义只需实现 search() 两方法——换高德/百度 POI 就走这个缝）；scraper 是**单选不是 fallback 链**，内置质量闸门（反爬挑战页识别、PDF 误检重试、<100 字符拒收）。
- **澄清一个误区**：multi_agents（LangGraph 版）7 个角色是在主链路外面包编排/审校层，检索抓取仍复用主链路——「角色多」不等于「多份爬虫」。
- **要自己补**：输出是自然语言报告，结构化字段（官网/电话/实体租赁）要下游再抽 JSON；查询日期要自己打戳；批量供应商要外层循环 + 共享 visited_urls 去重。

### 5. OpenOutreach（⭐3.8k）——线索的一生

**处理什么问题**：线索「判得对、查得省、可复核」。

![图5：OpenOutreach 状态机 × crawl4ai 抓取管线](@./fig11-outreach-crawl.png)

- **怎么处理**：ICP=两段散文（卖什么+卖给谁，config/models.py:68-69）→ LLM 生成搜索词 → **bandit 式游走**（按每词「命中×合格」决定下一个查哪个，core/pipeline/walk.py）→ **Search/Page/PageLead 三表留痕**（哪个词哪页带来该线索，core/models.py:13-115）→ LLM 逐条判定**必写 reason** 存 Deal.reason（deal.py:127），384 维嵌入+高斯过程主动学习决定下一个判谁 → 状态机推进（deal.py:70-75）→ Company 规范化 key 去重；**被拒线索留库永不导出**，CSV 固定列、故意无 score 列——分数只做内部花钱门限。
- **我们直接套**：封闭标记词表（实体租赁/纯代理/云算力/仅售机）+ 去重键（规范化公司名+电话双键）+ 三表留痕（来源网址/查询日期）+ 首触名单门限（有企业电话+实体证据才进首轮）。

### 6. crawl4ai（⭐87.8k）——网页变干净文本

**处理什么问题**：官网价格页/产品页是给人看的，LLM 读不了——中间需要「渲染+降噪+抽取」管线。

- **怎么处理**：arun()（async_webcrawler.py:217）→ Playwright 渲染（wait_for/全页滚动/去浮层/延迟内容）→ **PruningContentFilter 启发式剪枝出 fit_markdown**：自底向上给每节点打综合分 = 文本密度 + 链接密度（导航特征）+ 标签权重 + class/id 负模式（nav|ads|promo）+ 文本长度，低于动态阈值整枝剪掉（content_filter_strategy.py:542-846）——**零 LLM 成本的正文提取**；结构化抽取三选一：JsonCss schema（零 LLM 快且免费）/ LLM 分块抽取 / generate_schema 用 LLM 从示例 HTML 反推 CSS schema；站内深爬 BFSDeepCrawl + FilterChain + KeywordRelevanceScorer（bfs_strategy.py:16）——适合「把一家官网爬一遍专找租赁页」；反检测有 stealth/Patchright/代理轮换。
- **中文站注意**：剪枝分词/负模式以英文为主，要调 word_count_threshold 并自测；LLM 抽取按块分片费 token，建议 input_format=fit_markdown 缩输入。

## 三、抽取底座（2 个仓库）

### 7. instructor / pydantic-ai——「LLM 输出不可靠」的两种解法

![图6：instructor vs pydantic-ai](@./fig11-extract.png)

**instructor（⭐14.1k，补丁式纯抽取库）**
- **怎么处理**：patch() 把 client.chat.completions.create 换成 create(messages, response_model, max_retries) → pydantic 实例（v2/core/patch.py:190）；pydantic model_json_schema + docstring 生成 schema（schema.py:43-79）；**TOOLS 模式**注入 tools[] 强制 tool_choice，JSON_SCHEMA 模式走 response_format。**核心增益：ValidationError 后把异常全文回喂重试**——reask_tools 追加 tool 消息「Validation Error found: {异常}…fix the errors」（handlers.py:176-226）。进阶件：Partial[RentalQuote] **流式部分抽取**（全字段动态 Optional，partial.py:456）、Maybe 包装「没抽到」、国产厂（deepseek/zhipuai/minimax）复用同一 patch。
- **⚠ 缺项语义坑**：字段给 default（如「待确认」）会退出 required——但 **strict=True 会把 required 强制为全部字段**，缺项语义必须 strict=False。
- **对我们**：单次「转写→报价 JSON」用它更轻；缺项「待确认」= 字段 default + description 写明规则。

**pydantic-ai（⭐21.4k，typed agent 框架）**
- **怎么处理**：Agent(output_type=报价schema, instructions, tools) → **iter() 把循环编译成显式状态图**：UserPrompt → ModelRequest → CallTools（工具参数 validate_python 校验，失败转 ToolRetryError 回喂，tool_manager.py:666-690）→ 直到 End(FinalResult)（_agent_graph.py:2697/4447）；输出模式 auto（tool/native/prompted 按模型能力自动选），校验失败 retry_part 在**带对话上下文的循环内**回喂重试；国产模型 OpenAI 兼容 base_url 全支持 + dashscope/deepseek/moonshot 专用 Provider；自带 **realtime/** 子包，官方示例 realtime_handoff：**S2S 语音聊完 → session.all_messages() → 文本 agent run(output_type=工单)**——「电话对话→结构化工单」的官方模式。
- **对我们**：只要涉及多轮工具循环（end_call/transfer/查价），改造面只剩定义 pydantic 工具函数 + output_type。
- **选型一句话**：单次抽取 = instructor 轻；多轮工具循环 + 未来语音 = pydantic-ai；两者机制同源（校验→回喂→重试），理解这一招两个库就看懂了。

## 四、11 仓库速查总表

| # | 仓库 | 处理什么问题 | 怎么处理（一句话） | 我们抄什么 |
| --- | --- | --- | --- | --- |
| 1 | bolna ⭐834 | 外呼四件事（流程/字段/挂断/结果）同时成立 | graph「边即抽取点」+ end_call 工具化 + 独立 extraction 任务；护栏全配置化 | extraction 模板、end_call 定义、输出报文结构 |
| 2 | tetratensor ⭐19 | 电话到底通没通 | dispatch→create_sip_participant→callStatus 轮询四态 + 留言机检测 | 接通分类字段、healthcheck/prewarm |
| 3 | phoneflow ⭐94 | 非工程师搭话术 + 成本可查 | 画布编译成动态 LLM 工具；批呼 CSV 循环；六列成本账本 | 「配置→运行时图」、成本账本建表 |
| 4 | AgentLine ⭐64 | 让任意 LLM 会打电话 | REST 自动转 MCP 工具；per-call prompt 覆盖 | MCP 化封装、每家定制脚本参数 |
| 5 | kaymen99 ⭐59 | 名单→回填对得上号 | leadID 随通话携带、凭 ID 回填；Pydantic 提取回写表格 | 「ID 携带+凭 ID 回填」模式 |
| 6 | contact-center ⭐656 | 通话审计表怎么设计 | 话单三表（主单+设备分时刻+流程轨迹+ASR 全文）+ 随路 JSON | 三表模型、字冠路由思路；批量拨叫不抄（闭源） |
| 7 | gpt-researcher ⭐30.9k | 带来源的调研自动化 | 子查询规划→并发检索抓取→BM25 压缩→带引用报告；RETRIEVER 可换 bocha | 直接跑供应商调研；自定义 retriever 接口缝 |
| 8 | OpenOutreach ⭐3.8k | 线索判得对/查得省/可复核 | bandit 游走 + 三表留痕 + LLM 判定必写 reason + 状态机去重 | 标记词表、去重键、三表留痕、名单门限 |
| 9 | crawl4ai ⭐87.8k | 网页→LLM 可读文本 | Playwright 渲染 + 启发式剪枝 fit_markdown + CSS/LLM 双抽取 + 站内深爬 | 价格页抓取、BFS+关键词打分找租赁页 |
| 10 | instructor ⭐14.1k | LLM 输出格式不可靠 | schema 注入（tools/json_schema）+ ValidationError 全文回喂重试 + 流式 Partial | RentalQuote 抽取；strict=False 缺项语义 |
| 11 | pydantic-ai ⭐21.4k | agent 全程 typed | agent 循环=显式状态图；工具参数校验失败回喂；realtime 语音 + 「通话→工单」官方模式 | 多轮工具循环底座（备选） |

## 五、拼起来：三条线怎么组成我们的链路

**搜索线**（gpt-researcher 跑中文调研 + crawl4ai 抓官网 + OpenOutreach 的表设计与状态机）产出**带来源、带标记的名单** → **电话线**（我们的 LiveKit+网关手机内核 + bolna 的话术结构/end_call/护栏配置化 + phoneflow 的批呼循环与成本账本 + kaymen99 的 ID 回填模式）逐家拨打核价 → **抽取底座**（instructor 按 RentalQuote schema 从转写抽报价，缺项「待确认」）→ 回填飞书表格导出 CSV。

**贯穿三条线的同一个工程哲学**（和我们 B2 边界规范完全一致）：**模型管语义，代码管状态**——拨号状态是轮询出来的、挂断是工具申请代码执行的、回填是 schema 约束校验的；prompt 只负责「说什么」，不负责「发生了什么」。

> 配套：上一篇《租赁询价 Agent：GitHub 方案调研与现阶段问题》（父节点）· 本地详版报告 租赁询价Agent-GitHub最新方案调研.md · 克隆件 /tmp/dar-repos/
