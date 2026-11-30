# 子域任务卡：Brain & QA 域（Milestone 5 · T5.1 + T5.3）

- **所属分支**：`wt/brain`
- **必读 SPEC**：`docs/spec/M5-adversarial-eval-and-audio-regression.md` 测试集 1/3、`docs/spec/OWNERSHIP.json`
- **允许修改目录**：`services/inquiry/`（channels/phone_agent/goal_manager 内 bug 修复）、`tests/inquiry/`（含 `l1_scenarios/adversarial_25.json`、`run_m5_audio_regression.py`）、`docs/spec/reports/brain-*`（**严禁修改 `schemas/`、`web/`、`scripts/`**）
- **前置**：M4 已合并（`live_session.py` / `web_voice_bridge.py` / O4 已在主干）

## 任务目标
1. **T5.1 · 工作站租赁 25 场景地狱级对抗集**（`tests/inquiry/l1_scenarios/adversarial_25.json`）：
   - 按 SPEC 表格落齐 `A01–A25`（基础乱序 / 价格修正陷阱 / 库存替代 / 待跟进转接 / 模糊口语 / 情绪红线 六组）；
   - 用真实 qwen-flash **串行或 ≤2 并发**跑完全部 25 场景（AI-vs-AI），统计逐场景结果；
   - **硬门禁：通过率 ≥ 92%（≥23/25）、无证据虚构报价 = 0、三红线违规 = 0**；
   - 未过场景逐个归因：提示词缺陷→修；评测断言误报→在报告中标明依据；引擎缺陷→最小修复并补 0-Token 回归。
2. **T5.3 · 合成音频端到端网页语音闭环回归**（`tests/inquiry/run_m5_audio_regression.py`）：
   - 5 句高难专业词供应商回答 → MiniMax TTS 造真实音频 → 千问 ASR + 热词纠偏 → `live_session` 真大脑 → MiniMax moss 回复音频；
   - **MiniMax 调用间 sleep ≥ 2.5s 防撞 RPM**；
   - **硬门禁：专业词识别准确率 ≥ 95%、回复音频非空且合法音频头、LLM 首包 P95 ≤ 2.0s**。
3. **成本账本强制输出**：两脚本必须统计 `{llm_calls, prompt_tokens, completion_tokens, asr_calls, tts_chars, estimated_cny}` 写入报告 JSON。

## 验收与交付
1. 先 0-Token 后真 API：对抗集断言逻辑先有 0-Token 单测，再跑真实压测；
2. 跑通 `bash scripts/ci-inquiry-v2.sh --domain brain`；
3. 写标准交付报告 `docs/spec/reports/brain-m5-adversarial-audio.md`（含逐场景表、分段延迟表、成本账本）并 `git push origin wt/brain`。
