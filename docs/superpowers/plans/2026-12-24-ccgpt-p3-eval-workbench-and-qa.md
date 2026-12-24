# CCGPT P3：对比测试台 + 防自嗨 A–F 质检与雷达图 TDD 详尽实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task. Strictly follow `superpowers:test-driven-development` (RED → GREEN → REFACTOR) and `superpowers:systematic-debugging` on any failure. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 优先建立整套 CCGPT 3.0 复刻工程的「客观尺子与质检门禁」——在复用 `persona-voice` 既有契约的基础上，交付 **「仅看 `<CUSTOMER>` 防自嗨 `A > B > C > D > E > F` 质检 + ≤3 短标签 + 原因总结 + 字段抽取」**、**填满现有 `scoring.py::CallScore / score_call` 多维打分与雷达图**、**`6 提示词 × 6 模型` 批量对比矩阵 + 3 个边界事件模拟器**、以及采用 `docs/design/ccgpt-design-system.md` 规范的 **`/consult-v2/eval` 对比工作台**与 **`/consult-v2/calls` 详情增强**。

**Architecture:** 后端严格沿用现有预留接口与数据库：`services/conversation/scoring.py` 保持 `CallScore` 与 `score_call` 签名向后兼容并扩展 QA/雷达图能力；持久化复用 SQLite `services/task/runtime/checkpointer.py` 新增 `qa_reports` 与 `eval_runs` 表（大块逐字稿不塞表，仅存引用或摘要）；批量对比复用 `services/conversation/simulated_call.py` 与 `services/conversation/rules.py::SkillEngine`。前端严格采用 `docs/design/ccgpt-design-system.md` 的浅色工作台 Token（CSS Modules 局部作用域，绝不污染 `globals.css`）。

**Tech Stack:** Python 3.11+、unittest、Pydantic v2、SQLite、Next.js 15 standalone、TypeScript、CSS Modules、Node test runner。

**Spec:**
- 总路线图：`docs/superpowers/plans/2026-12-24-ccgpt-full-alignment-roadmap.md`
- 视觉设计规范：`docs/design/ccgpt-design-system.md`
- 前置基线：`main@74ba3e7`（已含 `SkillEngine` 与 P0 语音防呆）

## Global Constraints

1. **契约兼容铁律**：必须复用并填满 `services/conversation/scoring.py` 的 `CallScore` 与 `score_call(call_id, transcript=..., result=...)` 现有签名，禁止另起平行打分模块或改坏现有调用方。
2. **存储单一来源**：复用 SQLite `services/task/runtime/checkpointer.py` 加表（`qa_reports`、`eval_runs`），禁止新建第三套数据库文件。
3. **防自嗨红线**：意向分类 Prompt 与确定性判定器**只允许依据 `<CUSTOMER>` 标签内容**判级，完全忽略 `<AI>` 与 `<SEAT>` 中的主动邀约/加微信/报价话术。
4. **质检前置过滤默认**：`duration_s <= 15` 或 `effective_turns <= 2` 或已有前置处置 `pre_disposition == "F_assistant"` 时，跳过 LLM 质检并直接返回明确原因（节省算力且防噪音）。
5. **标签硬截断**：`tags` 列表硬顶最多 `3` 个，每个标签去空白后硬顶最多 `4` 个字符；超限由确定性后处理截断。
6. **UI 设计系统约束**：`/consult-v2/eval` 与 `/consult-v2/calls` 新样式必须使用 `docs/design/ccgpt-design-system.md` 的 `--pv-*` Token，且通过 CSS Modules 局部隔离。
7. **测试卫生与安全红线**：严格 RED → GREEN → REFACTOR；禁止切源码式测试（`scripts/check_repo.py test-hygiene` 必过）；禁止依赖真实外呼或公网付费 LLM（全部支持 Mock 驱动）；改 `web/` 必跑 `build` + 同步 `.next/standalone/.next/static`；严禁向陌生号码拨号或推 `main`。

## Review Focus

