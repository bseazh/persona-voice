# 轨道 A 挂断误判修复 + 云蝠逐字稿台词本回放 + 通用规则补齐 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把云蝠 wave3 评测里 Track A（采购询价）「对方说『先挂了啊』→ AI 沉默收尾」的根因修掉，用云蝠逐字稿抽出的台词本做确定性回放，按坏案例补 ≤5 条底层通用口播规则，并用**硬指标为主、AI 评委为辅**的前后对比证明变好，最后图文汇总到飞书 wiki「晚上测」。

**Architecture:** 三层改动、三个独立可验证的交付物。① 评测场：`is_supplier_hangup` 把威胁式/条件式「先挂了」当成真挂断，`call_loop` 据此跳过主脑写空回复——改成 Track B 已验证的「结论性挂断」口径，威胁式台词照常交主脑接话。② 口播层：`spoken_base.md` 是现在唯一的说话方式归属（635 字，上限 800），按 V2 dev 集 15 份台词本里核实的三种病（同句/同义复读 / 舞台说明与系统叙事漏出 / 空回复只剩标点）补通用规则，不加正则。③ 评测方式：从 `results.json` 把对方台词抽成 `scripts/sim-scripts/` 格式的台词本，用 `sim_call.py --script-file` 确定性回放，改前改后逐字稿可逐行对比。

**Tech Stack:** Python 3 (`.venv-agent/bin/python`), `unittest`, `scripts/sim_call.py`, `services/conversation/{simulated_call,call_loop,prompt_builder}.py`, `services/task/profiles/packs/spoken_base.md`, `lark-cli`。

**Spec:** 本计划直接从 2026-12-31 晚对齐会话产生（无独立 spec 文档）；决策记录见下方「已对齐的决策」。

## 已对齐的决策（2026-12-31 晚，用户逐条拍板）

| 决策点 | 用户选择 | 含义 |
|---|---|---|
| 挂断根因改不改 | **改**，线上评测场一起 | ⚠️ 执行前必读下方「范围修正」 |
| 改动尺度 | **中等**：1 个代码点 + 按坏案例补规则（≤5 条） | 不新加正则 |
| 逐字稿复用 | **当台词本回放**（不走 AI 演供应商） | 确定性，改前改后可逐行比 |
| 评分维度 | **硬指标为主，AI 评委为辅** | 能数的当主尺 |
| 白名单 | **今晚只配测试号** `19221659824` | 5 家厂家号明早用户点头再放 |
| 线路验证 | **只做 `--readiness-only`，不拨** | 铁律 1 |

### ⚠️ 范围修正（执行者必读）

对齐时我把 `is_supplier_hangup` 注释里的「线上轨道 A」理解成了**真机**。写计划前查实：**真机（`services/agent/`、`live_session.py`、`turn.py`）不用这个函数**，真机是主脑自主调 `end_call` / `finish_consultation` 工具挂断（`consultation_voice.py:405` 有明确指令「对方明确要求结束或拒绝时必须调用 finish_consultation」）。`is_supplier_hangup` 只在评测场（`run_simulated_call` / `run_text_call`）和网页文字对练里用。

**所以本计划 Task 1 改的是评测尺子和文字对练，真机行为不变。** 这比用户以为的风险更小，但也意味着：明早真机不会因为 Task 1 变好——真机遇到「先挂了啊」的真实表现，要靠明早的电话验证。执行者不要把 Task 1 的分数提升说成「真机修好了」。

## Global Constraints

- **TDD 铁律**：每个行为改动先写会失败的测试、亲眼看它因**功能缺失**而红，再写最少代码变绿。提交说明写 RED（失败的测试名 + 失败信息）与 GREEN（全量回归计数）。
- **不许靠改测试过关**（AGENTS.md 铁律 8）。本计划有**一处**必须改旧测试：`tests/inquiry/test_simulated_call.py::test_supplier_hangup_detection` 的 `assertTrue(is_supplier_hangup("行，那先挂了啊。"))` 锁的是现在的缺陷。规格已经在 `test_yunfu_eval_runtime.py::test_threat_hangup_phrases_do_not_end_call` 写明「威胁式不该掐线」，两条断言矛盾。这是**需求已变、先改规格再改测试**：执行者在提交说明里写明「该断言把缺陷锁成了预期，按 Track B 已有规格修正」，不是偷改预期。
- **提示词只归属 3 处**（AGENTS.md 第 5 节）：本计划只动 `services/task/profiles/packs/spoken_base.md`，不新建提示词文件，不加正则（`de_robotize.py` / `tts_normalize.py` 一个字不动）。
- **`spoken_base.md` ≤ 800 字**（`test_hotplug_prompt_packs.py::test_load_spoken_style_pack_reads_markdown_dynamically` 守着），当前 635 字，补规则后有 165 字余量；超了就压缩措辞，不删锚点词（`真人口语与临场表达`/`状态推进与情绪承接`/`干脆收尾与纯净输出`/`一三七`/`嗯嗯` 五个锚点必须在）。
- **防过拟合**：只能看 `split == "dev"` 的案例逐字稿。本计划 15 份台词本**全部来自 V2 全量集的 dev**（Task 0 清单里每份都标了 `source_split: dev`），写规则时可以看全部 15 份。**但不要去翻** `data/yunfu-benchmark/runs/*/results.json` 里 `split == "holdout"` 的案例——改后跑全量评测时它们才是盲测。
- **回合逻辑只写一份**：Task 1 改的是 `call_loop.py` 消费 `supplier_hangup` 回调的语义，通过改**传入的函数**实现，不在 `call_loop` 里加分支、不碰 `llm_node`。
- **不新增切源码式测试**：`python scripts/check_repo.py test-hygiene` 必过。
- **今晚不发版**（用户 2026-12-31 决定只做 readiness 不拨；且 AGENTS.md 铁律 6 发布重启掐通话）。本计划的 Task 6 做到「全量门禁通过 + 本地提交」为止，**推送 main 须用户明早单独点头**。
- **不向任何陌生号码拨号**。Task 7 只跑 `--readiness-only`。
- **数字只来自命令输出**，报告里的每个分数、计数都要能对到命令输出。

## Review Focus

