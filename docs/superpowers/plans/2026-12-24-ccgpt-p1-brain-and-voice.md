# CCGPT P1：大脑与语音增强 TDD 详尽实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task. Strictly follow `superpowers:test-driven-development` (RED → GREEN → REFACTOR) and `superpowers:systematic-debugging`. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 `persona-voice` 补齐 CCGPT 3.0 大脑层与语音交互层的全部剩余关键能力：实时画像旁路（`{{llm_gender}}`/称呼适配）、热词自动抽取与 8kHz ASR Adapter、填满现有 `supplier_memory.py::SupplierMemory / get` 跨通记忆、外部工具「加载中语音」、可选倾听附和（Backchanneling ≤8 次），以及 TTS 延迟开关与气泡级 `asr_latency_ms` / `tts_cost_cny_est` 遥测（直接喂给已合入 `main` 的 P3 `/consult-v2/calls` 展示）。

**Architecture:** 全部能力以可开关、零破坏方式挂在现有模块上；严格复用 `services/conversation/supplier_memory.py` 的现有 `SupplierMemory` / `get()` 签名与 `services/task/runtime/checkpointer.py` 同库加表 `supplier_memories`；所有第三方依赖（腾讯云 `8k_zh_large` / 千问 3.1 / FunASR / 动态声音标签）走 Adapter + Mock 默认实现，确保离线 CI 100% 绿灯。

**Tech Stack:** Python 3.11+、unittest、Pydantic v2、SQLite、LiveKit Agents。

**Spec:**
- 总路线图：`docs/superpowers/plans/2026-12-24-ccgpt-full-alignment-roadmap.md`
- 前置基线：`main@2fe9e23`（已含 P0 SkillEngine 与 P3 质检/雷达图/Calls 详情抽屉）

## Global Constraints

1. **契约兼容铁律**：必须复用并填满 `services/conversation/supplier_memory.py` 的 `SupplierMemory` 与 `get(phone, *, task_id=None)` 签名（无记录返回 `status="missing"`，不伪造记忆）；禁止新建平行记忆模块。
2. **存储单一来源**：复用 SQLite `services/task/runtime/checkpointer.py` 加 `supplier_memories` 表（只加表与方法，不动 P3 已有的 `qa_reports`/`eval_runs` 表）。
3. **精简系统头红线**：静态系统头整通仍严格 `<= 1,200` 字；画像称呼与跨通记忆仅在有高置信度事实时注入，低置信度留空。
4. **并行边界（与 P2 正交）**：**禁止修改** `services/conversation/rules.py`、`services/conversation/skill_registry.py`、`services/agent/runtime_overrides.py`、`services/agent/filler_audio.py`、`web/`。
5. **测试卫生与安全红线**：严格 RED → GREEN → REFACTOR；禁止切源码式测试（`test-hygiene` 必过）；禁止依赖公网付费 ASR/TTS；严禁推 `main` 或拨打任何电话。

## Review Focus

1. **称呼猜错风险**：仅凭「喂，哪位？」或模糊/中性输入，必须返回 `gender="unknown"`, `title_hint=""`，绝不能把女士猜成先生。
2. **热词污染 ASR**：超长规格列表含重复词、标点脏词或单字通用词（「的/了/有/是」）时，必须过滤单字、去重并硬顶 `<= 100` 词。
3. **工具快返回不废话**：外部工具/KB 在 `delay_s`（默认 `0.6s`）内快速返回时，必须取消「加载中语音」任务，绝不多说一句「稍等我查一下」。
4. **倾听附和上限与不重复**：整通最多 `8` 次、每条 `<= 6` 字、相邻两次不得重复、对方未说满 `6.0s` 不触发。
5. **跨通记忆降级**：陌生号码返回 `status="missing"`，超过 `ttl_days=30` 的过期记录不得注入，查询异常时 0ms 降级。

---

## File Structure

