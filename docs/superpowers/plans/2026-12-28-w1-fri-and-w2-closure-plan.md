# W1 周五 + W2 剩余收口统一实施计划（模块 4 自动质检 5 样落库 + `/calls` 闭环 + 试麦/IVR/比价封口 + 真机实战清单）

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` (with `superpowers:test-driven-development`, `superpowers:requesting-code-review`, and `superpowers:verification-before-completion`) to execute **Part A (Tasks 1–5, pure code & offline/mock gates)** in an isolated git worktree. **Part B (Real-Phone Acoustic Tuning & Batch Outbound)** MUST ONLY run with explicit human approval and never autonomously dials external numbers. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the final step of the 4-step core loop (Module 4: post-hangup async QA + 5-item archive, `/consult-v2/calls` hangup badges / retry QA / 1-click redial / 1-click export-to-bad-case, generic comparison CSV/MD export) and close the 3 high-value W2 code gaps (`web-test-*` opening playback, operator emergency-hangup attribution, IVR/acoustic regression locks), leaving the system 100% ready for W2 real-phone tuning and the workstation rental pilot.

**Architecture:**
- Hook `evaluate_call_qa` + `score_call` directly inside `LiveKitGoalAdapter.aclose()` (`services/conversation/livekit_adapter.py`) behind an `asyncio.wait_for` timeout with `qa_status="pending_retry"` degradation so hangup teardown is never blocked and `>20KB` payloads flow through the existing `VoiceJournal` / `data/voice-outbox/` spillover pipe.
- Wire `/consult-v2/calls` (`web/app/consult-v2/calls/page.tsx`) to the already-shipped Day 2 (`POST /api/inquiry-v2/eval-scripts` `action="extract"`), Day 4 (`/consult-v2/phone?agent_id=...&number=...` + `classifyHangupReason`), and `/api/inquiry-v2/qa` retry endpoints, and generalize `calls-export.ts` for dynamic workstation/B2B comparison columns.
- Close the 2 real-time联调 gaps surfaced in W1 Day 3–4 (`web-test-*` opening playback in `services/agent/agent.py`, distinct `operator_hangup` event in `/api/inquiry-v2/phone/hangup`), and lock IVR + acoustic guardrails with deterministic interface tests.

**Tech Stack:** Python 3.12 (`unittest`, `asyncio`, Pydantic v2), Next.js 15 App Router (TypeScript, React, `node:test`).

**Spec:** `docs/intent/core-4loop-closure/intent.md` (§2 Contract #3, §3 File Tree, §4 TDD Boundaries) & Feishu schedule `https://zhihui-ai.feishu.cn/wiki/QMZewn4hQibIV4ktWLfcK9Q7npg` (§四 W1 周五 & W2 周一~周五).

## Global Constraints

- **Isolated Worktree Required:** Create `../persona-voice-w1-fri-w2` on branch `feat/w1-fri-w2-closure` from clean `main`.
- **Two-Brain & Prompt Budget:** Keep `INQUIRY_DECOUPLED_CHAT=1`, `system_prompt <= 1,200` chars, `len(RULES) <= 10`, and NEVER enable `BackgroundAudioPlayer`.
- **Outbox & 20KB Spillover Law:** Post-call QA & score MUST emit through `VoiceJournal` / `data/voice-outbox/` (`v2_call_result`); NEVER write directly to PostgreSQL from the voice worker; single event `>20KB` MUST spill to file with reference.
- **Non-Blocking Hangup Teardown:** Post-call QA inside `aclose()` MUST enforce a hard timeout (`POST_CALL_QA_TIMEOUT_S`, default `8.0s`) and catch all exceptions, degrading cleanly to `qa_status="pending_retry"` so call teardown never hangs.
- **TDD & Hygiene:** RED → GREEN → REFACTOR strictly; zero source-slicing tests (`scripts/check_repo.py test-hygiene` passes); `docs/current/REPO_MAP.md` & `docs/ARCHITECTURE_INDEX.md` synced.
- **ZERO Unattended Real Dialing & NO Unattended `git push origin main`:** Never dial any phone number (not even whitelist `19221659824`) during Part A. Merge to local `main`, re-verify, and clean up worktree & temporary branch; leave `git push origin main` and Part B real-phone runs for user approval.

