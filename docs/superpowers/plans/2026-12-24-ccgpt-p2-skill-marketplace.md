# CCGPT P2：可扩展 22×34 Skill 市场与可视化配置台 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在已落地的轻量 `SkillEngine` 上，完整复刻云蝠智能 CCGPT 3.0 的 **6 类 22 种触发器 × 6 类 34 种动作** 可扩展 Skill 注册表、运行时动态参数热切换、单技能多变体前置/后置音频池、插件/MCP 注册表，以及 Next.js 可视化 Skill 配置台（`/consult-v2/skills`）。

**Architecture:** `services/conversation/rules.py` 的内置 9 条基础安全规则（`len(RULES) == 9`）保持不动；在旁扩展类型化 `SKILL_TRIGGER_REGISTRY`（22 种）与 `SKILL_ACTION_REGISTRY`（34 种）并支持插件式 handler 注册（未对接外部渠道的动作统一走 Adapter + Mock，确保 0 第三方 Key 全链路跑通）。配置持久化复用现有 SQLite `checkpointer.py`（加 `skill_groups` / `plugin_configs` 表），经 `web/lib/inquiry-v2/python_bridge/` 暴露给 `/consult-v2/skills` 工作台。

**Tech Stack:** Python 3.11+、Pydantic v2、SQLite、Next.js 15、TypeScript、Node test runner。

**Spec:** `docs/superpowers/plans/2026-12-24-ccgpt-full-alignment-roadmap.md`

## Global Constraints

- 守住 `len(RULES) <= 10` 的基础安全规则断言；22×34 扩展目录作为插件化 Registry，不污染核心安全规则清单。
- 所有 Skill 动作里的文本/提示词校验遵守 `_VERBATIM_LINE_RE`（避免硬编码冗长固定台词）与 `AGENTS.md` 提示词 3 点归属。
- 外部动作（企微/短信/Webhook/MCP）必须异步非阻塞执行，失败/超时只记日志事件，绝不中断当前通话音频流。
- 改 `web/` 必须跑 `node --test web/tests/*.test.mjs`、`cd web && npm run lint` 以及 standalone 构建 + 静态资源同步。

## Review Focus

- `AND`/`OR` 嵌套触发器遇到未知 `trigger_type` 或非法参数时，必须在保存/加载阶段直接返回明确校验错误，不能在通话中途崩溃。
- 通话中动态热切换动作（如 `set_max_pause_ms` / `switch_llm_model` / `set_tts_speed`）必须有安全上下界钳制（如停顿 `300~2000ms`、语速 `0.7~1.4`），防止错误配置导致音频失真。
- 单技能 `pre_audio`/`post_audio` 变体池上限 `100` 个，轮播时必须避免连续两次抽到同一个变体（pool size `>= 2` 时）。
- 异步客户触达动作超时（默认 `3s`）不得阻塞主回合状态机，必须返回 `async_dispatched` 并在后台任务记录结果。
- `/consult-v2/skills` 编辑器编辑保存后刷新页面必须完整还原触发组、分步动作、启用状态与预设开关。

---

## File Structure