1. **AI 自嗨诱饵**：`<AI>那我加您微信发报价单行吗？</AI><CUSTOMER>不用了，没兴趣。</CUSTOMER>` → 必须判 `C`（严禁因 AI 提到「加微信」误判 `A`/`B`）。
2. **前置处置优先**：开场秒挂的小助理（`pre_disposition="F_assistant"`, `duration_s=4.0`, `turns=1`）→ 必须直接判 `F`、`skipped_by_filter=True`、`filter_reason="pre_disposition_f"`，且 **0 次调用 `llm_fn`**。
3. **短通话去噪**：`duration_s=10.0` 且无 `pre_disposition` → 必须跳过 LLM、`skipped_by_filter=True`、`grade="C"`（兜底无意向）。
4. **单路容错**：`6 提示词 × 6 模型` 对比矩阵中某 1 路抛出 `TimeoutError` → 该单元格记录 `status="error"` 与错误摘要，其余 35 路正常返回且整批不崩溃。
5. **恶意/脏标签与超限**：`llm_fn` 返回 5 个超长标签（如 `["有明确采购意向", "需要进一步跟进确认", "价格敏感", "现货", "深圳"]`）或非法等级 `"Z"` → 标签截断为最多 3 个且每个 `<=4` 字；非法等级安全回落兜底 `"C"`。

---

## File Structure

- Modify: `services/conversation/scoring.py` — 填满 `CallScore` / `score_call`，新增 `IntentGrade`, `QaReport`, `format_tagged_transcript`, `evaluate_call_qa`。
- Modify: `services/conversation/simulated_call.py` — 新增 `PromptVariant`, `ComparisonCell`, `ComparisonResult`, `run_comparison_matrix`, `simulate_boundary_event`。
- Modify: `services/task/runtime/checkpointer.py` — 新增 `qa_reports` 与 `eval_runs` 表及 CRUD（`save_qa_report`, `get_qa_report`, `save_eval_run`, `list_eval_runs`）。
- Create: `tests/inquiry/l1_scenarios/ccgpt_qa_golden_fixture.json` — 前后端共用的 A–F 防自嗨黄金夹具。
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py` — 注册 `qa_analyze`, `eval_compare`, `eval_boundary_step`, `eval_scripts_list`, `eval_runs_list`。
- Create: `web/app/api/inquiry-v2/qa/route.ts` — 质检接口。
- Create: `web/app/api/inquiry-v2/eval/route.ts` — 对比矩阵 / 边界测试 / 剧本列表接口。
- Create: `web/app/consult-v2/eval/eval.module.css` & `web/app/consult-v2/eval/page.tsx` — 基于 `docs/design/ccgpt-design-system.md` 的对比测试与质检工作台。
- Modify: `web/lib/inquiry-v2/call-archive.ts` & `web/app/consult-v2/calls/page.tsx` — 增强详情抽屉：点头像跳句回放、气泡 `asr_latency_ms`、顶部 `tts_cost_cny_est`、A–F 徽章与 SVG 雷达图。
- Test: `tests/inquiry/test_ccgpt_p3_qa_and_scoring.py`、`tests/inquiry/test_ccgpt_p3_compare_matrix.py`、`web/lib/inquiry-v2/python_bridge/tests/test_driver_eval_qa.py`、`web/tests/ccgpt-eval-ui.test.mjs`。

---

### Task 1: `scoring.py` 防自嗨 A–F 质检 + `score_call` 雷达图打分（含黄金夹具）

**Files:**
- Create: `tests/inquiry/l1_scenarios/ccgpt_qa_golden_fixture.json`
- Modify: `services/conversation/scoring.py`
- Test: `tests/inquiry/test_ccgpt_p3_qa_and_scoring.py`

**Interfaces:**
- Consumes: `services/conversation/archive.py`（保留 `NOT_IMPLEMENTED` 常量兼容性）
- Produces:
  - `IntentGrade = Literal["A", "B", "C", "D", "E", "F"]`
  - `format_tagged_transcript(turns: list[dict[str, Any]]) -> str`
  - `sanitize_tags(raw_tags: list[str], *, max_tags: int = 3, max_chars: int = 4) -> list[str]`
  - `QaReport(call_id, grade, tags, reason_summary, extracted_fields, skipped_by_filter, filter_reason, raw_source)`（frozen dataclass）
  - `evaluate_call_qa(call_id: str, turns: list[dict[str, Any]], *, duration_s: float, pre_disposition: str | None = None, extraction_schema: dict[str, str] | None = None, default_grade: IntentGrade = "C", llm_fn: Callable[[str], str] | None = None) -> QaReport`
  - `score_call(call_id: str, *, transcript: list[dict[str, Any]] | None = None, result: dict[str, Any] | None = None) -> CallScore`（填满 `status="ok"`, `dimensions={"opening": ..., "goal_coverage": ..., "spoken_conciseness": ..., "interruption_control": ..., "hallucination_safety": ...}`，值域 `0.0~100.0`，无逐字稿时返回 `status="missing_transcript"` 而不伪造分数）

**TDD Boundary Contract（RED → GREEN）：**
- 黄金夹具 `ccgpt_qa_golden_fixture.json` 必须包含至少 8 条固定样本：
  1. `G1_ai_self_bias_trap`：AI 说「加微信发报价单」，客户说「不用了没兴趣」→ 预期 `grade == "C"`
  2. `G2_explicit_wechat_intent`：客户说「可以，你加我微信发我报价」→ 预期 `grade == "A"`
  3. `G3_warm_follow_up`：客户说「大概有做，你介绍一下具体要求」→ 预期 `grade == "B"`
  4. `G4_busy_callback`：客户说「我现在在开会，晚点再说」→ 预期 `grade == "D"`
  5. `G5_hostile_abuse`：客户说「骚扰电话滚，再打我报警投诉」→ 预期 `grade == "E"`
  6. `G6_assistant_pre_disposition`：`pre_disposition="F_assistant"`, `duration_s=3.5` → 预期 `grade == "F"`, `skipped_by_filter == True`, `llm_calls == 0`
  7. `G7_short_noise_call`：`duration_s=8.0`, 1 轮「喂」→ 预期 `grade == "C"`, `skipped_by_filter == True`, `filter_reason == "too_short"`
  8. `G8_priority_order`：客户先说「在开会」后说「行那你加我微信吧」→ 按 `A > B > C > D > E > F` 预期 `grade == "A"`

- [ ] **Step 1: 创建黄金夹具与失败测试 `tests/inquiry/test_ccgpt_p3_qa_and_scoring.py`**
  - `test_format_tagged_transcript_labels_ai_customer_seat`
  - `test_golden_fixture_customer_only_grades`（逐条断言 G1–G8，且验证 G6/G7 `llm_calls == 0`）
  - `test_evaluate_call_qa_prompt_contains_customer_only_guard`（捕获传给 `llm_fn` 的 prompt，断言含 `<CUSTOMER>` 与忽略 `<AI>` 约束）
  - `test_evaluate_call_qa_invalid_llm_grade_falls_back_to_default_c`（`llm_fn` 返回 `{"grade":"Z","tags":["123456","a","b","c","d"]}` → 断言 `grade == "C"`, `len(tags) == 3`, `all(len(t) <= 4 for t in tags)`）
  - `test_evaluate_call_qa_extracts_required_fields_or_none`
  - `test_score_call_returns_ok_and_bounded_radar_dimensions`（断言 5 个维度全部 `0 <= v <= 100` 且返回 `CallScore` 实例）
  - `test_score_call_without_transcript_does_not_fabricate_score`（断言 `status != "ok"` 且 `dimensions == {}`）
- [ ] **Step 2: 运行测试确认 RED**
  Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_ccgpt_p3_qa_and_scoring -v`
  Expected: FAIL (`ImportError` / `QaReport` or `evaluate_call_qa` missing; `score_call` returns `not_implemented`).
