# CCGPT P3：对比测试台 + 防自嗨 A–F 质检与雷达图交付报告

> **日期**：2026-12-24  
> **交付分支**：`feat/ccgpt-p3-eval-qa`（独立 worktree `/Users/Apple/Documents/Project/persona-voice-p3-eval-qa`，主目录 `/Users/Apple/Documents/Project/persona-voice` 零改动，未合并/推送 `main`，未发起任何真机拨号）  
> **依据计划**：`docs/superpowers/plans/2026-12-24-ccgpt-p3-eval-workbench-and-qa.md`  
> **设计规范**：`docs/design/ccgpt-design-system.md`

---

## 一、核心交付清单（Task 1–5）

1. **Task 1 — `services/conversation/scoring.py` 防自嗨 A–F 质检 + `score_call` 雷达图打分**
   - 向后兼容保留 `STATUS_NOT_IMPLEMENTED`、`CallScore` 原有字段及 `score_call(call_id, *, transcript=None, result=None)` 签名，无平行打分模块；无/空逐字稿返回 `status="missing_transcript"` 与 `dimensions={}`（绝不伪造分数）。
   - 新增 `IntentGrade`、`QaReport`、`format_tagged_transcript`、`sanitize_tags`（硬截断 `<=3` 标签、每条 `<=4` 字）、`evaluate_call_qa`（严格仅看 `<CUSTOMER>` 防自嗨、按 `A > B > C > D > E > F` 优先级判级、`pre_disposition` / `duration_s <= 15` / `effective_turns <= 2` 前置 0-LLM 过滤、非法等级回落 `"C"`、缺失抽取字段补 `None`）。
   - `score_call` 填满 5 维 `0~100` 雷达图分数（`opening` / `goal_coverage` / `spoken_conciseness` / `interruption_control` / `hallucination_safety`）。
   - 建立前后端共用黄金夹具 `tests/inquiry/l1_scenarios/ccgpt_qa_golden_fixture.json`（G1–G8 8 条样本）与 9 条单测 `tests/inquiry/test_ccgpt_p3_qa_and_scoring.py`。
2. **Task 2 — `6 提示词 × 6 模型` 对比矩阵 + 3 个边界事件模拟器 + SQLite 持久化**
   - 在 `services/conversation/simulated_call.py` 新增 `PromptVariant`、`ComparisonCell`、`ComparisonResult`、`run_comparison_matrix`（严格 `<=6×6` 校验、并发执行、单格异常隔离不拖垮整批、零公网 Mock 默认执行、自动回填 `qa_report` 与 `score`）及 `simulate_boundary_event`（复用 `SkillEngine` 实现 `no_response` 1→2→3 升级挂断、`noise` 防误打断拦截、`hangup` 挂断处置）。
   - 复用现有 SQLite `services/task/runtime/checkpointer.py` 新增 `qa_reports` 与 `eval_runs` 表及幂等 CRUD（`save_qa_report` / `get_qa_report` / `save_eval_run` / `list_eval_runs`），未新建第三套数据库。
   - 新增 11 条离线单测 `tests/inquiry/test_ccgpt_p3_compare_matrix.py`。
3. **Task 3 — Python Bridge + Next.js REST API**
   - 在 `web/lib/inquiry-v2/python_bridge/driver.py` 注册 5 条命令（`qa_analyze`、`eval_compare`、`eval_boundary_step`、`eval_scripts_list`、`eval_runs_list`），含 `script_name` 路径穿越防线与 JSON 安全边界状态。
   - 在 `web/lib/inquiry-v2/driver-client.ts` 新增 5 个类型化封装，新增 `web/app/api/inquiry-v2/qa/route.ts`（`POST`）与 `web/app/api/inquiry-v2/eval/route.ts`（`GET` / `POST`）。
   - 新增 6 条黑盒桥接单测 `web/lib/inquiry-v2/python_bridge/tests/test_driver_eval_qa.py`。