1. **真挂断被放过去、通话空转**：对方真挂了（「挂了挂了」「电话已挂」「（挂断）」「【挂了】」）必须仍立即收尾，不能因为改窄了就变成主脑对着空气说话到 `max_turns`。→ Task 1 Step 1 的 `test_conclusive_hangup_markers_still_end_call_immediately` 锁死。
2. **对方先威胁后真挂**：同一通里「先挂了啊」（威胁，接话）之后再来一句「挂了」（真挂，收尾），第二次必须收。→ Task 1 Step 1 的 `test_threat_then_real_hangup_ends_on_second_line` 锁死。
3. **主脑接完威胁后自己主动收尾**：主脑侧告别判定（`simulated_call.py:691` 走 `rules.py::FAREWELL_PHRASES` 词表判 `END_AGENT_FAREWELL`；第 698 行 `is_supplier_hangup(agent_reply)` 只兜底硬挂断词）——改窄后 698 行仍能抓「挂了挂了/通话结束」，主脑说「再见」走 691 行，**不受影响**。→ 由 Task 1 Step 1 的 `test_conclusive_hangup_markers_still_end_call_immediately`（特征测试，锁定现状）锁死。
4. **补了「一句话带过」规则后主脑不确认数字了**：对方报价「月租 1000 半年 900」，主脑应该轻确认（「1000 和 900 含税对吧」）而不是完全不确认。改前 08/12/13 号的轻确认是对的，改后不能丢。→ Task 5 的硬指标对比里，`整段复述` 一项改后不能 < 改前（变 0 说明连轻确认都没了，是退步）；再抽看 12 号回放第 6 轮仍是「低配900、高配1350，对吧？」式。
5. **台词本回放的对方不回应，改后对话可能「假好」**：回放里对方台词固定，主脑说得好不好不影响对方下一句，所以回放分数变好不等于真机变好。→ Task 5 的 AI 评委作辅助参考，Task 7 的明早真机才是终验；报告里必须写明这一局限。

---

## File Structure

| 文件 | 动作 | 职责 |
|---|---|---|
| `services/conversation/simulated_call.py` | Modify | `is_supplier_hangup` 改为结论性口径；删除重复的 `_is_conclusive_hangup`，两轨共用一个函数 |
| `tests/inquiry/test_simulated_call.py` | Modify | 修正锁缺陷的旧断言；`TextLoopGuardTests` 新增真挂断 / 威胁后真挂两个测试 |
| `services/task/profiles/packs/spoken_base.md` | Modify | 补 ≤5 条通用规则（Task 3），≤800 字 |
| `tests/inquiry/test_hotplug_prompt_packs.py` | Modify | 每条新规则一个锚点词断言（Task 3） |
| `scripts/sim-scripts/yunfu-tracka-01…15-*.json` | 已生成（待提交） | 15 份 dev 集 Track A 台词本，7 种死法，见 Task 0 清单 |
| `scripts/sim_replay_metrics.py` | Create | 读 `calls.json` 算硬指标（沉默收尾/原样复读/超长轮/结尾雷同/复述整段），输出 md 表 |
| `tests/inquiry/test_sim_replay_metrics.py` | Create | 硬指标函数的测试 |
| `data/sim-calls/20261231-replay/{before,after}/` | 运行产物 | 改前/改后回放（gitignore，不进库），每份台词本一个子目录 |
| `docs/reports/2026-12-31-tracka-hangup-fix/` | Create | 前后对比报告 md + 图（进库，wav 不进） |
| `docs/current/yunfu-tuning-log.md` | Modify | 登记 Wave 4 规则改动（改前原文 vs 改后原文） |

---

## Task 0: 固化改前基线（不改代码）

**Files:**
- 已生成（对齐会话 2026-12-31 完成，待执行者提交）：`scripts/sim-scripts/yunfu-tracka-01…15-*.json`，共 15 份
- 运行产物：`data/sim-calls/20261231-replay/before/`

**Interfaces:**
- Consumes: `data/yunfu-benchmark/runs/v2-full-expansion/results.json`（已消费完毕，台词本已抽出）
- Produces: 15 份台词本，格式同 `scripts/sim-scripts/spider-bracket-flexible-wechat.json`（`lines` + `turns` 两套字段都写，兼容 `sim_call.py` 与 `eval_scripts`），额外带 `source_case_id` / `source_split` / `failure_mode` / `why_picked` 四个元字段

**15 份台词本清单**（全部 `split=dev`、`track=A`，满足防过拟合「只看 dev」；来源 V2 全量集）：

| # | 文件名后缀 | 死法 | 原分 | 句数 | 为什么选它 |
|---|---|---|---|---|---|
| 01 | `threat-hangup-ai` | 沉默收尾·威胁挂断 | 3.6 | 4 | 最短最典型：「不然我先挂了啊」→AI 沉默 |
| 02 | `mishear-then-hangup` | 沉默收尾·听不清 | 3.6 | 4 | 喂喂听不清→被识破机器人→威胁挂断→沉默 |
| 03 | `fact-challenge-hangup` | 沉默收尾·质问资质 | 3.8 | 4 | 开场就被质问公司做什么、有没有资质 |
| 04 | `interrupt-threat` | 沉默收尾·打断 | 7.8 | 4 | 对方抢话打断+催微信，极短 |
| 05 | `rushed-wechat` | 沉默收尾·催加微信 | 7.8 | 5 | 纯催加微信不走电话 |
| 06 | `partial-reject` | 沉默收尾·部分拒绝 | 6.6 | 4 | 低配不单租、推高配 |
| 07 | `loop-price-as-phone` | 死循环·数字误触 | 4.4 | 16 | AI 把报价 1350 当手机号补位「后面7位？」→打满 |
| 08 | `loop-suspect-peer` | 死循环·被当同行 | 6.0 | 16 | 「是不是同行套价」→反复确认价格→打满 |
| 09 | `loop-mishear-ai` | 死循环·听不清+识破 | 6.0 | 16 | 听不清与怀疑机器人叠加→打满 |
| 10 | `loop-budget` | 死循环·追问预算 | 6.2 | 16 | 反复被追问预算→打满 |
| 11 | `ledger-cut-short` | 账本掐线·听不清 | 4.4 | 5 | 5 句就被账本判必须结束 |
| 12 | `ledger-cut-long` | 账本掐线·绕弯 | 4.8 | 15 | 绕弯 15 句后被账本判结束 |
| 13 | `ledger-cut-mishear` | 账本掐线·听不清+识破 | 5.0 | 7 | 听不清+识破→账本结束 |
| 14 | `ledger-cut-challenge` | 账本掐线·质问+打断 | 5.6 | 5 | 质问+打断→账本结束 |
| 15 | `ledger-cut-hangup` | 账本掐线·不耐烦 | 6.0 | 14 | 不耐烦+打断+识破三重 |

