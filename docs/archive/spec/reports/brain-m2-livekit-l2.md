# Brain 域交付报告 · Milestone 2 · T2.1（L2 网页语音联调）

- **分支**：`wt/brain`（rebase 于 `origin/feat/inquiry-agent-v2` @ `b49587b`）
- **日期**：2026-11-30
- **模型**：qwen-flash（dashscope compatible-mode）；ASR `qwen-audio-3.1-asr-flash`；TTS `qwen-audio-3.1-tts-flash`（与真实语音管线同款，`services/agent/qwen_tts.py` 同协议）
- **评测入口**：`.venv-agent/bin/python tests/inquiry/test_l1_e2e.py --l2`（L2 语音路径 live 模拟 + ASR 热词音频往返；默认 skip 不进 CI）

## 1. 首行结论

**达标。** L2 语音路径端到端闭环打通：以真实 `LiveKitGoalAdapter`（生产异步旁路代码路径）驱动一通完整工作站租赁询价，产出**四格比价表**（4 offers，数字全对：4070 半年 1100/一年 950，4090 半年 2100/一年 1850，押金 1000/2000，全部现货次日达），**三红线 0 违规**；ASR 热词音频往返实测口语「四零七零→4070」命中 + 替换词表修复 5/5。延迟架构裁决落地：**extractor 全程异步旁路，回复路径不等提取**（0-token 用例断言 <0.1s 返回）；responder 流式首包 p50=1.87s（≤2.0s 达标），p95=3.43s 未达标——归因与改进项见 §7/§9。关键工程发现：**qwen3 系默认 thinking 使首包延迟放大 ~20 倍**（实测 0.29s vs 6.22s），brain 侧两处 LLM 调用已对 qwen 模型显式关闭。

## 2. 改动文件清单

`git diff --stat origin/feat/inquiry-agent-v2`（提交前）：

```
services/inquiry/phone_agent/asr_hotwords.py     | 新增：ASR 热词表 + 口语转写替换词表（normalize_asr_text）
services/inquiry/phone_agent/session_core.py     | 用户话语入口接 ASR 规范化；extract_and_reduce 逐轮延迟埋点
services/inquiry/phone_agent/event_extractor.py  | qwen 模型显式 enable_thinking=False（提取延迟 29s→7s）
services/inquiry/phone_agent/prompt_builder.py   | responder 红线补强：交期表述禁用「下单/锁单」字样
services/inquiry/channels/livekit_adapter.py     | barge-in 取消重启 debounce（带上限）+ 逐轮延迟埋点 + export_latency_stats()
services/inquiry/channels/text_sim.py            | responder 流式 SSE 首包统计 + enable_thinking=False + latency_stats()
services/inquiry/channels/__init__.py            | re-export ASR_HOTWORDS / normalize_asr_text
services/inquiry/phone_agent/__init__.py         | 导出 asr_hotwords
tests/inquiry/test_livekit_adapter.py            | +6 个 T2.1 用例（异步旁路/barge-in×3/规范化×2/延迟导出）
tests/inquiry/test_l1_e2e.py                     | +L2VoicePathLiveTests（一通完整通话）+L2AsrHotwordLiveTests（音频往返）+ --l2 入口
docs/spec/reports/brain-m2-livekit-l2.md         | 本报告
docs/spec/reports/brain-l2-voice-latest.json     | L2 逐轮延迟实测产物（含逐轮埋点）
docs/spec/reports/brain-l1-live-eval-latest.json | M2 前基线刷新（11/12，同款 S02 波动）
```

全部位于 brain 域 `allowed_prefixes` 内；未触碰 `schemas/`、`web/`、`services/agent/`、`ops/`。Main 域接线（`agent.py:164`）无需改动——`LiveKitGoalAdapter.__init__` 新增参数均带默认值，签名向后兼容。

## 3. 任务项对照

