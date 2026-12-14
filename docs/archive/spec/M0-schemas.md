# M0 · 通用业务协议层可执行 SPEC（M0-schemas）

> 归属目录：`services/inquiry/schemas/` 与 `services/inquiry/profiles/`  
> 依赖环境：Python 3.12 + `pydantic>=2.10`（`.venv-agent` 已安装 `pydantic 2.14.2`）  
> 权限规则：**全系统唯一契约，仅 Main 域可修改**；所有子模块与多 Worktree 只读引用。

---

## 1. 模块目标与边界

- **做什么**：定义贯穿 Agent A、Agent B、Goal Manager、通道层、核验比价、工作台与测试集的 7 个核心 Pydantic v2 数据模型，以及场景配置文件（Profile）规范。
- **不做什么**：不包含 LLM 调用、网络 IO、数据库持久化或业务逻辑计算。
- **通用性校验标准**：同一套 Schema 无需改代码，既能表达「工作站租赁」，也能表达「工业设备采购」与「企业服务询价」。

---

## 2. 目录与文件规划

```text
services/inquiry/
├── __init__.py
├── schemas/
│   ├── __init__.py          # 统一导出所有模型与枚举
│   ├── enums.py             # GoalStatus / GoalEventType / HangupReason / TransactionType / EvidenceLevel
│   ├── field_spec.py        # FieldSpec（字段即目标）
│   ├── inquiry_task.py      # SubjectSpec / ExecutionLimits / InquiryTaskSpec
│   ├── call_task.py         # SupplierRef / CallGuardrails / CallTaskSpec
│   ├── goal_event.py        # GoalEvent / GoalStateItem / OfferLedger
│   └── call_result.py       # OfferQuote / UnresolvedGoal / FollowupPlan / CallResult
└── profiles/
    ├── workstation_rental.json    # 首单验收场景：深圳实体塔式工作站租赁（低配4070 / 高配4090）
    └── equipment_purchase.json    # 跨场景验证用：工业设备采购（如 37kW 螺杆空压机）
```

---

## 3. 核心枚举定义（`enums.py`）

```python
from enum import StrEnum

class TransactionType(StrEnum):
    RENTAL = "rental"
    PURCHASE = "purchase"
    SERVICE = "service"
    CUSTOM_MANUFACTURING = "custom_manufacturing"

class FieldScope(StrEnum):
    SUPPLIER = "supplier"          # 供应商级（如：能否做实体租赁、联系人、回复渠道）
    OFFER = "offer"                # 报价对象级（如：4070现货、4090交付时间、售后条款）
    OFFER_TERM = "offer_term"      # 报价×维度级（如：4070×6个月月租、4070×12个月总价）

class FieldPriority(StrEnum):
    REQUIRED = "required"          # 核心必填：未解决前不主动结束通话
    PREFERRED = "preferred"        # 优先补充：时间允许时问，不阻塞收尾

class GoalStatus(StrEnum):
    """MVP 精简 6 状态，100% 覆盖真实通话且无歧义。"""
    PENDING = "pending"                  # 未问到
    PARTIAL = "partial"                  # 部分回答（如报了价但没说含不含税）
    ANSWERED = "answered"                # 已完整回答且有原话证据
    DEFERRED = "deferred"                # 对方要查库房/后续回复 → 停问，记待跟进
    NOT_APPLICABLE = "not_applicable"    # 前置条件不成立（如不租/无此档）→ 级联跳过
    DECLINED = "declined"                # 对方明确拒答或拒绝 → 停问

class GoalEventType(StrEnum):
    """后台语义提取器仅允许输出这 6 类有限事件。"""
    FIELD_OBSERVED = "FIELD_OBSERVED"    # 完整获取某字段值（必须带 evidence）
    FIELD_PARTIAL = "FIELD_PARTIAL"      # 获取部分信息（缺失子条件，如税费/起算日）
    FIELD_DEFERRED = "FIELD_DEFERRED"    # 对方表示需查询/稍后回复
    OFFER_ADDED = "OFFER_ADDED"          # 对方提出计划外替代方案（如推荐 5080）
    NOT_MATCHED = "NOT_MATCHED"          # 供应商业务不匹配（如纯云算力、仅售机）
    CALL_REJECTED = "CALL_REJECTED"      # 错号 / 明确拒绝 / 要求停止联系

class HangupReason(StrEnum):
    """借鉴 bolna 的代码级挂断分类，供 L1/L2/L3 统一归档。"""
    NORMAL_COMPLETION = "normal_completion"        # 核心目标全部解决并完成复述
    SUPPLIER_NOT_MATCHED = "supplier_not_matched"  # 业务不匹配（仅售机/云算力）
    SUPPLIER_REJECTED = "supplier_rejected"        # 对方拒绝或要求停呼
    WRONG_NUMBER = "wrong_number"                  # 错号 / 空号
    TIME_LIMIT_REACHED = "time_limit_reached"      # 到达 10 分钟硬上限强制收尾
    NO_ANSWER = "no_answer"                        # 无人接听
    VOICEMAIL = "voicemail"                        # 留言信箱
    USER_STOPPED = "user_stopped"                  # 人工暂停/停止
    TECHNICAL_ERROR = "technical_error"            # 线路或模型异常

class EvidenceLevel(StrEnum):
    WEB_REFERENCE = "web_reference"      # 网页公开参照
    PHONE_VERBAL = "phone_verbal"        # 电话口头报价
    WRITTEN_QUOTE = "written_quote"      # 正式书面报价单
```

