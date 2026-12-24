# CCGPT P1：大脑与语音增强交付报告

> **日期**：2026-12-24  
> **交付分支**：`feat/ccgpt-p1-brain-voice`（独立 worktree `/Users/Apple/Documents/Project/persona-voice-p1-brain-voice`，主目录 `/Users/Apple/Documents/Project/persona-voice` 零改动，未合并/推送 `main`，未发起真机拨号）  
> **依据计划**：`docs/superpowers/plans/2026-12-24-ccgpt-p1-brain-and-voice.md`  
> **并行隔离（与 P2 零冲突）**：`services/conversation/rules.py`、`services/conversation/skill_registry.py`、`services/agent/runtime_overrides.py`、`services/agent/filler_audio.py`、`web/` 均 **0 改动**；P3 `qa_reports`/`eval_runs` 表均 **0 改动**。

---

## 一、核心交付清单（Task 1–5）

1. **Task 1 — 实时画像旁路（`services/conversation/call_state.py`、`services/conversation/context.py`）**
   - 新增冻结数据类 `CallerProfile(gender, confidence, title_hint)` 与保守推理函数 `infer_caller_profile(lines, *, explicit_hint=None)`：显式/自报明确性别（如「王女士」「李先生」）置信度 `>= 0.9`；中性称呼（如「张总」）与模糊开场（如「喂，哪位？」）严格返回 `gender="unknown"`, `confidence < 0.7`，绝不瞎猜性别。
   - `CallSettings` 新增 `backchannel_enabled`（`VOICE_BACKCHANNEL_ENABLED`，默认 `False`）；`CallState` 新增 `caller_profile`、`backchannel_count`、`tts_chars_total`、`tts_cost_cny_est`。
   - `SituationCard`（Slot 3）仅在 `confidence >= 0.7 and title_hint` 时注入 `对方称呼：...`；静态系统提示词零膨胀（仍 `<= 1,200` 字）。
2. **Task 2 — 热词自动抽取 + 8kHz ASR 多引擎 Adapter（`services/task/main_agent/intake.py`、`services/agent/qwen_streaming_stt.py`）**
   - 新增 `extract_asr_hotwords(task_spec, *, max_words=100)`（兼容 `InquiryTaskSpec` / `CallTaskSpec` / `dict`，保留 `RTX 4070`/`S7-1200 G2` 复合型号与完整供应商名，过滤单字/标点/停用词、大小写不敏感去重、硬顶 `<= 100` 词）。
   - 新增 `AsrAdapterInfo` 与 `create_asr_adapter(provider, *, hotwords=None, env=None)`（支持 `qwen` / `tencent_8k` / `funasr` / `mock`，缺密钥或端点时优雅回退 `mock` 且绝不抛异常，透传热词并校验记录 `last_latency_ms`）。
3. **Task 3 — 跨通供应商记忆（`services/task/runtime/checkpointer.py`、`services/conversation/supplier_memory.py`、`services/conversation/context.py`）**
   - 复用现有 SQLite 数据库新增 `supplier_memories` 表与幂等 CRUD（`save_supplier_memory` / `get_supplier_memory`），合并 `facts` 并保序去重 `calls`。
   - 填满现有 `supplier_memory.py` 契约（保留 `STATUS_NOT_IMPLEMENTED` 与 `SupplierMemory` 向后兼容），支持 `ttl_days=30` 过期忽略、空号码保护及 DB 异常 0ms 降级。
   - `SituationCard` 仅在 `status == "ok"` 且非空时注入 `历史记忆：...`。
4. **Task 4 — 外部工具「加载中语音」+ 倾听附和（`services/agent/consultation_voice.py`）**
   - 新增 `run_with_loading_voice(coro, *, delay_s=0.6, speak_fn, phrase="稍等我查一下哈")`：工具快返回时立即取消延迟任务（0 次废话），慢返回时最多触发 1 次（兼容同步/异步 `speak_fn`），工具异常时取消延迟任务并透传原异常。
   - 新增 `BackchannelController`（`max_per_call=8`、`min_user_speaking_s=6.0`、`min_interval_s=5.0`、短语 `<= 6` 字、相邻不重复），挂载到 `ConsultationAssistant.maybe_emit_backchannel`（默认由 `VOICE_BACKCHANNEL_ENABLED=0` 关闭）。
5. **Task 5 — TTS 延迟开关 + 气泡级 `asr_latency_ms` 与单通成本（`services/agent/minimax_tts.py`、`services/conversation/archive.py`）**
   - 新增 `TtsOptions(numeric_normalization=False, dynamic_sound_tags=False)`（`estimated_extra_latency_ms` 开启动态标签报 `150ms`，默认 `0ms`）与 `estimate_tts_cost_cny(chars, *, unit_price_per_1k_chars=0.03)`。
   - `archive.py::build_turn_trace` 透出单轮 `asr_latency_ms`（兼容既有 `turn_trace_fixture.json`）；新增 `summarize_call_telemetry` 输出 `tts_chars_total` 与 `tts_cost_cny_est`（精确对齐 P3 `web/lib/inquiry-v2/call-archive.ts` 字段名），并同步 `docs/ARCHITECTURE_INDEX.md` 与 `docs/current/REPO_MAP.md`。

---

## 二、分步提交记录（含 RED / GREEN 证据）

| Commit | 摘要 |
|---|---|
| `841b5da` | `feat(brain): add realtime caller profile sidecar with confidence gating` |
| `3de8ded` | `feat(asr): add auto hotword extraction and pluggable 8k ASR adapter` |
| `11b0aba` | `feat(memory): wire SQLite-backed cross-call supplier_memory with TTL` |
| `78a41f3` | `feat(voice): add tool loading_voice and capped backchanneling controller` |
| `214adbd` | `feat(telemetry): add TTS options/cost and archive asr_latency_ms/tts_cost_cny_est` |

> 说明：依 `AGENTS.md` §4.8，随 P1 Task 3 实现 `supplier_memory.get`，仅同步更新 `tests/inquiry/test_conversation_stubs.py::SupplierMemoryStubTests`（`ScoreCallStubTests` 未动），并在 Task 3 提交与终审后补加临时 `db_path` 隔离避免污染默认库。

---

## 三、全量门禁验收结果

| 门禁项 | 命令 | 结果 |
|---|---|---|
| Python 日常回归 | `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q` | `Ran 796 tests` — **OK (skipped=5)** |
| Python 全量回归 | `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q` | `Ran 881 tests` — **OK (skipped=12)** |
| Python 桥测试 | `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q` | `Ran 43 tests` — **OK** |
| 仓库卫生三项 | `scripts/check_repo.py test-hygiene` / `map --check` / `check-doc-paths.py` | 全部 **`[OK]`** |