4. **Task 4 — `/consult-v2/eval` 对比与质检工作台**
   - 严格按 `docs/design/ccgpt-design-system.md` 在 `web/app/consult-v2/eval/eval.module.css` 局部作用域声明全套 `--pv-*` Token（未改 `globals.css`，零第三方品牌/资产）。
   - 抽出纯 TypeScript 辅助函数 `web/lib/inquiry-v2/eval-helpers.ts`（`clampComparisonSelection`、`buildBoundaryPayload`、`buildComparePayload`、`computeRadarPolygonPoints`、`formatQaBadge`、`resolveJumpTimestamp`、`shouldRenderRadarChart`、`formatTtsCostCny`），实现 `/consult-v2/eval/page.tsx`（6×6 矩阵、单格错态隔离、悬浮边界测试胶囊条、反向客户剧本、A–F 质检与内联 SVG 五维雷达图）。
5. **Task 5 — `/consult-v2/calls` 详情抽屉增强与仓库地图同步**
   - 增强 `web/lib/inquiry-v2/call-archive.ts`：解析逐条气泡 `asr_latency_ms`、单通 `tts_cost_cny_est`、`qa_report` 与 `score`，对缺少新字段的历史通话记录安全降级（`null` / `—`，零 `NaN`）。
   - 增强 `web/app/consult-v2/calls/page.tsx`（及 `console.module.css` 局部 Token）：点头像跳句回放录音、客户气泡 `asr_latency_ms` 徽章、顶部 `tts_cost_cny_est` 与 A–F 徽章 + SVG 雷达图（无有效评分时显示「暂无评分」占位）+ 按需「实时质检」触发按钮 + `/consult-v2/eval` 入口。
   - 新增 12 条 Node 单测 `web/tests/ccgpt-eval-ui.test.mjs`，同步更新 `docs/ARCHITECTURE_INDEX.md` 并重生成 `docs/current/REPO_MAP.md`。

---

## 二、分步提交记录（含 RED / GREEN 证据）

| Commit | 摘要 |
|---|---|
| `e689c6b` | `feat(qa): implement customer-only A-F QA classifier and CallScore radar dimensions` |
| `43f419b` | `feat(eval): add 6x6 comparison matrix, boundary simulator, and SQLite qa/eval tables` |
| `a9b605f` | `feat(bridge): expose qa_analyze, eval_compare, and boundary test APIs` |
| `4c74501` | `feat(web): add /consult-v2/eval workbench styled with CCGPT design tokens` |
| `9913eff` | `fix(web): mutually exclusive compare script payload and one-time script init` |
| `5db5b6f` | `feat(web): enhance calls detail drawer with replay jump, latency, cost, and radar chart` |

> 说明：依 `AGENTS.md` §4.8，随 P3 计划实现 `scoring.py::score_call` 与 `checkpointer.py` 新表，同步更新了 `tests/inquiry/test_conversation_stubs.py::ScoreCallStubTests`（`SupplierMemoryStubTests` 未动）和 `tests/inquiry/test_checkpointer.py` 的 5 表 schema 断言，并在对应提交说明中明示依据。

---

## 三、全量门禁验收结果

| 门禁项 | 命令 | 结果 |
|---|---|---|
| Python 日常回归 | `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q` | `Ran 784 tests` — **OK (skipped=5)** |
| Python 全量回归 | `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q` | `Ran 859 tests` — **OK (skipped=12)** |
| Python 桥测试 | `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q` | `Ran 43 tests` — **OK** |
| 网页单测 | `node --test web/tests/*.test.mjs` | `# tests 68 / # pass 68 / # fail 0` |
| Web Lint + Build + Standalone | `cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static` | **0 errors**，构建与静态同步成功 |
| 仓库卫生三项 | `scripts/check_repo.py test-hygiene` / `map --check` / `check-doc-paths.py` | 全部 **`[OK]`** |