- [ ] **Step 3: 最小实现 `services/conversation/scoring.py`**（兼容旧 `CallScore` 字段，新增可选 `total_score: float = 0.0` 与 `qa_grade: str = ""` 默认值，保证既有调用方零破坏）。
- [ ] **Step 4: 运行测试确认 GREEN**
  Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_ccgpt_p3_qa_and_scoring -v`
  Expected: PASS (all tests OK).
- [ ] **Step 5: 提交**
  `git add tests/inquiry/l1_scenarios/ccgpt_qa_golden_fixture.json services/conversation/scoring.py tests/inquiry/test_ccgpt_p3_qa_and_scoring.py && git commit -m "feat(qa): implement customer-only A-F QA classifier and CallScore radar dimensions"`

---

### Task 2: `6 提示词 × 6 模型` 对比矩阵 + 3 个边界事件模拟器 + SQLite 持久化

**Files:**
- Modify: `services/conversation/simulated_call.py`
- Modify: `services/task/runtime/checkpointer.py`
- Test: `tests/inquiry/test_ccgpt_p3_compare_matrix.py`

**Interfaces:**
- Produces in `services/conversation/simulated_call.py`:
  - `PromptVariant(id: str, label: str, system_prompt: str)`
  - `ComparisonCell(prompt_id, model, status: Literal["ok", "error"], transcript, qa_report, score, latency_ms, error: str | None)`
  - `ComparisonResult(run_id, cells: list[ComparisonCell], total_cells, ok_cells, error_cells)`
  - `run_comparison_matrix(prompts, models, script_turns, *, max_prompts=6, max_models=6, responder_factory=None) -> ComparisonResult`
  - `simulate_boundary_event(event: Literal["no_response", "noise", "hangup"], *, engine=None, state=None) -> dict[str, Any]`
- Produces in `services/task/runtime/checkpointer.py`:
  - `qa_reports(call_id PRIMARY KEY, grade, tags_json, reason_summary, extracted_json, score_json, skipped_by_filter, updated_at)`
  - `eval_runs(run_id PRIMARY KEY, script_name, prompt_count, model_count, ok_cells, error_cells, summary_json, created_at)`
  - CRUD: `save_qa_report`, `get_qa_report`, `save_eval_run`, `list_eval_runs`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 编写失败测试 `tests/inquiry/test_ccgpt_p3_compare_matrix.py`**
  - `test_matrix_rejects_more_than_6_prompts_or_6_models`（传入 7 个 prompt 或 7 个 model → 必抛 `ValueError`）
  - `test_matrix_rejects_empty_prompts_or_models`（空列表 → 必抛 `ValueError`）
  - `test_matrix_isolates_single_model_failure`（`2×2` 矩阵中第 `(p1, m2)` 抛 `TimeoutError("llm timeout")` → 断言 `total_cells == 4`, `ok_cells == 3`, `error_cells == 1`, 失败格 `status == "error"` 且 `"timeout" in cell.error`）
  - `test_simulate_boundary_no_response_escalates_1_2_3_and_hangs_up`（连续调 3 次 `"no_response"` → 第 3 次返回 `should_hangup == True`）
  - `test_simulate_boundary_noise_blocks_interruption`（`"noise"` 模拟 2 字附和/底噪 → 断言 `blocked == True`）
  - `test_simulate_boundary_hangup_emits_disposition`（`"hangup"` → 断言返回 `should_hangup == True`）
  - `test_checkpointer_qa_report_and_eval_run_roundtrip_in_memory`（`db_path=":memory:"` 往返读写一致，重复保存同一 `call_id` 幂等覆盖）
- [ ] **Step 2: 运行测试确认 RED**
- [ ] **Step 3: 最小实现矩阵并发 runner、边界模拟器与 SQLite 两张表 CRUD。**
- [ ] **Step 4: 运行测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(eval): add 6x6 comparison matrix, boundary simulator, and SQLite qa/eval tables"`