- Modify: `services/conversation/call_state.py` — 新增 `CallerProfile`、`caller_profile`、`backchannel_count`、`tts_chars_total`、`tts_cost_cny_est` 及 `CallSettings` 开关。
- Modify: `services/conversation/context.py` — 在 Slot 3 `SituationCard` 安全注入高置信度称呼提示与跨通记忆摘要。
- Modify: `services/conversation/supplier_memory.py` — 填满 `get(phone, *, task_id=None)` 与新增 `record(...)`，接入 SQLite `supplier_memories`。
- Modify: `services/task/runtime/checkpointer.py` — 新增 `supplier_memories` 表及 `save_supplier_memory` / `get_supplier_memory`。
- Modify: `services/task/main_agent/intake.py` — 新增 `extract_asr_hotwords(task_spec, *, max_words=100) -> list[str]`。
- Modify: `services/agent/qwen_streaming_stt.py` — 新增 `AsrEngineAdapter`、`create_asr_adapter(...)`（支持 `qwen` / `tencent_8k` / `funasr` / `mock` + `hotwords` + `asr_latency_ms` 上报）。
- Modify: `services/agent/minimax_tts.py` — 新增 `TtsOptions`（`numeric_normalization=False`, `dynamic_sound_tags=False`）、`estimated_extra_latency_ms` 与 `estimate_tts_cost_cny`。
- Modify: `services/agent/consultation_voice.py` — 新增 `run_with_loading_voice`、`BackchannelController` 并汇总上报气泡级 `asr_latency_ms` 与整通 `tts_cost_cny_est`。
- Modify: `services/conversation/archive.py` — 在 `build_turn_trace` 输出单轮 `asr_latency_ms` 与整通 `tts_chars_total` / `tts_cost_cny_est`。
- Test: `tests/inquiry/test_ccgpt_p1_brain_voice.py`、`tests/test_ccgpt_p1_agent_adapters.py`（并按 `AGENTS.md` §4.8 在实现 `supplier_memory.get` 后同步更新 `tests/inquiry/test_conversation_stubs.py::SupplierMemoryStubTests` 并在 commit 说明中明示）。

---

### Task 1: 实时画像旁路（`{{llm_gender}}` / 称呼适配）

**Files:**
- Modify: `services/conversation/call_state.py`
- Modify: `services/conversation/context.py`
- Test: `tests/inquiry/test_ccgpt_p1_brain_voice.py`

**Interfaces:**
- Produces: `CallerProfile(gender: Literal["male", "female", "unknown"], confidence: float, title_hint: str)`
- Produces: `infer_caller_profile(lines: list[str], *, explicit_hint: str | None = None) -> CallerProfile`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败测试 `tests/inquiry/test_ccgpt_p1_brain_voice.py`**
  - `test_infer_caller_profile_ambiguous_returns_unknown`：`["喂，哪位？"]` → `gender=="unknown"`, `confidence < 0.7`, `title_hint==""`
  - `test_infer_caller_profile_explicit_female_and_male`：`explicit_hint="王女士"` → `("female", ">=0.9", "王女士")`；`"张总"` → `("unknown", "<0.7", "张总")`；`"李先生"` → `("male", ">=0.9", "李先生")`
  - `test_context_injects_title_hint_only_when_confident_and_stays_under_1200`
- [ ] **Step 2: 跑测试确认 RED**
- [ ] **Step 3: 最小实现 `CallerProfile` 与 `infer_caller_profile` 并接入 `CallState` + `context.py`。**
- [ ] **Step 4: 跑测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(brain): add realtime caller profile sidecar with confidence gating"`

---

### Task 2: 热词自动抽取 + 8kHz ASR 多引擎 Adapter

**Files:**
- Modify: `services/task/main_agent/intake.py`
- Modify: `services/agent/qwen_streaming_stt.py`
- Test: `tests/inquiry/test_ccgpt_p1_brain_voice.py`
- Test: `tests/test_ccgpt_p1_agent_adapters.py`

**Interfaces:**
- Produces: `extract_asr_hotwords(task_spec, *, max_words: int = 100) -> list[str]`
- Produces: `create_asr_adapter(provider: str, *, hotwords: list[str] | None = None, env: dict[str, str] | None = None) -> AsrAdapterInfo`（`provider` 支持 `"qwen" | "tencent_8k" | "funasr" | "mock"`，无密钥回退 `"mock"` 且不抛异常）

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败测试**
  - `test_extract_asr_hotwords_dedups_filters_single_chars_and_caps_100`（含 150 个词+重复词+单字+标点 → 长度 `<=100`、无重复、无单字、包含 `RTX 4070`/`4090`/品牌名）
  - `test_create_asr_adapter_tencent_8k_falls_back_gracefully_without_key`（`env={}` → `fallback_used==True`, `effective_provider=="mock"`, 不抛异常）
  - `test_create_asr_adapter_preserves_hotwords_and_records_latency_ms`
- [ ] **Step 2: 跑测试确认 RED**
- [ ] **Step 3: 实现 `extract_asr_hotwords` 与 `create_asr_adapter`。**
- [ ] **Step 4: 跑测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(asr): add auto hotword extraction and pluggable 8k ASR adapter"`

---

### Task 3: 跨通供应商记忆（填满现有 `supplier_memory.py` 契约）

**Files:**
- Modify: `services/task/runtime/checkpointer.py`
- Modify: `services/conversation/supplier_memory.py`
- Modify: `services/conversation/context.py`
- Modify: `tests/inquiry/test_conversation_stubs.py`（仅同步更新 `SupplierMemoryStubTests`）
- Test: `tests/inquiry/test_ccgpt_p1_brain_voice.py`

