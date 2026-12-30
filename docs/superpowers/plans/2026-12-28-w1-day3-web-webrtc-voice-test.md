# W1 Day 3：网页端 LiveKit WebRTC 麦克风实时语音测试 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (with `superpowers:test-driven-development`, `superpowers:requesting-code-review`, and `superpowers:verification-before-completion`) to implement this plan task-by-task in an isolated git worktree. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver W1 Wednesday (Module 2B): browser-based real-time microphone voice testing connected via LiveKit WebRTC directly to the real `persona-voice-agent` worker (`web-test-*` rooms), giving 1:1 parity with real-phone interruption, 2s start protection, `<=2`-char backchannel filtering, and TTS latency without touching SIP/Asterisk.

**Architecture:** Reuse already-installed `livekit-server-sdk` and `livekit-client` in `web/package.json`. Add `POST /api/inquiry-v2/voice/token` to compile the selected `agent_id` (via `AgentStore.compile_agent_to_call_spec`), persist a `web-test-<uuid>` room session/metadata, and mint a LiveKit participant JWT. Update `services/agent/room_kind.py` cleanly so `web-test-*` remains `l2_web_voice` (never triggers SIP) while optionally honoring phone-balanced VAD parity (`prefer_phone_for_room`). Build `web/components/consult-v2/LiveVoiceTestDrawer.tsx` and mount it in `web/app/consult-v2/agents/[agentId]/page.tsx`.

**Tech Stack:** Next.js 15 App Router, `livekit-server-sdk`, `livekit-client`, Python 3.12 (`services/agent/room_kind.py`, `services/agent/agent.py`), `unittest`, `node:test`.

