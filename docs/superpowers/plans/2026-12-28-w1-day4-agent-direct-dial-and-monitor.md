# W1 Day 4：选人设直拨真机 + 热词透传 STT + 实时逐字稿监控与紧急挂断 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (with `superpowers:test-driven-development`, `superpowers:requesting-code-review`, and `superpowers:verification-before-completion`) to implement this plan task-by-task in an isolated git worktree. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver W1 Thursday (Module 3): close the "last mile" from parsed `AgentRecord` to real-phone outbound dialing — `/api/inquiry-v2/phone/dial` accepts `agent_id` directly (compiling `CallTaskSpec` + passing domain hotwords to LiveKit STT), `/consult-v2/phone` supports `?agent_id=` preselection + compact live transcript monitoring + one-click emergency hangup + hangup-reason badge + one-click manual redial.

**Architecture:** Reuse `AgentStore.compile_agent_to_call_spec` (and `"agent-compile-spec"` bridge command) inside `web/app/api/inquiry-v2/phone/dial/route.ts` while preserving 100% of existing guardrails (whitelist lock `INQUIRY_V2_PHONE_WHITELIST`, `consent` check, non-empty `opening_template`, `<=20KB` `call_task` size cap, `phoneReadiness`). Forward compiled `hotwords` into `services/agent/agent.py` STT initialization (`qwen_streaming_stt.py`). Wire `/consult-v2/phone/page.tsx` to read `?agent_id=`, let operators pick any saved agent to dial, poll `/api/consult/events` for live transcript during active calls, trigger `/api/inquiry-v2/phone/hangup` in one click, and redial with the same `agent_id` + phone number.

**Tech Stack:** Next.js 15 App Router (TypeScript, React, `node:test`), Python 3.12 (`services/agent/agent.py`, `services/task/agent_store.py`, `unittest`).

**Spec:** `docs/intent/core-4loop-closure/intent.md` (§2, §3 File Tree, §4 TDD Boundaries) & Feishu schedule `https://zhihui-ai.feishu.cn/wiki/QMZewn4hQibIV4ktWLfcK9Q7npg` (§四 W1 周四).

## Global Constraints

- **Isolated Worktree Required:** Execute in `../persona-voice-w1-day4`, branch `feat/w1-day4-agent-direct-dial`, branched from clean `main`.
- **ZERO REAL PHONE DIALING IN AUTOMATED TESTS:** Never dial any real or whitelist phone number during unit tests, CI, or unattended execution. All dial route tests MUST stub/mock `phoneReadiness` & `phoneRequest` or stop at guardrail/validation boundaries.
- **Whitelist & Consent Iron Rules Preserved:** Adding `agent_id` support to `/api/inquiry-v2/phone/dial` MUST NEVER bypass `ensureV2NumberWhitelisted`, `validateV2DialConsent`, `opening_template` non-empty check, or the `20KB` payload guardrail.
- **STT Hotwords Cap:** Forwarded hotwords MUST pass through `_normalize_hotwords(..., max_words=100)` so malformed or oversized hotword lists never crash STT startup.
- **No Unattended Remote Push:** Merge to local `main` and clean up worktree/branch after full green gates; do NOT `git push origin main`.

## Review Focus

1. **Whitelist/consent bypass via `agent_id`:** Passing `agent_id` with a non-whitelisted number or `consent: false` MUST still return `403`/`400` before compiling or dialing. (Pinned in Task 2)
2. **Draft agent with blank `opening_template`:** Passing an `agent_id` whose `opening_template` is empty MUST be rejected with `400` (`opening_template_required`), matching existing D14 contract. (Pinned in Task 2)
3. **Backward compatibility for raw `call_task` callers:** Existing callers sending `{ number, consent, call_task }` without `agent_id` MUST continue working identically. (Pinned in Task 2)
4. **Malformed/empty hotwords in `agent.py`:** Missing or empty `hotwords` in `call_task_spec` must safely default to `None`/empty tuple without breaking STT startup. (Pinned in Task 1)
5. **Emergency hangup & manual redial state reset:** Clicking「紧急挂断」must immediately call `/api/inquiry-v2/phone/hangup` and display hangup reason; clicking「一键重拨」must preserve `agent_id` and target number cleanly without duplicating stale session IDs. (Pinned in Task 3)

