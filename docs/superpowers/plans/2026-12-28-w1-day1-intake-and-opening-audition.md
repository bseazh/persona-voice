# W1 Day 1：需求解析 → 外呼人设 + 变量空值兜底 + 开场白一键试听 TTS Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (with `superpowers:test-driven-development`, `superpowers:requesting-code-review`, and `superpowers:verification-before-completion`) to implement this plan task-by-task in an isolated git worktree. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver W1 Monday (Module 1) end-to-end: one-sentence outbound requirement parsing with live LLM (`auto` mode + offline fallback), smart empty-variable smoothing for opening templates (zero `{...}`/`{{...}}` leaks), and one-click TTS audition in the 3-column agent editor with 100% save-refresh persistence.

**Architecture:** Reuse the existing `AgentStore.create_from_request` → `parse_requirement_universal`, `prompt_builder.render_opening_template`, `driver.py` Python bridge, and `/api/inquiry-v2/voice/tts` persistent warm daemon. Centralize `{var}`/`{{var}}` empty-variable smoothing in `services/conversation/prompt_builder.py` so real-device calls, text simulation, and web TTS audition share one single source of truth; expose an `opening-preview` bridge command and wire a compact test-variable + TTS playback bar into `web/app/consult-v2/agents/[agentId]/page.tsx`.

**Tech Stack:** Python 3.12 (`unittest`, Pydantic v2, SQLite), Next.js 15 App Router (TypeScript, React, `node:test`), persistent warm TTS daemon (`minimax_moss` / `qwen_warm_24k`).

**Spec:** `docs/intent/core-4loop-closure/intent.md` (Module 1 · W1 Monday) & Feishu schedule `https://zhihui-ai.feishu.cn/wiki/QMZewn4hQibIV4ktWLfcK9Q7npg`.

## Global Constraints

- **Isolated Worktree Required:** Execute all work in a dedicated git worktree (`../persona-voice-w1-day1`, branch `feat/w1-day1-intake-audition`) created from clean `main`.
- **Two-Brain & Prompt Budget:** Keep `INQUIRY_DECOUPLED_CHAT=1` intact; generated `system_prompt` MUST be `<= 1,200` chars; never enable `BackgroundAudioPlayer`.
- **Single Source of Truth:** Opening template rendering lives ONLY in `services/conversation/prompt_builder.py` (no duplicate placeholder logic in frontend or `agent.py`).
- **TDD Iron Rule (RED → GREEN → REFACTOR):** Every task writes a failing test first, verifies it fails for the right reason, implements minimal code, and verifies green. Never weaken assertions or add source-slicing tests (`scripts/check_repo.py test-hygiene` must pass).
- **Web Build Sync:** Any `web/` edit requires `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static`.
- **Repo Map & Hygiene:** Stage new files before running `.venv-agent/bin/python scripts/check_repo.py map`, and verify `map --check`, `test-hygiene`, and `check-doc-paths.py` all pass.
- **No Unattended Remote Push & No External Dialing:** Never dial any phone number; after full verification and code review pass, merge into local `main`, re-verify on `main`, and **clean up the worktree directory and merged local branch**, leaving `origin/main` untouched for user review.

## Review Focus

1. **Double-brace & unknown placeholders (`{{contact_name}}`, `{foo_bar}`):** Must never leak `{` or `}` into rendered text or TTS audio. (Pinned in Task 1 & Task 3)
2. **Dangling Chinese clauses on empty variables (`"你好，请问是{supplier_short}吗？"` with `supplier_short=""`):** Must smooth into a natural greeting (`"您好，请问方便沟通吗？"`) without broken grammar like `"请问是吗？"` or `"我是，想咨询"`. (Pinned in Task 1)
3. **LLM API timeout / invalid key / malformed JSON in `auto` mode:** Must seamlessly fall back to `offline` template parsing without throwing 500/502 to the homepage. (Pinned in Task 2)
4. **Missing `.venv-agent` in CI / Ubuntu environments (`voice-tts-worker.ts`):** Must resolve Python binary via `INQUIRY_PYTHON` → `.venv-agent/bin/python` → `python3`, never hardcoding `.venv-agent/bin/python`. (Pinned in Task 3)
5. **Rapid double-click / overlapping audio playback in TTS audition:** Clicking「一键试听」while already playing must stop previous audio cleanly, show error feedback on 502/network failure, and never corrupt unsaved editor fields. (Pinned in Task 4)