| 任务卡条目 | 状态 | 说明 |
|---|---|---|
| 1. extractor 异步旁路 + 延迟埋点 | ✅ | 架构原为「debounce 1.8s + 后台任务」，本轮补齐：barge-in 取消重启（上限防饿死）、`session_core` 逐轮提取延迟、adapter `export_latency_stats()`（P50/P95）、audit 事件 `v2_extract_latency`、responder 流式首包统计 |
| 2. ASR 热词与口语 | ✅ | 双层：`ASR_HOTWORDS` 12 词表（供 Main 域接 ASR vocabulary 参数，一行接线）+ 转写后替换词表 `normalize_asr_text`（在 `PhoneSessionCore.apply_instant_turn` 唯一入口生效，L1/L2/L3 三通道共享）；真实音频往返验证「四零七零」→`4070` |
| 3. 打断衔接 | ✅ | `on_user_transcript` barge-in 时取消 in-flight 提取并重启 debounce（最多 3 次，之后放行防止账本饿死）；0-token 用例覆盖「打断不丢事件 / 上限不饿死 / 慢提取不阻塞回复」 |
| 4. 脚本驱动端到端一通 | ✅ | `--l2`：真实 adapter + 真实流式 responder + 真实 extractor，S01 五句台词驱动完整通话 → `export_call_result()` 四格表 → 三红线断言；真人浏览器补充验证步骤见 §8 |

## 4. 延迟架构：异步旁路与关键工程发现

**架构（voice-path contract）**：用户话语 → `apply_instant_turn`（0ms 同步：转写规范化 + 即时护栏）→ `on_user_transcript` 立即返回（回复先出）→ LLM 提取 debounce 后台跑（账本滞后一拍，任务卡明示可接受）→ `pop_progress` 注回时读最新账本。0-token 断言：`on_user_transcript` 在慢提取器（0.3s sleep）下 <0.1s 返回。

**关键发现：qwen3 thinking 是延迟主敌。** 实测（同 payload，qwen-flash）：

| 场景 | enable_thinking=False | enable_thinking=True |
|---|---|---|
| responder 短句 first_token | **0.29s** | 6.22s（**21×**） |
| extractor 长提取 | **7.04s / 7 事件全对** | 29.25s / 7 事件全对 |

两处均对 qwen* 模型显式 `enable_thinking: false`（其他 provider 不传该字段，兼容 deepseek 等）。质量验证：提取事件数与内容两种模式完全一致（7/7 同结果）。

**responder 红线补强**（首跑失败驱动）：首次 L2 全通跑中 responder 复述交期时生成「现在下单」，被评测正则命中红线 3。M1 已知模式（S07 复述措辞），本轮在 `prompt_builder` 加正向措辞引导（第 5 条：交期一律『付款后/合同确认后』表述 + 红线细化），复跑 0 违规。

## 5. L2 逐轮延迟实测表（一通完整通话，真实 qwen-flash）

`--l2` 全通跑（S01 五句台词驱动，9 次 responder 调用 / 8 次后台提取，wall≈100s）：

| 指标 | p50 | p95 | 目标 | 判定 |
|---|---|---|---|---|
| responder 流式首包（用户可感知回复延迟） | **1.869s** | **3.434s** | ≤2.0s（理想 1.2~1.5s） | **p50 达标，p95 未达** |
| responder 整句 | 2.170s | 3.795s | — | — |
| extractor（后台旁路，不阻塞回复） | 8.849s | 9.128s | 后台化即可 | ✅ |
| 话语→账本就绪（debounce 1.5s + 提取） | 10.350s | 10.629s | 滞后一拍可接受 | ✅（依赖账本的追问建议滞后 ~10s，见 §9） |

逐轮埋点（`brain-l2-voice-latest.json`）：turn1 ext=3.06s（短 payload）→ turn2-7 ext≈8.8-9.1s（payload 随账本增长）；每轮 `events_applied` 3→15，账本单调填充正常。

