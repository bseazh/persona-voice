# Spec: AI 解析口语化升级、核心 Goal 减法与提示词/架构索引收口

需求来源：`docs/intent/intake-and-prompt-hygiene/intent.md`
Applied skills: `intent-capture`, `spec-from-intent`, `grill-me` · Status: accepted · Date: 2026-12-21

## 先读这里：两分钟评审
- **目标**：把大脑前面那步「AI 解析（`intake.py`）」去 AI 味/口语化，让固定模板只扣核心 Goal（如「能开专票吗」而非「13% 增值税专票」），并彻底清理残余硬编码、合并碎文件、建立仓库文件级索引与「如无必要、勿增实体」规范。
- **三个代表场景**：
  1. **S1 · 自由文本解析去 AI 味**：用户输入任意行业询价需求 → DeepSeek 编译与兜底模板产出的 `label` / `question_hint` 均为短口语大白话（0 次「贵司 / 烦请 / 承接」），且自动从原文抽取联系人姓氏写入 `buyer_facts.caller_surname`。
  2. **S2 · 固定模板核心 Goal 减法**：加载 `plc_replacement.json` → 开票项为「能否开专票 / 能开专票吗？」，去掉过细税率/书面措辞，让主脑围绕核心 Goal 自然发散聊；同时用户原文里的姓氏/公司可覆盖模板默认人设。
  3. **S3 · 提示词 3 点归属与防臃肿**：`stream_filter.py` 并入 `de_robotize.py`；`HELLO_STEP3_WECHAT_HANGUP` 改为「可能信号不太好，稍后让我同事微信联系您，先挂啦。」；`docs/ARCHITECTURE_INDEX.md` + `AGENTS.md` + `README.md` 明确文件职责与提示词归属。

---

## Problem restated
基于已确认的 `intent.md`，本 Spec 从**需求解析去 AI 味（`intake.py`）+ 核心 Goal 减法（`plc_replacement.json`）+ 输出流清洗合并与残余硬编码清理（`de_robotize.py` / `rules.py` / 兜底开场）+ 仓库文件级索引与防膨胀治理（`docs/ARCHITECTURE_INDEX.md` / `AGENTS.md` / `README.md`）**四个环节一次性收口。

---

## Requirements

### Must
- **R1 · AI 解析去 AI 味（human-zh 口语化约束）**：
  - `services/task/main_agent/intake.py` 的 `build_dynamic_compile_prompt()` 与 `build_intake_prompt()` 显式加入口语化规则：
    - `label` 简洁抓核心（如「能否开专票」，不写「能否开具 13% 增值税专用发票」）；
    - `question_hint` 必须是真人同行打电话的大白话短句（≤18 字，禁用「贵司 / 烦请 / 承接 / 是否可以 / 相应」）；
    - 澄清选项简洁口语，不堆官腔。
  - 清理 `_compile_universal_template()`（L761）与 `_harden_supplier_root_fields()`（L856）中写死的「贵司」，改为「你们」。
  - `UniversalCompileDraft` 支持可选 `buyer_persona`（如 `caller_surname` / `call_reason`），并在 `parse_requirement()` / `parse_requirement_universal()` 中增加轻量规则抽取（例如原文出现「我姓X / 联系人X先生/女士」时自动写入 `spec.buyer_facts.caller_surname`），命中固定模板时同样生效。
- **R2 · 固定模板核心 Goal 减法**：
  - `services/task/profiles/plc_replacement.json`：
    - `invoice_support` 的 `label` 改为 `"能否开专票"`，`question_hint` 改为 `"对了，你们能开专票吗？"`，`completion_hint` 改为 `"确认能否开专票（如对方主动提税点一并记下）"`；
    - `objective` 与 `delivery_invoice` 保留必要事实但去掉冗余官腔，确保主脑只扣核心 Goal、可自然发散对话。
