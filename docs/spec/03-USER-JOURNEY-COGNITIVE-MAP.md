# 用户端业务线与认知地图（03-USER-JOURNEY-COGNITIVE-MAP）

> 更新：2026-11-30 ｜ 面向读者：**产品经理 + AI 自测/自调军团**  
> 核心用途：定义**从用户输入一句话到拿到可决策比价表**的完整端到端业务路线。**第一阶段所有节点均通过 API / CLI 脚本直接驱动验证**（不依赖旧版 6 步网页 UI），确保 AI 能够自我扮演用户、端到端跑通、定位断点并自主修复。

---

## 1. 全景业务认知地图（End-to-End Flow）

```mermaid
flowchart LR
    U1["① 提出需求<br/>自然语言 / 文档"] --> A1["② 关键澄清<br/>最多 2~3 问"]
    A1 --> A2["③ 生成计划与授权<br/>标的 / 名单 / 红线"]
    A2 --> B1["④ 执行询价<br/>L1文字 → L2语音 → L3真机"]
    B1 --> V1["⑤ 话后核验与比价<br/>原话溯源 + 60/40评分"]
    V1 --> R1["⑥ 报告交付与跟进<br/>四格表 / CSV / 飞书 / 补问"]
    V1 -. "缺关键报价 / 需补问" .-> A2
```

---

## 2. 六阶段逐点拆解（用户心智 × 系统动作 × AI 自测断言）

| 阶段 | 用户要做什么（输入） | 系统应该怎么响应（输出） | 当前代码入口（API/CLI） | AI 端到端自测断言（Pass 条件） | 断了怎么自调（排障定位） |
|---|---|---|---|---|---|
| **① 提出需求** | 输入一句话，如：“帮我找深圳能租 4070 和 4090 工作站的供应商，半年和一年都要问，最好有现货” | 识别业务品类（租赁/采购/服务）、提取已有条件（城市/显卡/租期/现货偏好）、隐藏保存内部预算 | `services/inquiry/main_agent/intake.py` (`parse_requirement`) | 正确匹配 `profile_id`；提取的城市/租期/现货策略与原话一致 | 检查 `intake.py` 规则或升级为 LLM 结构化解析 |
| **② 关键澄清** | 回答系统反问的 2~3 个关键缺口（或直接确认默认值） | 只问会改变询价方向的关键缺口（城市/租期/是否接受替代），**绝不让用户手填 20 个表单字段** | `IntakeResult.clarification_questions` | 缺关键条件时提问数 ∈ [1, 3]；条件齐全时提问数 = 0 | 检查 `intake.py` 澄清判断条件，避免过度追问 |
| **③ 计划与授权** | 审核候选供应商名单 + 授权范围（最多打几家、单通上限 10 分钟、禁下单、禁泄预算） | 编译生成隔离的 `list[CallTaskSpec]`，**物理剥离内部预算和比价权重** | `services/inquiry/main_agent/compiler.py` (`compile_call_tasks`) | `CallTaskSpec` 不含 `internal_budget`/`internal_scoring`；数量 ≤ `max_suppliers` | 查 `CallTaskSpec.from_inquiry_task` 契约单测 |
| **④ 执行询价** | 点击启动（或脚本触发）；执行中可查看实时目标进度，必要时暂停/停止 | **Agent B + Goal Manager** 走完 5 阶段：建立沟通 → 核实资格 → 按 Tier 0–4 动态获取目标 → 复述核对 → 礼貌挂断 | L1: `channels/text_sim.py`<br>L2/L3: `channels/livekit_adapter.py` | 12 场景全通：乱序不重问、5080 替代单列、800→904 修正留痕、查库房记 `DEFERRED`、只卖不租 1 轮止损、红线 0 违规 | 查 `goal_manager/selector.py`（Tier 0–4）与 `event_extractor.py` |
| **⑤ 核验与比价** | 无需手工整理逐字稿 | **Grounded Verifier** 逐条核对原话证据（无原话丢弃）→ **60/40 比价引擎**按 `档位 × 租期` 分组算推荐值 | `verifier/grounded_verifier.py`<br>`compare/rental_compare.py` | 无证据虚构报价 = 0；替代型号不混入主档排名；60/40 公式精确命中（甲 94.5 / 乙 80.0） | 查 `grounded_verifier.py` 原话子串匹配与 `rental_compare.py` |
| **⑥ 交付与跟进** | 查看四格比价表、展开原话证据、导出 Excel/飞书，决定是否发起二次补问 | 输出 Markdown 报告 + UTF-8-BOM CSV（后续接飞书多维表格），单列「待跟进清单」与联系人 | `scripts/run-inquiry-v2-demo.py`<br>输出 `docs/spec/reports/` | 产出完整报告与 CSV；待查库房项进入 `followup_required=True`；每格可回溯原话 | 查输出格式与 `CallResult.unresolved_goals` |

---

## 3. 三层验证演进路径（同一条业务线，逐层加真实度）

1. **L1 · 纯文字 AI-vs-AI 端到端**（当前主战场）：
   - 先用 `--mode offline`（0 Token，67ms）守住确定性逻辑；
   - 再用 `--mode live`（真实 `qwen-flash` 对打）验证真实语义提取、口语自然度、乱序与红线抗压能力。
2. **L2 · 网页 LiveKit 语音端到端**：
   - 在 `services/agent/agent.py` 开启 `INQUIRY_ENGINE=v2`，复用 `MiniMax moss 24k` + `Qwen Streaming STT`；
   - 验证逐轮 P95 ≤ 2.0s（目标 1.2~1.5s）、专业词 ASR（`4070`/`7.68TB`/`DDR5-5600`）与真人打断。
3. **L3 · 真实 SIM 卡外呼首单交付**：
   - 放行服务器四层号码白名单（座机/400）→ 人工授权拨打首轮 4 家 → 按需求原件抽查 3 条样本（1 完整报价 / 1 配置替代 / 1 未接通）。

---

## 4. 跨场景通用性红线（防止做成“工作站专用脚本”）

任何时候迭代这条业务线，都必须同时能跑通 **`equipment_purchase.json`（37kW 空压机采购）** 且**零修改 `goal_manager/` 和 `phone_agent/` 核心代码**。如果新场景需要写 `if "工作站" in ...` 到引擎里，说明架构抽象已破坏，门禁直接打回。