## Review Focus

1. **Post-call QA timeout / LLM outage during hangup:** If `evaluate_call_qa` hangs or raises inside `LiveKitGoalAdapter.aclose()`, `aclose()` MUST still finish within timeout, emit `v2_call_result` with `qa_status="pending_retry"`, and preserve recording/transcript/ledger intact. (Pinned in Task 1)
2. **Idempotent `aclose()` under double-trigger:** Both `controller.before_close` and `ctx.add_shutdown_callback` call `orchestrator.aclose()`; QA MUST run at most once per call. (Pinned in Task 1)
3. **Zero self-delusion QA grading:** Post-call QA MUST continue passing `<AI>...</AI><CUSTOMER>...</CUSTOMER>` tags so AI's own words ("加微信") never inflate customer grade to A/B. (Pinned in Task 1)
4. **`web-test-*` opening playback MUST NOT leak into SIP:** Allowing `web-test-*` rooms to play their opening line MUST NOT change `is_real_device_room("web-test-...") == False` or `channel_mode_for_room == "l2_web_voice"`. (Pinned in Task 3)
5. **1-click bad-case export & redial on empty/unconnected calls:** Exporting an unanswered call with 0 customer turns to `eval_scripts` must return a clear 400/toast instead of creating an empty broken script; manual redial must preserve `agent_id` + `number` without carrying stale `session_id`. (Pinned in Task 2 & Task 4)

---

## Part A: Code & Automated Verification (Autonomous TDD/SDD)

### Task 1: Post-Hangup Async Auto-QA & 5-Item Payload in `LiveKitGoalAdapter.aclose()`

**Files:**
- Modify: `services/conversation/livekit_adapter.py`
- Modify: `web/lib/inquiry-v2/call-archive.ts`
- Test: `tests/test_voice_post_call_qa.py`

**Interfaces:**
- Consumes: `evaluate_call_qa` & `score_call` (`services/conversation/scoring.py`)
- Produces:
  - `LiveKitGoalAdapter.__init__(..., post_call_qa_fn=None, post_call_qa_timeout_s: float = 8.0)` (injectable async/sync hook for 0-token tests; defaults to running `evaluate_call_qa` + `score_call` via `asyncio.to_thread` when enabled)
  - `v2_call_result` emitted in `aclose()` carries:
    - `call_result`: existing verified ledger + transcript + duration
    - `qa_status`: `"completed"` | `"pending_retry"` | `"skipped"`
    - `qa_report`: dict | None (A–F grade, tags, reason_summary)
    - `score`: dict | None (total_score, dimensions)
    - `qa_error`: str | None (populated only on timeout/exception)
  - `web/lib/inquiry-v2/call-archive.ts` surfaces `telemetry.qa_status`, `telemetry.qa_error`, `telemetry.qa_report`, `telemetry.score`, and `header.agent_id` cleanly.

- [ ] **Step 1: Write failing tests in `tests/test_voice_post_call_qa.py`**

Assert:
- Normal hangup calls `post_call_qa_fn` once, emits `v2_call_result` with `qa_status="completed"`, `qa_report` (A–F), and `score`; calling `aclose()` twice does NOT run QA a second time.
- Timeout (`asyncio.sleep` > timeout) or `RuntimeError` inside QA does NOT raise from `aclose()`; `v2_call_result` is still emitted with full `call_result` and `qa_status="pending_retry"` + non-empty `qa_error`.
- Oversized `v2_call_result` (`> 20KB`) spills cleanly to file via `VoiceJournal` with file reference (existing M8 contract preserved).
- `web-test-*` room still runs without triggering SIP and records `channel="l2_web_voice"`.

