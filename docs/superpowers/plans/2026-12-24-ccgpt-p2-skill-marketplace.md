# CCGPT P2：可扩展 22×34 Skill 市场与可视化配置台 TDD 详尽实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task. Strictly follow `superpowers:test-driven-development` (RED → GREEN → REFACTOR) and `superpowers:systematic-debugging`. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在现有轻量 `SkillEngine` 上，完整复刻云蝠智能 CCGPT 3.0 的 **6 类 22 种触发器 × 6 类 34 种动作** 可扩展 Skill 注册表、通话中动态参数安全钳制热切换、单技能 `pre_audio/post_audio` 多变体池（≤100）、Webhook/Client/MCP 插件注册表，以及采用 `docs/design/ccgpt-design-system.md` Token 的 **`/consult-v2/skills` 可视化 Skill 市场与配置台**。

**Architecture:** `services/conversation/rules.py` 的内置 9 条基础安全规则（`len(RULES) == 9`）保持不动；新建 `services/conversation/skill_registry.py` 承载 22×34 类型化元数据 Registry、参数 Schema 校验与 8 个默认外呼技能模板；运行时动态热切动作收口于 `services/agent/runtime_overrides.py`；SQLite 配置表复用 `services/task/runtime/checkpointer.py`（加 `skill_groups`、`skill_items`、`plugin_configs` 三张表，不动 P3 的 `qa_reports`/`eval_runs` 表）。前端通过 CSS Modules 严格遵循 `docs/design/ccgpt-design-system.md` 的 `--pv-*` Token 与触发器/动作语义芯片色板。

**Tech Stack:** Python 3.11+、unittest、Pydantic v2、SQLite、Next.js 15 standalone、TypeScript、CSS Modules、Node test runner。

**Spec:**
- 总路线图：`docs/superpowers/plans/2026-12-24-ccgpt-full-alignment-roadmap.md`
- 视觉设计规范：`docs/design/ccgpt-design-system.md`
- 前置基线：`main@2fe9e23`（已含 P0 SkillEngine 与 P3 质检/对比台）

## Global Constraints

1. **守住基础安全规则上限**：`services/conversation/rules.py` 内置 `len(RULES) == 9 <= 10` 断言必须保持不变；22×34 扩展能力放到 `skill_registry.py` 插件注册表里。
2. **存储单一来源**：复用 SQLite `services/task/runtime/checkpointer.py` 加表，不新建第三套数据库。
3. **非阻塞异步触达**：外部动作（Webhook/企微/短信/MCP）默认异步 Mock 执行且超时 `<= 3s`，绝不阻塞实时音频流。
4. **并行边界（与 P1 正交）**：**禁止修改** `services/conversation/call_state.py`、`services/conversation/context.py`、`services/conversation/supplier_memory.py`、`services/conversation/archive.py`、`services/task/main_agent/intake.py`、`services/agent/qwen_streaming_stt.py`、`services/agent/minimax_tts.py`、`services/agent/consultation_voice.py`。
5. **UI 与测试卫生铁律**：`/consult-v2/skills` 严格使用 CSS Modules + `--pv-*` Token（绝不改 `globals.css`）；严格 RED → GREEN → REFACTOR；禁止切源码式测试；改 `web/` 必跑 `build` + 同步 `.next/standalone/.next/static`；严禁推 `main` 或拨号。

## Review Focus

1. **非法/未知触发器或动作**：保存含未知 `trigger_type` 或非法 `action_type` 的 Skill 时，必须在 `validate_skill_item_payload` 阶段抛出明确 `ValueError`，不能等到通话中途崩。
2. **参数越界防炸音**：动态热切动作收到 `max_pause_ms=99999`、`tts_speed=5.0`、`vad_threshold=-50` 时，必须安全钳制到合法区间并标记 `clamped=True`。
3. **变体音频池防连重**：`SkillAudioVariantPool` 超 `100` 个截断至 `100`；当变体数 `>= 2` 时连续 20 次 `pick_next()` 绝不相邻重复。
4. **MCP / Webhook 超时与路径校验**：`PluginSpec` 必须校验 `endpoint` 非空、`timeout_s` 限制在 `0.5~30.0s`，Mock 联调测试不得发起真实外网请求。
5. **模板完整性**：`export_default_outbound_skills()` 导出的 8 个云蝠默认外呼技能必须 100% 通过 `validate_skill_item_payload` 校验。

