# report · 全链路白盒监控（①）落地 · 2026-12-22

> 任务书：同目录 `zcode-brief.md` 第三节「先落地白盒监控」
> 架构审查与根因：同目录 `zcode-architecture-review.md`
> 范围：**只加观测，不改任何对话行为**。② 清理的边界见 `whitebox-findings.md`（等拍板）。
> 分支 `feat/whitebox-dialogue`（**未推送、未发布**）：`44ff437` WIP 原样入库 → `bc1c2a1` 真机白盒 → `2c772ad` 删 `llm_node_legacy` 只留一个回合入口 → `222b490` 白盒扩到文字侧。

## 一、看得见的效果

一条命令，一通电话，一轮一卡：

```
$ .venv-agent/bin/python scripts/inspect_call_trace.py <session_id>

通话 1b2e9733-… · 事件 14 条 · 回合 3 个
━━━━ 第 1 轮 · llm · turn_seq=1 · turn_id=1 · entry=unified ━━━━
对方      ：哪里？
回合策略  ：llm / normal
回合模式  ：respond_only / short_question
账本(前)  ：还缺 3 项：是否有国产替代方案；推荐替代型号；含税价格 ｜ 已记 0 项 ｜ 账本记到第 0 句
上下文    ：共 4 条（system 2）｜静态头 612 字 #abc123def456｜最近：user 3字
  【通话情况】本轮模式：纯回应 · 对方正在反问。只用一句简短大白话直接回应对方刚说的话，说完就停，不要追问其他业务问题。
  【本轮准则】（无）
主脑原话  ：我这边是想找显控科技，请问是贵司吗？
送 TTS    ：我这边是想找显控科技，请问是你们吗？
后处理    ：命中 贵司 ｜ 用时 692ms
实际播出  ：我这边是想找显控科技，请问是你们吗？  垫音「嗯。」
时延      ：e2e_latency 1.384s / llm_node_ttft 0.563s / tts_node_ttfb 0.134s

━━━━ 第 2 轮 · llm · turn_seq=2 · turn_id=2 · entry=unified ━━━━
对方      ：是。
回合模式  ：advance_goal / default_advance
复读守卫  ：本轮开头注入了上一轮的反例
  【通话情况】还没聊到：是否有国产替代方案；推荐替代型号；含税价格（记账可能滞后，以对话为准）
  其他 system：（你上一句实际只播到：「…」就被打断，后半句对方没听到）
主脑原话  ：<r>确认身份|愿聊|报来意</r>好的，我深圳觅拓这边，想问下西门子 S7-1200 G2的国产替代，你们有对应款吗？
隐藏判读  ：确认身份|愿聊|报来意
送 TTS    ：好的，我深圳觅拓这边，想问下西门子 S7-1200 G2的国产替代，你们有替换型号吗？
账本(后)  ：+2.74s 提取，已答 1/6：推荐替代型号=TH
```

工作台 `/consult-v2/calls` 抽屉新增「白盒逐轮账单」：每轮可展开看注入的 system 全文、主脑原话 vs 送 TTS、清洗命中、实际播出、账本滞后。

## 二、前后对比（数字只来自命令输出）

| 指标 | 改前 | 改后 |
|---|---|---|
| 记录「主脑这轮实际收到了什么」的事件种类 | **0**（38 种事件里没有一种） | **2**：`voice.turn_context_snapshot`（进 LLM 前）/ `voice.turn_output_snapshot`（出 LLM 后），共 40 种 |
| 回放一通要手拼的事件 | 5 类（`turn_policy_decision` + `generated` + `turn_played_summary` + `goal_manager_updated` + `postprocess_*`），且 turn_id 错位 1 | 1 条命令（拼装规则一份：`archive.build_turn_trace` / `call-archive.ts buildTurnTrace`，共用同一夹具） |
| 两条快照的配对键 | —（旧事件 `turn_policy_decision` 带 N−1、`v2_extract_latency` 带 N，对不上） | `turn_seq`（回合函数自己编号）+ `turn_id`（output 里的是回合结束后读到的 `core.turn_id`，可直接对账本事件） |
| `turn_read` 入库 kind | `voice.voice.turn_read`（双前缀） | `voice.turn_read` |
| Python 回归 | Ran 661, OK (skipped=5) | **Ran 673, OK (skipped=5)**（+12 条白盒测试） |
| 网页测试 | # tests 45 / pass 45 | **# tests 48 / pass 48**（+3 条回放测试） |
| lint | 0 errors / 3 warnings | 0 errors / 3 warnings（同一批既有 warning） |
| build + standalone | — | 构建成功，静态资源已同步 |

## 三、改了什么（文件树）

