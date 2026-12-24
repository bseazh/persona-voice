# CCGPT 3.0 语音 Skill 引擎与真机 P0 体验夜间交付总结

> **日期**：2026-12-24  
> **执行分支**：`feat/ccgpt-voice-skills`（隔离 Worktree `/Users/Apple/Documents/Project/persona-voice-ccgpt-skills`，主目录 `/Users/Apple/Documents/Project/persona-voice` 零改动，未合并 `main`，未发起任何真机拨号）  
> **设计规格**：`docs/superpowers/specs/2026-12-24-ccgpt-voice-skills-design.md`  
> **实施计划**：`docs/superpowers/plans/2026-12-24-ccgpt-voice-skills.md`

---

## 一、两条主线交付清单

### 主线 A：轻量事件-动作 `SkillEngine` + 模块化对话预设
1. **声明式 `SkillEngine`（`services/conversation/rules.py`、`services/conversation/call_state.py`）**：
   - 零 LiveKit 依赖，实现 5 个挂载点（`on_opening_asr`、`on_user_asr`、`on_barge_in`、`on_timer`、`on_ai_output`）、`AND`/`OR` 触发组合、`match_count` 上限、按命中次数分步动作（`steps`）以及按场景 `skill_overrides` 覆写开关与阈值；
   - `TurnPolicyEngine` 对外 100% 兼容并委托 `SkillEngine`，规则清单严格守住 `len(RULES) == 9 <= 10` 且保留原 `R-01..R-20` 完整溯源；
   - `CallSettings.from_env()` 统一收口 `VOICE_OPENING_LEAD_SILENCE_S`（默认 `0.8s`）、`VOICE_BARGE_IN_GUARD_S`（默认 `2.0s`）、`VOICE_BACKCHANNEL_MAX_CHARS`（默认 `2`）、`VOICE_VAD_TIMEOUT_S`（默认 `0.25s`），回合逻辑零裸 `os.getenv`。
2. **Slot 4 (`LineEvent`) 单次消费注意力注入（`services/conversation/context.py`、`services/conversation/turn.py`）**：
   - `CallState.pending_attention` 经 `assemble_turn_context` / `build_turn_system_messages` 单次消费写入 Slot 4（`【本轮注意】...`），同步进入 `turn_context_snapshot` 白盒快照（`chat_ctx["attention"]` 与 `slots["attention_fired"]`）；
   - LiveKit 持久化 `chat_ctx` 在下轮 `apply_to_livekit_chat_ctx` 前自动清理旧 `【本轮注意】`，杜绝跨轮残留。
3. **模块化 `conversation_presets` 与 `skill_overrides`（`services/task/schemas/prompt_config.py`、`services/conversation/prompt_builder.py`、`services/task/profiles/*.json`）**：
   - `PromptConfig` 新增 `conversation_presets`（默认 `["colloquial_short", "confirm_key_facts", "role_boundary"]`，另支持 `no_filler_stack`）与 `skill_overrides`（内置递归 `_VERBATIM_LINE_RE` 校验，禁止写死 ≥8 字整句台词）；
   - `SPOKEN_STYLE` 迁回 `services/conversation/prompt_builder.py`（`consultation_voice.py` 保留兼容重导出），遵守「提示词 3 点归属」；
   - 全开 4 预设 + 11 位 `colleague_wechat_id` 最坏情况下，静态系统提示词实测长度：`workstation_rental_dual = 1,195 字`、`plc_replacement = 1,147 字`，均严格 `<= 1,200` 字。

### 主线 B：真机通话体验 P0 四件套（`services/agent/` + 离线 `sim_call` 闭环）
1. **开场白 `0.8s` 静音前导 + 不可打断期间并行抓小助理（`opening_audio.py`、`agent.py`、`consultation_voice.py`）**：
   - `OpeningAudio` 默认在内存帧头部拼入 `0.8s` 16-bit PCM 静音前导（支持 `skill_overrides` / env 覆盖或设 `0` 关闭），磁盘 WAV 仍存纯 TTS 音频，切换静音时长零重合成且不污染 `duration_s` 指标；
   - `agent.py` 将 `discard_audio_if_uninterruptible` 置为 `False`，开场播放维持 `allow_interruptions=False` 同时通过 `user_input_transcribed` 并行送入 `VoiceController.handle_opening_transcript`；命中手机小助理 / 语音信箱 / 空号停机词库后 0ms `interrupt(force=True)` 取消开场、不播告别语秒挂、记 `call_disposition = "F_assistant"` 与 `HangupReason.VOICEMAIL`。