---

## File Structure

- Create: `services/conversation/skill_registry.py` — 6 类 22 触发器 × 6 类 34 动作 Registry、Schema 校验、8 个默认外呼模板。
- Modify: `services/conversation/rules.py` — 仅在 `SkillEngine` 增加对 `skill_registry` 动态 handler 的可选查找入口（不改 `RULES`）。
- Create: `services/agent/runtime_overrides.py` — `RuntimeOverrideController`（安全钳制热切 LLM/ASR/音色/语速/音量/VAD/停顿）。
- Modify: `services/agent/filler_audio.py` — 新增 `SkillAudioVariantPool`（上限 100 变体、防连重）。
- Modify: `services/task/runtime/checkpointer.py` — 新增 `skill_groups`、`skill_items`、`plugin_configs` 三张表与 CRUD。
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py` — 注册 `skills_catalog`, `skills_list`, `skills_save`, `plugins_list`, `plugins_save`, `plugins_test`。
- Modify: `web/lib/inquiry-v2/driver-client.ts` & `web/lib/inquiry-v2/types.ts` — 类型化封装。
- Create: `web/app/api/inquiry-v2/skills/route.ts` & `web/app/api/inquiry-v2/plugins/route.ts` — API 路由。
- Create: `web/lib/inquiry-v2/skill-helpers.ts` — 纯函数（触发组 AND/OR 序列化、分步动作排序、芯片颜色映射）。
- Create: `web/app/consult-v2/skills/skills.module.css` & `web/app/consult-v2/skills/page.tsx` — 4 Tab 可视化工作台：`技能组与规则`、`22×34 能力市场`、`插件 / MCP`、`对话预设`。
- Test: `tests/inquiry/test_ccgpt_p2_skill_registry.py`、`tests/test_ccgpt_p2_runtime_overrides.py`、`web/lib/inquiry-v2/python_bridge/tests/test_driver_skills.py`、`web/tests/ccgpt-skills-ui.test.mjs`。

---

### Task 1: 6 类 22 触发器 × 6 类 34 动作 Registry 与 8 个默认外呼模板

**Files:**
- Create: `services/conversation/skill_registry.py`
- Modify: `services/conversation/rules.py`
- Test: `tests/inquiry/test_ccgpt_p2_skill_registry.py`

**Interfaces:**
- Produces: `TRIGGER_CATALOG: dict[str, TriggerSpec]`（22 项，6 类：`semantic / temporal / call / profile / rule / special`）
- Produces: `ACTION_CATALOG: dict[str, ActionSpec]`（34 项，6 类：`flow / dialogue / outreach / model_override / tool_call / environment`）
- Produces: `validate_skill_item_payload(payload: dict) -> SkillItemSpec`
- Produces: `export_default_outbound_skills() -> list[dict]`（8 个默认外呼技能）

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败测试 `tests/inquiry/test_ccgpt_p2_skill_registry.py`**
  - `test_catalog_counts_exact_22_triggers_and_34_actions_across_6_categories`
  - `test_validate_rejects_unknown_trigger_and_unknown_action`
  - `test_validate_rejects_bad_logic_and_negative_timeout`
  - `test_default_8_outbound_skills_all_pass_validation_and_rules_stay_9`
- [ ] **Step 2: 跑测试确认 RED**
- [ ] **Step 3: 实现 `skill_registry.py` 与 `SkillEngine` 动态查找挂钩。**
- [ ] **Step 4: 跑测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(skills): add 22x34 typed trigger/action registry and 8 default outbound templates"`

---

### Task 2: 运行时动态热切动作 + `<=100` 变体音频池

**Files:**
- Create: `services/agent/runtime_overrides.py`
- Modify: `services/agent/filler_audio.py`
- Test: `tests/test_ccgpt_p2_runtime_overrides.py`

**Interfaces:**
- Produces: `RuntimeOverrideController.apply_action(action_type: str, params: dict) -> OverrideResult(applied, clamped, effective_value, reason)`
  - 安全区间：`max_pause_ms ∈ [300, 2000]`、`vad_threshold ∈ [0, 1000]`、`tts_speed ∈ [0.7, 1.4]`、`tts_volume ∈ [0.2, 2.0]`
