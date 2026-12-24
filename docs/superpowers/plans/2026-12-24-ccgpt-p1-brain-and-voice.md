# CCGPT P1：大脑与语音增强 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 `persona-voice` 补齐 CCGPT 3.0 大脑层与语音交互层的全部剩余关键能力：实时画像旁路（`{{llm_gender}}`/称呼适配）、热词自动抽取与 ASR 绑定、外部工具「加载中语音」、跨通供应商记忆、倾听附和（Backchanneling）、8kHz 电话 ASR Adapter，以及气泡级 ASR 耗时与单通 TTS 成本遥测。

**Architecture:** 所有增强全部以可开关、零破坏的方式挂在现有 `services/conversation/`、`services/agent/` 与 `services/task/` 底座上：外部厂商依赖（8k ASR、声音标签、数值规范化）统一走 Adapter 接口与 Mock 默认实现，确保离线环境 100% 可测；新增运行时上下文继续通过 `context.py` 4 槽位装配并守住静态系统头 `<= 1,200` 字。

**Tech Stack:** Python 3.11+、unittest、Pydantic v2、LiveKit Agents、SQLite（复用 `services/task/runtime/checkpointer.py`）、`services/conversation/supplier_memory.py`。

**Spec:** `docs/superpowers/plans/2026-12-24-ccgpt-full-alignment-roadmap.md`

## Global Constraints

- 保留两脑分离、`GoalLedger`、统一 4 槽位上下文与 `de_robotize.py` 流式去机器腔。
- 静态系统提示词整通仍严格 `<= 1,200` 字；业务话术与预设只允许留在 `services/task/profiles/*.json`、`services/conversation/prompt_builder.py`、`services/conversation/context.py`。
- 不新增切源码式测试（`scripts/check_repo.py test-hygiene` 必过）；严格 TDD（RED → GREEN → Commit）。
- 无第三方 ASR/TTS Key 时自动回退现有默认引擎或 Mock Adapter，禁止启动失败。
- 未经用户确认严禁向任何陌生号码拨号。

## Review Focus

- 实时画像旁路置信度低（如模糊音色或中性声音）时，必须保持 `unknown` 不乱猜称呼，避免把女士叫先生。
- 热词抽取遇到超长型号列表或含标点脏词时，必须去重、截断上限（≤100 词）且过滤单字通用词，避免拖慢 ASR。
- 外部工具「加载中语音」如果工具在 `0.5s` 内快速返回，必须取消播报避免多说一句废话。
- 倾听附和（Backchanneling）在整通上限 8 次后必须静默不再插入，且绝不能打断对方正常讲话。
- 跨通记忆在陌生号码（无历史记录）或记忆查询超时时，必须 0ms 降级为空字符串，绝不阻塞接通。

---

## File Structure

- Modify: `services/conversation/call_state.py` — 新增 `caller_gender` / `caller_title_hint` / `backchannel_count` / `tts_chars_total` / `tts_cost_cny_est` 等运行态字段与 `CallSettings` 开关。
- Modify: `services/conversation/context.py` — 在 Slot 3 `SituationCard` / 模板渲染中注入实时画像称呼提示与跨通记忆摘要（严格控制字数）。
- Modify: `services/conversation/supplier_memory.py` — 从占位接口实现基于 SQLite `checkpointer.py` 的轻量跨通记忆读写（支持 TTL 与超时降级）。
- Modify: `services/task/main_agent/intake.py` — 新增 `extract_asr_hotwords(task_spec) -> list[str]` 并随 `CallTaskSpec` 或配置透出。
- Modify: `services/agent/qwen_streaming_stt.py` — 增加 ASR Provider Adapter 协议与 `tencent_8k` / `qwen31` / `funasr` / `mock` 可插拔抽象，支持接收 `hotwords: list[str]` 与上报 `asr_latency_ms`。
- Modify: `services/agent/consultation_voice.py` — 支持工具 `loading_voice` 延迟触发与快速取消、可选 `BackchannelEmitter`（对方长讲述 >6s 时轻插短附和 ≤8 次）、上报每轮 `asr_latency_ms` 与单通 TTS 成本汇总。
- Modify: `services/agent/minimax_tts.py` — 增加可选 `enable_numeric_normalization` / `enable_dynamic_sound_tags` 开关（默认均 `False`，并在事件元数据里显式记录预估延迟代价）与字符计费统计。
- Test: `tests/inquiry/test_ccgpt_p1_brain_voice.py`（纯 Python 逻辑全覆盖）、`tests/test_ccgpt_p1_agent_adapters.py`（ASR/TTS/Backchannel/loading_voice 单元与异步行为测试）。