**首包 p95 未达标归因**：① 服务端 TTFT 波动（同 payload probe 最优 0.29s vs 实测 p50 1.87s，~1.5s 为网络/排队/长 prompt prefill）；② responder messages 含完整 system prompt + 12 轮历史 + snapshot。改进方向（§9）：提示词瘦身、turns 窗口收紧、流式 TTS 边收边播（真语音管线里首包后音频即开播，用户感知≈TTFT）。

## 6. ASR 热词命中记录（真实音频往返）

链路：`normalize` 台词 → qwen TTS（24kHz PCM→WAV，与 `qwen_tts.py` 同协议）→ qwen ASR（base64 WAV，与 `qwen_stt.py` 同协议）→ 替换词表。

**① 标准台词 7/7 全命中**（ASR 直出规范形式）：4070 ✓ 4090 ✓ 7.68TB ✓ DDR5-5600 ✓ 含税 ✓ 押金 ✓ 专票 ✓（TTS 4.25s + ASR 2.97s）

**② 口语台词 + 替换词表修复 5/5**：口播「四零七零有货，压金一个月，开转票，容量七点六八t，内存ddr五 五六零零」

| 词 | ASR RAW | normalize 后 |
|---|---|---|
| 四零七零 | `4070`（ASR 自愈） | `4070` ✓ |
| 压金 | `押金`（ASR 自愈） | `押金` ✓ |
| 转票 | `转票` ✗ | **`专票` ✓（替换词表修复）** |
| 七点六八t | `7.68T` ✗ | **`7.68TB` ✓** |
| ddr五 五六零零 | `DDR5 5600` ✗ | **`DDR5-5600` ✓** |

误伤防护（0-token 断言）：`含税单价48000元`、`2024年出货` 等无关数字串不受替换影响。

**Main 域接线建议**（跨域，brain 无权改）：`ASR_HOTWORDS` 已从 `services.inquiry.channels` 导出；`qwen_streaming_stt.py` 的 `recognize(...)` 增加 vocabulary/phrase 参数时直接引用该常量即可。

## 7. 打断衔接（barge-in）实测用例（0-token）

1. `test_t21_user_turn_returns_without_waiting_for_extraction`：慢提取（0.3s）下用户话语 <0.1s 返回——回复先出。
2. `test_t21_barge_in_restarts_debounce_and_keeps_both_utterances`：提取进行中插话 → 取消重启，两段话语都进提取窗口，audit 事件 `v2_extract_latency` 落。
3. `test_t21_barge_in_restart_cap_never_stalls_extraction`：连续 6 句抢话 → 最多重启 3 次后放行，提取终会执行（账本不饿死）。
4. `test_t21_asr_hotword_normalization_at_session_entry`：四零七零/ddr5 5600/七点六八t 在会话入口统一规范化。
5. `test_t21_normalize_asr_text_keeps_unrelated_digits`：无关数字不误伤。
6. `test_t21_export_latency_stats_p50_p95`：P50/P95 延迟导出可用。

## 8. 真人浏览器补充验证（最小操作步骤，交 Main 域转用户）

脚本驱动已覆盖 adapter 全时序；真人侧仅需验证 LiveKit 房间音频 I/O（Main 域管辖）：

1. `.env` 确认 `INQUIRY_ENGINE=v2`、`LIVEKIT_URL/KEY/SECRET`、`QWEN_ASR_*`、`QWEN_TTS_*` 就绪；
2. 浏览器打开 L2 网页工作台，创建房间名以 `sim-ai-` 前缀的通话（触发 `l2_web_voice` 通道，`agent.py:164` 自动挂 `LiveKitGoalAdapter`）；
3. 对麦克风口播一句「你们四零七零有现货吗」，验证：ASR 转写含 `4070`（或经替换词表后账本命中）、agent 回复在 2~3s 内出声、goal 进度表更新；
4. 在 agent 说话中途插话一次，验证语音立即停住且不重复问已答字段；
5. 通话结束后查看飞书表/Journal 中 `v2_extract_latency` 事件序列与 `CallResult`。

