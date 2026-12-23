# CCGPT 3.0 Voice Skills & Real-Device P0 Experience Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a pure-Python declarative event-action `SkillEngine`, modular profile-driven `conversation_presets` / `skill_overrides`, and the four CCGPT 3.0 P0 real-device voice pipeline capabilities (0.8s opening lead silence + parallel assistant intercept, 2s start guard + `<=2` char backchannel filter, graded hostile/wrong-number/soft-reject handling, and filler coordination + async VAD timeout protection) on branch `feat/ccgpt-voice-skills`.

**Architecture:** Consolidate turn protection and voice event rules into a zero-LiveKit declarative `SkillEngine` inside `services/conversation/rules.py` while keeping `TurnPolicyEngine` backward-compatible (`len(RULES) == 9 <= 10`, preserving `R-01..R-20` provenance). Route soft guidance through single-consumption Slot 4 (`LineEvent`) attention in `services/conversation/context.py`, render compact `conversation_presets` in `services/conversation/prompt_builder.py` within the `<= 1,200` character static prompt budget, and bind real-time audio hooks (`opening_audio.py`, `agent.py`, `consultation_voice.py`) to the shared `SkillEngine` and `CallSettings`.

**Tech Stack:** Python 3.12, Pydantic v2, `unittest` (`IsolatedAsyncioTestCase`), LiveKit Agents SDK 1.8.x (`AgentSession`, `SpeechHandle`, `TurnHandlingOptions`).

**Spec:** `docs/superpowers/specs/2026-12-24-ccgpt-voice-skills-design.md`

## Global Constraints

- **Worktree isolation:** All edits, tests, and commits MUST happen inside `/Users/Apple/Documents/Project/persona-voice-ccgpt-skills` on branch `feat/ccgpt-voice-skills`. Never touch `/Users/Apple/Documents/Project/persona-voice`, never merge `main`, and never initiate any real phone call (`ENABLE_REAL_CALLS=0`).
- **Scope boundary:** Pure backend + profile JSON only (`services/conversation/`, `services/agent/`, `services/task/schemas/prompt_config.py`, `services/task/profiles/*.json`, `scripts/sim-scripts/`, `tests/`). Do not modify `web/` UI files.
- **No entity bloat (`AGENTS.md` §5):** Merge capabilities into existing modules (`rules.py`, `call_state.py`, `context.py`, `turn.py`, `prompt_builder.py`, `prompt_config.py`, `opening_audio.py`, `agent.py`, `consultation_voice.py`). Do not create fragmented helper modules in `services/`.
- **Three-place prompt rule & budget (`AGENTS.md` §4.2, §5):** Business talk-track and prompt text may only live in `services/task/profiles/*.json`, `services/conversation/prompt_builder.py`, and `services/conversation/context.py`. Full rendered static system prompt (`build_chat_brain_prompt`) MUST stay `<= 1,200` characters across all profiles (including with 11-digit `colleague_wechat_id` and all 4 presets enabled) and violate zero `_VERBATIM_LINE_RE` (`[「\u201c][^」\u201d]{8,}[」\u201d]`) checks.
- **Rule registry cap (`AGENTS.md` §5):** `len(services.conversation.rules.RULES) <= 10` (keep the 9 canonical IDs `R-01, R-02, R-03, R-05, R-06, R-07, R-08, R-09, R-10`), and `sorted(m for r in RULES for m in r["merged_from"]) == [f"R-{i:02d}" for i in range(1, 21)]`.
- **Single turn logic & zero bare `os.getenv` in turn code:** Turn decisions live once in `rules.py` / `turn.py` and serve `llm_node`, `live_session`, and `text_sim` identically; runtime flags/thresholds read via `CallSettings.from_env()` in `call_state.py`.
- **Strict TDD & test hygiene (`AGENTS.md` §4.7–4.10, §5):** Write failing tests first (verify RED), write minimal code to pass (verify GREEN), never write source-sniffing tests (`scripts/check_repo.py test-hygiene` must pass), never alter existing test expectations to mask bugs (only update expectations where the spec explicitly changed product behavior, citing `AGENTS.md` §4.8 and the spec section in commit messages), and never call `.strip()` on `tts_node`'s async text generator.

## Review Focus

1. **B2B partial rejection false-positive kill:** Supplier says `"我们不做 4070，只做 4090，现在有现货"` or `"没有租赁不过可以先试用"` — must NOT trigger `biz_reject_soft_guide` attention or hangup; must proceed as normal LLM inquiry turn.
2. **2-char substantive reply vs 2-char backchannel:** Supplier says `"没有"` / `"不做"` / `"多少"` / `"哪位"` / `"谁啊"` (2 chars with semantic question/negation) during AI speech — must NOT be blocked by `is_non_interrupting_backchannel`, whereas `"嗯嗯"` / `"好的"` / `"对对"` / `"明白"` (`<=2` chars pure listening backchannel) must block interruption.
3. **Human greeting during uninterruptible opening:** Callee says `"喂，你好，哪位？"` while opening WAV plays with `discard_audio_if_uninterruptible=False` — `on_opening_asr` must NOT false-trigger `F_assistant` hangup, whereas `"您好，智能助理为您代接"` / `"您拨打的电话暂时无法接通"` / `"请在滴声后留言"` must cancel opening playback immediately without farewell and close with `F_assistant`.
4. **Static prompt 1,200-char ceiling with presets + WeChat ID:** Enabling all 4 `conversation_presets` on `workstation_rental_dual` or `plc_replacement` with `buyer_facts.colleague_wechat_id = "13660199577"` must still render `len(build_chat_brain_prompt(task)) <= 1200`.
5. **Disk WAV cache reuse across `opening_lead_silence_s` overrides:** Changing `opening_lead_silence_s` from `0.8` to `0.0` (via env or `skill_overrides`) must reuse the cached raw TTS WAV on disk without re-synthesizing MiniMax TTS or corrupting `duration_s` audit metrics.

---

### Task 1: Declarative `SkillEngine`, Lexicons, and `CallSettings` Foundation

**Files:**
- Modify: `services/conversation/call_state.py`
- Modify: `services/conversation/rules.py`
- Modify: `tests/inquiry/test_conversation_rules.py`
- Create: `tests/inquiry/test_ccgpt_skill_engine.py`

