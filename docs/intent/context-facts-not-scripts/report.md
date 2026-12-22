# report · 上下文收敛六条落地 · 2026-12-22

> 提出人拍板：「直接按照 6 条建议来修改」（intent/spec/plan 同目录）。
> 尺子：三份真机电话对方原话台词本（`scripts/sim-scripts/`）× 2 通 × 线上同款模型 `deepseek-v4.1-flash-1214`；白盒 trace 逐轮统计。改前数据取自 `docs/reports/2026-12-22-full-chain-audit/whitebox-findings.md`（A 现状）。

## 一、前后对比（数字只来自命令输出）

| 指标（6 通合计） | 改前 | 改后 | 说明 |
|---|---|---|---|
| 逐字念出台词的句子 | **24** | **0** | 台词原来写在档案 / turn_mode / buyer_facts 三处 |
| 「5分钟内同事加微信」假承诺 | 5 | **0** | 系统没人去加，不再承诺具体时效 |
| 主脑收到「还没聊到」清单 | 32/56 轮 | **0** | 【通话情况】只报事实 |
| 主脑收到「你已问过什么、几次」 | 0 | **52/52 轮** | K4 新增，第一年主脑看得到自己问过什么 |
| 主脑收到「账本记到第 N 句」 | 0 | 42/52 轮 | 有记到才报 |
| 问「有没有 / 哪款替代」 | 16 | 14 | 变体更自然（逐字复读由守卫管线管） |
| 反问对方身份 | 5 | 3 | 「问过没答不要再问」可见后收敛 |
| 被问「是不是机器人」正面回答 | 2/2 通（念模板） | 2/2 通（自己的话：「我是帮同事先做电话初筛的语音助手，不是真人」） | 靠档案规则，不再靠模板 |

改后逐字稿（显控张经理剧本，第 4–7 轮）：机器人问题如实答 → 对方两次催微信 → 主脑核对手机号同微信、说明主叫号登不了微信、同事用工作微信加、备注「觅拓PLC选型」→ 记下对方号码后单句道别。无一句念档案。

## 二、六条分别落在哪（文件树）

```
services/task/schemas/prompt_config.py        +18  K2 校验器：guidelines 的 when/do 出现「…」≥8 字整句直接报错
services/task/profiles/plc_replacement.json        K1 准则去整句台词、objective 删固定顺序、followup_eta 清空、加微信准则写「核对手机号」
services/task/profiles/workstation_rental_dual.json K1 三条整句改写；静态头 1221→1184 字（预算 ≤1200）
services/conversation/turn_mode.py            -212 K3/K5 删 classify_turn_mode、7 条正则、两段模板、逐轮禁词与句首禁词；只留提及预算
services/conversation/turn.py                 ±40  K3 prepare 只留状态准则；K6 复读改下一轮注入（_record_repeat_guard）
services/conversation/context.py              ±45  K4 「你已问过什么」行；K6 反例注入并消费一次；账本空白时报「还没记到内容」
services/ledger/goal_manager/ledger.py         +4  last_event_turn
services/ledger/goal_manager/snapshot.py       ±10 K4 删「还没聊到」、加「账本记到第 N 句」
services/ledger/phone_agent/session_core.py    +2  extract 后更新 last_event_turn
services/conversation/archive.py                ±2  兜底文案「按上下文推进」
web/app/consult-v2/calls/page.tsx               ±1  同上
tests/inquiry/test_turn_mode.py               重写  预算形状 / 校验器 / 档案内容 / 事实口径 ×10
tests/inquiry/{test_brain_led_dialogue,test_call_archive,test_conversation_turn}.py  改断言
tests/inquiry/l1_scenarios/turn_equivalence_golden.json  重录（diff 逐条过目：模板行消失 / 问过行新增 / 反例移下一轮，无其他变化）
docs/ARCHITECTURE_INDEX.md · AGENTS.md · docs/intent/README.md                          职责与计数
```

## 三、验收（命令输出）

- 全量 Python 回归：`Ran 683 tests / OK (skipped=5)`（改前 678）
- 30 题难场景：`EVAL_DONE pass=30/30 ttft_p50=529.0ms`（中途曾 29/30：S19 期待「说明用手机号加」——把「核对手机号同微信」作为规则补进两份档案后恢复 30/30，不是加台词）
- 网页：`# tests 49 / pass 49`，lint 0 errors，构建成功，standalone 静态资源已同步
- 校验器：`PromptConfig` 对整句台词报错（测试断言「整句台词」）；两份在用档案加载通过
- golden 重录 diff 全部属于 spec 允许的三类，无其他行为变化

## 四、没做 / 待拍板
- 未推送、未发布、未拨真机电话；白名单真机验收（19221659824 + `inspect_call_trace.py` 导出）等部署时机。
- IVR / 转接识别（O6）线路层专项未动。
