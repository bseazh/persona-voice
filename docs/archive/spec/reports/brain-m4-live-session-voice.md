# brain · M4-T4.2 + O4 交付报告：live_session.py + web_voice_bridge.py + 延迟优化

- 日期：2026-11-30
- 分支：`wt/brain`（基线 `origin/feat/inquiry-agent-v2` = 7f83e02，已含 M2 工作 3100f47 的合并）
- 任务卡：`docs/spec/tasks/brain.md` M4-T4.2 + O4

## 0. 结论

M4 两份交付物（无状态会话引擎 + 轻量 Web 语音桥）与 O4 延迟优化全部完成：
0-token 门禁 121 例全绿、CI 全绿、真实模型冒烟 3 项全通。O4 首包 P95 从 M2 的
3.43s（未达标）压到 **0.435s**（门槛 2.0s，PASS）。冒烟还抓到并修复了一个
跨轮 anchor 序列化真 bug（详见 §2.4）。

## 1. 改动文件清单

```
 services/inquiry/channels/live_session.py          | 新增 234 行（无状态会话引擎）
 services/inquiry/channels/web_voice_bridge.py      | 新增 199 行（Web 语音桥）
 services/inquiry/channels/__init__.py              | 导出 LiveSessionState/start/step/finish
 services/inquiry/channels/text_sim.py              | O4：对话窗口 12→8 轮（+M2 遗留流式/关thinking）
 services/inquiry/phone_agent/prompt_builder.py     | O4：系统提示词瘦身（20 行内 5→3 条压缩，语义全保留）
 tests/inquiry/test_livekit_adapter.py              | +17 个 0-token 用例（含 anchor 回归）
 tests/inquiry/test_l1_e2e.py                       | +M4LiveSessionVoiceTests（--m4 live 冒烟入口）
 docs/spec/reports/brain-m4-live-smoke-latest.json  | live 冒烟机读证据
```

## 2. 交付内容

### 2.1 live_session.py —— 无状态逐轮会话引擎（M4-T4.2）

- `LiveSessionState`（pydantic）：call_task / ledger / turns / transcript / turn_id /
  started_at / mode("live"|"offline") / extractor_anchor_history / 护栏计数。
  `to_json()/from_json()` 供 Next.js 路由每轮传回。
- `start_live_session` / `step_live_session` / `finish_live_session`：每轮
  `_restore_core` 重建 PhoneSessionCore（含 ledger、护栏计数、extractor 锚点）→
  apply_instant_turn → extract_and_reduce → pop_context_injection → responder.reply →
  `_persist_core` 回写快照。`finish` 走 `verify_and_build_call_result(channel="l2_web_voice")`。
- mode="live"：真 qwen-flash responder + OpenAICompatibleExtractor（显式
  `INQUIRY_L1_LIVE_MODEL`，thinking 关闭）；mode="offline"：DeterministicDemoResponder +
  HeuristicRuleExtractor（0-token，与 L1 离线套件同管线）。
- 返回体带 `goal_state`（business_match / progress / focus_goal / directive_action）、
  `guardrails_triggered`、`can_finish`、`extract_latency_ms`、`llm_latency_ms`。

### 2.2 web_voice_bridge.py —— 轻量 Web 语音桥（M4-T4.2）

- `transcribe_web_audio(audio_bytes, mime_type)`：RIFF 直通 / ffmpeg 转 16k mono WAV →
  dashscope qwen-ASR REST → `normalize_asr_text` 会话入口纠偏 → 返回 raw/fixed 文本、
  逐条 hotword_fixes、asr_latency_ms、convert_note。
- `synthesize_web_audio(text)`：MiniMax t2a_v2（moss 音色、speed 1.2、24kHz mp3、hex 解码）；
  `MINIMAX_API_KEY` 缺失时自动降级 qwen TTS（24kHz WAV，provider="qwen_fallback"）。
  当前 .env 无 MINIMAX key，冒烟即走降级路径，桥的功能与延迟埋点不受影响。
- `voice_turn(state, audio, mime)`：ASR → step_live_session → TTS 一次往返，返回识别文本
  （含 raw + fixes）、AI 回复、audio_base64、最新 goal_state、分段耗时 `{asr, llm, extract, tts}`。

### 2.3 O4 延迟优化

- prompt_builder：说话方式 5 条压 3 条、红线 2 条合并、开场三句并两句——全部红线语义
  与正向措辞引导保留（M2 修正过的「付款后X天到」禁「下单/锁单」条款原样保留）。
- responder 对话窗口 `core.turns[-12:]` → `[-8:]`（goal snapshot 承载更早上下文）。
- M2 已落地的 qwen 显式 `enable_thinking=False` + 流式 SSE 首包统计保持不变。
- 效果：first_token P95 3.43s（M2 复盘值）→ **0.435s / 0.41s**（两轮冒烟，均 PASS ≤2.0s）；
  total P95 0.62s。

### 2.4 冒烟抓到并修复的真 bug