---

## 4. 七大核心数据契约

### 4.1 `FieldSpec`（字段即目标）

```python
from typing import Any, Literal
from pydantic import BaseModel, Field

class FieldSpec(BaseModel):
    id: str = Field(..., description="字段唯一标识，如 monthly_rent, stock_status")
    label: str = Field(..., description="中文展示名，如 '含税月租'")
    scope: FieldScope
    priority: FieldPriority = FieldPriority.REQUIRED
    value_type: Literal["string", "number", "boolean", "duration", "currency", "list"] = "string"
    unit: str | None = None
    depends_on: list[str] = Field(default_factory=list, description="前置依赖字段 ID，如 ['rental_available']")
    dimensions: dict[str, list[Any]] = Field(default_factory=dict, description="仅 scope=offer_term 时有效，如 {'term_months': [6, 12]}")
    completion_hint: str = Field(default="", description="判定 answered 所需满足的口径，如 '需明确含税与否及币种'")
    question_hint: str = Field(default="", description="供 Agent B 参考的口语化问法提示")
    evidence_required: bool = True
    order: int = Field(default=100, description="Tier 3 顺序优先级，数值越小越优先")
```

### 4.2 `InquiryTaskSpec`（全局询价任务 · Agent A 产出）

```python
class SubjectSpec(BaseModel):
    id: str                         # 如 "low_4070", "high_4090"
    label: str                      # 如 "低配 · RTX 4070"
    requirements: dict[str, Any]    # 规格键值对（CPU/内存/显卡/硬盘/网卡/电源）
    reference_models: list[str] = Field(default_factory=list)

class ExecutionLimits(BaseModel):
    max_suppliers: int = 14
    max_attempts_per_supplier: int = 1
    max_call_seconds: int = 600
    closing_buffer_seconds: int = 40
    approval_required: bool = True

class InquiryTaskSpec(BaseModel):
    schema_version: str = "2.0"
    task_id: str
    task_revision: int = 1
    profile_id: str                 # 如 "workstation_rental"
    objective: str
    transaction_type: TransactionType
    buyer_identity: str = "深圳市觅拓机器人科技有限公司的智能询价助手"
    subjects: list[SubjectSpec]
    constraints: dict[str, Any] = Field(default_factory=dict)  # delivery_city, quantity, rental_terms, physical_equipment
    target_fields: list[FieldSpec]
    alternative_policy: Literal["ignore", "record_separately"] = "record_separately"
    execution_limits: ExecutionLimits = Field(default_factory=ExecutionLimits)
    # 敏感内部信息（预算、比价权重、底价）严禁下发给 CallTaskSpec
    internal_scoring: dict[str, float] = Field(default_factory=lambda: {"price_weight": 60.0, "delivery_weight": 40.0})
```