```
services/
  agent/consultation_voice.py          +145  两个入口各埋两条快照；turn_seq；修 turn_read 双前缀
  conversation/context.py              +128  summarize_chat_context / turn_context_snapshot_payload / turn_output_snapshot_payload（纯函数）
  conversation/archive.py              +224  build_turn_trace / render_turn_trace / resolve_payload / trace_events
  conversation/turn.py                  +11  prepare_brain_led_messages 可选 trace=（只记录决策，不改行为）
  ledger/goal_manager/snapshot.py       ±35  抽出 ledger_goal_brief（render_call_situation 与快照共用一份）
scripts/
  inspect_call_trace.py                 新增   CLI（PG / --events-file / --static-head / --json）
web/
  lib/inquiry-v2/call-archive.ts        +185  TurnTraceCard 类型 + buildTurnTrace；档案接口多返回 trace
  app/consult-v2/calls/page.tsx         +198  抽屉「白盒逐轮账单」
tests/
  inquiry/test_call_archive.py          +203  TurnTraceTests ×7 / RealDeviceSnapshotTests ×3 / ChatContextSummaryTests ×2
  inquiry/l1_scenarios/turn_trace_fixture.json  新增  Python 与 TS 共用夹具
  web/tests/call-archive.test.mjs        +49  ×3
docs/
  ARCHITECTURE_INDEX.md                        新增脚本节、白盒职责、driver.py 泄漏提示
  reports/2026-12-22-full-chain-audit/
    zcode-architecture-review.md         新增  架构审查（权责地图 / 僵尸双写 / 根因 / 方案）
    report.md                             本文件
AGENTS.md                               §3     加白盒回放命令；回归数字 627→678、39→49
```

## 四、快照里到底记了什么

`voice.turn_context_snapshot`（进 LLM 前，`consultation_voice._emit_context_snapshot`）：

| 字段 | 内容 |
|---|---|
| `turn_seq` / `turn_id` / `entry` | 第几次调主脑 / 回合函数读到的 core.turn_id / `unified`（真机）｜`text`（文字侧：演练 / 模拟通话 / 评测；`legacy` 已于 `2c772ad` 删除） |
| `user_text` / `user_message_id` | 对方这句 + LiveKit 消息 id（和 `generated.source_message_id` 对得上） |
| `policy_action` / `policy_reason` | 来自 `TurnPolicyEngine`（`llm/normal`、`canned/hello_ladder_1`…） |
| `turn_mode` / `turn_mode_reason` / `state` | `respond_only`｜`wechat_handoff`｜`advance_goal`｜`ivr`，及状态准则（`silent`/`thinking`/`time_low`/`interrupted`） |
| `repeat_guard_fired` | 本轮开头是否注入了上一轮的复读反例 |
| `chat_ctx` | `situation` / `guideline` / `repeat_guard` / `other_system[]` **全文**；`n_items` / `n_system`；`last4`（角色、字数、是否被打断、前 40 字）；静态头字数 + 指纹（首轮带全文） |
| `goal_before` | 生成前账本：`confirmed` / `missing` / `followup`（与主脑看到的「还没聊到」出自同一函数 `ledger_goal_brief`） |
| `ledger_turn_id` | 账本记到第几句（一眼看出滞后） |

`voice.turn_output_snapshot`（出 LLM 后）：`raw_llm_text`（含 `<r>`）、`tts_text`（真正 yield 给 TTS 的，含垫音）、`robotic_hits`、`read_note`、`repeat_guard_next`、`cancelled`、`elapsed_ms`。

超 18KB 自动落文件引用（复用既有 `VoiceJournal.emit` → `archive.spill_payload`），CLI 与工作台都会读回。

## 五、为什么 turn_seq 不用 core.turn_id

LiveKit 1.8.10 在 `agent_activity.py:3563` 把对方这句话插进 **chat_ctx 副本**就交给 `llm_node`，`conversation_item_added` 到 `:3746-3748`（主脑已经开始生成之后）才触发。`on_user_transcript` 里的 `turn_id++`、即时护栏、防抖因此全部晚于回合函数启动——旧日志 `turn_policy_decision` 带 N−1、`v2_extract_latency` 带 N 就是这个。两条快照靠 `turn_seq` 配对；`turn_id` 取 output 时的值（已递增），拿它去对账本事件。**顺带的结论：当轮护栏对当轮回复无效**——这是 ② 要修的。

## 六、落地时坐实的两件事（已写进审查报告 §4.1）

1. **全量回归一直跑在 legacy 入口上**：`web/lib/inquiry-v2/python_bridge/driver.py:43` import 时 `setdefault('VOICE_TURN_ENGINE','legacy')`，`test_prompt_preview_parity.py` 模块级导入它 → 整个测试进程被钉在 legacy。**已修**（`2c772ad`）：泄漏删掉，`llm_node_legacy` 整个删除，回合入口只剩一个，`llm_node` 的测试第一次真的跑在线上入口上。
2. **`llm_node_unified` 没有编排器时崩**（`begin_turn(None)`），被上面那条掩盖。**已修**；顺带修了无编排器会话里复读守卫永远不消费的问题。

