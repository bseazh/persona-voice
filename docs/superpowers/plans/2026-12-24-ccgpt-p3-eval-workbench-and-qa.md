# CCGPT P3：对比测试台 + 防自嗨 A–F 质检与雷达图 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 复刻云蝠智能 CCGPT 3.0 的测试与质检闭环：实现 **「仅看 `<CUSTOMER>` 防自嗨 `A > B > C > D > E > F` 质检 + ≤3 短标签 + 原因总结 + 强制字段抽取」**、整通多维打分与雷达图、`/consult-v2/eval`（最多 **`6 提示词 × 6 模型` 同屏对比** + 反向客户剧本 + **`无回应 / 杂音 / 挂断`** 3 个一键边界测试按钮），以及 `/consult-v2/calls` 气泡级 ASR 耗时、单通 TTS 成本与点头像跳句回放。

**Architecture:** 后端复用现有 `services/conversation/scoring.py`（从接口占位升级为真实打分器）、`services/delivery/verifier/grounded_verifier.py`（增加严格角色隔离的 `A–F` 意向判定）和 `services/conversation/simulated_call.py`（批量并发对比 runner）；LLM 调用统一支持 Mock/离线驱动，确保无 API Key 环境 CI 全绿。前端新建 `/consult-v2/eval` 并增强 `/consult-v2/calls`。

**Tech Stack:** Python 3.11+、Pydantic v2、SQLite/PostgreSQL、Next.js 15、TypeScript、Node test runner。

**Spec:** `docs/superpowers/plans/2026-12-24-ccgpt-full-alignment-roadmap.md`

## Global Constraints

- 质检前置过滤默认：`duration_s > 15` 且 `effective_turns > 2` 且排除 `F` 级（已在开场秒挂的小助理直接标 `F_assistant` 跳过 LLM 省算力）。
- **防自嗨红线**：意向分类 Prompt 只向模型传 `<CUSTOMER>` 证据判定等级，绝不因 `<AI>` 主动说「加微信/发报价」而虚判为 A/B 级。
- 业务短标签硬顶：每通 `<= 3` 个标签，单标签 `<= 4` 个汉字。
- 离线 CI 与单测禁止依赖真实外呼或公网付费 LLM；对比 runner 与质检均支持注入 Mock responder。
- 改 `web/` 必须同步 `.next/standalone/.next/static`。

## Review Focus

- AI 主动说「那我加您微信发配置单行吗」而客户只回「不用了，没兴趣」→ 必须判 `C`（绝不能误判成 `A`）。
- AI 主动说「好的加微信」，客户全程沉默挂断（有效轮次 `<= 2`）→ 前置过滤跳过或兜底 `C`。
- `6 提示词 × 6 模型` 批量对比中某一路模型超时/报错 → 该单元格标记 `error` 并继续完成其余路对比，不能整批崩溃。
- 标签生成返回 5 个超长标签时 → 确定性后处理截断为最多 3 个且每个 `<= 4` 字。
- 反向客户剧本库允许用户新增个人剧本且不影响 `scripts/sim-scripts/` 的内置基准台词本。

---

## File Structure

