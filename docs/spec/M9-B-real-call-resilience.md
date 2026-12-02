# Milestone 9-B · 真机实战韧性 SPEC（M9-B-real-call-resilience）

> 日期：2026-12-02 ｜ 前置：M9-A（`5dbe1c5`）工作站双档主链条 ｜ 评审结论：打真实供应商前还差 5 块底牌
> 用户已确认的口径（本 SPEC 即决定记录，实现与测试以此为准）。

## 已确认决定

| # | 决定 |
|---|---|
| D1 | 买方底牌卡 buyer_facts 固定 6 项：数量（低配 2 + 高配 1）/ 租期计划（先半年后一年）/ 到位时间（2 周内）/ 用途（机器人仿真与 AI 训练）/ 配置下限（低配 i7·i9 或至强 + 64G + 2T 固态；高配至强·线程撕裂者 + 128G + 4T 固态，可接受准新机）/ 交付开票（深圳南山 + 13% 专票）；可带备注 |
| D2 | 底牌卡默认值写入 workstation_rental_dual.json；constraints.quantity=3（低配2+高配1），不再写 1 |
| D3 | 反问应答铁律：只能按底牌卡回答；卡上没有的一律「这个我确认后回您」；严禁编造；严禁主动透露预算/其他家报价（红线沿用） |
| D4 | 必问项按话题合并为 5 组（qualify/stock/rent/delivery/after_sales），一句话两档一起问；ask_mode="topic_grouped"（默认 per_offer，其他行业零影响）；押金/含税/运费/管理费不设必问，靠 M7 SUB_GOAL_SPAWNED 追问 |
| D5 | 目标通话 2~3 分钟：供应商一次报完两档时 ≤8 轮 Agent 发言完成 5 组（离线 L1 剧本测试锁定） |
| D6 | 开场口径：不主动提 AI；被直接问「是不是机器人/AI」必须如实答「我是觅拓的 AI 采购助手，帮同事先收集报价，后续由同事跟您对接」，严禁否认 |
| D7 | 真机 4 意外固定应对：前台转销售（转不了要电话/微信后礼貌挂断）、「我问下仓库回头打给你」（先争取大概区间 + 确认回电时间）、「只卖不租」（问一句合作方后收尾）、「只肯微信发报价」（争取大概区间，标待书面报价） |
| D8 | CallResult.call_outcome ∈ completed / pending_callback / pending_written_quote / not_matched / contact_only，附 callback_time / sales_contact / referral；v2_call_result 仍 <20KB |
| D9 | 待回电 / 待书面报价供应商不参与 60/40 排名，但列在表里；结单区、导出报告、飞书写入均带结果状态 |
| D10 | 演练答词卡新增 3 套剧本：反问型 / 前台转接型 / 只肯微信型，每套 5~7 句台词并标注预期 AI 表现 |

## 数据契约增量（全部向后兼容，带默认值）

- `BuyerFacts`（新）：quantity / rental_plan / need_by / usage / spec_floor / delivery_invoice（str）+ notes
- `InquiryTaskSpec.buyer_facts: BuyerFacts | None`；`CallTaskSpec.buyer_facts`（from_inquiry_task 透传；internal_budget/scoring 照旧物理剥离）
- `FieldSpec.topic_group: str | None`；`GoalInstance.topic_group`（ledger 建账时透传）
- `InquiryTaskSpec.ask_mode` / `CallTaskSpec.ask_mode` / `GoalLedger.ask_mode`：per_offer（默认）| topic_grouped
- `GoalEventType` += CALLBACK_PROMISED / CONTACT_PROVIDED（reducer 落 ledger 结果字段，不建目标）
- `GoalLedger` += callback_promised / contact_provided / written_quote_offered / callback_time / sales_contact / referral
- `CallResult` += call_outcome / callback_time / sales_contact / referral
- `NextDirective` += group_goals（topic_grouped 时带出该组全部未答目标）

## topic_grouped 选择器语义

组序按 profile 字段 order 的 topic_group 首次出现序：qualify → stock → rent → delivery → after_sales；动态追问（topic_group=None 且 is_dynamic）作为最高优先伪组插入（不破坏 M7 语义）；组内只带未答目标（某档已答只补问另一档）；全部必问组完成 → 走原 Tier3 preferred / Tier4 confirm。

## 验收测试映射

| 决定 | 测试 |
|---|---|
| D1/D3 | buyer_facts 进 system prompt；「确认后回您」「严禁编造」规则存在；卡外问题不编造 |
| D4 | selector：grouped 两档一起问 / 只补问缺档 / per_offer 回归不变（现有 selector 测试不动） |
| D5 | 离线 L1 剧本：一次报完两档 ≤8 轮 Agent 发言 |
| D6 | prompt 含身份如实应答句 + 「严禁否认自己是 AI」 |
| D7/D8 | CALLBACK_PROMISED / CONTACT_PROVIDED → call_outcome 映射（含 v2_call_result <20KB 回归） |
| D9 | compare：pending_* 行保留但不打分（状态标签）；导出报告带状态 |
| D10 | buildRehearsalScripts 生成 3 套剧本，每套 5~7 句 + 预期表现 |
