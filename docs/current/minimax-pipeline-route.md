# pipeline-minimax：千问 ASR + LLM 流式 + MiniMax bidi 流式 TTS（LiveKit 电话路线）

> 2026-11-19 由 Worktree_Minimax 分支落地。语音链路形态照搬生产已验证的
> cv-engine（Ask Dr Minna）链路：**LLM 流式输出 → 按句切分 → 逐句送 TTS →
> 逐块推流；打断 = cancel + 清队列 + 清缓冲**。参考仓库（本地只读）：
> `/Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/github-repo/cv-engine`。
> 交接 brief：`Ask-Dr-Minna-Agent/private-workspace/LiveKit语音链路复用_交接brief_20261119.md`。

## 与旧 MiniMax 路线的区别（为什么再做一条）

| | minimax-realtime（已有，S2S 全双工） | **pipeline-minimax（本分支）** |
|---|---|---|
| 架构 | MiniMax 一个模型听+想+说（abab6.5s-chat） | 千问流式 ASR → DashScope LLM → **MiniMax TTS（speech-2.8-hd）** |
| 打断 | 协议无 `response.cancel`，只能客户端丢帧 | **真打断**：SDK barge-in → cancel TTS 流 + 清播放缓冲（协议级 cancel 亦可用） |
| 模型 | 固定老模型，模板遵循差 | LLM 独立（qwen-flash），模板遵循与 qwen-realtime 同级 |
| TTS 时延 | S2S 首音频 1.07–2.03s | bidi TTS 首块 0.5–0.9s（生产实测口径） |
| 定位 | 实验/备选 | 低时延演示路线（验收达标后转正与否由实测决定） |

## 文件对照（cv-engine → 本仓库）

| cv-engine 参考 | 本仓库落地 | 说明 |
|---|---|---|
| `server/internal/mediapeer/`（MediaPeer 接口：语音链与传输解耦） | livekit-agents SDK 的 `tts.TTS`/`SynthesizeStream` 接口即传输无关层——插件只管往 SDK 推 PCM，房间发布/订阅由 SDK 承担 | MediaPeer 的 `PublishAudioFrame` ≈ `output_emitter.push`；`SubscribeUserAudio` ≈ SDK 房间订阅进 STT |
| `server/internal/livekit/bot.go`（实现同一接口的 LiveKit Bot，`go build -tags livekit`） | 不需要——persona-voice 本来就跑在 livekit-agents SDK 上，房间/发布/订阅是现成的 | — |
| `inference/plugins/asr/qwen_asr_plugin.py`（百炼流式 ASR + server_vad） | 复用现有 `services/agent/qwen_streaming_stt.py`（同一百炼实时 ASR 家族）；**VAD 静默档**经 `VOICE_VAD_SILENCE_MS` 环境变量可调（1200/1600/2000ms 验收） | cv-engine 用服务端 VAD；persona-voice pipeline 用本地 silero VAD + endpointing，等价杠杆是 `min_silence_duration` |
| `inference/plugins/tts/minimax_tts_plugin.py`（bidi WS 流式，首块 0.5-0.9s） | `services/agent/minimax_tts.py`（`MinimaxTTS`/`MinimaxDuplex`） | 逐条移植：task_start/continue/finish、task_flush、hex PCM、2205 软背压、连接重试；**禁止 REST 按句往返** |
| `orchestrator.go runStandardPipeline`（流式→切句→逐句 TTS→推流；打断三件事） | livekit-agents `AgentSession` 内建同样编排：LLM token 流直接进 TTS 输入通道；打断时 SDK cancel 生成任务并清音频缓冲，`MinimaxDuplex._run` 收 CancelledError → cancel reader/sender + 关 WS（残留帧=0） | — |
| `server/internal/direct/audio_pacing.go`（限速 + no catch-up burst） | livekit-agents 的播放源本身就是实时 paced（带缓冲上限）；基准脚本里按同款公式复刻了「停顿后从当前时刻重新排期」的节奏器语义用于「可播放」判定 | STALL 后不追帧：`next = now + interval` |