**三种死法对应用户关心的三类问题**：01–06 沉默收尾 = Task 1 修的 C 桶；07–10 死循环 = Task 3 补的 B1 规则；11–15 账本掐线 = **正常收尾**（`ledger_must_end` 是账本判定问完了），它们是**对照组**，用来确认改动没把好的收尾弄坏——改后这 5 份应该仍是 `ledger_must_end` 或 `agent_farewell`，不该变成沉默或打满。

- [ ] **Step 1: 验证 15 份台词本都能加载**

Run: `.venv-agent/bin/python -c "from services.conversation.simulated_call import load_script_config; import glob; fs=sorted(glob.glob('scripts/sim-scripts/yunfu-tracka-*.json')); print(len(fs), sum(len(load_script_config(f)['lines']) for f in fs))"`
Expected: `15 135`

- [ ] **Step 2: 跑改前回放（每份独立 out-dir，避免互相覆盖）**

⚠️ 对齐会话曾在 `data/sim-calls/pre-fix-20261231/` 留过探索性产物，**不要复用**。`data/` 在 gitignore 里，产物不进库。15 份顺序跑约 15–25 分钟；用 `--no-judge` 省时间（评委只在改后跑）。

```bash
for f in scripts/sim-scripts/yunfu-tracka-*.json; do
  s=$(basename "$f" .json)
  .venv-agent/bin/python scripts/sim_call.py --script-file "$f" \
    --out-dir "data/sim-calls/20261231-replay/before/$s" --no-judge
done
```
Expected: 15 个目录各有 `transcript-*.md` / `calls.json` / `summary.md`。

- [ ] **Step 3: 把 15 份的「结束原因 / 轮数 / 末轮是否沉默」抄进 `docs/reports/2026-12-31-tracka-hangup-fix/before.md`（新建）**

从每份 `calls.json` 取 `end_reason`、`turn_count`、`turns[-1].agent_reply`（空串 = 沉默）。预期：01–06 全部 `supplier_hangup` + 末轮空；07–10 全部 `max_turns`；11–15 全部 `ledger_must_end`。**若某份不符合预期，照实记录**（台词本回放和 AI 演供应商不一样，个别案例走向会变），这是基线，不是错误。

- [ ] **Step 4: 提交台词本**

```bash
git add scripts/sim-scripts/yunfu-tracka-*.json docs/reports/2026-12-31-tracka-hangup-fix/before.md
git commit -m "test(sim): 固化云蝠 V2 dev 集 15 份 Track A 台词本作为改前基线（7 种死法）" -- scripts/sim-scripts/ docs/reports/2026-12-31-tracka-hangup-fix/
```

---

## Task 1: 挂断判定改为结论性口径（C 桶）

**Files:**
- Modify: `services/conversation/simulated_call.py`（`is_supplier_hangup` 第 156 行、`_is_conclusive_hangup` 第 176 行、`_CONCLUSIVE_HANGUP_RE` 第 173 行、`_SUPPLIER_HANGUP_RE` 第 72 行）
- Modify: `tests/inquiry/test_simulated_call.py`（`ImportIsolationTests.test_supplier_hangup_detection` 第 640 行；`TextLoopGuardTests` 里新增 2 个测试）
- 不动 `tests/inquiry/test_yunfu_eval_runtime.py`

**Interfaces:**
- Consumes: `is_supplier_hangup(text: str) -> bool`（被 `call_loop.run_text_call(supplier_hangup=…)` 回调消费；`simulated_call.py:698` 主脑侧硬挂断兜底也调它）
- Produces: 同名同签名，语义变窄——只认结论性标记：`SUPPLIER_HANGUP_MARKER`（`【挂了】`）或 `_CONCLUSIVE_HANGUP_RE`（`挂了挂了|电话已挂|通话结束|[（(]挂断`）。威胁式（`先挂了|挂了吧|挂断了|挂电话了|不聊了|别打了|不租了`）返回 False。

**主脑侧告别判定不用动（执行者必读）**：`simulated_call.py:691` 先走 `policy.evaluate_ai_output`（`rules.py::FAREWELL_PHRASES` 词表：再见/拜拜/感谢您的时间…）判 `END_AGENT_FAREWELL`；第 698 行 `is_supplier_hangup(agent_reply)` 只是**兜底**抓「挂了挂了/通话结束/（挂断）」这类硬挂断词。改窄后 698 行仍能抓结论性词，**不新增任何函数**。主脑自己说「那先这样，再见」走 691 行词表，不受影响。

- [ ] **Step 1: 写两个失败测试**

在 `tests/inquiry/test_simulated_call.py` 的 `TextLoopGuardTests` 类里新增：

```python
    def test_conclusive_hangup_markers_still_end_call_immediately(self) -> None:
        for line in ("【挂了】先这样吧。", "挂了挂了。", "行，电话已挂。", "（挂断）", "通话结束。"):
            with self.subTest(line=line):
                self.assertTrue(is_supplier_hangup(line))

    def test_threat_then_real_hangup_ends_on_second_line(self) -> None:
        core = PhoneSessionCore(_dual_task(), extractor=HeuristicRuleExtractor())
        brain = StubBrain(["好的，微信我加您。", "好，再见。"])
        supplier = StubSupplier(["不然我先挂了啊。", "挂了挂了。"])

        async def scenario():
            return await run_text_call(
                core, brain=brain, supplier_fn=supplier.next_line,
                supplier_hangup=is_supplier_hangup, max_turns=6,
            )

        call = asyncio.run(scenario())
        self.assertEqual(call["end_reason"], END_SUPPLIER_HANGUP)
        self.assertEqual(brain.calls, 1, "威胁句后主脑接了一次话，真挂后不再叫")
```

