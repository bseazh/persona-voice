# Plan: 上下文收敛——纸条只写事实和规则

Status: accepted（提出人 2026-12-22「直接按照 6 条建议来修改」）· Date: 2026-12-22
方案依据：`spec.md`；证据：`docs/reports/2026-12-22-full-chain-audit/whitebox-findings.md`

## Baseline
`feat/whitebox-dialogue@d2fa020`（2026-12-22 19:19 只读核对）。基线数字：回归 678 / 网页 49 / 30 题 30/30（12-16 基线）/ 回放对照表（whitebox-findings 第四节 A 行）。

## Files that change
| 状态 | 文件 | 动作 | 为什么 |
|---|---|---|---|
| existing | `services/task/schemas/prompt_config.py` | 加 guidelines 校验器 | K2 |
| existing | `services/task/profiles/plc_replacement.json`、`workstation_rental_dual.json` | 准则去台词、objective 去顺序、followup_eta 清空 | K1 |
| existing | `services/conversation/turn_mode.py` | 删语义正则与两段模板；预算精简 | K3/K5 |
| existing | `services/conversation/turn.py` | prepare 去分流；复读改下一轮注入；TurnOutcome.repeat_guard_next | K3/K6 |
| existing | `services/conversation/context.py` | 通话情况追加「问过什么」；system 消息注入并消费复读反例 | K4/K6 |
| existing | `services/ledger/goal_manager/ledger.py` + `phone_agent/session_core.py` | `last_event_turn` 记录账本记到第几句 | K4 |
| existing | `services/ledger/goal_manager/snapshot.py` | render_call_situation 去「还没聊到」加「记到第几句」 | K4 |
| existing | `services/conversation/archive.py`、`web/app/consult-v2/calls/page.tsx` | 分流兜底文案改「按上下文推进」 | 展示 |
| existing | `tests/inquiry/test_turn_mode.py`、`test_brain_led_dialogue.py`、`test_call_archive.py`、`test_turn_equivalence.py`(+golden) | 改断言 / 重录 | 行为变了 |
| existing | `AGENTS.md`、`docs/ARCHITECTURE_INDEX.md` | 计数与职责同步 | 约定 |

## Order of work
1. 校验器 + 两份档案（先改数据：台词清掉后，代码删除才不丢行为）。
2. turn_mode 删路由、预算精简 → turn/context/ledger/snapshot 跟上（最险一步：prepare 是真机与文字共用，全量回归 + golden 重录盯住）。
3. 复读守卫换管道；改四处测试；`TURN_EQUIV_RECORD=1` 重录并逐条过 diff。
4. 30 题；网页文案 + tests/lint/build/standalone。
5. 三份台词本 ×2 通回放出对照表；`report.md` 前后对比；计数同步。

## Risks and mitigations
| 风险 | 缓解 |
|---|---|
| golden 变化里混进非预期行为 | 重录后 `git diff` 逐条过目，只允许三类变化（模板行消失 / 问过行新增 / 反例移一轮） |
| 删正则后对方短反问没人接 | 静态头两条规则（先回应对方）+ E 变体已验证主脑会答；回放表盯「正面回答」列 |
| 动态编译出的准则带台词导致编译失败 | 校验器报错信息写清「只写规则」；30 题与回归兜底 |

## Explicitly out of scope
见 spec「Out of scope」。不推送、不发布、不打电话。