- [ ] **Step 2: Run test to verify failure**

Run: `.venv-agent/bin/python -m unittest tests/test_voice_post_call_qa.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement async timeout-guarded QA in `LiveKitGoalAdapter.aclose()` and update `web/lib/inquiry-v2/call-archive.ts`**

- [ ] **Step 4: Run Python full tests + `call-archive` Node tests**

Run:
```bash
.venv-agent/bin/python -m unittest tests/test_voice_post_call_qa.py -v
.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q
node --test web/tests/call-archive.test.mjs
```
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add services/conversation/livekit_adapter.py web/lib/inquiry-v2/call-archive.ts tests/test_voice_post_call_qa.py
git commit -m "feat(voice): run timeout-guarded async QA and score on hangup with pending_retry fallback"
```

---

### Task 2: `/consult-v2/calls` Full 5-Item Archive Actions (Hangup Tags, Retry QA, 1-Click Redial, 1-Click Export to Bad-Case)

**Files:**
- Modify: `web/lib/inquiry-v2/calls-export.ts`
- Modify: `web/app/consult-v2/calls/page.tsx`
- Modify: `web/app/consult-v2/phone/page.tsx` (read optional `?number=` alongside `?agent_id=` for 1-click redial landing)
- Test: `web/tests/calls-closure-actions.test.mjs`

**Interfaces:**
- Consumes: `classifyHangupReason` (`web/lib/inquiry-v2/phone-presets.ts`), `POST /api/inquiry-v2/qa`, `POST /api/inquiry-v2/eval-scripts` (`action="extract"`)
- Produces in `web/lib/inquiry-v2/calls-export.ts`:
  - `buildCallRedialHref({ agentId, phoneNumber }) -> string` (returns `/consult-v2/phone?agent_id=...&number=...`, omitting empty params and never including old `session_id`)
  - `buildBadCaseExtractPayload(detail) -> { action: "extract", session_id, title, agent_id, transcript } | null` (returns `null` when customer turns == 0 so UI disables/warns cleanly)
  - Generalized `buildCallsCsv` & `buildCallsMarkdown` supporting dynamic workstation/B2B comparison fields (supplier, phone, hangup_reason, qa_grade, quote/price/invoice/delivery summary) while keeping existing PLC export tests 100% passing.

- [ ] **Step 1: Write failing tests in `web/tests/calls-closure-actions.test.mjs`**

Assert:
- `buildCallRedialHref` builds `/consult-v2/phone?agent_id=ag_1&number=19221659824`, handles missing `agentId`, never carries `session_id`.
- `buildBadCaseExtractPayload` maps `speaker: "supplier"` → `role: "customer"`, preserves `session_id`, and returns `null` when no customer turns exist.
- `buildCallsCsv` & `buildCallsMarkdown` output hangup reason, QA grade, and dynamic workstation quote columns cleanly.

- [ ] **Step 2: Run test to verify failure**

Run: `node --test web/tests/calls-closure-actions.test.mjs`
Expected: FAIL.

- [ ] **Step 3: Implement helpers in `calls-export.ts`, wire the 4 actions into `/consult-v2/calls/page.tsx`, and read `?number=` in `/consult-v2/phone/page.tsx`**

UI actions in `/consult-v2/calls`:
1. Row & drawer **挂断原因标签** (`classifyHangupReason` badge).
2. Row tail **「一键重拨」** link (`buildCallRedialHref`) for ended/unconnected calls.
3. Drawer **「重新质检」** button (shown when `qa_status === "pending_retry"` or QA missing) calling `POST /api/inquiry-v2/qa` and refreshing the archive detail.
4. Drawer **「一键转为坏案例台词本」** button calling `POST /api/inquiry-v2/eval-scripts` (`action="extract"`), showing success toast with direct link to `/consult-v2/agents/<agent_id>` to replay & run Plan B AI triage.

- [ ] **Step 4: Run web tests, lint, build & standalone static sync**