- [ ] **Step 2: 跑测试看红**

Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_simulated_call.TextLoopGuardTests.test_threat_then_real_hangup_ends_on_second_line tests.inquiry.test_simulated_call.TextLoopGuardTests.test_conclusive_hangup_markers_still_end_call_immediately -v`
Expected: 第一个 FAIL `AssertionError: 'supplier_hangup' == 'supplier_hangup'` 不成立——现在第一句威胁就掐线，`brain.calls == 0`，失败信息是 `0 != 1`；第二个 **PASS**（结论性标记现在就能识别，这条是特征测试，锁定「改窄不能把真挂断放过去」）。两者都符合预期。

- [ ] **Step 3: 改 `is_supplier_hangup` 为结论性口径**

把 `is_supplier_hangup` 的函数体改为 `return SUPPLIER_HANGUP_MARKER in clean or bool(_CONCLUSIVE_HANGUP_RE.search(clean))`；删除 `_is_conclusive_hangup` 函数，原来调它的地方（`run_generic_track_call` 第 586–591 行附近）改调 `is_supplier_hangup`；删除 `_SUPPLIER_HANGUP_RE`。更新第 164–187 行的注释：删掉「共享的本体一个字不动」，写明「2026-12-31 两轨统一为结论性口径，威胁式交主脑接话」。

- [ ] **Step 4: 修正旧断言（需求已变）**

`ImportIsolationTests.test_supplier_hangup_detection` 第 643 行 `self.assertTrue(is_supplier_hangup("行，那先挂了啊。"))` 改为 `self.assertFalse(is_supplier_hangup("行，那先挂了啊。"))`，并在该行上方加注释：`# 2026-12-31 需求变更：威胁式「先挂了」交主脑接话（规格见 test_yunfu_eval_runtime::test_threat_hangup_phrases_do_not_end_call）`。

- [ ] **Step 5: 跑测试看绿**

Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_simulated_call tests.inquiry.test_yunfu_eval_runtime -q`
Expected: `OK`（Step 2 红的变绿 + Step 4 改的绿，原有测试不退）

- [ ] **Step 6: 提交**

```bash
git add services/conversation/simulated_call.py tests/inquiry/test_simulated_call.py
git commit -m "fix(sim): Track A 挂断判定改结论性口径，威胁式「先挂了」交主脑接话