## 八、第二步：白盒扩到文字侧 + 用真实台词回放（`222b490`）

文字侧（演练 / 模拟通话 / 评测）以前一条「主脑收到了什么」都不记。现在与真机走同一对事件、同一条回放命令；模拟通话每通落 `trace-*.json`；
三通真机电话里对方的原话存成台词本，可以用线上同款模型逐轮回放。

| 指标 | 改前 | 改后 |
|---|---|---|
| 记录「主脑这轮实际收到了什么」的入口 | 真机 1 处 | 真机 + 文字侧 2 处，经 `PhoneSessionCore.trace_hook` 发同一对事件 |
| 复读重生成的第二次调用 | 文字侧静默替换，看不到被丢弃的那句 | 单独一张卡，`final=false` 标明「被复读守卫丢弃」 |
| 固定句 / 跳过轮（文字侧） | 无记录 | 也留卡：为什么这轮没走主脑 |
| 模拟通话每通产出 | 逐字稿 + calls.json + 汇总 | 多一份 `trace-*.json`，`inspect_call_trace.py --events-file` 一条命令回放 |
| 回放真机电话里对方的原话 | 做不到（AI 供应商人设写死工作站） | `--script-file` + `scripts/sim-scripts/` 三份台词本；`--supplier-name` 绑真实供应商 |
| 文字侧主脑历史里的 `<r>隐藏判读</r>` | 留着（真机剥掉），复读判定被稀释到 0.727 | 出口剥掉（1.0 能触发），逐字稿干净 |
| 开场白渲染 | 真机与文字侧各一份，文字侧不认 `{supplier_short}` | 一份 `prompt_builder.render_opening_template` |
| 并发模式「记账耗时」 | 量的是回合总时长（恒 ≥ 主脑用时） | 记账任务自己量 |
| Python 回归 | Ran 670, OK (skipped=5) | **Ran 678, OK (skipped=5)**（+8：文字侧快照 ×5、模拟通话 ×2、共用夹具 ×1） |
| 网页测试 | # tests 48 / pass 48 | **# tests 49 / pass 49** |
| lint / build | — | 0 errors（3 条既有 warning）；构建成功，standalone 静态资源已同步 |

```
services/
  ledger/phone_agent/session_core.py      +10  trace_hook / turn_trace / 计数器
  conversation/context.py                +124  文字侧快照：emit_text_turn_context / record_text_turn_output / flush_text_turn_outputs / emit_text_canned_turn
  conversation/turn.py                   +32  run_turn 写决策留痕、轮末发 output；记账自己计时
  conversation/text_sim.py               +14  主脑出口：发 context 快照、剥 <r>、记原话
  conversation/simulated_call.py         +57  ScriptedSupplier / load_script / 每通落 trace
  conversation/archive.py                +35  拼装与渲染认得文字侧卡（goal_after、final=false、固定句）
  conversation/prompt_builder.py         +21  render_opening_template（真机与文字侧共用）
  conversation/call_loop.py              -21  render_opening 改为委托
  agent/agent.py                         ±9   开场白改调共用函数
scripts/
  sim_call.py                            +22  --script-file / --supplier-name
  sim-scripts/                           新增  三通真机电话的对方原话（显控张 / 显控付 / 合信总机）
web/
  lib/inquiry-v2/call-archive.ts         +15  buildTurnTrace 同步新规则
  app/consult-v2/calls/page.tsx          +22  抽屉显示被丢弃的调用、文字侧账本结果
tests/
  inquiry/test_call_archive.py           +173  TextSideSnapshotTests ×5、夹具测试 ×1
  inquiry/test_simulated_call.py         +79   WhiteBoxTraceTests ×2
  inquiry/l1_scenarios/turn_trace_fixture.json  +47  文字侧 3 张卡
  web/tests/call-archive.test.mjs        +22
docs/
  ARCHITECTURE_INDEX.md / AGENTS.md        职责与计数同步
```

用这套尺子看到的问题与边界对照实验在 `whitebox-findings.md`。

## 九、没做 / 待拍板

- **没有推送、没有发布、没有打电话。** 真机验收（白名单 19221659824 一通 + `inspect_call_trace.py` 导出）需要先部署——发布会重启 Agent、掐断通话，等你决定时机。
- **D1–D5 已答**：D4（WIP 原样提交 `44ff437`）与 D5（删 legacy `2c772ad`）已做；D1/D2/D3 的落地范围按 `whitebox-findings.md` 第五节调整为 K1–K3，等拍板。
- 三通真实电话发生在白盒上线前，`inspect_call_trace.py` 对它们会提示「没有快照」；本轮是用它们的对方原话在文字侧重放得到的快照。