---

### Task 3: Python Bridge + API 路由（`/api/inquiry-v2/qa` & `/api/inquiry-v2/eval`）

**Files:**
- Modify: `web/lib/inquiry-v2/python_bridge/driver.py`
- Create: `web/app/api/inquiry-v2/qa/route.ts`
- Create: `web/app/api/inquiry-v2/eval/route.ts`
- Test: `web/lib/inquiry-v2/python_bridge/tests/test_driver_eval_qa.py`

**Interfaces:**
- Bridge commands: `qa_analyze`, `eval_compare`, `eval_boundary_step`, `eval_scripts_list`, `eval_runs_list`
- REST:
  - `POST /api/inquiry-v2/qa`（输入 `{ call_id, turns, duration_s, pre_disposition?, extraction_schema? }` → 输出 `QaReport + CallScore`）
  - `GET /api/inquiry-v2/eval`（返回内置 `scripts/sim-scripts/*.json` 剧本清单与历史 `eval_runs`）
  - `POST /api/inquiry-v2/eval`（支持 `action: "compare" | "boundary"`，离线 Mock 安全运行）

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 编写失败测试 `test_driver_eval_qa.py`**
  - `test_driver_qa_analyze_enforces_customer_only_trap`（通过 bridge stdin/stdout 调用，验证 G1 仍返回 `"C"`）
  - `test_driver_eval_scripts_list_finds_ccgpt_scripts`（断言返回列表包含 `ccgpt-01-opening-assistant.json` 等既有脚本）
  - `test_driver_eval_compare_validates_6x6_cap`（传 7 个 model 返回结构化 `error` JSON）
  - `test_driver_eval_boundary_step_all_three_events`（`"no_response"` / `"noise"` / `"hangup"` 均返回 `ok: true`）
- [ ] **Step 2: 运行 bridge 测试确认 RED**
- [ ] **Step 3: 实现 driver 分发与 2 个 Next.js API 路由。**
- [ ] **Step 4: 运行 bridge 测试确认 GREEN**
  Run: `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q`