---

### Task 1: Hotwords Extraction in `AgentStore` & STT Forwarding in `services/agent/agent.py`

**Files:**
- Modify: `services/task/agent_store.py`
- Modify: `services/agent/agent.py`
- Test: `tests/test_agent_hotwords_forwarding.py`

**Interfaces:**
- Consumes: `_normalize_hotwords` (`services/agent/qwen_streaming_stt.py`), `AgentStore.compile_agent_to_call_spec`
- Produces:
  - `extract_agent_hotwords(agent: AgentRecord, call_spec: CallTaskSpec) -> list[str]` in `services/task/agent_store.py` (extracts subject labels/models like `RTX 4090`, `42U` + explicit `advanced_voice.hotwords`, deduplicated and capped at 100)
  - `extract_hotwords_from_call_task_spec(raw_spec: dict | None) -> tuple[str, ...]` pure helper imported/used by `services/agent/agent.py` when initializing STT adapter

- [ ] **Step 1: Write failing tests in `tests/test_agent_hotwords_forwarding.py`**

Assert:
- `extract_agent_hotwords` extracts model tokens from `subjects` + explicit `advanced_voice["hotwords"]`, deduplicates, and caps at 100.
- `extract_hotwords_from_call_task_spec` handles `None`, empty dict, explicit `hotwords` list, and `subjects` fallback without raising.

- [ ] **Step 2: Run test to verify failure**