2. **每轮 AI 起手 `2s` 不打断保护 + 0ms `<=2` 字语气词防误打断（`rules.py`、`consultation_voice.py`、`agent.py`）**：
   - `is_non_interrupting_backchannel` 0ms 屏蔽 1~2 字听讲附和词（如「嗯嗯 / 好的 / 对对 / 明白」），严格放行 2 字实质问句与否定词（如「没有 / 不做 / 多少 / 哪位」）；
   - `ConsultationAssistant.should_block_barge_in` 叠加每轮 AI 起手 `2.0s` 保护窗（放行强暴躁与小助理紧急熔断），拦截假打断并记 `turn_policy_decision(action="block_interruption")`。
3. **分级暴躁 / 拒接熔断（`rules.py`、`turn.py`、`consultation_voice.py`、`call_loop.py`）**：
   - **0ms 硬熔断**：强暴躁/辱骂/投诉威胁（含非数字边界 `12321` 投诉语境，不误伤含 `12321` 的手机号/报价）→ 0ms 静音直挂标 `E_hostile`；明确打错号（守住「微信同号/不方便留私人电话」等 B2B 交接语句不误杀）→ 播极短歉意句「不好意思打错了，打扰了。」后立即挂断标 `F_wrong_number`；
   - **软引导不误杀**：普通全盘业务拒绝（如「只卖新机不做租赁」「不做工作站租赁」）不直挂，往 Slot 4 注入软引导注意力提醒主脑一句确认后礼貌收尾；B2B 部分拒绝（如「不做 4070，只做 4090，有现货」「外省不租，只做深圳本地」「单台不租，最少三台」）与合作免责（「包送不需要加钱」「地址先不用了先发配置单」）全部放行正常询价。
4. **垫词协同 + 异步 VAD 超时保护（`consultation_voice.py`、`agent.py`）**：
   - 当本轮由 Skill 播出 `canned_reply` 或已有前置音频（`canned_played_this_turn` / `_skill_audio_played_this_turn`）时，自动跳过超时文字垫音与 0ms 音频微垫音，杜绝叠音；
   - `TimeoutProtectedTurnDetector` + `observe_vad_inference_latency` 为异步 EOU/VAD 推理加可配置超时保护（默认 `0.25s`），超时立即返回兜底值 `1.0` 并记轻量 `vad_timeout_skipped` 事件，绝不阻塞实时音频流。

---

## 二、分步提交记录（均含 RED/GREEN 证据）

| Commit | 内容 |
|---|---|
| `3e29ceb` | `docs(plan): add CCGPT 3.0 voice skills and P0 pipeline implementation plan` |
| `6a3da45` | `feat(conversation): add declarative SkillEngine and P0 skill lexicons` |
| `02cee2d` | `fix(conversation): tighten 12321, private-phone, and B2B soft-reject guards` |
| `41b256c` | `feat(prompt): add modular conversation_presets and profile skill_overrides` |
| `e488985` | `feat(conversation): wire Slot 4 attention and graded turn hangup dispositions` |
| `ae72c9c` | `fix(conversation): strip stale Slot 4 attention from persistent LiveKit chat_ctx` |
| `1d5c1e2` | `feat(agent): add 0.8s opening lead silence and parallel F_assistant ASR intercept` |
| `4cd473d` | `feat(agent): add 2s barge-in guard, backchannel filter, filler sync, and VAD timeout guard` |
| `49c190f` | `feat(sim): wire CCGPT P0 scenarios into sim_call, tests, and repo docs` |

> 说明：依 `AGENTS.md` §4.8（需求变更先改规格再改测试），本次随新规格 `docs/superpowers/specs/2026-12-24-ccgpt-voice-skills-design.md` §3.3 & §4.3.1/§4.3.3 同步更新了 3 处旧预期：`test_brain_led_dialogue.py`（错号由 LLM 改为 0ms Skill 致歉直挂，业务不匹配仍走 LLM）、`turn_equivalence_golden.json` 仅 `E10_operator_end_and_wrong_number`（`E1..E9` 与 `E11` 零变化）、`test_opening_audio.py`（默认前导 0.8s 静音 40 帧 + 10 语音帧 = 50 帧，新增 `lead_silence_s=0` 复用缓存验证）。

---

## 三、全量验证结果

