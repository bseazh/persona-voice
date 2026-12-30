# P0 止血双冲刺包实施计划（Swarm 并行执行蓝图 · 零文件冲突）

> **For `/swarm` coordinator:** 本计划将 2026-12-29 四层差距审计挖出的全部 **P0 级硬伤** 拆成 **2 个文件边界完全零重叠的并行 TDD 冲刺包**（Pack 1 独占 `services/` + `tests/`；Pack 2 独占 `web/`）。每个 Author 在独立 `workspace: "share"` 严格按 **RED → GREEN → REFACTOR** 执行，完成后由独立 `verifier` 跑全量门禁、审查与合并。

**Goal:** Fix every P0 production gap uncovered by the CCGPT 3.0 vs Persona Voice 4-layer audit so real-phone calls (including segmented 11-digit phone numbers, ASR hotwords, post-opening assistant intercept, anti-hallucination WeChat guard) and the 4-step minimal workbench loop (real draft replay, Plan B adopt without overwrite, direct dial landing on step 2, real LLM post-call QA + workstation comparison export) work end-to-end with zero half-wired shells.

**Spec / Evidence:** 2026-12-29 Swarm 4-Layer Audit (`brain-auditor`, `skill-auditor`, `voice-auditor`, `workbench-auditor`) against `main@6b331bd` & `AGENTS.md`.

## Global Constraints & Ownership Boundary (ZERO File Collision)

- **Strict File Ownership:**
  - **Pack 1 (`voice-brain-author`, `workspace: "share"`)**: ONLY modifies `services/**` and `tests/**`. NEVER touches `web/**`.
  - **Pack 2 (`workbench-author`, `workspace: "share"`)**: ONLY modifies `web/**`. NEVER touches `services/**` or `tests/**`.
  - **Verifier (`verifier`, `workspace: "inherit"`)**: Read-only review + runs full regression gates after integration; regenerates `docs/current/REPO_MAP.md` ONCE after both packs merge into local `main` (so the two packs never conflict on `REPO_MAP.md`).
- **Repository Iron Rules (`AGENTS.md`):**
  - Keep `INQUIRY_DECOUPLED_CHAT=1`, static system prompt `<= 1,200` chars, `len(RULES) <= 10` (every new rule merges into an existing rule slot), NEVER enable `BackgroundAudioPlayer`.
  - RED → GREEN → REFACTOR strictly; zero source-slicing tests (`scripts/check_repo.py test-hygiene` must pass).
  - ZERO real phone dialing (not even whitelist `19221659824`); NO unattended `git push origin main`.

---

## Sprint Pack 1 (`voice-brain-author`)：后端大脑、控制与语音交互层 P0 止血

**Owned Files (`services/**`, `tests/**`):**
- `services/conversation/call_state.py`, `services/conversation/context.py`, `services/conversation/rules.py`, `services/conversation/prompt_builder.py`, `services/conversation/de_robotize.py`, `services/conversation/livekit_adapter.py`, `services/conversation/archive.py`
- `services/ledger/phone_agent/session_core.py`
- `services/task/agent_store.py`
- `services/agent/qwen_streaming_stt.py`, `services/agent/agent.py`, `services/agent/consultation_voice.py`, `services/agent/silence_watchdog.py`
- Tests: `tests/inquiry/test_p0_phone_dictation_and_guards.py`, `tests/test_p0_stt_hotwords_and_qa.py`

### Pack 1 Tasks (Strictly RED → GREEN → REFACTOR)

- [ ] **P1-1 · 跨轮分段报手机号 11 位硬校验 + `dictation_hold` 防抢话（根治昨晚 9 位号翻车）**
  - In `call_state.py` + `session_core.py`: accumulate consecutive digit segments across turns (e.g. `180` + `773` + `567` → 9 digits); when a phone/WeChat number starts with `1` and has `< 11` digits, mark state `incomplete_phone` (remaining `11 - n` digits) and inject a hard `SituationCard` instruction forbidding premature wrap-up until 11 digits are collected.
  - In `silence_watchdog.py` + `consultation_voice.py`:
    - Unify `VOICE_AUDIO_WATCHDOG` default between `call_state.py:71` and `consultation_voice.py:1308`.
    - Remove hardcoded robotic `问一句「还在吗」` (`consultation_voice.py:281`); add `dictation_hold` mode (extends silence check to `12–15s` and suppresses robotic check while collecting digits).
  - Test: `tests/inquiry/test_p0_phone_dictation_and_guards.py` proves 3-turn `180` → `773` → `567` (9 digits) blocks wrap-up and reports `missing=2`, and 11 digits unlocks confirmation; proves `dictation_hold` suppresses early `还在吗`.

