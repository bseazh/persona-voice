# pipeline-minimax 链路时延验收（2026-11-19）

> 交接 brief 的三项验收全部在腾讯云服务器（134.175.154.244，生产同网络位置）
> 用免浏览器脚本 `scripts/voice_chain_connectivity_quick.py` 实测。
> 凭据全部取自服务器 `.env`；语速基线 1.0；数据文件在
> `BigApple输出/minimax-chain-bench/{chain,interrupt,vad}-20261119.json`。

## 结论速览

| 验收项 | 目标 | 实测 | 结果 |
|---|---|---|---|
| 文字链路端到端首响应（20 次，上界口径） | ≤ 2000ms | **p50 866ms / p90 926ms / max 1474ms** | ✅ 通过 |
| 打断停播延迟（10 次） | ≤ 500ms | **p50 0.3ms / max 0.4ms**，残留帧 0 | ✅ 通过 |
| VAD 三档抢话率/接话延迟曲线 | 曲线产出 | 1200→50%/1088ms，1600→25%/1472ms，2000→0%/1888ms | ✅ 完成 |

## ① 文字链路时延分布（20 次）

链路：DashScope `qwen-flash` 流式 → 按句切分 → MiniMax `t2a_v2_bidi`
（speech-2.8-hd，16k mono PCM）逐句合成。LLM 与 TTS 背靠背运行，无重叠，
所以下表 e2e 是**上界**（真实电话里 LLM 流式与 TTS 并行，会更低）。

| 指标 | p50 | p90 | max | min | 均值 |
|---|---:|---:|---:|---:|---:|
| LLM 首块 | 356.8ms | 383.2ms | 643.1ms | 251.5ms | 355.5ms |
| LLM 首个可念句子 | 356.8ms | 383.2ms | 643.2ms | 251.6ms | 355.5ms |
| TTS 首块（连接含在内） | 503.1ms | 577.7ms | 821.1ms | 429.7ms | 521.0ms |
| 可播放首块（≥3200 样本=200ms 块） | 509.0ms | 585.1ms | 830.5ms | 440.0ms | 530.4ms |
| **端到端首响应（上界）** | **866.1ms** | **926.2ms** | **1473.6ms** | 748.1ms | 905.3ms |

- TTS 首块 0.43–0.82s，落在交接 brief「首块实测 0.5-0.9s」的口径内。
- 对 brief checklist 逐条：
  1. ✅ bidi WS 流式（非 REST 按句往返）
  2. ✅ LLM 流式 + 按句切分逐句合成（`split_sentences` 与 SDK 切句同口径）
  3. ⏳ VAD 三档见 ③
  4. ✅ 推流限速由 livekit-agents 播放源承担；「可播放」判定按 200ms 块（16k×3200 样本）
  5. ✅ 全链 16k mono s16le
  6. ✅ 打断见 ②
  7. ✅ LiveKit SFU 自带（本轮免浏览器验证不涉及）

## ② 打断停播延迟（10 次）

打断 = SDK barge-in 同款路径：cancel TTS 流任务 → reader/sender cancel →
WS 后台关闭（fire-and-forget，握手等待不占打断路径）。每轮在音频已流出
150ms 后触发取消。

| 指标 | 结果 |
|---|---|
| stop p50 / p90 / max | **0.3ms / 0.4ms / 0.4ms** |
| 取消后残留推送帧 | 0（全部 10 轮） |
| 结论 | ✅ 全部 ≤ 500ms（目标值三个数量级冗余） |

> 迭代记录：websockets 默认 `close_timeout=10s` 曾让清理拖到 10s（听感不受影响
> 但任务占用）；先改 `close_timeout=0.5`（p50 501ms，踩线），最终改为后台关闭，
> 打断路径完全不等握手。

## ③ VAD 三档：抢话率 vs 接话延迟（各 20 轮）

素材：MiniMax TTS 合成的两短句，中间插入受控停顿（0.4/0.7/1.0/1.4s 轮换）+
句尾 3s 静音；silero VAD（与 pipeline 路线相同），事件时域取 `samples_index`
（音频域）。抢话 = 停顿未达句尾即出现 turn 端点（AI 会插话）。

| VAD 静默档 | 抢话率 | 抢话次数/20 | 接话延迟 p50 | 接话延迟 max |
|---|---:|---:|---:|---:|
| 1200ms | **50%** | 10（1.0s 与 1.4s 停顿均抢） | 1087.6ms | 1107.6ms |
| 1600ms | **25%** | 5（仅 1.4s 停顿抢） | 1471.6ms | 1491.6ms |
| 2000ms | **0%** | 0 | 1887.6ms | 1907.6ms |

读法：VAD 每降一档，接话快约 300–400ms，但抢话率明显上升。电话场景建议
**1600ms**（与交接 brief「电话场景 1200-2000ms 起调」一致）：抢话只出现在
≥1.4s 的长停顿，接话 ~1.47s。当前 `pipeline` 默认档是 500ms（快但抢话多，
自由聊天可接受）；采购模板等正式场景可用 `VOICE_VAD_SILENCE_MS=1600`。

## 环境与口径备注

- MiniMax 该 Key 实测约 5–6 次 WS 连接/分钟开始返回 `1002 (RPM)`；基准用
  15s 间隔 + 30s 退避重试完成 20 轮。真实电话每轮一条连接（2–4 轮/分钟）
  低于该上限；若要多路并发需在 MiniMax 侧提额。
- 语速 `MINIMAX_TTS_SPEED` 未设，代码默认 1.0（红线）。
- 复跑：`python3 scripts/voice_chain_connectivity_quick.py
  {chain --runs 20 | interrupt --runs 10 | vad --rounds 20 --levels 1200 1600 2000}`
  （凭据需在脚本根目录 `.env`）。