**Interfaces:**
- Consumes: `checkpointer.py` SQLite（新增 `supplier_memories(phone, task_id, facts_json, calls_json, summary, disposition, updated_at)` 表）
- Produces: 保持 `SupplierMemory` 与 `get(phone, *, task_id=None, db_path=None, ttl_days=30)` 签名兼容，新增 `record(phone, *, call_id, facts, summary="", disposition="", task_id=None, db_path=None)`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败测试**
  - `test_supplier_memory_missing_phone_returns_missing_status`
  - `test_supplier_memory_record_and_recall_merges_calls_and_facts`（同号码记 2 通 → `calls` 含 2 个编号且 `facts` 合并）
  - `test_supplier_memory_expired_record_ignored_after_ttl`
  - `test_supplier_memory_db_error_degrades_gracefully_without_raising`
- [ ] **Step 2: 跑测试确认 RED**
- [ ] **Step 3: 实现 SQLite 表、CRUD 与 `supplier_memory.get / record`。**
- [ ] **Step 4: 跑测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(memory): wire SQLite-backed cross-call supplier_memory with TTL"`

---

### Task 4: 外部工具「加载中语音」+ 倾听附和（Backchanneling ≤8）

**Files:**
- Modify: `services/agent/consultation_voice.py`
- Modify: `services/conversation/call_state.py`
- Test: `tests/test_ccgpt_p1_agent_adapters.py`

**Interfaces:**
- Produces: `async def run_with_loading_voice(coro, *, delay_s: float = 0.6, speak_fn, phrase: str = "稍等我查一下哈")`
- Produces: `BackchannelController(max_per_call: int = 8, min_user_speaking_s: float = 6.0, min_interval_s: float = 5.0)` with `maybe_emit(speaking_duration_s: float, now: float) -> str | None`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败测试**
  - `test_loading_voice_skipped_when_tool_finishes_fast`（`0.05s` 返回 → `speak_calls == 0`）
  - `test_loading_voice_fires_once_when_tool_is_slow`（`0.3s` 且 `delay_s=0.05` → `speak_calls == 1`, 返回真实结果）
  - `test_backchannel_waits_6s_caps_at_8_and_never_repeats_adjacent`（`<6s` 返回 `None`；`>=6s` 返回 `<=6` 字短附和；连调 12 次只发出 8 次且无相邻重复）
- [ ] **Step 2: 跑测试确认 RED**
- [ ] **Step 3: 实现两个组件并挂载到 `ConsultationAssistant`（`VOICE_BACKCHANNEL_ENABLED=0` 默认关）。**
- [ ] **Step 4: 跑测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(voice): add tool loading_voice and capped backchanneling controller"`

---

### Task 5: TTS 延迟开关 + 气泡级 `asr_latency_ms` 与单通成本（对接 P3 Calls 页）

**Files:**
- Modify: `services/agent/minimax_tts.py`
- Modify: `services/conversation/archive.py`
- Test: `tests/test_ccgpt_p1_agent_adapters.py`
- Test: `tests/inquiry/test_ccgpt_p1_brain_voice.py`

**Interfaces:**
- Produces: `TtsOptions(numeric_normalization: bool = False, dynamic_sound_tags: bool = False)` with `estimated_extra_latency_ms` property（`dynamic_sound_tags=True` 为 `150`, 默认 `0`）
- Produces: `estimate_tts_cost_cny(chars: int, *, unit_price_per_1k_chars: float = 0.03) -> float`
- Consumes: `archive.py::build_turn_trace` 在每轮摘要里透出 `asr_latency_ms`，在汇总里透出 `tts_chars_total` 与 `tts_cost_cny_est`（精确匹配 P3 `web/lib/inquiry-v2/call-archive.ts` 已支持的字段名！）

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败测试**
  - `test_tts_options_default_off_and_dynamic_tags_report_150ms`
  - `test_estimate_tts_cost_cny_handles_zero_and_negative_safely`
  - `test_build_turn_trace_surfaces_asr_latency_ms_and_tts_cost`
- [ ] **Step 2: 跑测试确认 RED**
- [ ] **Step 3: 实现并跑全量门禁：**
  - `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
  - `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`
  - `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q`
  - `.venv-agent/bin/python scripts/check_repo.py test-hygiene`
  - `.venv-agent/bin/python scripts/check_repo.py map`（同步 `docs/ARCHITECTURE_INDEX.md`）
  - `.venv-agent/bin/python scripts/check-doc-paths.py`
- [ ] **Step 4: 提交交付报告 `docs/reports/2026-12-24-ccgpt-p1-delivery.md` 并 `git push -u origin feat/ccgpt-p1-brain-voice`（绝不推 `main`、绝不拨号）。**