Run:
```bash
node --test web/tests/*.test.mjs
cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static && cd ..
```
Expected: All pass, 0 lint errors, build & sync OK.

- [ ] **Step 5: Commit**

```bash
git add web/lib/inquiry-v2/calls-export.ts web/app/consult-v2/calls/page.tsx web/app/consult-v2/phone/page.tsx web/tests/calls-closure-actions.test.mjs
git commit -m "feat(calls): add hangup badges, retry QA, 1-click redial, bad-case export, and generic comparison CSV/MD"
```

---

### Task 3: Close Real-Time联调 Gaps (`web-test-*` Opening Playback & `operator_hangup` Attribution)

**Files:**
- Modify: `services/agent/room_kind.py`
- Modify: `services/agent/agent.py`
- Modify: `web/app/api/inquiry-v2/phone/hangup/route.ts`
- Modify: `web/lib/inquiry-v2/phone-presets.ts`
- Test: `tests/inquiry/test_phase0_room_kind.py` (append)
- Test: `web/tests/phone-dial-agent-id.test.mjs` (append)

**Interfaces:**
- Produces in `services/agent/room_kind.py`:
  - `should_play_v2_opening(route: str, room_name: str, v2_opening: str) -> bool` (True when `v2_opening` is non-empty AND (`route == "pipeline-minimax"` OR `is_web_test_room(room_name)`))
- Produces in `web/app/api/inquiry-v2/phone/hangup/route.ts`:
  - Emits explicit `operator_hangup` event/reason before terminating the call so `classifyHangupReason` distinguishes `人工紧急挂断` (`danger` or `warn`) from `正常结束`.

- [ ] **Step 1: Append failing tests to `tests/inquiry/test_phase0_room_kind.py` and `web/tests/phone-dial-agent-id.test.mjs`**

Assert:
- `should_play_v2_opening("pipeline", "web-test-123", "您好")` is `True`, `should_play_v2_opening("pipeline", "demo-room", "您好")` is `False`, `should_play_v2_opening("pipeline-minimax", "sim-ai-1", "您好")` is `True`, and `is_real_device_room("web-test-123")` remains `False`.
- `classifyHangupReason([{ type: "operator_hangup", payload: {} }])` returns `{ code: "operator_hangup", label: "人工紧急挂断", ... }`.

- [ ] **Step 2: Run both tests to verify failure**

Run:
```bash
.venv-agent/bin/python -m unittest tests/inquiry/test_phase0_room_kind.py -v
node --test web/tests/phone-dial-agent-id.test.mjs
```
Expected: Both FAIL.

- [ ] **Step 3: Implement `should_play_v2_opening` in `room_kind.py` + wire into `agent.py:645`, and emit/classify `operator_hangup` in `hangup/route.ts` + `phone-presets.ts`**

- [ ] **Step 4: Run full Python & Web tests**