## 协议要点（实测自真实 API + 官方文档 docs/reference/minimax-api/）

- 端点 `wss://api.minimax.cn/ws/v1/t2a_v2_bidi`，`Authorization: Bearer`（国际站为 api.minimax.io）。
- `task_start`：model（speech-2.8-hd）、voice_setting（voice_id/speed/vol/pitch）、audio_setting（**16000/pcm/mono**）、language_boost=auto。
- `task_continue` 任意粒度文本（LLM token 直通）；服务端按标点缓冲成句再合成。
- `task_flush` 不结束会话清空缓冲（回 task_flushed）→ 用于每轮尾句；`task_finish` 结束（回 task_finished 后服务端关连接）。
- 打断：`task_cancel`（协议级，可后续继续）或直接断开。SDK barge-in 路径走后者（cancel 任务 + 关 WS）。
- `2205` = 服务端排队过多（软失败，降速重发即可，不断连）；`2204` 单条超 1 万字符（跳过该条）；`2201` 空闲 ~120s 关连接（客户端需自行 ping）。
- 音频回传：`task_continued.data.audio` 为 **hex PCM**；`sentence_start/sentence_end` 标记句边界。

## 配置（服务器 .env，凭据仅服务端）

| 变量 | 代码默认 | 服务器现值（2026-11-27 只读核对） | 说明 |
|---|---|---|---|
| `MINIMAX_API_KEY` | 必填 | 已配置 | 凭据仅服务端 |
| `MINIMAX_VOICE` | `Chinese (Mandarin)_Reliable_Executive` | `moss_audio_ce44fc67-7ce3-11f0-8de5-96e35d26fb85` | 线上用 moss（官方新一代音色，用户耳听选定）；克隆音色 ID 亦可 |
| `MINIMAX_TTS_MODEL` | `speech-2.8-hd` | 同默认 | hd 质量优先；turbo 更快可选 |
| `MINIMAX_TTS_WS_URL` | `wss://api.minimax.cn/ws/v1/t2a_v2_bidi` | 同默认 | — |
| `MINIMAX_TTS_SPEED` | **1.0** | **1.2** | 代码默认 1.0、钳位 0.5–2.0；线上由服务器 .env 设为 1.2。旧 `MINIMAX_SPEED` 只属于 S2S 路线，本路线不读 |
| `MINIMAX_TTS_SAMPLE_RATE` | 16000 | **24000** | 16k 合成有闷感，升 24k 解决（先查采样率再怪音色） |
| `VOICE_VAD_SILENCE_MS` | profile（baseline 500） | `VOICE_TURN_PROFILE=phone-balanced-v1` | 电话场景验收档 1200/1600/2000 |

## 审计事件（经 VoiceJournal 进工作台事件日志，不含正文）

- `tts_connect_ms`：WS 握手耗时
- `tts_stream_done`：本轮 `first_chunk_ms`、音频字节数
- `tts_interrupted_ms`：被打断时从流启动到取消的时延与已推帧字节

## 验收结果（2026-11-19 服务器 134.175.154.244 实测）

见 `docs/reference/performance/minimax-chain-latency-20261119.md`（数字以实测 JSON 为准，
原始数据在 `BigApple输出/minimax-chain-bench/`）。

## 红线执行

1. 凭据仅服务端：`MINIMAX_API_KEY`/`DASHSCOPE_API_KEY` 只在服务器 `.env`；
   web → agent 的 key 传递走同机 `consult-agent` open 接口（与现有路线同机制）。
2. 日志不落正文：logger 只记事件名/状态码/字节数；审计事件只带时延与字节数；
   单测断言审计载荷不含对话文本（`tests/test_minimax_tts.py::test_audit_events_no_text`）。
3. 语速：`MINIMAX_TTS_SPEED` 代码默认 1.0，钳位 0.5–2.0，未设不加速；线上由服务器 `.env` 显式设为 1.2（用户耳听选定）。
