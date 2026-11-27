# 核心测试：保留入口与执行边界

2026-11-05 整理。优先保留 TTS、真实语音往返、SIP 桥、电话控制和用量采集。清理文档不重新拨号或消耗模型额度。

## 1. 离线回归（不拨号、不调用收费模型）

项目 Agent 依赖已安装后，在项目根目录运行：

```bash
.venv-agent/bin/python -m unittest discover -s tests -v
```

|测试组|文件|保护的能力|
|---|---|---|
|千问 TTS|`test_qwen_duplex.py`|文字未输入完就有声音、取消释放|
|MiMo ASR/TTS|`test_mimo_stt.py`、`test_mimo_tts.py`|协议、非空音频、错误与取消|
|豆包协议|`test_doubao_realtime.py`|20ms 输入节奏、有界队列、旧回复隔离|
|千问兼容/结束|`test_qwen_realtime_bridge.py`、`test_realtime_control.py`、`test_realtime_ending.py`|响应关联、口语结束、幂等释放|
|流水线结束|`test_voice_consultation.py`|告别播完再结束、避免重复播报|
- `tests/test_minimax_bridge.py`：MiniMax S2S 桥（事件改名/item.status 注入/静音提交）
- `tests/test_minimax_tts.py`：MiniMax bidi TTS（共享会话/限流退避）
- `tests/test_procurement_orchestrator.py`：通话中问题清单编排（逐题状态、进度注回、收尾点名未完成项、电话时长截止不被延长）
- `scripts/test-templates.cjs`（Node）：任务卡清洗与校验、提示词拼装、清单清洗、进度解析、回传防编造
- `tests/test_procurement_knowledge.py`：知识库检索与证据裁剪
|提前生成|`test_preflight.py`、`test_qwen_preflight.py`|候选预算、取消、停说门控；实现仍在运行代码中|
|电话控制与转录|`test_phone_console.py`、`test_phone_managed.py`、`test_phone_transcript.py`|白名单、去重、挂断范围、事件保存|

这些回归用模拟供应商/电话接口，不作为真实模型、手机听感或线路可用性证明。

## 2. TTS 核心实测（收费模型，不拨号）

|入口|用途|
|---|---|
|`scripts/check-tts.py`|千问独立合成与 WAV 试听|
|`scripts/test-duplex-tts.py`|千问收到首段音频后继续送文字，验证真正双向流式|
|工作台“合成测试语音”|验证后台保存的千问配置；服务端调用 `test-workspace-tts.py`|

前两项使用 `.venv-agent/bin/python scripts/脚本名.py` 运行，需要正确模型权限。第三项由工作台安全传递凭据，不在命令行写 Key。独立首包不等于整条电话响应。MiMo TTS 探针和工作台豆包「测试连接」对应的是已下线的路线，脚本在 `scripts/archive/`（`probe-mimo-tts.py`、`test-doubao-realtime.py`）。