- Produces: `SkillAudioVariantPool(variants: list[str], max_variants: int = 100)` with `pick_next() -> str | None`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败测试 `tests/test_ccgpt_p2_runtime_overrides.py`**
  - `test_runtime_override_clamps_out_of_range_pause_vad_speed_volume`
  - `test_runtime_override_rejects_unknown_action_without_crashing`
  - `test_audio_variant_pool_caps_100_and_never_repeats_adjacent`
  - `test_audio_variant_pool_empty_returns_none`
- [ ] **Step 2: 跑测试确认 RED**
- [ ] **Step 3: 实现 `RuntimeOverrideController` 与 `SkillAudioVariantPool`。**
- [ ] **Step 4: 跑测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(agent): add clamped runtime override controller and 100-variant audio pool"`

---

### Task 3: SQLite Skill 组 / 插件 MCP 注册表与 Python Bridge API

**Files:**
- Modify: `services/task/runtime/checkpointer.py`
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py`
- Test: `tests/inquiry/test_ccgpt_p2_skill_registry.py`
- Test: `web/lib/inquiry-v2/python_bridge/tests/test_driver_skills.py`

**Interfaces:**
- Produces: `PluginSpec(id, kind: Literal["webhook", "client", "mcp"], name, endpoint, method, timeout_s, loading_voice, headers, input_schema, output_schema)`
- Produces: Bridge 命令 `skills_catalog`, `skills_list`, `skills_save`, `plugins_list`, `plugins_save`, `plugins_test`（Mock 联调）

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败测试**
  - `test_checkpointer_skill_group_and_plugin_roundtrip_in_memory`
  - `test_plugin_spec_rejects_empty_endpoint_and_invalid_timeout`
  - `test_driver_skills_catalog_returns_22_and_34`
  - `test_driver_plugins_test_runs_mock_without_network`
- [ ] **Step 2: 跑测试确认 RED**
- [ ] **Step 3: 实现 SQLite 表、CRUD 与 Bridge 分发。**
- [ ] **Step 4: 跑 Python & Bridge 测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(bridge): persist skill groups and webhook/client/mcp plugins with bridge APIs"`

---

### Task 4: `/consult-v2/skills` 可视化 Skill 市场与配置台（复用 CCGPT Token）

**Files:**
- Modify: `web/lib/inquiry-v2/driver-client.ts` & `web/lib/inquiry-v2/types.ts`
- Create: `web/app/api/inquiry-v2/skills/route.ts` & `web/app/api/inquiry-v2/plugins/route.ts`
- Create: `web/lib/inquiry-v2/skill-helpers.ts`
- Create: `web/app/consult-v2/skills/skills.module.css` & `web/app/consult-v2/skills/page.tsx`
- Test: `web/tests/ccgpt-skills-ui.test.mjs`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 写失败 Node 测试 `web/tests/ccgpt-skills-ui.test.mjs`**
  - `serializeTriggerGroup`：支持 `AND`/`OR` 嵌套并剔除空条件
  - `reorderActionSteps`：交换第 1/2/3 次命中动作后自动重编 `action_index`
  - `getChipToneForTriggerCategory`：映射触发器/动作类别到 `--pv-chip-*` 语义色板
  - `buildPluginPayload`：校验 MCP `timeout_s` 与 `loading_voice` 边界
- [ ] **Step 2: 跑 Node 测试确认 RED**
- [ ] **Step 3: 实现 API 路由、`skill-helpers.ts`、`skills.module.css` 与 `/consult-v2/skills/page.tsx`（含 `技能组与规则`、`22×34 能力市场`、`插件 / MCP`、`对话预设` 4 个 Tab）。**
- [ ] **Step 4: 跑全部门禁：**
  - `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
  - `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`
  - `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q`
  - `node --test web/tests/*.test.mjs`
  - `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static`
  - `.venv-agent/bin/python scripts/check_repo.py test-hygiene`
  - `.venv-agent/bin/python scripts/check_repo.py map`（同步 `docs/ARCHITECTURE_INDEX.md`）
  - `.venv-agent/bin/python scripts/check-doc-paths.py`
- [ ] **Step 5: 提交交付报告 `docs/reports/2026-12-24-ccgpt-p2-delivery.md` 并 `git push -u origin feat/ccgpt-p2-skill-market`（绝不推 `main`、绝不拨号）。**