Run: `.venv-agent/bin/python -m unittest tests/test_agent_hotwords_forwarding.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement hotword extraction in `agent_store.py` and forward `hotwords` into STT initialization in `services/agent/agent.py`**

- [ ] **Step 4: Run full Python tests (`tests/` root + `tests/inquiry/`)**

Run: `.venv-agent/bin/python -m unittest tests/test_agent_hotwords_forwarding.py -v && .venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add services/task/agent_store.py services/agent/agent.py tests/test_agent_hotwords_forwarding.py
git commit -m "feat(agent): extract agent domain hotwords and forward into LiveKit STT"
```

---

### Task 2: `/api/inquiry-v2/phone/dial` Direct `agent_id` Compilation + Guardrails

**Files:**
- Modify: `web/app/api/inquiry-v2/phone/dial/route.ts`
- Test: `web/tests/phone-dial-agent-id.test.mjs`

**Interfaces:**
- Consumes: `agentCompileSpec` (via `driver-client.ts` / `"agent-compile-spec"`), `ensureV2NumberWhitelisted`, `validateV2DialConsent`
- Produces:
  - `POST /api/inquiry-v2/phone/dial` accepts EITHER `{ number, consent, call_task, ... }` (existing) OR `{ number, consent, agent_id, supplier_name?, ... }`:
    - Runs whitelist + consent checks FIRST (zero compilation on rejected numbers).
    - Compiles `agent_id` → `{ call_task, hotwords }` (embedding `hotwords` into `call_task_spec` metadata if within 20KB) and enforces non-empty `opening_template` and `<= 20KB` size cap.
    - Stores `agent_id` in `templatePayload` for post-call attribution and one-click redial.

- [ ] **Step 1: Write failing tests in `web/tests/phone-dial-agent-id.test.mjs`**

Assert (with zero real dialing):
- Non-whitelisted number with `agent_id` returns `403`.
- Missing `consent: true` with `agent_id` returns `400`.
- Unknown `agent_id` or agent with blank `opening_template` returns `400`.
- Valid `agent_id` compiles `call_task` with `hotwords` and fails cleanly at readiness/DB check (never invokes real Asterisk).

- [ ] **Step 2: Run test to verify failure**

Run: `node --test web/tests/phone-dial-agent-id.test.mjs`
Expected: FAIL.

- [ ] **Step 3: Add `agent_id` resolution branch in `web/app/api/inquiry-v2/phone/dial/route.ts`**

- [ ] **Step 4: Run Node tests to verify pass**

Run: `node --test web/tests/phone-dial-agent-id.test.mjs && node --test web/tests/*.test.mjs`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add web/app/api/inquiry-v2/phone/dial/route.ts web/tests/phone-dial-agent-id.test.mjs
git commit -m "feat(phone): support direct agent_id compilation with full guardrails in /api/inquiry-v2/phone/dial"
```

---

### Task 3: `/consult-v2/phone` Agent Selector (`?agent_id=`), Live Transcript Monitor, Emergency Hangup & One-Click Redial

**Files:**
- Modify: `web/lib/inquiry-v2/phone-presets.ts` (or `agent-workbench-helpers.ts`)
- Modify: `web/app/consult-v2/phone/page.tsx`
- Test: `web/tests/phone-dial-agent-id.test.mjs` (append pure UI helper tests)

**Interfaces:**
- Consumes: `GET /api/inquiry-v2/agents`, `POST /api/inquiry-v2/phone/dial`, `POST /api/inquiry-v2/phone/hangup`, `GET /api/consult/events`
- Produces:
  - Pure helpers:
    - `buildDirectAgentDialPayload({ agentId, number, consent, supplierName })`
    - `classifyHangupReason(eventsOrStatus) -> { code: string, label: string, tone: "ok" | "warn" | "danger" }` (maps 正常结束 / 小助理拦截 / 无人接听 / 暴躁挂断 / 线路异常)
    - `buildRedialDraft(lastCall) -> { agentId, number, supplierName }` (generates fresh `request_id` on redial, never reusing old session ID)
  - UI in `web/app/consult-v2/phone/page.tsx`:
    - Reads `?agent_id=` query param on mount and loads saved agents dropdown (selecting an agent auto-fills its opening preview & hotwords badge).
    - During active call: compact live transcript monitor card (AI / Customer turns) + red **「一键紧急挂断」** button calling `/api/inquiry-v2/phone/hangup`.
    - After hangup: displays hangup-reason badge + **「一键手动重拨」** button pre-filled with the same `agent_id` and target number (still requires explicit click & consent).

- [ ] **Step 1: Append failing pure-helper unit tests in `web/tests/phone-dial-agent-id.test.mjs`**

Assert `buildDirectAgentDialPayload`, `classifyHangupReason` (all 5 hangup tags), and `buildRedialDraft` (preserves `agentId` + `number`, clears stale `sessionId`).

- [ ] **Step 2: Run test to verify failure**

Run: `node --test web/tests/phone-dial-agent-id.test.mjs`
Expected: FAIL.

- [ ] **Step 3: Implement helpers and wire agent selector, live transcript monitor, emergency hangup, and manual redial into `web/app/consult-v2/phone/page.tsx`**

- [ ] **Step 4: Run web tests, lint, build & standalone static sync**

Run:
```bash
node --test web/tests/*.test.mjs
cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static && cd ..
```
Expected: PASS, 0 lint errors, build & sync OK.

- [ ] **Step 5: Commit**

```bash
git add web/lib/inquiry-v2/phone-presets.ts web/app/consult-v2/phone/page.tsx web/tests/phone-dial-agent-id.test.mjs
git commit -m "feat(ui): wire ?agent_id= direct dial, live transcript monitor, emergency hangup, and manual redial"
```

---

### Task 4: Repo Map Sync, Independent Code Review, Full Gates, Local `main` Merge & Cleanup

**Files:**
- Modify: `docs/current/REPO_MAP.md`
- Create: `docs/reports/2026-12-28-w1-day4-agent-direct-dial.md`

- [ ] **Step 1: Regenerate `REPO_MAP.md` and pass all 3 hygiene checks**
- [ ] **Step 2: Independent Code Review (`/requesting-code-review`)** against `git diff main...HEAD` (verify zero whitelist/consent bypass, zero real phone calls, clean hotwords cap); fix any Critical/Important findings via RED→GREEN
- [ ] **Step 3: Fresh full gate run (`/verification-before-completion`)** (Python full `tests/` + bridge + Web Node + Lint + Build/sync + 3 hygiene checks) and write `docs/reports/2026-12-28-w1-day4-agent-direct-dial.md`
- [ ] **Step 4: Merge to local `main`, re-verify core regression, remove worktree `../persona-voice-w1-day4` and delete merged branch `feat/w1-day4-agent-direct-dial` (DO NOT `git push origin main`)**