- **R3 · 合并碎文件与清理残余硬编码**：
  - 将 `services/conversation/stream_filter.py` 的 `TurnReadStreamFilter` 与 `strip_turn_read_tag` 并入 `services/conversation/de_robotize.py`（统一承担「输出流清洗」职责），删除 `services/conversation/stream_filter.py`，更新全部引用点。
  - 更新 `services/conversation/rules.py`：`HELLO_STEP3_WECHAT_HANGUP = "可能信号不太好，稍后让我同事微信联系您，先挂啦。"`（彻底清除「用这个号加您」）。
  - 更新 `services/conversation/text_sim.py`、`live_session.py`、`call_loop.py` 中的文字侧兜底开场白，去掉「贵司」。
  - 修复 `services/conversation/turn_mode.py` 中 `respond_only_message()` 当 `buyer_short` 以「的」结尾时拼接出「的的」的边界小瑕疵。
- **R4 · 仓库文件级索引与「如无必要、勿增实体」规范**：
  - 新增 `docs/ARCHITECTURE_INDEX.md`：按模块列出每个核心文件的一句话职责，并显式声明**提示词/话术 3 点归属表**（`profiles/*.json` / `prompt_builder.py` / `turn_mode.py`）。
  - 在 `AGENTS.md` §5 与 `README.md` 中加入「如无必要、勿增实体」规则及指向 `docs/ARCHITECTURE_INDEX.md` 的入口链接。

### Won't
- 不改动 `workstation_rental_dual.json`（保留工作站租赁既有契约与测试）。
- 不把 `turn_mode.py` / `turn.py` / `snapshot.py` 中的全部中文状态文案抽离成新配置格式（避免过度设计）。

---

## Current baseline and delta

| 场景 ID | 现状基线 | 目标行为（Delta） | 变更类型 |
|---|---|---|---|
| S1 · AI 解析去 AI 味 | `intake.py` 写死「请问贵司能承接…」「含13%增值税专票」，无口语化要求，不提取人设姓氏 | DeepSeek 编译/澄清提示词加 human-zh 口语规则；清掉兜底「贵司」；自动从原文提取姓氏填充 `buyer_facts` | 调整 |
| S2 · 模板核心 Goal 减法 | `plc_replacement.json` 写死「能否开 13% 增值税专票 / 13% 专票都能开吧」 | 简化为「能否开专票 / 对了，你们能开专票吗？」，聚焦核心 Goal 自由对话 | 调整 |
| S3 · 合并碎文件与清理硬编码 | `stream_filter.py` 独立碎文件；`HELLO_STEP3_WECHAT_HANGUP` 含「用这个号加您」；兜底开场含「贵司」 | 合并进 `de_robotize.py` 并删旧文件；清理上述全部残余硬编码 | 调整 |
| S4 · 文件级索引与防膨胀 | 仅有目录级说明，无文件职责表与提示词归属规范 | 新增 `docs/ARCHITECTURE_INDEX.md`，并在 `AGENTS.md` / `README.md` 固化「如无必要、勿增实体」 | 新增 |

---

## Policy application

| 政策 / 约定来源 | 结论 | 依据 / 说明 |
|---|---|---|
| `AGENTS.md` §4–5（回合一份、规则 ≤10、无切源码测试） | 满足 | 合并减少文件数；不增回合规则；纯接口单测验证 |
| 主叫 SIM 不可登微信红线 | 满足 | 连同 `HELLO_STEP3_WECHAT_HANGUP` 彻底清零「用这个号加您」 |

---

## Acceptance criteria
1. `services/conversation/stream_filter.py` 已合并进 `de_robotize.py` 并删除；
2. 全量 Python 回归（`tests/inquiry`）全部通过（含新增 `intake` 去 AI 味与人设提取行为测试）；
3. 30 题难场景回归（`scripts/eval_hard_scenarios.py`）保持 30/30 且 `robotic_hits=0`；
4. Web 单元测试（`node --test web/tests/*.test.mjs`）全部通过；
5. `docs/ARCHITECTURE_INDEX.md` 已建立并被 `README.md`、`AGENTS.md` 引用。
