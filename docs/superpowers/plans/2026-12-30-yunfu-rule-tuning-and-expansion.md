# 云蝠基准规则调优、前后逐字稿对比与全量扩库 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 基于干净的 V1 基线（`data/yunfu-benchmark/runs/v1-clean-baseline`，总分 `6.913`，Track A `6.891` / Track B `6.948`，dev `6.949` / holdout `6.817`），先补齐「Leader 汇报级修改前后逐字稿对比（`diff_showcase.md`）+ 迭代台账（`yunfu-tuning-log.md`）」，再执行 2 轮数据驱动的通用对话规则调优（每轮保留修改前后规则原文、打分规则说明与逐字稿对比，严格防过拟合），最后增量扩库至全量去重云蝠录音做终验并生成可直接向 Leader 汇报的总结文档。

**Architecture:** 坚持「通用电话对话核心层（`SPOKEN_STYLE_CORE`、`GENERIC_ROBOTIC_RULES`、`TurnPolicyEngine(domain="generic")`）优先」原则——每次改动优先落在两轨共享的底层对话规则上，改完立即用 `scripts/yunfu_eval.py --compare <基线目录>` 同时验证 Track A（采购询价）、Track B（云蝠原场景）、`dev`（调优集）与 `holdout`（盲测集），自动生成保留前后完整逐字稿的 `diff_showcase.md` 并登记到 `docs/current/yunfu-tuning-log.md`。

**Tech Stack:** Python 3 (`.venv-agent/bin/python`), `unittest`, `scripts/yunfu_ingest.py`, `scripts/yunfu_eval.py`, `services/conversation/{prompt_builder,de_robotize,rules,simulated_call}.py`.

