# W1 Day 2：网页文本测试 + 坏案例台词本双模式存储 & 方案 B AI 四桶分诊闭环 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (with `superpowers:test-driven-development`, `superpowers:requesting-code-review`, and `superpowers:verification-before-completion`) to implement this plan task-by-task in an isolated git worktree. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver W1 Tuesday (Module 2A): dual-mode bad-case script storage (SQLite `eval_scripts` + Git-compatible JSON export for `scripts/sim-scripts/`), automated `expectations` PASS/FAIL grading with diff, Plan B AI 4-bucket white-box triage (`diagnose` / `apply` / `rollback` with hard safety guards), and full integration into the 3-column agent editor's text test drawer.

**Architecture:** Extend `services/task/runtime/checkpointer.py` with `eval_scripts` and `agent_versions` tables (zero new database files). Implement `services/conversation/eval_script_store.py` for CRUD, call-to-script extraction, `expectations` evaluation, and Plan B 4-bucket AI triage (`A`: hotwords/clamped `skill_overrides`; `B`: `guidelines` +1 rule guarded by `<=1,200` chars & `_VERBATIM_LINE_RE`; `C`/`D`: hard-blocked from auto-apply, diagnostic report only) plus versioned rollback on regression. Expose via `driver.py` and `/api/inquiry-v2/eval-scripts/route.ts`, wired into `web/app/consult-v2/agents/[agentId]/page.tsx`.

**Tech Stack:** Python 3.12 (`unittest`, SQLite, Pydantic v2), Next.js 15 App Router (TypeScript, React, `node:test`).

