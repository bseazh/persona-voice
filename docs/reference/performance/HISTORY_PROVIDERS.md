# 豆包、MiMo 与百度接入历史

合并整理：2026-11-05。以下按原文件保留实验记录、失败证据与版本边界。**各节“当前”“待测试”等描述仅指当时，不代表现状，也不是要求现在执行的指令。** 日常入口见 [测试索引](README.md)、[核心测试](../../current/CORE_TESTS.md)；费用以四家独立 Token 文档为准。

## 原文件索引

- [BAIDU_LITE_CONNECTIVITY.md](#baidu-lite-connectivity)
- [DOUBAO_LIVEKIT_TEST_2.md](#doubao-livekit-test-2)
- [DOUBAO_PACING_FIXED_120S.md](#doubao-pacing-fixed-120s)
- [DOUBAO_PHONE_TOKEN_120S_1.md](#doubao-phone-token-120s-1)
- [DOUBAO_REAL_SERVICE_1.md](#doubao-real-service-1)
- [MIMO_PIPELINE_RELEASE.md](#mimo-pipeline-release)
- [MIMO_TTS_FEASIBILITY.md](#mimo-tts-feasibility)
- [DOUBAO_DUPLEX.md](#doubao-duplex)

<a id="baidu-lite-connectivity"></a>

## 原记录：BAIDU_LITE_CONNECTIVITY.md

来源：`docs/performance/BAIDU_LITE_CONNECTIVITY.md`。

### 百度 Lite 首次联通测试

日期：2026-11-05。范围：真实凭据鉴权与实时接口握手；未拨打电话，未切换生产路线。

#### 后续排查：已联通，两轮真实 API 问答通过

保留下方最初失败记录，不覆盖历史结论。用户确认服务开通后继续排查：腾讯云使用 curl 的 HTTP/1.1 Upgrade 成功返回 101 和 `session.created`，模型为 `audio-mini-realtime-near`。本机改用官方 Python 示例使用的 websockets 库（本次 15.0.1），同一凭据和模型成功建立会话并完成两轮问答。

|轮次|输入|返回文字|输入文件发送结束 → 首音频收到|收到 speech_stopped → 首音频收到|输出音频|
|---|---|---|---:|---:|---:|
|1|请问一天有多少个小时？|一天有二十四个小时哦。|3.098s|1.395s|2.260s|
|2|那两天一共有多少个小时？|两天一共四十八个小时哦。|1.983s|0.273s|2.200s|

两轮输入转录正确，response.status=completed，输出为非零 PCM 音频，按官方示例的 24kHz、16bit、单声道保存 WAV。输入是 macOS Tingting 合成的测试语音，以 16kHz PCM 实时节奏发送；这是访问真实百度服务的探针，不是真人麦克风、LiveKit 或 SIM 电话测试。未验证主观音质、插话和挂断。

计时包含本机与供应商通信，输入文件结束不等于真人最后有声样本。两轮从输入文件发送结束到收到 speech_stopped 约 1.70/1.71s，不能将全部归因为 VAD；session.updated 中 silence_duration_ms=200 也不代表实测只等 200ms。不能拿这里数据与 Qwen 不同边界的电话测量直接计算提速比例。

故障定位到客户端握手兼容性：原 aiohttp 3.14.5 连接仍为 400，更换为 websockets 后成功；补测 aiohttp 压缩开关、显式版本头及保留 URL 编码仍失败。具体线上的请求差异尚未抓包证实，不编造某个头字段的根因。此前“需核实权限”只是排查方向，现在真实会话已证明该凭据可访问 Lite，不能再将这次 400 归因为服务未开通。

本次修改仅为独立探针，未切换生产路线。后续接入需要百度 Realtime 适配器、转录日志映射、取消/结束控制及真实电话验证，不能仅更改 Qwen 的接口地址。

#### 实测

|检查|结果|
|---|---|
|本机 OAuth 获取 access_token|成功，不输出或归档令牌|
|本机 audio-mini-realtime-near WebSocket 握手|HTTP 400，响应体 `Bad Request`|
|腾讯云 OAuth 获取 access_token|成功|
|腾讯云 audio-mini-realtime-near 握手|HTTP 400，响应体 `Bad Request`|
|腾讯云 audio-mini-realtime-far 握手|HTTP 400，响应体 `Bad Request`|
|真实语音回答、转录、首音频时延|未进入会话，尚未测试|

接口按官方 Pro/Lite 文档使用 `/ws/2.0/speech/v1/realtime`，model 与 access_token 通过查询参数传入。仅采用 access_token 鉴权，不混用 IAM API Key。OAuth 成功只能确认应用凭据能换取令牌，不能证明 Lite 实时接口权限或额度适用于当前应用。

两个环境均拒绝握手，暂未证实具体原因；不能直接归咎于本机网络、余额不足或语音适配代码。需在百度控制台确认此凭据所属应用是否开通端到端 Lite，以及其免费额度适用的模型。若官方在线体验/示例也失败，应向百度确认 model 名称、应用权限及当前接口可用性；如控制台提供专用调用示例，优先核对该示例。

探针：`scripts/archive/probe-baidu-realtime.py`，从 BAIDU_API_KEY / BAIDU_SECRET_KEY 环境变量读取凭据。计划使用本机合成的两句测试音频验证真实服务与上下文，当前停在握手阶段，未生成回答音频。探针语法与 git diff 空白检查通过，不代表服务联通。

参考：https://cloud.baidu.com/doc/SPEECH/s/nmcytnwei

鉴权：https://cloud.baidu.com/doc/SPEECH/s/Em8snejw1


<a id="doubao-livekit-test-2"></a>

## 原记录：DOUBAO_LIVEKIT_TEST_2.md

来源：`docs/performance/DOUBAO_LIVEKIT_TEST_2.md`。

### 豆包：复用 Qwen 全双工架构的 LiveKit 测试

日期：2026-11-05。路线 `doubao-realtime`，模型 `1.2.6.1`。

本次不创建新架构、不操作网页、不拨号。复用 `scripts/probe-qwen-room.py`、LiveKit 房间、Agent、RealtimeController 和转录/报告，只选择现有豆包适配器。普通回答由真实模型生成，测试问题音频由 Qwen TTS 合成。

执行命令（腾讯云项目根目录）：

```sh
.venv-agent/bin/python scripts/probe-qwen-room.py --route doubao-realtime --ending natural --followup
.venv-agent/bin/python scripts/probe-qwen-room.py --route doubao-realtime --ending operator --followup
```

#### 结果

|项目|第 1 轮|第 2 轮|
|---|---|---|
|会话 ID|a02de899-6560-4931-a3cc-8a2678ddd872|2a865220-c120-4da6-abfc-9a515b7f9b4e|
|连续问答|24 小时、2+2=4，通过|24 小时、2+2=4，通过|
|数据库创建至关闭|30.903s|28.841s|
|识别最终文字至 Agent 首音频：第 1 问|0.527s|0.576s|
|识别最终文字至 Agent 首音频：第 2 问|0.280s|0.255s|
|客户端有声音频帧|964|994|
|结束方式|自然告别|操作员 API 结束|
|结束动作至断开|7.919s（含告别输入音频）|4.151s|
|结束语次数|1|1|
|房间释放/报告|confirmed / ready|confirmed / ready|
|voice.error / farewell_failed|均 0|均 0|

计时来源：服务端 `voice.realtime_event` 的 input_audio_transcription.completed 与随后 `voice.realtime_first_audio` 的时间戳差；排除开场和告别。该指标不包含识别收尾等待、客户端网络和实际播放，不能称作用户说完至听到回复的完整时延。数据库会话时长也不是供应商计费时长。

房间释放时存在原生 RTC 的 audio_source callback / data channel closed 日志。业务验收通过不等于全部底层日志无错误。未进行真人抢话、手机听感或 SIM 挂断测试。

#### 开销边界

这条路线的日常问答由豆包端对端处理，不再分别调用 Qwen ASR、DeepSeek 对话和 Qwen TTS；归档报告仍可能调用配置的报告 LLM，不能算成完全没有其他模型费用。开场在主语音会话内合成，告别使用独立的豆包合成会话，应包含在后续账单核对中。

本次每轮探针额外生成 3 段 Qwen TTS 输入素材（问题、告别、追问；operator 模式也会生成未使用的告别素材），两轮合计 6 次素材合成。这不是正式用户通话所需费用。

两轮业务日志 usage 事件均为 0，未取得供应商计费 token、正式账单金额和账户实际单价，因此费用填 N/A，不填 0，不用客户端音频帧数或会话时长推导金额。下一步需要补供应商用量/账单核对，分别列豆包、报告 LLM、测试素材 TTS、服务器与电话费用。

#### 偏离纠正记录

最初误将“不要网页”理解为绕过 LiveKit，执行了两次直连短测试（同一个 Qwen 素材生成 1 次）：输入语音各 2.380s、发送音频含静音 6.220/5.840s、收到合成音频 13.783/10.998s，未返回 usage。用户纠正时这两次已结束，因此仍存在真实调用开销，不能抹去或混入 LiveKit 对比。临时 `scripts/test-doubao-direct.py` 已从本地和服务器删除，未提交 Git。后续沿用 LiveKit 链路。

跟踪：[Issue #8](https://github.com/bseazh/persona-voice/issues/8)。本轮未修改生产语音代码。


<a id="doubao-pacing-fixed-120s"></a>

## 原记录：DOUBAO_PACING_FIXED_120S.md

来源：`docs/performance/DOUBAO_PACING_FIXED_120S.md`。

### 豆包 LiveKit：修复输入积压后的两分钟电话

日期：2026-11-05。修复提交 `0ff7324`。会话 `d3a3bbd6-6bf3-4f1b-bd45-70a5c1a92018`。本轮仅拨打一通，沿用原有 LiveKit/SIP/SIM 链路。

#### 结果

目标 120 秒；phone.state connected 至 ended **123.267 秒**。脚本接通后计时，在达到 120 秒后的轮询触发 phone-hangup，释放需要时间，故不是恰好 120.000 秒。timedHangup=true，13 条消息；结束原因 participant_disconnected。voice.error/provider_failure 均为 0，没有 input_backpressure。

这次验证的是操作员定时挂断，不是自然告别挂断。结束后服务器另有新通话，不能将全局活动通话数视作本通未释放，也没有为本测试挂断其他会话。

#### 原因、修复与回归

旧 pump() 每次发送完成才将下一次发送设为当前时间 +20ms，累计了每包网络/调度开销。输入每 20ms 一帧，输出平均间隔却大于 20ms，队列持续增长。

现在下一发送时刻沿音频时间轴递增 20ms，不把发送耗时重复加进去。长停顿后追赶限制为 40ms，保留 100 帧有界队列保护；未扩大队列、未静默丢音频。

修改文件：

- `services/agent/doubao_realtime.py`：绝对时间轴发送，每 5 秒记录队列、发送帧数和发送耗时。
- `tests/test_doubao_realtime.py`：150 帧持续输入、每次发送模拟 8ms 开销的回归。

相同回归下旧逻辑 3 秒积压 **52 帧**，断言失败；修复后队列少于 10 帧并完成 150 帧发送，适配器 10 项测试通过。此为可控本地回归，不代替真实网络测量。

本次真实电话 24 个周期日志：队列采样 10～13 帧，区间 peak 最大 13 帧；首尾没有持续增长。20ms/帧对应约 200～260ms 排队音频，仍有固定缓冲优化空间。最长单次 send 观测 2.120ms，不等于对端收到音频的网络 RTT。真实电话支持修复有效，但不能证明任意网络下永不积压。

#### 时延

口径：服务端收到 input_audio_transcription.completed，到随后首次 realtime_first_audio；排除开场。按最近一个未配对的识别完成关联首音频，本次为顺序问答。**不是用户停口到手机听到声音**，不包含识别收尾、完整输入排队、后续 SIP/蜂窝播放。

|轮次|修复后时延 ms|
|---|---:|
|1|282.8|
|2|436.4|
|3|337.9|
|4|343.0|
|5|387.8|
|6|423.6|
|平均|368.6|
|最大|436.4|

上一通失败样本同口径 4 轮平均 495.8ms、最大 581.0ms；本次问题、回答长度、上下文和网络不相同，不能将差值归因为本补丁收益。不将 200～260ms 队列与此指标相加冒充端到端实测。SDK 的亚毫秒 playback_latency 也不是手机播放延迟。

#### 实际返回用量：保留供应商口径差异

本连接 7 条唯一 event_id 的 response.done usage，包括开场。

|event_id|input_tokens|output_tokens|cached_tokens|total_tokens|
|---|---:|---:|---:|---:|
|event_16|未返回（输入明细均0）|135|0|135|
|event_40|2533|70|2048|4651|
|event_102|112|291|0|403|
|event_171|122|334|0|456|
|event_234|146|308|0|454|
|event_310|122|376|0|498|
|event_425|178|471|0|649|
|观测字段合计|3213|1985|2048|7246|

输入明细：文字 2483、音频 730。输出明细：文字 575、音频 1410。**输入+输出=5198，供应商 total_tokens 合计=7246，差额2048恰为 cached_tokens**。不擅自修改供应商值，也不推断缓存是否被重复计费；需要依据官方字段定义/账户账单核对。两种口径同时呈现，不能直接把7246乘统一单价。

本次不调用素材 TTS。归档报告 LLM、SIM、服务器费用不在豆包 usage 内；正式账单金额未核对。未返回用量的响应不当作免费。不与上一通1563 Token直接比较费用收益：时长、发言与上下文均不同。

原始电话 JSON 保存在本地忽略目录，未公开私人转录。跟踪 [Issue #8](https://github.com/bseazh/persona-voice/issues/8)。


<a id="doubao-phone-token-120s-1"></a>

## 原记录：DOUBAO_PHONE_TOKEN_120S_1.md

来源：`docs/performance/DOUBAO_PHONE_TOKEN_120S_1.md`。

### 豆包 LiveKit 电话：120 秒目标，提前中断与真实 Token

日期：2026-11-05。会话 `b65d19f0-d28e-4703-9007-528f91b55bb5`，路线 `doubao-realtime`，模型 `1.2.6.1`。只拨打一次，没有自动重拨。

#### 实测结果

目标接通后 120 秒，实际 **56.576 秒**，未完成两分钟验收。已保存 9 条对话消息。结束原因 `voice_provider_error`，具体本地异常 `input_backpressure`：输入音频队列达到上限。并非供应商返回余额不足或 Token 耗尽。

结束后供应商 session.closed 已确认、LiveKit 房间释放已确认；额外核对 Asterisk 为 0 active channels / 0 active calls。日志的 handset_release_confirmed=false，不能称作独立验证了手机 UI 已挂断。

#### 供应商返回的实际 Token

新增安全日志捕获 `response.done.response.usage`。按同一连接中的唯一 event_id 记录 5 条；数据是各 response 的用量，不是按文本字符或通话时长推算。

|event_id|输入音频|输出文字|输出音频|total_tokens|
|---|---:|---:|---:|---:|
|event_19|0|28|139|167|
|event_44|36|35|69|140|
|event_111|72|82|199|353|
|event_167|64|80|215|359|
|event_254|132|127|285|544|
|合计|304|352|907|**1563**|

输入文字及图像 Token 均为 0。合计输出 1259 Token，输入 304 Token。第一条包括开场合成。未收到用量的未完成/取消响应不据此当作免费，未取得完整账户账单，所以这是**已观察到的供应商用量合计**，不保证覆盖异常结束前所有收费。

没有使用测试 TTS 素材，输入来自真实电话。归档报告 LLM、SIM 通话和服务器开销不在这 1563 Token 内。未取得账户单价与账单，不给出实际人民币扣费，也不将本次线性放大为“2 分钟 Token”。

#### 本轮修改与验证

- `services/agent/doubao_realtime.py`：捕获主连接与告别连接的 usage，仅存数字；事件字段形状去重记录，不保存原始音频/密钥。
- `tests/test_doubao_realtime.py`：新增嵌套 usage 安全过滤与字段形状去重测试，9 项通过。
- 生产运行时先同步适配器并确认 worker 注册，之后才拨号。未修改音频发送节奏。

下一步应排查 `pump()` 中发送耗时/调度延迟及每包等待造成的输入队列累积，不宜仅扩大队列掩盖延迟。尚未用时间序列证明具体积压来源；本轮不声称已修复。完成修复后另约一次两分钟测试。

原始通话数据保存在本地忽略目录，不提交私人对话；本报告仅含技术字段及用量。[Issue #8](https://github.com/bseazh/persona-voice/issues/8)。


<a id="doubao-real-service-1"></a>

## 原记录：DOUBAO_REAL_SERVICE_1.md

来源：`docs/performance/DOUBAO_REAL_SERVICE_1.md`。

### 豆包 Seeduplex：专用 Key 与首轮真实公网验收

日期：2026-11-05。独立路线：`doubao-realtime`；模型 `1.2.6.1`；音色 `zh_male_xiaotian_jupiter_bigtts`。跟踪 [Issue #8](https://github.com/bseazh/persona-voice/issues/8)。

#### 结果

通过真实火山服务与腾讯云公网 LiveKit 房间完成音频输入、语音识别、模型生成、音频输出、文字持久化、结束语播放及房间释放。两次有效测试分别覆盖自然告别与操作员结束，后者包含连续两个问题。不是 SIM 电话验收，也不是真人麦克风听感验收。

用户通过官方 CLI 登录授权后，使用 `ve speechsaasprod CreateAPIKey` 在默认项目创建专用语音凭据，保存到现有 HTTPS 工作台的独立豆包配置。Key 只在进程内传递并在服务器加密保存，不回显、不写仓库、不使用云账号 AK/SK 作为语音 Key。

#### 接口与使用入口

公网入口：https://phone.hehaizhao.site/consult 。语音配置内豆包 Key 已保存，用户不必再次填写。

|用途|已有接口|边界|
|---|---|---|
|查看配置状态|GET `/api/consult/doubao`|登录后仅返回配置状态、音色、测试结果，不返回 Key|
|测试连接/合成|POST `/api/consult/test-doubao`，JSON `{}`|需要工作台登录 Cookie、同源请求及 `X-Consultation: 1`；返回测试 WAV 的 Base64；6 次/10 分钟限流|
|完整语音测试|新建语音咨询，`voiceRoute=doubao-realtime`，再通过 `voice-token` 接入 LiveKit|真实问答走实时音频，不把合成试听当 ASR 通过|
|结束|POST `/api/consult/voice-end`，传本次 id|播放一次结束语后释放房间；电话释放仍需单独实机验收|

继续使用 HTTPS 443 和现有鉴权，不新增匿名模型代理或公开管理端口。供应商费用按实际调用计。

#### 测试记录

|测试|结果|证据与计时|
|---|---|---|
|独立连接与合成|通过|HTTP 200；返回 133252 字节 WAV；整次 API 耗时 3.414s。包含连接、整段合成、收集、关闭及 HTTP，不是首响应时延|
|首次房间尝试 `d304d9ab-c279-4812-b0ef-dfce1a56e658`|失败，保留|供应商会话已连接；适配器在实际音频事件处理时失败，房间被故障结束流程释放|
|重启后尝试 `0e551d41-33f0-453f-8ece-396bc3794bf3`|无有效问答，保留|08:33:27.837 UTC 创建，worker 08:33:29.646 UTC 才注册；无 voice.started 或供应商连接事件，0 条消息，探针超时后清理。不把它算成模型失败或有效性能样本|
|自然结束 `91e21f23-e3dd-466d-bff7-5971c4b7266f`|通过|一天有多少小时 → 正确回答 24；客户端 844 个有声音频帧；5 条文字；结束语 1 次；room_release.confirmed=true；报告 ready|
|操作员结束 `9b3b80cc-bd0f-4f1e-87df-781ceb75cf75`|通过|一天有多少小时 → 24；连续追问 2+2 → 4；客户端 1523 个有声音频帧；6 条文字；结束语 1 次；room_release.confirmed=true|

测试输入是通过现有 Qwen TTS 生成的标准问题音频，随后作为用户音轨送入 LiveKit；豆包识别和普通回答均由真实 Seeduplex 生成，没有预设问题答案。开场和告别是系统规定的短句，通过豆包语音合成。

自然结束计时为“开始发送告别音频 → 客户端断开” **7.620s**，包含用户整句话的播放时间；操作员结束计时为“调用结束接口 → 客户端断开” **3.344s**。两者起点不同，不能相减得出策略收益，也都不是普通问答首响应时延。本轮不计算提速百分比。

两通有效房间的 `voice.error` / `voice.farewell_failed` 均为 0；删除房间时 RTC 原生层仍有 data channel closed 日志，不将业务事件无错误扩大为全系统无日志错误。

#### 根因与修复

官方示例中音频 delta 带 response_id，但真实服务返回的 `response.output_audio.delta` 只包含 type、delta、event_id；response_id 在之前的 `response.output_audio.started` 与最后的 done 事件中提供。旧适配器要求每个 delta 都带 ID，于是触发 `missing_response_id`。

现在依据收到的音频 started 边界关联无 ID 分块；没有有效边界时丢弃，取消时清空关联，被取消/完成的 ID 不会再次开启；新响应不被迟到的取消确认关闭。WebSocket 有序消息是此关联的前提，不能给无边界音频随意猜一个活动回复。

另将安全错误码加入 `voice.provider_failure`，便于区分协议字段问题、输入背压或供应商错误，不记录密钥或完整上游错误负载。新增真实事件形状回归；本地 WebSocket 集成用例也改成“started 带 ID、delta 不带 ID”，避免仅验证理想化文档示例。

修改文件：

- `services/agent/doubao_realtime.py`：音频边界绑定、取消隔离、安全错误码。
- `tests/test_doubao_realtime.py`：实际事件形状和迟到音频用例，共 8 项适配器测试。
- `scripts/probe-doubao-wire.py`：stdin 凭据、仅输出事件形状与音频长度的真实服务诊断。
- `scripts/probe-qwen-room.py`：保留其他路线，增加豆包选择、连续第二个问题、房间释放核验。
- `docs/DOUBAO_DUPLEX.md`：更新已配置与真实验收状态。

#### 下一步与限制

公网可以直接选择豆包路线开始体验。仍需真人连续对话、插话残留、长句/噪声、长时间保活，以及统一计时口径的性能对照；本轮没有证明长期稳定性，也没有验证 SIM 手机自动挂断。第一次普通问题后模型仍可能解释较长，不因端到端模型就假定回复自然或简短。

每次后续测试继续追加 Issue #8，保留失败与改动版本，不覆盖历史。


<a id="mimo-pipeline-release"></a>

## 原记录：MIMO_PIPELINE_RELEASE.md

来源：`docs/performance/MIMO_PIPELINE_RELEASE.md`。

### MiMo TTS 独立流水线路线上线与真实验证

日期：2026-11-05。实现提交 `36b9c7d657654dc195a1f7ae27ebbf5b61832002`。GitHub Actions `41994027631` 部署成功。

#### 如何使用

打开 https://phone.hehaizhao.site/consult，登录后新建网页语音咨询，在语音路线选择 **新路线 · 千问 ASR + DeepSeek + MiMo TTS**。拨号页面也增加相同选项，仍受线路、白名单、空闲状态和时长限制约束。本次没有拨打电话。

路线 ID 为 `pipeline-mimo`。普通回复与结束语均由 MiMo 合成；原来的千问流式 ASR、DeepSeek、VAD/提前生成策略、模板、文字转录、报告和电话网关沿用。原 pipeline、Qwen Realtime、豆包路线都保留，默认路线未改。

MiMo Key 独立配置为本地和服务器 `.env` 的 `MIMO_API_KEY`，权限 0600、Git 忽略，不覆盖千问 ASR Key，不返回浏览器、不写入报告。当前没有新增网页编辑 MiMo Key 的表单；后续更换此 Key 需要更新服务端环境并重启服务。就绪检查明确显示“凭据配置”，不伪装成每次都已验证额度和可用性。

#### 适配方式

使用标准 `mimo-v2.5-tts`、`mimo_default`，一次提交一句文字，SSE 分块解码为 24kHz PCM16 单声道。LiveKit 标准 StreamAdapter 负责 LLM 文字分句；并非 Qwen 式双向文字输入，不等待整段回答合成完才播放。

适配器复用 HTTP 客户端，取消/关闭流时释放响应；拒绝空音频、截断输出、错误结束原因和非对齐 PCM。日志保留 MiMo 供应商、模型、音色和 `sentence-input-sse-output` 模式，不误报为 Qwen。服务端错误只暴露状态/类别，不泄漏凭据或响应正文。

#### 两次正式适配器合成

测试文本相同：“你好，这是一次语音合成测试。我们正在检查声音是否流畅。”。首帧时间为请求开始到 LiveKit 适配器首个音频帧，包含该测试位置出网开销；不是电话端到端时间。

|位置|第 1 次首帧|第 2 次首帧|音频时长（1 / 2）|中途关闭后重新合成|
|---|---:|---:|---:|---|
|开发电脑|0.598s|0.626s|5.44 / 5.44s|通过|
|腾讯云生产服务器|0.690s|0.827s|5.28 / 5.60s|通过|

均返回非静音音频。测试关闭了客户端请求并成功再次使用适配器，不代表确认供应商立即停止计算/计费，也不代替真人插话残留音频测试。

#### 两次公网真实 LiveKit 房间

从公网工作台 API 创建会话、领取房间令牌、发布通用问题的合成音频、订阅实际 Agent 音轨；走生产 ASR + DeepSeek + MiMo TTS，而不是预设回复或 mock。输入测试音频由 Qwen TTS 生成，仅作为通用测试夹具；实际回答 TTS 经 benchmark_config 确认为 MiMo。

|项目|第 1 次：自然结束|第 2 次：后台结束|
|---|---|---|
|会话 ID|f168990c-644e-421e-82c7-fd81b6287ae4|681ef0d9-5213-4ef9-9589-d3d3b05488a5|
|识别问题|一天有多少个小时|一天有多少个小时|
|模型回答|一天有24个小时|一天有二十四个小时，并附简短延伸|
|正常问答 SDK e2e_latency|2.609s|2.261s|
|该轮 MiMo tts_node_ttfb|0.806s|0.579s|
|客户端非静音音频帧|1255|1419|
|结束语完成事件|1 次|1 次|
|客户端断开|是|是|
|会话状态 / 报告|closed / ready|closed / ready|
|voice.error / farewell_failed|0 / 0|0 / 0|

每次只有一个正常问题，不是五轮电话性能验收，不给出提速百分比。e2e 为 SDK 停说到 Agent 输出，未测手机听筒。使用已有提前生成策略，不能将所有分段简单相加。

自然结束计时为发送整段告别音频开始到客户端断开 13.261s，包含用户告别语本身、识别、模型、结束语生成/播放和释放；后台结束请求到断开 8.588s，包含当时回复播放、轮询、结束语与释放。两者起点不同，不直接比较。

第二次主动释放房间时出现 RTC 原生 data channel closed 与测试音源 callback 日志，不能将业务事件错误数为零说成全系统无错误。测试输入夹具还出现 DashScope 未配置 workspace、回落共享网关的警告；这不是 MiMo 返回错误，也不是生产 ASR 的 workspace 证据。

沿用旧流水线结束控制，本次以客户端实际断开确认房间退出，没有实时路线的独立 phone_release/room_release 确认记录。尚未验证 SIM 手机主动挂断。不会拿房间关闭替代手机释放证据。

#### 检查与剩余验收

- 5 项 MiMo 单元测试通过：请求格式与 PCM、空流、截断、HTTP 错误脱敏、提前关闭释放。
- 原流水线结束控制 4 项、实时路由与结束控制 11 项通过；Python 编译、前端 lint/类型/构建通过。
- CI 的既有测试、依赖审计、部署和公网 HTTPS 检查通过。MiMo 5 项测试为本地运行，不声称现有 CI 已运行新增依赖测试。
- 公网拨号就绪接口确认 route=pipeline-mimo，正确显示千问 ASR、MiMo TTS、DeepSeek，线路和 Agent 当前可用；未提交拨号。
- 已确认转录保存及两份报告 ready。真人音色偏好、连续多轮、噪声识别、插话打断残留、真实 SIM 挂断仍待实际验收。

#### 修改文件

- `services/agent/mimo_tts.py`：独立合成适配器。
- `services/agent/agent.py`：按路线选择 TTS，注册资源关闭。
- `services/agent/consultation_voice.py`：记录实际 TTS 供应商和模式。
- `web/lib/consultation.ts`、`web/lib/phone.ts`：路线校验与独立就绪检查。
- `web/app/api/consult/[...path]/route.ts`：缺凭据提示。
- `web/app/consult/workspace.tsx`、`phone-dial.tsx`：网页路线入口与展示。
- `scripts/archive/benchmark-phone.cjs`：允许新路线，保留重复拨号保护。
- `scripts/archive/probe-mimo-tts.py`、`probe-qwen-room.py`：真实合成、取消恢复与公网房间探针。
- `tests/test_mimo_tts.py`：适配器回归。
- `docs/performance/MIMO_TTS_FEASIBILITY.md`：首次官方文档与 Key 测试历史；此文补充随后实现及上线结果。

本轮仅更换 TTS 服务，2.609 / 2.261s 的短样本说明 ASR 收尾与 LLM 等待仍存在。下一次性能比较应使用同一服务器、同一问题集、相同 ASR/LLM 参数，分别选 Qwen TTS 与 MiMo TTS，而不是拿原生实时模型的不同起点数据计算收益。


<a id="mimo-tts-feasibility"></a>

## 原记录：MIMO_TTS_FEASIBILITY.md

来源：`docs/performance/MIMO_TTS_FEASIBILITY.md`。

### MiMo TTS 替换可行性与首次真实接口测试

日期：2026-11-05。本阶段先核对文档与凭据可用性，未切换生产路线、未拨打电话。

#### 结论

可以新增“千问流式 ASR → DeepSeek → MiMo TTS”路线，只替换合成服务。不能只将 MiMo Key 填进现有 Qwen TTS：请求协议、输入方式和取消处理不同，需要独立 LiveKit TTS 适配器。保留 pipeline 与 qwen-realtime，新增路线建议名 pipeline-mimo。

#### 官方依据

- https://mimo.mi.com/static/docs/api/audio/tts-post.md
- https://mimo.mi.com/static/docs/quick-start/usage-guide/audio/speech-synthesis-v2.5.md

查阅时标准模型为 mimo-v2.5-tts；接口为 https://api.xiaomimimo.com/v1/chat/completions，支持 Bearer 或 api-key 鉴权。将需要朗读的 DeepSeek 文本放入 assistant 消息，不让 TTS 重新回答问题。stream=true、audio.format=pcm16、audio.voice=mimo_default。音频在 choices[].delta.audio.data 中以 Base64 分块返回；文档示例明确为 24kHz PCM16LE 单声道，与当前 LiveKit 输出格式匹配。

标准 TTS 文档已声明低延迟流式输出可用。本次实际也收到多块音频，首块早于请求完成。voicedesign/voiceclone 文档则提示低延迟流式尚不可用，兼容模式可能在完整推理结束后一次返回；本阶段不选这两种模型。

#### 与现有 Qwen 适配器的区别

|项目|现有 Qwen TTS|MiMo 标准 TTS|
|---|---|---|
|传输|DashScope 会话、send_text/flush/stop|HTTP POST + SSE|
|输入|同一合成会话持续追加 LLM 文字|文档展示一次提交待合成文字；未见追加文字的双向会话协议|
|输出|分块 PCM|SSE Base64 音频块，解码为 PCM|
|LiveKit 接入|现有 QwenDuplex|新增适配器；短句分段提交，音频按序播放|
|取消|关闭 DashScope 会话|取消请求与分段队列、关闭 HTTP 流并丢弃旧回复音频；尚需实现和测试|
|日志|已记录 Qwen 模型/音色/耗时|应记录 MiMo provider/model/voice、首包、取消与播放结果，避免误标 Qwen|

建议使用 LiveKit 的标准句子流适配能力衔接 LLM 文本，单段音频流式输出；不得等完整回答全部合成才播放。分句本身可能增加等待和句间衔接成本，不能宣称与 Qwen 双向输入等价。

#### 两次真实测试

位置：开发电脑出网，非腾讯云、非 LiveKit 房间、非手机。两次相同中文测试文本：“你好，这是一次语音合成测试。我们正在检查声音是否流畅。”；标准模型、默认音色、PCM16、SSE。计时从发起 HTTP 请求到首个成功解码的音频块，包含本机网络与建连；未做人工听感或语音转录准确性验收。

|测试|HTTP|首音频|整个请求|音频块数|按 PCM 字节计算时长|非静音峰值|
|---|---:|---:|---:|---:|---:|---:|
|1|200|1.032s|2.321s|17|5.60s|18971|
|2|200|0.897s|1.919s|16|5.12s|19743|

密钥可调用该标准 TTS 模型，两次均有非静音音频。未将凭据写入本报告或 Git；本次测试在进程内使用，未修改本地或云端 .env。没有保存生成音频文件。

这两个数不是 ASR+LLM+TTS 总响应时间，也不能与此前 Qwen 不同文本、不同机器的首包数字计算提速。换 TTS 不消除已定位的 ASR FINAL 等待。

#### 下一步实现范围

1. 新建 MiMo TTS 适配器，复用 HTTP 客户端，严格校验 SSE/PCM，正确报告错误；实现取消与旧音频隔离。
2. 增加 pipeline-mimo 路线及服务端独立 MIMO_API_KEY；保留原 ASR、DeepSeek、VAD、业务模板、归档和电话网关。将结束语也交给所选 TTS。
3. 网页路线选择、就绪检查和测试接口按供应商分别判断；MiMo Key 不覆盖千问 ASR Key，密钥不返回浏览器。
4. 用腾讯云上的相同短句分别测 Qwen/MiMo 各两次，再验收 LiveKit 播放、插话取消、结束语与释放；最后单独约定真实电话测试。保持每轮单变量，不能以本次接口成功声称新电话路线已上线。


<a id="doubao-duplex"></a>

## 原记录：DOUBAO_DUPLEX.md

来源：`docs/DOUBAO_DUPLEX.md`。

### 豆包 Seeduplex 独立实时语音路线

2026-11-05。状态：代码已部署腾讯云，项目专用 Key 已加密配置；真实供应商连接/合成、公网房间语音问答与两种结束方式通过。尚未进行豆包路线 SIM 电话、真人麦克风或时延 A/B 验收。独立讨论：[Issue #8](https://github.com/bseazh/persona-voice/issues/8)。后续真实验证与修复记录见 [首轮验收](HISTORY_PROVIDERS.md#doubao-real-service-1)。

#### 配置入口

打开 https://phone.hehaizhao.site/consult ，登录后进入「语音配置」→「豆包原生全双工 · Seeduplex」。

1. 从 [火山语音控制台 API Key 管理](https://console.volcengine.com/speech/new/setting/apikeys?projectName=default) 获取 Key，确认开通 Seeduplex 端到端实时语音权限与额度。这不是千问 Key，也不是通用云账号 AccessKey。
2. 填写「豆包 API Key」、选择音色，点击「保存豆包 Key」。凭据通过 HTTPS 保存到腾讯云 PostgreSQL 的独立 `doubao` 配置，AES-256-GCM 加密；不回显、不写 GitHub、不覆盖千问配置。不需要把明文 Key 再贴到聊天里。
3. 点击「测试连接与音频」。服务端真实建立会话、合成测试文字、返回 WAV 试听并正常关闭；会消耗服务额度，不拨号。此测试只证明连接、会话参数和返回音频，不是 ASR 或全双工电话验收。
4. 新建网页语音，选择「豆包 Seeduplex 全双工（待验收）」。实际问答由实时模型生成；固定文字只用于开场、结束语和配置测试，不是预设业务答案。结束后复用现有转录与报告。
5. 完成网页验收后再在电话工作台选择同一路线。号码白名单、SIM、线路状态、重复拨号保护保持有效；无 Key 或连接音频测试未通过时禁用拨号。当前不自动拨打任何号码。

配置页即服务器的配置入口，不需要 USB、SSH 或本地脚本同步 Key。本地开发如需要真实服务测试，应单独提供受保护凭据；此版本不新增一份自动明文 `.env` 副本。

#### 官方文档阅读结论

- [端到端实时语音 Seeduplex](https://docs.volcengine.com/docs/doubao-voice/end-to-end-real-time-voice-full-duplex-version?lang=zh)，页面更新 2026-11-03；[接入必读](https://docs.volcengine.com/docs/doubao-voice/access-must-read?lang=zh)，更新 2026-10-26。已阅读官方 Python 示例的配置、收发事件与关闭处理。
- 新版为 JSON WebSocket 事件，入口 `wss://openspeech.bytedance.com/api/v3/duplex/realtime/dialogue`，`X-Api-Key` 鉴权；模型固定 `1.2.6.1`。不能拿旧版二进制协议、AppID/Token 接入方式直接替换。
- 音频输入：单声道 16kHz/int16，20ms/640 字节，按真实节奏发送。输入过快/过慢或低质量都可能导致异常。
- 音频输出：24kHz，显式请求 `pcm_s16le`。官方 `pcm` 输出是 32 位，不能按现有 16 位链路解释。
- 无麦克风帧时发 `input_audio_mute.commit`，恢复发 `input_audio_unmute.commit`；先发 `session.close` 并等待 `session.closed`，再关闭 WebSocket。
- 下行协议不是 OpenAI/Qwen 的同名兼容接口。例如没有照搬 `response.create`，开场使用官方 `speech_text_buffer.commit`，普通回答由实时音频触发。

#### 实现与控制

通过 LiveKit 公共 `RealtimeModel / RealtimeSession` 扩展点接入独立适配器，不改 LiveKit 源码。输入在播放期间持续上传，利用模型转录开始事件触发 LiveKit 的标准插话控制；目前没有启用 LiveKit 的“双方持续同时说话且永不打断”能力标记，不把全双工传输混同为任意重叠发言策略。

按 response_id 隔离旧音频，取消或已完成的回复不重新打开。用户明确告别时同步停止普通回复，使用同一豆包服务合成一次短告别，等实际播放完成再释放本次电话和房间；故障仍尝试释放，并分别记录是否确认。沿用保守的完整结束指令识别，否定、引用不激进挂断。

日志增加 provider_connected（含供应商 logid）、realtime_event（含 response_id/item_id）、realtime_first_audio、provider_failure、provider_closed。不记录音频、Key 或完整原始供应商错误。该路线转录完成事件与 Qwen 停说事件口径不同，未经统一音频观测不能宣称谁更快。

首版普通语音问答与转录接入，未开启联网搜索、音乐、复刻音色、视频、函数工具或任意历史上下文编辑。供应商异常当前明确失败并由既有会话结束机制收束，不在活跃电话中无界重连或重放用户音频；5xx 自动重连及上下文恢复是后续独立验收项。未声称长期无人值守能力完成。

#### 验证边界

本地协议测试覆盖 PCM16 格式、20ms 节奏、静音通知、有界输入队列、旧回复隔离、结束转录同步阻断输出；本地假 WebSocket 服务与真实 LiveKit AgentSession 验证开场音频、文字入历史和正常关闭。这些是适配器测试，不是供应商成功响应，也不作为性能报告。

实现提交 `490517f`，GitHub Actions `41989776315` 的测试、审计、构建、部署和公网检查均成功。新适配器 7 项测试在本地与腾讯云各通过一次；本地另通过原结束控制 11 项、电话保护 11 项、Qwen 兼容 1 项，网页 lint/build 通过。协议测试的消费端不支持暂停，SDK 提示忽略 false-interruption resume，这不是实机打断验收。

初次部署时公网已确认：豆包设置 configured=false、对应 dial_enabled=false；不带登录凭据读取配置返回 401。后续用户授权后，通过 CLI 创建项目专用 Key 并保存，真实音频测试已通过；没有使用旧千问凭据访问火山服务，也没有拨号。第一次真实房间发现无 ID 音频分块兼容问题并修复，完整过程见首轮验收报告，不覆盖早期失败记录。

真正验收顺序：保存 Key → 腾讯云连接/音频测试 → 网页连续问答、停顿、插话、文字完整保存 → 自然告别与页面结束 → 两通授权真实电话与逐轮计时。没有有效 Key 前不填写真实时延数字。

#### 文件

- `services/agent/doubao_realtime.py`：独立协议与 LiveKit 适配器。
- `services/agent/agent.py`、`realtime_voice.py`：路线选择和共享结束控制。
- `web/lib/consultation.ts`、`phone.ts`：独立加密配置与路线就绪判断。
- `web/app/api/consult/[...path]/route.ts`、`web/app/api/consult-agent/route.ts`：受登录/来源校验保护的配置与测试、受内部鉴权保护的 Agent 凭据分发。
- `web/app/consult/doubao-settings.tsx`、`workspace.tsx`、`phone-dial.tsx`：配置与三路线入口。
- `scripts/archive/test-doubao-realtime.py`：密钥仅经 stdin 的真实服务音频探针。
- `scripts/archive/benchmark-phone.cjs`：显式支持新路线，不自动重拨。
- `tests/test_doubao_realtime.py`：协议与 LiveKit 调度回归。