---

### Task 1: Smart Opening Template Renderer & Empty-Variable Fallback

**Files:**
- Modify: `services/conversation/prompt_builder.py`
- Test: `tests/inquiry/test_opening_template_fallback.py`

**Interfaces:**
- Produces:
  - `render_opening_text(template: str, variables: dict[str, str] | None = None, *, fallback_objective: str = "", fallback_identity: str = "") -> str` in `services/conversation/prompt_builder.py`
  - `render_opening_template(call_task) -> str` in `services/conversation/prompt_builder.py` (refactored to delegate to `render_opening_text`, preserving 100% existing behavior when variables are non-empty)

- [ ] **Step 1: Write the failing test in `tests/inquiry/test_opening_template_fallback.py`**

```python
import unittest
from services.conversation.prompt_builder import render_opening_text


class TestOpeningTemplateFallback(unittest.TestCase):
    def test_supports_single_and_double_brace_variables(self):
        out = render_opening_text(
            "你好，请问是{{supplier_short}}吗？我是{buyer_identity}，找{{contact_name}}。",
            {"supplier_short": "华通算力", "buyer_identity": "采购小李", "contact_name": "王总"},
        )
        self.assertEqual(out, "你好，请问是华通算力吗？我是采购小李，找王总。")

    def test_empty_supplier_short_smooths_awkward_question(self):
        out = render_opening_text(
            "你好，请问是{supplier_short}吗？",
            {"supplier_short": ""},
        )
        self.assertNotIn("{", out)
        self.assertNotIn("}", out)
        self.assertNotIn("请问是吗", out)
        self.assertTrue(len(out) >= 6)

    def test_empty_contact_and_surname_leaves_zero_placeholders_or_broken_clauses(self):
        out = render_opening_text(
            "您好，我是{{caller_surname}}先生，想找{{contact_name}}咨询工作站租赁。",
            {"caller_surname": "", "contact_name": ""},
        )
        self.assertNotIn("{", out)
        self.assertNotIn("}", out)
        self.assertNotIn("我是先生", out)
        self.assertNotIn("想找咨询", out)
        self.assertIn("工作站租赁", out)

    def test_unknown_placeholders_are_never_leaked(self):
        out = render_opening_text(
            "您好，{{unknown_var}}这边想问一下{another_missing}报价。",
            {},
        )
        self.assertNotIn("{", out)
        self.assertNotIn("}", out)
        self.assertIn("报价", out)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_opening_template_fallback.py -v`
Expected: FAIL with `ImportError: cannot import name 'render_opening_text'`

- [ ] **Step 3: Implement `render_opening_text` and wire `render_opening_template` in `services/conversation/prompt_builder.py`**

Implement `render_opening_text(template, variables=None, *, fallback_objective="", fallback_identity="") -> str`:
1. Normalize both `{{key}}` and `{key}` lookups against `variables` (stripped strings).
2. Before stripping empty placeholders, apply targeted Chinese empty-slot smoothing rules when a referenced variable is empty:
   - Empty `{supplier_short}` / `{supplier_name}` inside `请问是{...}吗[？?]?` → replace that clause with `请问方便沟通吗？`
   - Empty `{caller_surname}` before `先生`/`女士`/`经理`/`总` → drop `我是{caller_surname}(先生|女士|经理|总)[，,]?` (or replace with `您好，`)
   - Empty `{contact_name}` after `找`/`联系`/`请问` → drop `找{contact_name}` / `联系{contact_name}` cleanly
   - Empty `{buyer_identity}` after `我是` → drop `我是{buyer_identity}[，。,.]?`
3. Replace remaining known non-empty `{key}` / `{{key}}` with their values, strip any remaining `{[^}]*}` / `\{\{[^}]*\}\}` placeholders, collapse duplicate punctuation (`，，`, `。，`, leading punctuation), and if the result is empty or `< 4` chars fall back to a clean greeting using `fallback_identity` / `fallback_objective` (or `"您好，请问现在方便沟通吗？"`).
4. Refactor `render_opening_template(call_task)` to extract `supplier_name`, `supplier_short`, `buyer_identity`, `caller_surname` (from `call_task.buyer_facts` if present), `contact_name` (from `call_task.supplier` if present) and delegate to `render_opening_text`.

