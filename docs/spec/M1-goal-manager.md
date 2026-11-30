# M1 · Goal Manager 核心控制引擎可执行 SPEC（M1-goal-manager）

> 归属目录：`services/inquiry/goal_manager/`  
> 依赖模块：仅依赖 `services/inquiry/schemas/`（**零 LiveKit、零网络 IO、零 LLM 调用**）  
> 核心设计：**6 状态 + 多 Offer 隔离 + 确定性分层规则（Tier 0–4，无权重打分公式）**

---

## 1. 模块目标与边界

- **做什么**：
  1. 将 `CallTaskSpec` 实例化为多 Offer 隔离的目标账本（`GoalLedger`）；
  2. 确定性消费 `GoalEvent`，校验合法性、记录原话修正历史、执行依赖级联（`StateReducer`）；
  3. 按 **Tier 0–4 确定性硬规则** 计算下一步行动与推荐焦点 `focus_next`（`PrioritySelector`）；
  4. 判断通话是否满足进入 `Confirm`（复述核对）或 `Close`（结束）的条件（`CompletionChecker`）；
  5. 输出极简中文账本快照，供 Agent B 注入 `llm_node`（`ContextSnapshot`）。
- **不做什么**：不调大模型、不生成口语回复、不控制网络或音频。**所有方法必须是纯 Python 确定性函数，单测毫秒级跑完。**

---

## 2. 文件结构

```text
services/inquiry/goal_manager/
├── __init__.py
├── ledger.py         # GoalInstance / GoalLedger（初始化、多 Offer 槽位、动态新增替代 Offer）
├── reducer.py        # StateReducer（消费 GoalEvent、原话留痕、字段修正、依赖级联）
├── selector.py       # Tier 0–4 PrioritySelector（计算 NextAction 与 focus_next）
├── completion.py     # CompletionChecker（判断 Confirm / Close / HardStop）
└── snapshot.py       # 渲染给 Agent B 的极简进度提示文本（防止 Prompt 膨胀）
```

---

## 3. 数据结构与状态转移规则

### 3.1 `GoalInstance`（单条目标实例）

每个目标由唯一键 `key = f"{offer_id}:{field_id}"`（或 `offer_term` 级为 `f"{offer_id}:{field_id}:{dimension_key}"`）索引：

```python
class GoalInstance(BaseModel):
    key: str
    offer_id: str                  # "supplier" | "low_4070" | "high_4090" | "alt_1"
    field_id: str
    label: str
    priority: FieldPriority
    order: int
    depends_on: list[str] = Field(default_factory=list)
    dimension_key: str | None = None
    status: GoalStatus = GoalStatus.PENDING
    value: Any = None
    unit: str | None = None
    missing_detail: str | None = None
    evidence_history: list[dict[str, Any]] = Field(default_factory=list)  # [{turn_id, value, evidence, status}]
    ask_count: int = 0             # 已被作为 focus_next 推送的次数（防死循环追问）
```

### 3.2 `StateReducer.apply(ledger, event)` 确定性转移表

| 事件类型 | 校验规则 | 账本状态变更 | 级联副作用 |
|---|---|---|---|
| `FIELD_OBSERVED` | 目标键存在且 `evidence` 非空 | `status = ANSWERED`，写入 `value`/`unit`，清空 `missing_detail`，追加 `evidence_history`；更新 `ledger.active_offer_id = event.offer_id` | 若 `field_id == "rental_available"` 且 `value is False`，触发 `NOT_MATCHED` 级联 |
| `FIELD_PARTIAL` | 目标键存在且 `evidence` 非空 | 若原状态非 `ANSWERED`，置 `status = PARTIAL`，更新 `value` 与 `missing_detail`，追加 `evidence_history`；更新 `active_offer_id` | 无（Tier 2 下轮优先追问 `missing_detail`） |
| `FIELD_DEFERRED` | 目标键存在 | `status = DEFERRED`，记录 `missing_detail`（如“需查库房下午回复”），追加 `evidence_history` | **不再追问此项**，自动计入待跟进列表 |
| `OFFER_ADDED` | `alt_label` 非空且允许替代方案 | 在账本中动态创建 `alt_<N>` 槽位，仅实例化核心报价字段（`stock_status`, `rental_price`, `delivery_time`），**不混入原 Offer** | 将 `active_offer_id` 设为 `alt_<N>`（允许有限了解后回到主目标） |
| `NOT_MATCHED` | `evidence` 非空 | `ledger.business_match = "not_matched"`，`rental_available = ANSWERED (False)` | **级联作废**：所有 `depends_on` 包含 `rental_available` 且当前为 `PENDING` 的目标全部置 `NOT_APPLICABLE` |
| `CALL_REJECTED` | `evidence` 非空 | `ledger.rejected = True`，`ledger.hangup_reason = SUPPLIER_REJECTED`（错号则为 `WRONG_NUMBER`） | 立即触发 **Tier 0 硬中断** |