- Modify: `services/conversation/scoring.py` — 实现 `QaReport`、`CallScorecard`（总分 + 多维雷达图分数）、`evaluate_call_qa(...)`（严格 `only <CUSTOMER>` 判级 + 前置过滤 + 标签硬截断 + 字段抽取）。
- Modify: `services/conversation/simulated_call.py` — 新增 `run_comparison_matrix(prompts, models, script, *, responder_factory=...)` 支持最多 `6 × 6` 并发对比与单路容错。
- Modify: `services/task/runtime/checkpointer.py` — 复用 SQLite 加 `qa_reports` 与 `eval_runs` 表（大块逐字稿继续存引用）。
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py` — 暴露 `eval_compare`, `eval_boundary_step`, `eval_scripts_list`, `qa_analyze`。
- Create: `web/app/api/inquiry-v2/eval/route.ts` & `web/app/api/inquiry-v2/qa/route.ts`。
- Create: `web/app/consult-v2/eval/page.tsx` — 同屏对比工作台（最多 6 提示词 / 6 模型 + 反向客户剧本 + `无回应[测试]` / `杂音[测试]` / `挂断[测试]` + 一键质检预览）。
- Modify: `web/app/consult-v2/calls/page.tsx` — 增强详情抽屉：点头像跳句回放、客户气泡显示 `asr_latency_ms`、顶部显示 `tts_cost_cny_est` 与雷达图组件。
- Test: `tests/inquiry/test_ccgpt_p3_qa_and_scoring.py`、`tests/inquiry/test_ccgpt_p3_compare_matrix.py`、`web/tests/ccgpt-eval-ui.test.mjs`。

---

### Task 1: 仅看 `<CUSTOMER>` 防自嗨 A–F 质检 + 标签硬截断 + 雷达图打分

**Files:**
- Modify: `services/conversation/scoring.py`
- Test: `tests/inquiry/test_ccgpt_p3_qa_and_scoring.py`

**Interfaces:**
- Produces: `IntentGrade = Literal["A", "B", "C", "D", "E", "F"]`
- Produces: `QaReport(grade, tags, reason_summary, extracted_fields, skipped_by_filter, filter_reason)`
- Produces: `CallScorecard(total_score, dimensions: dict[str, float])`
- Produces: `format_tagged_transcript(turns) -> str`（输出 `<AI>...</AI><CUSTOMER>...</CUSTOMER>`）
- Produces: `evaluate_call_qa(turns, *, duration_s, pre_disposition=None, extraction_schema=None, llm_fn=None) -> QaReport`

- [ ] **Step 1: Write failing tests**:
  - `test_ai_wechat_offer_with_customer_refusal_grades_c_not_a`
  - `test_prefilter_skips_short_call_and_keeps_f_assistant_disposition`
  - `test_tags_truncated_to_max_3_and_4_chars`
  - `test_grade_priority_order_a_over_b_over_c_over_d_over_e_over_f`
  - `test_scorecard_outputs_normalized_0_100_radar_dimensions`
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Implement `scoring.py` with deterministic fallback heuristic when `llm_fn is None` and strict `<CUSTOMER>` tagging.**
- [ ] **Step 4: Run test to verify pass.**
- [ ] **Step 5: Commit**
  `git commit -m "feat(qa): implement customer-only A-F QA classifier, tag caps, and radar scorecard"`

---

### Task 2: `6 提示词 × 6 模型` 批量对比矩阵 + 3 个边界模拟事件

**Files:**
- Modify: `services/conversation/simulated_call.py`
- Modify: `services/task/runtime/checkpointer.py`
- Test: `tests/inquiry/test_ccgpt_p3_compare_matrix.py`

**Interfaces:**
- Produces: `run_comparison_matrix(prompts: list[PromptVariant], models: list[str], script: list[dict], *, max_prompts: int = 6, max_models: int = 6, responder_factory=None) -> ComparisonResult`
- Produces: `simulate_boundary_event(event: Literal["no_response", "noise", "hangup"], state) -> dict`

- [ ] **Step 1: Write failing tests**:
  - 超出 `6` 提示词或 `6` 模型抛 `ValueError`；
  - 单路模型抛出超时异常时，其余单元格仍成功返回；
  - `simulate_boundary_event("no_response" | "noise" | "hangup")` 返回确定性的 `SkillEngine` 动作与事件快照。
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Implement matrix runner and persist run summaries in `eval_runs` / `qa_reports`.**
- [ ] **Step 4: Run test to verify pass.**
- [ ] **Step 5: Commit**
  `git commit -m "feat(eval): add 6x6 comparison matrix runner and boundary event simulator"`

---

### Task 3: Python Bridge + Next.js `/consult-v2/eval` 对比工作台

**Files:**
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py`
- Create: `web/app/api/inquiry-v2/eval/route.ts`
- Create: `web/app/api/inquiry-v2/qa/route.ts`
- Create: `web/app/consult-v2/eval/page.tsx`
- Test: `web/tests/ccgpt-eval-ui.test.mjs`

**Interfaces:**
- Consumes: Task 1 & 2 via Bridge (`eval_compare`, `eval_boundary_step`, `eval_scripts_list`, `qa_analyze`)
- Produces: `/consult-v2/eval` 可视化对比台（提示词槽位 1–6、模型勾选 1–6、反向客户剧本下拉、底栏 `无回应[测试]`/`杂音[测试]`/`挂断[测试]`、右侧一键质检测试面板）。

- [ ] **Step 1: Write failing Node tests** validating matrix grid shaping, boundary action payload, and QA tag display helpers.
- [ ] **Step 2: Run Node test to verify failure.**
- [ ] **Step 3: Implement bridge commands, API routes, and `/consult-v2/eval/page.tsx`.**
- [ ] **Step 4: Verify Node tests, lint, build, and standalone copy.**
- [ ] **Step 5: Commit**
  `git commit -m "feat(web): add /consult-v2/eval 6x6 comparison workbench and boundary buttons"`

---

### Task 4: `/consult-v2/calls` 详情增强（跳句回放 + 气泡 ASR 耗时 + 成本 + 雷达图）

**Files:**
- Modify: `web/app/consult-v2/calls/page.tsx`
- Modify: `web/lib/inquiry-v2/call-archive.ts`
- Test: `web/tests/ccgpt-eval-ui.test.mjs`

- [ ] **Step 1: Write failing tests** for timestamp jump-to-utterance calculation and SVG radar polygon coordinate generator.
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Update `call-archive.ts` and `calls/page.tsx` to render clickable avatar jump-to-audio, per-bubble `asr_latency_ms` badge, `tts_cost_cny_est` badge, A–F badge, and inline SVG radar chart.**
- [ ] **Step 4: Run full Python + bridge + web tests + lint + build + standalone sync + hygiene checks.**
- [ ] **Step 5: Commit**
  `git commit -m "feat(web): add jump-to-utterance replay, ASR latency, TTS cost, and radar chart on calls page"`