- [ ] **P1-2 · 通话中小助理拦截（并入 R-02，守 `len(RULES) <= 10`）+ S19 防编造微信号硬拦截**
  - In `rules.py`: extend `on_user_asr` to check `assistant_intercept` (`is_assistant_or_voicemail`) post-opening (reusing existing R-02 slot, asserting `len(RULES) <= 10`).
  - In `prompt_builder.py:38`: remove conflicting old WeChat example (`就这个手机号`).
  - In `de_robotize.py`: when `colleague_wechat_id` is empty, detect/strip hallucinated WeChat IDs / fabricated phone numbers from AI output before TTS.
  - Test: post-opening voicemail triggers `F_assistant` hangup; fabricated WeChat ID (`miTuo-SZ` / fake 11-digit number) is blocked when `colleague_wechat_id` is empty.

- [ ] **P1-3 · ASR 热词真透传 DashScope + `web-test-*` 试麦补齐 + `agent.system_prompt` 编译生效**
  - In `services/agent/qwen_streaming_stt.py:214`: actually forward `self.hotwords` into DashScope `recognize(...)` options when non-empty (safely guarded against unsupported kwargs).
  - In `services/agent/agent.py:680,737`: allow `web-test-*` rooms to trigger `_wd.note_interrupted()` and mount declared `ProcurementKnowledge` without altering `is_real_device_room == False` / `l2_web_voice`.
  - In `services/task/agent_store.py:696`: ensure `compile_agent_record_to_call_spec` preserves user-edited `agent.system_prompt` (within `<= 1,200` chars).
  - Test: mock DashScope client verifies `hotwords` actually passed in call args; `web-test-*` mounts KB and `note_interrupted` while staying non-SIP; edited `agent.system_prompt` survives compilation.

- [ ] **P1-4 · 盘活通后真 LLM 质检 + `infer_caller_profile` / `supplier_memory` 最小接线**
  - In `services/conversation/livekit_adapter.py:216`: wire env-keyed fast non-reasoning `llm_fn` (e.g. `qwen-flash` / `deepseek-chat` with `enable_thinking: false`) into default post-call QA (falling back cleanly to rule-based QA when no key is set, still under 8s `pending_retry` timeout guard).
  - Wire `infer_caller_profile()` into turn processing and `supplier_memory.get()` / `record()` into call start & `archive.py` finalize (safe no-op if DB/key absent).
  - Test: `tests/test_p0_stt_hotwords_and_qa.py` verifies live-injected `llm_fn` path, offline fallback, caller profile update, and memory round-trip.

**Pack 1 Gate:** `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q` + `scripts/check_repo.py test-hygiene`.

---

## Sprint Pack 2 (`workbench-author`)：前端四步闭环与 Python 桥 P0 止血

**Owned Files (`web/**`):**
- `web/lib/inquiry-v2/python_bridge/driver.py`, `web/lib/inquiry-v2/agent-workbench-helpers.ts`, `web/lib/inquiry-v2/call-archive.ts`, `web/lib/inquiry-v2/calls-export.ts`, `web/lib/inquiry-v2/eval-helpers.ts`
- `web/app/consult-v2/agents/[agentId]/page.tsx`, `web/app/consult-v2/phone/page.tsx`, `web/app/consult-v2/calls/page.tsx`
- `web/components/consult-v2/LiveVoiceTestDrawer.tsx`
- Tests: `web/lib/inquiry-v2/python_bridge/tests/test_p0_bridge_fixes.py`, `web/tests/p0-workbench-closure.test.mjs`