**Spec:** `docs/intent/core-4loop-closure/intent.md` (§2 Contract #1, §3 File Tree, §4 TDD Boundaries) & Feishu schedule `https://zhihui-ai.feishu.cn/wiki/QMZewn4hQibIV4ktWLfcK9Q7npg` (§四 W1 周二 & §九 方案 B).

## Global Constraints

- **Isolated Worktree Required:** Execute in `../persona-voice-w1-day2`, branch `feat/w1-day2-eval-scripts-triage`, branched from clean `main`.
- **Zero New Storage Location:** Add `eval_scripts` (and lightweight `agent_versions` snapshot table if needed) inside existing `services/task/runtime/checkpointer.py` SQLite schema only.
- **Plan B Iron Guardrails:**
  - Bucket `A` (`hotwords` / existing `skill_overrides`): clamp all numeric thresholds strictly within `skill_registry` bounds; reject out-of-range values.
  - Bucket `B` (`guidelines` add/edit 1 rule): enforce static system prompt `<= 1,200` chars AND reject `>=8`-char verbatim script quotes via `_VERBATIM_LINE_RE`.
  - Bucket `C` (ledger/code bug) & Bucket `D` (new hard rule in `rules.py`): **HARD-REJECT `apply`** (return 400 / raise `PermissionError`); only allow exporting a diagnostic report. Never violate `len(RULES) <= 10`.
- **Sim-Call Compatibility:** Exported JSON MUST be 100% runnable by `scripts/sim_call.py --script-file` (preserving `lines: list[str]` + `_comment` alongside `expectations`).
- **TDD & Hygiene:** RED → GREEN → REFACTOR; zero source-slicing tests (`scripts/check_repo.py test-hygiene` passes); `docs/ARCHITECTURE_INDEX.md` + `docs/current/REPO_MAP.md` synced.
- **No Unattended Remote Push & No External Dialing:** Merge to local `main` and clean up worktree/branch after full green gates; do NOT `git push origin main`.

## Review Focus

1. **Bucket C / D privilege escalation attempt:** Calling `apply_suggestion` with bucket `C` or `D` (or tampered payload trying to mutate `rules.py`) must hard-fail with structured error and leave agent config untouched. (Pinned in Task 2 & Task 3)
2. **Bucket B prompt bloat / verbatim script injection:** Suggestion pushing `system_prompt > 1,200` chars or containing `>=8`-char quoted script (`「...」`/`"..."`) must be rejected before saving. (Pinned in Task 2)
3. **Regression detection & clean rollback:** Applying a Bucket A/B suggestion that fixes the target bad case (`FAIL → PASS`) but breaks a previously passing historical script (`PASS → FAIL`) must surface `regressed_script_ids` and restore the exact prior agent version via `rollback`. (Pinned in Task 2)
4. **`sim_call.py` format parity:** Exported JSON must contain `lines` (string array) so `scripts/sim_call.py --script-file <exported.json>` parses it without schema errors. (Pinned in Task 1)
5. **Unsaved editor state in text test:** Running a bad-case script from the editor drawer must test the **current unsaved** `opening_template` / `system_prompt` in memory without forcing a save first. (Pinned in Task 4)

---

### Task 1: SQLite `eval_scripts` Schema & `EvalScriptStore` CRUD + Export + `expectations` Evaluator

**Files:**
- Modify: `services/task/runtime/checkpointer.py`
- Create: `services/conversation/eval_script_store.py`
- Modify: `docs/ARCHITECTURE_INDEX.md`
- Test: `tests/inquiry/test_eval_script_store.py`

**Interfaces:**
- Produces in `services/conversation/eval_script_store.py`:
  - `EvalExpectations` (Pydantic model: `must_not_hangup_before_turn: int | None`, `expected_grade: str | None`, `must_extract_fields: list[str]`)
  - `EvalScriptRecord` (Pydantic model: `script_id`, `title`, `agent_id`, `source_session_id`, `turns: list[dict]`, `expectations: EvalExpectations`, `created_at`, `updated_at`)
  - `EvalScriptStore(db_path=None)`:
    - `save_script(record_or_dict) -> EvalScriptRecord`
    - `get_script(script_id) -> EvalScriptRecord | None`
    - `list_scripts(agent_id: str | None = None, limit: int = 50) -> list[EvalScriptRecord]`
    - `delete_script(script_id) -> bool`
    - `extract_from_call(session_id: str, transcript: list[dict], *, title: str, agent_id: str, expectations: dict | None = None) -> EvalScriptRecord`
    - `export_sim_call_json(script_id: str) -> dict` (emits `_comment`, `lines`, `script_id`, `source_session_id`, `agent_id`, `turns`, `expectations`)
  - `evaluate_script_expectations(run_result: dict, expectations: EvalExpectations) -> dict` returning `{ "passed": bool, "diffs": list[dict] }`

- [ ] **Step 1: Write failing tests in `tests/inquiry/test_eval_script_store.py`**

Assert:
- `eval_scripts` CRUD round-trip (`save_script` → `get_script` → `list_scripts` → `delete_script`).
- `extract_from_call` filters only customer turns into `turns` and persists `source_session_id`.
- `export_sim_call_json` emits `lines: list[str]` matching `scripts/sim_call.py --script-file` format.
- `evaluate_script_expectations` returns `passed=False` with concrete `diffs` when: (a) hangup occurred before `must_not_hangup_before_turn`, (b) `qa_grade != expected_grade`, or (c) any field in `must_extract_fields` is missing; returns `passed=True, diffs=[]` when all match.

- [ ] **Step 2: Run test to verify failure**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_eval_script_store.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'services.conversation.eval_script_store'`).

- [ ] **Step 3: Add `eval_scripts` + `agent_versions` tables in `checkpointer.py` and implement `EvalScriptStore` CRUD/Export/Evaluator in `services/conversation/eval_script_store.py`**

Update `docs/ARCHITECTURE_INDEX.md` to register `services/conversation/eval_script_store.py`.

- [ ] **Step 4: Run tests to verify pass**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_eval_script_store.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add services/task/runtime/checkpointer.py services/conversation/eval_script_store.py docs/ARCHITECTURE_INDEX.md tests/inquiry/test_eval_script_store.py
git commit -m "feat(eval): add eval_scripts SQLite store, sim-call JSON export, and expectations grader"
```

---

### Task 2: Plan B AI 4-Bucket White-Box Triage (`diagnose`, `apply_suggestion`, `rollback`)

**Files:**
- Modify: `services/conversation/eval_script_store.py`
- Test: `tests/inquiry/test_eval_script_store.py` (append Plan B tests)

**Interfaces:**
- Consumes: `AgentStore` (`services/task/agent_store.py`), `_VERBATIM_LINE_RE` (`services/task/schemas/prompt_config.py`), `skill_registry` clamp bounds
- Produces in `services/conversation/eval_script_store.py`:
  - `TriageSuggestion` (`bucket: Literal["A", "B", "C", "D"]`, `root_cause: str`, `turn_index: int | None`, `can_auto_apply: bool`, `patch: dict`, `before_preview: str`, `after_preview: str`)
  - `diagnose_bad_case(script_id: str, trace_turns: list[dict], *, llm_complete=None) -> TriageSuggestion` (deterministic rule-based fallback when `llm_complete` is None / offline; injectable `llm_complete` for 0-token unit tests)
  - `apply_triage_suggestion(agent_id: str, suggestion: TriageSuggestion, *, db_path=None, run_regression_fn=None) -> dict` returning `{ "ok": True, "version_id": str, "agent": dict, "regression": { "passed": int, "failed": int, "regressed_script_ids": list[str] } }`
  - `rollback_agent_version(agent_id: str, version_id: str, *, db_path=None) -> dict`

- [ ] **Step 1: Append failing Plan B tests to `tests/inquiry/test_eval_script_store.py`**

Assert:
- Bucket `C` and Bucket `D` calls to `apply_triage_suggestion` raise `ValueError("bucket_not_auto_applicable")` and leave the agent record unchanged.
- Bucket `A` out-of-range `skill_overrides` (e.g. `vad_silence_ms=99999`) is rejected or strictly clamped per contract; valid `hotwords` addition succeeds and saves a version snapshot.
- Bucket `B` guideline that pushes `system_prompt > 1,200` chars OR contains `>=8`-char verbatim quote is hard-rejected (`ValueError`).
- Valid Bucket `B` apply runs `run_regression_fn`, surfaces `regressed_script_ids` when a historical script flips `PASS → FAIL`, and `rollback_agent_version` restores the exact previous `system_prompt` / `advanced_voice`.

- [ ] **Step 2: Run test to verify failure**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_eval_script_store.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `diagnose_bad_case`, `apply_triage_suggestion` (with hard guards & version snapshot), and `rollback_agent_version` in `services/conversation/eval_script_store.py`**

- [ ] **Step 4: Run inquiry tests to verify pass**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_eval_script_store.py -v && .venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add services/conversation/eval_script_store.py tests/inquiry/test_eval_script_store.py
git commit -m "feat(eval): implement Plan B 4-bucket AI triage with hard guards and version rollback"
```

---

### Task 3: Python Bridge Commands & `/api/inquiry-v2/eval-scripts/route.ts`

**Files:**
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py`
- Modify: `web/lib/inquiry-v2/driver-client.ts`
- Create: `web/app/api/inquiry-v2/eval-scripts/route.ts`
- Test: `web/lib/inquiry-v2/python_bridge/tests/test_eval_and_preview_bridge.py`
- Test: `web/tests/eval-scripts-route.test.mjs`

**Interfaces:**
- Consumes: `EvalScriptStore`, `diagnose_bad_case`, `apply_triage_suggestion`, `rollback_agent_version` (Tasks 1–2)
- Produces:
  - Bridge commands in `driver.py`: `"eval-scripts-list"`, `"eval-scripts-save"`, `"eval-scripts-export"`, `"eval-scripts-run"`, `"eval-scripts-diagnose"`, `"eval-scripts-apply"`, `"eval-scripts-rollback"`
  - HTTP `GET /api/inquiry-v2/eval-scripts` (list or `?script_id=...&format=json` downloadable JSON)
  - HTTP `POST /api/inquiry-v2/eval-scripts` with `action`: `"save"` | `"extract"` | `"run"` | `"diagnose"` | `"apply"` | `"rollback"` (Bucket C/D `apply` MUST return HTTP `400`)

- [ ] **Step 1: Write failing bridge & Node route tests**

- `test_eval_and_preview_bridge.py`: round-trip CRUD, export JSON parity, `run` with `PASS/FAIL`, `diagnose`, `apply` rejecting Bucket C/D, and `rollback` restoring prior version.
- `web/tests/eval-scripts-route.test.mjs`: `GET` list & `?format=json` download headers, `POST` `save`/`run`/`diagnose`/`apply`/`rollback`, verifying Bucket C/D returns HTTP `400`.

- [ ] **Step 2: Run both tests to verify failure**

Run:
```bash
.venv-agent/bin/python -m unittest web/lib/inquiry-v2/python_bridge/tests/test_eval_and_preview_bridge.py -v
node --test web/tests/eval-scripts-route.test.mjs
```
Expected: Both FAIL.

- [ ] **Step 3: Implement bridge commands in `driver.py`, client wrappers in `driver-client.ts`, and `web/app/api/inquiry-v2/eval-scripts/route.ts`**

- [ ] **Step 4: Run bridge + Node tests to verify pass**

Run:
```bash
.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q
node --test web/tests/eval-scripts-route.test.mjs
```
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add web/lib/inquiry-v2/python_bridge/driver.py web/lib/inquiry-v2/driver-client.ts web/app/api/inquiry-v2/eval-scripts/route.ts web/lib/inquiry-v2/python_bridge/tests/test_eval_and_preview_bridge.py web/tests/eval-scripts-route.test.mjs
git commit -m "feat(api): add eval-scripts bridge commands and /api/inquiry-v2/eval-scripts route"
```

---

### Task 4: Agent Editor Text Test Drawer — Bad-Case Replay, PASS/FAIL Diff & Plan B Triage Card

**Files:**
- Modify: `web/lib/inquiry-v2/agent-workbench-helpers.ts`
- Modify: `web/app/consult-v2/agents/[agentId]/page.tsx`
- Modify: `web/app/consult-v2/agents/[agentId]/editor.module.css`
- Test: `web/tests/eval-scripts-route.test.mjs` (append pure helper tests)

**Interfaces:**
- Consumes: `GET/POST /api/inquiry-v2/eval-scripts` (Task 3) & `POST /api/inquiry-v2/eval`
- Produces:
  - Pure helper `formatTriageCardView(suggestion)` & `buildBadCaseRunPayload(agent, scriptId)` in `agent-workbench-helpers.ts`
  - UI inside `agents/[agentId]/page.tsx` text test drawer:
    - Saved bad-case script selector + 「一键复跑」 (passes current unsaved `opening_template` & `system_prompt`) + PASS/FAIL badge & diff list + 「下载 JSON」 button
    - 「AI 诊断」 button → renders 4-bucket Triage Card (`Before → After`)
    - Bucket A/B shows 「一键采纳并重跑回归」 (plus red warning + 「一键回滚」 when `regressed_script_ids.length > 0`)
    - Bucket C/D shows read-only 「复制缺陷诊断单」 (never renders an auto-apply button)

- [ ] **Step 1: Add failing pure-helper unit tests in `web/tests/eval-scripts-route.test.mjs`**

Assert `formatTriageCardView` marks Bucket A/B as `canApply=true` and Bucket C/D as `canApply=false`, and `buildBadCaseRunPayload` includes unsaved `opening_template` and `system_prompt`.

- [ ] **Step 2: Run test to verify failure**

Run: `node --test web/tests/eval-scripts-route.test.mjs`
Expected: FAIL.

- [ ] **Step 3: Implement helpers and wire bad-case replay & Plan B Triage Card into `agents/[agentId]/page.tsx`**

- [ ] **Step 4: Run web tests, lint, build & standalone static sync**

Run:
```bash
node --test web/tests/*.test.mjs
cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static && cd ..
```
Expected: All pass, 0 lint errors, build & sync OK.

- [ ] **Step 5: Commit**

```bash
git add web/lib/inquiry-v2/agent-workbench-helpers.ts web/app/consult-v2/agents/[agentId]/page.tsx web/app/consult-v2/agents/[agentId]/editor.module.css web/tests/eval-scripts-route.test.mjs
git commit -m "feat(ui): wire bad-case script replay and Plan B AI triage card into agent editor drawer"
```

---

### Task 5: Full Verification, 3-Scenario Smoke Test, Independent Code Review, Local `main` Merge & Cleanup

**Files:**
- Modify: `docs/current/REPO_MAP.md`
- Create: `docs/reports/2026-12-28-w1-day2-eval-scripts-triage.md`

- [ ] **Step 1: Regenerate `REPO_MAP.md` and pass all 3 hygiene checks**
- [ ] **Step 2: Run 3-benchmark bad-case replay & Plan B smoke test** (`ccgpt-01-opening-assistant`, `ccgpt-02-backchannel-and-partial-reject`, `ccgpt-03-hostile-hangup` + 1 Bucket A/B apply & rollback + 1 Bucket C/D hard-reject verification)
- [ ] **Step 3: Independent Code Review (`/requesting-code-review`)** against `git diff main...HEAD`; fix any Critical/Important findings via RED→GREEN
- [ ] **Step 4: Fresh full gate run (`/verification-before-completion`)** (Python full + bridge + Web Node + Lint + Build/sync + 3 hygiene checks) and write `docs/reports/2026-12-28-w1-day2-eval-scripts-triage.md`
- [ ] **Step 5: Merge to local `main`, re-verify core regression, remove worktree `../persona-voice-w1-day2` and delete merged branch `feat/w1-day2-eval-scripts-triage` (DO NOT `git push origin main`)**
