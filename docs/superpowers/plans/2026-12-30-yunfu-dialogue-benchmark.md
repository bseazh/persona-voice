# 云蝠音频测试集与对话流畅度/自然度评测闭环 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将云蝠 100 条通话音频（V1 去重分层抽 25~30 条，支持一键扩全量）转化为「轨道 A（采购询价迁移）+ 轨道 B（云蝠原场景通用 Brain）」双轨纯文字多轮/单轮对话测试集，并跑通「动态现象对抗 → 校准 5 维打分 → 坏案例榜单 → 防过拟合 A/B 对比」闭环，最终产出 V1 基线报告。

**Architecture:** 先对 `prompt_builder.py` / `de_robotize.py` / `rules.py` 做严格行为等价的「通用电话对话核心层 + 采购业务叠加层」拆分，确保改一条通用规则两轨同步生效且不破坏线上采购行为；再构建素材入库脚本（去重抽样 → DashScope ASR 转写与说话人分离 → LLM 抽取对话现象标签、7:3 `dev/holdout` 防泄漏切分、双轨现象事件卡、单轮快照、评委校准锚点）；最后复用 `call_loop.py` / `simulated_call.py` 扩展合成打断、动态现象对手、轨道 B 轻量人设适配器、5 维校准评委与 A/B 过拟合预警报告。

**Tech Stack:** Python 3 (`.venv-agent/bin/python`), `unittest`, `dashscope` (Paraformer / SenseVoice ASR), `ffmpeg`, `OpenAICompatibleChatBrain` (`qwen-plus` / `deepseek-v4.1-flash-1017`), JSON/Markdown artifacts.