> **关键防呆规则**：
> 1. **负面答案不是没问到**：例如供应商说“4090 没有现货”，`stock_status` 应标记为 `ANSWERED`（`value="out_of_stock"`），而不是 `PENDING`。
> 2. **防重复纠缠**：同一目标若 `status == PARTIAL` 且 `ask_count >= 2` 仍未拿到完整值，自动降级为 `DEFERRED`（记录为待确认），防止 AI 卡死在一个问题上惹怒对方。
> 3. **字段修正留痕**：先报 `800`（`PARTIAL`，缺含税），后报 `904` 含税（`ANSWERED`），`evidence_history` 同时保留两条原话，当前有效值为 `904`。

---

## 4. Tier 0–4 确定性下一目标选择器（`selector.py`）

输出对象 `NextDirective`：
```python
class CallPhase(StrEnum):
    ESTABLISH = "establish"
    QUALIFY = "qualify"
    EXPLORE = "explore"
    CONFIRM = "confirm"
    CLOSE = "close"

class NextDirective(BaseModel):
    tier: int                         # 0 | 1 | 2 | 3 | 4
    phase: CallPhase
    action: Literal["hard_hangup", "wrapup_close", "confirm_summary", "ask_goal"]
    focus_goal: GoalInstance | None = None
    reason: str
```

### 精确执行逻辑（严格按 Tier 0 → Tier 4 短路返回，零权重公式）

```python
def select_next(ledger: GoalLedger, remaining_seconds: float | None = None) -> NextDirective:
    # Tier 0：硬中断（拒绝 / 错号 / 业务不匹配 / 到达时长收尾缓冲）
    if ledger.rejected:
        return NextDirective(tier=0, phase=CallPhase.CLOSE, action="hard_hangup", reason="supplier_rejected_or_wrong_number")
    if ledger.business_match == "not_matched":
        return NextDirective(tier=0, phase=CallPhase.CLOSE, action="wrapup_close", reason="supplier_not_matched")
    if remaining_seconds is not None and remaining_seconds <= ledger.closing_buffer_seconds:
        return NextDirective(tier=0, phase=CallPhase.CLOSE, action="wrapup_close", reason="time_limit_buffer_reached")

    # Tier 1：资格前置（supplier 级 required 目标未解决前，绝不进入报价细节）
    supplier_blockers = ledger.unresolved_goals(scope="supplier", priority=FieldPriority.REQUIRED)
    if supplier_blockers:
        return NextDirective(tier=1, phase=CallPhase.QUALIFY, action="ask_goal",
                             focus_goal=supplier_blockers[0], reason="qualify_supplier_first")

    # Tier 2：当前话题就近补齐（自然实现语境衔接，无需权重公式）
    # 优先补齐 active_offer_id 下的 PARTIAL 目标，其次该 Offer 下的 PENDING+REQUIRED 目标
    if ledger.active_offer_id and ledger.active_offer_id != "supplier":
        active_partials = ledger.goals_for_offer(ledger.active_offer_id, statuses=[GoalStatus.PARTIAL])
        if active_partials:
            return NextDirective(tier=2, phase=CallPhase.EXPLORE, action="ask_goal",
                                 focus_goal=active_partials[0], reason="complete_partial_in_active_offer")
        active_required = ledger.goals_for_offer(ledger.active_offer_id, statuses=[GoalStatus.PENDING], priority=FieldPriority.REQUIRED)
        if active_required:
            return NextDirective(tier=2, phase=CallPhase.EXPLORE, action="ask_goal",
                                 focus_goal=active_required[0], reason="stay_on_active_offer_required")

    # Tier 3：按 Schema 声明的固定顺位（order 升序）切到下一个未完成目标
    # 先所有主 Offer 的 REQUIRED（含 PARTIAL），再 PREFERRED
    next_req = ledger.next_unresolved(priority=FieldPriority.REQUIRED, include_alternatives=False)
    if next_req:
        return NextDirective(tier=3, phase=CallPhase.EXPLORE, action="ask_goal",
                             focus_goal=next_req, reason="next_required_goal_in_order")

    next_pref = ledger.next_unresolved(priority=FieldPriority.PREFERRED, include_alternatives=False)
    if next_pref and (remaining_seconds is None or remaining_seconds > ledger.closing_buffer_seconds + 45):
        return NextDirective(tier=3, phase=CallPhase.EXPLORE, action="ask_goal",
                             focus_goal=next_pref, reason="next_preferred_goal")

    # Tier 4：全部核心目标已解决（ANSWERED / DEFERRED / DECLINED / NOT_APPLICABLE）
    if not ledger.summary_confirmed:
        return NextDirective(tier=4, phase=CallPhase.CONFIRM, action="confirm_summary",
                             reason="all_core_goals_resolved_confirm_numbers")
    return NextDirective(tier=4, phase=CallPhase.CLOSE, action="wrapup_close",
                         reason="summary_confirmed_ready_to_close")
```