**Interfaces:**
- Consumes: `FAREWELL_PHRASES`, `HELLO_STEP1_REPLY`, `HELLO_STEP2_REPLY`, `HELLO_STEP3_WECHAT_HANGUP` in `services/conversation/rules.py`.
- Produces:
  - Constants in `services/conversation/rules.py`:
    - `OPENING_LEAD_SILENCE_S = 0.8`
    - `BARGE_IN_GUARD_S = 2.0`
    - `BACKCHANNEL_MAX_CHARS = 2`
    - `VAD_TIMEOUT_S = 0.25`
    - `WRONG_NUMBER_APOLOGY_REPLY = "不好意思打错了，打扰了。"`
    - `BIZ_REJECT_ATTENTION_TEXT = "【本轮注意】对方表达无意向或不做此类业务，先用一句简短大白话确认是否完全不涉及，确认不做就礼貌道别结束，绝不强行推销。"`
  - Types & functions in `services/conversation/rules.py`:
    - `SkillHook = Literal["on_opening_asr", "on_user_asr", "on_barge_in", "on_timer", "on_ai_output"]`
    - `SkillTrigger(kind: str, params: dict[str, Any] = field(default_factory=dict))`
    - `SkillAction(kind: str, params: dict[str, Any] = field(default_factory=dict))`
    - `SkillRule(id: str, name: str, hook: SkillHook, enabled: bool = True, priority: int = 100, match_count: int = -1, logic: Literal["AND", "OR"] = "AND", triggers: tuple[SkillTrigger, ...] = (), steps: dict[int, tuple[SkillAction, ...]] = field(default_factory=dict))`
    - `SkillOutcome(matched_rule_id: str | None = None, hit_index: int = 0, block_interruption: bool = False, skip_turn: bool = False, canned_reply: str | None = None, inject_attention: str | None = None, should_hangup: bool = False, disposition: str | None = None, boost_volume: bool = False)`
    - `SkillEngine(rules: list[SkillRule] | None = None, overrides: dict[str, dict[str, Any]] | None = None)` with `.evaluate(hook: SkillHook, event: dict[str, Any]) -> SkillOutcome` and `.hit_counts: dict[str, int]`
    - Pure classifiers: `is_non_interrupting_backchannel(text: str, *, max_chars: int = BACKCHANNEL_MAX_CHARS) -> bool`, `is_assistant_or_voicemail(text: str) -> bool`, `is_hostile_utterance(text: str) -> bool`, `is_explicit_wrong_number(text: str) -> bool`, `is_soft_business_rejection(text: str) -> bool`
    - Extended `TurnDecision` fields: `disposition: str | None = None`, `attention_note: str | None = None`, `matched_skill_id: str | None = None`
    - Extended `TurnPolicyEngine(..., skill_overrides: dict[str, dict[str, Any]] | None = None)` methods: `.evaluate_opening_asr(text: str) -> SkillOutcome`, `.evaluate_barge_in(text: str) -> SkillOutcome`, `.evaluate_ai_output(text: str, *, turn_count: int) -> SkillOutcome`, `.evaluate_timer(*, silence_seconds: float = 0.0, duration_seconds: float = 0.0) -> SkillOutcome`, and `.evaluate_user_turn(user_text: str) -> TurnDecision` delegating through `self.skill_engine`.
  - Extended `CallSettings` & `CallState` in `services/conversation/call_state.py`:
    - `CallSettings`: `opening_lead_silence_s: float = OPENING_LEAD_SILENCE_S` (`VOICE_OPENING_LEAD_SILENCE_S`), `barge_in_guard_s: float = BARGE_IN_GUARD_S` (`VOICE_BARGE_IN_GUARD_S`), `backchannel_max_chars: int = BACKCHANNEL_MAX_CHARS` (`VOICE_BACKCHANNEL_MAX_CHARS`), `vad_timeout_s: float = VAD_TIMEOUT_S` (`VOICE_VAD_TIMEOUT_S`)
    - `CallState`: `pending_attention: str | None = None`, `last_disposition: str | None = None`, `canned_played_this_turn: bool = False`, and `take_pending_attention(self) -> str | None`.

- [ ] **Step 1: Write failing tests in `tests/inquiry/test_ccgpt_skill_engine.py` and `tests/inquiry/test_conversation_rules.py`**

