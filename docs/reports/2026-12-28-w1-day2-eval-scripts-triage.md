# W1 Day 2 验收报告：坏案例台词本双模式存储 + 方案 B AI 四桶分诊闭环

> 分支 `feat/w1-day2-eval-scripts-triage`（base `2a9c0a7` = 本地 main），worktree `../persona-voice-w1-day2` 隔离开发。
> 执行蓝图：`docs/superpowers/plans/2026-12-28-w1-day2-eval-scripts-and-triage.md`；总目标：`docs/intent/core-4loop-closure/intent.md`（四步闭环第 2 步 · 模块 2A）。

## 1. 交付概览（4 个实现任务，7 个分支提交 + 报告）

| 提交 | 内容 |
|---|---|
| `8bfa79f` | Task 1：checkpointer 增量新增 `eval_scripts` + `agent_versions` 两表（零新库文件）；`EvalScriptStore`（CRUD / `extract_from_call` 只取客户轮 / `export_sim_call_json` 与 `scripts/sim_call.py --script-file` 100% 兼容——测试用真 `load_script_config` 往返钉死 / `evaluate_script_expectations` 判分器：提前挂断、评级不符、漏采字段各出一条 diff） |
| `82141d0` | Task 2：方案 B 四桶分诊 `diagnose_bad_case`（离线确定性规则 + 可注入 LLM）/ `apply_triage_suggestion`（桶 A 参数钳制+未知键拒绝、桶 B `_VERBATIM_LINE_RE` 禁死台词 + 渲染头 ≤1,200 硬拒、桶 C/D `ValueError("bucket_not_auto_applicable")` 在任何 I/O 之前硬拒）/ 版本快照 + `rollback_agent_version` 精确还原整档 |
| `21e387c` | Task 2 修复轮：桶 B 采纳后 `system_prompt` 同步新渲染头；regression 加 `ran` 标志与 `error` 捕获契约 |
| `2d11ce2` | Task 3：桥命令 `eval-scripts-{list,save,export,run,diagnose,apply,rollback}`（全量 `db_path` 透传）+ `driver-client.ts` `badcaseScripts*` 封装族 + `/api/inquiry-v2/eval-scripts` 路由（GET 列表/单条/JSON 下载、POST 六 action、桶 C/D apply→400 带 bucket） |
| `491b557` | Task 3 修复轮：`regressed_script_ids` 升级为真 PASS→FAIL 翻转（桥层先采基线）；`hung_up_at_turn` 仅台词未念完才计（裁定 B）；`expected_grade` 词表锁定 PASS/FAIL（裁定 C）；apply 异常分级 ValueError→400/其它→502、run 缺参→400、404 精确匹配；REPO_MAP 重生成（提交后 `map --check`=[OK] 为准） |
| `e432583` | Task 4：编辑器文本测试抽屉接入坏案例链路——已存台词本选择器、「一键复跑」走**未保存**草稿配置（Review Focus #5：`buildBadCaseRunPayload` 结构上只读内存草稿 + `save:false` 硬编码）→ `assembleRunResultFromCell` 组装 → 判分 PASS/FAIL 徽标 + diff 列表、「下载 JSON」、「AI 诊断」→ 四桶分诊卡（桶 A/B「一键采纳并重跑回归」+ 翻转红警 + 「一键回滚」；桶 C/D 只读「复制缺陷诊断单」，采纳按钮在渲染层结构上不可达） |
| `3ba71c5` | Task 4 地图/索引同步 |
| `aebf8ab`+`eed16fe` | 终审修复波：回归失败诚实展示（新纯函数 `describeRegressionOutcome` 4 态测试钉死）；惰性基线（被拒采纳零模拟，不再白烧 token）；采纳期间 epoch 守卫 + 选择器/复跑/诊断禁用；降级桶标题动态化；桶 C+can_auto_apply=true 子测试 |
| `fef53e2`+`c98445c` | 快照修正：基线必须评**改前**配置——采纳前零成本 `get_agent` 留 pre 快照，`agent_store` 拆出记录级 `compile_agent_record_to_call_spec`（原函数变纯委托，行为逐字不变），executor/枚举器加 `agent_snapshot` 参数；配置依赖测试（快照携带 pre 值 max_pause_ms=900）钉死翻转语义 |

## 2. 全量门禁（最后一次改动后新跑，全部绿灯）

| 命令 | 结果 |
|---|---|
| `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q` | **Ran 988 tests / OK (skipped=12)**（Stage 1 前基线 951，+37 全为本阶段新测试） |
| `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q` | **Ran 81 tests / OK**（基线 61→81） |
| `node --test web/tests/*.test.mjs` | **# tests 117 / # pass 117 / # fail 0** |
| `cd web && npm run lint` | **0 errors**（3 条 warning 为既有基线，均不在本轮改动文件） |
| `npm run build && cp -r .next/static .next/standalone/.next/static` | 构建成功 + standalone 静态已同步 |
| `scripts/check_repo.py map --check` | `[OK] docs/current/REPO_MAP.md 是最新的` |
| `scripts/check_repo.py test-hygiene` | `[OK] 测试里没有读源码做断言的写法（豁免 0 个旧文件）` |
| `scripts/check-doc-paths.py` | `[OK] all documented paths exist` |
| `git status` | 干净 @ `c98445c` |