**Spec & Baseline:**
- 设计规格：[2026-12-30-yunfu-dialogue-benchmark-design.md](file:///Users/Apple/Documents/Project/persona-voice/docs/superpowers/specs/2026-12-30-yunfu-dialogue-benchmark-design.md)
- 干净 V1 基线目录：`data/yunfu-benchmark/runs/v1-clean-baseline`（总分 `6.913`；Track A `6.891`；Track B `6.948`；dev `6.949`；holdout `6.817`；单轮快照 `50/56 = 89.3%`；最低分现象：`ai_suspicion = 5.926`、`evasion_tangential = 6.810`、`interruption = 6.820`、`multi_question = 6.832`）

## Global Constraints

- **绝对防过拟合铁律**：调优阶段**只允许阅读 `split == "dev"` 的逐字稿与坏案例**，严禁打开或针对 `holdout` 逐字稿定向写规则；若某轮改动导致 `dev` 上涨而 `holdout` 下跌（触发 `疑似过拟合预警`），必须回滚或收窄为更泛化的通用表达规则。
- **保留前后逐字稿与规则改动记录（汇报硬要求）**：每一轮调优必须保留完整的 `results.json` / `summary.md` / `bad_cases.md` / `diff_showcase.md`，并在 `docs/current/yunfu-tuning-log.md` 中完整记录「改了哪条规则（改前原文 vs 改后原文）+ 为什么改 + 5 维打分规则与前后分数变化 + 精选前后逐字稿对照」。
- **遵守 AGENTS.md 红线**：
  - 新增/修改规则严格 RED → GREEN → REFACTOR；
  - 改动回合/提示词规则后，必跑 `tests/inquiry`、30 题难场景回归（`scripts/eval_hard_scenarios.py`）和全量门禁（`bash scripts/ci-inquiry-v2.sh`）；
  - `RULES` 清单保持 ≤ 10 条（若新增回合规则，必须合并或删除一条旧规则）；
  - 不新增切源码式单测（`scripts/check_repo.py test-hygiene` 必过）；
  - 增删文件或文档后运行 `scripts/check_repo.py map` 与 `scripts/check-doc-paths.py`。

## Review Focus

1. **`diff_showcase.md` 盲测泄漏风险**：自动挑选「进步最大 / 退步最大」案例做前后逐字稿对比时，若未过滤 `split == "dev"`，会把 `holdout` 逐字稿泄漏到汇报文档中。→ 由 Task 1 的 `test_diff_showcase_only_includes_dev_transcripts_and_scoring_rubric` 锁死。
2. **轨道 B 双方互相说「挂了 /（挂断）」后空转到 `max_turns`**：干净基线 `asset_a63a13d5aaf6-MTB2` 已实测出现双方连续 6 轮互道「通话已结束」。→ 由 Task 2 的 `test_generic_track_call_ends_cleanly_on_hangup_phrase` 锁死。
3. **`de_robotize` 清洗括号舞台说明误伤正常括号内容**：例如 `(4070)` 或 `（含税）` 不能被当成舞台说明删掉，只应清洗明确的动作/状态舞台标签（`（停顿）`/`（笑）`/`（思考）`/`（挂断）`/`（通话结束）`/`（沉默）`）。→ 由 Task 3 的 `test_de_robotize_strips_stage_directions_without_harming_factual_parens` 锁死。
4. **调优 `SPOKEN_STYLE_CORE` 破坏现有 30 题难场景或 `test_dialogue_profile.py` 契约**：修改 `SPOKEN_STYLE_CORE` 后必须确认全量 Python 回归 + 30 题回归不退步。→ 由 Task 3 & Task 4 的回归门禁步锁死。
5. **全量 `--all` 扩库破坏已有 V1 的 28 条 `dev/holdout` 切分或引入新角色反转**：扩库时旧 28 条的 split 必须 100% 保持原值，新增轨道 A 案例同样受 `_is_track_a_role_reversed` 拦截，跨集泄漏必须为 0。→ 由 Task 5 的扩库自检步锁死。

---

## File Structure

| 文件 | 动作 | 职责 |
|---|---|---|
| `scripts/yunfu_eval.py` | Modify | 扩展 `--compare`：自动生成 `diff_showcase.md`（内置 5 维打分规则说明 + 总分/分轨/分切分/分现象对比 + Top `dev` 典型案例修改前后完整逐字稿对照与评委理由） |
| `services/conversation/simulated_call.py` | Modify | 轨道 B `run_generic_track_call` 补齐对方/主脑明确挂断标记（`（挂断）`/`挂了`/`通话结束`）的提前结束判定 |
| `scripts/yunfu_ingest.py` | Modify | 轨道 B 抽取校验拦截 `opening_line == generic_role.opening_template` 撞车案例 |
| `services/conversation/de_robotize.py` | Modify | Wave 1 通用层清洗：剥离中文括号舞台说明（`（停顿）` 等）与多余换行符 |
| `services/conversation/prompt_builder.py` | Modify | Wave 1 & Wave 2 通用层 `SPOKEN_STYLE_CORE` 精调（破除连珠炮多问、轻确认不逐字复读、被质疑 AI 自然缓冲等） |
| `tests/inquiry/test_yunfu_eval_runtime.py` | Modify | 新增 `diff_showcase.md` 防泄漏/含打分规则单测、轨道 B 挂断收尾单测 |
| `tests/inquiry/test_generic_dialogue_layer.py` | Modify | 新增舞台说明清洗不误伤正常括号单测、Wave 1/2 通用规则行为单测 |
| `docs/current/yunfu-tuning-log.md` | Create | 标准化迭代台账：记录每轮「改了什么规则（改前/改后原文）+ 跑分对比 + 逐字稿对比路径」 |
| `docs/current/yunfu-tuning-summary.md` | Create | 终版 Leader 汇报总结：打分规则、全过程调优轨迹、防过拟合证据、精选修改前后逐字稿对比、全量扩库终验结论 |

---

### Task 1: 升级 `yunfu_eval.py --compare` 自动生成 Leader 汇报级 `diff_showcase.md`

**Files:**
- Modify: `scripts/yunfu_eval.py`
- Test: `tests/inquiry/test_yunfu_eval_runtime.py`

**Interfaces:**
- Consumes: `results.json`（当前 run 与 baseline run，含 `items[*]` 的 `case_id`, `track`, `split`, `phenomenon_tags`, `score`, `judge`, `hard_failures`, `transcript`）
- Produces:
  - `render_diff_showcase(results: dict[str, Any], baseline: dict[str, Any], *, max_cases: int = 8) -> str`
  - 当传入 `--compare <baseline_dir>` 时，`scripts/yunfu_eval.py` 自动在 `<out_dir>/diff_showcase.md` 落盘，包含：
    1. **打分规则与硬指标说明**（5 维流畅自然度定义 0–10 分、低分坏案例阈值 `< 5.0`、过拟合预警规则）；
    2. **前后整体分数对比表**（总分 / Track A / Track B / dev / holdout / 现象标签涨跌）；
    3. **精选 `dev` 案例修改前后完整逐字稿对比**（按分数提升幅度降序挑 Top `max_cases - 2` + 退步案例最多 2 例，仅从 `split == "dev"` 中选取；每例展示：修改前得分 & 评委理由 & 完整逐字稿 vs 修改后得分 & 评委理由 & 完整逐字稿）。

- [ ] **Step 1: Write the failing test in `tests/inquiry/test_yunfu_eval_runtime.py`**

新增 `test_diff_showcase_only_includes_dev_transcripts_and_scoring_rubric`：构造含 `dev`（进步例 + 退步例）与 `holdout`（大幅变化例）的 `baseline` 与 `current` 结果，断言 `render_diff_showcase(current, baseline)`：
- 包含 5 个维度名称（`like_human`、`natural_transition`、`not_formlike`、`recovery_under_friction`、`spoken_rhythm`）与评分口径说明；
- 包含 `dev` 案例修改前后的完整逐字稿与得分变化；
- 绝不包含 `holdout` 案例的任何逐字稿台词。

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_eval_runtime.py -k test_diff_showcase -v`
Expected: FAIL (`ImportError: cannot import name 'render_diff_showcase'`).

- [ ] **Step 3: Implement `render_diff_showcase` and wire it into `--compare` in `scripts/yunfu_eval.py`**

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_eval_runtime.py -v`
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add scripts/yunfu_eval.py tests/inquiry/test_yunfu_eval_runtime.py
git commit -m "feat(eval): generate Leader-ready diff_showcase.md with before/after dev transcripts"
```

---

### Task 2: 修复轨道 B 挂断空转与开场撞车两个小缺陷

**Files:**
- Modify: `services/conversation/simulated_call.py`
- Modify: `scripts/yunfu_ingest.py`
- Test: `tests/inquiry/test_yunfu_eval_runtime.py`

**Interfaces:**
- Consumes: `simulated_call.run_generic_track_call`、`yunfu_ingest._normalize_extraction`
- Produces:
  - `run_generic_track_call` 在对手或主脑说出明确挂断语句（如 `（挂断）`、`（电话已挂`、`先挂了`、`挂了挂了`、`通话结束`）时立即以 `END_SUPPLIER_HANGUP` / `END_AGENT_FAREWELL` 收尾，不再空转到 `max_turns`；
  - `yunfu_ingest._normalize_extraction` 过滤掉轨道 B 中 `opening_line == generic_role.opening_template` 的撞车案例。

- [ ] **Step 1: Write the failing test `test_generic_track_call_ends_cleanly_on_hangup_phrase` in `tests/inquiry/test_yunfu_eval_runtime.py`**

验证当对手回复「行了挂了挂了，微信聊」或「（电话已挂断）」时，`run_generic_track_call` 立即收尾，不再继续循环。

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_eval_runtime.py -k test_generic_track_call_ends_cleanly -v`
Expected: FAIL。

- [ ] **Step 3: Implement hangup termination in `run_generic_track_call` and Track B opening-collision filter in `yunfu_ingest.py`**

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_eval_runtime.py tests/inquiry/test_yunfu_ingest.py -q`
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add services/conversation/simulated_call.py scripts/yunfu_ingest.py tests/inquiry/test_yunfu_eval_runtime.py
git commit -m "fix(sim): end Track B cleanly on hangup phrases and block opening collision"
```

---

### Task 3: Wave 1 通用层规则调优（去舞台说明/换行 + 破除连珠炮多问 + 反逐字复读 + AI 质疑自然缓冲）

**目标坏案例（全部来自干净 V1 基线 `dev` 集）**：
1. `asset_05f38ce90541-MTA1`（5.4 分）：AI 回复出现 `（停顿）` 舞台说明 + 一句连抛 5 个问题（`直接报月租/半年租/年租价，有无现货、多久能送到深圳南山？`）；
2. `asset_161e94a45dc9-MTA3`（4.2 分）：AI 逐字复读对方报出的 6 个价格数字，被对方吐槽「一字不差，你复读得比我还准」；
3. `asset_f629db9f8c31-MTA1`（3.4 分）与 `ai_suspicion` 全集最低（5.926 分）：被质疑机器人时干巴巴背模板、没有口语缓冲；
4. Track B 多条回复含 `\n` 换行符和 `（电话挂断）` 等非口语文本。

**Files:**
- Modify: `services/conversation/de_robotize.py`
- Modify: `services/conversation/prompt_builder.py`
- Test: `tests/inquiry/test_generic_dialogue_layer.py`
- Create: `docs/current/yunfu-tuning-log.md`

- [ ] **Step 1: Write the failing tests in `tests/inquiry/test_generic_dialogue_layer.py`**

新增 `test_de_robotize_strips_stage_directions_without_harming_factual_parens`：
- 输入 `"嗯，已记下，稍后加您。（停顿）\n我们4070（含税）先看下。"` → 输出不含 `（停顿）`、不含 `\n`，但完整保留 `（含税）`；
- 输入 `"（电话挂断）"` / `"（笑）好嘞"` → 剥离舞台说明标签。

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_generic_dialogue_layer.py -v`
Expected: FAIL。

- [ ] **Step 3: Implement Wave 1 generic-layer rule improvements**

1. `services/conversation/de_robotize.py`（`GENERIC_ROBOTIC_RULES`）：
   - 剥离中文/英文括号舞台说明（`（停顿）`/`（笑）`/`（轻笑）`/`（思考）`/`（沉默）`/`（电话挂断）`/`（挂断）`/`（通话结束）`/`(pause)` 等），不误伤正常业务括号（如 `（含税）`/`（深圳）`）；
   - 将多行回复中的换行符 `\r?\n+` 规整为空格或自然逗号，避免 TTS 机械断句。
2. `services/conversation/prompt_builder.py`（`SPOKEN_STYLE_CORE`，严格保留现有短句与去书面腔约束，增补精炼条目且不写死任何测试台词）：
   - 明确禁止输出任何括号动作/舞台说明（如 `（停顿）`、`（笑）`、`（挂断）`）及斜杠枚举（如 `月租/半年租/年租`）；
   - 明确「一次只问 1~2 个核心点」，绝不一口气连抛 4~5 个问题或念整串硬件规格；
   - 明确「轻确认、绝不逐字复读」：对方报完一串数字或条件时，只一句口语接住（如「行，数我记下了」）或只确认 1 个关键点，绝不把对方原话一字不差背一遍；
   - 明确「被质疑是不是 AI / 机器人时」先自然带一句口语缓冲再坦诚说明来意，不背生硬公文模板。

- [ ] **Step 4: Run unit tests + 30-scenario regression + Wave 1 benchmark compare**

Run:
```bash
.venv-agent/bin/python -m unittest tests/inquiry/test_generic_dialogue_layer.py -v
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q
.venv-agent/bin/python scripts/eval_hard_scenarios.py
.venv-agent/bin/python scripts/yunfu_eval.py --mode all --split all --track all \
  --anchors scripts/yunfu-benchmark/judge_anchors.json \
  --compare data/yunfu-benchmark/runs/v1-clean-baseline \
  --out-dir data/yunfu-benchmark/runs/wave1-generic-fluency
```
Expected:
- 全部单测与 30 题回归通过；
- `data/yunfu-benchmark/runs/wave1-generic-fluency/` 产出 `summary.md`、`bad_cases.md`、`diff_showcase.md`；
- 校验无过拟合预警（`dev` 与 `holdout` 同向提升或 `holdout` 无明显回撤）；若触发过拟合预警则收敛规则重跑。

- [ ] **Step 5: Record Wave 1 in `docs/current/yunfu-tuning-log.md` and commit**

在 `docs/current/yunfu-tuning-log.md` 完整记录：
- 5 维打分规则与硬指标说明；
- Wave 1 改动清单（每条规则的**修改前原文 vs 修改后原文** + 改动原因）；
- V1 基线 vs Wave 1 分数对照表（总分 / Track A / Track B / dev / holdout / 现象标签热力表）；
- 精选前后逐字稿对比摘录与 `diff_showcase.md` 路径。

```bash
git add services/conversation/de_robotize.py services/conversation/prompt_builder.py tests/inquiry/test_generic_dialogue_layer.py docs/current/yunfu-tuning-log.md
git commit -m "feat(conversation): Wave 1 generic fluency tuning (stage tags, multi-ask, anti-parrot, AI-suspicion)"
```

---

### Task 4: Wave 2 数据驱动规则调优（基于 Wave 1 剩余 `dev` 坏案例精准收敛）

**Files:**
- Modify: 视 Wave 1 `bad_cases.md`（仅 `dev`！）暴露的真实瓶颈而定，限定在通用层或回合规则（`services/conversation/prompt_builder.py`、`services/conversation/de_robotize.py`、`services/conversation/rules.py`）
- Modify: 对应单测文件 + `docs/current/yunfu-tuning-log.md`

- [ ] **Step 1: 诊断 Wave 1 剩余 `dev` 坏案例（严禁查看 `holdout` 逐字稿）**

读取 `data/yunfu-benchmark/runs/wave1-generic-fluency/summary.md` 和 `bad_cases.md`，按最低分现象标签挑出最痛的 1~2 类通用对话问题（例如：对方敷衍扯远 `evasion_tangential` 时死缠烂打复读、被打断 `interruption` 后接话不够顺滑、或硬指标重复度/超长句超标）。

- [ ] **Step 2: RED → GREEN → REFACTOR 落地 Wave 2 规则调整**

先为这 1~2 类问题写失败单测（看红），再做最小、泛化的通用层规则调整（绝不写死任何测试集特定句子），跑绿单测与 30 题回归。

- [ ] **Step 3: 跑 Wave 2 评测并分别对比 Wave 1 与 V1 基线**

Run:
```bash
.venv-agent/bin/python scripts/yunfu_eval.py --mode all --split all --track all \
  --anchors scripts/yunfu-benchmark/judge_anchors.json \
  --compare data/yunfu-benchmark/runs/v1-clean-baseline \
  --out-dir data/yunfu-benchmark/runs/wave2-polish
```
Expected: `dev` 与 `holdout` 相比 V1 基线均正向提升，无过拟合预警，`diff_showcase.md` 完整保留 V1 → Wave 2 的典型 `dev` 前后逐字稿对比。

- [ ] **Step 4: 更新 `docs/current/yunfu-tuning-log.md` 并提交**

完整补齐 Wave 2 的「改了哪些规则（改前原文 vs 改后原文）+ 为什么改 + 分数曲线（V1 → Wave 1 → Wave 2）+ 精选前后逐字稿对照」。

```bash
git add services/conversation/ tests/inquiry/ docs/current/yunfu-tuning-log.md
git commit -m "feat(conversation): Wave 2 targeted fluency polish based on dev bad cases"
```

---

### Task 5: 全量云蝠录音增量扩库（`--all`）终验与 Leader 终版汇报总结

**Files:**
- Modify (generated): `scripts/yunfu-benchmark/manifest.json`, `cases_multiturn.json`, `cases_snapshots.json`, `judge_anchors_candidate.json`（保留冻结的 `judge_anchors.json` 不变）
- Create: `docs/current/yunfu-tuning-summary.md`（给 Leader 的终版汇报材料）

- [ ] **Step 1: 执行 `--all` 增量扩库（保护已有 28 条样本的 `dev/holdout` 切分不变）**

Run:
```bash
.venv-agent/bin/python scripts/yunfu_ingest.py \
  --source-dir "/Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/000-Assets/云蝠音频Demo" \
  --all \
  --out-dir scripts/yunfu-benchmark \
  --cache-dir data/yunfu-benchmark/transcripts
```
Expected:
- 全部去重有效录音（约 85~90 条）入库，6 大分组全覆盖；
- 校验已有 28 条的 `split` 100% 未变，新增录音按 `asset_id` 7:3 切分、跨集泄漏 = 0；
- 校验新增轨道 A 案例角色反转数 = 0。

- [ ] **Step 2: 跑全量扩库终验评测**

Run:
```bash
.venv-agent/bin/python scripts/yunfu_eval.py --mode all --split all --track all \
  --anchors scripts/yunfu-benchmark/judge_anchors.json \
  --out-dir data/yunfu-benchmark/runs/v2-full-expansion
```
Expected: 输出全量云蝠测试集的最终总分、Track A / Track B 均分、dev / holdout 均分（验证大样本泛化一致性）与分现象热力表。

- [ ] **Step 3: 撰写 Leader 汇报级终版总结 `docs/current/yunfu-tuning-summary.md`**

文档结构必须包含（方便直接发给 Leader）：
1. **一页核心结论**：背景目标、测试集规模（V1 28 条 → 全量 ~90 条去重录音）、调优前后核心指标提升（总分 / Track A / Track B / dev / holdout 双涨无过拟合）；
2. **打分规则与防过拟合设计**：5 维流畅度/自然度定义（0–10 分）+ 硬指标阈值 + 云蝠真实好/坏锚点校准机制 + 7:3 `dev/holdout` 隔离与过拟合预警规则；
3. **调优全过程（Wave 1 / Wave 2）**：每一轮「发现了什么坏案例 → 调了哪些规则（附修改前原文 vs 修改后原文）→ 跑分变化」；
4. **修改前后完整逐字稿对比精选（3~5 组典型 `dev` 案例）**：每组保留完整 Before vs After 对话、5 维逐项得分变化与评委点评，直观证明「流畅度与自然度提升」；
5. **全量扩库泛化终验与后续建议**。

- [ ] **Step 4: 更新仓库地图、路径检查与全量门禁，提交收尾**

Run:
```bash
.venv-agent/bin/python scripts/check_repo.py map
.venv-agent/bin/python scripts/check_repo.py test-hygiene
.venv-agent/bin/python scripts/check-doc-paths.py
bash scripts/ci-inquiry-v2.sh
```
Expected: 全部 `[OK]`，`[OK] All gates passed`。

```bash
git add scripts/yunfu-benchmark/ docs/current/yunfu-tuning-log.md docs/current/yunfu-tuning-summary.md docs/current/REPO_MAP.md
git commit -m "docs(eval): add Leader-ready Yunfu tuning summary and full-corpus expansion benchmark"
```