- [ ] **Step 4: Run unit tests + existing inquiry regression**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_opening_template_fallback.py -v && .venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
Expected: All tests PASS (`0` failures).

- [ ] **Step 5: Commit**

```bash
git add services/conversation/prompt_builder.py tests/inquiry/test_opening_template_fallback.py
git commit -m "feat(prompt): add smart empty-variable fallback for opening templates"
```

---

### Task 2: `AgentStore.create_from_request` Auto-LLM Parsing + `<=1,200` Char Budget Guard

**Files:**
- Modify: `services/task/agent_store.py`
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py`
- Test: `tests/inquiry/test_agent_intake_auto.py`

**Interfaces:**
- Consumes: `parse_requirement_universal` in `services/task/main_agent/intake.py`, `render_opening_text` from Task 1
- Produces:
  - `AgentStore.create_from_request(self, request_text: str, *, name: str | None = None, direction: Literal["outbound", "inbound"] = "outbound", group_id: str = "default", mode: Literal["auto", "live", "offline"] = "auto", llm_complete: Callable | None = None) -> AgentRecord`
  - `_cmd_agents_save(payload)` in `driver.py` forwards optional `payload.get("mode", "auto")` to `create_from_request`

- [ ] **Step 1: Write the failing test in `tests/inquiry/test_agent_intake_auto.py`**

```python
import tempfile
import unittest
from pathlib import Path
from services.task.agent_store import AgentStore
from services.conversation.prompt_builder import render_opening_text


FIVE_OUTBOUND_REQUESTS = [
    "帮我找深圳工作站租赁供应商，问清楚 RTX 4090 月租、半年租和 13% 专票",
    "外呼联系服务器机柜托管服务商，询价 42U 机柜月费和带宽价格",
    "找工业视觉相机供应商询价，确认 500 万像素型号现货和交期",
    "帮我问注塑机配件厂家，没联系人姓氏，问螺杆报价和质保期",
    "联系冷链物流供应商，询价华东到华南恒温运输每公斤报价和时效",
]


class TestAgentIntakeAuto(unittest.TestCase):
    def test_five_outbound_demands_respect_budget_and_zero_placeholder_leaks(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "agents.sqlite")
            with AgentStore(db_path=db) as store:
                for req in FIVE_OUTBOUND_REQUESTS:
                    rec = store.create_from_request(req, direction="outbound", mode="offline")
                    self.assertEqual(rec.direction, "outbound")
                    self.assertTrue(rec.opening_template.strip())
                    self.assertLessEqual(len(rec.system_prompt), 1200)
                    rendered = render_opening_text(rec.opening_template, {"supplier_short": "", "contact_name": ""})
                    self.assertNotIn("{", rendered)
                    self.assertNotIn("}", rendered)

    def test_auto_mode_uses_injected_llm_and_falls_back_cleanly_on_error(self):
        calls = {"n": 0}
        def failing_llm(system_prompt: str, user_prompt: str) -> str:
            calls["n"] += 1
            raise RuntimeError("simulated_llm_timeout")

        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "agents.sqlite")
            with AgentStore(db_path=db) as store:
                rec = store.create_from_request(
                    "联系冷链物流供应商询价华东到华南每公斤报价和时效",
                    direction="outbound",
                    mode="auto",
                    llm_complete=failing_llm,
                )
                self.assertGreaterEqual(calls["n"], 1)
                self.assertTrue(rec.opening_template.strip())
                self.assertLessEqual(len(rec.system_prompt), 1200)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_agent_intake_auto.py -v`
Expected: FAIL with `TypeError: AgentStore.create_from_request() got an unexpected keyword argument 'mode'`

- [ ] **Step 3: Implement `mode="auto"` + `<=1,200` char clamp in `services/task/agent_store.py` and wire `driver.py`**

1. In `services/task/agent_store.py`:
   - Add helper `_resolve_live_llm_complete()` that returns a lightweight OpenAI-compatible completion callable (with `timeout=12s`) when `DEEPSEEK_API_KEY` or `OPENAI_API_KEY` or `DASHSCOPE_API_KEY` is configured in env (reuse existing intake LLM helper if present in `services/task/main_agent/intake.py`, otherwise wrap cleanly); returns `None` when no key is set.
   - Update `create_from_request` signature to accept `mode: Literal["auto", "live", "offline"] = "auto"` and `llm_complete=None`.
   - When `mode == "auto"`: pick `llm_complete or _resolve_live_llm_complete()`; if available, call `parse_requirement_universal(text, mode="live", llm_complete=fn, fallback_to_template=True)` inside `try/except Exception` and fall back to `mode="offline"` on any error.
   - Clamp `_render_system_prompt_from_spec(spec)` to `<= 1200` chars cleanly at the last line/sentence boundary.
2. In `web/lib/inquiry-v2/python_bridge/driver.py`:
   - In `_cmd_agents_save`, pass `mode=payload.get("mode") or "auto"` to `store.create_from_request(...)`.

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_agent_intake_auto.py -v && .venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add services/task/agent_store.py web/lib/inquiry-v2/python_bridge/driver.py tests/inquiry/test_agent_intake_auto.py
git commit -m "feat(intake): upgrade agent creation to auto LLM mode with offline fallback and 1200-char guard"
```