---

### Task 1: 实时画像旁路（`{{llm_gender}}` / 称呼适配）

**Files:**
- Modify: `services/conversation/call_state.py`
- Modify: `services/conversation/context.py`
- Test: `tests/inquiry/test_ccgpt_p1_brain_voice.py`

**Interfaces:**
- Produces: `infer_caller_profile(transcript_lines: list[str], *, explicit_hint: str | None = None) -> CallerProfile`（dataclass: `gender: Literal["male", "female", "unknown"]`, `confidence: float`, `title_hint: str`）
- Consumes: `CallState.caller_profile`（在 `context.py` Slot 3 渲染，低置信度 `< 0.7` 留空不输出）

- [ ] **Step 1: Write failing tests** in `tests/inquiry/test_ccgpt_p1_brain_voice.py`:
  - `test_infer_caller_profile_returns_unknown_on_ambiguous_text`（输入 `["喂，哪位？"]` 断言 `gender == "unknown"`, `title_hint == ""`）
  - `test_infer_caller_profile_uses_explicit_surname_hint`（输入 `explicit_hint="王女士"` 断言 `gender == "female"`, `title_hint == "王女士"`）
  - `test_context_injects_title_hint_only_when_confident`（置信度 `<0.7` 不出现称呼提示；`>=0.7` 出现且系统头总长仍 `<= 1200`）
- [ ] **Step 2: Run test to verify failure**
  Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_ccgpt_p1_brain_voice -v`
  Expected: FAIL (`infer_caller_profile` not defined)
- [ ] **Step 3: Implement `CallerProfile` & `infer_caller_profile` and wire into `CallState` + `context.py`.**
- [ ] **Step 4: Run tests to verify pass**
  Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_ccgpt_p1_brain_voice -v`
  Expected: PASS
- [ ] **Step 5: Commit**
  `git add services/conversation/call_state.py services/conversation/context.py tests/inquiry/test_ccgpt_p1_brain_voice.py && git commit -m "feat(brain): add realtime caller profile sidecar with confidence gating"`

---

### Task 2: 热词自动抽取 + ASR 8kHz 多引擎 Adapter

**Files:**
- Modify: `services/task/main_agent/intake.py`
- Modify: `services/agent/qwen_streaming_stt.py`
- Test: `tests/inquiry/test_ccgpt_p1_brain_voice.py`
- Test: `tests/test_ccgpt_p1_agent_adapters.py`

**Interfaces:**
- Produces: `extract_asr_hotwords(task_spec, *, max_words: int = 100) -> list[str]`
- Produces: `AsrEngineAdapter` protocol + `create_asr_adapter(provider: str, *, hotwords: list[str], env: dict[str, str] | None = None)` supporting `"qwen"`, `"tencent_8k"`, `"funasr"`, `"mock"`（无对应 API Key 时回退 `"mock"`/`"qwen"` 并记录告警事件）

- [ ] **Step 1: Write failing tests** covering:
  - 抽取品牌名、型号（`RTX 4070` / `RTX 4090` / `ThinkStation` / `汇川`）、供应商简称；过滤单字通用词、去重、硬顶 `<= 100` 词；
  - `create_asr_adapter("tencent_8k", hotwords=[...], env={})` 在缺密钥时优雅降级且不抛异常；
  - 每次识别事件记录 `asr_latency_ms` 数字指标。