**Spec:** [2026-12-30-yunfu-dialogue-benchmark-design.md](file:///Users/Apple/Documents/Project/persona-voice/docs/superpowers/specs/2026-12-30-yunfu-dialogue-benchmark-design.md)

## Global Constraints

- **防膨胀铁律（AGENTS.md）**：优先扩展现有 `services/conversation/` 与 `scripts/` 模块，不另起平行评测框架；增删核心文件后必须运行 `.venv-agent/bin/python scripts/check_repo.py map` 更新 `docs/current/REPO_MAP.md`。
- **不新开存储表**：转写缓存、运行结果与报告全部落盘到 `data/yunfu-benchmark/`；轻量静态测试集定义（manifest、现象事件卡、单轮快照、评委校准锚点）存入 `scripts/yunfu-benchmark/`；不改 PostgreSQL / SQLite schema。
- **不改线上采购行为**：Task 1 的通用层/采购层拆分必须 100% 行为等价，验证须过 `bash scripts/ci-inquiry-v2.sh` 与 30 题回归。
- **纯离线文字仿真**：严禁导入 livekit 或拨号模块，严禁外呼陌生号码，绝不打印或落盘 `.env` 密钥。
- **TDD 与测试卫生**：所有新功能与拆分严格 RED → GREEN → REFACTOR；单测一律通过接口测行为，不写切源码式断言（`scripts/check_repo.py test-hygiene` 必须通过）。
- **防数据泄漏与防过拟合**：同一 `asset_id` 衍生的所有测试案例必须落在同一个 `split`（`dev` 或 `holdout`）；`bad_cases.md` 默认仅展开 `dev` 集逐字稿，`holdout` 集仅输出聚合分与现象维度涨跌。

## Review Focus

1. **同一源录音衍生多条案例时的切分泄漏**：若某条录音同时产出轨道 A、轨道 B 与单轮快照，错误按案例级随机切分会导致同一录音一边进 `dev`、一边进 `holdout`。→ 由 Task 2 的 `test_split_groups_by_asset_id_without_leakage` 锁死。
2. **DashScope ASR 返回空转写、单声道/无说话人标签或部分失败**：真实 25~30 条录音中可能存在静音/坏文件或单人独白，不能整批崩溃或污染缓存。→ 由 Task 3 的 `test_ingest_skips_corrupt_and_resumes_from_cache` 锁死。
3. **纯文字合成打断时上一轮回复极短（<4 字）或连续打断**：`call_loop` 截断极短回复不能产生空串或重复追加 `（被打断）`，且必须正确递增 `interruption_streak` 触发 `TurnPolicyEngine` 让话。→ 由 Task 4 的 `test_synthetic_interruption_truncates_safely_and_increments_streak` 锁死。
4. **轨道 B 通用对话穿帮采购词**：在轨道 B 运行时，`SPOKEN_STYLE`、`de_robotize_text(domain="generic")` 与 `TurnPolicyEngine(domain="generic")` 绝不能注入「4070 / 4090 / 采购小陈 / 深圳觅拓 / 让我同事用工作微信加您」。→ 由 Task 1 的 `test_generic_domain_contains_no_procurement_leakage` 锁死。
5. **A/B 对比报告的过拟合误报与边界**：当 `dev` 均值显著上涨（如 `>= +0.5`）而 `holdout` 均值下跌（`<= -0.3`）时必须触发过拟合预警；当基线或当前运行缺少某 `split` 或评委部分解析失败（`null`）时，报告生成不能除零崩溃。→ 由 Task 6 的 `test_compare_report_flags_overfitting_and_handles_missing_scores` 锁死。

---

## File Structure

| 文件 | 动作 | 职责 |
|---|---|---|
| `services/conversation/prompt_builder.py` | Modify | 将 `SPOKEN_STYLE` 拆为 `SPOKEN_STYLE_CORE` + `SPOKEN_STYLE_PROCUREMENT_EXAMPLES`（原 `SPOKEN_STYLE` 保持逐字等价） |
| `services/conversation/de_robotize.py` | Modify | 将 `ROBOTIC_RULES` 拆为 `GENERIC_ROBOTIC_RULES` + `PROCUREMENT_ROBOTIC_RULES`，`de_robotize_text` 新增可选 `domain: str = "procurement"` |
| `services/conversation/rules.py` | Modify | `TurnPolicyEngine` 新增可选 `domain: str = "procurement"`，`generic` 模式屏蔽租赁拒单词并改用通用第 3 次连喂挂断句 |
| `services/conversation/call_loop.py` | Modify | `run_text_call` 支持可选合成打断信号（`supplier_fn` 返回 `str` 或带 `interrupt_prev_turn` 的 dict/对象），截断上一轮并递增 `interruption_streak` |
| `services/conversation/simulated_call.py` | Modify | 扩展 `PhenomenonOpponent`（现象事件卡驱动动态对手）、`GenericBrainAdapter`（轨道 B 轻量人设 + 通用底层链）、`CalibratedFluencyJudge`（5 维流畅自然度 + 云蝠锚点校准） |
| `scripts/yunfu_ingest.py` | Create | 云蝠目录去重过滤、6 分组分层抽样（V1: 25~30 条，支持 `--all` 增量扩量）、`ffmpeg` 转码 + DashScope ASR 转写缓存、LLM 抽取现象/双轨案例/单轮快照/评委锚点候选与 7:3 按 `asset_id` 切分 |
| `scripts/yunfu_eval.py` | Create | 执行双轨多轮模拟通话 + 单轮快照快回归，产出 `summary.md`、`bad_cases.md`（仅展开 `dev`）与 `--compare` A/B 防过拟合对比报告 |
| `tests/inquiry/test_generic_dialogue_layer.py` | Create | Task 1 行为等价测试 + 通用层零采购词穿帮测试 |
| `tests/inquiry/test_yunfu_ingest.py` | Create | Task 2 & Task 3 去重、分层抽样、按 `asset_id` 防泄漏切分、断点缓存与异常音频容错单测 |
| `tests/inquiry/test_yunfu_eval_runtime.py` | Create | Task 4, 5, 6 合成打断、`PhenomenonOpponent`、轨道 B 适配器、5 维校准评委、单轮快照断言与 A/B 过拟合预警单测 |

---

### Task 1: 通用电话对话层与采购业务层的行为等价拆分

**Files:**
- Modify: `services/conversation/prompt_builder.py`
- Modify: `services/conversation/de_robotize.py`
- Modify: `services/conversation/rules.py`
- Test: `tests/inquiry/test_generic_dialogue_layer.py`

**Interfaces:**
- Consumes: 现有 `SPOKEN_STYLE`, `ROBOTIC_RULES`, `de_robotize_text`, `TurnPolicyEngine`
- Produces:
  - `prompt_builder.SPOKEN_STYLE_CORE: str`（不含 4070/4090/觅拓/工作站/配置单）
  - `prompt_builder.SPOKEN_STYLE: str`（与重构前逐字一致）
  - `de_robotize.GENERIC_ROBOTIC_RULES: tuple[...]`
  - `de_robotize.de_robotize_text(text: str, *, colleague_wechat_id: str | None = None, allowed_numbers: Sequence[str] | None = None, domain: str = "procurement") -> tuple[str, list[str]]`
  - `rules.TurnPolicyEngine(..., domain: str = "procurement")`

- [ ] **Step 1: Write the failing tests in `tests/inquiry/test_generic_dialogue_layer.py`**

```python
import unittest
from services.conversation import prompt_builder as pb
from services.conversation.de_robotize import de_robotize_text
from services.conversation.rules import TurnPolicyEngine


class TestGenericDialogueLayer(unittest.TestCase):
    def test_spoken_style_core_has_no_procurement_leakage_and_preserves_full(self):
        self.assertTrue(pb.SPOKEN_STYLE.startswith(pb.SPOKEN_STYLE_CORE))
        for banned in ("4070", "4090", "觅拓", "工作站", "配置单"):
            self.assertNotIn(banned, pb.SPOKEN_STYLE_CORE)

    def test_de_robotize_generic_vs_procurement_parity(self):
        raw = "请问贵司这边，智能询价助手稍后用这个号加您微信，针对对应款烦请告知。"
        proc_out, _ = de_robotize_text(raw)
        self.assertIn("采购小陈", proc_out)
        self.assertIn("替换型号", proc_out)

        gen_out, _ = de_robotize_text(raw, domain="generic")
        self.assertNotIn("采购小陈", gen_out)
        self.assertNotIn("工作微信", gen_out)
        self.assertNotIn("替换型号", gen_out)
        self.assertIn("你们", gen_out)
        self.assertIn("麻烦说下", gen_out)

    def test_turn_policy_generic_domain_contains_no_procurement_leakage(self):
        engine = TurnPolicyEngine(domain="generic")
        engine.note_opening_delivered()
        engine.evaluate_user_turn("喂")
        engine.evaluate_user_turn("喂喂")
        d3 = engine.evaluate_user_turn("喂？")
        self.assertTrue(d3.should_hangup)
        self.assertNotIn("同事", d3.canned_reply or "")
        self.assertNotIn("工作微信", d3.canned_reply or "")
        self.assertNotIn("采购", d3.canned_reply or "")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_generic_dialogue_layer.py -v`
Expected: FAIL (`AttributeError: module ... has no attribute 'SPOKEN_STYLE_CORE'` / `unexpected keyword argument 'domain'`).

- [ ] **Step 3: Implement the equivalent split in `prompt_builder.py`, `de_robotize.py`, and `rules.py`**

1. `prompt_builder.py`: 拆分 `SPOKEN_STYLE` 为 `SPOKEN_STYLE_CORE`（去掉 4 条采购示例与 `4070/4090` 型号示例行）+ `SPOKEN_STYLE_PROCUREMENT_EXAMPLES`，令 `SPOKEN_STYLE = SPOKEN_STYLE_CORE + SPOKEN_STYLE_PROCUREMENT_EXAMPLES`（保持拼接结果与原常量逐字一致）。
2. `de_robotize.py`: 将 `ROBOTIC_RULES` 分为 `GENERIC_ROBOTIC_RULES` 与 `PROCUREMENT_ROBOTIC_RULES`（`对应款`、`真人跟您沟通`、`用这个号加您`、`智能询价助手`），`ROBOTIC_RULES` 保持原顺序；`de_robotize_text` 增加 `domain: str = "procurement"`，当 `domain == "generic"` 时仅遍历 `GENERIC_ROBOTIC_RULES`。
3. `rules.py`: `TurnPolicyEngine.__init__` 增加 `domain: str = "procurement"`；`generic` 模式下第 3 次连喂回复改为通用礼貌收尾（如 `"哎您好，信号实在听不太清，我稍后再联系您，先挂了啊。"`），且跳过采购/租赁专属软拒绝词表。

- [ ] **Step 4: Run unit tests + full Python regression + 30-scenario check**

Run:
```bash
.venv-agent/bin/python -m unittest tests/inquiry/test_generic_dialogue_layer.py -v
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q
.venv-agent/bin/python scripts/check_repo.py test-hygiene
```
Expected: 全部 PASS，原 945+ 测试零回归。

- [ ] **Step 5: Commit**

```bash
git add services/conversation/prompt_builder.py services/conversation/de_robotize.py services/conversation/rules.py tests/inquiry/test_generic_dialogue_layer.py
git commit -m "refactor(conversation): split domain-neutral dialogue core from procurement overlay"
```

---

### Task 2: 云蝠素材去重、分层抽样与防泄漏 7:3 切分核心逻辑

**Files:**
- Create: `scripts/yunfu_ingest.py`（纯函数部分：manifest 加载、SHA-256 去重、极短音频过滤、6 分组分层抽样、按 `asset_id` 确定性 7:3 `dev/holdout` 切分、增量扩量保护已有划分）
- Test: `tests/inquiry/test_yunfu_ingest.py`

**Interfaces:**
- Produces:
  - `load_yunfu_catalog(source_dir: Path) -> list[dict[str, Any]]`
  - `dedup_and_filter_catalog(items: list[dict[str, Any]], *, min_bytes: int = 100_000) -> list[dict[str, Any]]`
  - `stratified_sample(items: list[dict[str, Any]], *, target_count: int = 28, seed: int = 42, existing_ids: set[str] | None = None) -> list[dict[str, Any]]`
  - `assign_splits_by_asset(cases: list[dict[str, Any]], *, dev_ratio: float = 0.7, seed: int = 42, existing_splits: dict[str, str] | None = None) -> list[dict[str, Any]]`

- [ ] **Step 1: Write the failing tests in `tests/inquiry/test_yunfu_ingest.py`**

覆盖：
1. 相同内容哈希或相同大小的重复音频只保留 1 条，`< min_bytes`（如 37KB 的 `001`）被过滤；
2. 6 个分组的分层抽样保证每个非空分组至少抽到样本，且总量等于 `min(target_count, len(items))`；
3. `test_split_groups_by_asset_id_without_leakage`：同一 `asset_id` 衍生出 Track A + Track B + Snapshot 3 条案例时，切分后 3 条必须全部同属 `dev` 或全部同属 `holdout`，且总 `dev` 占比落在 60%~80% 区间，传入 `existing_splits` 时增量新样本不改动旧样本的 split。

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_ingest.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'scripts.yunfu_ingest'`).

- [ ] **Step 3: Implement deterministic catalog, dedup, stratified sampling, and grouped split in `scripts/yunfu_ingest.py`**

按接口签名实现，确保所有逻辑为纯函数、无网络依赖、确定性可复现（固定 `seed`）。

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_ingest.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/yunfu_ingest.py tests/inquiry/test_yunfu_ingest.py
git commit -m "feat(eval): add Yunfu catalog dedup, stratified sampling, and leak-free split"
```

---

### Task 3: 云端 ASR 转写（DashScope + 缓存续跑）与 LLM 现象/双轨案例抽取器

**Files:**
- Modify: `scripts/yunfu_ingest.py`（新增 `transcribe_audio_cached`、`extract_phenomena_and_cases`、CLI 入口 `--source-dir` / `--count` / `--all` / `--out-dir` / `--cache-dir`）
- Test: `tests/inquiry/test_yunfu_ingest.py`（补充 mock ASR + mock LLM 抽取测试）

**Interfaces:**
- Consumes: Task 2 的 `load_yunfu_catalog` / `dedup_and_filter_catalog` / `stratified_sample` / `assign_splits_by_asset`；`services.conversation.brain.OpenAICompatibleChatBrain`
- Produces:
  - 统一现象标签常量 `PHENOMENON_TAGS: tuple[str, ...]`（`interruption`, `mishear_noise`, `ai_suspicion`, `multi_question`, `evasion_tangential`, `rushed_wechat`, `partial_reject`, `impatient_hangup`, `fact_challenge`）
  - 产出数据结构（落盘到 `scripts/yunfu-benchmark/`）：
    - `manifest.json`（抽样资产清单与 split 映射）
    - `cases_multiturn.json`（轨道 A 约 60% + 轨道 B 约 40%，每条含 `case_id`, `asset_id`, `track` (`"A"`/`"B"`), `split` (`"dev"`/`"holdout"`), `phenomenon_tags`, `opening_line`, `opponent_persona`, `events` (2~3 条 `{tag, trigger_hint, example_tone}`), 以及轨道 A 的 `profile_id` 或轨道 B 的 `generic_role` (`identity`, `objective`, `facts`, `boundaries`, `opening_template`)）
    - `cases_snapshots.json`（单轮瞬间快照，覆盖轨道 A & B，每条含 `snapshot_id`, `asset_id`, `track`, `split`, `phenomenon_tag`, `history`, `hello_streak`, `interruption_streak`, `user_input`, `assertions`: `{max_chars, forbidden_phrases, must_not_hangup, expected_action}`）
    - `judge_anchors_candidate.json`（从云蝠原转写中抽取的高自然度 vs 机器味 2~4 轮片段候选，待人工审阅后冻结为 `judge_anchors.json`）

- [ ] **Step 1: Write the failing tests in `tests/inquiry/test_yunfu_ingest.py`**

覆盖：
1. `test_ingest_skips_corrupt_and_resumes_from_cache`：已存在 `transcripts/<asset_id>.json` 时不重复调用 ASR；某个音频 ASR 返回空文本或抛异常时记录到 `failed_assets` 并继续处理其余样本；
2. `test_extractor_produces_valid_dual_track_and_snapshot_schemas`：用 mock LLM 返回结构化 JSON，校验产出的 `cases_multiturn.json`、`cases_snapshots.json`、`judge_anchors_candidate.json` 字段完整且 `phenomenon_tags` 全部在白名单内、同一 `asset_id` 的所有产物 `split` 一致。

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_ingest.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement DashScope ASR cached runner + LLM phenomenon extractor + CLI in `scripts/yunfu_ingest.py`**

- 转码用 `ffmpeg -y -i <in> -ar 16000 -ac 1 <tmp_wav>`；
- ASR 使用 `dashscope` 音频识别接口（带说话人分离，将转写结果规范化为 `[{"speaker": "S1"/"S2", "text": "..."}]` 并缓存到 `data/yunfu-benchmark/transcripts/<asset_id>.json`）；
- LLM 抽取使用 `OpenAICompatibleChatBrain`（读取 `.env` 中的 Key，绝不打印），严格解析 JSON（失败重试 1 次，仍失败记入日志跳过不崩溃）。

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_ingest.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/yunfu_ingest.py tests/inquiry/test_yunfu_ingest.py
git commit -m "feat(eval): add DashScope ASR cache and dual-track phenomenon extractor"
```

---

### Task 4: 纯文字合成打断与动态现象对手（`PhenomenonOpponent`）

**Files:**
- Modify: `services/conversation/call_loop.py`
- Modify: `services/conversation/simulated_call.py`
- Test: `tests/inquiry/test_yunfu_eval_runtime.py`

**Interfaces:**
- Consumes: Task 1 的 `TurnPolicyEngine`；Task 3 的 `events` 契约
- Produces:
  - `call_loop.run_text_call(...)`：兼容 `supplier_fn` 返回 `str | None | dict`（当返回 `{"text": "...", "interrupt_prev_turn": True}` 时，截断上一轮 agent 回复并加 `（被打断）` 标记、递增 `interruption_streak`；返回纯 `str` 时行为与现网完全不变）
  - `simulated_call.PhenomenonOpponent`：接收 `opening_line`, `persona`, `events`, `model`，动态回应 `agent_text` 并在自然时机依次触发未触发的现象事件，追踪 `triggered_events: list[str]`，触发 `interruption` 类事件时可返回 `{"text": ..., "interrupt_prev_turn": True}`

- [ ] **Step 1: Write the failing tests in `tests/inquiry/test_yunfu_eval_runtime.py`**

覆盖：
1. `test_synthetic_interruption_truncates_safely_and_increments_streak`：包括上一轮 AI 回复正常长度（>10 字）与极短长度（<4 字）两种情况，验证不会出现空串或重复 `（被打断）`，且连续两次打断会递增 `interruption_streak` 并触发 `TurnPolicyEngine` 的 `yield_pass_after_repeated_interruptions`；
2. `test_phenomenon_opponent_tracks_triggered_events_and_responds_dynamically`：用 mock `brain.generate` 验证对手每轮都把上一轮 `agent_text` 送进对话历史，且能解析并记录已触发的事件标签（同时对模型没按 JSON 输出的普通文本做优雅降级）。

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_eval_runtime.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement synthetic interruption hook in `call_loop.py` and `PhenomenonOpponent` in `simulated_call.py`**

- `call_loop.py`: 提取辅助函数 `_truncate_interrupted_reply(text: str) -> str`（保留前半句至少 2 字，不重复追加 `（被打断）`）；当 `supplier_fn` 返回带 `interrupt_prev_turn=True` 的 dict 时，更新最近一条 agent 历史记录并递增 `interruption_streak`。
- `simulated_call.py`: 实现 `PhenomenonOpponent`，维护 `pending_events` 与 `triggered_events`，system prompt 强调「顺着对方刚说的话自然回应，绝不硬背例句，在合适时机把待触发事件演出来」。

- [ ] **Step 4: Run tests to verify they pass**

Run:
```bash
.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_eval_runtime.py -v
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q
```
Expected: 全部 PASS。

- [ ] **Step 5: Commit**

```bash
git add services/conversation/call_loop.py services/conversation/simulated_call.py tests/inquiry/test_yunfu_eval_runtime.py
git commit -m "feat(sim): add synthetic interruption hook and PhenomenonOpponent"
```

---

### Task 5: 轨道 B 通用 Brain 适配器与校准 5 维流畅自然度评委

**Files:**
- Modify: `services/conversation/simulated_call.py`
- Test: `tests/inquiry/test_yunfu_eval_runtime.py`

**Interfaces:**
- Consumes: Task 1 的 `SPOKEN_STYLE_CORE`、`de_robotize_text(domain="generic")`、`TurnPolicyEngine(domain="generic")`；Task 3 的 `generic_role` 与 `judge_anchors.json`
- Produces:
  - `simulated_call.run_generic_track_call(case: dict[str, Any], *, brain, opponent, max_turns: int = 16) -> dict[str, Any]`（轨道 B 整通执行器：拼装 `generic_role + SPOKEN_STYLE_CORE`，每轮走 `TurnPolicyEngine(domain="generic")` + `brain.generate` + `de_robotize_text(domain="generic")`，返回与轨道 A 同结构的逐字稿与硬指标字段）
  - `simulated_call.CalibratedFluencyJudge(model: str, anchors: list[dict[str, Any]] | None = None)`：对逐字稿打 5 维分 `("like_human", "natural_transition", "not_formlike", "recovery_under_friction", "spoken_rhythm")`，只看逐字稿与现象标签，绝不看原云蝠逐字稿，解析失败返回 `None` 不崩溃

- [ ] **Step 1: Write the failing tests in `tests/inquiry/test_yunfu_eval_runtime.py`**

覆盖：
1. `test_generic_track_call_uses_core_rules_without_procurement_words`：用 mock brain + mock opponent 跑通轨道 B（含连喂、打断与机器人腔替换），验证系统 prompt 包含 `SPOKEN_STYLE_CORE` 且不含 `4070/4090/觅拓`，回复经过 `de_robotize_text(domain="generic")`；
2. `test_calibrated_fluency_judge_injects_anchors_and_parses_5_dims`：验证传入 `anchors` 后评委 prompt 包含校准锚点，正确解析 5 个维度分数与 `reasons`/`quotes`，且面对非法 JSON 返回 `None` 不抛异常。

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_eval_runtime.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `run_generic_track_call` and `CalibratedFluencyJudge` in `services/conversation/simulated_call.py`**

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_eval_runtime.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add services/conversation/simulated_call.py tests/inquiry/test_yunfu_eval_runtime.py
git commit -m "feat(sim): add Track B generic Brain runner and calibrated 5-dim fluency judge"
```

---

### Task 6: 统一评测入口（双轨多轮 + 单轮快照快回归）与坏案例 / 防过拟合 A/B 报告

**Files:**
- Create: `scripts/yunfu_eval.py`
- Test: `tests/inquiry/test_yunfu_eval_runtime.py`

**Interfaces:**
- Consumes: Task 3 产出的 `cases_multiturn.json`、`cases_snapshots.json`、`judge_anchors.json`；Task 4 & 5 的 `PhenomenonOpponent`、`run_generic_track_call`、`CalibratedFluencyJudge`；现有 `run_simulated_call`、`de_robotize.char_bigram_jaccard`、`detect_robotic_hits`
- Produces:
  - CLI `scripts/yunfu_eval.py`:
    - `--mode all|multiturn|snapshots`（默认 `all`）
    - `--split all|dev|holdout`（默认 `all`）
    - `--track all|A|B`（默认 `all`）
    - `--judge` / `--no-judge`（多轮默认开启，单轮快照默认关闭以保证秒级快回归）
    - `--anchors <path>`（默认 `scripts/yunfu-benchmark/judge_anchors.json`）
    - `--compare <baseline_run_dir>`（生成规则改动前后 A/B 对比 + 过拟合预警）
    - `--out-dir <path>`（默认 `data/yunfu-benchmark/runs/<timestamp>/`）
  - 报告函数（纯函数，便于单测）：
    - `compute_hard_metrics(turns: list[dict[str, Any]]) -> dict[str, Any]`
    - `evaluate_snapshot_assertions(reply: str, outcome: dict[str, Any], assertions: dict[str, Any]) -> tuple[bool, list[str]]`
    - `render_reports(results: dict[str, Any], *, baseline: dict[str, Any] | None = None) -> tuple[str, str]`（返回 `summary_md, bad_cases_md`；`bad_cases_md` 强制只展开 `split == "dev"` 的逐字稿）

- [ ] **Step 1: Write the failing tests in `tests/inquiry/test_yunfu_eval_runtime.py`**

覆盖：
1. `test_bad_cases_report_never_leaks_holdout_transcripts`：传入含 `dev` 和 `holdout` 低分案例的结果，断言 `bad_cases_md` 仅出现 `dev` 逐字稿、绝不包含 `holdout` 的具体对话台词，而 `summary_md` 同时展示 `dev` 与 `holdout` 的聚合分；
2. `test_compare_report_flags_overfitting_and_handles_missing_scores`：验证 `dev` 涨 `+0.8` 而 `holdout` 跌 `-0.5` 时 `summary_md` 顶部输出 `疑似过拟合预警`；验证存在 `null`/缺失分时不除零崩溃；
3. `test_snapshot_assertions_check_length_forbidden_and_hangup`：验证单轮快照确定性断言正确判定通过与失败原因。

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_eval_runtime.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `scripts/yunfu_eval.py`**

- [ ] **Step 4: Run tests + repo map & hygiene checks**

Run:
```bash
.venv-agent/bin/python -m unittest tests/inquiry/test_yunfu_eval_runtime.py -v
.venv-agent/bin/python scripts/check_repo.py map
.venv-agent/bin/python scripts/check_repo.py test-hygiene
bash scripts/ci-inquiry-v2.sh
```
Expected: 单测全绿，`REPO_MAP.md` 已更新，`[OK] All gates passed`。

- [ ] **Step 5: Commit**

```bash
git add scripts/yunfu_eval.py tests/inquiry/test_yunfu_eval_runtime.py docs/current/REPO_MAP.md
git commit -m "feat(eval): add Yunfu dual-track benchmark runner and anti-overfitting A/B report"
```

---

### Task 7: 端到端执行 V1 素材入库、人工确认评委锚点并产出首份基线报告

**Files:**
- Create (generated): `scripts/yunfu-benchmark/manifest.json`
- Create (generated): `scripts/yunfu-benchmark/cases_multiturn.json`
- Create (generated): `scripts/yunfu-benchmark/cases_snapshots.json`
- Create (generated): `scripts/yunfu-benchmark/judge_anchors_candidate.json` → 人工确认后冻结为 `scripts/yunfu-benchmark/judge_anchors.json`
- Output (runtime, gitignored): `data/yunfu-benchmark/transcripts/`, `data/yunfu-benchmark/runs/<baseline>/`

- [ ] **Step 1: 运行入库流水线处理 28 条分层抽样云蝠录音**

Run:
```bash
.venv-agent/bin/python scripts/yunfu_ingest.py \
  --source-dir "/Users/Apple/Documents/Project/Ask-Dr-Minna-Agent/000-Assets/云蝠音频Demo" \
  --count 28 \
  --out-dir scripts/yunfu-benchmark \
  --cache-dir data/yunfu-benchmark/transcripts
```
Expected: 成功去重并覆盖全部 6 个分组，输出 `manifest.json`、`cases_multiturn.json`、`cases_snapshots.json`、`judge_anchors_candidate.json`，打印各分组数量与 `dev/holdout` 切分统计（确保无 `asset_id` 泄漏）。

- [ ] **Step 2: 人工确认门（Checkpoint）——审阅并冻结评委校准锚点**

向用户展示 `scripts/yunfu-benchmark/judge_anchors_candidate.json` 中抽出的 2~3 组「高自然度片段 vs 机器味/翻车片段」，确认后保存为 `scripts/yunfu-benchmark/judge_anchors.json`。

- [ ] **Step 3: 跑通 V1 基线评测（单轮快照 + 双轨多轮）**

Run:
```bash
.venv-agent/bin/python scripts/yunfu_eval.py --mode all --split all --track all --anchors scripts/yunfu-benchmark/judge_anchors.json
```
Expected: 在 `data/yunfu-benchmark/runs/<timestamp>/` 下产出 `results.json`、`summary.md`、`bad_cases.md`（仅展开 `dev` 集坏案例），打印总分、Track A / Track B 分项分、dev / holdout 聚合分与 Top 坏案例现象分布。

- [ ] **Step 4: 提交 V1 静态测试集并运行最终门禁**

Run:
```bash
.venv-agent/bin/python scripts/check_repo.py map
.venv-agent/bin/python scripts/check_repo.py test-hygiene
bash scripts/ci-inquiry-v2.sh
git add scripts/yunfu-benchmark/manifest.json scripts/yunfu-benchmark/cases_multiturn.json scripts/yunfu-benchmark/cases_snapshots.json scripts/yunfu-benchmark/judge_anchors.json docs/current/REPO_MAP.md
git commit -m "data(eval): freeze Yunfu V1 dual-track dialogue benchmark and calibrated anchors"
```
Expected: `[OK] All gates passed`，仓库干净，首份 V1 基线报告路径汇报给用户。