Run:
```bash
.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q
node --test web/tests/*.test.mjs
```
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add services/agent/room_kind.py services/agent/agent.py web/app/api/inquiry-v2/phone/hangup/route.ts web/lib/inquiry-v2/phone-presets.ts tests/inquiry/test_phase0_room_kind.py web/tests/phone-dial-agent-id.test.mjs
git commit -m "feat(voice): enable opening playback on web-test-* rooms and distinguish operator_hangup reason"
```

---

### Task 4: IVR + Acoustic Guardrail Regression Lock & 30 Hard Scenarios Check

**Files:**
- Test: `tests/inquiry/test_w2_ivr_and_acoustic_guardrails.py`

**Interfaces:**
- Verifies end-to-end deterministic behavior of existing W2 Monday/Tuesday guardrails:
  - 400 / landline extension IVR detection (`should_listen_for_ivr`) & DTMF navigation (`services/conversation/ivr.py`)
  - `0.8s` opening silence lead-in, `2s` start protection, `<=2`-char backchannel non-interruption, `0ms` hostile/assistant hangup, and `skill_overrides` pause window (`600–800ms`)

- [ ] **Step 1: Write comprehensive interface regression tests in `tests/inquiry/test_w2_ivr_and_acoustic_guardrails.py`**
- [ ] **Step 2: Run tests + 30 hard scenarios (`scripts/eval_hard_scenarios.py` when API key is available)**

Run:
```bash
.venv-agent/bin/python -m unittest tests/inquiry/test_w2_ivr_and_acoustic_guardrails.py -v
.venv-agent/bin/python scripts/eval_hard_scenarios.py
```
Expected: Unit tests 100% PASS; 30 hard scenarios `>= 93%` (`>= 28/30`) and `TTFT P50 < 800ms`.

- [ ] **Step 3: Commit**

```bash
git add tests/inquiry/test_w2_ivr_and_acoustic_guardrails.py
git commit -m "test(voice): lock IVR penetration and W2 acoustic guardrails via interface tests"
```

---

### Task 5: Repo Map Sync, Independent Code Review, Full Gates, Local `main` Merge & Cleanup

**Files:**
- Modify: `docs/current/REPO_MAP.md`
- Modify: `AGENTS.md` (refresh Section 3 gate counts if changed)
- Create: `docs/reports/2026-12-28-w1-fri-w2-closure.md`

- [ ] **Step 1: Regenerate `REPO_MAP.md` and pass all 3 hygiene checks**
- [ ] **Step 2: Independent Code Review (`/requesting-code-review`)** against `git diff main...HEAD` (verify all 5 Review Focus items, zero direct DB writes from worker, zero SIP leakage on `web-test-*`, zero real dialing); fix any Critical/Important findings via RED→GREEN
- [ ] **Step 3: Fresh full gate run (`/verification-before-completion`)** (Python full `tests/` + bridge + Web Node + Lint + Build/sync + 3 hygiene checks + `bash scripts/ci-inquiry-v2.sh`) and write `docs/reports/2026-12-28-w1-fri-w2-closure.md`
- [ ] **Step 4: Merge to local `main`, re-verify core regression, remove worktree `../persona-voice-w1-fri-w2` and delete merged branch `feat/w1-fri-w2-closure` (DO NOT `git push origin main`)**

---

## Part B: Human-Supervised Real-Phone Tuning & Workstation Pilot (After Push & Deploy)

> Execute ONLY after Part A is merged, pushed to `origin/main` with user approval, and GitHub Actions `Test and deploy` is green. Follow `docs/current/AGENT_PHONE_RUNBOOK.md` strictly.

1. **W2 Mon–Tue · Whitelist Real-Phone Acoustic Tuning (`19221659824` only)**:
   - Run 5 opening/barge-in calls (AI opening 1s interrupt, continuous「嗯嗯/好的」, simulated phone assistant) → verify assistant intercept `<= 2.0s` (100%) & 2-char backchannel zero false-barge-in `>= 90%`.
   - Run 5 hostile/partial-reject/multi-slot calls + 2 simulated 400/extension IVR calls → verify hostile silent hangup 100%, partial-reject false-kill 0%, IVR DTMF penetration success, and post-hangup 5-item auto-archive in `/consult-v2/calls` within 10s.
   - Verify 1-click 「转为坏案例台词本」 → replay in editor → Plan B AI triage round-trip.
2. **W2 Thu · Workstation Rental Pilot (10–20 Approved Suppliers)**:
   - Run full 4-step loop (`粘贴需求→人设+试听` → `网页文本/语音测顺` → `选人设直拨+实时监控` → `自动5样落库+未接通一键重拨`).
   - Target: 0 crashes, 100% 5-item archive coverage, first real supplier comparison CSV/MD exported.
3. **W2 Fri · Buffer & Final Delivery**:
   - Export any awkward Thursday calls via 1-click 「转为坏案例台词本」 → fix & regress → run full `bash scripts/ci-inquiry-v2.sh` → deliver final workstation comparison table + recording review pack to Leader.