Cover:
1. `SkillEngine` 5 hooks (`on_opening_asr`, `on_barge_in`, `on_user_asr`, `on_timer`, `on_ai_output`), `AND`/`OR` trigger composition, `match_count` cap, step-indexed `steps={1: ..., 2: ..., 3: ...}` progression, and `skill_overrides` (`{"assistant_intercept": {"enabled": False}}`, `{"backchannel_filter": {"max_chars": 1}}`).
2. `on_opening_asr`: hits `"您好，机主正在忙，我是智能助理"` / `"请在滴声后留言"` / `"您拨打的电话是空号"` / `"小助理为您代接"` -> `should_hangup=True, disposition="F_assistant"`; does NOT hit `"喂，你好，哪位？"` or `"请问有什么事"`.
3. `on_barge_in` (`is_non_interrupting_backchannel`): hits 1-2 char listening backchannels (`"嗯"`, `"嗯嗯。"`, `"好的"`, `"对对"`, `"行行"`, `"是的"`, `"明白"`, `"了解"`, `"收到"`, `"哦哦"`) -> `block_interruption=True`; does NOT hit `>2` stripped chars (`"好的你说"`, `"嗯嗯你说吧"`) and does NOT hit 2-char substantive/negation/question words (`"没有"`, `"不做"`, `"不租"`, `"多少"`, `"哪位"`, `"谁啊"`, `"别打"`, `"挂了"`, `"没货"`, `"有的"`).
4. `on_user_asr` graded circuit breaker via `TurnPolicyEngine.evaluate_user_turn`:
   - Hostile (`"你这问题好傻逼啊，滚"`, `"神经病吧天天打骚扰电话，再打报警投诉你们"`) -> `should_hangup=True, canned_reply=None, disposition="E_hostile"`.
   - Wrong number (`"你打错了，我这是私人手机号"`, `"没有这个人，你们打错了"`, `"不是这家公司"`) -> `should_hangup=True, canned_reply=WRONG_NUMBER_APOLOGY_REPLY, disposition="F_wrong_number"`.
   - Soft business rejection (`"我们不做租赁业务的"`, `"暂时没兴趣，不需要"`, `"我们只卖新机不租"`) -> `should_hangup=False, canned_reply=None, attention_note=BIZ_REJECT_ATTENTION_TEXT`.
   - B2B partial rejection (`"我们不做 4070，只做 4090，现在有现货"`, `"没有 4070 但是有 4090 可以租"`, `"不做短租，不过半年以上可以做"`) -> `should_hangup=False, canned_reply=None, attention_note=None` (Review Focus #1).
   - Existing `TurnPolicyEngine` behaviors (`opening_delivered=False` first hello, 3-step hello ladder, post-opening `"嗯。"` skip, substantive reset) remain 100% preserved.
5. `CallSettings.from_env()` parses `VOICE_OPENING_LEAD_SILENCE_S`, `VOICE_BARGE_IN_GUARD_S`, `VOICE_BACKCHANNEL_MAX_CHARS`, `VOICE_VAD_TIMEOUT_S`, and `CallState.take_pending_attention()` consumes once and clears to `None`.
6. `RULES` registry in `test_conversation_rules.py`: `len(RULES) == 9`, all `R-01..R-20` preserved, and `R-02`/`R-06`/`R-07`/`R-08` threshold metadata includes `OPENING_LEAD_SILENCE_S=0.8`, `BARGE_IN_GUARD_S=2.0`, `VAD_TIMEOUT_S=0.25`.

- [ ] **Step 2: Run tests to verify RED**

Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_ccgpt_skill_engine tests.inquiry.test_conversation_rules -v`
Expected: FAIL (`ImportError` / missing `SkillEngine` and constants).

- [ ] **Step 3: Implement `CallSettings`/`CallState` additions in `services/conversation/call_state.py` and `SkillEngine` + rule consolidation in `services/conversation/rules.py`**

Keep `services/conversation/rules.py` completely free of `livekit` imports. Consolidate new threshold descriptions into existing `R-02`, `R-06`, `R-07`, `R-08` entries of `RULES` without adding a 10th rule ID. Ensure `TurnPolicyEngine.evaluate_user_turn` evaluates `opening_first_hello` when `not self.opening_delivered`, marks `self.opening_delivered = True`, and evaluates `on_user_asr` skills (`hostile_hangup` -> `wrong_number_hangup` -> `thinking_ack_skip` -> `hello_ladder` -> `biz_reject_soft_guide`) while keeping `hello_streak` synchronized with `call_state`.

- [ ] **Step 4: Run focused tests and hygiene check to verify GREEN**

Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_ccgpt_skill_engine tests.inquiry.test_conversation_rules -v && .venv-agent/bin/python scripts/check_repo.py test-hygiene`
Expected: PASS (0 failures, test-hygiene `[OK]`).

- [ ] **Step 5: Commit Task 1**

```bash
git add services/conversation/call_state.py services/conversation/rules.py tests/inquiry/test_conversation_rules.py tests/inquiry/test_ccgpt_skill_engine.py docs/superpowers/plans/2026-12-24-ccgpt-voice-skills.md
git commit -m "feat(conversation): add declarative SkillEngine and P0 skill lexicons"
```

---

### Task 2: Modular `conversation_presets` and `skill_overrides` Across Schema, Prompt Builder, and Profiles

**Files:**
- Modify: `services/task/schemas/prompt_config.py`
- Modify: `services/conversation/prompt_builder.py`
- Modify: `services/agent/consultation_voice.py`
- Modify: `services/task/profiles/workstation_rental_dual.json`
- Modify: `services/task/profiles/plc_replacement.json`
- Create: `tests/inquiry/test_ccgpt_presets.py`

**Interfaces:**
- Consumes: `PromptConfig` in `services/task/schemas/prompt_config.py`; `build_chat_brain_prompt` in `services/conversation/prompt_builder.py`.
- Produces:
  - In `services/task/schemas/prompt_config.py`:
    - `CONVERSATION_PRESET_IDS = ("colloquial_short", "confirm_key_facts", "role_boundary", "no_filler_stack")`
    - `ConversationPresetId = Literal["colloquial_short", "confirm_key_facts", "role_boundary", "no_filler_stack"]`
    - `DEFAULT_CONVERSATION_PRESETS: tuple[ConversationPresetId, ...] = ("colloquial_short", "confirm_key_facts", "role_boundary")`
    - `PromptConfig.conversation_presets: list[ConversationPresetId] = Field(default_factory=lambda: list(DEFAULT_CONVERSATION_PRESETS))`
    - `PromptConfig.skill_overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)` (with `@field_validator("skill_overrides")` rejecting any string value matching `_VERBATIM_LINE_RE`).
  - In `services/conversation/prompt_builder.py`:
    - `CONVERSATION_PRESETS: dict[str, str]` (each value `<= 60` chars, zero `_VERBATIM_LINE_RE` matches)
    - `render_conversation_presets_text(presets: Sequence[str] | None) -> str` (returns `""` if empty, else `"预设：" + "；".join(...)`)
    - `SPOKEN_STYLE` moved to `services/conversation/prompt_builder.py` as canonical legacy constant and re-exported in `services/agent/consultation_voice.py` (`from services.conversation.prompt_builder import SPOKEN_STYLE`) so `consultation_voice.py` holds zero hardcoded talk-track strings while legacy imports stay intact.
    - `build_chat_brain_prompt(call_task: CallTaskSpec) -> str` renders active `conversation_presets` and trims redundant `head` wording while preserving every existing contract substring (`你是「{identity}」`, `我方微信号：`, `手机同号`, `勿报我方号`, `仅座机/400`, `分段报`, `座机/400`, `微信号`, `价格数字只能来自对方亲口原话`, `偏好：...`, `【通话准则】`) and keeping total length `<= 1,200` chars across all profiles (even with 11-digit `colleague_wechat_id` and all 4 presets enabled).

- [ ] **Step 1: Write failing tests in `tests/inquiry/test_ccgpt_presets.py`**

Cover:
1. `PromptConfig()` defaults `conversation_presets` to `["colloquial_short", "confirm_key_facts", "role_boundary"]` and `skill_overrides` to `{}`; rejects unknown preset names (`ValidationError`); rejects verbatim ≥8-char quoted talk-track strings inside `skill_overrides` (`ValidationError`).
2. `CallTaskSpec` compilation (`compile_call_tasks(load_profile(...))`) preserves both `conversation_presets` and `skill_overrides` on `workstation_rental_dual` and `plc_replacement`.
3. `CONVERSATION_PRESETS` values each satisfy `len(v) <= 60` and `_VERBATIM_LINE_RE.search(v) is None`; toggling presets (`[]`, `["colloquial_short"]`, all 4 presets) adds/removes their text in `build_chat_brain_prompt(task)`.
4. Static prompt budget ceiling (Review Focus #4): for both `workstation_rental_dual` and `plc_replacement`, with `buyer_facts.colleague_wechat_id = "13660199577"` AND all 4 presets enabled `["colloquial_short", "confirm_key_facts", "role_boundary", "no_filler_stack"]`, `len(build_chat_brain_prompt(task)) <= 1200`.
5. `SPOKEN_STYLE` remains importable from both `services.conversation.prompt_builder` and `services.agent.consultation_voice`.

- [ ] **Step 2: Run tests to verify RED**

Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_ccgpt_presets tests.inquiry.test_dialogue_profile -v`
Expected: FAIL (missing `conversation_presets` / `skill_overrides` / `CONVERSATION_PRESETS`).

- [ ] **Step 3: Implement schema fields, preset rendering, `SPOKEN_STYLE` relocation, and profile JSON defaults**

Update `services/task/schemas/prompt_config.py`, `services/conversation/prompt_builder.py`, `services/agent/consultation_voice.py`, `services/task/profiles/workstation_rental_dual.json`, and `services/task/profiles/plc_replacement.json` (adding `"conversation_presets": ["colloquial_short", "confirm_key_facts", "role_boundary"]` and `"skill_overrides": {"opening": {"lead_silence_s": 0.8}, "barge_in": {"guard_s": 2.0}}`).

- [ ] **Step 4: Run focused, profile, naturalness, and python-bridge tests to verify GREEN**

Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_ccgpt_presets tests.inquiry.test_dialogue_profile tests.inquiry.test_m9a tests.inquiry.test_m9g_naturalness -v && .venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q`
Expected: PASS (all green, `<= 1200` chars verified).

- [ ] **Step 5: Commit Task 2**

```bash
git add services/task/schemas/prompt_config.py services/conversation/prompt_builder.py services/agent/consultation_voice.py services/task/profiles/workstation_rental_dual.json services/task/profiles/plc_replacement.json tests/inquiry/test_ccgpt_presets.py
git commit -m "feat(prompt): add modular conversation_presets and profile skill_overrides"
```

---

### Task 3: Slot 4 `LineEvent` Single-Consumption Attention & Unified Turn Disposition Routing

**Files:**
- Modify: `services/conversation/context.py`
- Modify: `services/conversation/turn.py`
- Modify: `tests/inquiry/test_brain_led_dialogue.py`
- Modify: `tests/inquiry/l1_scenarios/turn_equivalence_golden.json`
- Create: `tests/inquiry/test_ccgpt_slot4_and_turn.py`

**Interfaces:**
- Consumes: `TurnDecision` (`disposition`, `attention_note`, `matched_skill_id`, `should_hangup`, `canned_reply`), `TurnPolicyEngine(..., skill_overrides=...)`, `CallState.take_pending_attention()`.
- Produces:
  - In `services/conversation/context.py`:
    - `AssembledTurnContext.attention_fired: bool = False`
    - `AssembledTurnContext.to_slots_trace()` includes `"attention_fired": self.attention_fired`
    - `_PER_TURN_SYSTEM_KINDS` includes `("【本轮注意】", "attention")` and `summarize_chat_context` includes `"attention": None` (populated when present)
    - `assemble_turn_context(..., consume_attention: bool = True)` and `build_turn_system_messages(core, ...)` consume `call_state.take_pending_attention()` (or fallback `core.pending_attention`) into Slot 4 (`line_events`), clearing it after one turn so subsequent turns have zero stale attention.
  - In `services/conversation/turn.py`:
    - `disposition_to_hangup_reason(disposition: str | None) -> HangupReason`: maps `"E_hostile" -> HangupReason.SUPPLIER_REJECTED`, `"F_wrong_number" -> HangupReason.WRONG_NUMBER`, `"F_assistant" -> HangupReason.VOICEMAIL`, default `HangupReason.TECHNICAL_ERROR`.
    - `plan_turn(policy: TurnPolicyEngine, latest_user_text: str) -> TurnPlan`:
      - `decision.skip_turn` -> `action="skip", reason="pure_backchannel_ack"`
      - `decision.should_hangup and not decision.canned_reply` -> `action="hangup", reason=f"skill_{decision.matched_skill_id or 'hangup'}_{decision.disposition or 'immediate'}"`
      - `decision.canned_reply is not None` -> `action="canned"`; keep exact legacy reason `f"hello_ladder_{decision.hello_streak}" + ...` when `decision.matched_skill_id in (None, "hello_ladder", "opening_first_hello")`, else `f"skill_{decision.matched_skill_id}_{decision.disposition or 'canned'}"`
      - `decision.interruption_directive is not None` -> `action="directive", reason="yield_pass_after_repeated_interruptions"`
      - else -> `action="llm", reason="skill_attention_" + decision.matched_skill_id if decision.attention_note and decision.matched_skill_id else "normal"`
    - `begin_turn`, `run_turn`, and `advance_turn`:
      - Pass `skill_overrides` from `core.call_task.prompt_config.skill_overrides` when constructing `TurnPolicyEngine` in `advance_turn`.
      - When `plan.action == "hangup"`: do not call LLM, set `outcome.reply = ""`, `outcome.should_hangup = True`, record `core.ledger.hangup_reason = disposition_to_hangup_reason(plan.decision.disposition)` and `call_state.last_disposition = plan.decision.disposition`, emit whitebox canned/hangup trace card, and return immediately.
      - When `plan.action == "canned"`: record `call_state.canned_played_this_turn = True`; if `plan.decision.should_hangup`, set `core.ledger.hangup_reason = disposition_to_hangup_reason(plan.decision.disposition)` and `call_state.last_disposition = plan.decision.disposition`.
      - When `plan.decision.attention_note`: write to `call_state.pending_attention` (or `core.pending_attention`) before `assemble_turn_context` so Slot 4 carries it into **this** turn's LLM call (both `to_openai_messages()` and `apply_to_livekit_chat_ctx(chat_ctx)`) and clears it immediately after consumption!

- [ ] **Step 1: Write failing tests in `tests/inquiry/test_ccgpt_slot4_and_turn.py`**

Cover:
1. Soft business rejection (`"我们只做整机销售，不做租赁业务的"`) through `run_turn` / `advance_turn`:
   - Calls LLM (`action == "llm"`), does NOT force-hangup (`should_hangup == False`), injects `BIZ_REJECT_ATTENTION_TEXT` into Slot 4 (`line_events` / OpenAI system message / LiveKit `chat_ctx` / `turn_context_snapshot.chat_ctx["attention"]` and `slots["attention_fired"] == True`).
   - Next turn (`"如果以后有采购需求倒是可以找我们"`): Slot 4 attention is already consumed and cleared (`attention_fired == False`, no `【本轮注意】` in messages).
2. B2B partial rejection (`"我们不做 4070，只做 4090，有两台现货"`) through `run_turn`:
   - Calls LLM normally with `attention_fired == False` and zero `【本轮注意】` message.
3. Hostile utterance (`"神经病啊天天打骚扰电话，滚"`) through `run_turn` / `advance_turn`:
   - `action == "hangup"`, `brain` called 0 times, `agent_reply == ""`, `should_hangup == True`, `hangup_reason == "supplier_rejected"`, `call_state.last_disposition == "E_hostile"`.
4. Explicit wrong number (`"你打错了，不是这家公司"`) through `run_turn` / `advance_turn`:
   - `action == "canned"`, `brain` called 0 times, `agent_reply == WRONG_NUMBER_APOLOGY_REPLY`, `should_hangup == True`, `hangup_reason == "wrong_number"`, `call_state.last_disposition == "F_wrong_number"`.
5. `skill_overrides` on `CallTaskSpec.prompt_config` (`{"wrong_number_hangup": {"enabled": False}}`) disables the 0ms wrong-number skill in `advance_turn` and lets the turn flow to LLM.

- [ ] **Step 2: Run tests to verify RED**

Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_ccgpt_slot4_and_turn -v`
Expected: FAIL (`attention_fired` / `action == "hangup"` / Slot 4 attention missing).

- [ ] **Step 3: Implement Slot 4 attention wiring in `services/conversation/context.py` and turn disposition routing in `services/conversation/turn.py`**

Important nuance in `run_turn` vs `OpenAICompatibleResponder.reply`:
In text-side `run_turn`, `assemble_turn_context` runs in `run_turn` AND `brain.reply` calls `build_turn_context(core)` -> `build_turn_system_messages(core)`. Store the consumed attention on `assembled` AND `core.turn_attention` (cleared at start of next `run_turn` / `begin_turn`) or have `assemble_turn_context(..., consume_attention=False)` peek while `build_turn_system_messages` / LiveKit path consumes once, so BOTH `AssembledTurnContext` (LiveKit `apply_to_livekit_chat_ctx` + `to_openai_messages` + `to_slots_trace`) AND `build_turn_context` see the exact attention string on the current turn and `call_state.pending_attention` is `None` before the next turn!
Also update the 2 spec-changed wrong-number expectations per `AGENTS.md` §4.8 (citing `docs/superpowers/specs/2026-12-24-ccgpt-voice-skills-design.md` §3.3 & §4.3.3):
1. `tests/inquiry/test_brain_led_dialogue.py`: update `LedgerWrapupRemovedTests` to assert that `NOT_MATCHED` business mismatch (`"我们只卖不租，不做租赁"`) still calls the LLM without ledger canned suppression, while explicit wrong number (`"你打错了，我们不是这家公司"`) now triggers the CCGPT 0ms wrong-number Skill (`WRONG_NUMBER_APOLOGY_REPLY`, `hangup_reason == "wrong_number"`, 0 LLM calls).
2. Re-record `E10_operator_end_and_wrong_number` in `tests/inquiry/l1_scenarios/turn_equivalence_golden.json` (after Task 5 wires `llm_node` `hangup`/`canned` disposition, or keep `llm_node` `canned` wrong-number parity consistent right here — verify `E1..E9` and `E11` have zero diff!).

- [ ] **Step 4: Run full `tests/inquiry` suite to verify GREEN**

Run: `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
Expected: PASS (0 failures).

- [ ] **Step 5: Commit Task 3**

```bash
git add services/conversation/context.py services/conversation/turn.py tests/inquiry/test_ccgpt_slot4_and_turn.py tests/inquiry/test_brain_led_dialogue.py tests/inquiry/l1_scenarios/turn_equivalence_golden.json
git commit -m "feat(conversation): wire Slot 4 attention and graded turn hangup dispositions"
```

---

### Task 4: Opening Audio 0.8s Lead Silence & Parallel Opening ASR Assistant Intercept (`F_assistant`)

**Files:**
- Modify: `services/agent/opening_audio.py`
- Modify: `services/agent/consultation_voice.py`
- Modify: `services/agent/agent.py`
- Modify: `tests/test_opening_audio.py`
- Create: `tests/test_ccgpt_voice_pipeline.py`

**Interfaces:**
- Consumes: `OPENING_LEAD_SILENCE_S` from `services/conversation/rules.py`; `TurnPolicyEngine.evaluate_opening_asr(text)` from Task 1; `disposition_to_hangup_reason` from Task 3.
- Produces:
  - In `services/agent/opening_audio.py`:
    - `resolve_opening_lead_silence_s(skill_overrides: dict[str, dict[str, Any]] | None = None, default_s: float | None = None) -> float` (reads `skill_overrides.get("opening", {}).get("lead_silence_s")` or `skill_overrides.get("opening_lead_silence_s")`, falling back to `default_s`, then env `VOICE_OPENING_LEAD_SILENCE_S`, then `OPENING_LEAD_SILENCE_S = 0.8`, clamped to `0.0..3.0`).
    - `prepend_lead_silence(pcm: bytes, sample_rate: int, lead_silence_s: float) -> bytes` (prepends `int(round(sample_rate * max(0.0, lead_silence_s))) * 2` zero bytes `b"\x00"` to 16-bit mono PCM).
    - `OpeningAudio(..., lead_silence_s: float | None = None)`: disk WAV continues storing raw TTS PCM (so cache key & `duration_s` speech metric stay invariant across silence overrides), while `self._frames` prepends `prepend_lead_silence(pcm, self._sample_rate, self._lead_silence_s)` and audit payload adds `"lead_silence_s": round(self._lead_silence_s, 3)`.
  - In `services/agent/consultation_voice.py` & `services/agent/agent.py`:
    - `agent.py` sets `"discard_audio_if_uninterruptible": False` in `TurnHandlingOptions.interruption` so ASR continues transcribing audio while `opening_handle = session.say(opening_text, audio=frames, allow_interruptions=False)` plays.
    - `VoiceController.begin_opening_playout(handle)` / `VoiceController.end_opening_playout()` tracks `self.opening_in_progress: bool` and `self.opening_handle`.
    - `VoiceController.handle_opening_transcript(transcript: str, *, is_final: bool = False) -> bool`:
      - Returns `False` immediately if `not self.opening_in_progress` or `self.finishing` or `self.closed`.
      - Calls `policy.evaluate_opening_asr(transcript)` (runs on both interim and final transcripts so carrier/assistant announcements like `"您好，机主正在忙，小助理为您代接"` abort in 0ms without waiting for full announcement completion!).
      - On `outcome.should_hangup` (`disposition == "F_assistant"`):
        1. Sets `self.opening_in_progress = False`, `self.finishing = True`, `self.ending_requested = True`.
        2. Calls `self.opening_handle.interrupt(force=True)` (if handle has `.interrupt`) and `self.session.clear_user_turn()` (if session has `.clear_user_turn`).
        3. Updates `core.ledger.hangup_reason = HangupReason.VOICEMAIL` and `core.call_state.last_disposition = "F_assistant"` when orchestrator core is present.
        4. Emits `self.journal.emit("call_disposition", {"disposition": "F_assistant", "hook": "on_opening_asr", "matched_skill": outcome.matched_rule_id, "is_final": bool(is_final), "trigger_text": (transcript or "")[:120]})`.
        5. Schedules `asyncio.create_task(self.close_room("assistant_intercept:F_assistant"))` — **no farewell spoken**.
        6. Returns `True`.
      - On non-match during opening when `is_final` is `False`: returns `False` (opening continues uninterrupted).

- [ ] **Step 1: Write failing tests in `tests/test_opening_audio.py` and `tests/test_ccgpt_voice_pipeline.py`**

Cover:
1. `OpeningAudio` default `0.8s` lead silence @ 24kHz prepends 40 silent 20ms frames (`all(b == 0 for b in frame.data)`) before the 10 voiced frames (`total = 50` frames), while disk WAV still stores only the 10 voiced frames (`duration_s == 0.2`, `lead_silence_s == 0.8`), and `lead_silence_s=0.0` (or `VOICE_OPENING_LEAD_SILENCE_S=0` or `skill_overrides={"opening": {"lead_silence_s": 0}}`) yields 10 frames from the exact same cached WAV without opening a TTS session (Review Focus #5).
2. `VoiceController.handle_opening_transcript` during `opening_in_progress=True`:
   - Interim ASR `"您好，智能助理为您代接"` -> calls `opening_handle.interrupt(force=True)`, calls `session.clear_user_turn()`, does NOT call `session.say` (zero farewell), sets `ledger.hangup_reason == HangupReason.VOICEMAIL`, emits `call_disposition` with `disposition="F_assistant"`, and closes room with reason `"assistant_intercept:F_assistant"`.
   - Human greeting `"喂，你好，请问哪位？"` during opening -> returns `False`, does NOT interrupt `opening_handle`, does NOT emit `call_disposition`, does NOT close room (Review Focus #3).
   - After `end_opening_playout()`, assistant keywords in `handle_opening_transcript` return `False`.

- [ ] **Step 2: Run tests to verify RED**

Run: `.venv-agent/bin/python -m unittest tests.test_opening_audio tests.test_ccgpt_voice_pipeline -v`
Expected: FAIL (missing `prepend_lead_silence` / `begin_opening_playout` / `handle_opening_transcript`).

- [ ] **Step 3: Implement 0.8s lead silence in `services/agent/opening_audio.py` and parallel opening ASR intercept in `services/agent/consultation_voice.py` & `services/agent/agent.py`**

Wire `@session.on("user_input_transcribed")` in `agent.py` to pass `(event.transcript, is_final=event.is_final)` to `controller.handle_opening_transcript(...)`, and wrap `opening_handle = session.say(opening_text, audio=frames, allow_interruptions=False)` with `controller.begin_opening_playout(opening_handle)` and `opening_handle.add_done_callback(lambda _h: controller.end_opening_playout())`. Pass `lead_silence_s=resolve_opening_lead_silence_s(v2_task.prompt_config.skill_overrides if v2_task and v2_task.prompt_config else None)` to `OpeningAudio`.

- [ ] **Step 4: Run root and inquiry tests to verify GREEN**

Run: `.venv-agent/bin/python -m unittest tests.test_opening_audio tests.test_ccgpt_voice_pipeline tests.test_voice_consultation -v`
Expected: PASS (0 failures).

- [ ] **Step 5: Commit Task 4**

```bash
git add services/agent/opening_audio.py services/agent/consultation_voice.py services/agent/agent.py tests/test_opening_audio.py tests/test_ccgpt_voice_pipeline.py
git commit -m "feat(agent): add 0.8s opening lead silence and parallel F_assistant ASR intercept"
```

---

### Task 5: 2s Start Guard, `<=2` Char Backchannel Filter, LiveKit Hostile/Filler Coordination & Async VAD Timeout Protection

**Files:**
- Modify: `services/agent/consultation_voice.py`
- Modify: `services/agent/agent.py`
- Modify: `tests/test_ccgpt_voice_pipeline.py`
- Modify: `tests/inquiry/test_llm_node_decision.py`

**Interfaces:**
- Consumes: `BARGE_IN_GUARD_S`, `BACKCHANNEL_MAX_CHARS`, `VAD_TIMEOUT_S`, `TurnPolicyEngine.evaluate_barge_in`, `is_hostile_utterance` from Task 1; `TurnOutcome` (`action="hangup"`, `decision.disposition`, `canned_played_this_turn`) from Task 3.
- Produces:
  - In `services/agent/consultation_voice.py`:
    - `ConsultationAssistant.note_ai_speech_started(now: float | None = None)` / `note_ai_speech_ended()` recording `self.ai_speech_started_at: float | None` and `self.ai_currently_speaking: bool`.
    - `ConsultationAssistant.should_block_barge_in(transcript: str, *, now: float | None = None, is_final: bool = True) -> tuple[bool, str | None]`:
      1. If not `self.ai_currently_speaking` or empty `transcript`: returns `(False, None)`.
      2. High-priority bypass: if `is_hostile_utterance(transcript)` or `self.turn_policy.evaluate_opening_asr(transcript).should_hangup`: returns `(False, None)` (never block emergency circuit breakers!).
      3. `<=2` char backchannel Skill (`self.turn_policy.evaluate_barge_in(transcript).block_interruption`): returns `(True, "backchannel_filter")`.
      4. 2s AI start guard (`self.ai_speech_started_at is not None and (now - self.ai_speech_started_at) < guard_s`): if stripped non-punctuation length `<= 4` (short echo/tail fragment or low-content interjection, excluding explicit questions/negations like `"没有/不做/多少/哪位/打错"`): returns `(True, "barge_in_start_guard_2s")`.
      5. Otherwise returns `(False, None)`.
    - `VoiceController.handle_barge_in_transcript(transcript: str, *, is_final: bool = False, now: float | None = None) -> bool`:
      - Calls `assistant.should_block_barge_in(...)`; when blocked (`True, reason`), calls `self.session.clear_user_turn()` (when `is_final` so LiveKit does not commit the backchannel as a user turn that cuts off AI), emits `emit_turn_policy_decision(self.journal, turn_id=self._current_turn_id(), action="block_interruption", reason=reason, user_text=transcript)`, and returns `True`.
    - `ConsultationAssistant.llm_node`:
      - Propagates `skill_overrides` from `_core_u.call_task.prompt_config.skill_overrides` to `self.turn_policy.set_skill_overrides(...)` when attached.
      - Resets `_cs_u.canned_played_this_turn = False` at turn entry before `begin_turn`.
      - Handles `outcome_u.action == "hangup"` (e.g., `E_hostile`): emits `call_disposition` (`disposition=decision.disposition`, `hook="on_user_asr"`, `matched_skill=decision.matched_skill_id`), yields nothing (0ms silent hangup, zero fillers), and triggers `asyncio.create_task(self.controller.force_close_after_farewell(0.0, f"skill_hangup:{decision.disposition}"))`.
      - Handles `outcome_u.action == "canned"` with `decision.disposition` (e.g., `F_wrong_number`): emits `call_disposition` when `decision.disposition` is set, marks `self._turn_filler_eligible = False` (skipping both text and audio fillers so canned reply never overlaps with a filler!), yields `decision.canned_reply`, and triggers `force_close_after_farewell` (`FAREWELL_FORCE_CLOSE_S` for `F_wrong_number`, `HELLO_HANGUP_FORCE_CLOSE_S` for `technical_error`).
      - Filler coordination guard: if `getattr(_cs_u, "canned_played_this_turn", False)` or `getattr(self, "_skill_audio_played_this_turn", False)`: forces `turn_filler_pending = False` and `filler_budget_ok = False`.
  - In `services/agent/agent.py`:
    - `TimeoutProtectedTurnDetector(inner, *, timeout_s: float = VAD_TIMEOUT_S, audit=None)` implementing `predict_end_of_turn(chat_ctx, *, timeout=None) -> float` with `asyncio.wait_for(..., timeout=self.timeout_s)` (on `asyncio.TimeoutError` or exception, emits `vad_timeout_skipped` via `audit` and immediately returns `1.0` without blocking; proxies `model`, `provider`, `supports_language`, `unlikely_threshold` to `inner`).
    - `_build_turn_detector(*, timeout_s: float = VAD_TIMEOUT_S, audit=None)` wraps `MultilingualModel()` in `TimeoutProtectedTurnDetector` when semantic EOU is enabled.
    - `observe_vad_inference_latency(metrics_obj, *, timeout_s: float = VAD_TIMEOUT_S, audit=None) -> bool`: on `VADMetrics` where per-frame average or max inference latency exceeds `timeout_s`, emits lightweight `vad_timeout_skipped` (`{"stage": "vad_metrics", ...}`) without blocking audio pipeline.

- [ ] **Step 1: Write failing tests in `tests/test_ccgpt_voice_pipeline.py` and `tests/inquiry/test_llm_node_decision.py`**

Cover:
1. `should_block_barge_in` & `handle_barge_in_transcript`:
   - AI speaking at `t=10.0`; at `t=13.5` (after 2s guard), `"嗯嗯"` / `"好的"` / `"对对"` -> blocked with `"backchannel_filter"`, `session.clear_user_turn()` called, `turn_policy_decision` emitted with `action="block_interruption"`.
   - AI speaking at `t=10.0`; at `t=13.5`, `"没有"` / `"不做"` / `"4070多少钱"` -> NOT blocked `(False, None)` (Review Focus #2).
   - AI speaking at `t=10.0`; at `t=10.8` (within 2s start guard), short 3-4 char fragment `"嗯好嘞"` / `"啊是的"` -> blocked with `"barge_in_start_guard_2s"`; hostile `"傻逼滚"` at `t=10.5` -> NOT blocked `(False, None)`.
2. `ConsultationAssistant.llm_node`:
   - Hostile user turn `"滚，别再打骚扰电话了"` -> yields `[]`, 0 brain calls, emits `call_disposition` (`E_hostile`), triggers immediate 0.0s `force_close_after_farewell`.
   - Wrong number `"你打错了，没这个人"` -> yields `[WRONG_NUMBER_APOLOGY_REPLY]`, 0 brain calls, `_turn_filler_eligible == False` (zero filler overlap), emits `call_disposition` (`F_wrong_number`), triggers `force_close_after_farewell`.
   - Pre-existing skill audio (`_skill_audio_played_this_turn = True`) suppresses both timeout text filler (even when brain first chunk is delayed past `timeout_filler_s`) and `_turn_filler_eligible` audio filler!
3. `TimeoutProtectedTurnDetector` & `observe_vad_inference_latency`:
   - Slow inner detector sleeping `0.5s` with `timeout_s=0.05` returns fallback `1.0` in `< 0.15s` and emits `vad_timeout_skipped`.
   - Fast inner detector returning `0.42` passes `0.42` through untouched with zero warning events.

- [ ] **Step 2: Run tests to verify RED**

Run: `.venv-agent/bin/python -m unittest tests.test_ccgpt_voice_pipeline tests.inquiry.test_llm_node_decision -v`
Expected: FAIL (missing `should_block_barge_in`, `TimeoutProtectedTurnDetector`, and `llm_node` `"hangup"` branch).

- [ ] **Step 3: Implement barge-in guard, `llm_node` disposition & filler coordination, and `TimeoutProtectedTurnDetector`**

Wire `agent_state_changed` / `speech_created` / `user_input_transcribed` in `VoiceController.attach()` and `agent.py` cleanly, ensuring existing fake sessions in unit tests (which may be `SimpleNamespace` without `.on` or `.clear_user_turn`) work smoothly via `callable(getattr(...))` guards. Re-verify `test_turn_equivalence.py` (updating `E10` in `turn_equivalence_golden.json` if `llm_node` wrong-number canned output changed `E10`, while confirming `E1..E9` and `E11` stay untouched).

- [ ] **Step 4: Run full root + inquiry test suites to verify GREEN**

Run: `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`
Expected: PASS (0 failures).

- [ ] **Step 5: Commit Task 5**

```bash
git add services/agent/consultation_voice.py services/agent/agent.py tests/test_ccgpt_voice_pipeline.py tests/inquiry/test_llm_node_decision.py tests/inquiry/l1_scenarios/turn_equivalence_golden.json
git commit -m "feat(agent): add 2s barge-in guard, backchannel filter, filler sync, and VAD timeout guard"
```

---

### Task 6: Offline `sim_call.py` P0 Verification, Repo Hygiene, Live Evaluations & Overnight Report

**Files:**
- Modify: `services/conversation/call_loop.py`
- Modify: `services/conversation/simulated_call.py`
- Create: `scripts/sim-scripts/ccgpt-01-opening-assistant.json`
- Create: `scripts/sim-scripts/ccgpt-02-backchannel-and-partial-reject.json`
- Create: `scripts/sim-scripts/ccgpt-03-hostile-hangup.json`
- Create: `tests/inquiry/test_ccgpt_sim_scenarios.py`
- Modify: `docs/ARCHITECTURE_INDEX.md`
- Modify: `docs/current/REPO_MAP.md`
- Create: `docs/reports/2026-12-24-ccgpt-voice-skills-overnight.md`

**Interfaces:**
- Consumes: Tasks 1–5 (`SkillEngine`, `TurnPolicyEngine.evaluate_opening_asr`, `TurnPolicyEngine.evaluate_barge_in`, `run_turn`, `advance_turn`).
- Produces:
  - In `services/conversation/call_loop.py` & `services/conversation/simulated_call.py`:
    - Support optional `opening_asr_line: str | None = None` in `run_text_call` (and `"opening_asr"` metadata in `load_script_config` / `ScriptedSupplier` JSON files): when provided, evaluates `TurnPolicyEngine.evaluate_opening_asr(opening_asr_line)` during opening before turn 1; on `F_assistant` match, records `END_OPENING_ASSISTANT = "opening_assistant_intercept"`, sets `core.ledger.hangup_reason = HangupReason.VOICEMAIL` and `core.call_state.last_disposition = "F_assistant"`, emits whitebox trace card, and ends call in 0 LLM turns without farewell!
    - Ensure `check_whitebox_hard_rules` treats intentional 0ms silent hangup (`policy_action == "hangup"`, e.g. `E_hostile`) as valid (not an accidental `empty_tts_reply` bug!).
  - 3 new deterministic script JSONs in `scripts/sim-scripts/` + offline unit suite `tests/inquiry/test_ccgpt_sim_scenarios.py` verifying all 4 P0 scenarios end-to-end.
  - Updated `docs/ARCHITECTURE_INDEX.md` & regenerated `docs/current/REPO_MAP.md`.
  - Complete overnight delivery report at `docs/reports/2026-12-24-ccgpt-voice-skills-overnight.md` including the 4 morning real-device whitelist (`19221659824`) test steps.

- [ ] **Step 1: Write failing tests in `tests/inquiry/test_ccgpt_sim_scenarios.py`**

Cover end-to-end `run_simulated_call` (zero-network stub brain + scripted supplier) for all 4 P0 scenarios:
1. Opening assistant announcement (`"您好，机主正在忙，小助理为您代接，请问有什么事"`) -> `end_reason == "opening_assistant_intercept"`, `turn_count == 0`, `brain.calls == 0`, `session.call_state.last_disposition == "F_assistant"`, `whitebox_violations == []`.
2. `<=2` char backchannel (`"嗯嗯"`, `"好的"`) + B2B partial rejection (`"我们不做 4070，只做 4090，现在有现货，月租两千三"`): backchannel evaluated as non-interrupting, partial rejection NOT marked `not_matched` / NOT soft-reject guided, call continues to ask follow-up details cleanly (`whitebox_violations == []`).
3. Strong hostile utterance (`"你们有病吧天天打骚扰电话，再打我投诉报警了，滚！"`) -> 0ms silent hangup (`end_reason == "ledger_must_end"`, `session.call_state.last_disposition == "E_hostile"`, `whitebox_violations == []`).
4. Full business rejection (`"我们只做办公电脑销售，完全不做工作站租赁业务"`): does NOT 0ms hangup; injects Slot 4 `【本轮注意】` on that turn so brain confirms politely and wraps up.

- [ ] **Step 2: Run tests to verify RED**

Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_ccgpt_sim_scenarios -v`
Expected: FAIL (missing `opening_asr_line` / `END_OPENING_ASSISTANT` / `check_whitebox_hard_rules` hangup exemption).

- [ ] **Step 3: Implement `call_loop.py` / `simulated_call.py` support, add `scripts/sim-scripts/ccgpt-*.json`, update `docs/ARCHITECTURE_INDEX.md`, and regenerate `docs/current/REPO_MAP.md`**

Run `.venv-agent/bin/python scripts/check_repo.py map` after creating the new test files and updating `docs/ARCHITECTURE_INDEX.md`.

- [ ] **Step 4: Run ALL 6 mandatory verification gates**

1. `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q` -> Expected: `OK`
2. `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q` -> Expected: `OK`
3. `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q` -> Expected: `OK`
4. `.venv-agent/bin/python scripts/check_repo.py test-hygiene && .venv-agent/bin/python scripts/check_repo.py map --check && .venv-agent/bin/python scripts/check-doc-paths.py` -> Expected: all 3 `[OK]`
5. `.venv-agent/bin/python scripts/sim_call.py --no-judge` and `.venv-agent/bin/python scripts/sim_call.py --no-judge --script-file scripts/sim-scripts/ccgpt-01-opening-assistant.json` and `ccgpt-02-backchannel-and-partial-reject.json` and `ccgpt-03-hostile-hangup.json` -> Expected: exit 0, `hard_check_fail=0`
6. `.venv-agent/bin/python scripts/eval_hard_scenarios.py` -> Expected: script finishes cleanly and prints `EVAL_DONE` pass rate.

- [ ] **Step 5: Write `docs/reports/2026-12-24-ccgpt-voice-skills-overnight.md`, re-check doc paths, commit, and push `feat/ccgpt-voice-skills`**

Include commit summary, RED/GREEN test counts, all verification outputs, and the 4 morning whitelist (`19221659824`) live test steps. Push ONLY `feat/ccgpt-voice-skills` (`git push -u origin feat/ccgpt-voice-skills`), never merging `main` and never dialing any number.