### Pack 2 Tasks (Strictly RED → GREEN → REFACTOR)

- [ ] **P2-1 · 编辑器真草稿复跑 + 统一 `expected_grade` 词表 + 采纳方案 B 同步刷新内存**
  - In `driver.py:1100` (`eval-compare`): pass real draft-aware responder (no longer silently falling back to the 4-line `_default_offline_matrix_responder` when a real draft/model is requested; keep offline deterministic mode for unit tests via injectable/env flag).
  - Converge `expected_grade` contract cleanly between `agent-workbench-helpers.ts:723` and `eval-scripts run` (map/accept both `A–F` and `PASS/FAIL` unambiguously without false FAIL) and add compact `expectations` editor inputs in `agents/[agentId]/page.tsx` right column so extracted bad cases don't silently fake-pass with empty expectations.
  - In `agents/[agentId]/page.tsx:762`: after successful Plan B `apply`, immediately update in-memory `agent` state (`setAgent(data.agent)`) so switching to「语音对话测试」auto-save NEVER overwrites the just-adopted Bucket A/B patch.
  - In `LiveVoiceTestDrawer.tsx:531-552`: remove the duplicate「存为坏案例并 AI 诊断 →」footer in `drawerHeader`, and display the agent's actual `tts_voice` instead of hardcoded `MiniMax speech-2.8-hd（南方小哥）`.

- [ ] **P2-2 · 修复「去拨号 / 一键重拨」直达步骤 2 + 清理残留旧 6 入口导航**
  - In `web/app/consult-v2/phone/page.tsx:300-319`: when URL carries `?agent_id=` or `?number=`, immediately `setStep("dial")` to land directly on Step 2 (agent direct-dial card), and render the selected agent's opening & hotwords in the right-hand `infoBox` instead of legacy PLC template text.
  - Remove legacy 6-entry nav bars lingering in `phone/page.tsx:900-919` and `calls/page.tsx:556-578` so the entire console is 100% unified on the 3-entry minimal rail.

- [ ] **P2-3 · `/consult-v2/calls` 展示 `agent_id` & `qa_grade` + 录音跳句按接通时刻校准 + 工作站首单比价列 & 真 LLM QA 桥**
  - In `web/app/consult-v2/calls/page.tsx`: render `agent_id` and `qa_grade` (A–F badge) columns already returned by `GET /api/inquiry-v2/calls`, replace hardcoded「PLC 替代询价」filter pills with dynamic `agent_id` + `qa_grade` (including `D 级待重呼`) filters.
  - In `web/lib/inquiry-v2/eval-helpers.ts:288`: compute recording jump offset from `phone.state=connected` timestamp (falling back to `session.created_at` only if connected event is absent), eliminating the 10–25s ringing drift.
  - In `web/lib/inquiry-v2/call-archive.ts:615` (`extractCallSummary`) & `calls-export.ts`: populate `quote_summary`, `delivery`, `config`, deposit/rental/tax/wechat fields so workstation CSV/MD comparison exports are immediately usable for purchasing.
  - In `driver.py:1056` (`/api/inquiry-v2/qa`): wire env-keyed fast `llm_fn` (offline fallback when no key is configured).

**Pack 2 Gate:** `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q` + `node --test web/tests/*.test.mjs` + `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static`.

---

## Integration & Final Verification (`verifier` + Coordinator)

1. Merge `voice-brain-author` and `workbench-author` commits cleanly into local `main` (zero file conflicts by design).
2. Stage all new files, run `.venv-agent/bin/python scripts/check_repo.py map`, update `AGENTS.md` counts if needed, and verify ALL gates fresh on local `main`:
   - `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`
   - `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q`
   - `node --test web/tests/*.test.mjs`
   - `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static`
   - `scripts/check_repo.py map --check`, `test-hygiene`, `check-doc-paths.py`, `bash scripts/ci-inquiry-v2.sh`
3. Write delivery report to `docs/reports/2026-12-29-p0-hemostasis-swarm.md`, kill finished swarm workers so share workspaces are cleaned up, and **STOP on local `main` (DO NOT `git push origin main`)** for user review.
