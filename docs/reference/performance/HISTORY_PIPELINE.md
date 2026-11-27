# 链路搭建与流水线实验历史

合并整理：2026-11-05。以下按原文件保留实验记录、失败证据与版本边界。**各节“当前”“待测试”等描述仅指当时，不代表现状，也不是要求现在执行的指令。** 日常入口见 [测试索引](README.md)、[核心测试](../../current/CORE_TESTS.md)；费用以四家独立 Token 文档为准。

## 原文件索引

- [01-baseline.md](#01-baseline)
- [02-asr.md](#02-asr)
- [03-tts.md](#03-tts)
- [04-preemptive.md](#04-preemptive)
- [05-concise.md](#05-concise)
- [ASR_LOCAL_FAST_V1.md](#asr-local-fast-v1)
- [FAREWELL_DUPLICATION.md](#farewell-duplication)
- [FREE_CHAT_ASR_PLAN.md](#free-chat-asr-plan)
- [PREFLIGHT_REVIEW_AND_NEXT.md](#preflight-review-and-next)
- [VAD_GATED_PREFLIGHT_V2.md](#vad-gated-preflight-v2)
- [VOICE_LATENCY_COMMUNITY_REVIEW.md](#voice-latency-community-review)
- [asr-local-fast-v1-1.md](#asr-local-fast-v1-1)
- [asr-local-fast-v1-2.md](#asr-local-fast-v1-2)
- [baseline-confirm-1.md](#baseline-confirm-1)
- [baseline-newline-1.md](#baseline-newline-1)
- [baseline-newline-2.md](#baseline-newline-2)
- [baseline-newline-routing-fix.md](#baseline-newline-routing-fix)
- [preflight-v1-1.md](#preflight-v1-1)
- [preflight-v1-2.md](#preflight-v1-2)
- [vad-gated-v2-1.md](#vad-gated-v2-1)
- [vad-gated-v2-2.md](#vad-gated-v2-2)
- [DEBUGGING_RETROSPECTIVE.md](#debugging-retrospective)
- [TROUBLESHOOTING.md](#troubleshooting)

<a id="01-baseline"></a>

## 原记录：01-baseline.md

来源：`docs/performance/01-baseline.md`。

### 01 基线：当前链路实际耗时是多少？

#### 当前结论

GitHub Issue：[本阶段测试与优化历史 #1](https://github.com/bseazh/persona-voice/issues/1)。

旧线路两次未接通保留历史。新线路本轮进行了三次尝试：一次网关 403 拒绝、一次完成 7 个非中断回复计时、一次短通话只有 1 个非中断回复。因此已获得真实分段数据，但仍缺第二通至少 5 轮的完整基线，不进入优化阶段。

#### 优化前

代码来源 ee37753，测量版本 1，语音策略未改变。第 1 次失败后补齐安卓允许名单，这是拨号前置修复，不计为 ASR/TTS 优化。

#### 计划变更与原因

只增加统一计时，不改变语音策略。换卡后重测两通。

#### 优化后与两次测试

|测试|会话ID|有效轮数|分段耗时/占比|结论|
|---|---|---|---|---|
|第1次尝试|9a143ab9-1d5c-44f8-95a3-4450f965fa92|0|N/A|网关允许名单遗漏，403；已修复|
|第1通有效语音|c98783d7-7f0c-4cf5-a88f-5550a597f50a|7 个完整计时回复|均值 2.879 秒，中位 2.895，最大 3.540|结束语播放后归档；[逐轮报告](HISTORY_PIPELINE.md#baseline-newline-2)|
|第2通已接通（短样本）|65203bf6-78c9-43f3-9c33-943ec51fe21e|1 个完整计时回复|3.550 秒，另有中断回复 2.603 秒|未达5轮；两条助手消息标记中断；[逐轮报告](HISTORY_PIPELINE.md#baseline-confirm-1)|

记录收尾、模型首字、切句、首音频、服务端输出总等待；同时记录人工听感。

#### 本轮解答与决策

第一通 7 个完整回复的阶段均值如下；占比为阶段累计时间 / 总累计等待时间，不是各轮百分比的简单平均。

|阶段|均值（秒）|占比|
|---|---|---|
|轮次收尾（含与转录重叠的等待）|1.409|48.9%|
|模型首字|0.718|24.9%|
|首字后切句|0.222|7.7%|
|TTS 首音频|0.510|17.7%|
|其他调度残差|0.021|0.7%|
|服务端总等待|2.879|100%|

初步支持先优化收尾，但只有一通足量样本，不宣称收益或稳定性。两通已接通电话均 farewell_played、未记录 voice.error。第二通记录到中断，手机实际打断速度及听感尚待人工确认。下一步补足第二份基线；本轮不改语音策略，不继续自动拨号。

每次结果已分别发布：[#1 第1次失败](https://github.com/bseazh/persona-voice/issues/1#issuecomment-6648336552)、[第1通足量样本](https://github.com/bseazh/persona-voice/issues/1#issuecomment-6648388330)、[第2通短样本](https://github.com/bseazh/persona-voice/issues/1#issuecomment-6648415172)。[网关前置故障复盘](HISTORY_PIPELINE.md#baseline-newline-routing-fix)。

每次测试使用 [Markdown 评论模板](../../current/CORE_TESTS.md#result-template) 在本阶段 GitHub Issue 追加结果，保留完整历史。阶段 Issue 入口见 [总索引](README.md)。脱敏证据：[measurements.json](measurements.json)。


<a id="02-asr"></a>

## 原记录：02-asr.md

来源：`docs/performance/02-asr.md`。

### 02 识别收尾：说完后为何还在等待？

#### 当前结论

GitHub Issue：[本阶段测试与优化历史 #2](https://github.com/bseazh/persona-voice/issues/2)。

已完成 local-fast-v1 本地收尾实验并拨打两通自由对话电话。未显示提速，用户反馈仍不流畅；恢复 baseline 默认停顿配置，实验作为可选profile保留。下一步重点定位ASR供应商最终结果等待，不继续盲目减小本地阈值。

#### 优化前

用户要求先优化再测，没有两通足量的同题自由对话优化前对照。历史睡眠模板足量样本7轮，均值2.879秒，仅作为参考，不用于因果结论。

#### 计划变更与原因

依据最终识别与轮次确认时间调整 ASR 收尾和停顿参数，每次只改一项。

用户已要求改为自由对话测试；先记录新模板对照，再优化。详见 [自由对话与ASR排查方案](HISTORY_PIPELINE.md#free-chat-asr-plan)。收尾包含最终转录与轮次判定的重叠等待，不是单独一个固定延时开关。当前千问TTS单列供应商、模型、音色与首音频时间，后续换供应商另建对照组。

#### 优化后与两次测试

|测试|会话ID|有效轮数|分段耗时/占比|结论|
|---|---|---|---|---|
|第1通|5fe2e9bf-08a1-4257-b5ee-3a02bd8f13c8|7完整＋2中断|均值3.032秒，中位3.036，最大3.368|[逐轮报告与占比](HISTORY_PIPELINE.md#asr-local-fast-v1-1)|
|第2通|c699ff5a-dfac-455f-97a1-cc4cd27637bb|4完整|均值3.347秒，中位3.110，最大4.271|[逐轮报告与占比](HISTORY_PIPELINE.md#asr-local-fast-v1-2)；少于5轮|

前：01 基线两通；后：本阶段两通。防止句中停顿被当成结束，记录漏识别与抢话。

#### 本轮解答与决策

代码0374ada将VAD静音0.50→0.35秒、最小轮次等待0.45→0.30秒，其余保持不变；会话记录确认配置生效。两通完成后未显示收益，不能验收为优化成功。第1通分段均值：收尾1.468秒、模型首字0.710秒、切句0.277秒、当前千问TTS首音频0.570秒，总3.032秒。第2通最慢轮次ASR最终结果等待2.445秒；另一轮TTS首音频1.073秒。

原因定位：多个轮次收尾几乎等于最终转录等待；本地阈值不是这些轮次的限制因素。供应商TTS偶有波动，但不能仅凭这些事件区分网络与供应商内部计算耗时。手机实际听音另有传输/播放时间，尚未端到端测量。

用户明确反馈仍不流畅。决策：默认恢复baseline，不以降低数值代替实际收益；继续保留free-chat-v1与当前千问TTS，未开启提前生成。下一步核实当前ASR模型实际支持的句末策略；如不可调，再比较支持低延迟最终转录的ASR方案。提前生成要单独实验且不能将中间识别伪造为最终结果。每次仍必须留存Issue结果。

每次测试使用 [Markdown 评论模板](../../current/CORE_TESTS.md#result-template) 在本阶段 GitHub Issue 追加结果，保留完整历史。阶段 Issue 入口见 [总索引](README.md)。脱敏证据：[measurements.json](measurements.json)。


<a id="03-tts"></a>

## 原记录：03-tts.md

来源：`docs/performance/03-tts.md`。

### 03 TTS流式：首句与句间播放为何等待？

#### 当前结论

GitHub Issue：[本阶段测试与优化历史 #3](https://github.com/bseazh/persona-voice/issues/3)。

已实现并部署 duplex-v1（代码3f68822）：同一回复持续发送文本、并行接收PCM。服务器真实测试确认音频在后续文字发送前已返回。两通真实电话完成，均farewell_played、未记录voice.error。保留实现与QWEN_TTS_MODE=sentence回退，不宣称已达到自然低延迟目标。

#### 优化前

上一阶段自由对话两通完整回复均值3.032秒（7轮）、3.347秒（4轮），但使用local-fast-v1；本轮恢复baseline ASR参数后改变TTS。没有同题、同网络条件的严格A/B对照，数值差异不等于TTS因果收益。模型、音色和采样率保持一致。

#### 计划变更与原因

在一个回复内持续提交文字并接收音频，检查连接复用与取消清理。

实现及独立测试见 [duplex-v1方案](TTS_TESTS.md#tts-duplex-v1)。一个回复一个合成会话；自然标点边界flush不结束输入。插话关闭连接，结束语等待尾部音频播放；两项适配器测试与两项结束流程测试通过。

#### 优化后与两次测试

|测试|会话ID|有效轮数|分段耗时/占比|结论|
|---|---|---|---|---|
|第1通|d9da0747-7bcc-4ffe-96c2-f48899b2e848|5完整|均值2.910秒，中位2.943，最大3.237|[逐轮报告](TTS_TESTS.md#tts-duplex-v1-1)|
|第2通|942c07c2-2cc4-4ba8-89d3-cbf476f0a44d|3完整＋1中断|均值2.537秒，中位2.488，最大2.803|[逐轮报告](TTS_TESTS.md#tts-duplex-v1-2)；未达5轮|

前：02 阶段两通；后：本阶段两通。比较首音频和切句等待，记录卡顿及打断残留。

#### 本轮解答与决策

两通相对上一阶段对应均值数值减少约0.122秒、0.810秒，但因话题、ASR参数、供应商波动等差异，不将其作为改善率承诺。两通完整回复的“模型开始至首音频”合计均值分别约1.375秒和1.359秒；保留该合计指标避免流式切句计时边界迁移产生误读。

ASR最终转录仍通常等待1秒以上，不能归因于“全部都是线路问题”，也无法用当前日志分离供应商计算与公网网络。第二通样本偏少；打断日志不代表手机端立即无残音，人工听感待反馈。

决策：保留duplex-v1，继续保留供应商和音色标签；无需换千问Key。ASR仍为baseline，提前生成关闭。后续若继续优化，优先明确ASR最终结果等待与可用的提前生成边界，不能把中间转录伪造成最终结果。若出现断句、吞字或残留音频，切回sentence并留存失败原因。

每次测试使用 [Markdown 评论模板](../../current/CORE_TESTS.md#result-template) 在本阶段 GitHub Issue 追加结果，保留完整历史。阶段 Issue 入口见 [总索引](README.md)。脱敏证据：[measurements.json](measurements.json)。


<a id="04-preemptive"></a>

## 原记录：04-preemptive.md

来源：`docs/performance/04-preemptive.md`。

### 04 提前生成：能否把模型等待与收尾重叠？

#### 当前结论

GitHub Issue：[本阶段测试与优化历史 #4](https://github.com/bseazh/persona-voice/issues/4)。

已部署并实测 preflight-v1（cd67eec）。两次真实电话均完成，但没有稳定降低时延，第一通接听方明确反馈“不自然”。默认回退为 VOICE_PREFLIGHT=off，保留显式开启供后续实验；不把本轮标记为优化成功。

#### 优化前

参考上一阶段：[第1通](TTS_TESTS.md#tts-duplex-v1-1) 5轮非中断回复，均值2.910秒；[第2通](TTS_TESTS.md#tts-duplex-v1-2) 3轮，均值2.537秒。自由话题、小样本，不能作为严格控制实验或声称因果收益。

#### 计划变更与原因

中间识别至少6字符、稳定300ms后提供候选；每ASR句最多2个不同候选，SDK每用户轮最多2次尝试、说话超过10秒停止提前生成。保持 baseline 停顿参数与 duplex-v1 TTS；关闭提前TTS。

LiveKit 1.8.10 在采用候选前校验最终文字、上下文、工具配置；文字变化时取消旧候选。工具执行受正式轮次授权约束。不会将 interim 伪造为 FINAL。

新增稳定提示取消、去重、预算、关闭与异常隔离5项测试；现有TTS并发2项、结束播放2项回归测试通过。SDK授权门源码已检查；真实通话中抢话、打断与结束行为仍须验收。

观测 asr_preflight / asr_final 时间、生成取消状态与原有轮次计时。生成记录不代表实际播放；SDK transcription_delay 受预识别时钟影响，不作为真实FINAL等待的独立依据。并行阶段不强制计算100%占比；不宣称已经测得手机端听音时延。

回滚：服务端设置 VOICE_PREFLIGHT=off，在无通话时重启 Agent。额外候选可能增加 LLM token 费用，先以两通测试评估，不扩大自动呼叫数量。

#### 优化后与两次测试

|测试|会话ID|有效轮数|分段耗时/占比|结论|
|---|---|---|---|---|
|第1通|1e4d4047-d9ed-4bb6-88e4-ca9cf36452e0|4完整＋1中断|均值2.378秒，最大2.614秒|[报告](HISTORY_PIPELINE.md#preflight-v1-1)，完整样本少于5轮|
|第2通|73ca29d6-65e9-40f1-a58e-dde289547873|8完整|均值2.855秒，最大3.721秒|[报告](HISTORY_PIPELINE.md#preflight-v1-2)|

前：03 阶段两通；后：本阶段两通。重叠阶段不能简单相加；记录错误回答与额外请求成本。

#### 本轮解答与决策

两通对应上一阶段2.910 / 2.537秒，本轮2.378 / 2.855秒，方向不一致。ASR真实FINAL核对显示第二通仍等待1.157～2.489秒；不能用提前提示的SDK时钟伪装为识别加速。没有手机端音频采样，网络贡献尚不能定量。

候选生成时机过早：两通共有20次提示、35次模型生成记录、17次生成取消，19个完成的speech handle未进入播放调度。第一通某轮最后候选10字符、最终45字符；第二通某轮候选18字符、最终51字符。300ms稳定窗口不能充分代表说完话，重试预算可能在完整句子到达前耗尽。不能从这些计数推算真实token账单或精确采用率。

决策：默认关闭本轮提前生成，保留TTS双工和baseline停顿参数。后续优先设计“检测到停说之后，用最新稳定中间结果准备一次候选”，并测量候选与FINAL的一致性；不增加请求次数来掩盖问题、不伪造FINAL、不宣称线路是主要原因。下一版仍须独立两通验收。

两通均无voice.error且完成farewell_played，但第二通用户发现结束语重复。日志确认普通流式回复先播出感谢语，finish_consultation随后再次say近似同句。这是业务结束流程重复，不是音频回声。修复说明见 [结束语重复排查](HISTORY_PIPELINE.md#farewell-duplication)。该修复发生在两通之后，不能用本轮电话作为修复验收。

每次测试使用 [Markdown 评论模板](../../current/CORE_TESTS.md#result-template) 在本阶段 GitHub Issue 追加结果，保留完整历史。阶段 Issue 入口见 [总索引](README.md)。脱敏证据：[measurements.json](measurements.json)。


<a id="05-concise"></a>

## 原记录：05-concise.md

来源：`docs/performance/05-concise.md`。

### 05 简短发言：如何减少长独白而保留咨询质量？

#### 当前结论

GitHub Issue：[本阶段测试与优化历史 #5](https://github.com/bseazh/persona-voice/issues/5)。

尚未优化；不能把减少说话时长直接算成首响应提速。

#### 优化前

使用上一阶段两通有效电话作为对照，当前尚无有效对照数据。

#### 计划变更与原因

使用简短回应加一个问题，保留必要说明、风险提示和结束语。

#### 优化后与两次测试

|测试|会话ID|有效轮数|分段耗时/占比|结论|
|---|---|---|---|---|
|第1通|待测|—|N/A|无有效结果|
|第2通|待测|—|N/A|无有效结果|

前：04 阶段两通；后：本阶段两通。除响应耗时外，比较发言时长、信息覆盖与人工自然度。

#### 本轮解答与决策

目前不能判断收益，不填“已优化成功”。每次测试后补充：改变了什么、为什么、各段前后耗时、占比、异常原因、人工反馈、保留或回滚结论及代码版本。两通未完成不进入下一项优化。

每次测试使用 [Markdown 评论模板](../../current/CORE_TESTS.md#result-template) 在本阶段 GitHub Issue 追加结果，保留完整历史。阶段 Issue 入口见 [总索引](README.md)。脱敏证据：[measurements.json](measurements.json)。


<a id="asr-local-fast-v1"></a>

## 原记录：ASR_LOCAL_FAST_V1.md

来源：`docs/performance/ASR_LOCAL_FAST_V1.md`。

### 识别收尾：local-fast-v1 实验

用户要求先优化，再测试两通。2026-11-05 实施本地收尾策略实验，TTS 继续使用当前千问，不开启提前生成，不改变自由对话提示词，不伪造 ASR 最终结果。

|参数|原配置|实验配置|
|---|---|---|
|Silero 静音确认|0.500 秒|0.350 秒|
|轮次最小等待|0.450 秒|0.300 秒|
|轮次最大等待|1.500 秒|1.500 秒|
|转录超时上限|4.000 秒|4.000 秒|
|提前生成|关闭|关闭|

选择原因：SDK 源码显示轮次等待根据最后说话时间扣除已经过去的时间，并且最终转录与 VAD 存在重叠。ASR 早完成的轮次有机会减少本地等待；最终转录迟到的轮次可能无收益。不能把两项减少相加成固定减少300ms，也不能保证每轮加速。

没有确认千问当前模型支持可调句末静音参数，因此不向供应商传入猜测参数。本次是本地endpointing优化实验，不宣称修复了供应商最终结果延迟。

实验时默认 local-fast-v1。两通测试未显示收益后，默认已恢复 baseline；VOICE_TURN_PROFILE=local-fast-v1 可显式重现实验。会话 benchmark_config 会记录实际profile、参数、TTS供应商/模型/音色，便于复盘。

测试两通：每通尽量5轮以上，分别包含短句、长句、约半秒句中停顿、插话、主动结束。逐轮采集最终转录、收尾、LLM首字、切句、当前千问TTS首音频、总等待。误切句、抢话、漏字和打断体验与速度同等重要。

对照限制：此前7轮完整样本来自睡眠调研；自由对话没有两通足量的优化前样本。该历史对照只作方向参考，不把不同问题和供应商抖动归因于本次代码。两通优化后结果必须分别追加 Issue #2，再决定保留或回退。


<a id="farewell-duplication"></a>

## 原记录：FAREWELL_DUPLICATION.md

来源：`docs/performance/FAREWELL_DUPLICATION.md`。

### 结束语重复：定位与修复

#### 真实证据

会话 73ca29d6-65e9-40f1-a58e-dde289547873，preflight-v1 第2通。
模型普通回复先播放“好的，那今天就到这里，谢谢你和我聊这些。”，结束工具随后以 say 再次播放“好的，那今天就到这里，谢谢你和我聊这些，再见。”。
两个不同的 assistant 消息、generate_reply 与 say 两个播放来源，说明是程序重复播报，不是SIM线路回声。

#### 根因

原结束工具等待普通回复播放完毕后，无条件调用 session.say(farewell)。LLM允许在工具调用前产生自然语言，所以同一结束语走了两条播放路径。原有 finishing 检查也没有在控制器入口做幂等保护。

#### 修复

- 提示模型结束时仅调用工具，结束语只放在 farewell 参数中，不同时输出普通回复。
- 等待当前工具所在轮次的普通语音播放完成，检查该 speech_handle 的最后一条完整助手消息。若它与工具结束语为同一前缀（忽略标点，至少6字符、覆盖工具文本70%以上），复用已播结束语，不再次合成；不查旧轮次，也不复用被打断或无关的文字。
- 如没有已播匹配项，仍正常合成结束语、等待播放后再归档挂断。
- 控制器 finish 入口幂等保护，重复结束请求只处理一次。新增 farewell_reused 审计事件。

#### 验证与限制

新增回归用例复现普通回复＋工具参数相差“再见”的情况：播放未完成时不挂断，播放完成后不再调用TTS；重复finish不二次归档。短应答、无关文字和被打断内容不被误判为已播结束语。现有正常结束、播放失败测试继续通过。

本轮两通电话已完成，未为此额外拨第三通。修复后仍需下一次真人通话验收。当前匹配是保守的近重复检查；语义相似但措辞完全不同的结束语依赖提示约束，不能承诺已覆盖所有改写。


<a id="free-chat-asr-plan"></a>

## 原记录：FREE_CHAT_ASR_PLAN.md

来源：`docs/performance/FREE_CHAT_ASR_PLAN.md`。

### 自由对话测试与识别收尾排查

#### 本轮变更

用户要求取消健康调查。新会话模板改为 free-chat-v1：由用户自由提问，AI 直接回答，不执行固定问卷或收集健康字段；开场、网页模板、摘要与导出名称同步调整。保留转录、打断、结束语播放后归档。历史 sleep-v1 会话与已有计时保留。

这次只改变对话内容和计时供应商标签，不调整 VAD、ASR 结束参数、LLM 提前生成或 TTS 流式实现。旧基线会话 c98783d7-7f0c-4cf5-a88f-5550a597f50a、65203bf6-78c9-43f3-9c33-943ec51fe21e 属于睡眠模板，不能把自由对话的不同问题带来的速度差异当成优化收益。自由对话需重新记录两通对照，保留至少几句相同测试问句用于比较。

#### 识别收尾指什么

说话音频已持续发给 ASR；“收尾”是从用户停止说话到 Agent 确认这一轮结束、可以开始回复的等待。它涉及本地 VAD 停顿判定、供应商最终转录到达、框架轮次结束判定。这些过程会重叠，不能直接相加。

当前配置：VAD 静音 0.5 秒；endpointing min_delay 0.45 秒、max_delay 1.5 秒；transcription_timeout 4 秒；咨询模式提前生成关闭。4 秒是等待上限，不代表每轮固定等4秒；0.5与0.45也不能不看框架实现就当成固定0.95秒。

上一通7轮足量样本：收尾均值1.409秒、占总等待48.9%；其中多个轮次最终转录延迟与收尾几乎一致。另有一轮最终转录0.091秒、收尾0.451秒，说明有时是本地轮次判定在等待。不同轮次的瓶颈不完全相同。

#### 下一轮优化顺序

1. 自由对话基线两通，每通至少5轮，包含短句、长句、句中停顿和插话。记录最终转录、收尾、模型首字、首段、TTS首音频和总等待；人工标记误切句、抢话与漏字。
2. 按轮判断：最终转录晚则先查千问流式ASR的句末判定及最终结果到达；最终转录早、收尾仍长则检查本地VAD/endpointing。需要更细区分时增加同一时钟的采集事件，所有对照使用相同测量开销。
3. 核实当前模型/API支持的句末参数后，才改变一个参数做两通测试。SDK存在parameters透传不等于服务端支持任意参数，不能猜参数名。若服务端不支持可调句末，则转向可验证的本地等待调整，或在后续独立阶段试验提前生成。
4. 调整静音/轮次等待时小步进行，测速度同时测句中停顿误判。发现抢话、漏识别或回答错半句则回滚，不以降低等待为唯一标准。两通结果都追加Issue #2。

本轮没有提前修改这些参数，没有宣称已获得加速。

#### TTS 如何计时与替换

仍纳入服务端总等待，分项命名为“当前千问 TTS 首音频”，不把语音内容全部播放完的时间混入首响应。每个新会话记录供应商、模型、音色、采样率和输入输出模式。当前为 DashScope/Qwen、qwen-audio-3.1-tts-flash（默认值，配置可覆盖）、24kHz、按句输入/PCM分块输出。

上一通足量样本的千问 TTS 首音频均值0.510秒、占17.7%，优先级低于收尾但并非可以忽略。以后更换音色或供应商应建立新的TTS对照组；保持ASR、LLM、文本片段和网络尽量一致。TTS首音频、发言时长和人工自然度分开比较。跨供应商必须保持同一计时边界，不能拿一个供应商首字节和另一个完整合成时长相比。

本轮不拨号。待自由对话配置部署后，再进行新的基线测试。


<a id="preflight-review-and-next"></a>

## 原记录：PREFLIGHT_REVIEW_AND_NEXT.md

来源：`docs/performance/PREFLIGHT_REVIEW_AND_NEXT.md`。

### 本轮改动文件与下一阶段优化

GitHub Issue #4。实测会话：1e4d4047-d9ed-4bb6-88e4-ca9cf36452e0、73ca29d6-65e9-40f1-a58e-dde289547873。
实验代码 cd67eec；默认回退与重复结束语修复 74a7f6a。此次两通测试之后未追加第三通。

#### 结果与定位

|指标|第1通|第2通|
|---|---|---|
|非中断回复|4轮|8轮|
|平均等待|2.378秒|2.855秒|
|最大等待|2.614秒|3.721秒|
|提前识别提示|8次|12次|
|模型生成记录 / 取消|14 / 7|21 / 10|
|未进入调度的speech handle|7个|12个|

第1通接听方反馈延迟明显、不自然；第2通反馈结尾感谢语重复。均无voice.error，但这不代表体验合格。

第2通停说至真实ASR FINAL约1.157～2.489秒；模型启动至首音频约0.935～1.607秒。当前主要可见等待仍在识别收尾，其后还有模型和TTS时间。ASR等待包含送达与服务端处理，现有数据不能拆开供应商计算、网络各占多少；手机端听音亦未独立测量。

本轮中间文字稳定300ms就启动候选，实际经常尚未说完，后续文字改变使候选作废。两通20次提示伴随较多废弃任务，没有稳定改善；默认关闭，不增加重试预算或用假FINAL掩盖问题。

#### 涉及文件：已实现并提交

以下链接固定到74a7f6a，确保后续改动不覆盖本轮审计依据。

|文件|改动作用|
|---|---|
|[services/agent/preflight.py](https://github.com/bseazh/persona-voice/blob/74a7f6a/services/agent/preflight.py)|稳定窗口、候选去重/预算、取消与关闭；测试后默认off|
|[services/agent/qwen_streaming_stt.py](https://github.com/bseazh/persona-voice/blob/74a7f6a/services/agent/qwen_streaming_stt.py)|官方PREFLIGHT事件、真实FINAL审计；不修改正式识别文本|
|[services/agent/agent.py](https://github.com/bseazh/persona-voice/blob/74a7f6a/services/agent/agent.py)|接入受限提前生成；关闭提前TTS，限制次数与说话时长|
|[services/agent/consultation_voice.py](https://github.com/bseazh/persona-voice/blob/74a7f6a/services/agent/consultation_voice.py)|记录生成取消、speech调度、实验配置；修复同轮结束语重复与finish幂等|
|[tests/test_preflight.py](https://github.com/bseazh/persona-voice/blob/74a7f6a/tests/test_preflight.py)|5项稳定候选生命周期测试|
|[tests/test_voice_consultation.py](https://github.com/bseazh/persona-voice/blob/74a7f6a/tests/test_voice_consultation.py)|4项结束行为测试，含重复结束语和误复用保护|
|[scripts/report-phone-latency.py](https://github.com/bseazh/persona-voice/blob/74a7f6a/scripts/report-phone-latency.py)|报告新增候选计数、真实FINAL时间核对；重叠不强算百分比|
|[scripts/export-latency-evidence.py](https://github.com/bseazh/persona-voice/blob/74a7f6a/scripts/export-latency-evidence.py)|脱敏导出数值、配置及调度证据，不发布全文对话或凭据|
|[.github/workflows/deploy.yml](https://github.com/bseazh/persona-voice/blob/74a7f6a/.github/workflows/deploy.yml)|CI增加候选生命周期测试|
|[docs/performance/04-preemptive.md](HISTORY_PIPELINE.md#04-preemptive)|本阶段结果与回退决策|
|[docs/performance/FAREWELL_DUPLICATION.md](HISTORY_PIPELINE.md#farewell-duplication)|重复结束语根因、修复、边界与验收限制|
|[docs/performance/preflight-v1-1.md](HISTORY_PIPELINE.md#preflight-v1-1)|第一通逐轮报告与人工反馈|
|[docs/reference/performance/preflight-v1-1-timings.json](preflight-v1-1-timings.json)|第一通脱敏原始计时|
|[docs/performance/preflight-v1-2.md](HISTORY_PIPELINE.md#preflight-v1-2)|第二通逐轮报告与真实FINAL核对|
|[docs/reference/performance/preflight-v1-2-timings.json](preflight-v1-2-timings.json)|第二通脱敏原始计时|

本轮未修改千问TTS适配器、ASR供应商模型、VAD停顿参数、LiveKit源码或手机网关。现有TTS双工2项回归也通过。

#### 下一阶段：待实现，不是已生效功能

1. **停说后才准备候选。** 通过VAD停说信号与最新中间识别协同：只有检测到停说、文字稳定才启动一次候选；继续讲话即撤销。保留真实FINAL确认后才播音/执行工具，不增加盲目请求次数。拟涉及 agent.py、preflight.py、qwen_streaming_stt.py 和 test_preflight.py；具体接线先验证SDK公开接口，避免依赖私有实现。
2. **先检查可用识别窗口。** 记录停说后中间文字何时完整、与FINAL是否一致、候选是否被采用。如果完整中间结果本就要等到FINAL附近，这条优化没有空间；届时核查千问官方端点设置或评估原生实时ASR。尚未验证模型支持的服务端静音参数，不编造配置。
3. **固定验收与副作用。** 同配置两通，尽量每通5个完整问答，包含长句、短暂停顿继续说、插话、结束。记录各轮停说→真实FINAL→模型首字→音频，并记录候选废弃和token统计。结束语修复需真人再验收；不以本次修复前通话宣称通过。
4. **TTS与线路分开验证。** 保留供应商/音色标签；后续需要时测TTS首音频连接成本，以及RTP丢包、抖动和手机端听音。现在没有证据说明换TTS或换线路即可解决主要等待。

每个后续版本仍采用“代码＋测试→部署→两通→每通Issue评论→Markdown与脱敏JSON入库”，失败和回退也保留；不会把平均数降低直接写成自然对话已达标。


<a id="vad-gated-preflight-v2"></a>

## 原记录：VAD_GATED_PREFLIGHT_V2.md

来源：`docs/performance/VAD_GATED_PREFLIGHT_V2.md`。

### 停说后提前生成：vad-gated-v2 待真人验收版

Issue #4。参照上一轮会话 73ca29d6-65e9-40f1-a58e-dde289547873，不是本轮新通话ID。本次仅修改代码、自动测试和部署，未拨打电话、未产生优化后的电话时延数据。

#### 为什么改

v1在说话期间中间文字稳定300ms就生成候选，容易在完整问题出现前耗尽预算。两通完整回复均值2.378 / 2.855秒，没有稳定收益；第二通真实FINAL等待1.157～2.489秒。新版把候选启动移到VAD检测停说之后，尝试将模型等待与剩余ASR收尾重叠。

#### 本版行为

1. 使用AgentSession公开user_state_changed事件。在现有turn_detection=vad配置下，speaking/listening由VAD识别钩子更新；未观察到说话→停说周期时不触发候选。
2. 说话期间只缓存最新中间识别；停说后，文字至少6字符且稳定150ms才发PREFLIGHT。稳定时间从最近文字更新算起，已稳定的文字不在停说后重复等150ms。原Silero静音检测0.5秒保持不变。
3. 每个ASR句子最多1次中间识别候选。重新说话撤销尚未发送的计时任务，不重置候选预算；已启动的候选由SDK在中间文字变化时作废，播放仍受用户静音及正式轮次授权约束。没有调用全局interrupt去干扰正常打断逻辑。
4. FINAL仍完整使用供应商原文，不伪造最终结果；FINAL与流关闭清理候选。SDK max_retries=2、max_speech_duration=10秒保持不变，因此长句可能不提前生成。
5. 不提前TTS、不提前执行结束工具。TTS双工、模型/音色、正式停顿参数及已修复的单次结束语流程保持不变。

默认VOICE_PREFLIGHT=on启用新版；回退设置off，在无通话时重启Agent。开关不切回旧v1。

#### 具体文件

|文件|作用|
|---|---|
|[services/agent/preflight.py](https://github.com/bseazh/persona-voice/blob/main/services/agent/preflight.py)|VAD门控、最新文字稳定窗口、每句1次预算、默认开启与回退|
|[services/agent/qwen_streaming_stt.py](https://github.com/bseazh/persona-voice/blob/main/services/agent/qwen_streaming_stt.py)|把说话状态传到活动识别流，流结束解除注册，新增asr_vad_boundary时间日志|
|[services/agent/agent.py](https://github.com/bseazh/persona-voice/blob/main/services/agent/agent.py)|用公开session事件连接VAD状态与ASR适配器，不修改LiveKit源码|
|[services/agent/consultation_voice.py](https://github.com/bseazh/persona-voice/blob/main/services/agent/consultation_voice.py)|记录preflight_mode=vad-gated-v2、150ms与1次预算|
|[scripts/export-latency-evidence.py](https://github.com/bseazh/persona-voice/blob/main/scripts/export-latency-evidence.py)|脱敏保留VAD边界、实验模式与计时|
|[tests/test_preflight.py](https://github.com/bseazh/persona-voice/blob/main/tests/test_preflight.py)|9项门控、稳定窗口、取消、预算、关闭与异常测试|
|[tests/test_qwen_preflight.py](https://github.com/bseazh/persona-voice/blob/main/tests/test_qwen_preflight.py)|2项SDK事件适配测试：候选不冒充FINAL、off回退，使用假供应商做单元测试，不作为真实电话结果|
|[scripts/comment-latency-result.py](https://github.com/bseazh/persona-voice/blob/main/scripts/comment-latency-result.py)|增加plan评论类型，明确区分未拨号的代码验证和实测结果|
|docs/performance/VAD_GATED_PREFLIGHT_V2.md|本方案、验证结果、局限与待验收项|

#### 自动验证结果

本地共17项通过：门控9、ASR适配2、TTS双工2、结束语流程4。Python编译与diff空白检查通过；CI另执行门控测试、电话安全测试和部署检查。单元测试不使用真实API或拨号，不代表真实时延下降。

部署验证：代码162387022e5d0530f84820c04a60fd8bd6ad9c73，GitHub Actions运行41966239350完成success。服务器Agent/Web均active；服务器Python环境重复运行上述17项测试全部通过，读取配置确认enabled=true、stability_ms=150、max_candidates=1。未进行真人通话或调用真实语音供应商验证，本版状态为“已部署，等待接听方开始两通测试”。

#### 重要边界

- 这版不缩短千问实际FINAL等待，只尝试利用这段等待准备回复。
- LiveKit 1.8.10的FINAL分支以原始文本是否相同决定是否重新启动提前生成；最终识别改字或标点差异仍可能导致候选被替换。不得把提示数当采用数；若实际中间结果与最终结果不一致，收益可能仍然很小。
- 候选过早作废的成本仍可能存在；新增VAD边界用于核对提示是否发生在停说后。SDK转录延迟受PREFLIGHT时钟影响，继续以独立asr_final事件核对。
- 未测手机端听音、RTP丢包或抖动；不归因于线路、不承诺降低百分比。

#### 下一次真人验收

接听方确认开始后用相同配置测两通，不自动拨号。保持13660199577拨出、19221659824接听；每通尽量5个完整问答，包含短问、长句、中途停顿继续说、打断及结束。

每通结束立即提交Issue评论及Markdown/脱敏JSON：停说→候选→真实FINAL→首字→首音频，提示/取消/未调度次数、语音错误、实际结束语重复情况及听感。并行段不强算100%占比。只有真实数据后才决定保留或回退。


<a id="voice-latency-community-review"></a>

## 原记录：VOICE_LATENCY_COMMUNITY_REVIEW.md

来源：`docs/performance/VOICE_LATENCY_COMMUNITY_REVIEW.md`。

### 两通测试复盘与低时延语音方案调研

调研日期：2026-11-05。关联Issue #4；当前代码1623870，LiveKit Agents 1.8.10。此次只测试、排查和调研，没有换模型、改线路或追加第三通电话。

#### 1. 本轮验收结果：未达到自然对话目标

|项目|第1通|第2通|
|---|---|---|
|会话|84a028fd-15bc-4307-ba82-3c510d2e7bfb|946cd6cf-f2cb-4c2e-a50e-cdd53671c4c2|
|完整有效计时|4轮，另1轮中断|4轮，另1轮中断|
|平均等待|3.601秒|2.820秒|
|最大等待|4.469秒|3.208秒|
|提前提示/生成记录/取消|5 / 11 / 2|5 / 9 / 1|
|关闭记录|participant_disconnected|farewell_played，随后channel_closed|
|逐轮报告|[第1通](HISTORY_PIPELINE.md#vad-gated-v2-1)|[第2通](HISTORY_PIPELINE.md#vad-gated-v2-2)|

两通均未记录voice.error，但用户明确反馈延迟仍高、不会自动挂断，不能把无错误或有结束事件视为体验通过。每通不足5轮完整计时，不作显著性或P95/P99推断。所有计时终点为Agent输出，不是手机听筒。

10次候选均在最近一次VAD边界为listening之后发出，间隔3～111ms，说明停说门控生效。它减少了过早生成，但尚未证明稳定降低总等待。第一通真实FINAL最慢约3.255秒；第二通约0.651～2.016秒。两通模型启动到首音频约1.05～1.42秒（包括中断与未配对轮次的已知指标）。

#### 2. 挂断必须分层验收

第1通没有ending/farewell_played事件；助手已出现收尾话语但没有进入结束工具。用户随后明确确认“第一通电话没有主动挂断”，该项已判定失败。最后participant_disconnected的直接触发方尚未核实。

第2通在04:58:40.995 UTC记录farewell_played，04:58:44.905 UTC记录Asterisk channel_closed，相差约3.9秒。用户已澄清没有主动挂断指第1通，不应将该反馈算成第2通故障；第2通手机端自动释放仍未独立采样。不能根据channel_closed反推网关SIM已自动结束。

代码检查：`services/agent/consultation_voice.py`的close_room先标记closed并刷新日志，再shutdown Agent、delete_room；删除失败仅写warning。`services/phone-console/managed_calls.py`有按call_id范围挂断Asterisk通道的接口，监控器以通道消失判定ended。现有Agent关闭路径没有直接等待手机SIM回报。

建议后续单独实现：结束意图确认 → 唯一结束语播完 → 对当前call_id发幂等挂断 → 记录SIP/Asterisk通道关闭 → 校验安卓通话空闲；超时只重试本次通话并提示失败。归档状态要区分“AI已结束”和“电话已挂断”。明确结束不能只依赖LLM自由文本；模糊话语可简短确认，不能把任意提到“结束”的句子当授权。

官方[LiveKit Job lifecycle](https://docs.livekit.io/agents/server/job.md)明确：关闭Agent会话不自动结束其他参与者；删除房间才断开所有房间参与者。我们已经调用delete_room，因此不能简单归因为忘了删房间，仍要查下游Asterisk→安卓→蜂窝释放及工具未触发这两类问题。

#### 3. 社区与开源资料：哪些能用于当前项目

##### A. Pipecat：先测最终转录等待，再调轮次策略

[STT Latency Tuning](https://docs.pipecat.ai/pipecat/fundamentals/stt-latency-tuning.md)将TTFS定义为停说至最终转录。文档强调供应商、区域、音频和参数都会改变它；超时太短会丢字，太长会导致尴尬停顿。仅调聚合器的等待阈值并不能让供应商更早产生最终文字。

配套开源工具：[pipecat-ai/stt-benchmark](https://github.com/pipecat-ai/stt-benchmark)，同时测TTFS分位数和语义WER。它适合替代频繁让用户接电话试参数：先用固定、有权使用的中文音频，在腾讯云同机实时节奏送入服务比较，再用真实SIM验收。公开榜单的语言、地域、硬件与我们不同，不能把其数百毫秒成绩当作本项目保证。

具体工程实践：[Pipecat PR #6537](https://github.com/pipecat-ai/pipecat/pull/6537)描述Soniox本地VAD finalize与供应商endpoint共同工作；[PR #6497](https://github.com/pipecat-ai/pipecat/pull/6497)描述VAD停说后主动commit获得正式转录。它们是其他供应商的协议能力，不是可以直接塞进千问的参数。

本机DashScope 2.0.3当前`Recognition`提供send_audio_frame、update_context、stop；stop发送finish_task并结束本次输入。没有在这个类发现可重复提交一句、继续同一识别任务的公开finalize/commit方法。recognize允许parameters透传，但不能据此臆造当前qwen-audio-3.1模型支持的静音参数。必须核对官方协议及账号模型权限，stop不能直接当作无损flush。

##### B. Smart Turn：改善“说完了吗”，不替代快速ASR

[pipecat-ai/smart-turn](https://github.com/pipecat-ai/smart-turn)提供音频原生轮次判断，README列出中文在内23种语言、16kHz单声道PCM输入、CPU/GPU模型；在VAD检测静音后结合语调判断是否真的结束。它解决中途停顿与抢话问题，不能保证已经等了两秒的ASR马上返回FINAL。项目所列推理耗时不是完整电话应答耗时。

[Speech Input & Turn Detection](https://docs.pipecat.ai/pipecat/learn/speech-input.md)区分原始VAD静音和最终用户轮次。我们目前是VAD-only，后续可对比音频轮次模型，但不建议未经中文电话样本验证就把静音阈值压到极低。

Pipecat有官方[LiveKit Transport](https://docs.pipecat.ai/api-reference/server/services/transport/livekit.md)。因此可保留当前LiveKit Server/SIP/Asterisk/网页，平行建立Pipecat Agent实验路径，不需要先拆掉电话链路。不过若复用同一慢ASR，迁移框架本身不会自动消除等待。

##### C. LiveKit：预生成必须真的被复用

[PR #6667](https://github.com/livekit/agents/pull/6667)处理最终转录只改变大小写、空格、标点时的候选复用；[Issue #7506](https://github.com/livekit/agents/issues/7506)专门讨论中文全角标点导致复用失败；[PR #7949](https://github.com/livekit/agents/pull/7949)处理继续说话后无效候选及时取消。

这些解释了为什么“开启预生成”不等于降低实际等待。但是本机1.8.10实际测试：`_transcripts_equivalent('你好我想了解维修费用','你好，我想了解维修费用。')`返回True，英文格式差异也返回True。不能把已修复的中文标点等价问题直接认作我们仍存在的根因。

当前SDK的audio_recognition FINAL分支另有原始文本变化判断，可能再次触发生成；需要通过同一speech_id关联“提示→生成→最终转录→采用/替换”复现整条路径。当前字符长度不同只能证明文本形式不一致，不能证明只有标点不同。不能盲目修改site-packages或反复升级来碰运气。

##### D. Reddit：与当前症状接近，但数字仅是个人经验

已读取原帖和评论：[VAD issues – takes too much time to understand when the user has stopped talking](https://www.reddit.com/r/LocalLLaMA/comments/1smzsff/vad_issues_takes_too_much_time_to_understand_when/)。发帖者使用Pipecat、Silero、Sarvam，称识别停说要约1.5秒，LLM流式帮助了后段却未解决首个瓶颈。

评论讨论了STT分块大小、独立finalize、Smart Turn和提前流式TTS；也有人反馈自由对话里Smart Turn收益有限。部分评论把“感知更快”和完整轮次关闭混用，并给出未独立验证的数字。我们的取舍：借鉴分段测量和明确finalize能力，不直接复制阈值，也不在最终意图确认前执行工具或播放可能错误的回答。

##### E. Stack Overflow：本轮检索未找到足够直接的已验证结论

通过Stack Exchange API检索livekit latency、voice agent latency、speech recognition endpointing。较相关的[Android SpeechRecognizer + LiveKit麦克风冲突问题](https://stackoverflow.com/questions/80002050/android-speechrecognizer-livekit-voice-app-mic-ownership-conflict-and-tts-sel)没有回答，且讨论的是双麦克风采集/回声，与当前ASR FINAL等待不同。其余结果多是较早的WebSocket、播放或注册问题。本报告不把它们包装成社区一致认可的优化方案。

#### 4. 可选路线与推荐顺序

|路线|能改变什么|当前建议与限制|
|---|---|---|
|保留LiveKit，换成或调通真正低TTFS的中文实时ASR|直接压缩主要等待，保留DeepSeek/TTS与日志|优先。先确认千问当前模型的端点协议；若不可控，再同机对比有明确commit/finalize能力的中文服务|
|Pipecat + Smart Turn + LiveKit Transport|更成熟的轮次策略、STT适配与延迟观测|适合平行实验，不做无证据全量重写；同一供应商等待仍会存在|
|原生Realtime语音模型|把独立ASR→LLM→TTS串联换成音频输入输出模型|可以做第二条实验线。需要确认中文、国内访问、账号权限、音色、工具调用和转录可靠性；原DeepSeek不再承担同样的主对话角色|
|自托管中文ASR|减少外部服务网络依赖并控制切段|可评估[FunAudioLLM/Fun-ASR](https://github.com/FunAudioLLM/Fun-ASR)及其流式部署；需测现有CPU/GPU与尾延迟，不能承诺现有腾讯云机器免费达到低延迟|

[LiveKit Turns文档](https://docs.livekit.io/agents/logic/turns.md)支持传统流水线和Realtime模型两类轮次控制。使用Realtime仍需结束状态机、工具授权、转录归档和网络测量，不会自动修好挂断。

推荐下一轮先做：

1. 修复并验收电话结束闭环；与时延实验分开，避免“对话结束”伪装为“电话已释放”。
2. 采用stt-benchmark的测量方式，在腾讯云用相同中文样本对比当前千问与可用实时ASR。至少覆盖短句、长句、停顿继续、结束语与8k电话带宽；同时看准确性，不只看平均速度。
3. 补候选采用/替换的可关联证据。如果只是格式改变导致实际重做，做最小兼容修复；若是内容频繁变化或最终结果太晚，停止继续堆叠预生成参数。
4. 只有上述结果仍无法满足体验，再对比Pipecat或原生Realtime。新服务权限、费用和硬件采购需先明确，不在本次调研中擅自购买或启用。

此处是方案，不是已完成的改造；本轮保持现有线上配置，未宣称vad-gated-v2验收通过。

#### 5. 本次产物及后续可能涉及文件

本次只新增两通Markdown、两份脱敏timings.json和本调研文档，均在docs/reference/performance/；生产代码未改。

后续ASR适配/观测涉及services/agent/qwen_streaming_stt.py、preflight.py、agent.py、consultation_voice.py及对应tests；挂断闭环涉及consultation_voice.py、services/phone-console/managed_calls.py、Web端状态/归档处理及网关状态接口。实际实施时再列出精确改动文件与提交，不将计划文件当成已经修改。


<a id="asr-local-fast-v1-1"></a>

## 原记录：asr-local-fast-v1-1.md

来源：`docs/performance/asr-local-fast-v1-1.md`。

### 电话时延测试：asr-local-fast-v1

单位：秒。终点为 Agent 输出，不代表接听手机实际听音；未测手机网络延迟。

代码版本：0374ada；自由对话 free-chat-v1。实际会话配置确认 local-fast-v1：VAD 0.35秒、endpoint_min 0.30秒、max 1.5秒、转录超时4秒、提前生成关闭。当前千问 TTS qwen-audio-3.1-tts-flash，longanhuan_v3.1，24kHz，按句输入/分块输出，未改变。证据：[原始计时白名单](asr-local-fast-v1-1-timings.json)。

#### 第 1 通

会话：5fe2e9bf-08a1-4257-b5ee-3a02bd8f13c8；结束原因：farewell_played；消息数：20。

|轮次|总等待|ASR最终转录（重叠）|收尾/占比|首字/占比|首字后切句/占比|合成首音频/占比|其他调度/占比|中断|
|---|---|---|---|---|---|---|---|---|
|1|2.774|1.155|1.156 / 41.7%|0.748 / 27.0%|0.193 / 7.0%|0.668 / 24.1%|0.009 / 0.3%|True|
|2|2.708|1.271|1.272 / 47.0%|0.705 / 26.0%|0.176 / 6.5%|0.546 / 20.2%|0.010 / 0.4%|True|
|3|2.906|1.318|1.319 / 45.4%|0.909 / 31.3%|0.173 / 6.0%|0.488 / 16.8%|0.017 / 0.6%|False|
|4|3.058|1.545|1.545 / 50.5%|0.738 / 24.1%|0.228 / 7.4%|0.540 / 17.7%|0.006 / 0.2%|False|
|5|3.005|1.389|1.390 / 46.2%|0.935 / 31.1%|0.212 / 7.0%|0.462 / 15.4%|0.007 / 0.2%|False|
|6|3.036|1.687|1.687 / 55.6%|0.262 / 8.6%|0.429 / 14.1%|0.651 / 21.5%|0.006 / 0.2%|False|
|7|3.148|1.419|1.420 / 45.1%|0.613 / 19.5%|0.304 / 9.7%|0.805 / 25.6%|0.006 / 0.2%|False|
|8|3.368|1.560|1.561 / 46.3%|0.967 / 28.7%|0.295 / 8.8%|0.539 / 16.0%|0.007 / 0.2%|False|
|9|2.707|1.357|1.358 / 50.2%|0.544 / 20.1%|0.295 / 10.9%|0.504 / 18.6%|0.006 / 0.2%|False|
|10|N/A（开场或未测）|—|—|—|—|—|—|False|

非中断有效计时轮次 7；均值 3.032；中位数 3.036；最大 3.368。

人工听感：待接听方反馈。ASR 最终转录与轮次收尾重叠，原始数据单独保留，不重复相加。

#### 比较限制

对照仅为历史睡眠模板7轮样本：总等待均值2.879秒。本通3.032秒，约增加0.153秒（5.3%），未显示加速；不同话题与供应商波动混杂，不能认定是代码造成退步。新自由对话没有两通足量的优化前对照。

本通7个非中断完整回复，另2个回复被打断；结束语完成后归档。多数轮次收尾与最终转录几乎一致，本地等待缩短没有消除供应商最终结果等待。是否抢话、停顿误切及实际打断听感待用户反馈；先完成第2通，不追加其他优化。

#### 用户反馈补充

用户在第2通测试期间反馈：“时延还是比较大，我说完话他还要等一段时间，感觉还是很不流畅。”此为本轮整体体验反馈，不强行归属某一具体消息。第1通阶段均值：收尾1.468秒、模型首字0.710秒、切句0.277秒、当前千问TTS首音频0.570秒，总等待3.032秒；其余为调度残差。数据与反馈一致，不能将本次调整验收为低延迟成功。

每阶段至少两通有效电话才进入下一阶段。失败拨号单列；不补造数据。提前生成可能与收尾重叠，负残差不当成负耗时或强制计算百分比。原始事件保存在同目录 JSON 中。


<a id="asr-local-fast-v1-2"></a>

## 原记录：asr-local-fast-v1-2.md

来源：`docs/performance/asr-local-fast-v1-2.md`。

### 电话时延测试：asr-local-fast-v1

单位：秒。终点为 Agent 输出，不代表接听手机实际听音；未测手机网络延迟。

代码0374ada，free-chat-v1，local-fast-v1；VAD 0.35秒、轮次最小等待0.30秒，提前生成关闭。TTS仍为当前千问，音色longanhuan_v3.1，未调整。原始配置和计时见 [脱敏证据](asr-local-fast-v1-2-timings.json)。

#### 第 2 通

会话：c699ff5a-dfac-455f-97a1-cc4cd27637bb；结束原因：farewell_played；消息数：9。

|轮次|总等待|ASR最终转录（重叠）|收尾/占比|首字/占比|首字后切句/占比|合成首音频/占比|其他调度/占比|中断|
|---|---|---|---|---|---|---|---|---|
|1|2.895|1.216|1.217 / 42.0%|0.760 / 26.2%|0.232 / 8.0%|0.581 / 20.1%|0.105 / 3.6%|False|
|2|3.263|1.255|1.256 / 38.5%|0.754 / 23.1%|0.174 / 5.3%|1.073 / 32.9%|0.005 / 0.2%|False|
|3|4.271|2.445|2.445 / 57.3%|0.965 / 22.6%|0.362 / 8.5%|0.491 / 11.5%|0.007 / 0.2%|False|
|4|2.958|1.331|1.332 / 45.0%|0.883 / 29.9%|0.214 / 7.3%|0.522 / 17.7%|0.006 / 0.2%|False|
|5|N/A（开场或未测）|—|—|—|—|—|—|False|

非中断有效计时轮次 4；均值 3.347；中位数 3.110；最大 4.271。

人工听感：待接听方反馈。ASR 最终转录与轮次收尾重叠，原始数据单独保留，不重复相加。

#### 比较限制

本通4个非中断完整计时回复，少于计划的每通至少5轮；按用户本轮“两通”要求停止，不额外补拨。相对历史睡眠模板7轮均值2.879秒，本通均值3.347秒，增加约0.468秒（16.2%），不能归因为代码退步，因为没有同题自由对话对照。

最慢轮次4.271秒，其中最终转录2.445秒；另一轮当前千问TTS首音频1.073秒。全部已测轮次收尾几乎贴着最终转录时间，说明本地停顿缩短没有消除最终结果等待。

用户本轮反馈：“说完话还要等一段时间，感觉很不流畅。”两通均正常结束语播放后归档，但速度体验未通过。决定恢复原本baseline停顿配置（VAD0.50秒、最小轮次等待0.45秒），保留实验配置与数据。下一步先核实当前ASR模型可调句末策略或验证低延迟ASR方案；不盲目继续压低本地静音阈值。

每阶段至少两通有效电话才进入下一阶段。失败拨号单列；不补造数据。提前生成可能与收尾重叠，负残差不当成负耗时或强制计算百分比。原始事件保存在同目录 JSON 中。


<a id="baseline-confirm-1"></a>

## 原记录：baseline-confirm-1.md

来源：`docs/performance/baseline-confirm-1.md`。

### 电话时延测试：baseline-confirm

单位：秒。终点为 Agent 输出，不代表接听手机实际听音；未测手机网络延迟。

这是本轮第 2 通已接通电话（第 3 次拨号尝试），脚本批次 baseline-confirm 的第 1 个文件。代码来源 ee37753，语音策略保持基线配置，安卓网关已加入新接听号码。

#### 第 1 通

会话：65203bf6-78c9-43f3-9c33-943ec51fe21e；结束原因：farewell_played；消息数：6。

|轮次|总等待|ASR最终转录（重叠）|收尾/占比|首字/占比|首字后切句/占比|合成首音频/占比|其他调度/占比|中断|
|---|---|---|---|---|---|---|---|---|
|1|N/A（开场或未测）|—|—|—|—|—|—|True|
|2|2.603|1.072|1.073 / 41.2%|0.810 / 31.1%|0.217 / 8.3%|0.487 / 18.7%|0.017 / 0.6%|True|
|3|3.550|2.024|2.025 / 57.0%|0.708 / 19.9%|0.227 / 6.4%|0.574 / 16.2%|0.016 / 0.5%|False|
|4|N/A（开场或未测）|—|—|—|—|—|—|False|

非中断有效计时轮次 1；均值 3.550；中位数 3.550；最大 3.550。

人工听感：待接听方反馈。ASR 最终转录与轮次收尾重叠，原始数据单独保留，不重复相加。

#### 比较限制

本通只有 1 个非中断完整回复，未达每通至少 5 轮要求；不能算成完整的第二份基线。另有一次带计时的中断回复 2.603 秒，以及一次没有完整计时的中断发言。日志证明两条助手消息标记 interrupted，但不能代替手机听感确认打断是否及时。

结束原因 farewell_played，未记录 voice.error。尚未实施任何语音优化，所以 3.550 秒与上一通均值 2.879 秒的差异不是优化退步，只是不同语句与小样本的变化。原始计时见 baseline-confirm-1-timings.json。

下一步：补足至少 5 轮的第二份完整基线，并收集人工反馈；本次不再继续自动拨号。

每阶段至少两通有效电话才进入下一阶段。失败拨号单列；不补造数据。提前生成可能与收尾重叠，负残差不当成负耗时或强制计算百分比。原始事件保存在同目录 JSON 中。


<a id="baseline-newline-1"></a>

## 原记录：baseline-newline-1.md

来源：`docs/performance/baseline-newline-1.md`。

### 新线路基线：第 1 次尝试（2026-11-05）

- 会话 ID：`9a143ab9-1d5c-44f8-95a3-4450f965fa92`
- 应用代码来源：`ee37753`；语音策略未调整。
- 结果：未接通，0 条消息、0 个有效问答；不计为有效基线。
- 线路：新 SIM 2，接听号码尾号 9824；不发布完整号码及转录。

#### 时间与占比

|阶段|时间|占比|解释|
|---|---|---|---|
|请求排队至失败确认|46.122 秒|不适用|queued 1793846900.810077 → failed 1793846946.9316003；是失败检测等待，不是 AI 延迟|
|ASR 最终转录 / 轮次收尾|N/A|N/A|未进入语音会话|
|LLM 首字 / 切句|N/A|N/A|未进入语音会话|
|TTS 首音频 / 服务端总响应|N/A|N/A|未进入语音会话|

#### 定位证据

手机网关日志显示 10:48:20 收到发往尾号 9824、SIM 逻辑槽位 1 的 SIP INVITE，随后 `refusing to dial ... FORBIDDEN`，SIP 通话以 `403 FORBIDDEN` 结束，收发音频帧均为 0。

因此这次不是“接听方没有及时接听”，而是手机网关拒绝发起蜂窝拨号。具体拒绝规则继续排查，不能归因于 ASR/TTS。

#### 优化效果与决策

无有效语音时延数据，不能计算改善比例。先检查网关拨出规则，再做第二次尝试。人工听感未采集；本次未改变四项语音策略。

数据来源：服务端 phone.state 与本机 ADB VoiceSipAgent 日志。私人原始事件留在本地受保护输出目录。


<a id="baseline-newline-2"></a>

## 原记录：baseline-newline-2.md

来源：`docs/performance/baseline-newline-2.md`。

### 电话时延测试：baseline-newline

单位：秒。终点为 Agent 输出，不代表接听手机实际听音；未测手机网络延迟。

代码来源：ee37753，基线测量版本 1；语音参数未改变。拨号前补齐安卓网关新接听号码允许名单，本次是新线路第 1 通有效语音样本。

#### 第 2 通

会话：c98783d7-7f0c-4cf5-a88f-5550a597f50a；结束原因：farewell_played；消息数：18。

|轮次|总等待|ASR最终转录（重叠）|收尾/占比|首字/占比|首字后切句/占比|合成首音频/占比|其他调度/占比|中断|
|---|---|---|---|---|---|---|---|---|
|1|2.564|1.261|1.262 / 49.2%|0.417 / 16.2%|0.240 / 9.4%|0.536 / 20.9%|0.109 / 4.3%|False|
|2|3.248|2.011|2.012 / 61.9%|0.585 / 18.0%|0.193 / 5.9%|0.452 / 13.9%|0.006 / 0.2%|False|
|3|2.088|0.091|0.451 / 21.6%|1.021 / 48.9%|0.095 / 4.6%|0.516 / 24.7%|0.005 / 0.3%|False|
|4|3.540|1.905|1.905 / 53.8%|0.886 / 25.0%|0.271 / 7.7%|0.470 / 13.3%|0.006 / 0.2%|False|
|5|2.895|1.367|1.367 / 47.2%|0.813 / 28.1%|0.232 / 8.0%|0.477 / 16.5%|0.006 / 0.2%|False|
|6|N/A（开场或未测）|—|—|—|—|—|—|False|
|7|3.363|1.773|1.774 / 52.8%|0.853 / 25.4%|0.181 / 5.4%|0.549 / 16.3%|0.005 / 0.2%|False|
|8|2.457|1.090|1.091 / 44.4%|0.450 / 18.3%|0.343 / 14.0%|0.567 / 23.1%|0.006 / 0.2%|False|
|9|N/A（开场或未测）|—|—|—|—|—|—|False|

非中断有效计时轮次 7；均值 2.879；中位数 2.895；最大 3.540。

人工听感：待接听方反馈。ASR 最终转录与轮次收尾重叠，原始数据单独保留，不重复相加。

#### 比较限制

结束语播放完成后正常归档（farewell_played）；本通未记录 voice.error。7 个非中断完整回复已计时，但没有标记为 interrupted 的助手消息，因此不能宣称插话测试通过。人工听感与实际来电显示仍待接听方确认。

目前只有基线，不存在优化前后收益；需补第 2 通有效样本。正常回复总等待为 2.088–3.540 秒，轮次收尾在多数轮次中占主要比例，仍需第二通验证。

每阶段至少两通有效电话才进入下一阶段。失败拨号单列；不补造数据。提前生成可能与收尾重叠，负残差不当成负耗时或强制计算百分比。原始事件保存在同目录 JSON 中。


<a id="baseline-newline-routing-fix"></a>

## 原记录：baseline-newline-routing-fix.md

来源：`docs/performance/baseline-newline-routing-fix.md`。

### 新线路基线前置故障：安卓白名单未同步

关联：[基线 Issue #1](https://github.com/bseazh/persona-voice/issues/1)。

#### 证据与原因

第 1 次尝试 `9a143ab9-1d5c-44f8-95a3-4450f965fa92` 中，手机收到新接听号码的 SIP INVITE，但返回 `403 FORBIDDEN`，没有发起蜂窝拨号。读取网关设置确认允许列表仍只有旧的两个号码。

前一次换号只更新了服务器路由、服务器白名单、工作台偏好，遗漏安卓网关允许名单。网关“在线”不代表新号码可拨打，现有预检尚未覆盖手机端号码策略。

#### 修复

2026-11-05 使用已授权的 ADB 配置接口，把新接听号码加入手机允许列表，保留原来的两个完整号码限制，没有放开任意号码。回读确认配置成功、SIM 逻辑槽位仍为 1（SIM 2）、网关 ready、Shizuku CONNECTED、无活动蜂窝通话。

本次只修复拨号前置条件，不计为四项语音优化，不计算响应时延收益。后续第 2 次尝试使用相同语音策略。

#### 后续换号检查清单

1. 服务器精确号码路由与白名单。
2. 安卓网关允许名单。
3. 手机 SIM 逻辑槽位和实际主叫（接听端来电显示确认）。
4. 工作台保存的接听号码与主叫描述。

这四处全部验证后再拨号。自动预检手机端号码策略尚待实现，不能声称当前已自动校验。


<a id="preflight-v1-1"></a>

## 原记录：preflight-v1-1.md

来源：`docs/performance/preflight-v1-1.md`。

### 电话时延测试：preflight-v1

单位：秒。终点为 Agent 输出，不代表接听手机实际听音；未测手机网络延迟。

#### 第 1 通

会话：1e4d4047-d9ed-4bb6-88e4-ca9cf36452e0；结束原因：farewell_played；消息数：12。

提前生成已启用；稳定中间识别提示 8 次；模型生成记录 14 次，其中取消 7 次。生成完成不等于候选被采用或实际播放；这些计数不是计费 token 数。

本轮阶段存在重叠，统一不计算加和占比。SDK 转录延迟可能受预识别提示影响，不能直接当作供应商 FINAL 延迟；真实 FINAL 时间另存 asr_final 事件。

代码记录：cd67eec734b9f7f4887c609919e3ae7ea127df3c；模板：free-chat-v1；TTS：DashScope/Qwen / qwen-audio-3.1-tts-flash / longanhuan_v3.1 / duplex-v1。

|轮次|总等待|ASR最终转录（重叠）|收尾/占比|首字/占比|首字后切句/占比|合成首音频/占比|其他调度/占比|中断|
|---|---|---|---|---|---|---|---|---|
|1|2.149|1.092|1.093|0.306|0.047|0.600|重叠或缺测，不计算占比|False|
|2|2.337|1.114|1.119|0.693|0.049|0.475|重叠或缺测，不计算占比|False|
|3|2.841|1.603|1.604|0.630|0.126|0.473|重叠或缺测，不计算占比|True|
|4|2.410|1.240|1.240|0.623|0.026|0.503|重叠或缺测，不计算占比|False|
|5|2.614|1.427|1.427|0.567|0.036|0.575|重叠或缺测，不计算占比|False|
|6|N/A（开场或未测）|—|—|—|—|—|—|False|

非中断有效计时轮次 4；均值 2.378；中位数 2.373；最大 2.614。

##### 模型开始至首音频（避免切句/TTS计时迁移造成误读）

|助手轮次|首段送TTS＋TTS首音频（秒）|中断|
|---|---|---|
|1|0.952|False|
|2|1.217|False|
|3|1.229|True|
|4|1.153|False|
|5|1.179|False|
|6|N/A|False|

人工听感：接听方反馈“时延还是比较明显，不是那么自然”。ASR 最终转录与轮次收尾重叠，原始数据单独保留，不重复相加。

#### 比较限制

每阶段至少两通有效电话才进入下一阶段。失败拨号单列；不补造数据。提前生成可能与收尾重叠，负残差不当成负耗时或强制计算百分比。脱敏事件见 [计时证据](preflight-v1-1-timings.json)。

#### 本通检查

- 4轮非中断样本，另1轮中断；不足预期5轮完整回复，不自动追加拨号。
- 8次预识别提示，14次模型生成记录、7次取消；7个 speech_done 明确未进入播放调度。候选取消有额外计算成本，尚不能证明提前结果的采用率。
- farewell_played 1次；voice.error 0次。服务器确认结束语完成不等于验证手机听音质量。
- 相比上一阶段第一通2.910秒，本通均值2.378秒；话题与识别时延不同，不作因果归因。保持相同代码进行第2通。


<a id="preflight-v1-2"></a>

## 原记录：preflight-v1-2.md

来源：`docs/performance/preflight-v1-2.md`。

### 电话时延测试：preflight-v1

单位：秒。终点为 Agent 输出，不代表接听手机实际听音；未测手机网络延迟。

#### 第 2 通

会话：73ca29d6-65e9-40f1-a58e-dde289547873；结束原因：farewell_played；消息数：17。

提前生成已启用；稳定中间识别提示 12 次；模型生成记录 21 次，其中取消 10 次。生成完成不等于候选被采用或实际播放；这些计数不是计费 token 数。

本轮阶段存在重叠，统一不计算加和占比。SDK 转录延迟可能受预识别提示影响，不能直接当作供应商 FINAL 延迟；真实 FINAL 时间另存 asr_final 事件。

代码记录：cd67eec734b9f7f4887c609919e3ae7ea127df3c；模板：free-chat-v1；TTS：DashScope/Qwen / qwen-audio-3.1-tts-flash / longanhuan_v3.1 / duplex-v1。

|轮次|总等待|ASR最终转录（重叠）|收尾/占比|首字/占比|首字后切句/占比|合成首音频/占比|其他调度/占比|中断|
|---|---|---|---|---|---|---|---|---|
|1|2.404|1.363|1.364|0.386|0.042|0.507|重叠或缺测，不计算占比|False|
|2|3.676|2.245|2.246|0.724|0.101|0.596|重叠或缺测，不计算占比|False|
|3|3.721|2.494|2.494|0.637|0.081|0.500|重叠或缺测，不计算占比|False|
|4|2.652|1.271|1.272|0.680|0.124|0.568|重叠或缺测，不计算占比|False|
|5|2.296|1.222|1.223|0.317|0.131|0.618|重叠或缺测，不计算占比|False|
|6|2.777|1.160|1.161|0.830|0.186|0.591|重叠或缺测，不计算占比|False|
|7|2.597|1.429|1.434|0.508|0.060|0.596|重叠或缺测，不计算占比|False|
|8|2.716|1.399|1.400|0.576|0.044|0.688|重叠或缺测，不计算占比|False|
|9|N/A（开场或未测）|—|—|—|—|—|—|False|

非中断有效计时轮次 8；均值 2.855；中位数 2.684；最大 3.721。

##### 模型开始至首音频（避免切句/TTS计时迁移造成误读）

|助手轮次|首段送TTS＋TTS首音频（秒）|中断|
|---|---|---|
|1|0.935|False|
|2|1.421|False|
|3|1.219|False|
|4|1.372|False|
|5|1.065|False|
|6|1.607|False|
|7|1.163|False|
|8|1.309|False|
|9|N/A|False|

人工听感：待接听方反馈。ASR 最终转录与轮次收尾重叠，原始数据单独保留，不重复相加。

##### 真实 FINAL 与用户停说时间核对

按同一服务器时钟匹配停说后4秒内唯一 FINAL；多候选或缺测记N/A。提示长度差异仅用于定位，不能据此推算采用率。

|用户轮次|停说至真实 FINAL|本轮提示数|末提示字符数|FINAL字符数|
|---|---|---|---|---|
|1|1.359|0|—|2|
|2|2.242|2|10|11|
|3|2.489|2|8|35|
|4|1.268|2|10|11|
|5|1.219|2|13|37|
|6|1.157|2|18|51|
|7|1.426|0|—|5|
|8|1.395|2|11|24|

完成的 speech handle 中 12 个没有进入播放调度；scheduled=true 也不代表手机已听到完整回复。

#### 比较限制

每阶段至少两通有效电话才进入下一阶段。失败拨号单列；不补造数据。提前生成可能与收尾重叠，负残差不当成负耗时或强制计算百分比。脱敏事件见 [计时证据](preflight-v1-2-timings.json)。

#### 本通检查与决策

- 8轮非中断有效回复，均值2.855秒、最大3.721秒；两次真实拨号完成，不继续追加。
- 12次预识别提示，21次生成记录、10次取消；12个 speech handle 未进入播放调度。完整生成也可能被丢弃，取消数不等于全部浪费的请求数。
- 真实 FINAL 等待约1.157～2.489秒，后续模型至首音频约0.935～1.607秒。ASR收尾仍为主要可见等待，不能把这部分全部归因于公网或SIM线路。
- farewell_played；语音错误数量另在汇总核对。第一通接听方反馈延迟明显、不自然；第二通独立听感待反馈。
- 相比上一阶段第二通2.537秒，本通2.855秒，没有稳定收益。默认关闭本次提前生成，保留代码与显式开关供后续验证。


<a id="vad-gated-v2-1"></a>

## 原记录：vad-gated-v2-1.md

来源：`docs/performance/vad-gated-v2-1.md`。

### 电话时延测试：vad-gated-v2

单位：秒。终点为 Agent 输出，不代表接听手机实际听音；未测手机网络延迟。

#### 第 1 通

会话：84a028fd-15bc-4307-ba82-3c510d2e7bfb；结束原因：participant_disconnected；消息数：13。

提前生成已启用；稳定中间识别提示 5 次；模型生成记录 11 次，其中取消 2 次。生成完成不等于候选被采用或实际播放；这些计数不是计费 token 数。

本轮阶段存在重叠，统一不计算加和占比。SDK 转录延迟可能受预识别提示影响，不能直接当作供应商 FINAL 延迟；真实 FINAL 时间另存 asr_final 事件。

代码记录：78d08d7a4eea093db8d61d659c91289f2b83907b；模板：free-chat-v1；TTS：DashScope/Qwen / qwen-audio-3.1-tts-flash / longanhuan_v3.1 / duplex-v1。

|轮次|总等待|ASR最终转录（重叠）|收尾/占比|首字/占比|首字后切句/占比|合成首音频/占比|其他调度/占比|中断|
|---|---|---|---|---|---|---|---|---|
|1|3.513|1.097|1.098|0.734|0.085|0.480|重叠或缺测，不计算占比|False|
|2|4.469|3.258|3.262|0.608|0.066|0.531|重叠或缺测，不计算占比|False|
|3|N/A（开场或未测）|—|—|—|—|—|—|False|
|4|2.937|1.821|1.826|0.482|0.057|0.571|重叠或缺测，不计算占比|True|
|5|2.412|1.164|1.164|0.583|0.105|0.540|重叠或缺测，不计算占比|False|
|6|4.010|2.628|2.632|0.832|0.096|0.448|重叠或缺测，不计算占比|False|

非中断有效计时轮次 4；均值 3.601；中位数 3.762；最大 4.469。

##### 模型开始至首音频（避免切句/TTS计时迁移造成误读）

|助手轮次|首段送TTS＋TTS首音频（秒）|中断|
|---|---|---|
|1|1.299|False|
|2|1.205|False|
|3|1.233|False|
|4|1.110|True|
|5|1.227|False|
|6|1.376|False|

人工听感：用户明确确认“第一通电话没有主动挂断”，另反馈本轮时延仍高。ASR 最终转录与轮次收尾重叠，原始数据单独保留，不重复相加。

##### 真实 FINAL 与用户停说时间核对

按同一服务器时钟匹配停说后4秒内唯一 FINAL；多候选或缺测记N/A。提示长度差异仅用于定位，不能据此推算采用率。

|用户轮次|停说至真实 FINAL|本轮提示数|末提示字符数|FINAL字符数|
|---|---|---|---|---|
|1|1.093|0|—|2|
|2|3.255|1|11|13|
|3|0.998|1|46|47|
|4|N/A|—|—|—|
|5|1.817|1|21|27|
|6|1.159|1|29|30|
|7|2.624|1|24|25|

完成的 speech handle 中 3 个没有进入播放调度；scheduled=true 也不代表手机已听到完整回复。

#### 比较限制

每阶段至少两通有效电话才进入下一阶段。失败拨号单列；不补造数据。提前生成可能与收尾重叠，负残差不当成负耗时或强制计算百分比。脱敏事件见 [计时证据](vad-gated-v2-1-timings.json)。

#### 本通审查

- 运行版本162387022e5d0530f84820c04a60fd8bd6ad9c73；上表78d08d7是采集电脑HEAD，仅增加验证文档/发布脚本，不是服务器运行版本。事件确认preflight_mode=vad-gated-v2、150ms、1次。
- 4轮非中断完整计时、1轮中断、另1条助手回复缺e2e，不计入均值；不足5轮完整计时，不补造样本。
- 5次提示、11条生成记录、2次取消、3个未调度handle；不能据此计算采用率或费用。
- 未记录voice.error，但最终participant_disconnected，无ending/farewell_played事件。最后助手已说出收尾话语却未触发结束工具；结束工具行为未通过验收，不能声称主动挂断成功。参与者断开具体原因未知。
- 第一轮总等待3.513秒与所列阶段加和有额外差值，可能涉及开场调度/队列；需独立排查，不能直接当成网络时延。
- 相比v1第一通2.378秒，本通3.601秒，未改善；话题、ASR等待不同，不能据此推算代码造成的回归比例。按原计划同配置测第2通。


<a id="vad-gated-v2-2"></a>

## 原记录：vad-gated-v2-2.md

来源：`docs/performance/vad-gated-v2-2.md`。

### 电话时延测试：vad-gated-v2

单位：秒。终点为 Agent 输出，不代表接听手机实际听音；未测手机网络延迟。

#### 第 2 通

会话：946cd6cf-f2cb-4c2e-a50e-cdd53671c4c2；结束原因：farewell_played；消息数：12。

提前生成已启用；稳定中间识别提示 5 次；模型生成记录 9 次，其中取消 1 次。生成完成不等于候选被采用或实际播放；这些计数不是计费 token 数。

本轮阶段存在重叠，统一不计算加和占比。SDK 转录延迟可能受预识别提示影响，不能直接当作供应商 FINAL 延迟；真实 FINAL 时间另存 asr_final 事件。

代码记录：78d08d7a4eea093db8d61d659c91289f2b83907b；模板：free-chat-v1；TTS：DashScope/Qwen / qwen-audio-3.1-tts-flash / longanhuan_v3.1 / duplex-v1。

|轮次|总等待|ASR最终转录（重叠）|收尾/占比|首字/占比|首字后切句/占比|合成首音频/占比|其他调度/占比|中断|
|---|---|---|---|---|---|---|---|---|
|1|3.208|1.050|1.051|0.408|0.052|0.592|重叠或缺测，不计算占比|False|
|2|1.861|0.655|0.655|0.646|0.061|0.490|重叠或缺测，不计算占比|True|
|3|2.659|1.211|1.212|0.819|0.120|0.481|重叠或缺测，不计算占比|False|
|4|3.060|1.763|1.767|0.601|0.172|0.518|重叠或缺测，不计算占比|False|
|5|2.351|1.074|1.074|0.651|0.058|0.560|重叠或缺测，不计算占比|False|
|6|N/A（开场或未测）|—|—|—|—|—|—|False|

非中断有效计时轮次 4；均值 2.820；中位数 2.860；最大 3.208。

##### 模型开始至首音频（避免切句/TTS计时迁移造成误读）

|助手轮次|首段送TTS＋TTS首音频（秒）|中断|
|---|---|---|
|1|1.053|False|
|2|1.197|True|
|3|1.420|False|
|4|1.292|False|
|5|1.269|False|
|6|N/A|False|

人工听感：接听方反馈“时延好像也不低”及“自己不会自动挂断电话”；具体对应哪通、是否手动挂断待确认。ASR 最终转录与轮次收尾重叠，原始数据单独保留，不重复相加。

##### 真实 FINAL 与用户停说时间核对

按同一服务器时钟匹配停说后4秒内唯一 FINAL；多候选或缺测记N/A。提示长度差异仅用于定位，不能据此推算采用率。

|用户轮次|停说至真实 FINAL|本轮提示数|末提示字符数|FINAL字符数|
|---|---|---|---|---|
|1|1.046|0|—|2|
|2|0.651|1|70|72|
|3|1.207|1|110|112|
|4|1.759|1|23|24|
|5|1.070|1|47|51|
|6|2.016|1|30|34|

完成的 speech handle 中 2 个没有进入播放调度；scheduled=true 也不代表手机已听到完整回复。

#### 比较限制

每阶段至少两通有效电话才进入下一阶段。失败拨号单列；不补造数据。提前生成可能与收尾重叠，负残差不当成负耗时或强制计算百分比。脱敏事件见 [计时证据](vad-gated-v2-2-timings.json)。

#### 本通审查

- 服务器运行1623870；采集电脑HEAD78d08d7仅含后续文档/发布脚本。确认vad-gated-v2已启用。
- 4轮完整计时、1轮中断，未达到5轮完整样本；两通已完成，不自动追加。
- 5次提示、9次生成记录、1次取消、2个未调度handle，不直接等于采用率或费用。无voice.error。
- 结束语播放事件04:58:40.995 UTC，电话channel_closed事件04:58:44.905 UTC，约3.9秒后服务器电话通道关闭。但用户反馈未自动挂断，手机端状态与手动挂断时间未核实，不判定挂断验收通过。采集session快照仍为phone_state=connected，而随后events已有ended，说明快照与事件读取存在时间差。
- 本通2.820秒相比v1第二通2.855秒接近，没有足够证据认定自然流畅。第一通3.601秒、第二通2.820秒，整体未达体验目标。


<a id="debugging-retrospective"></a>

## 原记录：DEBUGGING_RETROSPECTIVE.md

来源：`docs/DEBUGGING_RETROSPECTIVE.md`。

### 调试复盘：从浏览器语音到 SIM AI 电话

整理日期：2026-11-03。对应稳定基线：`v1.0.0`。

本文记录本次调试的关键证据、决策和验证结果，不是所有历史日志的完整归档。未保留原始诊断证据的地方明确标为“根因未确认”，不根据报错文字补造结论。日常操作见 [故障排查手册](HISTORY_PIPELINE.md#troubleshooting)。

#### 1. 最终跑通的链路

```text
浏览器 ── WebRTC ─────────────────────────────┐
                                            ↕
接听手机 ↔ SIM 拨号手机 ↔ Asterisk ↔ LiveKit SIP ↔ 自建 LiveKit
                                            ↕
                                  千问流式 ASR → DeepSeek → 千问 TTS
```

实际部署与端口以 [自建说明](../../current/OPERATIONS.md)、[SIM 桥接说明](../../current/OPERATIONS.md) 为准。USB 是调试和配置通道，不是电话音频传输通道。

#### 2. 调试阶段与决策

| 阶段 | 现象 / 需求 | 处理与结果 |
| --- | --- | --- |
| 早期模拟语音 | 422、Base64 解码失败、音频源无效 | 用户要求淘汰模拟前端，迁移 LiveKit；不再沿用旧音频 URL 回复方案 |
| 浏览器识别拆分 | 一直聆听、无法确认输入是否有效 | 增加音量检查和录音识别模式，将录音、ASR 与实时通话分开验证 |
| 千问接入 | 识别无文字、400、TTS 凭据问题 | 增加音频指标与错误分类，独立测试 TTS；最终采用千问 ASR/TTS |
| 实时化 | 手动录音能识别，希望自然对话 | 使用持续 WebSocket ASR、VAD、流式 LLM、分句 TTS |
| 媒体服务迁移 | Cloud 区域请求超时、连接失败 | 迁移腾讯云自建 LiveKit，验证浏览器 RTP 和合成语音往返 |
| SIM 音频验证 | 接通电话但无声 | 先用 Asterisk 回声隔离 AI；修复 RTP 网络问题，验证双向音频 |
| AI 电话桥接 | 回声已通，希望接入 AI | 部署本机 LiveKit SIP、受限 trunk、自动 Agent dispatch，再做真实电话测试 |

#### 3. 关键问题记录

##### 3.1 旧模拟页面：422、atob 与无效音频源

- **现象**：旧 `/api/conversation` 返回 422；浏览器出现 `atob` 编码错误、`no supported source`、语音回复地址无效。
- **证据边界**：存在历史报错记录，但本文没有足够原始请求、响应和旧代码证据，不能确认每一次报错的唯一根因。
- **处理**：按用户要求删除模拟语音前端，改为 LiveKit 音频轨道；不再依赖旧接口和临时回复地址。
- **教训**：旧接口的 422 与当前 `/api/transcribe` 的 422 不是同一个故障。先确认 URL、版本和响应体，再判断原因。

##### 3.2 ASR 无有效文字，不等于 Key 失效

- **现象**：录音识别返回空文本或千问无语音文字错误；用户后来更换耳机并确认能够识别。
- **已做改进**：服务端 FFmpeg 标准化为 16 kHz 单声道 WAV；记录录音大小、音频指标、上游请求编号；区分近静音和“有信号但无识别文字”；增加入房音量检查。
- **不能断言**：不能仅凭换耳机后成功，就认定所有历史失败都由耳机造成；也不能把有音量当作有清晰人声。
- **验证**：录音模式识别成功后，再验证实时模式。`ASR_MODE` 控制实时 Agent 的适配器，不控制录音接口。

##### 3.3 百炼 TTS：Key 与 workspace 不匹配

- **证据**：候选 Key 调用返回 400，错误明确要求 `X-DashScope-WorkSpace` 与该 Key 绑定的业务空间匹配。
- **已确认原因**：此次候选凭据与 workspace 组合不匹配。不是“所有千问 TTS 均不可用”，也不能归因于浏览器音量。
- **处理**：按用户要求继续使用原来可用的 Key；保留独立 TTS Key/workspace 配置入口。
- **验证**：独立 TTS 脚本生成约 7.33 秒、有效非静音 PCM WAV；之后在实时链路和 SIM AI 通话中验证回复音频。
- **教训**：先单测供应商，再查 LiveKit 轨道和播放设备；不要一次同时修改 Key、模型、音色与网络。

##### 3.4 Cloud 超时与连接生命周期

- **现象**：Cloud `settings/regions` 请求超时，出现 `cannot negotiate on closed engine`；还出现过 `Client initiated disconnect`。
- **证据边界**：Cloud 访问超时已观察到，但未证明是所有地区均不可用或某一种运营商故障。`CLIENT_INITIATED` 也可由正常挂断产生，不天然代表异常。
- **处理**：前端显式管理 Room 生命周期、连接超时、取消和麦克风初始化；迁移到腾讯云自建 LiveKit。
- **验证**：HTTPS/WebSocket 入口正常；浏览器媒体连接至腾讯云 UDP 5053，实际收发数据；合成语音测试两轮识别、回复及打断通过。
- **剩余限制**：未部署 TURN/TLS，限制媒体端口的网络仍需额外验证。

##### 3.5 SIM 接通无声：信令通，但 RTP 不通

- **关键证据**：故障时手机捕获到非静音信号，发送约 1,797 包但接收为 0；服务器接收为 0，并向私网地址发送提示音，无法通过入站 RTP 学到公网媒体地址。
- **原因与处理**：结合防火墙状态和修复后的结果，确认当次 RTP 网络放行问题；开放 Asterisk 对应 UDP 10000–10019。SIP TCP 5054 和 LiveKit UDP 5053 不能代替这个端口范围。
- **验证**：回声测试中双方有包、非静音，采样期间无丢包；用户确认接听端能听到提示音和自己的回声。
- **教训**：SIP 注册、电话接通、`audioReady=true` 都不等于真实双向声音成功。

##### 3.6 换卡后槽位不一致

- **证据**：手机报告唯一有效 SIM 为 `1:中国广电(sub3)`，但旧 `default_sim` 与 `X-VSA-SIMSLOT` 为 `0`。
- **处理**：默认 SIM 与 Asterisk 头同步设为逻辑槽位 `1`（界面上的 SIM 2）；同步接听号码白名单和拨号目标。
- **验证**：网关状态、服务器拨号计划一致，之后真实电话接通。
- **教训**：实际 SIM 号码以用户提供和实体卡为准，不能通过 SIP Caller ID 设置成任意号码；换卡后必须重新检查槽位。

##### 3.7 SIP 桥部署与音频测试夹具

- **镜像网络**：直连 Docker Hub 拉取超时；改用腾讯镜像源获得 LiveKit SIP 1.22.0，部署固定镜像 digest，避免后续随 `latest` 漂移。没有关闭 TLS 验证。
- **路由**：SIP 桥只监听本机 127.0.0.1:5060；Asterisk 使用独立 127.0.0.1:5062 传输。trunk 限制本机来源及目标 9000，dispatch 为每次通话建立独立房间并启动指定 Agent。
- **测试夹具问题**：Asterisk 报 `File custom/persona-sip-test does not exist`。`core show settings` 显示该发行版 Data directory 为 `/usr/share/asterisk`，此前音频放到了 `/var/lib/asterisk/sounds`。
- **修复**：将 8 kHz 单声道 WAV 安装到实际声音目录后，夹具语音被正确识别，AI 返回相关回复。
- **观察脚本问题**：初版错误使用 AudioStream 上下文管理方式，任务异常未显式抛出，导致输出零帧，不能据此判定真实链路无声。改为显式创建/关闭流并传播任务异常；最终真实电话观察获得双向非零音频。

##### 3.8 模型答复过时，但音频链路正常

- **证据**：真实测试时用户询问最新手机，模型将旧型号当作最新型号回答。
- **原因**：未接入实时搜索；模型已有知识不能作为实时事实。
- **处理**：提示词要求时效性问题明确说明无法实时核实。
- **限制**：该调整不能保证消除幻觉；需要准确实时信息时应新增检索能力并验证，不应更换 ASR 来解决知识问题。

#### 4. 最终验收与未验证范围

2026-11-03 实际完成：

- 浏览器实时语音往返与合成语音两轮测试。
- SIM 回声测试，接听人确认听到提示音与回声。
- 服务器 SIP 夹具输入、ASR、LLM、返回音频。
- 授权 SIM AI 电话，连续两轮用户提问被识别并得到回答；观察窗口双方各约 4,500 音频帧，峰值分别约 28,123 和 26,956；RTP 采样统计丢包为 0。
- 用户随后确认当前体验良好；代码与 README 已提交，`v1.0.0` 源码基线的自动部署成功。

以上不等于完成并发、长时间运行、全部网络、手机重启恢复和所有安卓机型的可靠性验收。帧数、峰值和丢包统计也不代替延迟、音质与插话听感评估。

#### 5. 后续复盘模板

新增记录应包含：时间/时区、代码版本、设备与网络、受影响链路、复现步骤、脱敏日志/请求编号、已确认与未确认事项、最小修改、修改后的验证结果、未解决风险。

不要提交 Key、密码、访问令牌或原始录音；涉及通话文本应先确认授权并脱敏。先留证再修改，每次尽量只改变一个变量。


<a id="troubleshooting"></a>

## 原记录：TROUBLESHOOTING.md

来源：`docs/TROUBLESHOOTING.md`。

### 故障排查手册

适用：`v1.0.0` 自建 LiveKit + 千问语音 + Asterisk / 安卓 SIM 网关。整理日期：2026-11-03。历史原因见 [调试复盘](HISTORY_PIPELINE.md#debugging-retrospective)。

#### 0. 操作边界

- **只读检查**：状态、近期日志、端口和拨号计划；本手册默认先执行这些。
- **测试调用**：TTS/实时测试消耗 API 额度；观察脚本可能输出对话文本，只在授权测试中运行。
- **变更操作**：重启、配置、发布会影响服务，必须先检查活动通话与网页房间；Asterisk 无通道不代表浏览器无人使用。
- **真实拨号**：需要确认号码、SIM、接听人可用且已同意；可能产生话费。不要把拨号命令当健康检查循环执行。

不执行全量环境变量输出、不直接展示 `.env` 或 SIP 密码文件。日志对外发送前脱敏。不要通过关闭 TLS 验证、全开放防火墙或反复更换 Key“碰运气”。

#### 1. 先选故障层

```text
页面/API 不正常 → Web、访问码、反向代理
房间进不去     → 令牌、LiveKit 信令、生命周期
能进房无识别   → 输入音量 → 音频轨道 → Agent → ASR
有文字无声音   → TTS 单测 → 返回音频 → 浏览器播放/电话 RTP
电话未接通     → SIM、网关注册、白名单、拨号计划
电话接通无声   → 手机 ↔ Asterisk 回声 → Asterisk ↔ SIP 桥 → Agent
能说但答错     → LLM/知识/提示词，不先改音频网络
```

#### 2. 服务器基础检查（只读）

先登录部署服务器，在项目目录执行：

```bash
cd /home/ubuntu/Project/persona-voice
date -Is
sudo systemctl is-active persona-voice-web persona-voice-agent persona-livekit persona-livekit-sip asterisk redis-server caddy
curl --fail --show-error --max-time 10 https://phone.hehaizhao.site/api/token
curl --fail --show-error --max-time 10 https://phone.hehaizhao.site/livekit/
sudo asterisk -rx 'core show channels concise'
sudo asterisk -rx 'pjsip show contacts'
```

正常：服务均 `active`，token GET 返回健康 JSON，LiveKit 返回 `OK`。无电话时通道列表为空。`k60-test` 应 `Avail`；本机 `livekit-local` 未启用 qualify，显示 `NonQual` 不等于失联。

失败时先看对应服务日志，不立即全部重启：

```bash
sudo journalctl -u persona-voice-web --since '10 minutes ago' -n 120 --no-pager
sudo journalctl -u persona-voice-agent --since '10 minutes ago' -n 120 --no-pager
sudo journalctl -u persona-livekit --since '10 minutes ago' -n 120 --no-pager
sudo journalctl -u persona-livekit-sip --since '10 minutes ago' -n 120 --no-pager
```

健康检查不验证模型权限、麦克风或真实音频；`active` 只表示进程运行。

#### 3. 401 / 422 / 502：先看哪个接口

| 请求或错误 | 解释 | 下一步 |
| --- | --- | --- |
| `POST /api/token` 401 | 网页访问码不匹配 | 重新输入正确访问码；管理员核对服务器配置，不把 LiveKit Secret 填到访问码框 |
| `/api/transcribe` 401 | 录音请求的访问码验证失败 | 结束会话后重新输入访问码；检查前端请求是否带 `x-voice-access-code`，不要分享该头的值 |
| `/api/transcribe` 422 | 当前接口可能是无有效文字 | 查看 JSON 的 code、requestId、metrics；不是笼统的“API Key 错误” |
| `/api/transcribe` 502 | 上游请求失败、解析或超时 | 匹配 web 日志的 `qwen_asr_failure`、请求编号和上游状态 |
| 上游 401 / 403 | 供应商凭据或权限 | 核对 Key、业务空间、地域及模型权限 |
| 上游 400 | 请求参数、音频或 workspace 等问题 | 根据供应商具体 code/message 判断，不能只看 HTTP 数字 |
| 429 | 本地或供应商限流 | 区分来源；按提示等待，核对限额，不密集重试 |
| 旧 `/api/conversation` 422 / 404 | 旧架构接口 | 检查是否打开旧页面、缓存或部署版本，不恢复旧模拟接口 |

浏览器 Network 面板只记录 URL、状态、脱敏响应和时间；不要复制包含访问码、token 或录音请求体的完整 curl。

#### 4. 一直聆听 / 录音无文字

1. 入房前选择实际麦克风，对着它说完整句子，确认音量条随人声变化；允许浏览器麦克风权限。
2. 用录音模式录 3–5 秒，试听是否有人声。只有音量变化可能只是底噪。
3. 录音正常但没有文本：看 web 日志与请求编号。`NO_SPEECH` 且 `peakDb < -55` 表明服务器收到的信号接近静音；有信号仍无字则查人声清晰度、编码与上游返回。
4. 录音可以识别但实时失败：确认已切回实时模式、麦克风发布成功，Agent 加入同一房间；检查 `RoomIO linked to participant` 和 `qwen_streaming_connected`。
5. 已建立 ASR 连接仍无识别：核对上行轨道实际音频、Agent 收到的输入和供应商超时。ASR “connected” 不是识别成功证据。

成功标准：已说的完整句子成为正确文本，并得到相关回复。不要仅以“进入 listening 状态”验收。

#### 5. 有文字回复，但没有声音

##### 5.1 先隔离 TTS（消耗模型额度）

在有正确 `.env` 的项目根目录运行：

```bash
.venv-agent/bin/python scripts/check-tts.py
```

正常：输出 `ok: true`，生成 `BigApple输出/tts-check.wav`，存在非零时长与有效峰值。试听文件确认内容正常。文件有效不代表浏览器或电话一定能听到。

失败时：按输出的 HTTP 状态与 provider_error 排查。workspace 不匹配需更正配套凭据；如果单独设置 TTS Key，应同时核对 `DASHSCOPE_TTS_WORKSPACE`。当前支持独立 TTS 凭据，无需连带更换已工作的 ASR Key。

##### 5.2 TTS 正常，再查输出链路

- 浏览器：点击“测试扬声器 / 耳机”；出现“点击开启助手声音”时主动解锁播放。检查系统输出设备、标签页静音、媒体音量及返回音频轨道。
- 电话：看第 8 节双段 RTP 和回声测试。不要把浏览器 autoplay 问题套用到电话。
- 没有回复文本：先查 LLM 是否返回，不要直接归为 TTS。

成功标准：用户实际听到与回复文本一致的声音；不能只依据服务器有文件。

#### 6. LiveKit 超时 / closed engine / disconnect

1. 确认当前 URL 为自建 `/livekit` 入口，而非旧 Cloud 项目。前后端凭据和 `LIVEKIT_AGENT_NAME` 要匹配。
2. 基础检查失败：查 Caddy 和 LiveKit；HTTPS 正常但无媒体，查 TCP 5052、UDP 5053 及客户端网络。
3. `cannot negotiate on closed engine`：记录连接/退出/重试时序。避免在旧 Room 已关闭后继续开启麦克风；先完整退出再重进，不在卡住的页面反复连点。
4. `CLIENT_INITIATED`：与用户挂断时间对应时可属正常；如果发生在主动说话过程中，继续核查前端状态、房间事件和服务重启时间。
5. 当前没有 TURN/TLS，受限网络问题可能需要增设中继；不可仅凭 HTTPS 可访问认定媒体也通。

成功标准：房间连通、双方轨道有收发、实际语音往返成功。

#### 7. 手机无法拨出 / SIP 未注册

在连接安卓 USB 的电脑执行（不是在云服务器执行）：

```bash
adb devices
adb shell am broadcast -n io.github.sparkcyf.voicesipagent/io.github.sparkcyf.voicesipagent.app.AdbControlReceiver --es op status
```

正常预期：设备 `device`，网关 `ready=true`，`sip=ready`，`shizuku=CONNECTED`，当前 SIM 与 `default_sim` 一致。未授权应在手机确认 USB 调试；设备不在线先查线缆/连接。多个设备时使用 `adb -s <SERIAL>` 指定目标。

手机重启后要重新核对 Shizuku、权限和网关状态，不能假设系统会全部自动恢复。`audioReady=true` 只说明接口检查就绪。

服务器核对：

```bash
sudo asterisk -rx 'pjsip show contacts'
sudo asterisk -rx 'dialplan show test-headers'
sudo asterisk -rx 'dialplan show sim-ai-outbound'
```

换卡后确认：实体卡、网关默认槽位、`X-VSA-SIMSLOT`、允许拨号号码与实际测试目标一致。界面的 SIM 2 对应逻辑槽位 1。修改号码不能只改某一个拨号字符串；参照运维说明同步受限目标与网关白名单，不扩大成任意号码。

#### 8. 电话接通，但单向 / 双向无声

在通话进行中执行只读检查：

```bash
sudo asterisk -rx 'pjsip show channelstats'
sudo asterisk -rx 'rtp show settings'
sudo asterisk -rx 'core show channels concise'
```

AI 电话正常应有 `k60-test` 和 `livekit-local` 两条媒体腿，Receive/Transmit 随音频传输增加。播放夹具或静音等待时，某方向暂时不增长未必异常；在主动说话、AI 回答时分别观察。

| 观察 | 优先定位 |
| --- | --- |
| 手机有采集信号，服务器 `k60-test` 收包为 0 | 安卓→服务器 RTP、防火墙、NAT、网络 |
| 服务器发包但手机接收为 0 | 返回 RTP 目标地址、UDP 放行和手机网络 |
| 回声双向正常，AI 电话无声 | `livekit-local`、SIP dispatch、Agent 与模型 |
| 两侧有包但用户听不到 | 包可能承载静音；查音频峰值、网关注入与实际输出 |
| 识别正确但回复无声音 | LLM/TTS 返回、SIP 下行音频与手机注入 |

手机日志（电脑侧，只读，输出分享前脱敏）：

```bash
adb logcat -d -t 300 -s VoiceSipAgent:V VsaPrivileged:V VsaTap:V
```

结合 `down/up`、峰值、包数和 `backendFailures` 判断，避免只看一个 ready 标志。Asterisk 的 Receive/Transmit 是以服务器为视角。

防火墙应核对 Asterisk UDP 10000–10019；LiveKit UDP 5053 是另一条链路。不要简单把全部 UDP 对公网放开。

需要回声或真实 AI 重测时，先征得接听人同意，按 [SIM AI 操作说明](../../current/OPERATIONS.md) 执行一次受限拨号。最终让接听人明确反馈提示音、自己的回声或 AI 回复，不能用“电话接通”替代验收。

#### 9. Asterisk ↔ LiveKit SIP ↔ Agent 排查

```bash
sudo systemctl is-active persona-livekit-sip
sudo ss -lntup | grep -E '5060|5062'
sudo asterisk -rx 'pjsip show endpoint livekit-local'
sudo asterisk -rx 'dialplan show livekit-ai'
sudo journalctl -u persona-livekit-sip --since '10 minutes ago' -n 100 --no-pager
```

预期：桥监听本机 5060，Asterisk 本机 UDP 5062；SIP 日志出现加入 `sim-ai-` 房间，Agent 日志收到 job 并绑定 SIP participant。

- 未进房：查本机 SIP 服务、trunk 来源限制、目标 9000 与 dispatch。
- 已进房无 Agent：检查指定 agent name、工作进程注册与 dispatch 配置。
- Agent 已加入无识别：检查 SIP 上行音频、ASR。
- 没有真实手机时，可做服务器夹具测试，但它不能验证蜂窝音频。

夹具文件找不到时：

```bash
sudo asterisk -rx 'core show settings'
ls -l /usr/share/asterisk/sounds/custom/persona-sip-test.wav
```

当前发行版 Data directory 是 `/usr/share/asterisk`；音频须为适合 Asterisk 的 8 kHz 单声道 PCM WAV。不要假设其他发行版目录也一样。

观察脚本输出零帧时还应确认观察任务是否报错、是否加入了正确的活跃测试房间。监控工具自身失败不能证明业务链路无声。

#### 10. 变更与恢复的最小规则

1. 记录时间、故障现象、接口、房间或请求编号和当前版本。
2. 先执行只读检查，确认故障层；保留必要脱敏证据。
3. 确认无人正在进行电话或网页会话，再修改对应配置或重启单个受影响服务。
4. 修改前保留受保护的配置副本；不把含凭据的备份提交到 GitHub。
5. 修改后重复最小复现，再做完整往返测试。不要只看到服务 active 就宣布修好。

push `main` 会触发部署并重启 Web/Agent，可能影响通话。系统基础设施不随普通 push 自动重建；源码标签不是服务器配置和 Redis 的备份。不要把配置脚本当日常只读诊断命令。

#### 11. 故障记录模板

```text
发生时间（含时区）：
版本 / 最近部署：
设备、SIM 槽位与网络（号码脱敏）：
现象、影响范围、复现步骤：
接口状态 / 请求编号 / 房间（脱敏）：
检查命令与关键结果：
已确认事实：
尚未确认的假设：
本次唯一或最小变更：
恢复验证（文字、音频、用户听感）：
遗留风险 / 下一步：
```

无法定位时优先收集这份记录，不直接公开 `.env`、完整抓包、通话录音或全部日志。


<a id="consultation-workspace"></a>

## 历史运维记录：CONSULTATION_WORKSPACE.md

以下只保留原始版本证据；当前操作统一见 [运维手册](../../current/OPERATIONS.md)。

### 公网咨询工作台

入口：https://phone.hehaizhao.site/consult

#### 当前使用流程

1. 使用独立工作台管理员密码登录（有效期 12 小时），不是旧语音访问码。
2. 填写咨询标题，选择「网页实时语音」或「文字咨询」，确认文字保存说明。语音模式创建后点击「连接麦克风并开始」，允许浏览器麦克风权限。
3. DeepSeek 根据真实输入逐轮生成回复；每轮通常问一个主要问题。支持跳过、拒答和结束。左右气泡展示原话，右侧为带原文依据的结构化摘要。
4. 点击结束按钮或在对话中要求结束，AI 生成结束语，自动进入归档页生成简报。模型请求失败可重试；原转录仍保留。
5. 分别下载报告和完整转录两个 Markdown 文件。时长按会话创建至结束计算，可能包含连接和等待时间，不是运营商计费时长。

语音模式使用真实千问流式 ASR → DeepSeek → 千问 TTS，支持停顿接话与插话打断。实时字幕临时显示，双方最终转录每 1.5 秒同步到持久化聊天气泡。网页端需手动连接麦克风；关闭页面会断开语音。当前为单一业务管理员工作台，尚无知识库检索或多租户隔离。

点击结束或口头要求结束时，由模型生成结束语，等待播放完成再关闭房间和归档。播放失败会单独留痕，不标记为正常播放。语音会话最长约 15 分钟，当前 SIM 电话线路另有 180 秒硬限制，硬超时或主动挂断不能保证结束语完整播放。异常时可强制退出，转录仍保留。

#### 填写千问 ASR / TTS Key

登录 → **语音配置 · 填写 Key** → 填写北京业务空间 ID 和共用 API Key → 保存共用 Key。

- 业务空间留空：使用阿里云官方默认入口 `https://dashscope.aliyuncs.com/api/v1`。如果明确使用北京独立业务空间，填写其 `llm-...` ID，必须与 Key 匹配。不能把别人的 Key 直接配到原来的 `llm-w115702gcv6zwvwy`。
- TTS：点击「合成测试语音」，服务器合成固定测试句，返回 WAV 后点击播放器试听。
- ASR：选择 3–10 秒清晰人声文件（最多 5MB），点击「识别上传语音」。服务器转换为 16kHz 单声道 WAV 后请求录音 ASR。
- 模型分别是 `qwen-audio-3.1-asr-flash` 和 `qwen-audio-3.1-tts-flash`，TTS 音色 `longanhuan_v3.1`，输出 24kHz PCM 包装 WAV。
- 工作台语音和电话咨询开始时，Agent 从受服务凭据保护的后端接口读取已保存配置，不回退使用历史 `.env` Key；修改配置作用于下一次会话。旧版首页独立语音助手仍使用 `.env`。录音测试通过不等于实时链路通过；实时模型为 `qwen-audio-3.1-asr-flash-streaming`，需要另做真实连续对话验收。
- Key 经 HTTPS 提交、AES-256-GCM 加密后存 PostgreSQL，不回显。不要再把 Key 发在聊天、Git 或截图中。
- 不需要开放新公网端口；接口通过现有 HTTPS 443、登录 Cookie 和来源校验保护。

#### 公网拨号流程

登录 →「电话线路」→ 选择睡眠调研模板 → 填写接听号码及标题 → 确认拨号授权 → 检查通过后点击拨打并确认 → 自动进入实时对话 → 结束后进入报告。当前仅开放睡眠模板 v1，模型按真实回答生成内容。受访者在开场收到 AI 身份、转录用途说明并决定是否参与。

接听号码必须同时通过服务器精确白名单与手机网关允许名单。当前固定 SIM 2（逻辑槽位 1），网页不会修改卡槽或伪造主叫号码。基础检查包括私有控制台、Asterisk 联系人可达、线路空闲、Agent 进程、LiveKit API、已保存语音测试和 LLM 凭据；供应商实时权限、额度和音频质量仍以实际通话为准。

浏览器只能调用登录保护、来源校验及限流后的工作台接口。工作台访问本机 `127.0.0.1:5055` 私有控制台，控制台通过本机 AMI `127.0.0.1:5038` 发起呼叫；两者不经 Caddy 暴露。AMI 账号只拥有 originate 权限。最长电话约 180 秒。

一次点击生成一个 UUID，工作台单通活动电话约束与私有控制台 SQLite 去重共同防止重复拨号。网络超时不会自动换 ID 重拨，页面可重试同一请求或核对状态。UUID 经 Asterisk 继承变量、`X-Consultation-ID` SIP 头、LiveKit 参与者属性传给 Agent，转录和报告关联到原始咨询，而不是猜测最近一通电话。

普通结束会等 AI 结束语播放；「立即挂断」只操作该会话所属的电话通道，不保证结束语完整播放。关闭浏览器不会自动挂断手机电话。无人接听/取消等终止事件由私有控制台持续写回并归档；后台服务暂不可用时保留事件重试。拨号结果不明确时，先在当前会话核对状态，不要删除记录再重新拨号。

电话页和语音页下方的「运行诊断 · 管理员」显示当前阶段、最近异常、识别/模型/合成/停顿耗时及完整事件时间线。`voice.generated` 是模型生成文本，不代表全部播放；`voice.message` 保存最终识别或播放同步文字，带打断标记。事件可能包含健康信息，继续使用管理员登录限制访问。

#### 持久化和审计

PostgreSQL 保存会话、原始文字、模板版本、事实来源、报告、事件、凭据密文和登录会话。数据库仅本机监听。原始对话和模型的审计摘要可能包含健康信息，仅授权管理员可读。

结果页管理员折叠区可检查每轮动作、简短依据、来源消息 ID、模型调用耗时、token 用量、成功/失败、报告及导出事件。记录可解释的执行依据，不记录模型隐藏思维。未接入知识库，检索来源目前为空，不能据此声称有外部证据支持。

文字模式先保存用户消息再调用模型，请求 ID 防重复；每会话数据库租约避免同时生成，进程异常后最多等待 90 秒再重试。文字达到 12 轮或 30 分钟后，下次请求收尾。

语音模式将最终 ASR、与播放同步的助手文字、打断标记、模型生成记录、时延和结束原因分别留痕。生成文本不等同于已播放转录。事件先落本地 `data/voice-outbox/`，后台异步写数据库，事件 UUID 防重复；写入失败重试，未确认文件留待下次 Agent 会话恢复。该机制不是独立常驻重放服务：长期没有新会话时，未发送事件不会自动恢复。实时轮次不额外生成结构化报告，结束后统一提取带原文依据的事实和简报，以降低对话延迟。

资料默认持续保留，当前没有自动过期策略。结果页删除会删除该会话、消息、报告及会话事件，保留一个删除审计标记；已下载文件不随之删除。开始正式业务前应制定保留期限及备份策略。

#### 部署与恢复

依赖：Node 22.22+、PostgreSQL、ffmpeg、现有 Agent Python 虚拟环境及 DashScope。

服务器首次准备 PostgreSQL 后，运行 `python3 scripts/setup-consultation.py`。脚本生成独立数据库角色、管理员密码和加密密钥，写入服务器 `.env`，不会覆盖 DeepSeek 或旧语音凭据。再次运行保留已有配置。管理员登录说明写入被 Git 忽略的 `BigApple输出/consultation-access.txt`，权限 600。

环境变量：`DEEPSEEK_API_KEY`、`CONSULTATION_DATABASE_URL`、`CONSULTATION_ADMIN_PASSWORD`、`CONSULTATION_ENCRYPTION_KEY`、`CONSULTATION_AGENT_SECRET`、`CONSULTATION_PUBLIC_ORIGIN`、`PERSONA_PROJECT_ROOT`；可选私有状态查询 `PHONE_CONSOLE_PASSWORD`。均不得使用 `NEXT_PUBLIC_` 前缀。升级旧部署时先重新运行配置脚本生成 Agent 服务凭据，再重启 Web 与 Agent。

服务端 LiveKit 房间管理默认走 `http://127.0.0.1:7880`，可用私有变量 `LIVEKIT_API_URL` 覆盖；浏览器仍使用 `LIVEKIT_URL` 的 WSS 地址。Node SDK 不保留 URL 路径前缀，不能用 `/livekit` 信令路径调用管理 API。

首次升级公网拨号时，在空闲状态执行 `sudo python3 scripts/setup-phone-console.py` 和 `.venv-agent/bin/python scripts/configure-sip-route.py`，安装 AMI 本机账号、持久化控制台及 SIP 头映射。控制台状态位于 `/var/lib/persona-phone-console/calls.sqlite3`，服务重启不丢失去重记录或未交付事件。该文件与 PostgreSQL 都应备份，不能在故障时直接清空以“解除忙线”。后续修改私有控制台代码还需要重新执行安装脚本；普通 Web/Agent 仍由 GitHub Actions 部署。

##### 手机恢复与稳定性边界

先检查 Shizuku 已连接、网关开启、SIM 2 可用、手机联网、自启动开启、省电策略无限制、后台联网允许。以服务器 Asterisk 的 `Avail` 为准，不能只看手机缓存的“registered”。

本次复现：原网关进程在后台无法及时响应 OPTIONS，随后联系人过期；应用仍显示注册成功。手机省电与后台联网原本已放开，自启动此前关闭，本次已开启。完整冷启动应用后，后台探测恢复。尚不能仅凭这些现象断定是某个系统权限或 SDK 内部缺陷。

空闲时接 USB 后可执行 `python3 scripts/gateway-check.py --cold-restart --interactive-ssh`。脚本先检查没有蜂窝通话，再保留配置完整重启网关，必要时尝试启动已有 Shizuku，最后核对服务器注册。正常使用不需要一直连 USB；设备重启后的 Shizuku 启动/解锁仍可能需要手机操作，不承诺安卓完全无人值守。

验收应分开记录：后台至少 6 分钟并跨过注册续期、断网后恢复、拔 USB 后真实电话、重启后恢复。没有执行的项不得写成通过。公网浏览器检查脚本 `scripts/validate-phone-workflow.cjs` 默认不拨号；显式 `--dial` 才会呼叫既定测试号码，并验证同一请求重试、会话关联和归档。

2026-11-04 新版验证记录：冷启动应用、开启自启动后，退到桌面 6 分钟持续 `Avail` 并跨过注册续期；公网登录、拨打前检查、错误 SIM 拒绝、桌面/手机布局检查通过。真实网页拨号会话 `ac8e48a3-33de-4a93-8cf4-84ccc741c724` 同一请求重复提交返回原会话，实际只产生一通电话；接听端未接通，响铃约 35 秒后自动取消，记录 `phone_not_connected`，空转录与报告正常归档。这次不能作为真实双向音频或拔线验收。

`scripts/validate-phone-bridge.py` 是服务器内部真实 SIP/LiveKit 联调，使用独立标记的技术验收会话，不拨打 SIM 手机。它验证自定义 SIP 头、Agent 会话关联、转录和归档；不能替代真实接听测试。

内部桥接会话 `118a1124-3cba-472a-b2f7-b7da70be4c68` 已准确关联至 `sim-ai-_1000_WmxeYJLZWiur`，保存 3 条消息，结束及报告成功。拔 USB、断网重连、整机重启恢复仍待独立验收，不能把短时后台测试推广为长期无人值守保证。

现有 GitHub Actions 在 main 推送后构建并部署。数据库位于 PostgreSQL 数据目录，部署同步不会删除它；`.env`、`BigApple输出/` 不参与发布覆盖。应把 PostgreSQL 备份和 `.env` 中加密密钥分别保存到受控位置。丢失加密密钥后需重新填写语音 Key，单独恢复数据库无法解密原 Key。此版本尚未配置自动异地备份。

#### 常见排查

| 现象 | 检查与处理 |
| --- | --- |
| 未登录返回 401 | 正常访问控制，进入 /consult 登录；不要用旧语音访问码 |
| 请求 403 | 检查公网域名与 `CONSULTATION_PUBLIC_ORIGIN`、Origin 和 X-Consultation 标头 |
| 页面 503 | 检查 web 服务、PostgreSQL 服务和数据库环境配置；不要把完整环境输出贴入日志 |
| DeepSeek 401/402/429 或超时 | 核对服务端 Key/额度/限流/出口；本次用户消息已保存，同一输入重试不会重复插入 |
| 会话正在处理 409 | 等待当前请求完成；异常退出后租约最长 90 秒，可刷新再试 |
| 报告失败 | 转录仍在，点击重新生成报告；不要为修复报告而删除会话 |
| 千问尚未配置 | 在语音配置保存新 Key，不会回退使用历史泄露 Key |
| 千问 401/403 | 核对 Key 与北京业务空间、模型权限 |
| TTS 报 workspace must match / ASR Endpoint.AccessDenied | Key 不匹配指定空间；向提供者确认正确空间，或在支持官方默认入口时将空间留空后分别测试，不能据此直接判定 Key 已失效 |
| ASR 无文字 | 先本地试听文件，检查是否有清晰人声；文件有波形不一定有人声 |
| TTS 无音频 | 核对模型权限、额度、Python DashScope 环境及出口，成功后手动点播放器 |
| 线路状态不可用 | 检查本机 5055 服务及私有状态凭据，不需要把 5055 暴露公网 |

文字咨询不是医疗诊断。风险提醒和报告由模型生成，应结合转录核对；无可用语音 Key 时不得把配置页面上线描述成语音链路已验收。

#### 实时语音验收（2026-11-04）

公网浏览器通过 WebRTC 发送已知中文语音，真实调用流式 ASR、DeepSeek 和 TTS，完成两次输入、一次插话打断、按钮结束、结束语播放后关闭、报告生成及双 Markdown 导出。验收会话 `6fc88941-da1a-4f7d-91aa-8c114588d64e` 保存 6 条消息和 88 条事件，结束原因为 `farewell_played`。测试输入由系统语音合成，并非人工麦克风，验收脚本为 `scripts/validate-live-voice.cjs`，会真实消耗模型额度。

同日真实 SIM 电话测试会话 `db765018-fde3-42b3-94e5-859aa2ca0e87`：约 2 分 6 秒，保存 21 条双方消息、3 条被打断回答、237 条事件；接受真实口述信息后，受访者要求停止，结束语播放完成后归档，报告生成成功。服务器确认通话已挂断；手机 RTP 收发及 ASR 均有真实数据。实际听感仍需受访者评价，不能仅凭服务器日志判定音质优良。

测试前曾出现手机显示注册成功、服务器无联系人；重启手机 SIP 后恢复且完成通话，但长时间待机的掉线原因尚未定位，不能声称无人值守稳定性通过。拨号前以 Asterisk 联系人 `Avail` 和空闲通道为准。当前使用 SIM 2（逻辑槽位 1），号码仅作为精确白名单加入；不要改为任意号码通配。

可运行 `node scripts/export-consultation.cjs <会话UUID>`，从受保护工作台导出报告、转录和不含原文的验收摘要到项目 `BigApple输出/`。脚本读取本地受保护管理员凭据，不打印密码；导出文件包含个人信息，应限制访问。

手工覆盖 `.next` 曾造成旧页面缓存与新接口并存。部署应完整替换构建目录或使用现有 CI 的 `rsync --delete`，不能仅覆盖部分文件。生产数据库、`.env`、`data/` 不得随构建删除。

#### 本轮验收记录（2026-11-04）

已在公网调用真实 DeepSeek，用明确标注的虚构睡眠资料完成开场、信息提取、重复请求去重、结束语、报告生成和双 Markdown 下载；会话编号 `446386e1-1f81-4ae3-93c3-b793680e8f03`。未登录访问、缺少来源校验、无效 Key、未配置语音的调用、结束后继续发送均按预期拒绝。浏览器登录、配置页、390px 手机布局和禁用拨号通过检查。

首次收尾测试曾收到非 JSON 模型内容。修复为单一系统约束、JSON 形式的历史助手回复及明确的结束控制消息，同时验证返回完成状态并记录脱敏格式诊断。复测通过；这不是对模型永不出错的保证，后续异常仍可重试并保留原文字。

脚本 `scripts/validate-consultation.py --live` 会创建标记为验收用途的咨询并真实调用模型、消耗额度。浏览器验收脚本需要 Playwright（可用 `PLAYWRIGHT_MODULE` 指向已有模块）。当前无新千问 Key，故未验证实际 ASR/TTS 成功，也未拨打电话。

后续语音排查：提供的新 Key 在原指定空间返回 TTS workspace mismatch 和 ASR 403；改用官方默认入口后，直接调用 TTS 已返回 PCM，录音 ASR 返回 200 并准确识别测试句。因此增加空业务空间的默认入口选项。`scripts/validate-qwen-services.py` 在服务器读取私有环境配置，经工作台接口保存加密配置并分别测试 ASR/TTS，结果写入被 Git 忽略的 `BigApple输出/qwen-validation/`，不输出 Key。测试音频为操作系统合成的已知中文句子，不是麦克风实录，不能代表手机、麦克风或实时通话已经验收。


<a id="phone-gateway-operations"></a>

## 历史运维记录：PHONE_GATEWAY_OPERATIONS.md

以下只保留原始版本证据；当前操作统一见 [运维手册](../../current/OPERATIONS.md)。

### 专用手机电话网关：日常启动、恢复与验收

#### 目前已经具备什么

云端 AI Agent、LiveKit、SIP 桥、Asterisk 和私有电话控制台均作为常驻服务运行。日常拨号不需要人工重新启动 AI Agent。控制台监听服务器 `127.0.0.1:5055`，不配置 Caddy 路由、不对公网监听，通过 SSH 本地转发访问。

控制台支持：实时查询注册/线路状态、只从允许名单选择号码、单通电话互斥、重复提交保护、挂断本控制台发起的电话。不是全功能 PBX 管理界面；不会挂断其他来源的通话。

当前接听目标为 15820242347，拨号 SIM 用户提供号码为 19221659824，当前配置 SIM 2（逻辑槽位 1）。实际主叫号码由实体卡决定。网页仅显示注册状态，不能远程证明 Shizuku、蜂窝音频或 ASR 一定正常。

##### 左右对话内容

控制台的“实时对话”区显示接听人（左）和 AI 小禾（右），每句话确认后更新，不是逐字流式字幕。由 Agent 会话事件提供内容，AI 被打断时标记“已打断”。文字出现不证明接听人实际听到了声音。

仅显示最近的 `sim-ai-` 电话房间，不显示普通浏览器会话。文字临时保存于服务器 `/run/persona-phone-transcripts`（ubuntu 写、asterisk 读），不写入应用日志或 Git，不保存音频。30 分钟无更新后接口不再展示；文件由 systemd-tmpfiles 定期清理或服务器重启清除，并非精确 30 分钟物理擦除。旧通话没有追溯补录。使用前应告知接听人存在实时文字转写。

2026-11-03 本次新增验证：事件记录/去重/关闭状态单元测试通过；左右气泡使用明确标注的界面演示数据验证。真实服务器测试被百炼 ASR 的 401 `InvalidApiKey / API-key is blocked.` 阻止，新面板的真实完整对话尚未验收。此错误属于供应商凭据状态，不能靠重插 USB 修复。

#### 日常使用（macOS）

1. 拨号手机保持联网、Voice SIP Agent 正常、Shizuku 已授权；不要把 USB 当作音频线。
2. 双击 `scripts/打开电话控制台.command`，按需输入 SSH 登录密码。使用密钥登录时无需输入密码。终端窗口保持打开。
3. 浏览器打开 `http://127.0.0.1:5055`，账号 `operator`，使用独立控制台密码。当前电脑已生成的凭据文件在忽略目录 `BigApple输出/android-gateway/phone-console-access.txt`；不要上传或分享该文件。
4. 看到网关在线、线路空闲后，选择号码，确认接听人已同意，勾选确认框再拨号。
5. 结束时点击挂断或由接听端挂断。关闭网页/SSH 隧道本身不会结束正在进行的通话。

Linux 或其他终端可运行 `bash scripts/open-phone-console.sh`，再手动打开网页。隧道绑定电脑 loopback，不允许局域网其他设备直接访问。不要把监听地址改成 `0.0.0.0`，也不要给公网域名增加控制台代理。

隧道提示端口占用时，先确认是否已经打开控制台窗口；不要杀掉不明进程。关闭自己之前的隧道窗口，再重试。

#### 时长与号码保护

- 服务器 `/etc/persona-phone-console.env` 保存精确号码名单与随机密码，权限 0600。网页不能修改名单。
- `[console-outbound]` 仅匹配当前测试号码；网关白名单和 `X-VSA-Dial` 仍是独立保护。新号码要同步配置这三处，不能只改网页。
- 控制台保留 Local 通道（`/n`），便于精确挂断和保留生命周期限制。
- Asterisk `Dial` 在手机腿和 LiveKit 腿都设置 `L(180000)`，即接通后至多约 180 秒；控制台拨号腿另有 220 秒绝对限制兜底。
- 这是新加入的限制加固：原本仅依赖 Local 通道的绝对超时，可能受通道优化影响。真实 180 秒到时断开还需要专门验收，不应仅根据配置宣称实测通过。
- 拨号提交后保留约 40 秒防重复窗口，短通话结束后可能需要稍等才允许下一次拨打。

#### 一键检查与恢复

电脑安装 ADB，USB 连接并解锁手机。双击 `scripts/检查恢复手机网关.command`。

该工具会检查：USB 是否唯一在线/已授权、网关状态、Shizuku、音频后端、SIM 状态和服务器 SIP 注册。在无法确认没有手机通话时拒绝恢复。恢复模式尝试根据安装位置启动 Shizuku，并在它连接后重启网关 SIP。

不会做的操作：拨号、修改测试号码、自动更换 SIM、重启手机、绕过 USB 授权或系统权限。USB 未授权需要在手机确认；Shizuku 未授权需要在手机应用确认。服务器检查需要 SSH 权限，桌面双击版可提示输入密码，不把密码写进脚本。

仅检查、不改变状态：

```bash
python3 scripts/gateway-check.py
```

明确恢复并允许 SSH 提示密码：

```bash
python3 scripts/gateway-check.py --recover --interactive-ssh
```

多个设备时加 `--serial <设备序列号>`。默认服务器可通过 `--server ubuntu@地址` 指定。恢复后 SIP 注册可能需要一点时间，应再检查，不以恢复命令返回成功代替注册成功。

#### 脱离 USB 验收

1. USB 仍连接时确认网关和服务器注册正常，记录时间与网络。
2. 用户实际拔线，保持手机网络，电脑 `adb devices` 不应再列出该 USB 设备（另有无线 ADB 时需区分）。
3. 等待至少 60 秒后确认服务器仍 `Avail`，排除旧注册条目尚未过期的假象。
4. 接听人明确准备好后，通过控制台发起一次电话，测试 AI 问候和连续两轮问答。
5. 用控制台挂断，确认手机结束通话、控制台恢复空闲。
6. 另一次授权测试保持通话至时限，确认自动结束。不要把用户提前挂断误写成超时验证通过。

#### 手机重启恢复验收

必须由用户确认当前无其他重要手机任务，再重启专用手机。不要在后台擅自重启。

记录重启后是否自动联网、网关是否启动、Shizuku 是否可用、SIP 是否重新注册。非 root 手机上的 Shizuku 常需要重新启动；系统后台限制也可能阻止网关恢复。若需要 USB 或无线调试人工操作，按事实记录，不能称为全自动恢复。

需要人工恢复时连接 USB，运行恢复工具并完成手机授权，再按脱线验收重测。不要为了免重启恢复而未经评估解锁 bootloader 或 root。

#### 待机验收与记录

建议分为锁屏待机 30 分钟、2 小时、过夜三个阶段。每阶段记录：网络、是否充电、注册是否在线、系统是否杀后台、一次授权通话的听感、挂断后是否回到空闲。观察在线不等于已测试通话。

| 验收项 | 当前证据 / 状态 |
| --- | --- |
| 控制台私有监听和登录 | 已部署；127.0.0.1:5055，未登录返回 401 |
| 跨站拨号与名单外号码 | 自动请求验证拒绝；没有拨打真实电话 |
| 重复拨号 / 占线 / 离线 / 挂断范围 | 单元测试通过，使用模拟 Asterisk，不是实话测试 |
| 网页布局与状态 | 浏览器测试通过，显示在线与当前允许号码 |
| USB 连接下诊断 | 已读到网关就绪、Shizuku 连接、SIM 2；免密 SSH 不可用时给出说明 |
| 脱离 USB 实际 AI 通话 | 用户已拔线，ADB 无设备；检查时服务器无安卓注册，尚未完成脱线通话，需手机端确认 SIP/Shizuku 状态 |
| 控制台真实拨号与挂断 | 待授权测试 |
| 180 秒自动挂断 | 配置已加固，真实到时测试待完成 |
| 手机重启恢复 | 待用户配合重启测试 |
| 锁屏 / 长时间待机 | 未完成规定时长验收 |

#### 管理员部署与检查

初次安装或更新控制台是显式操作（须无活动电话）：

```bash
sudo python3 scripts/setup-phone-console.py
sudo systemctl status persona-phone-console --no-pager
sudo journalctl -u persona-phone-console -n 80 --no-pager
sudo ss -lntp | grep 5055
```

脚本将代码复制到 `/opt/persona-phone-console`，服务以 `asterisk` 用户运行，不授予 Web 进程 sudo。配置与部署目录分离。普通 main push 同步源码，但不会自动覆盖 `/opt` 中的控制台或轮换密码，更新该服务需要再次运行安装脚本。

控制台仅提供固定操作，不接受用户输入任意 Asterisk 命令。它依赖受信任的 SSH 接入、独立密码、Host/Origin 校验和 CSRF 请求头；不应作为公网多租户产品部署。

账号忘记或需轮换时由管理员读取/更换受保护的服务器配置，并重新安全分发，勿粘贴到聊天、工单或 Git。有关详细链路问题见 [故障排查手册](HISTORY_PIPELINE.md#troubleshooting)。


<a id="self-hosted"></a>

## 历史运维记录：SELF_HOSTED.md

以下只保留原始版本证据；当前操作统一见 [运维手册](../../current/OPERATIONS.md)。

### Tencent LiveKit deployment

The current single-node SFU runs on 134.175.154.244 (Guangzhou), using the
official LiveKit 1.13.11 Linux amd64 release. SHA-256 of its tarball:
`1e9ee90ca301e1842b2887fc77cb122759756a9c8aeb4334ee91de3325ec43fb`.

Browser and Agent use `wss://phone.hehaizhao.site/livekit`. Caddy strips
`/livekit` and proxies HTTP/WebSocket to port 7880. Port 7880 is not allowed
through the Lighthouse firewall; clients use TLS on 443. RTC uses UDP 5053
with TCP 5052 as fallback. No TURN/TLS service is configured yet; networks
that block both media ports need an additional TURN deployment.

Services: `persona-livekit`, `redis-server`, `persona-voice-agent`,
`persona-voice-web`, `caddy`. Redis is bound to loopback only.

LiveKit config and generated keys live in `/etc/persona-livekit`, outside
the GitHub rsync deployment directory. Local and server `.env` use the
self-hosted URL and keypair. API secrets are never committed.
Old server `.env` and Caddy settings are protected files in that directory.
Agent idle pool is reduced to one process for the 4 GB server.

Infrastructure provisioning is explicit, not run on every application push:
install the verified binary to `/usr/local/bin/livekit-server`, then run
`sudo python3 scripts/setup-selfhost.py`; `--activate` updates only LiveKit
settings in the server `.env`. Restart Agent and web after activation.
Normal GitHub pushes still build, sync and restart the web and Agent;
they preserve `.env`, the SFU, Redis data, and system configuration.

Validation:

- `curl --fail https://phone.hehaizhao.site/livekit/` returns `OK`.
- `.venv-agent/bin/python scripts/smoke-realtime.py` checks two spoken
  turns, non-silent reply audio, partial transcripts, and interruption.
- `.venv-agent/bin/python scripts/check-tts.py` checks synthesis separately.
- A browser test must also verify mic publication and remote playback:
  server-side testing alone does not validate a user's network/device.

SIM follow-up: K60 Pro uses SIM slot 1 (SIM 2, the only active SIM reported
after the latest swap: China Broadnet/sub3), Voice SIP Agent, Shizuku,
SIP TCP 5054 and Asterisk RTP UDP 10000–10019. These are independent of
LiveKit media ports. First validate an audible echo in both directions;
then test the LiveKit SIP bridge and voice Agent (see `ops/SIM_AI.md`).
SIP registration alone is not proof that cellular audio works.
Latest dialing SIM number supplied by the user is 19221659824; the actual
caller number comes from the physical SIM, not an overridden SIP caller ID.
Latest recipient and gateway allowed prefix are 15820242347. Both the
gateway default SIM and Asterisk X-VSA-SIMSLOT must use slot 1.
Confirm availability before resuming manual listening tests. Inbound
takeover stays disabled. This configuration change does not initiate a call.


<a id="sim-ai"></a>

## 历史运维记录：SIM_AI.md

以下只保留原始版本证据；当前操作统一见 [运维手册](../../current/OPERATIONS.md)。

### SIM to AI voice bridge

Current test roles: dialing SIM 19221659824 (user-supplied number), receiving
phone 15820242347. Android currently reports China Broadnet in slot 1 (SIM 2).
Caller identity on the cellular network comes from that physical SIM.

```text
Receiving phone <-> cellular network <-> Android Voice SIP Agent
    <-> Asterisk TCP 5054 / RTP 10000–10019
    <-> loopback LiveKit SIP <-> self-hosted LiveKit room
    <-> Qwen streaming ASR / DeepSeek / Qwen TTS
```

LiveKit SIP v1.22.0 uses the Tencent Docker mirror of `livekit/sip`, pinned to
digest `sha256:ccca91b38e57b0565d965ee8e7db698f0d7fd1a44a4018c4cacae14eb95bed10`.
It runs under `persona-livekit-sip.service`, uses host networking, and reads
the existing root-only `/etc/persona-livekit/credentials.env`. SIP binds only
to 127.0.0.1:5060; its media range is 20000–20099 and advertised media IP is
127.0.0.1. No new public firewall ports are required. Asterisk uses its separate
127.0.0.1:5062 UDP transport and endpoint `livekit-local`.

The inbound trunk `persona-asterisk-local` accepts only 127.0.0.1/32 and
destination 9000. Dispatch rule `persona-sim-ai` creates a separate `sim-ai-`
room per call and dispatches `persona-voice-agent`. The original echo route
remains available for isolating cellular audio issues. Incoming cellular
takeover remains disabled.

Provision on the server (does not dial):

```sh
sudo python3 scripts/setup-sip-bridge.py
.venv-agent/bin/python scripts/configure-sip-route.py
```

These are explicit infrastructure steps; ordinary GitHub deployments preserve
`/etc/asterisk`, `/etc/persona-livekit`, and Redis routing data. For changed SIP
service YAML, rerun setup then `sudo systemctl restart persona-livekit-sip`.

Before a real call, confirm recipient availability, `adb` gateway readiness,
`pjsip show contacts`, and that no channels are active. After authorization:

```sh
sudo asterisk -rx 'channel originate Local/15820242347@sim-ai-outbound extension s@livekit-ai'
```

The route allows only the current test recipient, uses the existing SIM slot
header, and limits the call to 180 seconds. The AI greets the recipient and
supports natural speech turns/interruption. This command initiates a real,
potentially billable SIM call. Do not run it automatically on deployment.

For a server-only smoke test, generate `BigApple输出/tts-check.wav` using
`scripts/check-tts.py`. Convert it to mono 8 kHz PCM WAV and install it at
`/usr/share/asterisk/sounds/custom/persona-sip-test.wav` (the Debian Asterisk
data directory). Start `scripts/observe-sip-test.py`, then run:

```sh
sudo asterisk -rx 'channel originate Local/s@livekit-ai extension s@livekit-ai-smoke'
```

This plays the fixture into SIP without dialing any phone. The observer prints
test transcripts and audio peak/frame counts; it does not save raw audio.
Use it only for an authorized test session. Check `pjsip show channelstats`
and the SIP/Agent systemd journals as well. A successful server test does not
replace listening on the receiving phone.

#### Validation on 2026-11-03

- SIM echo test: recipient confirmed audible beep and own voice echo.
- Server-only SIP test: Chinese fixture transcribed correctly; AI generated
  a relevant reply and Asterisk received return RTP with zero reported loss.
- Authorized real SIM AI test: room `sim-ai-_1000_nWVWzH3HySvH`; two spoken
  questions transcribed and answered. Observer saw 4,500 audio frames per
  direction, peaks 28,123 (phone) and 26,956 (Agent). Asterisk reported zero
  packet loss on both legs during the sample. These are transport/audio
  observations, not a guarantee of subjective latency or interruption quality.
- User subsequently confirmed that the current AI phone experience works well.
- The model answered a time-sensitive product question using stale knowledge.
  The prompt now explicitly discloses the absence of live search; current facts
  still require a future search integration, and prompt text alone cannot
  guarantee factual accuracy.