| 验证项 | 命令 | 结果 |
|---|---|---|
| Python 日常回归 | `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q` | `Ran 764 tests` — **OK (skipped=5)** |
| Python 全量回归 | `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q` | `Ran 839 tests` — **OK (skipped=12)** |
| Python 桥测试 | `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q` | `Ran 37 tests` — **OK** |
| 测试卫生检查 | `.venv-agent/bin/python scripts/check_repo.py test-hygiene` | `[OK]`（0 处切源码断言） |
| 文件地图检查 | `.venv-agent/bin/python scripts/check_repo.py map --check` | `[OK] docs/current/REPO_MAP.md 是最新的` |
| 文档路径检查 | `.venv-agent/bin/python scripts/check-doc-paths.py` | `[OK] all documented paths exist` |
| 离线模拟：开场小助理拦截 | `.venv-agent/bin/python scripts/sim_call.py --no-judge --script-file scripts/sim-scripts/ccgpt-01-opening-assistant.json` | `SIM_DONE total=1 ok=1 failed=0 hard_check_fail=0 seconds=0.0` |
| 离线模拟：2字语气词 + 部分拒绝不误杀 | `.venv-agent/bin/python scripts/sim_call.py --no-judge --script-file scripts/sim-scripts/ccgpt-02-backchannel-and-partial-reject.json` | `SIM_DONE total=1 ok=1 failed=0 hard_check_fail=0 seconds=8.0` |
| 离线模拟：强暴躁 0ms 直挂 | `.venv-agent/bin/python scripts/sim_call.py --no-judge --script-file scripts/sim-scripts/ccgpt-03-hostile-hangup.json` | `SIM_DONE total=1 ok=1 failed=0 hard_check_fail=0 seconds=0.0` |
| 30 题难场景回归 | `.venv-agent/bin/python scripts/eval_hard_scenarios.py` | `pass=29/30`（96.7%），`ttft_p50=579ms`，`avg_chars=22.4`，`avg_jaccard=0.035`，`robotic_hits=0`（S19 为模型偶发虚构微信号，已记录） |

---

## 四、明早白名单测试号（`19221659824`）4 个真机实测抽检步骤

> 前置：按 `docs/current/AGENT_PHONE_RUNBOOK.md` 完成五层放行检查，确认仅向白名单测试号 `19221659824` 拨号。

1. **抽检 1 — 开场白 `0.8s` 静音前导 + 并行抓小助理秒挂（`F_assistant`）**：
   - 拨通 `19221659824` 后立即接听，在 AI 正在播报开场白（前 1~2 秒）时，直接念：「您好，机主正在忙，小助理为您代接，请问有什么事？」
   - **预期**：① 接通后开场首字前有约 0.8s 缓冲不吃字；② 念到「小助理为您代接」瞬间开场白被立即切断、不播任何告别语秒挂；③ 通话事件中出现 `voice.call_disposition`（`disposition="F_assistant"`、`hook="on_opening_asr"`），`v2_call_result.hangup_reason == "voicemail"`。
2. **抽检 2 — AI 起手 `2s` 保护 + `<=2` 字语气词防误打断**：
   - 第二通拨通 `19221659824`，正常回应「喂，是的」，等 AI 开始说正文后：① 在 AI 开口 1 秒内轻声说「嗯好嘞」；② 在 AI 说话超过 2 秒后说「嗯嗯」「好的」「对对」。
   - **预期**：① 两种附和均不掐断 AI 播报，AI 顺畅说完本句；② 日志出现 `voice.turn_policy_decision`（`action="block_interruption"`、`reason="barge_in_start_guard_2s"` / `"backchannel_filter"`）；③ 若接着明确打断说「没有」或「你们要几台」，AI 正常停下接话。
3. **抽检 3 — 强暴躁 / 明确打错号 0ms 分级熔断（`E_hostile` / `F_wrong_number`）**：
   - 第三通（或分两通）分别测试：① 直接说「你们天天打骚扰电话有病吧，再打我报警投诉了，滚！」；② 另一通直接说「你打错了，不是这家公司」。
   - **预期**：① 强暴躁场景 0ms 静音直接挂断，零垫音、零废话，事件记 `disposition="E_hostile"`；② 明确打错号只播「不好意思打错了，打扰了。」且无叠音垫词，随后立刻挂断，事件记 `disposition="F_wrong_number"`。
4. **抽检 4 — B2B 部分拒绝不误杀 vs 全盘拒绝 Slot 4 软引导**：
   - 第四通正常开场后先说：「我们不做 4070，只做 4090，现在深圳有现货。」观察 AI 是否自然顺着问 4090 价格/交期（**绝不挂断、绝不触发拒绝软引导**）；
   - 随后另起一通说：「我们只做整机销售，完全不做工作站租赁。」观察 AI 白盒快照 `voice.turn_context_snapshot` 是否在当轮 Slot 4 注入 `【本轮注意】`，AI 用一句简短大白话确认后礼貌告别收尾，且下一轮若继续对话该注意已被单次消费清空。