**Spec:** `docs/intent/core-4loop-closure/intent.md` (§2 Contract #2, §3 File Tree, §4 TDD Boundaries) & Feishu schedule `https://zhihui-ai.feishu.cn/wiki/QMZewn4hQibIV4ktWLfcK9Q7npg` (§四 W1 周三).

## Global Constraints

- **Isolated Worktree Required:** Execute in `../persona-voice-w1-day3`, branch `feat/w1-day3-webrtc-voice-test`, branched from clean `main` (after W1 Day 2 merge, or cleanly rebased onto `main`).
- **Strict Room Classification (`room_kind.py`):** NEVER write ad-hoc room prefix checks outside `services/agent/room_kind.py`. `web-test-*` MUST return `is_real_device_room("web-test-...") == False` and `channel_mode_for_room("web-test-...") == "l2_web_voice"` so it NEVER dials SIP/Asterisk.
- **Zero New npm Dependencies:** Use existing `livekit-server-sdk` and `livekit-client` already in `web/package.json`.
- **20KB Metadata Guardrail:** Compiled `call_task_spec` attached to room/session MUST stay `<= 20KB`.
- **CI Determinism:** Token route tests MUST work offline with mock LiveKit env vars (`LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `LIVEKIT_URL`), never contacting a live LiveKit server in unit tests.
- **No Unattended Remote Push & No External Dialing:** Merge to local `main` and clean up worktree/branch after full green gates; do NOT `git push origin main`.

## Review Focus

1. **SIP isolation safety:** `web-test-*` rooms MUST NEVER trigger SIP dialing, Asterisk AMI calls, or `is_real_device_room == True`. (Pinned in Task 1 & Task 2)
2. **Missing LiveKit env vars in dev/staging:** `/api/inquiry-v2/voice/token` must return clean `503` JSON (`livekit_not_configured`) instead of crashing with an unhandled exception. (Pinned in Task 2)
3. **Mic permission denied / browser disconnect / tab unmount:** `LiveVoiceTestDrawer` must gracefully display a clear Chinese error, stop all local audio tracks, disconnect the LiveKit room, and prevent leaked mic streams. (Pinned in Task 3)
4. **Invalid or missing `agent_id` / blank `opening_template`:** `/api/inquiry-v2/voice/token` must reject with `400` (`agent_id_required` / `opening_template_required`) before creating any LiveKit room. (Pinned in Task 2)
5. **Acoustic parity on `web-test-*`:** Confirm `prefer_phone_for_room("web-test-...")` (or room option) enables `phone-balanced` VAD/turn parameters so browser mic testing reproduces real-phone interruption feel. (Pinned in Task 1)

---

### Task 1: `room_kind.py` `web-test-*` Classification & Acoustic Parity Support

**Files:**
- Modify: `services/agent/room_kind.py`
- Test: `tests/inquiry/test_phase0_room_kind.py` (append `web-test-*` tests without modifying existing assertions)

**Interfaces:**
- Produces in `services/agent/room_kind.py`:
  - `WEB_TEST_PREFIX = "web-test-"`
  - `is_web_test_room(room_name: str) -> bool`
  - `is_real_device_room("web-test-123") -> False` (unchanged!)
  - `channel_mode_for_room("web-test-123") -> "l2_web_voice"` (unchanged!)
  - `prefer_phone_for_room("web-test-123") -> True` (enables 1:1 phone-balanced VAD parity for browser voice tests while keeping generic non-test web rooms unchanged)

- [ ] **Step 1: Append failing tests in `tests/inquiry/test_phase0_room_kind.py`**

Assert:
- `is_web_test_room("web-test-abc") is True` and `is_web_test_room("sim-ai-1") is False`.
- `is_real_device_room("web-test-abc") is False` and `channel_mode_for_room("web-test-abc") == "l2_web_voice"`.
- `prefer_phone_for_room("web-test-abc") is True` while `prefer_phone_for_room("demo-room") is False`.

- [ ] **Step 2: Run test to verify failure**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_phase0_room_kind.py -v`
Expected: FAIL (`ImportError: cannot import name 'is_web_test_room'`).

- [ ] **Step 3: Implement `is_web_test_room` and update `prefer_phone_for_room` in `services/agent/room_kind.py`**

- [ ] **Step 4: Run full Python tests**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_phase0_room_kind.py -v && .venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add services/agent/room_kind.py tests/inquiry/test_phase0_room_kind.py
git commit -m "feat(voice): classify web-test-* rooms as l2_web_voice with phone-balanced VAD parity"
```

---

### Task 2: Bridge `agent-compile-spec` & `POST /api/inquiry-v2/voice/token` Route

**Files:**
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py`
- Modify: `web/lib/inquiry-v2/driver-client.ts`
- Create: `web/app/api/inquiry-v2/voice/token/route.ts`
- Test: `web/lib/inquiry-v2/python_bridge/tests/test_agent_compile_bridge.py`
- Test: `web/tests/voice-token-route.test.mjs`

**Interfaces:**
- Consumes: `AgentStore.compile_agent_to_call_spec` (`services/task/agent_store.py`), `AccessToken` + `RoomServiceClient` from `livekit-server-sdk`
- Produces:
  - Bridge command `"agent-compile-spec"` in `driver.py`: input `{ agent_id, supplier?, overrides? }` → output `{ ok: True, call_task: dict, hotwords: list[str] }`
  - `POST /api/inquiry-v2/voice/token`:
    - Input: `{ agent_id: string, opening_template?: string, system_prompt?: string, supplier_name?: string }`
    - Output (`200`): `{ ok: true, room_name: "web-test-<uuid>", token: string, livekit_url: string, agent_id: string, acoustic_profile: "phone-balanced" }`
    - Errors: `400` on missing `agent_id` / blank `opening_template` / `>20KB` spec; `503` on missing `LIVEKIT_API_KEY`/`LIVEKIT_API_SECRET`/`LIVEKIT_URL`

- [ ] **Step 1: Write failing bridge & Node route tests**

- `test_agent_compile_bridge.py`: verifies `"agent-compile-spec"` returns valid `call_task` + extracted `hotwords` and rejects unknown `agent_id`.
- `web/tests/voice-token-route.test.mjs`: tests `POST /api/inquiry-v2/voice/token` with mock `LIVEKIT_API_KEY`/`LIVEKIT_API_SECRET`/`LIVEKIT_URL` (and stubbed room metadata dispatch), asserting: (a) `room_name.startsWith("web-test-")`, (b) valid 3-segment JWT `token`, (c) `400` on missing `agent_id`, (d) `503` when LiveKit env vars are absent.

- [ ] **Step 2: Run both tests to verify failure**

Run:
```bash
.venv-agent/bin/python -m unittest web/lib/inquiry-v2/python_bridge/tests/test_agent_compile_bridge.py -v
node --test web/tests/voice-token-route.test.mjs
```
Expected: Both FAIL.

- [ ] **Step 3: Implement `"agent-compile-spec"` in `driver.py` + `driver-client.ts`, and create `web/app/api/inquiry-v2/voice/token/route.ts`**

When creating the LiveKit room (via `RoomServiceClient.createRoom` or participant metadata when `skip_room_create` is not mocked in tests), attach `{ call_task_spec }` as room metadata (capped `<= 20KB`) so `services/agent/agent.py` boots `LiveKitGoalAdapter` automatically upon worker join.

- [ ] **Step 4: Run bridge + Node tests to verify pass**

Run:
```bash
.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q
node --test web/tests/voice-token-route.test.mjs
```
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add web/lib/inquiry-v2/python_bridge/driver.py web/lib/inquiry-v2/driver-client.ts web/app/api/inquiry-v2/voice/token/route.ts web/lib/inquiry-v2/python_bridge/tests/test_agent_compile_bridge.py web/tests/voice-token-route.test.mjs
git commit -m "feat(voice): add agent-compile-spec bridge and LiveKit web-test-* token route"
```

---

### Task 3: `LiveVoiceTestDrawer.tsx` & Agent Editor Integration

**Files:**
- Create: `web/components/consult-v2/LiveVoiceTestDrawer.tsx`
- Create: `web/components/consult-v2/LiveVoiceTestDrawer.module.css`
- Modify: `web/app/consult-v2/agents/[agentId]/page.tsx`
- Modify: `docs/ARCHITECTURE_INDEX.md`
- Test: `web/tests/voice-token-route.test.mjs` (append pure state-machine / error-mapping helper tests)

**Interfaces:**
- Consumes: `POST /api/inquiry-v2/voice/token` (Task 2), `Room`, `RoomEvent`, `Track` from `livekit-client`
- Produces:
  - `<LiveVoiceTestDrawer open={boolean} agentId={string} agentName={string} openingTemplate={string} systemPrompt={string} onClose={() => void} />`
  - Pure helper `mapVoiceConnectError(err: unknown) -> string` (maps `NotAllowedError` → Chinese mic permission hint, `503` → LiveKit未配置提示, network errors → 重试提示)

- [ ] **Step 1: Add failing unit tests for `mapVoiceConnectError` and drawer session state transitions in `web/tests/voice-token-route.test.mjs`**

- [ ] **Step 2: Run test to verify failure**

Run: `node --test web/tests/voice-token-route.test.mjs`
Expected: FAIL.

- [ ] **Step 3: Implement `LiveVoiceTestDrawer.tsx` and mount「麦克风实时测试」button in `agents/[agentId]/page.tsx`**

Drawer features:
- Header badge: 「真机同款声学参数 (`phone-balanced`) · 不拨号不扣费」
- Controls: 「开始语音测试」 / 「静音」 / 「挂断结束」
- Live indicators: connection state (`idle` / `connecting` / `connected` / `error`), simple mic audio-level meter bar (`AudioContext` analyser, safely cleaned up), live AI/Customer transcript stream (listening to LiveKit `TranscriptionReceived` / data channel events), and first-audio latency display.
- Guaranteed cleanup on close button, remote hangup, or component unmount (`room.disconnect()` + stop local mic tracks).
- Update `docs/ARCHITECTURE_INDEX.md` to register `web/components/consult-v2/LiveVoiceTestDrawer.tsx` and `web/app/api/inquiry-v2/voice/token/route.ts`.

- [ ] **Step 4: Run web tests, lint, build & standalone static sync**

Run:
```bash
node --test web/tests/*.test.mjs
cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static && cd ..
```
Expected: PASS, 0 lint errors, build & sync OK.

- [ ] **Step 5: Commit**

```bash
git add web/components/consult-v2/LiveVoiceTestDrawer.tsx web/components/consult-v2/LiveVoiceTestDrawer.module.css web/app/consult-v2/agents/[agentId]/page.tsx docs/ARCHITECTURE_INDEX.md web/tests/voice-token-route.test.mjs
git commit -m "feat(ui): add LiveVoiceTestDrawer WebRTC mic test to agent editor"
```

---

### Task 4: Repo Map Sync, Independent Code Review, Full Gates, Local `main` Merge & Cleanup

**Files:**
- Modify: `docs/current/REPO_MAP.md`
- Create: `docs/reports/2026-12-28-w1-day3-webrtc-voice-test.md`

- [ ] **Step 1: Regenerate `REPO_MAP.md` and pass all 3 hygiene checks**
- [ ] **Step 2: Independent Code Review (`/requesting-code-review`)** against `git diff main...HEAD` (verify zero SIP leakage on `web-test-*`, zero mic stream leaks, 20KB metadata cap); fix any Critical/Important findings via RED→GREEN
- [ ] **Step 3: Fresh full gate run (`/verification-before-completion`)** (Python full + bridge + Web Node + Lint + Build/sync + 3 hygiene checks) and write `docs/reports/2026-12-28-w1-day3-webrtc-voice-test.md`
- [ ] **Step 4: Merge to local `main`, re-verify core regression, remove worktree `../persona-voice-w1-day3` and delete merged branch `feat/w1-day3-webrtc-voice-test` (DO NOT `git push origin main`)**