---

### Task 3: Python Bridge `opening-preview`, TTS Worker Resolver Fix, and `/api/inquiry-v2/voice/tts` Template Audition

**Files:**
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py`
- Modify: `web/lib/inquiry-v2/driver-client.ts`
- Modify: `web/lib/inquiry-v2/voice-tts-worker.ts`
- Modify: `web/app/api/inquiry-v2/voice/tts/route.ts`
- Test: `web/lib/inquiry-v2/python_bridge/tests/test_opening_preview_bridge.py`
- Test: `web/tests/opening-audition-route.test.mjs`

**Interfaces:**
- Consumes: `render_opening_text` (Task 1)
- Produces:
  - Bridge command `"opening-preview"` in `driver.py`:
    - Input: `{ opening_template: str, variables?: dict[str, str], fallback_objective?: str, fallback_identity?: str }`
    - Output: `{ ok: True, rendered_text: str, placeholder_leaks: int }`
  - `openingPreview(payload)` in `web/lib/inquiry-v2/driver-client.ts`
  - `resolvePythonBin(repoRoot)` reused in `web/lib/inquiry-v2/voice-tts-worker.ts`
  - `POST /api/inquiry-v2/voice/tts` accepts EITHER `{ text, ... }` (existing) OR `{ opening_template, variables?, ... }` (renders via `openingPreview` first, returns `{ ok, rendered_text, audio_base64, audio_mime, provider, tts_latency_ms }`)

- [ ] **Step 1: Write failing Python bridge test (`web/lib/inquiry-v2/python_bridge/tests/test_opening_preview_bridge.py`) and Node route test (`web/tests/opening-audition-route.test.mjs`)**

Python bridge test assertions:
- Calling `_cmd_opening_preview({"opening_template": "你好，请问是{{supplier_short}}吗？找{{contact_name}}。", "variables": {"supplier_short": "", "contact_name": ""}})` returns `ok=True`, `placeholder_leaks=0`, `"{" not in rendered_text`, `"请问是吗" not in rendered_text`.
- Non-empty variables render verbatim.

Node route test assertions:
- `POST /api/inquiry-v2/voice/tts` with `{ opening_template: "你好，请问是{{supplier_short}}吗？", variables: { supplier_short: "" }, dry_run: true }` (or mocked synthesizer / preview-only flag) returns `200`, `ok: true`, `rendered_text` with zero `{` or `}`.
- Empty `text` and empty `opening_template` returns `400` (`text_required`).
- `resolvePythonBin` in `voice-tts-worker.ts` respects `INQUIRY_PYTHON` env var.

- [ ] **Step 2: Run both tests to verify they fail**

Run:
```bash
.venv-agent/bin/python -m unittest web/lib/inquiry-v2/python_bridge/tests/test_opening_preview_bridge.py -v
node --test web/tests/opening-audition-route.test.mjs
```
Expected: Both FAIL.

- [ ] **Step 3: Implement `opening-preview` in `driver.py` + `driver-client.ts`, fix `voice-tts-worker.ts`, and extend `voice/tts/route.ts`**

1. Register `"opening-preview": _cmd_opening_preview` in `driver.py` using `render_opening_text`.
2. Export `openingPreview` and `resolvePythonBin` from `driver-client.ts`; import `resolvePythonBin` in `voice-tts-worker.ts` instead of hardcoded `.venv-agent/bin/python`.
3. In `web/app/api/inquiry-v2/voice/tts/route.ts`:
   - If `body.opening_template` is provided (and `body.text` is absent), call `openingPreview({ opening_template, variables })` to obtain `rendered_text`.
   - If `body.preview_only === true`, return `{ ok: true, rendered_text }` immediately (zero TTS latency for live typing preview & deterministic route tests).
   - Otherwise call `warmSynthesize(rendered_text, speed, { voice_id, vol, pitch, emotion })` and return `{ ...out, rendered_text }`.

- [ ] **Step 4: Run bridge + Node tests to verify pass**

Run:
```bash
.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q
node --test web/tests/opening-audition-route.test.mjs
```
Expected: All PASS.

- [ ] **Step 5: Commit**

```bash
git add web/lib/inquiry-v2/python_bridge/driver.py web/lib/inquiry-v2/driver-client.ts web/lib/inquiry-v2/voice-tts-worker.ts web/app/api/inquiry-v2/voice/tts/route.ts web/lib/inquiry-v2/python_bridge/tests/test_opening_preview_bridge.py web/tests/opening-audition-route.test.mjs
git commit -m "feat(tts): add opening-preview bridge, empty-var audition route, and portable python resolver"
```

---

### Task 4: 3-Column Agent Editor — Opening Preview & One-Click TTS Audition UI

**Files:**
- Modify: `web/lib/inquiry-v2/agent-workbench-helpers.ts`
- Modify: `web/app/consult-v2/agents/[agentId]/page.tsx`
- Modify: `web/app/consult-v2/agents/[agentId]/editor.module.css`
- Test: `web/tests/opening-audition-route.test.mjs` (append helper & save-refresh contract tests)

**Interfaces:**
- Consumes: `POST /api/inquiry-v2/voice/tts` (Task 3)
- Produces:
  - `buildOpeningAuditionRequest(input: { opening_template: string; variables: Record<string, string>; tts_voice?: string; speed?: number })` in `web/lib/inquiry-v2/agent-workbench-helpers.ts`
  - UI controls in `web/app/consult-v2/agents/[agentId]/page.tsx` Basic tab:
    - Compact test-variable inputs (`供应商简称`、`联系人姓氏`, default empty or editable)
    - Rendered opening preview box (shows exact text sent to TTS)
    - 「一键试听 TTS」 / 「停止播放」 button with latency badge (`tts_latency_ms` ms) and error alert

- [ ] **Step 1: Add failing unit tests for `buildOpeningAuditionRequest` in `web/tests/opening-audition-route.test.mjs`**

Assert:
- Trims `opening_template`, preserves empty string variables (`{ supplier_short: "", contact_name: "" }`), forwards `voice_id` only when non-empty, clamps `speed` to `[0.5, 2.0]`, and returns `null` when `opening_template` is blank.

- [ ] **Step 2: Run test to verify it fails**

Run: `node --test web/tests/opening-audition-route.test.mjs`
Expected: FAIL (`buildOpeningAuditionRequest` not exported).

- [ ] **Step 3: Implement helper and wire Opening Audition UI into `web/app/consult-v2/agents/[agentId]/page.tsx`**

1. Implement `buildOpeningAuditionRequest` in `web/lib/inquiry-v2/agent-workbench-helpers.ts`.
2. In `web/app/consult-v2/agents/[agentId]/page.tsx`:
   - Add state: `auditionVars` (`{ supplier_short: "", contact_name: "" }`), `auditionLoading`, `auditionPlaying`, `auditionPreviewText`, `auditionLatencyMs`, `auditionError`, and `audioRef` (`useRef<HTMLAudioElement | null>(null)`).
   - `handleAuditionOpening()`: stop any existing `audioRef.current` playback first (prevents overlapping audio on double-click), POST to `/api/inquiry-v2/voice/tts`, update `auditionPreviewText` and `auditionLatencyMs`, create `new Audio(\`data:\${data.audio_mime || "audio/mp3"};base64,\${data.audio_base64}\`)`, play it, and clean up on `ended`/`error`/unmount.
   - Clean up audio on unmount via `useEffect`.
   - Verify `handleSave()` persists `opening_template`, `system_prompt`, `conversation_presets`, `advanced_voice`, `skill_ids`, `kb_ids`, `task_spec` and `loadAgent()` restores 100% of fields on page refresh.

- [ ] **Step 4: Run web tests, lint, and production build + standalone static sync**

Run:
```bash
node --test web/tests/*.test.mjs
cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static
```
Expected: All Node tests pass, 0 lint errors, Next.js build succeeds, standalone static assets synced.

- [ ] **Step 5: Commit**

```bash
git add web/lib/inquiry-v2/agent-workbench-helpers.ts web/app/consult-v2/agents/[agentId]/page.tsx web/app/consult-v2/agents/[agentId]/editor.module.css web/tests/opening-audition-route.test.mjs
git commit -m "feat(ui): add opening variable test inputs and one-click TTS audition in agent editor"
```

---

### Task 5: Repo Map Sync, Live 5-Demand Smoke Test, Code Review, Merge to Local `main` & Worktree Cleanup

**Files:**
- Modify: `docs/current/REPO_MAP.md` (auto-generated by `scripts/check_repo.py map`)
- Create: `docs/reports/2026-12-28-w1-day1-intake-audition.md` (evidence & acceptance report)

- [ ] **Step 1: Regenerate `REPO_MAP.md` and run all 3 repo hygiene checks**

```bash
git add docs/current/REPO_MAP.md
.venv-agent/bin/python scripts/check_repo.py map
.venv-agent/bin/python scripts/check_repo.py map --check
.venv-agent/bin/python scripts/check_repo.py test-hygiene
.venv-agent/bin/python scripts/check-doc-paths.py
```
Expected: All 3 print `[OK]`. Commit `docs/current/REPO_MAP.md` if modified.

- [ ] **Step 2: Run Live 5-Demand Outbound Acceptance Smoke Test (using configured model API key)**

Run a quick inline Python verification script (no temp files left in repo) that:
1. Calls `AgentStore.create_from_request(..., direction="outbound", mode="auto")` on 5 outbound B2B demands (workstation rental, server colocation, industrial camera, missing-surname injection-molding parts, cold-chain logistics).
2. Verifies 5/5 generate valid `AgentRecord`s with `len(system_prompt) <= 1200`, non-empty `opening_template`, non-empty `target_fields`, and `0` placeholder leaks when rendered with empty variables.
3. Verifies save + reload round-trip (`save_agent` → `get_agent`) preserves 100% of edited fields.
4. Calls `tts_daemon` / `/api/inquiry-v2/voice/tts` on a workstation opening containing model numbers (`RTX 4090`) and records actual `provider`, `audio_base64` length, and `tts_latency_ms` (target `< 2000ms`).

- [ ] **Step 3: Independent Code Review (`/requesting-code-review`)**

Dispatch a fresh reviewer subagent against `git diff main...HEAD` checking:
- Adherence to `AGENTS.md` iron rules (`<=1,200` chars, no source-slicing tests, no new DB, no external dialing).
- All 5 Review Focus items are covered by real tests.
- Fix any Critical or Important findings immediately (RED→GREEN) and re-run all tests.

- [ ] **Step 4: Fresh Full Verification Gate (`/verification-before-completion`)**

Run EVERY gate fresh after final edit and record exact counts:
```bash
.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q
.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q
node --test web/tests/*.test.mjs
cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static && cd ..
.venv-agent/bin/python scripts/check_repo.py map --check
.venv-agent/bin/python scripts/check_repo.py test-hygiene
.venv-agent/bin/python scripts/check-doc-paths.py
```
Write the verification evidence & 5-demand outbound test table to `docs/reports/2026-12-28-w1-day1-intake-audition.md` and commit.

- [ ] **Step 5: Merge into Local `main`, Re-Verify, and Clean Up Worktree & Branch**

1. Switch to main repo `/Users/Apple/Documents/Project/persona-voice` on `main`.
2. Merge `feat/w1-day1-intake-audition` (`git merge --no-ff feat/w1-day1-intake-audition`).
3. Re-run core regression on `main` (`tests/inquiry`, bridge tests, `web/tests/*.test.mjs`, `check_repo.py map --check`) to confirm clean merge.
4. Remove the temporary worktree and delete the merged local branch:
   ```bash
   git worktree remove ../persona-voice-w1-day1
   git branch -d feat/w1-day1-intake-audition
   git worktree list
   ```
5. **STOP HERE — DO NOT run `git push origin main`** (leave local `main` ready for user inspection and push).