- [ ] **Step 2: Run tests to verify failure**
  Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_ccgpt_p1_brain_voice tests.test_ccgpt_p1_agent_adapters -v`
  Expected: FAIL
- [ ] **Step 3: Implement `extract_asr_hotwords` and `AsrEngineAdapter` factory.**
- [ ] **Step 4: Run tests to verify pass**
  Expected: PASS
- [ ] **Step 5: Commit**
  `git commit -m "feat(asr): add auto hotword extraction and pluggable 8k ASR adapter"`

---

### Task 3: 跨通供应商记忆（`supplier_memory.py` 接入 SQLite）

**Files:**
- Modify: `services/conversation/supplier_memory.py`
- Modify: `services/task/runtime/checkpointer.py`（复用现有 SQLite 加 `supplier_memories` 表，不新建数据库）
- Modify: `services/conversation/context.py`
- Test: `tests/inquiry/test_ccgpt_p1_brain_voice.py`

**Interfaces:**
- Produces: `SupplierMemoryStore.record_summary(supplier_phone: str, consultation_id: str, summary: str, disposition: str) -> None`
- Produces: `SupplierMemoryStore.recall_brief(supplier_phone: str, *, max_chars: int = 120, ttl_days: int = 30) -> str`

- [ ] **Step 1: Write failing tests**:
  - 陌生号码返回 `""`；
  - 过期（超过 `ttl_days`）记录不返回；
  - 有效历史返回不超过 `max_chars` 的简明摘要并能安全注入 Slot 1/3。
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Implement SQLite-backed `SupplierMemoryStore` with graceful timeout/error fallback.**
- [ ] **Step 4: Run tests to verify pass.**
- [ ] **Step 5: Commit**
  `git commit -m "feat(memory): wire SQLite-backed cross-call supplier memory with TTL"`

---

### Task 4: 外部工具「加载中语音」+ 倾听附和（Backchanneling）

**Files:**
- Modify: `services/agent/consultation_voice.py`
- Modify: `services/conversation/call_state.py`
- Test: `tests/test_ccgpt_p1_agent_adapters.py`

**Interfaces:**
- Produces: `run_with_loading_voice(coro, *, delay_s: float = 0.6, speak_fn, phrase: str) -> Any`
- Produces: `BackchannelController(max_per_call: int = 8, min_user_speaking_s: float = 6.0, phrases: tuple[str, ...])` with `maybe_emit(speaking_duration_s: float, now: float) -> str | None`

- [ ] **Step 1: Write failing tests**:
  - 快速返回（`< delay_s`）不触发 `speak_fn`；
  - 慢 IO（`> delay_s`）触发一次 `speak_fn(phrase)` 后继续等待并返回真实结果；
  - `BackchannelController` 未满 6s 不触发、满 6s 触发短附和（`<= 6` 字且轮播不连重）、达到 8 次上限后永久静音。
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Implement both helpers and wire into `ConsultationAssistant` behind env flags (`VOICE_BACKCHANNEL_ENABLED=0` 默认关，延迟透明).**
- [ ] **Step 4: Run tests to verify pass.**
- [ ] **Step 5: Commit**
  `git commit -m "feat(voice): add tool loading_voice and capped backchanneling controller"`

---

### Task 5: TTS 延迟开关与单通成本 / 气泡级遥测

**Files:**
- Modify: `services/agent/minimax_tts.py`
- Modify: `services/conversation/archive.py`
- Test: `tests/test_ccgpt_p1_agent_adapters.py`
- Test: `tests/inquiry/test_ccgpt_p1_brain_voice.py`

**Interfaces:**
- Produces: `estimate_tts_cost_cny(chars: int, *, unit_price_per_1k_chars: float = 0.03) -> float`
- Produces: `TtsOptions(numeric_normalization: bool = False, dynamic_sound_tags: bool = False)` with `estimated_extra_latency_ms()` property（`dynamic_sound_tags=True` 返回 `150`）
- Consumes: `archive.py::build_turn_trace` 汇总每轮 `asr_latency_ms` 与整通 `tts_chars_total` / `tts_cost_cny_est`

- [ ] **Step 1: Write failing tests**:
  - 默认两个高阶 TTS 开关均 `False`，额外延迟为 `0ms`；开启 `dynamic_sound_tags` 后上报 `estimated_extra_latency_ms == 150`；
  - `build_turn_trace` 正确透出单轮 `asr_latency_ms` 与整通 `tts_cost_cny_est`。
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Implement `TtsOptions`, cost tracker, and trace summary fields.**
- [ ] **Step 4: Run full Python regression + bridge + hygiene checks:**
  `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q && .venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q && .venv-agent/bin/python scripts/check_repo.py test-hygiene && .venv-agent/bin/python scripts/check_repo.py map --check`
- [ ] **Step 5: Commit**
  `git commit -m "feat(telemetry): add TTS latency flags, per-turn ASR latency, and call cost tracking"`