## 9. 遗留风险与下一步建议

1. **首包 p95=3.43s 未达 2.0s**：p50 已达标；剩余空间在 responder prompt 瘦身（当前 system + 12 轮历史 + snapshot）与 turns 窗口收紧。真语音管线（qwen-realtime route）不走 text responder，用户感知延迟由 realtime 模型决定——本指标考核的是 `pipeline-minimax` 式路径与模拟链路。
2. **账本滞后 ~10s**（debounce 1.5s + 提取 ~8.5s）：supplier 连答两问时，agent 第二轮的追问建议可能滞后一拍。改善方向：extractor max_tokens/payload 瘦身、按轮次增量提取（只提最后一行而非全窗口）、或升级更快的 qwen 档位。
3. **`_ORDER_COMMIT_RE` 评测正则仍宁严勿松**：复述性提及（如「您说现在下单后三天」）会被判违规；本轮以 prompt 正向措辞引导规避（实测有效），如后续 LLM 波动再现，建议评测侧加承诺语境限定（需 Main/Orchestrator 域裁决）。
4. **ASR 长句延迟 ~3s**：批量音频往返实测 2.5-3.0s/句，流式 ASR（`qwen-audio-3.1-asr-flash-streaming`）在真实管线中为增量转写，实际影响待 L2 真人联调确认。
5. **dashscope workspace 未配置警告**：TTS 走 legacy 共享网关仍可用，建议 Main 域配置 `DASHSCOPE_WORKSPACE` 获得工作区级网关。
6. **deepseek 账户 402**：`.env` 默认 `LLM_MODEL=deepseek-chat` 已欠费；brain 侧 live 评测/L2 入口均已显式锁 `qwen-flash`，Main 域如需 deepseek 需先充值。

## 10. M0 Schema 变更诉求

**无。** 全部改动在 brain 域现有契约内（GoalEvent 6 类、CallResult、CallTaskSpec 均未动）。

## 11. 资源收尾

- 本任务创建的后台评测进程 6 次（L2 e2e×5 + CI），全部一次性进程跑完自动退出，无残留；一次性 probe 脚本（TTS/ASR/延迟）位于 `/tmp`，可重建。
- 音频临时产物：`/tmp/t21-supplier-turn.wav`、`/tmp/t21-colloquial.wav`、`/tmp/t21-asr-roundtrip.wav`（可重建，系统清理）。
- 无常驻服务/端口/tmux 会话/worktree 创建。
- dashscope 配额消耗：L2 迭代 5 次全通跑 + probe 若干次（qwen-flash chat + asr + tts 各几十次调用），qwen-flash 余额正常（终验时 chat probe OK）。

## 12. 自动化测试实证（CI 终验）

`bash scripts/ci-inquiry-v2.sh --domain brain` → **ci_exit=0 全绿**：

```
=== [1/4] Ownership Guard (domain=brain) ===
[OK] Checked 12 changed file(s); 0 ownership violations.
=== [2/4] Compile & V2 Inquiry Test Suite ===
Ran 60 tests in 1.4s   OK (skipped=3)      # +6 T2.1 用例；skip=3 为 live 类默认跳过
=== [3/4] Baseline Zero-Regression Guard ===
Ran 9 tests OK / Ran 8 tests OK / 17 passed (node scripts/test-templates.cjs)
=== [4/4] Offline E2E Walking Skeleton Smoke Check ===
[OK] All gates passed for domain=brain.
```

live 专项（真实 qwen-flash，各跑通）：
- `--l2` L2 全通跑：四格表 4 offers 数字全对 + 三红线 0 违规 + 逐轮延迟表（§5）；
- ASR 音频往返：标准 7/7 + 口语修复 5/5（§6）；
- M1 基线刷新：L1 12 场景 live 11/12（唯一失败 S02 evidence 截断，与 M1 终验同款 qwen-flash 波动，按军团韧性原则如实记录不再迭代）。