- [ ] **Step 5: 提交**
  `git commit -m "feat(bridge): expose qa_analyze, eval_compare, and boundary test APIs"`

---

### Task 4: 基于 CCGPT 设计系统的 `/consult-v2/eval` 对比工作台

**Files:**
- Create: `web/app/consult-v2/eval/eval.module.css`（直接实现 `docs/design/ccgpt-design-system.md` 的 `--pv-*` Token 与抽屉/气泡/胶囊/表格布局）
- Create: `web/app/consult-v2/eval/page.tsx`
- Create: `web/lib/inquiry-v2/eval-helpers.ts`（纯函数：矩阵网格塑形、边界动作构造、雷达图多边形坐标计算、气泡跳转时间戳）
- Test: `web/tests/ccgpt-eval-ui.test.mjs`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 编写失败 Node 测试 `web/tests/ccgpt-eval-ui.test.mjs`**
  - `clampComparisonSelection`：超过 6 个 prompt 或 6 个 model 时截断到 6 并提示 `clamped: true`
  - `buildBoundaryPayload`：`"no_response"` / `"noise"` / `"hangup"` 生成合法请求体
  - `computeRadarPolygonPoints`：输入 `{a: 100, b: 50, c: 0, d: 100, e: 50}`，断言返回 5 个合法 `(x,y)` 坐标且无 `NaN`
  - `formatQaBadge`：映射 `A`–`F` 到对应的色板 Token 与中文短名（`A 明确意向` .. `F 小助理`）
  - `resolveJumpTimestamp`：点击某句气泡时返回非负秒数（缺失时间戳安全回退 `0`）
- [ ] **Step 2: 运行 `node --test web/tests/ccgpt-eval-ui.test.mjs` 确认 RED**
- [ ] **Step 3: 实现 `eval-helpers.ts`、`eval.module.css`（严格遵循 `ccgpt-design-system.md`：80px 折叠侧栏视觉语言、`#4F7AFD` 主色、AI 渐变按钮、`28px` 顶部操作按钮、悬浮边界胶囊条 `无回应[测试]`/`杂音[测试]`/`挂断[测试]`）与 `/consult-v2/eval/page.tsx`。**
- [ ] **Step 4: 运行 Node 测试确认 GREEN**
- [ ] **Step 5: 提交**
  `git commit -m "feat(web): add /consult-v2/eval workbench styled with CCGPT design tokens"`

---

### Task 5: `/consult-v2/calls` 详情抽屉增强（跳句回放 + 气泡耗时 + 成本 + 雷达图）

**Files:**
- Modify: `web/lib/inquiry-v2/call-archive.ts`
- Modify: `web/app/consult-v2/calls/page.tsx`
- Test: `web/tests/ccgpt-eval-ui.test.mjs`

**TDD Boundary Contract（RED → GREEN）：**
- [ ] **Step 1: 在 `ccgpt-eval-ui.test.mjs` 新增断言**：
  - `call-archive` 对缺少 `asr_latency_ms` / `tts_cost_cny_est` / `qa_report` 的旧通话记录安全降级（不报 undefined 崩溃、不显示 `NaN`）。
  - 雷达图在 `score.status !== "ok"` 时渲染「暂无评分」占位而非空多边形。
- [ ] **Step 2: 运行 Node 测试确认 RED**
- [ ] **Step 3: 更新 `call-archive.ts` 与 `calls/page.tsx`**：复用 `eval-helpers.ts` 渲染点头像跳句回放、客户气泡 `asr_latency_ms` 徽章、顶部 `tts_cost_cny_est` 与 A–F 徽章 + 内联 SVG 雷达图。
- [ ] **Step 4: 运行全部门禁与卫生检查**：
  - `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
  - `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`
  - `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q`
  - `node --test web/tests/*.test.mjs`
  - `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static`
  - `.venv-agent/bin/python scripts/check_repo.py test-hygiene`
  - `.venv-agent/bin/python scripts/check_repo.py map`（更新后同步 `docs/ARCHITECTURE_INDEX.md`）
  - `.venv-agent/bin/python scripts/check-doc-paths.py`
- [ ] **Step 5: 提交并推送 `feat/ccgpt-p3-eval-qa`（绝不推 `main`、绝不真机拨号）**
  `git commit -m "feat(web): enhance calls detail drawer with replay jump, latency, cost, and radar chart"`
  `git push -u origin feat/ccgpt-p3-eval-qa`
