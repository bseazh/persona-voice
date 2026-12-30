# Intent: AI 解析口语化升级、核心 Goal 减法与提示词/架构索引收口

Author: 产品/业务负责人 · Status: accepted · Source: 2026-12-21 对话与 `/grill-me` 访谈确认 · Date: 2026-12-21

## Problem
在完成第一阶段对话真人化改造后，全面审计仓库暴露出三类影响**通用化**与**长期可维护性**的问题：
1. **大脑前一步「AI 解析（`intake.py`）」仍偏书面与 AI 味**：DeepSeek 动态编译与需求解析缺少去 AI 味（human-zh 口语化）规范，离线/兜底模板甚至写死「请问贵司能承接这个需求吗」「含 13% 增值税专票」等书面/过细问法，直接把书面腔传给了外呼主脑。
2. **固定模板问法过细、不够灵活**：如 `plc_replacement.json` 写死「能否开 13% 增值税专票 / 对了，这边 13% 专票都能开吧？」，实际电话里同行只需要扣住核心 Goal（如「能开专票吗」），其余靠主脑自然来回发散聊；且命中模板后未从用户原文自动抽取联系人姓氏、公司/来电原因等人设字段覆盖进 `buyer_facts`。
3. **提示词残余硬编码与缺少文件级架构索引**：
   - `rules.py` 的 `HELLO_STEP3_WECHAT_HANGUP` 仍含「我用这个号加您微信」，文字侧兜底开场仍含「贵司」；
   - 刚新增的 `stream_filter.py` 增加了碎文件数量，而仓库缺少「文件级职责 + 提示词归属」索引和「如无必要、勿增实体」的防臃肿规范。

## Proposed outcome
改造后：
- **AI 解析自然口语、兼顾通用**：DeepSeek 编译与需求解析内置去 AI 味口语约束（短句、同行口吻、禁用「贵司 / 烦请 / 承接」、不念过细税率/官腔），同时支持从用户原文提取联系人姓氏与来电原因自动填充 `buyer_facts`。
- **模板只扣核心 Goal**：`plc_replacement.json` 开票项精简为「能否开专票 / 能开专票吗？」，去掉过细台词束缚，让主脑围绕 5–6 个核心 Goal 自然发散聊。
- **提示词 3 点归属 + 零残余硬编码 + 防膨胀治理**：
  - 将 `stream_filter.py` 合并回 `de_robotize.py`（统一「输出流清洗」单文件，减少碎文件）；
  - 清理 `HELLO_STEP3_WECHAT_HANGUP`（「用这个号加您」）及文字侧兜底开场里的「贵司」；
  - 新增 [docs/ARCHITECTURE_INDEX.md](../../../docs/ARCHITECTURE_INDEX.md) 明确核心文件职责与提示词 3 点归属，并在 `AGENTS.md` / `README.md` 固化「如无必要、勿增实体」规范。

## Affected users and systems
- **受影响用户**：配置外呼任务的运营/业务方、接听电话的供应商销售、后续接手迭代仓库的工程师与 AI Agent。
- **涉及系统**：
  - 需求解析与模板：`services/task/main_agent/intake.py`、`services/task/profiles/plc_replacement.json`
  - 输出流清洗与对话收口：`services/conversation/de_robotize.py`（吸收 `stream_filter.py`）、`services/conversation/rules.py`、`services/conversation/turn.py`、`services/conversation/turn_mode.py`、`services/conversation/text_sim.py`、`services/conversation/live_session.py`、`services/conversation/call_loop.py`、`services/agent/consultation_voice.py`
  - 架构索引与规范：`docs/ARCHITECTURE_INDEX.md`、`AGENTS.md`、`README.md`

## Constraints
- 严格遵守 `AGENTS.md` 铁律与重构约定（回合逻辑只写一份、规则 ≤ 10 条、不新增切源码式测试、不向陌生号码拨号）。
- 如无必要、勿增实体：本次净减少代码文件数（合并 `stream_filter.py` 进 `de_robotize.py`），不引入新数据库表或新环境变量。
- 不破坏现有 649 条 Python 回归与 30 题难场景 30/30 通过率。

## Success criteria
1. `services/conversation/stream_filter.py` 合并进 `de_robotize.py` 并删除，零残留引用；
2. 全仓外呼运行路径（含 `rules.py`、`intake.py`、`text_sim.py`、`live_session.py`、`call_loop.py`、`plc_replacement.json`）0 处残留「用这个号加您」与书面「贵司」；
3. `intake.py` 的 DeepSeek 编译提示词包含去 AI 味口语约束，且单测验证解析用户原文可自动提取 `caller_surname` 等人设字段、且离线/通用模板生成 0 处「贵司」；
4. `plc_replacement.json` 开票核心 Goal 精简为「能否开专票 / 能开专票吗？」；
5. `docs/ARCHITECTURE_INDEX.md`、`AGENTS.md`、`README.md` 已建立文件级职责表、提示词 3 点归属与「如无必要、勿增实体」规范；
6. 全量 Python 回归、30 题难场景回归与 Web 测试全部通过。

## Open questions
- 无（已在 2026-12-21 `/grill-me` 四题访谈中全部拍板确认）。