- Create: `services/conversation/skill_registry.py` — 6 类 22 触发器 + 6 类 34 动作的完整元数据 Registry、参数 Schema 校验、分步 JSON 导入导出与 `SkillMarketplace` 默认 8 个外呼模板。
- Modify: `services/conversation/rules.py` — 让 `SkillEngine` 支持从 `skill_registry.py` 解析注册的 Trigger/Action handler（保留既有 `TurnPolicyEngine` 100% 兼容）。
- Create: `services/agent/runtime_overrides.py` — 处理运行时热切换动作（`switch_llm` / `switch_asr` / `switch_voice` / `adjust_tts_speed` / `adjust_tts_volume` / `set_vad_threshold` / `set_max_pause_ms`）与参数安全钳制。
- Modify: `services/agent/filler_audio.py` — 增加 `SkillAudioVariantPool`（支持单技能 `pre_audio`/`post_audio` 最多 100 个变体防连重随机轮播）。
- Modify: `services/task/runtime/checkpointer.py` — 新增 `skill_groups`、`skill_items`、`plugin_configs` 三张表及 CRUD。
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py` — 暴露 `skills_list` / `skills_save` / `skills_catalog` / `plugins_list` / `plugins_save` / `plugins_test` 命令。
- Create: `web/app/api/inquiry-v2/skills/route.ts` & `web/app/api/inquiry-v2/plugins/route.ts` — API 路由。
- Create: `web/app/consult-v2/skills/page.tsx` — Skill 市场浏览 + AND/OR 触发器编辑器 + 第 1/2/3 次分步动作 + 插件/MCP 管理 + `conversation_presets` 勾选面板。
- Test: `tests/inquiry/test_ccgpt_p2_skill_registry.py`、`tests/test_ccgpt_p2_runtime_overrides.py`、`web/tests/ccgpt-skills-ui.test.mjs`。

---

### Task 1: 完整 6 类 22 触发器 × 6 类 34 动作 Registry 与校验

**Files:**
- Create: `services/conversation/skill_registry.py`
- Modify: `services/conversation/rules.py`
- Test: `tests/inquiry/test_ccgpt_p2_skill_registry.py`

**Interfaces:**
- Produces: `TRIGGER_CATALOG: dict[str, TriggerSpec]`（22 项，覆盖 `semantic / temporal / call / profile / rule / special`）
- Produces: `ACTION_CATALOG: dict[str, ActionSpec]`（34 项，覆盖 `flow / dialogue / outreach / model_override / tool_call / environment`）
- Produces: `validate_skill_item_payload(payload: dict) -> SkillItemSpec`
- Produces: `export_default_outbound_skills() -> list[dict]`（完整 8 个云蝠默认外呼技能，可直接导入编辑）

- [ ] **Step 1: Write failing tests**:
  - 断言 `len(TRIGGER_CATALOG) == 22`、`len(ACTION_CATALOG) == 34`、各自覆盖 6 个分类；
  - 断言未知 `trigger_type` 或越界参数被 `validate_skill_item_payload` 拒绝；
  - 断言 `export_default_outbound_skills()` 返回 8 个技能且全部通过 Schema 校验并保留 `len(RULES) == 9`。
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Implement `skill_registry.py` and connect dynamic dispatch in `SkillEngine`.**
- [ ] **Step 4: Run test to verify pass.**
- [ ] **Step 5: Commit**
  `git commit -m "feat(skills): add 22x34 typed trigger/action registry and 8 default outbound templates"`

---

### Task 2: 运行时动态热切动作 + 前后置音频变体池（≤100）

**Files:**
- Create: `services/agent/runtime_overrides.py`
- Modify: `services/agent/filler_audio.py`
- Test: `tests/test_ccgpt_p2_runtime_overrides.py`

**Interfaces:**
- Produces: `RuntimeOverrideController.apply_action(action_type: str, params: dict) -> OverrideResult`（安全钳制范围：`max_pause_ms ∈ [300, 2000]`、`vad_threshold ∈ [0, 1000]`、`tts_speed ∈ [0.7, 1.4]`、`tts_volume ∈ [0.2, 2.0]`）
- Produces: `SkillAudioVariantPool(variants: list[str], max_variants: int = 100)` with `pick_next() -> str | None`

- [ ] **Step 1: Write failing tests**:
  - 越界值（如 `max_pause_ms=99999`）被安全钳制到 `2000` 并标记 `clamped=True`；
  - `SkillAudioVariantPool` 超 100 个时截断，2+ 变体连续调用 20 次永不相邻重复。
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Implement `RuntimeOverrideController` and `SkillAudioVariantPool`.**
- [ ] **Step 4: Run test to verify pass.**
- [ ] **Step 5: Commit**
  `git commit -m "feat(agent): add clamped runtime override controller and 100-variant skill audio pool"`

---

### Task 3: SQLite Skill 组与插件/MCP 注册表（Webhook / Client / MCP + 在线联调）

**Files:**
- Modify: `services/task/runtime/checkpointer.py`
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py`
- Test: `tests/inquiry/test_ccgpt_p2_skill_registry.py`
- Test: `web/lib/inquiry-v2/python_bridge/tests/test_driver_skills.py`

**Interfaces:**
- Produces: `checkpointer.save_skill_group(...)` / `list_skill_groups()` / `save_plugin_config(...)` / `list_plugin_configs()`
- Produces: `PluginSpec(kind: Literal["webhook", "client", "mcp"], name, endpoint, method, timeout_s, loading_voice, headers, input_schema, output_schema)`
- Produces: Bridge commands `skills_catalog`, `skills_list`, `skills_save`, `plugins_list`, `plugins_save`, `plugins_test`（Mock 模式离线联调）

- [ ] **Step 1: Write failing tests** covering Skill 组增删改查、插件 Schema 校验（含 MCP `timeout_s` 与 `loading_voice`）、以及 Bridge JSON 回包。
- [ ] **Step 2: Run tests to verify failure.**
- [ ] **Step 3: Implement tables, CRUD helpers, and bridge handlers.**
- [ ] **Step 4: Run Python & bridge tests to verify pass.**
- [ ] **Step 5: Commit**
  `git commit -m "feat(bridge): persist skill groups and webhook/client/mcp plugins with bridge APIs"`

---

### Task 4: Next.js 可视化 Skill 市场与配置台（`/consult-v2/skills`）

**Files:**
- Create: `web/app/api/inquiry-v2/skills/route.ts`
- Create: `web/app/api/inquiry-v2/plugins/route.ts`
- Create: `web/app/consult-v2/skills/page.tsx`
- Modify: `web/lib/inquiry-v2/types.ts`
- Test: `web/tests/ccgpt-skills-ui.test.mjs`

**Interfaces:**
- Consumes: Task 3 Bridge commands (`skills_catalog`, `skills_list`, `skills_save`, `plugins_list`, `plugins_save`, `plugins_test`)
- Produces: `/consult-v2/skills` 页面，含 4 个 Tab：`技能组与规则`、`22×34 能力市场`、`插件 / MCP`、`对话预设`。

- [ ] **Step 1: Write failing Node test** (`web/tests/ccgpt-skills-ui.test.mjs`) validating API payload builders, AND/OR trigger group serialization, and step action reordering helpers.
- [ ] **Step 2: Run `node --test web/tests/ccgpt-skills-ui.test.mjs` to verify failure.**
- [ ] **Step 3: Implement API routes, TypeScript types, and `/consult-v2/skills/page.tsx`.**
- [ ] **Step 4: Run full web verification:**
  `node --test web/tests/*.test.mjs && (cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static)`
- [ ] **Step 5: Update `docs/ARCHITECTURE_INDEX.md`, regenerate `REPO_MAP.md`, and commit.**
  `git commit -m "feat(web): add /consult-v2/skills visual skill marketplace and MCP config UI"`