保留千问 TTS 的 [实现/实测](../reference/performance/TTS_TESTS.md#tts-duplex-v1)、[电话第 1 通](../reference/performance/TTS_TESTS.md#tts-duplex-v1-1)、[电话第 2 通](../reference/performance/TTS_TESTS.md#tts-duplex-v1-2) 及对应 JSON。

## 3. 整条链路验证

|入口|验证范围|外部影响|
|---|---|---|
|`scripts/validate-live-voice.cjs`|正式工作台 WebRTC、问答、结束及导出|保存标记测试会话、调用模型，不拨号|
|`scripts/probe-qwen-room.py`|多路线真实房间、自然/后台结束|调用模型，不拨号；名字虽含 qwen，也支持豆包/MiMo/百度|
|`scripts/validate-phone-bridge.py`|服务器内部 SIP、会话关联与归档|服务器 Asterisk/模型联调，不拨 SIM|
|`scripts/validate-phone-workflow.cjs`|电话工作台与保护条件|默认不拨号；`--dial` 会拨真实电话|

真实电话逐轮时延基准 `benchmark-phone.cjs` 已移入 `scripts/archive/`：它的路线和模板白名单还是旧的六路线加采购 v1 模板，更新后才能用于现有路线。需要电话时延数据时，用工作台拨打后从会话事件里取逐轮时延。

电话每通至少包含连续问答、停顿补充、插话和明确结束，失败尝试单列。按 [计时协议](CORE_TESTS.md#latency-protocol) 记录，不把原生实时事件时延与流水线 SDK e2e 直接比较。

## 4. 数据复算与其他保留脚本

离线报告与脱敏：`report-phone-latency.py`、`export-latency-evidence.py` 在 `scripts/`；MiMo 与百度的用量报告（`report-mimo-call.py`、`report-baidu-call.py`、`report-baidu-tts-budget.mjs`）随路线下线移到了 `scripts/archive/`。四家费用档案及原始证据不能因页面清理而删除。

`probe-qwen-realtime.py` 是多个探针的音频夹具依赖。百度原始握手探针（`probe-baidu-realtime.py`）已归档；工作台 UI、文字咨询、千问服务检查仍用于故障隔离，保留为按需工具，不要求每次全部运行。

删除的探索工具：`probe-livekit-qwen-realtime.py` 已由控制器/真实房间验证覆盖；`probe-doubao-wire.py` 是初次协议形状探查。历史 Issue 创建/发布脚本不再维护，后续需要发布时使用标准 GitHub CLI，并按授权提交。

## 5. 文档维护

每次验证记录运行版本、路线、配置、会话 ID、结果、测量起终点和未验证项。保留失败，不补造第二通。新的脱敏记录使用 [结果模板](CORE_TESTS.md#result-template)；原始转录存私有输出目录，成本更新到对应供应商文档。历史文件合并索引见 [测试索引](../reference/performance/README.md)。

<a id="latency-protocol"></a>

### 真实电话时延优化验收

#### 执行顺序

基线 B0（2 通）→ ASR 收尾 B1（2 通）→ TTS 双向流 B2（2 通）→ 提前生成 B3（2 通）→ 简短发言 B4（2 通）。每阶段只改变一项，保存配置、代码版本、两通会话 ID 和逐轮计时。没有接通、无有效问答的拨号只记为失败尝试，不算有效测试。

对比时使用相同接听号码、SIM、已选模板和尽可能相同的网络环境。以下睡眠问题是历史样例，其他业务应先固定自己的问题集。接听方至少进行 5 轮：同意调研、描述作息、描述入睡、句中停顿后补充、插话纠正、主动结束。不要提供真实敏感健康资料；测试内容可以使用自己指定的固定例句，但模型回答必须是真实生成。

#### 计时定义

- 总响应：LiveKit SDK 的 e2e_latency，即 VAD 标定用户停止说话至 Agent 开始输出音频，不包含手机实际听音确认。
- ASR 最终转录：transcription_delay。
- 轮次结束：end_of_turn_delay，包含与 ASR 收尾重叠的等待，不与转录延迟相加。
- 模型首字：llm_node_ttft。
- 首段送合成：llm_node_ttfs，从 LLM 开始计算，包含首字等待，不与首字直接相加。
- TTS 节点首音频：tts_node_ttfb。当前 SDK 优先使用音频帧携带的供应商合成开始时间；没有该时间才回退到首个文本片段时间，此时包含切句等待。存在 llm_node_ttfs 时可按首段送合成边界拆分；缺失时不强行拆分。
- 供应商首音频：TTSMetrics.ttfb，按 speech_id 匹配，保留每段记录。
- 手机听音：需要接听端独立计时；仅凭服务器时间不能给出精确数值。

只有互不重叠且对应同一轮的阶段才能计算占比。提前生成会产生重叠，此时使用时间轴和重叠说明，不强制凑成 100%。中断、开场、工具结束语分别列出，不混入正常问答均值。所有缺失值标记 N/A，不能当作 0。每通分别报告均值、中位数、最大值、有效轮数；两通小样本不宣称稳定 P95 或因果结论。

#### 人工体验记录

每通记录：是否抢话、是否漏识别、打断后是否继续播放、是否有句间卡顿、结束语是否播放完整、手机听感等待。异常轮仍保留，不因耗时高而删掉。



<a id="result-template"></a>

### 测试结果：阶段 / 第 N 次

- 日期、批次、会话 ID：
- 代码 commit、配置版本及本次唯一变更：
- 线路环境：使用脱敏标识；更换手机/SIM/网络需重建基线。
- 接通状态、有效轮数、结束原因：
- 数据来源：SDK 原始计时及 phone.state；手机实际听音时间未测时写 N/A。

#### 逐轮结果（秒）

|轮次|总等待|ASR最终转录|轮次收尾|模型首字|首段送TTS|切句等待|TTS首音频|其他调度|各段占比|中断/异常|
|---|---|---|---|---|---|---|---|---|---|---|
|待实测|N/A|N/A|N/A|N/A|N/A|N/A|N/A|N/A|N/A|待填写|

ASR 最终转录与收尾存在重叠，不重复相加。首段包含首字；切句=首段-首字。只有边界明确且不重叠才算占比；提前生成的重叠单列。缺失不是零。未接通不能使用拨号等待代替 AI 响应时间。

#### 相对优化前

|指标|优化前及来源|本次|差值（前-后）|改善比例|解释|
|---|---|---|---|---|---|
|正常轮总等待均值|待测|待测|N/A|N/A|待测|
|中位数/最大值|待测|待测|N/A|N/A|小样本不宣称稳定P95|

#### 体验、问题与决策

- 抢话、漏识别、句间卡顿、打断残留、结束语、信息覆盖：
- 接听方反馈（未反馈不得代填）：
- 原因：区分证据与推测。
- 决策：待第二次验证 / 保留 / 回滚；下一步：
- 同步的仓库 Markdown 与证据 commit：

每次测试立即保存本地结果；有发布授权时再追加 GitHub 评论。第二次完成后另补阶段总结。失败测试亦单独记录。会话 ID 用于去重。


## 询价工作台自测（2026-11-24）

| 脚本 | 覆盖 | 依赖 |
|---|---|---|
| `node scripts/test-templates.cjs` | 模板层 9 项（数据化模板/解析/清单边界/回传校验/自定义模板往返） | 无（离线） |
| `node scripts/selftest-tasks.cjs` | 真实模型：14 场景贴任务→解析→清单→提示词；环境变量 ONLY=S01,S02 可选场景 | /tmp/selftest.env（模型凭据） |
| `.venv-agent/bin/python scripts/selftest-calls.py` | 真实 ProcurementOrchestrator + 甲乙双模型模拟通话（≤12 轮+收尾点名） | 同上 |
| `node scripts/selftest-reports.cjs` | 回传生成 + 硬防编造 + 裁判模型 + 9 项判定汇总 | 同上 + 通话段输出 |

产物与失败原文存 `BigApple输出/询价工作台-自测/`（不进 Git）。基线说明：
`test_doubao_realtime` 两项时序断言在负载下偶发挂（基线上即挂，与询价重构无关，
已用探针实测：continuous 场景修复后 150 帧零积压）。
