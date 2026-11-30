# 子域任务卡：Brain & QA 域（Milestone 4 · T4.2 + O4）

- **所属分支**：`wt/brain`
- **必读 SPEC**：`docs/spec/M4-live-agent-and-web-voice.md` 第 2.2 节、`docs/spec/OWNERSHIP.json`
- **允许修改目录**：`services/inquiry/goal_manager/`、`services/inquiry/phone_agent/`、`services/inquiry/channels/`、`tests/inquiry/test_*.py`、`docs/spec/reports/brain-*`（**严禁修改 `schemas/` 或 `web/`**）

## 任务目标
1. **实现有状态逐轮活会话引擎 `services/inquiry/channels/live_session.py`**：
   - `LiveSessionState` 支持 JSON 序列化/反序列化，暴露 `start_live_session`、`step_live_session`、`finish_live_session`；
   - 支持 `mode="live"`（真大模型 `OpenAICompatibleResponder` + `OpenAICompatibleExtractor`，默认关闭 thinking）与 `mode="offline"`（确定性单测）。
2. **实现零部署轻量网页语音桥 `services/inquiry/channels/web_voice_bridge.py`**：
   - `transcribe_web_audio(audio_bytes, mime_type)`：走现有千问 ASR + `asr_hotwords.py` 纠偏（必要时用 ffmpeg 转 16k WAV）；
   - `synthesize_web_audio(text)`：走 MiniMax `moss` 24k 语速 1.2，返回 base64 音频；
   - `voice_turn(state, audio_bytes, mime_type)`：单次往返返回识别文本、AI 回复、音频 base64、最新 `goal_state` 与分段耗时（ASR/LLM/TTS）。
3. **收掉 O4 延迟优化**：瘦身 `prompt_builder.py` 并收紧 responder 对话窗口至最近 8 轮，验证首包延迟 P95 ≤ 2.0s。

## 验收与交付
1. 补充 0-Token 单测覆盖 `live_session` 跨轮状态往返与 `web_voice_bridge` Mock 往返；
2. 跑通 `bash scripts/ci-inquiry-v2.sh --domain brain`；
3. 写标准交付报告 `docs/spec/reports/brain-m4-live-session-voice.md`（附真实模型 3 轮自由对话与语音往返实测耗时）并 `git push origin wt/brain`。