### 4.3 `CallTaskSpec`（单通电话任务 · Agent A → Agent B 委派）

> **安全边界硬约束**：`CallTaskSpec` 结构上**不包含** `internal_scoring`、内部预算或其他供应商报价，确保 Agent B 物理层面无法泄密。

```python
class SupplierRef(BaseModel):
    supplier_id: str
    name: str
    phone: str
    source_url: str | None = None
    notes: str | None = None        # 首通电话重点（如"有4070 Super挂牌机，需问128G定制"）

class CallGuardrails(BaseModel):
    allow_order_commitment: bool = False
    allow_payment_commitment: bool = False
    allow_budget_disclosure: bool = False
    allow_alternative_offers: bool = True
    confirm_critical_numbers: bool = True
    max_duration_seconds: int = 600
    closing_buffer_seconds: int = 40

class CallTaskSpec(BaseModel):
    call_task_id: str
    parent_task_id: str
    task_revision: int = 1
    buyer_identity: str
    objective: str
    supplier: SupplierRef
    subjects: list[SubjectSpec]
    constraints: dict[str, Any]
    target_fields: list[FieldSpec]
    guardrails: CallGuardrails = Field(default_factory=CallGuardrails)
```

### 4.4 `GoalEvent`（后台语义提取事件 · LLM → Goal Manager）

```python
class GoalEvent(BaseModel):
    event_type: GoalEventType
    turn_id: int
    speaker: Literal["supplier", "agent"] = "supplier"
    offer_id: str = "supplier"          # "supplier" | "low_4070" | "high_4090" | "alt_1"
    field_id: str | None = None         # 如 "monthly_rent"
    dimension_key: str | None = None    # 如 "term_months=6"（offer_term 级必填）
    value: Any = None
    unit: str | None = None
    missing_detail: str | None = None   # FIELD_PARTIAL 时说明缺什么（如"未说明是否含税"）
    alt_label: str | None = None        # OFFER_ADDED 时的替代方案名称（如"RTX 5080 整机"）
    evidence: str = Field(..., min_length=1, max_length=120, description="必须是对方原话片段，禁止空串")
```

### 4.5 `CallResult`（单通电话结构化结果 · Agent B/M6 → Agent A）

```python
class OfferQuote(BaseModel):
    offer_id: str                       # "low_4070" | "high_4090" | "alt_1"
    is_alternative: bool = False
    subject_label: str
    term_months: int | None = None
    actual_configuration: str | None = None
    config_diff: str | None = None
    monthly_rent: float | None = None
    total_tax_included: float | None = None
    mandatory_extra_fees: float = 0.0
    refundable_deposit: float | None = None
    tax_included: bool | None = None
    invoice_type: str | None = None
    payment_terms: str | None = None
    stock_status: str | None = None     # "in_stock" | "assemble" | "transfer" | "out_of_stock"
    stock_quantity: int | None = None
    lead_time_days: int | None = None   # 换算到深圳现场自然日数（当天到=0）
    earliest_ship_date: str | None = None
    earliest_arrival_date: str | None = None
    arrival_basis: str | None = None    # 起算条件（如"收到全款后工作日"）
    after_sales: str | None = None
    evidence_level: EvidenceLevel = EvidenceLevel.PHONE_VERBAL
    evidence_quotes: list[str] = Field(default_factory=list)

class UnresolvedGoal(BaseModel):
    offer_id: str
    field_id: str
    dimension_key: str | None = None
    status: GoalStatus                  # pending | partial | deferred | declined
    reason: str = ""

class CallResult(BaseModel):
    call_task_id: str
    parent_task_id: str
    supplier_id: str
    supplier_name: str
    channel: Literal["l1_text", "l2_web_voice", "l3_sip_phone"]
    business_match: Literal["matched", "not_matched", "unknown"]
    hangup_reason: HangupReason
    duration_seconds: float = 0.0
    turn_count: int = 0
    offers: list[OfferQuote] = Field(default_factory=list)
    unresolved_goals: list[UnresolvedGoal] = Field(default_factory=list)
    followup_required: bool = False
    followup_reason: str | None = None
    contact_person: str | None = None
    reply_channel: str | None = None
    transcript: list[dict[str, Any]] = Field(default_factory=list)
    cost_ledger: dict[str, float] = Field(default_factory=dict)  # 借鉴 phoneflow 六列成本账本预留
```

