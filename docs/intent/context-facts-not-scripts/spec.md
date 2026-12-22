# Spec: 上下文收敛——纸条只写事实和规则

需求来源：`intent.md`（提出人 2026-12-22「直接按照 6 条建议来修改」）· Status: accepted · Date: 2026-12-22

## 两分钟评审
- **目标**：把白盒定位的「念台词 / 翻来覆去 / 不接话 / 假承诺」四个病灶按 6 条建议一次收口；改的是喂给主脑的纸条，不是再叠一层补丁。
- **代表场景**：S1 对方问「哪里？」→ 直答身份后停住，不再逐字念档案句；S2 连续问「有没有替代」→ 主脑看得到自己问过几次，不换个说法再问；S3 问「是不是机器人」→ 如实简短答，不念模板也不沉默；S4 对方要加微信 → 说不出口的「5分钟内」消失。
- **已确认方向**（提出人已答）：6 条建议全做；复读守卫取「文字侧改成下一轮注入」；禁词追踪删除只留公司名/型号一次；「5分钟内」按真实情况改（系统没人去加 → 不承诺具体时效）。

## Requirements（对应 6 条建议）
- **K1 改数据·档案去台词**：`plc_replacement.json` 6 条 always 准则的 `do` 改成不带整句引语的规则；`objective` 去掉「先确认…再依次确认…最后约加微信」的固定顺序；`buyer_facts.followup_eta` 清空（不再承诺 5 分钟）。`workstation_rental_dual.json` 3 条带整句引语的准则同步改写。
- **K2 档案校验**：`PromptConfig.guidelines` 加接口级校验——`when`/`do` 里出现「…」≥8 字整句直接报错（覆盖档案加载、控制台保存、动态编译所有路径）。
- **K3 删语义正则**：删 `turn_mode.py` 的 `classify_turn_mode`、7 条正则、`respond_only_message`、`wechat_handoff_message`、`TurnMode/TurnModeDecision`；`prepare_brain_led_messages` 不再按语义换模板，只留状态准则（interrupted/silent/thinking/time_low）+ 事实 + 预算。静态头两条规则落在档案准则里（identity_first/honest_ai_identity 已覆盖）。
- **K4 【通话情况】只报事实**：`render_call_situation` 删「还没聊到」行，加「账本记到第 N 句」（`GoalLedger.last_event_turn`，由 `extract_and_reduce` 更新）；`render_situation_message` 追加一行「你已问过的问题（按先后）…问过而对方还没答的，不要换个说法再问」（bigram 聚类，与对照实验变体 E 同款措辞）。
- **K5 预算精简**：`DialogueBudget` 只留公司名/型号全称「整通只说一次」；删逐轮禁词（phrase_counts）与句首禁词（last_opener）。
- **K6 复读守卫统一**：文字侧删当场重生成；`detect_verbatim_repeat` 命中后把 `repeat_guard_text` 写进 `core.call_state.repeat_guard`，下一轮由 `build_turn_system_messages` 注入并消费一次——与真机同机制同字段。白盒 output 快照带 `repeat_guard_next`。

## Out of scope
- IVR / 转接识别（线路层专项）；真机首句缓冲；web 工作台结构改动（只改一处兜底文案）；跨行业档案全面清洗（只清两份在用档案）。

## Acceptance
1. 全量回归 + 30 题不回退；golden 重录后 diff 逐条过目（变化只能是：话术模板行消失、新增问过问题行、复读轮反例移到下一轮）。
2. 接口级测试：校验器拒整句；预算只剩「提及一次」；通话情况无「还没聊到」、有问过行与记到第几句；文字侧复读轮不再第二次调主脑、下一轮注入反例。
3. 三份台词本 ×2 通回放对比表进 `report.md`：逐字台词 25→0、5分钟承诺→0、机器人正面回答、重复提问下降。
