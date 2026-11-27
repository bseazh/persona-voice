# 千问实时路线实验历史

合并整理：2026-11-05。以下按原文件保留实验记录、失败证据与版本边界。**各节“当前”“待测试”等描述仅指当时，不代表现状，也不是要求现在执行的指令。** 日常入口见 [测试索引](README.md)、[核心测试](../../current/CORE_TESTS.md)；费用以四家独立 Token 文档为准。

## 原文件索引

- [QWEN_DUPLEX_GOODBYE_FIX.md](#qwen-duplex-goodbye-fix)
- [QWEN_DUPLEX_ITERATION_1.md](#qwen-duplex-iteration-1)
- [QWEN_DUPLEX_PHONE_V1_1.md](#qwen-duplex-phone-v1-1)
- [QWEN_DUPLEX_RELEASE.md](#qwen-duplex-release)
- [QWEN_DUPLEX_ROOM_1.md](#qwen-duplex-room-1)
- [QWEN_DUPLEX_TEST_1.md](#qwen-duplex-test-1)
- [QWEN_DUPLEX_TEST_2.md](#qwen-duplex-test-2)
- [QWEN_DUPLEX_TRACK.md](#qwen-duplex-track)
- [QWEN_REALTIME_FEASIBILITY.md](#qwen-realtime-feasibility)
- [QWEN_DUPLEX.md](#qwen-duplex)

<a id="qwen-duplex-goodbye-fix"></a>

## 原记录：QWEN_DUPLEX_GOODBYE_FIX.md

来源：`docs/performance/QWEN_DUPLEX_GOODBYE_FIX.md`。

### Qwen 全双工：口语告别未挂断修复

日期：2026-11-05。Issue #6。修复提交：`e2536b5b83b4e231221f992743fa8195217dcef5`。

#### 故障与修正

真实电话第 1 通的自动挂断验收仍记为失败，见 `QWEN_DUPLEX_PHONE_V1_1.md`。最终识别文字“嗯好的好的那就这样拜。”未命中原有完整句结束规则。模型随后回答“好的，再见。”只是普通回复，没有进入结束状态机。

现在补充“那就这样 + 拜/拜拜/再见”的完整口语形式，保留重复应答词处理。结束顺序仍为：拦截新输入与普通回复、终止旧回复、播放一次短结束语、等待播放完成、释放本次电话、释放房间。不能仅凭模型说出“再见”强制挂断。

否定、引用、假设表达及“这样拜师可以吗”不匹配；含糊的“那就这样吧”仍不直接视为结束命令。此修复不调整 VAD 或模型时延参数。

#### 两次修复验证

11 项相关单元测试通过，涵盖口语结束规则、负例、重复结束幂等与播放后释放。

下面两次使用真实 Qwen Realtime 服务和真实控制器，但将本次最终识别文字直接回放到控制器。音频输出使用按时间消费的测试接收器，释放动作使用记录器。**不是 ASR 重识别，也不是实际 SIM 电话挂断测试。**

|验证轮次|问题音频输入结束 → 测试接收器首音频|结束转录送入 → 释放记录|结束语次数|错误|
|---|---:|---:|---:|---:|
|1|0.977 秒|2.950 秒|1|0|
|2|0.821 秒|3.161 秒|1|0|

两轮普通回答与插话回答均正确，输入与输出存在重叠，实际告别转录均触发一次结束与释放记录。这些数字仅用于该测试环境，不与真实电话报告中的不同计时起点比较提速比例。

#### 部署与待验收

GitHub Actions run `41983179184` 对应上述修复提交，状态 `completed / success`。生产 Agent、Web、LiveKit、LiveKit SIP、Asterisk 和私有拨号控制台均为 active。

尚待下一通真实电话验证：结束语只播放一次，随后手机确实挂断，且日志出现本通的 ending、farewell_played、phone_release 及房间释放确认。不能把本次回放通过改写为真实手机挂断通过；本轮没有自动补打电话。

#### 修改文件

- `services/agent/realtime_control.py`：补充完整口语结束指令。
- `tests/test_realtime_control.py`：实际转录与误触发保护用例。
- `tests/test_realtime_ending.py`：实际口语转录触发、重复结束和释放顺序回归。
- `scripts/probe-qwen-agent-session.py`：新增 `--ending-text`，明确标记最终转录回放。
- `scripts/archive/benchmark-phone.cjs`：允许显式选择 `qwen-realtime` 路线，保留重复拨号保护。
- `docs/performance/QWEN_DUPLEX_PHONE_V1_1.md`：保留真实电话时延与自动挂断失败结果。

本报告仅公开必要的通用告别语与计时，不上传原始个人对话或凭据。


<a id="qwen-duplex-iteration-1"></a>

## 原记录：QWEN_DUPLEX_ITERATION_1.md

来源：`docs/performance/QWEN_DUPLEX_ITERATION_1.md`。

### Qwen 全双工：首次实现的验证与修正

关联 Issue #6，2026-11-05。以下均为腾讯云上的真实模型 + LiveKit AgentSession，使用合成通用语音、按时长消费的测试 sink；没有拨号、没有实际播放到听筒。

1. 首次结束控制已进入唯一结束语及房间释放记录器，但整体失败：助手历史回放错误地使用 `text`，供应商要求 `output_text`。已取消错误转换。
2. 修正后的问答/插话/结束测试通过：SDK 错误 0，记录 4 个被打断 speech handle，结束语 1 次，房间释放请求 1 次。尚未独立记录输入/播放重叠，因此这次不单独作为全双工验收。
3. 增加严格观测后的下一次测试失败：输入与播放重叠为 true，结束前 3 个 speech handle 被中断；普通问题样本发送完到首块测试 sink 音频 1.448 秒。但供应商将“今天就聊到这里吧，再见，请挂断电话。”合为一个最终转录，旧的完整单句匹配未覆盖，25 秒结束超时。未假装自动挂断通过。

最新修正：明确结束指令允许 1～3 个连续告别/挂断短句，仍采用整段匹配，不对子串“再见”直接触发。新增否定、引用、假设与复合结束句回归。后续重新跑两轮完整测试；本次失败保留。

涉及 `services/agent/qwen_realtime.py`、`realtime_control.py`、`realtime_voice.py`、`scripts/probe-qwen-agent-session.py` 以及 `tests/test_realtime_control.py` / `test_realtime_ending.py`。


<a id="qwen-duplex-phone-v1-1"></a>

## 原记录：QWEN_DUPLEX_PHONE_V1_1.md

来源：`docs/performance/QWEN_DUPLEX_PHONE_V1_1.md`。

### Qwen 全双工：真实电话第 1 通及告别未挂断故障

日期：2026-11-05。Issue #6。会话 `0e41ed43-01ec-42ec-9d32-7190aa50e83c`。

生产实现 `1243803`；拨号时仓库 HEAD `9b2f182`（后者只增加报告与探针）。路线由 `voice.benchmark_config` 确认为 `qwen-realtime` / `qwen-audio-3.1-realtime-flash`，server VAD 静音 500ms。本次只拨打 1 通；没有自动补打。

#### 结果

实际接通，保存 24 条双方文字；7 个完整非中断回答计时（包括最后的口头告别），另 2 个已播放但被打断的回答；开场不计入响应统计。完整回答平均 0.904 秒，中位数 0.917 秒，最小 0.491、最大 1.214 秒。

**这不是用户真正停说到手机听到的时延。** 起点是服务器收到 Qwen 的 `speech_stopped`，终点是 SDK 的 `started_speaking_at`（Agent 输出）。前面的静音判定、输入网络，以及后面的 SIP/蜂窝/听筒延迟没有计入；不能把 500ms 参数直接当作精确实测补上，也不能与旧流水线不同起点的数字直接计算提速百分比。

配对方式：按同一服务器时钟寻找播放开始前最近的 response.created 及其最近的 speech_stopped；要求两者间隔不超过 1 秒，且 speech_stopped 至播放开始之间没有新的 speech_started。模型指标通过 request_id 关联 response_id。本通 9 个已播放回答均满足这些时间约束；没有声称这是跨系统端到端的严格 trace ID。

|已播放回答序号|说完事件 → Agent 输出|事件 → response.created|SDK 模型首输出 ttft|首输出 → Agent 输出|播放时长|中断|
|---|---:|---:|---:|---:|---:|---|
|1|0.491|0.004|0.485|0.002|3.205|否|
|2|0.613|0.003|0.607|0.003|4.796|是|
|3|1.209|0.003|1.204|0.002|10.405|否|
|4|0.917|0.003|0.911|0.003|14.324|否|
|5|1.049|0.004|1.043|0.002|13.765|否|
|6|0.871|0.005|0.864|0.002|3.651|是|
|7|0.814|0.058|0.753|0.003|11.765|否|
|8|1.214|0.073|1.137|0.003|4.325|否|
|9（口头告别）|0.631|0.004|0.624|0.003|1.525|否|

单位秒，展示值四舍五入。完整回答的上述可测时间段中，事件到 response.created 平均约 0.021 秒，占 2.4%；SDK 模型首输出约 0.880 秒，占 97.3%；其后到 Agent 输出约 0.003 秒，占 0.3%。这是此观测区间内部的比例，不是整个电话时延比例；模型首输出也包含供应商通信等因素，不等于纯推理计算时间。Realtime 不暴露可独立相加的 ASR/LLM/TTS 耗时。

#### 自动挂断：失败，用户已确认

最后用户表达的是带重复应答词与口语单字“拜”的告别，模型回复“好的，再见。”；原结束规则未识别该完整转录，模型说再见并没有进入结束状态机。

- `voice.ending`、`voice.farewell_played`、`voice.phone_release` 均没有记录。
- 06:44:59.057 UTC 记录 `participant_disconnected`；06:45:00.808 UTC 记录 `channel_closed`。两者不能证明 AI 主动挂断。
- 接通至服务端通道关闭约 163.672 秒。直接触发下游断开的主体未独立确认。
- 用户明确反馈最后一句“好的再见”后没有自动关闭，本项验收失败。
- 没有 `voice.error`，但“没有 API 错误”不等于业务闭环成功。

修正方向：补充“那就这样 + 拜/拜拜/再见”的完整口语结束形式；保留对否定、引用、假设表达的保护，不以助手说“再见”直接强制挂断，也不把含糊的“那就这样吧”无条件当结束命令。新增实际转录回归和重复结束幂等测试；随后使用同一最终转录回放到真实模型控制器，单独记录修正验收。

#### 流畅度的下一步

1. 优先修复本次结束闭环；不改时延参数，避免把修复与性能实验混在一起。
2. 4 个完整回答的播放时长达到 10～14 秒。下一轮可检验更短的首句和更少连续解释，改善轮流说话的节奏；当前只是有数据支持的优化候选，未声称实施。
3. 本通有 6 个 provider response 被取消，其中 2 个回答实际开始播放后被打断。多次停顿后继续说触发切段，不能盲目把 500ms 静音再调低。
4. 手机听筒端时间尚缺。要判断网络/网关贡献，应使用双方授权的统一时间标记或端侧观测，不能把服务端小数当作手机实测。

原始含转录 JSON 仅保存于项目私有输出目录，不上传 GitHub。本公开报告只记录计时和故障所需的最少信息。本轮调用脚本新增显式 voiceRoute 参数；修改涉及 `scripts/archive/benchmark-phone.cjs`，告别修复涉及 `services/agent/realtime_control.py`、`tests/test_realtime_control.py`、`tests/test_realtime_ending.py`、`scripts/probe-qwen-agent-session.py`。后续修复版本与验证结果追加到同一 Issue。


<a id="qwen-duplex-release"></a>

## 原记录：QWEN_DUPLEX_RELEASE.md

来源：`docs/performance/QWEN_DUPLEX_RELEASE.md`。

### 全双工新路线上线与公网房间验收 2

日期：2026-11-05。独立讨论：[Issue #6](https://github.com/bseazh/persona-voice/issues/6)。生产实现提交 `1243803704087bae7161738d4a68beb6adc32b57`；GitHub Actions `41980575229` 成功完成测试、依赖审计、构建、同步、服务重启及公网检查。

#### 已交付

公网 `https://phone.hehaizhao.site/consult` 的新建语音与拨号页面均增加“语音路线”。默认仍为原 ASR + DeepSeek + TTS；选择“Qwen 原生全双工（试用）”才使用新路线。每通会话固定路线；重复拨号 ID 与不同路线/号码不匹配时拒绝。

新路线使用现有千问语音配置中的密钥。普通回答不调用独立 ASR/DeepSeek/TTS。结束语也由 Qwen Realtime 生成，独立限时请求用于隔离取消竞态，保存的是实际返回的文字，不用假定文案替代真实转录。

明确结束语、后台结束请求、时长限制走幂等状态机；停止当前输出，一次告别播完后，按当前会话 ID 请求电话通道释放并删除房间。无法确认手机端释放时不会标记已确认。

#### 真实房间测试 2：后台结束

会话 `b760bc0a-d3c7-46da-9b0c-8c55aeaa493b`。从公网工作台真实创建会话、领取令牌、进入自建 LiveKit 房间，通过真实 Qwen 回答样本问题，再调用页面结束按钮对应的 `voice-end` 接口。

|项目|结果|
|---|---|
|实际会话路线|qwen-realtime|
|保存的回答|一天有24个小时。|
|保存的结束语|好的，再见。|
|farewell_played|1 次|
|客户端有声音频帧|1037|
|结束请求 → 客户端断开|3.845 秒，包含最多 2 秒控制轮询、结束语生成/播放与释放|
|客户端收到断开|是|
|room_release.confirmed|true|
|后台归档状态|closed|
|voice.error / voice.farewell_failed|0|
|是否拨打手机|否|

前一真实房间自然结束测试见 `QWEN_DUPLEX_ROOM_1.md`。两种结束都在主动删除房间时出现 RTC 原生层 data channel closed 日志，不能将 `voice.error=0` 扩大为全系统无日志错误。此处确认的是客户端断开和数据库状态，不是 SIM。

#### 路线与回归检查

- 未传路线字段的新建网页语音会话仍返回 `pipeline`。
- 不认识的路线返回 HTTP 400。
- 原路线拨号检查包含 console/gateway/idle/agent/asr/tts/llm。
- 新路线检查包含 console/gateway/idle/agent/realtime，不拿旧 ASR/TTS 通过结果冒充实时模型验收。
- 原号码白名单、单通电话限制、SIM 槽位限制与幂等请求逻辑保留；本次没有实际拨号。
- 本地 26 项相关单元/回归测试通过；前端 lint、类型/构建检查通过；CI 部署通过；两个生产服务为 active。
- 新路线两轮严格 AgentSession 测试首块测试 sink 音频指标为 1.170 / 1.084 秒，均确认输入/播放重叠、插话后正确回答和单次结束语。它们不是手机听筒时延。

#### 实际涉及文件

运行时：

- `services/agent/agent.py`：按会话持久化路线创建对应 AgentSession，原流水线保留。
- `services/agent/qwen_realtime.py`：Qwen beta 协议转换、采样率转换、空闲显式请求限制、原生结束语、精确识别幂等取消响应。
- `services/agent/realtime_control.py`：按 response/item ID 隔离取消及迟到事件；完整结束指令识别。
- `services/agent/realtime_voice.py`：独立全双工助手和结束状态控制、当前通话释放与确认日志。
- `services/agent/consultation_voice.py`：复用日志挂钩、可覆盖的路线计时配置，区分主动结束与参与者意外断开。
- `web/lib/consultation.ts`：新增兼容旧数据的 voice_route 列、路线校验和就绪判断。
- `web/lib/phone.ts`：按路线提供拨号前检查。
- `web/app/api/consult/[...path]/route.ts`：创建/拨号持久化路线与幂等校验。
- `web/app/api/consult-agent/route.ts`：向 Agent 返回路线，提供受服务端密钥保护的当前 call ID 释放接口。
- `web/app/consult/workspace.tsx`、`phone-dial.tsx`：可选路线入口与当前路线展示。

验证与运维：

- `tests/test_realtime_control.py`、`test_realtime_ending.py`、`test_qwen_realtime_bridge.py`。
- `scripts/probe-qwen-agent-session.py`、`probe-qwen-room.py`：真实供应商探针，后一脚本修正中文数字匹配；不拨号。
- `scripts/publish-realtime-issue.py`：独立 Issue 与按标记去重的测试评论。
- `.github/workflows/deploy.yml`：增加纯 Python 取消/结束路由回归。
- `docs/QWEN_DUPLEX.md` 和 `docs/performance/QWEN_DUPLEX_*.md`：用法、失败历史与逐轮结果。

#### 下一阶段与限制

现在可以在公网选择新路线试用。真实手机两通验收尚未执行，下一阶段再核实手机听感、长句、噪声、插话后的转录，以及 SIP/Asterisk/手机 SIM 的最终释放。用户意图不够明确时不会激进挂断，可使用页面结束按钮或明确说“请挂断电话”。不宣称当前为长期无人值守版本。


<a id="qwen-duplex-room-1"></a>

## 原记录：QWEN_DUPLEX_ROOM_1.md

来源：`docs/performance/QWEN_DUPLEX_ROOM_1.md`。

### 公网真实房间验收 1：语音结束

2026-11-05，Issue #6，实现版本 `1243803`，自动部署工作流 `41980575229` 全部成功。

会话：`92aadf33-eca0-4e07-9aaf-fee34841c805`。通过公网登录、创建 `voice_route=qwen-realtime` 会话、申请令牌，连接实际自建 LiveKit 房间。音频为通用合成样本，**未拨打电话**。

- 开场、用户问题及“24 小时”回答均保存到数据库。
- 说“今天就聊到这里吧”后，只保存/播放一次“好的，再见。”。
- `farewell_played` 1 次，`room_release.confirmed=true`，客户端实际收到断开，后台会话为 `closed`。
- 从开始送入结束语样本到客户端断开：5.803 秒，包含用户结束语本身、检测、告别生成与播放；不是普通问答时延。
- 收到 1026 个有声客户端音频帧，`voice.error` / `voice.farewell_failed` 事件均为 0。
- 删除房间时 RTC 原生层记录了 data channel closed / audio callback teardown 日志；这是本次主动关闭边界上的观测，未据此宣称所有 SDK 日志都无错误。电话/SIM 挂断仍未测。

前置探针尝试 `b09a88dc-cd6b-4644-99f3-5bdd919feb49` 被脚本误判为 answer_not_persisted：数据库实际保存了正确的“一天有二十四个小时”，脚本只匹配阿拉伯数字 `24`。已修正为同时接受中文数字并重跑，该次没有进行自然结束验收，已关闭其测试会话，不算通过样本。


<a id="qwen-duplex-test-1"></a>

## 原记录：QWEN_DUPLEX_TEST_1.md

来源：`docs/performance/QWEN_DUPLEX_TEST_1.md`。

### 全双工新路线：完整集成测试 1

2026-11-05，Issue #6。腾讯云运行真实 Qwen + LiveKit AgentSession；合成通用问题、定时测试音频 sink，无电话、无真实房间删除。

|项目|结果|
|---|---|
|普通问题|正确回答“一天有24个小时”|
|普通问题样本发送完 → 首块 sink 音频|1.170 秒|
|输入与正在播放的音频重叠|true|
|结束前被中断 speech handle|3（包括供应商拆句触发的中断，不等于 3 次人工插话）|
|插话后的新问题|正确回答“2加2等于4”|
|结束控制启动 → 请求房间释放|2.895 秒，含结束语生成与播放|
|结束语|“好的，再见。”，1 次|
|SDK / provider 错误|0|
|房间释放记录器|收到请求|
|整体|通过|

本次严格检查问答内容、播放重叠、插话、一次结束语及关闭顺序。不能将定时 sink 当手机听筒，不能将释放记录器当真实 SIP 挂断。旧测试中“回答了开场介绍而没有回答问题”不再算问答通过，探针已增加内容断言。

本轮同时修正供应商自动取消与客户端取消的竞态：仅对明确的 `response.cancel` / `Conversation has no active response.` 按幂等处理，权限错误等仍失败。第二轮重复测试及公网真实房间验证随后追加。


<a id="qwen-duplex-test-2"></a>

## 原记录：QWEN_DUPLEX_TEST_2.md

来源：`docs/performance/QWEN_DUPLEX_TEST_2.md`。

### 全双工新路线：完整集成测试 2

2026-11-05，Issue #6。对应实现 `1243803`。腾讯云、真实 Qwen + LiveKit AgentSession、合成通用语音与定时测试 sink；无电话、无真实房间删除。

|项目|第 1 次|第 2 次|
|---|---:|---:|
|普通问题样本发送完 → 首块 sink 音频|1.170 秒|1.084 秒|
|输入与播放重叠|true|true|
|结束前被中断 speech handle|3|3|
|普通问题回答正确|是|是|
|插话后的新问题回答正确|是|是|
|结束控制启动 → 请求房间释放|2.895 秒|3.041 秒|
|结束语次数|1|1|
|SDK / provider 错误|0|0|
|整体|通过|通过|

两个样本首音频指标均值 1.127 秒；样本量过小，不计算 P95。中断计数包含供应商拆句导致的取消，不能当成 3 次人工插话。结束耗时包含一句原生 Realtime 结束语的生成、完整播放，不是普通回答首音频时延。

问答转录：用户问“一天有多少个小时”→“一天有24个小时”；数数时插入“二加二等于几”→“二加二等于四”；结束请求→“好的，再见。”，随后释放记录器收到请求。

下一步验证公网创建/路线选择、真实 LiveKit 房间、转录持久化与自然/后台两种结束路径。手机听筒时延、SIP/SIM 自动释放仍未验收。


<a id="qwen-duplex-track"></a>

## 原记录：QWEN_DUPLEX_TRACK.md

来源：`docs/performance/QWEN_DUPLEX_TRACK.md`。

### 独立路线：Qwen 原生全双工实时语音

#### 范围

保留 ASR → DeepSeek → TTS 作为默认路线；新增可按会话选择的 `qwen-realtime` 路线。网页与电话使用同一个选择字段，历史会话不改路线。全双工指输入与输出同时传输、支持用户插话；不表示模型不需要判断轮次。

#### 必须解决

- 响应与条目 ID 关联，取消后迟到事件不得污染新回答。
- 明确结束意图、后台结束按钮与时长限制进入幂等结束控制，不能依赖模型自愿调用工具。
- 结束语只播放一次；结束语播完才请求释放房间。实际电话释放仍需独立验收。
- 实时双方文字、转录归档、事件日志继续保留；日志注明使用的路线与计时口径。
- 新路线失败不能悄悄切回旧模型并声称成功；原路线可在新建会话时重新选择。

#### 验证计划

单元回归覆盖迟到事件、交错响应、明确/否定/引用结束意图与重复结束。真实供应商集成至少两轮，覆盖问答、插话和结束；报告区分接口测试、测试音频 sink、房间输出与实际电话听感。此任务不自动发起真实电话。

前序证据：[Qwen 可行性报告](HISTORY_QWEN.md#qwen-realtime-feasibility)。原先接口两次为 0.769 / 0.872 秒，但自然结束及兼容层未通过；不能把这些数字当成本路线已上线的手机成绩。

#### 状态

已作为可选路线部署（`1243803`），旧路线仍默认。两轮严格 AgentSession 集成测试通过；公网真实房间的语音结束和后台结束分别通过。手机 SIM、弱网和长期待机仍待验收，Issue 保持开放。实现与失败/成功测试记录均以评论追加，不覆盖历史。


<a id="qwen-realtime-feasibility"></a>

## 原记录：QWEN_REALTIME_FEASIBILITY.md

来源：`docs/performance/QWEN_REALTIME_FEASIBILITY.md`。

### Qwen 原生实时语音：接口测试与替换门槛

日期：2026-11-05。关联 Issue #4。延续上轮会话 `946cd6cf-f2cb-4c2e-a50e-cdd53671c4c2` 的优化调查；本报告没有新增真实电话会话。

#### 结论

现有服务端密钥可以调用用户提供的北京地域 `qwen-audio-3.1-realtime-flash` 服务。真实接口的语音输入、中文输入转录、语音回答、回答转录均已成功。

**尚未达到正式替换条件。** LiveKit 兼容实验出现自然结束不调用工具、取消后事件处理异常。实验模块未接入 `agent.py`，生产服务未重启，既有 ASR → DeepSeek → TTS 链路保持运行。没有拨打电话，也没有宣称手机端时延或挂断已通过。

这不是单独替换 ASR：主对话将由 Qwen 原生实时模型生成音频和文字，DeepSeek 与独立 TTS 不再处于普通回复的串联路径。报告生成可以继续使用原有 LLM；当前结束语控制器仍需要独立 TTS 播放指定文本，不能假定原生模型支持 `say()`。

#### 两次接口级计时

环境：腾讯云现有服务器，服务端 `.env` 中既有密钥；输入为现有 TTS 合成的通用中文测试样本，不含用户真实通话。PCM 单声道输入 16 kHz、输出 24 kHz；按每 20 ms 发送 640 字节，server VAD 阈值 0.5、静音 500 ms。

|项目|第 1 次|第 2 次|
|---|---:|---:|
|样本 PCM 时长|3.100 秒|3.100 秒|
|样本发送完成 → 首块回复音频|0.769 秒|0.872 秒|
|回复音频时长|2.640 秒|2.720 秒|
|输入转录|你好，请告诉我一天有多少个小时？|你好，请告诉我一天有多少个小时？|
|回答转录|一天有24个小时。|一天有24个小时。|
|显式文字结束请求 + required 工具调用|成功|成功|

两次该项均值约 0.821 秒。计时终点是服务器收到音频，不是 LiveKit 房间输出，更不是手机听筒；起点是样本发送完，不是独立标注的人声结束点，样本可能含尾部静音。只有一个通用样本、两次请求，不能据此计算识别准确率、P95 或稳定性，也不能与旧电话测试的 3.601 / 2.820 秒均值直接计算优化百分比。

原生模型未暴露可独立归因的 ASR、LLM、TTS 三段时延，不能伪造各段占比。后续记录：输入语音边界、供应商 speech_stopped、response.created、首音频、房间首播放和客户端实际听到；缺失项标为未测。

#### 兼容性验证与失败记录

|测试|结果|解释|
|WebSocket 鉴权、session.update|通过|现有密钥对该端点可用，不代表对其他模型、地域都授权|
|LiveKit RealtimeSession 开场和音频问答|通过|中文输入转录、输出文字与音频均收到|
|后台 generate_reply 结束指令 + required|失败|仍回答前一个问题，没有结束工具；不能依赖单轮 instructions 完成业务控制|
|追加明确用户文字结束请求 + required|通过|收到 finish_consultation 函数事件；此项未执行真实挂断|
|自然音频“今天就聊到这里吧，再见，请挂断电话”|失败|被切成多个片段，出现道别但没有结束工具；期间响应取消|
|自然结束时 SDK 事件处理|失败|LiveKit OpenAI 实时引擎 output_item_done 处理出现 KeyError，需核对取消后的响应/条目归属|
|接现有 ConsultationAssistant / VoiceController|连续两轮失败|均正确回答日常问题并口头道别；均在 25 秒内没有请求房间删除，ending_timeout；第二轮同时捕获 sdk_log:livekit.agents:KeyError|

接口允许 `tool_choice=auto/none/required`，但拒绝按名称指定工具的对象形式。Qwen 没有回传 OpenAI 引擎用于关联显式生成请求的 response metadata。实验桥只实现有限关联，尚未证明显式请求与自动 VAD 响应并发时可靠，因此不能仅凭单轮工具调用成功上线。

对话控制器探针使用按音频时长消费的测试 sink，不向扬声器播放；房间删除由本地记录器捕获，没有删除真实房间。这样能检查现有控制器是否走到关闭阶段，不能证明 WebRTC、SIP、SIM 挂断成功。

#### 本次新增文件

- `services/agent/qwen_realtime.py`：明确标记为实验的协议桥；采样率转换、事件名转换、有限响应关联、脱敏结构事件。
- `scripts/probe-qwen-realtime.py`：直接供应商接口，两阶段问答/强制工具探针；不拨号。
- `scripts/probe-livekit-qwen-realtime.py`：真实 LiveKit 实时会话测试；`--natural-ending` 检验自然音频结束；不拨号。
- `scripts/probe-qwen-agent-session.py`：真实模型与现有业务控制器，测试音频 sink 和房间删除记录器；不拨号。
- `docs/performance/QWEN_REALTIME_FEASIBILITY.md`：本报告。

未更改 `.env` 中现有密钥；未将凭据写入报告、提交或 Issue。未更改 `agent.py`、生产结束控制器和拨号配置。探针文件复制到服务器用于验证，不代表已切换生产模型。Python 语法检查和 diff 空白检查通过；业务集成失败仍如实保留。

#### 下一步：先解决门槛，再替换

1. 实现并验收按 response_id / item_id 关联的取消与迟到事件处理，不能简单吞掉 KeyError；显式生成与自动 VAD 并发时不能错配。
2. 独立处理明确结束意图及业务方结束请求。状态机负责唯一结束语、关闭请求和下游确认，不能只靠模型自愿调用工具；模糊结束表达需确认。
3. 覆盖两轮连续问答、说话中停顿后继续、插话、自然结束、后台结束、异常断线和转录保存。各项至少重复两次，失败退出码不算通过。
4. 验收后增加可回退的生产模式开关，保留旧链路；以两通真实电话测试验证听筒时延、单次结束语和实际挂断。每通仍单独提交 Issue 结果，不自动追加第三通。

当前决策：**保留原生 realtime 实验方向，但不把已知有挂断/取消问题的兼容桥设为线上默认。**


<a id="qwen-duplex"></a>

## 原记录：QWEN_DUPLEX.md

来源：`docs/QWEN_DUPLEX.md`。

### Qwen 原生全双工路线

追踪：[Issue #6](https://github.com/bseazh/persona-voice/issues/6)。这是新增路线，旧的 ASR → DeepSeek → TTS 默认路线仍保留。

#### 使用入口

登录 `https://phone.hehaizhao.site/consult`，新建网页语音咨询或进入拨号页面，在“语音路线”选择“新路线 · Qwen 原生全双工（试用）”。使用语音配置页面已经保存的千问 Key，无需把密钥放进浏览器脚本。每次会话创建后路线固定，重试相同拨号请求时不允许偷偷更换路线。

新路线的普通对话是 LiveKit 音频输入 → Qwen Realtime → LiveKit 音频输出；不使用独立 ASR、DeepSeek 或独立 TTS 生成普通回复。归档报告仍使用现有报告服务。音频输入与输出可同时传输，用户插话会取消当前回答。

原路线以原有 ASR/TTS 最近测试结果检查就绪；新路线只检查已保存的千问凭据，真实模型权限在连接时验证。页面不会把旧 ASR/TTS 测试结果当成原生 Realtime 已验收。供应商失败会记错误，不静默切换模型。

#### 结束控制

可以明确说“请挂断电话”“今天就聊到这里吧”“再见”，或点击页面结束按钮。完整转录匹配明确结束短句，支持合并的多个结束短句；否定、引用、假设性的“再见”不会触发。模糊表达不保证自动结束，可使用按钮。

识别到明确结束后：停止输入和当前回答 → 使用 Qwen 原生实时接口生成一个短结束语 → 按实际返回文字记录转录并播放音频 → 请求释放当前会话对应的电话通道 → 删除当前 LiveKit 房间 → 记录释放确认和归档。

结束语使用独立、限时的 Realtime 请求，先收齐这句短音频及实际转录再播放，以隔离主连接取消竞态；它不是独立 TTS 服务。正常问答仍是流式的。失败时记录 `farewell_failed` 并继续关闭，不假装已经播完。

取消处理按 response_id / item_id 隔离。过期响应不能关闭新回答的音频流；没有开始的取消条目不再访问不存在的通道。供应商明确返回“没有活动响应”的取消竞态按幂等成功处理，其他供应商错误仍上报。

#### 日志与限制

- `voice.benchmark_config` 标识 `route=qwen-realtime`；不虚构独立 ASR/LLM/TTS 的分段耗时。
- 双方文字及打断标记沿用原日志、转录和报告存储。
- `voice.ending`、`farewell_played` / `farewell_failed`、`phone_release`、`room_release`、`closed` 记录结束过程。
- `phone_release.requested` 只表示发出当前 call ID 的挂断请求；`channel_closed` 只表示服务端通道状态。没有手机端证据时，`handset_confirmed` 始终为 false。
- 当前模型可能在短暂停顿时拆分句子；500ms server VAD 不是语义完整性保证。长对话、噪声、弱网和真实 SIM 仍需分别验收。

#### 开发验证

`tests/test_realtime_control.py` 不需要模型服务，覆盖取消与结束短句；`test_realtime_ending.py`、`test_qwen_realtime_bridge.py` 使用项目 Agent 依赖。

`scripts/probe-qwen-agent-session.py` 调用真实供应商，使用测试音频 sink，覆盖问答、边播放边输入、插话与自然结束，不拨号。

`scripts/probe-qwen-room.py --ending natural` 或 `--ending operator` 从公网工作台创建标记为自动验收的会话，通过真实 LiveKit 房间收发音频并验证转录、一次结束语及断开；同样不拨号。它从服务器 `.env` 读取管理密码，不输出凭据。

回退：下一次新建会话选择“原路线”。已有会话不热切换，防止两条路线同时响应。

