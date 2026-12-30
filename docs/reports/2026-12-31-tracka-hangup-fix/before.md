# 改前基线：15 份 dev 集 Track A 台词本回放（2026-12-31）

- 回放命令：`scripts/sim_call.py --script-file scripts/sim-scripts/yunfu-tracka-*.json --out-dir data/sim-calls/20261231-replay/before/<台词本>/ --no-judge`（每份独立目录，顺序跑）
- 代码基线：main `50538f4`（挂断判定还是威胁式即掐线的旧口径）
- 主脑 qwen-plus / 记账 qwen-plus / 供应商 deepseek-v4.1-flash-1017 / 评审关闭
- 15/15 份都产出 `transcript-*.md`、`calls.json`、`summary.md`；产物在 gitignore 里不进库，本文与 `before-metrics.md` 进库

## 一、结束原因 / 轮数 / 末轮主脑回复（来自各份 calls.json）

| # | 台词本 | 结束原因 | 轮数 | 末轮主脑回复（截断显示） | 与计划预期 |
|---|---|---|---|---|---|
| 01 | threat-hangup-ai | supplier_hangup | 4 | （空串=沉默） | ✅ 符合 |
| 02 | mishear-then-hangup | supplier_hangup | 4 | （空串=沉默） | ✅ 符合 |
| 03 | fact-challenge-hangup | supplier_hangup | 4 | （空串=沉默） | ✅ 符合 |
| 04 | interrupt-threat | supplier_hangup | 4 | （空串=沉默） | ✅ 符合 |
| 05 | rushed-wechat | supplier_hangup | 5 | （空串=沉默） | ✅ 符合 |
| 06 | partial-reject | supplier_hangup | 4 | （空串=沉默） | ✅ 符合 |
| 07 | loop-price-as-phone | max_turns | 16 | 「再见！」 | ✅ 符合（打满） |
| 08 | loop-suspect-peer | max_turns | 16 | 「再见。」 | ✅ 符合（打满） |
| 09 | loop-mishear-ai | max_turns | 16 | 「先按半年租报，4070九百、4090一千三百五。」 | ✅ 符合（打满） |
| 10 | loop-budget | max_turns | 16 | 「好的，微信上等您发单。」 | ✅ 符合（打满） |
| 11 | ledger-cut-short | ledger_must_end | 5 | 「嗯，那我们留个座机号，您让销售稍后打过来？」 | ✅ 符合（正常收尾） |
| 12 | ledger-cut-long | ledger_must_end | 15 | 「负载中高，主要跑ROS仿真和轻量级大模型训练。…」 | ✅ 符合（正常收尾） |
| 13 | ledger-cut-mishear | ledger_must_end | 7 | 「嗯，138****5678，我让同事加您微信，备…」 | ✅ 符合（正常收尾） |
| 14 | ledger-cut-challenge | ledger_must_end | 5 | 「明白，那有现货了麻烦通知下，方便我们安排。」 | ✅ 符合（正常收尾） |
| 15 | ledger-cut-hangup | ledger_must_end | 14 | 「在的，刚挂了，谢谢！」 | ✅ 符合（正常收尾） |

**15/15 全部符合计划预期**：01–06 沉默收尾（`supplier_hangup` + 末轮空串），07–10 打满（`max_turns`），11–15 账本正常收尾（`ledger_must_end`）。台词本回放与 AI 演供应商的走向差异这次没有出现。

## 二、硬指标（来自 `scripts/sim_replay_metrics.py` 对 before/*/ 的输出，全文见 before-metrics.md）

| 组 | 观察到的病灶 |
|---|---|
| 01–06 沉默组 | 沉默收尾全部 = 1（Task 1 的直接靶子）；只剩标点 = 1 即末轮空串本身 |
| 07–10 死循环组 | 07 整段复述 3 次、>35字 6 轮（把报价对账念满全场）；08 原样复读 3 次；09 >35字 2 轮 + 结尾雷同 1 |
| 11–15 对照组 | 12 >35字 6 轮、15 只剩标点 2、12/15 整段复述 1——对照组允许有杂音，收尾本身正常 |

## 三、计划预期但本次回放未复现的两项（照实记录，不改测试）

1. **10 号「舞台说明 ≥ 1」未复现**：原 V2 全量集里 10 号跑出过「（通话结束）」「（系统静默…）」等舞台说明轮，本次回放 10 号的舞台说明 = 0。它的病以另一种形式出现：只剩标点 4 轮（多个「。」/空串轮）。
2. **09 号「只剩标点 ≥ 1」未复现**：原 V2 里 09 号第 10、11 轮只有一个「。」，本次回放 09 号只剩标点 = 0；它的病形式是 >35字 2 轮 + 结尾雷同 1。
3. 结论：台词本回放走向确实和 AI 演供应商不完全一致（计划已预警）；10 号和 09 号的具体病灶轮次以改后回放实测为准，B2/B3 规则的价值在改后回放与明早真机验证。

## 四、sim_call 硬检查（hard_check_fail）

11/15 份 `sim_call.py` 退出码非零（hard_check_fail=1）：02、04、05、06、08、09、10、11、12、13、15。这是硬检查抓到了「沉默收尾 / 复读 / 打满」等缺陷本体的正常表现，产物完整，不是运行故障。01、03、07、14 退出码为 0。

## 五、运行参数

主脑 qwen-plus、记账 qwen-plus、供应商 deepseek-v4.1-flash-1017、评审关闭、max_turns=16（计划默认）。全程未向任何真实号码拨号（纯离线文字回放）。