RED: TextLoopGuardTests.test_threat_then_real_hangup_ends_on_second_line FAIL（第一句威胁即掐线，brain.calls 0 != 1）
GREEN: tests.inquiry.test_simulated_call + test_yunfu_eval_runtime 全绿
需求变更: ImportIsolationTests.test_supplier_hangup_detection 的 assertTrue(\"行，那先挂了啊。\") 把缺陷锁成预期，
         按 Track B 既有规格（test_threat_hangup_phrases_do_not_end_call）修正为 assertFalse。
范围: 只影响评测场与文字对练；真机走主脑自主 end_call，不受影响。" -- services/conversation/simulated_call.py tests/inquiry/test_simulated_call.py
```

---

## Task 2: 硬指标计算脚本（评分改为硬指标为主）

**Files:**
- Create: `scripts/sim_replay_metrics.py`
- Create: `tests/inquiry/test_sim_replay_metrics.py`

**Interfaces:**
- Consumes: `calls.json`（`sim_call.py` 产物，`list[dict]`，每个 call：`opening: str`、`end_reason: str`、`turn_count: int`、`turns: list[dict]`，每轮 `supplier_text: str` / `agent_reply: str`。**没有 `transcript` 字段**，逐字稿要从 `turns` 拼）
- Produces:
  - `parse_call(call: dict) -> list[tuple[str, str]]` — 开场 `("ai", call["opening"])`，之后每轮依次 `("supplier", t["supplier_text"])`、`("ai", t["agent_reply"])`
  - `count_silent_end(turns: list[tuple[str, str]]) -> int` — 末轮 AI 是空串或含「没说话」，返回 0/1
  - `count_verbatim_repeats(turns: list[tuple[str, str]]) -> int` — AI 非开场轮里，与之前任一 AI 轮**完全相同**的轮数（去首尾空白）
  - `count_overlong(turns: list[tuple[str, str]]) -> int` — AI 轮 > 35 字的轮数（`spoken_base` 的 ≤35 字口径）
  - `count_tail_repeat(turns: list[tuple[str, str]]) -> int` — 连续两个 AI 轮**结尾 6 字**相同的次数
  - `count_full_recap(turns: list[tuple[str, str]]) -> int` — AI 轮里出现 ≥3 个数字且数字集合与**上一句对方台词**相同的轮数（整段复述对账）
  - `count_stage_direction(turns: list[tuple[str, str]]) -> int` — AI 轮含「（」或「系统」或「通话结束」或「静默」的轮数（舞台说明/系统叙事漏出）
  - `count_punct_only(turns: list[tuple[str, str]]) -> int` — AI 轮去掉标点和空白后为空的轮数（空回复只剩「。」）
  - `metrics_for_call(call: dict) -> dict[str, int | str]` — 上面七项 + `turn_count`、`end_reason`
  - `render_table(rows: list[dict], title: str) -> str` — markdown 表，列：`台词本 | 结束 | 轮数 | 沉默收尾 | 原样复读 | >35字 | 结尾雷同 | 整段复述 | 舞台说明 | 只剩标点`

- [ ] **Step 1: 写失败测试**

```python
class TestSimReplayMetrics(unittest.TestCase):
    def test_verbatim_repeat_counts_identical_ai_turns(self) -> None:
        turns = [("ai", "你好"), ("supplier", "几台?"), ("ai", "低配2台"), ("supplier", "预算?"),
                 ("ai", "低配2台"), ("supplier", "租多久?"), ("ai", "低配2台。")]
        self.assertEqual(count_verbatim_repeats(turns), 2)  # 第 2、3 次出现「低配2台」算复读；「低配2台。」带句号不算相同

    def test_tail_repeat_counts_consecutive_same_6char_tail(self) -> None:
        turns = [("ai", "开场"), ("supplier", "x"), ("ai", "周四四点半，我等您"), ("supplier", "y"), ("ai", "名额留好了，我等您")]
        self.assertEqual(count_tail_repeat(turns), 1)

    def test_full_recap_detects_rehash_of_supplier_numbers(self) -> None:
        turns = [("ai", "开场"), ("supplier", "4070月租1000半年900年租800"), ("ai", "4070月租1000、半年900、年租800对吧"),
                 ("supplier", "对"), ("ai", "好的，那售后呢")]
        self.assertEqual(count_full_recap(turns), 1)

    def test_light_confirmation_is_not_full_recap(self) -> None:
        turns = [("ai", "开场"), ("supplier", "月租1000，半年900"), ("ai", "1000和900含税对吧"), ("supplier", "对"), ("ai", "好")]
        self.assertEqual(count_full_recap(turns), 0)  # 两个数字的轻确认不算整段复述

    def test_silent_end_detects_empty_last_ai_turn(self) -> None:
        self.assertEqual(count_silent_end([("ai", "开场"), ("supplier", "先挂了"), ("ai", "（没说话）")]), 1)
        self.assertEqual(count_silent_end([("ai", "开场"), ("supplier", "先挂了"), ("ai", "好的再见")]), 0)

    def test_stage_direction_counts_system_narration_leaks(self) -> None:
        turns = [("ai", "开场"), ("supplier", "x"), ("ai", "好，再见！"), ("supplier", "y"),
                 ("ai", "（通话结束）"), ("supplier", "z"), ("ai", "（系统静默，等待微信添加动作）"), ("supplier", "w"), ("ai", "好的")]
        self.assertEqual(count_stage_direction(turns), 2)

    def test_punct_only_counts_empty_replies(self) -> None:
        turns = [("ai", "开场"), ("supplier", "x"), ("ai", "。"), ("supplier", "y"), ("ai", "嗯"), ("supplier", "z"), ("ai", " ， ")]
        self.assertEqual(count_punct_only(turns), 2)  # 「。」和「 ， 」算；「嗯」是一句完整的话不算

    def test_overlong_counts_ai_turns_over_35_chars(self) -> None:
        short = "低配2台、高配1台，先租半年，2周内要到位。"
        long_ = "低配2台、高配1台，先租半年，效果好续一年，2周内要到位，配置按4070单卡和4090单卡来。"
        turns = [("ai", "开场"), ("supplier", "x"), ("ai", short), ("supplier", "y"), ("ai", long_), ("supplier", "z"), ("ai", short)]
        self.assertEqual(count_overlong(turns), 1)
```

- [ ] **Step 2: 跑测试看红**

Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_sim_replay_metrics -v`
Expected: 8 个全部 `ModuleNotFoundError: No module named 'scripts.sim_replay_metrics'`（功能缺失）

- [ ] **Step 3: 实现 `scripts/sim_replay_metrics.py`**

按 Interfaces 块的签名实现。`parse_call` 直接读结构化字段（不解析 markdown）；`sim_call.py` 沉默轮的 `agent_reply` 是空串 `""`（见 `call_loop.py:220`），所以 `count_silent_end` 判空串即可，含「没说话」是为了兼容 `transcript-*.md` 里人工粘贴的场景。数字提取用 `re.findall(r"\d+", text)`。CLI：`python scripts/sim_replay_metrics.py <dir> [<dir>...]`，每个目录读 `calls.json`，输出一张表到 stdout；`--out <path.md>` 同时写文件。台词本名取目录名。

- [ ] **Step 4: 跑测试看绿**

Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_sim_replay_metrics -q`
Expected: `Ran 8 tests` / `OK`

- [ ] **Step 5: 对改前基线跑一次，确认指标能抓到已知问题**

Run: `.venv-agent/bin/python scripts/sim_replay_metrics.py data/sim-calls/20261231-replay/before/*/ --out docs/reports/2026-12-31-tracka-hangup-fix/before-metrics.md`
Expected: 01–06 行 `沉默收尾 = 1`；10 号行 `舞台说明 ≥ 1`（原 V2 跑出过 4 轮）；09 号行 `只剩标点 ≥ 1`。**注意台词本回放和 AI 演供应商走向可能不同，以实际为准**——若某项抓不到，先看逐字稿确认是「指标写错」还是「回放确实没复现」：前者回 Step 3 改，后者照实记进 `before.md`，**两种情况都不改测试**。

- [ ] **Step 6: 卫生检查 + 提交**

Run: `.venv-agent/bin/python scripts/check_repo.py test-hygiene && .venv-agent/bin/python scripts/check_repo.py map && .venv-agent/bin/python scripts/check_repo.py map --check`
Expected: 两个 `[OK]`

```bash
git add scripts/sim_replay_metrics.py tests/inquiry/test_sim_replay_metrics.py docs/current/REPO_MAP.md docs/reports/2026-12-31-tracka-hangup-fix/before-metrics.md
git commit -m "feat(sim): 台词本回放硬指标脚本（沉默收尾/原样复读/超长/结尾雷同/整段复述）" -- scripts/sim_replay_metrics.py tests/inquiry/test_sim_replay_metrics.py docs/current/REPO_MAP.md docs/reports/2026-12-31-tracka-hangup-fix/
```

---

## Task 3: 补通用口播规则（B 桶，≤5 条）

**Files:**
- Modify: `services/task/profiles/packs/spoken_base.md`
- Modify: `tests/inquiry/test_hotplug_prompt_packs.py`

**Interfaces:**
- Consumes: `load_spoken_style_pack("spoken_base") -> str`（`prompt_builder.py`）
- Produces: `spoken_base.md` 新增规则文本，每条含一个**唯一锚点词**供测试断言（锚点词不能是现有 5 个）

**写规则的纪律（执行者必读）**：
- 只看 15 份台词本（全部 dev）和它们的改前回放逐字稿（Task 0 Step 2 产物）。**不要**打开 `results.json` 里 `split == "holdout"` 的案例。
- 每条规则是**通用表达方式**，不是针对某句话的补丁。反例（不许写）：「对方问预算时说 XX」；正例：「对方重复问已答过的事，用一句话带过并往前推进一步」。
- 先读 Task 0 的改前回放，按下面的病因表对号入座；**07 号「把报价当手机号」是第 4 个病例**，但它大概率是代码层问题（11 位手机号累计校验误触发了数字语境），不是提示词能修的——执行者要在 Step 3 前确认：若 `spoken_base` 补规则对 07 号无效，**不要硬加规则**，登记为 C 桶缺陷写进 `compare.md` 的「未修」节，留给明早之后。

| 病因 | 来自（台词本编号，已逐字核实） | 规则要点（执行者据此措辞，≤45 字/条） | 锚点词 |
|---|---|---|---|
| B1 同句原样/同义复读 | 10 `loop-budget`（6.2）：第 14 轮「深圳觅拓，做机器人仿真和AI模型训练」与第 4 轮几乎同句；09 `loop-mishear-ai`（6.0）：第 13 轮与第 4 轮同义重念 | 对方重复问已答过的事：一句话带过，顺着往前问一个新点，绝不原样或换个说法重念 | `一句话带过` |
| B2 舞台说明/系统叙事漏出 | 10 `loop-budget`：第 10–13 轮输出「（通话结束）」「（系统记录：通话结束，微信待加）」「（系统静默，等待微信添加动作）」 | 只说嘴里能念出来的话；括号、系统记录、「通话结束」这类叙事一个字都不说 | `嘴里能念出来` |
| B3 空回复只剩标点 | 09 `loop-mishear-ai`：第 10、11 轮 AI 回复只有一个「。」 | 每轮必须是一句完整的话，没有可说的就轻应一声（「嗯」「好」），不能只出标点 | `一句完整的话` |

**已排除的两个假病例（执行者不要再追）**：①「结尾钩子雷同」——原病例 `444570c4` 是 Track B 教育顾问，Track A 的 15 份里没有，按「样本驱动」不加规则；②「复述像对账」——08/12/13 实际用的是「低配900、高配1350，对吧？」式轻确认，是**对的**，不是病。

**已有一个病例是代码层，不要用提示词修**：07 `loop-price-as-phone`（4.4）AI 把报价「1350」当手机号补位问「后面 7 位？」——这是 11 位手机号累计校验（`context.py` 的 `incomplete_phone_buffer`）在数字语境误触发，属 C 桶。执行者在 Step 3 前跑 07 号回放确认；若补规则对它无效，**不要硬加规则**，登记为 C 桶缺陷写进 `compare.md` 的「未修」节，留给明早之后。

**B2/B3 的特殊说明**：`spoken_base.md` 里已有「禁括号舞台说明」和「连喂时换更短大白话重说」，但 10 号和 09 号证明没压住。执行者优先**改强现有条目**（措辞更直接、放到更靠前的位置），而不是再平行加一条；只有改强后回放仍漏，才新增。

- [ ] **Step 1: 写失败测试（锚点词）**

在 `test_load_spoken_style_pack_reads_markdown_dynamically` 的 `self.assertIn("嗯嗯", text)` 后加：

```python
        # 2026-12-31 Wave 4：三种坏案例各一条通用规则（dev 集 10/09 号台词本）
        self.assertIn("一句话带过", text)
        self.assertIn("嘴里能念出来", text)
        self.assertIn("一句完整的话", text)
```

- [ ] **Step 2: 跑测试看红**

Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_hotplug_prompt_packs -v`
Expected: FAIL `AssertionError: '一句话带过' not found in '说话方式（实时语音…`

- [ ] **Step 3: 编辑 `spoken_base.md`**

B1 并入「状态推进与情绪承接」第 3 条（`对方肯定后直接推进…`）；B2 改强「干脆收尾与纯净输出」第 2 条现有的「禁括号舞台说明」；B3 并入「真人口语与临场表达」第 1 条（每句 10 到 20 字那条）。**优先并入/改强现有条目**，条目数不增加；若并入后单条 >80 字，可拆成独立一条。改完 `.venv-agent/bin/python -c "from services.conversation.prompt_builder import load_spoken_style_pack as f; t=f('spoken_base'); print(len(t))"` 必须 ≤ 800。**先跑一下 07 号回放**（`.venv-agent/bin/python scripts/sim_call.py --script-file scripts/sim-scripts/yunfu-tracka-07-loop-price-as-phone.json --out-dir /tmp/probe07 --no-judge`），确认它是不是提示词能管的——若不是，按上表「代码层」说明登记，不硬加规则。

- [ ] **Step 2: 跑测试看红**

Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_hotplug_prompt_packs -v`
Expected: FAIL `AssertionError: '一句话带过' not found in '说话方式（实时语音…`

- [ ] **Step 3: 编辑 `spoken_base.md`**

在「状态推进与情绪承接」小节现有第 3 条（`对方肯定后直接推进…`）里并入 B1、B3 两个要点；在「干脆收尾与纯净输出」小节第 1 条并入 B2。**优先并入现有条目**，条目数不增加；若并入后单条 >80 字，可拆成独立一条。改完 `.venv-agent/bin/python -c "from services.conversation.prompt_builder import load_spoken_style_pack as f; t=f('spoken_base'); print(len(t))"` 必须 ≤ 800。

- [ ] **Step 4: 跑测试看绿**

Run: `.venv-agent/bin/python -m unittest tests.inquiry.test_hotplug_prompt_packs tests.inquiry.test_dialogue_profile -q`
Expected: `OK`

- [ ] **Step 5: 提交**

```bash
git add services/task/profiles/packs/spoken_base.md tests/inquiry/test_hotplug_prompt_packs.py
git commit -m "feat(prompt): spoken_base 补三条通用规则——重复问一句话带过、只说嘴里能念出来的话、每轮一句完整的话

RED: test_load_spoken_style_pack_reads_markdown_dynamically FAIL（'一句话带过' not found）
GREEN: test_hotplug_prompt_packs + test_dialogue_profile 全绿；spoken_base XXX 字（≤800）
每条规则来源（dev 集）: 10 号 loop-budget（同义重念+舞台说明漏出） / 09 号 loop-mishear-ai（空回复只剩「。」）" -- services/task/profiles/packs/spoken_base.md tests/inquiry/test_hotplug_prompt_packs.py
```

---

## Task 4: 登记规则改动到调优台账

**Files:**
- Modify: `docs/current/yunfu-tuning-log.md`

- [ ] **Step 1: 在台账末尾新增「Wave 4（2026-12-31）：挂断口径统一 + 三条口播规则」一节**

必含：改前原文 vs 改后原文（`spoken_base.md` 逐条对照）、挂断口径改动的 RED/GREEN 证据、范围修正说明（评测场非真机）、三条规则的 dev 案例来源。

- [ ] **Step 2: 路径检查 + 提交**

Run: `.venv-agent/bin/python scripts/check-doc-paths.py`
Expected: `[OK] all documented paths exist`

```bash
git add docs/current/yunfu-tuning-log.md
git commit -m "docs(yunfu): 登记 Wave 4 规则改动" -- docs/current/yunfu-tuning-log.md
```

---

## Task 5: 改后回放 + 硬指标对比 + AI 评委辅助分

**Files:**
- 运行产物：`data/sim-calls/20261231-replay/after/`
- Create: `docs/reports/2026-12-31-tracka-hangup-fix/compare.md`
- Modify: `docs/reports/2026-12-31-tracka-hangup-fix/after-metrics.md`

- [ ] **Step 1: 跑改后回放（带评委，15 份各自独立目录，约 25–40 分钟）**

```bash
for f in scripts/sim-scripts/yunfu-tracka-*.json; do
  s=$(basename "$f" .json)
  .venv-agent/bin/python scripts/sim_call.py --script-file "$f" \
    --out-dir "data/sim-calls/20261231-replay/after/$s"
done
```
Expected: 15 个目录各有产物，`summary.md` 多一列「评审」分。

- [ ] **Step 2: 跑硬指标**

Run: `.venv-agent/bin/python scripts/sim_replay_metrics.py data/sim-calls/20261231-replay/after/*/ --out docs/reports/2026-12-31-tracka-hangup-fix/after-metrics.md`
Expected（按组看）：
- **01–06 沉默收尾组**：`沉默收尾` 全部 0（Task 1 生效的直接证据）；结束原因变成 `agent_farewell` 或 `ledger_must_end`
- **07–10 死循环组**：`原样复读` 明显低于改前；10 号的舞台说明轮（含「（」「系统」）不再出现；09 号不再出现只含标点的轮
- **11–15 对照组**：结束原因仍是 `ledger_must_end` / `agent_farewell`，**不能变成沉默或 `max_turns`**——变了就是改动弄坏了好的收尾，停下

- [ ] **Step 3: 写 `compare.md`**

结构固定：① 硬指标前后表（15 行，`before-metrics.md` 与 `after-metrics.md` 合一张，按 01–06 / 07–10 / 11–15 三组分段）；② AI 评委 5 维前后分（从 `calls.json` 的 `judge` 字段取，标明「辅助参考」）；③ 逐字稿对比——**每组选 2 份**（共 6 份）改前/改后完整并排（从两份 `calls.json` 的 `opening` + `turns[].supplier_text/agent_reply` 拼，用 `sim_replay_metrics.parse_call`），其余 9 份只给硬指标行；④ 「加了什么规则、改了什么、哪里变好」逐条对应到具体台词本编号和轮次（例：「10 号第 14 轮改前重念『深圳觅拓，做机器人仿真和AI模型训练』，改后说……——对应规则 B1 一句话带过」）；⑤ 「未修」节：07 号若是代码层问题，写明现象和怀疑的模块，不硬修；⑥ 局限说明（台词本回放对方不响应，改后对方不会因 AI 说得好而改变下一句；评测场非真机；15 份全是工作站租赁一个场景，不覆盖蜘蛛手）。

- [ ] **Step 4: 若任一硬指标改后变差，停下**

对比表里出现改后 > 改前的项（如「整段复述」变 0 说明轻确认丢了、「>35字」变多、对照组 11–15 结束原因变差），**不要硬发**。回到 Task 3 调整措辞，重跑 Task 5，直到五项硬指标全部 ≤ 改前、对照组结束原因不变。调整过程记进 `compare.md` 末尾「迭代记录」。

- [ ] **Step 5: 提交**

```bash
git add docs/reports/2026-12-31-tracka-hangup-fix/
git commit -m "docs(report): Track A 挂断修复 + 口播规则 改前改后硬指标对比与逐字稿" -- docs/reports/2026-12-31-tracka-hangup-fix/
```

---

## Task 6: 回归门禁 + 本地提交（不推送）

**Files:** 无新增

- [ ] **Step 1: 日常 Python 回归**

Run: `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
Expected: `OK`（2026-12-31 基线 1158 全量 / 日常计数以当日输出为准，skipped 数不增）

- [ ] **Step 2: 30 题难场景回归（改了回合相关逻辑，必跑；需模型 API Key）**

Run: `.venv-agent/bin/python scripts/eval_hard_scenarios.py`
Expected: 通过率不低于改前（改前先跑一次记下数字；2026-12-16 基线 30/30）

- [ ] **Step 3: 全量门禁**

Run: `bash scripts/ci-inquiry-v2.sh`
Expected: 末行 `[OK] All gates passed`

- [ ] **Step 4: Python 桥 + lint（CI 会跑）**

Run: `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q && cd web && npm run lint`
Expected: 桥 `OK`；lint `0 errors`

- [ ] **Step 5: 确认所有提交都在本地 main，未推送**

Run: `git log --oneline origin/main..HEAD`
Expected: 列出 Task 0–5 的提交。**到此为止，不 push。** 在最终汇报里写明：「本地 N 个提交待推送，推 main 即发布，等用户点头」。

---

## Task 7: 明早真机 readiness（不拨号）

**Files:** 无新增；操作全在服务器

- [ ] **Step 1: 五层放行核对（只核测试号 `19221659824`）**

```bash
ssh -i ~/.ssh/persona_voice_tunnel ubuntu@134.175.154.244 '
  grep INQUIRY_V2_PHONE_WHITELIST /home/ubuntu/Project/persona-voice/.env
  grep PHONE_ALLOWED_NUMBERS /etc/persona-phone-console.env
  cd /home/ubuntu/Project/persona-voice && .venv-agent/bin/python scripts/render-asterisk-allowlist.py --check
  systemctl is-active persona-voice-web persona-voice-agent
'
```
Expected: 两个白名单都含 `19221659824`；allowlist `[OK]` 已最新；两个服务 `active`。**不要添加任何厂家号码。**

- [ ] **Step 2: 网关手机在线 + App 放行名单（本机 USB）**

⚠️ 2026-12-31 02:30 实测 `adb devices` **列表为空**——网关手机 `6324136e` 是本机 USB 设备（runbook 第 12 行），当前未连接。**这是明早真机的硬阻塞**：没有网关手机，电话打不出去。

```bash
adb devices -l
adb -s 6324136e shell am broadcast \
  -n io.github.sparkcyf.voicesipagent/io.github.sparkcyf.voicesipagent.app.AdbControlReceiver \
  --es op provision --es prefixes "19221659824"
```
Expected: `adb devices -l` 列出 `6324136e`；广播 `Broadcast completed: result=0`。**若设备仍不在线**：不要尝试其他修复，直接在最终汇报顶部用 ⚠️ 标出「网关手机未连接，明早拨号前需用户插好 USB 并确认 `adb devices` 能看到 6324136e」。同时在 Step 5 的「明早准备」节写明。

- [ ] **Step 3: readiness（不拨）**

```bash
ssh -i ~/.ssh/persona_voice_tunnel ubuntu@134.175.154.244 '
  cd /home/ubuntu/Project/persona-voice && .venv-agent/bin/python scripts/dial-v2-selftest.py --readiness-only
'
```
Expected: readiness 项全部通过。⚠️ 若 Step 2 网关手机不在线，readiness 里对应项会红——这是**同一个原因**，不是新故障，汇报里合并成一条。

- [ ] **Step 4: 蜘蛛手档案加载验证（本机，不拨）**

Run: `.venv-agent/bin/python -c "from services.task.main_agent.intake import load_profile; import json; p=load_profile('spider_robot_bracket'); print(p['profile_id'], p['objective'][:30])"`
Expected: `spider_robot_bracket 找勃肯特 D-1200 蜘蛛手支架来图定制厂家`

- [ ] **Step 5: 把 readiness 结果写进 `compare.md` 末尾「明早准备」节**

写明：五层放行状态、网关在线状态、readiness 结果、蜘蛛手档案就绪、明早拨号页面需填的 5 家「公司名/联系人/号码」（从用户截图抄，**只抄不配白名单**）。

---

## Task 8: 出图 + 飞书汇总

**Files:**
- Create: `docs/reports/2026-12-31-tracka-hangup-fix/img/fig1-hangup-before-after.svg` / `.png`
- Create: `docs/reports/2026-12-31-tracka-hangup-fix/img/fig2-metrics-before-after.svg` / `.png`
- Create: `docs/reports/2026-12-31-tracka-hangup-fix/img/fig3-rule-map.svg` / `.png`
- 飞书：wiki `RAJawgpT9iaTdrkQeNWcvhLRnxg`（「晚上测」，docx `obj_token = WPOAdPvtQoaFp1xYRW4cgnDunef`）

- [ ] **Step 1: 三张图（SVG 手写 → Chrome 截 PNG）**

用 `python3` 脚本或手写 SVG，Chrome headless `--screenshot` 出 2x PNG（参考 `data/reports/buyer-talk/render-compare.py` 的做法）：
- **fig1 挂断前后**：左右两栏流程图。左「改前」：对方「不然我先挂了啊」→ `is_supplier_hangup` 命中 → 主脑**未被调用** → `（没说话）` ❌；右「改后」：同一句 → 不命中 → 主脑接话「好的，微信我加您」→ 对方「挂了挂了」→ 收尾 ✅。
- **fig2 硬指标前后**：15 份台词本按三组（01–06 沉默 / 07–10 死循环 / 11–15 对照）分段，每段一张分组柱状图，改前红/改后绿，数值标在柱顶。
- **fig3 规则映射**：三行，每行「坏案例原话（台词本编号+轮次）→ 病因 → 新规则锚点词 → 改后原话」。

- [ ] **Step 2: 组装飞书 markdown**

新建 `docs/reports/2026-12-31-tracka-hangup-fix/feishu.md`，顺序：标题 → 一句话结论 → fig1 → 「改了什么」（挂断口径 + 三条规则，每条改前原文 vs 改后原文）→ fig2 → 硬指标表（15 行）→ fig3 → 逐字稿对比（6 份并排，取 `compare.md` 第③节）→ 「未修」→ 局限说明 → 明早准备。图片用 `![fig1](@./img/fig1-hangup-before-after.png)` 相对路径内联（记忆里验证过可自动上传）。

- [ ] **Step 3: 写入飞书并核对**

文档「晚上测」当前为空（2026-12-31 查：`has_child=false`，`obj_edit_time == obj_create_time`）。先 fetch 确认仍为空，再 append：

```bash
cd docs/reports/2026-12-31-tracka-hangup-fix
lark-cli docs +fetch --doc WPOAdPvtQoaFp1xYRW4cgnDunef | head -20      # 确认空文档，没有重复内容
lark-cli docs +update --doc WPOAdPvtQoaFp1xYRW4cgnDunef --command append --doc-format markdown --content @feishu.md
lark-cli docs +fetch --doc WPOAdPvtQoaFp1xYRW4cgnDunef | head -80     # 核对标题、三张图、表格都在
```
Expected: `+update` 返回 ok；fetch 回读能看到三张图与表格。⚠️ 若 fetch 发现文档已有内容（别人先写了），改用 `block_insert_after` 追加到末尾，**不要 overwrite**。图片走 markdown 的 `![](@./img/xxx.png)` 内联；若 markdown 内联失败，用 `lark-cli docs +media-insert --doc <token> --file img/xxx.png` 逐张插入。

- [ ] **Step 4: 提交图与 feishu.md**

```bash
git add docs/reports/2026-12-31-tracka-hangup-fix/
git commit -m "docs(report): Track A 挂断修复三张图与飞书汇总稿" -- docs/reports/2026-12-31-tracka-hangup-fix/
```

---

## 完成标准（执行者最终汇报必含）

1. 每个 Task 的 RED 失败信息与 GREEN 计数
2. 硬指标前后表（15 行，数字来自 `sim_replay_metrics.py` 输出；对照组 11–15 结束原因不变）
3. 6 份逐字稿前后对比（每组 2 份；01–06 沉默组必须可见「末轮从沉默变成告别」，07–10 死循环组至少 1 份可见复读消失）
4. 30 题回归改前/改后通过数
5. 全量门禁 `[OK] All gates passed`
6. readiness 五层状态 + 网关在线 + 蜘蛛手档案就绪
7. 飞书 wiki 链接 + 三张图已内联
8. 本地提交列表，明确写「未推送，等用户点头」