## 3. 真模型冒烟实测（Stage 1 额外必跑项）

**3 组基准台词本复跑**（`scripts/sim_call.py --script-file`，真主脑/记账/评审 API）：

| 台词本 | 结果 | 轮数 |
|---|---|---|
| ccgpt-01-opening-assistant（小助理拦截） | `total=1 ok=1 failed=0 hard_check_fail=0` | 0（0ms 静音挂断，设计内） |
| ccgpt-02-backchannel-and-partial-reject（语气词+部分拒绝） | `total=1 ok=1 failed=0 hard_check_fail=0` | 3（真实多轮对话：4090/2300 报价往返） |
| ccgpt-03-hostile-hangup（强暴躁） | `total=1 ok=1 failed=0 hard_check_fail=0` | 1 |

产物在 `data/sim-calls/w1d2-smoke-*/`（calls.json + 逐字稿 + trace）。

**方案 B 实测 11/11**（真实桥 CLI 子进程 + 临时库，脚本在 `/tmp/stage1-smoke/`，不入仓库）：
agents_clone_template → eval-scripts-save → **export `lines[:3]` 与 sim_call 兼容** → 离线 diagnose 出桶 B → **桶 A 采纳生效**（max_pause_ms 900→700，版本留痕）→ **桶 B 采纳 + system_prompt 同步**（1152 字 ≤1,200）→ **回滚精确还原**（advanced_voice 与 system_prompt 逐字节复原）→ **桶 C/D 硬拒绝**（`bucket_not_auto_applicable`，agent 逐字节未动）。

## 4. 审查与质量过程（SDD 全流程）

- 每任务独立实现子代理 + 独立审查子代理（spec + quality 双裁定）：Task 1 Approved（6 Minor）；Task 2 首轮 Needs fixes（1 Important：采纳后 system_prompt 未同步）→ 修复轮 re-review 全过；Task 3 首轮 Needs fixes（1 Critical：REPO_MAP 陈旧且验证声明不实 + 2 Important：翻转语义、挂断口径）→ 修复轮 re-review 全过；Task 4 Approved（5 Minor）。
- 全分支终审（最强模型，对照计划 5 项 Review Focus 逐条核验，全部 SATISFIED）：**With fixes**（3 Important：回归失败误标「无历史脚本」、被拒采纳先烧全套真模拟、长耗时采纳旧结果复活）→ 单修复者修复波 + 控制器核实的快照修正（惰性基线漏评改前配置）→ scoped re-review：**全 ADDRESSED，无新 Critical/Important**。

## 5. 裁定清单（Rulings，合并后仍有效的契约）

1. `run_result` 契约钉死：`{hung_up_at_turn: int|None, qa_grade: str|None, extracted_fields: dict}`；Task 1 判分器与 Task 3 execute 路径共用。
2. `tts_preview` 空变量兜底契约由 Day 1 交付锁定，Task 3 不重复实现。
3. `regressed_script_ids` = 真 PASS→FAIL 翻转（pre 基线评**改前配置**快照，post 评 store 新配置）；`run_regression=false` 诚实零值 + `ran:false`；基线失败 → `regression.error` 不拦采纳。
4. `hung_up_at_turn` 仅客户台词未念完即结束才计；台词耗尽/自然道别 = None（消除阈值=len+1 假阳性）。
5. `expected_grade` 词表 = PASS/FAIL（评审 ≥7 分 PASS）；intent §2 示例 `"A"` 登记为规格-现实偏差，留 follow-up 收敛。
6. `eval-scripts-run` 双模：`run_result` 注入纯判分（离线确定）；`execute=true` 经 `_execute_script_simulation` 可替换钩子（单元测试零触网）。
7. REPO_MAP 以「提交后 `map --check`=[OK]」为准（map 只数已跟踪文件：先 add → 重生成 → 提交 → 复核）。
8. 终审 Deferred-Minor 三角分类：3 条 Important 合并前必修（已修）；其余全部 OK-TO-DEFER。

## 6. 遗留（OK-TO-DEFER，均已在分支 ledger 登记，不阻塞合并）

产品侧 follow-up 建议：`_render_static_head` 与 `_render_system_prompt_from_spec` 收敛或 parity pin；HTTP 面 `db_path` 透传 env-gate（当前仅本机内部工具）；checkpointer "6 tables" 陈旧头注释；坏案例选择器预加载失败重试入口；回归崩溃分支补版本号与回滚入口；`expected_grade` A–F 收敛决策。

## 7. 红线自查

- [x] 全程零真机拨号（冒烟仅走文字模拟 `sim_call.py`，未触碰任何电话线路）
- [x] 未 push 任何远端（停在本地 main）
- [x] 零新存储位置（`eval_scripts`/`agent_versions` 均在既有 checkpointer SQLite schema 内）
- [x] system_prompt ≤1,200 字守卫在桶 B 采纳路径硬拒；`_VERBATIM_LINE_RE` 禁死台词前置；`len(RULES)` 未动（零新硬规则）；未开启 BackgroundAudioPlayer
- [x] 测试全部接口级验证，`test-hygiene` [OK]；唯一被改的既有断言均有裁定与提交说明（表清单注册测试扩展、`"ran": True` 契约扩展、翻转语义规格修正）
- [x] `docs/ARCHITECTURE_INDEX.md` 与 `docs/current/REPO_MAP.md` 已同步