---

## 5. 首单业务 Profile 规范（`profiles/workstation_rental.json`）

必须完整覆盖 [工作站租赁询价Agent需求与首轮名单(1)(1).docx](../../Assets_/工作站租赁询价Agent需求与首轮名单(1)(1).docx) 的全部要素：

- **两个标准 Subject**：
  - `low_4070`：i9-14900K / 128GB (4×32GB DDR5-5600) / RTX 4070 12GB / 1TB M.2 + 4TB SATA HDD + 7.68TB 企业级 SATA SSD / 四口网卡 / 750W 电源（参考联想 P3 / 戴尔 3680）
  - `high_4090`：同上，显卡换 RTX 4090 24GB / 系统盘 2TB M.2 / 电源 1100W（1TB 高配单列差异）
- **核心字段顺序（`order` 决定 Tier 3 推进顺序）**：
  1. `rental_available`（`supplier`, `required`, `order=10`）：能否提供企业实体塔式工作站租赁（排除纯云算力、仅售机）
  2. `config_capability`（`offer`, `required`, `depends_on=["rental_available"]`, `order=20`）：能否配齐 128G + 三块盘 + 四口网卡，记录实际显卡/电源/网卡速率/系统差异
  3. `stock_status`（`offer`, `required`, `depends_on=["rental_available"]`, `order=30`）：当前有几台整机现货；需组装/调货则问缺哪项及备货天数
  4. `rental_price`（`offer_term`, `dimensions={"term_months": [6, 12]}`, `required`, `depends_on=["rental_available"]`, `order=40`）：月租、含税总租金、是否含税与开票类型、月付/一次付清差价
  5. `extra_fees_and_deposit`（`offer`, `required`, `depends_on=["rental_available"]`, `order=50`）：押金及退还条件、送装/运费/维保另收费用、设备成色、报价有效期、提前退租/续租规则
  6. `delivery_time`（`offer`, `required`, `depends_on=["rental_available"]`, `order=60`）：最早发货日、最早到深圳现场日、起算条件（工作日/自然日）
  7. `after_sales`（`offer`, `required`, `depends_on=["rental_available"]`, `order=70`）：原厂剩余保修、加装件保修归属、故障响应时效、深圳上门、备用机替换时效、运费与停机租金算法
  8. `written_quote_contact`（`supplier`, `preferred`, `depends_on=["rental_available"]`, `order=80`）：负责人姓名、书面报价单发送渠道（微信/邮箱）与约定时间

---

## 6. M0 验收标准（Given / When / Then）

1. **Given** `profiles/workstation_rental.json` 与 `profiles/equipment_purchase.json`，**When** 用 `InquiryTaskSpec.model_validate(...)` 解析，**Then** 两者均 0 报错通过，且不需要修改任何 Python Schema 代码。
2. **Given** 一个未带 `evidence` 或 `evidence=""` 的 `GoalEvent`，**When** 实例化 `GoalEvent`，**Then** Pydantic 抛出 `ValidationError`（从契约层杜绝无证据事件）。
3. **Given** `InquiryTaskSpec` 含 `internal_scoring`，**When** 编译为 `CallTaskSpec`，**Then** `CallTaskSpec.model_dump()` 中不包含 `internal_scoring` 或任何预算字段。
4. **验证命令**：`.venv-agent/bin/python -m unittest tests/inquiry/test_schemas.py -v` 全绿。