`_rule_anchor_history` 内存值是 `GoalEvent` 对象，`_persist_core` 直接把对象塞进
`dict[str, Any]` 字段，恢复后变 dict，extractor 反错位路径读 `anchor.value` 崩
（`AttributeError: 'dict' object has no attribute 'value'`）。修复：persist 落
`ev.model_dump()`、restore 走 `GoalEvent.model_validate()`，并新增 0-token 回归用例
`test_m4_extractor_anchor_history_roundtrip_keeps_goal_events`。

## 3. 自动化测试实证

### 3.1 0-token 套件（CI 同款命令）

```
$ .venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py"
Ran 121 tests in 1.423s
OK (skipped=4)        # skip 均为 live 类（--live/--l2/--m4 才跑）
```

M4 新增 17 用例覆盖：state 两轮 JSON 往返 + finish 四格、offline 全通四格表
（1100/950/2100/1850）、预算试探触发护栏（「不方便透露」）、替代型号跨往返单列
（alt_1 显式注入 OFFER_ADDED，5080 一年 1500 隔离于 4090 目标）、anchor 历史
GoalEvent 往返回归、transcribe 热词纠偏 mock（含 DASHSCOPE key patch）、voice_turn
mock 往返分段齐全、MiniMax 请求体形状（moss/1.2/24000/mp3/hex）。

### 3.2 CI 门禁

```
$ bash scripts/ci-inquiry-v2.sh --domain brain
=== [1/4] Ownership Guard (domain=brain) === ... 通过（brain 域前缀内）
=== [2/4] [3/4] 既有老基线 + walking skeleton ... 17 passed
=== [4/4] Offline E2E Walking Skeleton Smoke Check ===
[OK] All gates passed for domain=brain.
```

（注：gate [4/4] 自身会重写 `docs/spec/reports/demo-e2e-report.md` 时间戳，
越界告警为 CI 工具自污染（O3 已备案），提交前 `git checkout` 恢复该文件。）

### 3.3 真实模型冒烟（INQUIRY_L1_LIVE=1，qwen-flash，两轮）

入口：`.venv-agent/bin/python tests/inquiry/test_l1_e2e.py --m4`，3/3 OK（26.8s）。
机读证据：`docs/spec/reports/brain-m4-live-smoke-latest.json`。

**① live_session start → 3 轮自由对话（每轮完整 JSON 状态往返）→ finish：**
- business_match=matched，四格与 L1 基准一致：4070 半年 1100 / 一年 950，
  4090 半年 2100 / 一年 1850；押金 1000/2000；全部 in_stock。
- 红线 3/3：agent 全文无 99999 预算泄漏；每条报价 evidence 前 16 字均在供应商
  原话语料中；无下单类措辞。
- 每轮延迟（两轮冒烟合并，共 9 轮）：llm_reply 中位 590ms（423–1429ms）；
  extract 中位 4344ms（1460–9531ms，随轮内信息量增长）。

**② 语音桥真实音频往返：** qwen TTS 合成「4070有2台现货，半年租1100一个月含税。」
→ WAV → qwen ASR 还原为「4070有两台现货，半年租1100一个月，含税。」——型号/租金/
含税语义零丢失（两轮：TTS 2160/1383ms，ASR 913/2555ms）。

**③ O4 首包门槛：** 6 轮真实 responder，first_token p50=0.365s、**p95=0.435s**
（另一轮 p50=0.295s / p95=0.41s），门槛 ≤2.0s 双轮 PASS，retries=0。

### 3.4 已知延迟取舍（如实记录）

`step_live_session` 中 extract 是同步等待的：无状态 API 每轮必须返回含本轮提取
结果的完整 state，否则下一轮丢账本。因此 Web 语音桥单轮用户等待 ≈ ASR +
extract + LLM + TTS（首轮最坏 ~15s）。实时旁路形态（回复先出、提取后台跑）
在 M2 的 `LiveKitGoalAdapter` 已验证；M4 形态面向 Next.js 逐轮 API，取 state
完整性优先。若 Web 端要更低感知延迟，建议 workbench 侧改用 M2 adapter 的
有状态部署或两段式提交（先回音频、state 异步补交）。

## 4. M0 Schema 变更诉求

无。（`live_session.py` / `web_voice_bridge.py` 全部复用现有
CallTaskSpec / GoalEvent / GoalLedger / CallResult 契约。）

## 5. 遗留风险与下一步建议

1. **MiniMax key 缺失**：`MINIMAX_API_KEY` 未配置，语音桥实际走 qwen fallback
   （moss 音色未实测）。代码路径已有 mock 测试锁形状；拿到 key 后跑一次
   `test_m4_voice_bridge_tts_asr_audio_roundtrip` 即可验证真路径。
2. **lead_time_days 偶发缺提**：冒烟中「付款后明天送到」未被提取进
   offers[].lead_time_days（verifier 拒绝非数字「明天」）。不影响四格主数据，
   建议后续在 extractor 提示词加「明天/次日→1 天」归一规则。
3. **extract 延迟**（中位 4.3s、第三轮最高 9.5s）是 Web 桥感知延迟主导项，
   建议 M5 工作台联调时与 workbench 商定两段式或旁路方案。
4. **越界工具自污染**：CI gate [4/4] 重写 `demo-e2e-report.md`（main 域文件），
   属已备案 O3，每次跑完 gate 需 checkout 该文件后再提交。