---

## 5. 给 Agent B 的极简快照格式（`snapshot.py`）

为了保护 1.2~1.5s 实时延迟，每次注回 `llm_node` 的进度文本严格控制在 **≤ 350 字**：

```text
【后台目标进度（仅供内部衔接，严禁朗读括号与字段名）】
阶段：EXPLORE（已获取 5/14 项）
已拿到：
- 实体租赁：可以
- 低配4070 现货：有1台现货
- 低配4070 半年租：800元/月（待确认是否含税）
待跟进（勿重复追问）：
- 高配4090 交付：需查库房下午回复
替代方案（已单列）：
- RTX 5080：有现货，一年1500/月
本轮建议焦点：确认低配4070半年租800元是否含税、能开什么票。
```

---

## 6. M1 必须通过的单元测试矩阵（`tests/inquiry/test_goal_manager.py`）

以下 **10 组核心用例**（对应 25+ 断言）必须全部 0 Token、毫秒级通过：

| 用例编号 | Given（初始状态） | When（触发事件/条件） | Then（必须满足的确定性断言） |
|---|---|---|---|
| **GM-01** | 工作站租赁初始账本 | 尚未确认 `rental_available` | `select_next()` 命中 **Tier 1**，`focus_goal.field_id == "rental_available"` |
| **GM-02** | 初始账本 | 收到 `NOT_MATCHED`（“我们只卖不租”） | `business_match == "not_matched"`，所有依赖 `rental_available` 的价格/库存字段自动变 `NOT_APPLICABLE`，`select_next()` 命中 **Tier 0 `wrapup_close`** |
| **GM-03** | `rental_available=True` | 供应商一句乱序抢答同时吐出 3 条 `FIELD_OBSERVED`（4070现货+半年800+一年700） | 3 个目标一次性核销为 `ANSWERED`，`select_next()` 不再重复问这 3 项 |
| **GM-04** | 正在聊 `low_4070` | 收到 `FIELD_PARTIAL`（半年 800，缺含税） | `select_next()` 命中 **Tier 2**，紧接着追问 `low_4070` 的含税情况，不跳去问 4090 |
| **GM-05** | 4070 半年租已 `PARTIAL`（800未税） | 收到 `FIELD_OBSERVED`（含税 904） | 当前 `value == 904`，`status == ANSWERED`，`evidence_history` 长度为 2 且保留两条原话 |
| **GM-06** | 4090 无货，对方提 5080 | 收到 `FIELD_OBSERVED(4090无货)` + `OFFER_ADDED(alt_1="RTX 5080")` | `4090.stock_status == ANSWERED("out_of_stock")`，账本新增独立 `alt_1` 槽位，绝不污染 `high_4090` |
| **GM-07** | 4090 交付需查库房 | 收到 `FIELD_DEFERRED`（“下午查完回你”） | `status == DEFERRED`，`select_next()` 自动跳过 4090 交付，切到下一未完成目标，且写入 `unresolved_goals` |
| **GM-08** | 某字段 `PARTIAL` 追问 2 次仍未完整 | `ask_count == 2` | 自动降级为 `DEFERRED`，防止死循环纠缠 |
| **GM-09** | 任意进行中通话 | `remaining_seconds == 35`（≤ 40s 缓冲）或收到 `CALL_REJECTED` | 命中 **Tier 0**，分别返回 `wrapup_close` / `hard_hangup` |
| **GM-10** | 所有 `REQUIRED` 均已 `ANSWERED/DEFERRED` | `summary_confirmed == False` → 再置 `True` | 先命中 **Tier 4 `confirm_summary`**，确认后命中 **Tier 4 `wrapup_close`** |
