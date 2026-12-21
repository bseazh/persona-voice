# Plan: 电话对话真人化改造（先接后推、提及预算、人设闭环与生成前判读）

Status: accepted · Date: 2026-12-21
Reviewed by: 产品/业务负责人 · Accepted by: 用户明确授权自查确认后直接执行

方案依据：`docs/intent/human-like-dialogue/spec.md`（基于 `docs/intent/human-like-dialogue/intent.md` 与 `data/call-archives/2026-12-21-plc-suppliers/README.md`）

---

## Baseline and upstream anchors

| 锚点 | 修订/基线 | 确认依据 | 执行依赖或集成条件 |
|---|---|---|---|
| 当前代码 | `main@07272b3` | 2026-12-21 只读扫描 `git rev-parse --abbrev-ref HEAD && git rev-parse --short HEAD` | — |
| Intent | `docs/intent/human-like-dialogue/intent.md` | `Status: accepted`（2026-12-21） | — |
| Spec | `docs/intent/human-like-dialogue/spec.md` | `Status: accepted`（2026-12-21） | — |

---

## Files that change

| 状态 | 文件/预计落地区域 | 动作 | 所有者/来源 | 为什么 | 执行前核对 |
|---|---|---|---|---|---|
| existing | `services/task/schemas/buyer_facts.py` | 修改 | 本任务（R5） | 扩展 `BuyerFacts` 5 个向后兼容可选人设字段：`caller_surname`、`call_reason`、`wechat_mode`（默认 `ask_callee_for_colleague`）、`wechat_remark`、`followup_eta` | 文件存在，`InquiryTaskSpec` 与 `CallTaskSpec` 直接引用 `BuyerFacts` |
| new-by-this-task | `services/conversation/stream_filter.py` | 新增 | 本任务（R7） | 实现单轮隐藏判读 `<r>...</r>` 流式解析器 `TurnReadStreamFilter` 与整句清洗 `strip_turn_read_tag`，供真机 `consultation_voice.py` 与文字侧 `turn.py` 共用 | 父目录 `services/conversation/` 已确认，引用点已定位 |
| existing | `services/conversation/de_robotize.py` | 修改 | 本任务（R4 + 路径修复） | 1) 修复 `ROOT = Path(__file__).resolve().parents[2]` 及 `_load` `OSError` 兜底；2) 扩展 `ROBOTIC_RULES`（`贵司/贵公司→你们`、`对应款→替换型号`、清理 `不过先问一句 / 先不打扰您了 / 真人跟您沟通 / 用这个号加您`）；3) 修复 `holdback_length` 支持 2–3 字高频短词安全边界暂扣 | 文件存在，被 `turn.py`、`text_sim.py`、`consultation_voice.py` 引用 |
| existing | `services/conversation/turn_mode.py` | 修改 | 本任务（R1, R2, R3, R6） | 1) 扩展 `TurnMode` 增加 `wechat_handoff`，移除 `_ADVANCE_CUE_RE` 中的微信词，新增 `_WECHAT_HANDOFF_RE` 与 `wechat_handoff_message`；2) 新增 `_ROBOT_CHECK_RE` 与身份盘问短答引导（≤10 字）；3) 新增 0ms `DialogueBudget`（`compute_dialogue_budget` + `render_budget_hint`）追踪公司/型号提及与高频词/句首语气词去重 | 文件存在，仅被 `turn.py` 和单测引用 |
| existing | `services/conversation/turn.py` | 修改 | 本任务（R1–R3, R7） | 1) `prepare_brain_led_messages` 接入 `wechat_handoff`、人设上下文 `call_task` 及 `DialogueBudget` 1 行禁令；2) `postprocess_reply` 与 `finish_turn_streaming` 统一调用 `strip_turn_read_tag` 剥离 `<r>...</r>` 并记录 `voice.turn_read` 事件 | 文件存在，真机与文字评测唯一共用回合入口 |
| existing | `services/conversation/prompt_builder.py` | 修改 | 本任务（R5, R7） | 1) `build_chat_brain_prompt` 动态拼接非空人设字段与非主叫号加微信底牌（旧模板 0 膨胀）；2) `brain_led_enabled()` 打开时追加 1 行 `<r>意图\|状态\|重点</r>` 极简判读说明，保证总长度 ≤1200 字 | 文件存在，`test_dialogue_profile.py` 校验 `workstation_rental_dual` ≤1200 字 |
| existing | `services/task/profiles/plc_replacement.json` | 修改 | 本任务（R1–R6） | 补齐觅拓默认人设 `buyer_facts`；合并精简 `prompt_config.guidelines` 至 8 条（≤10 条红线），固化先接后推、诚实 AI 披露与同事工作微信收尾口径，清除 `对应款 / 用这个号加您 / 资料和报价咱们微信聊 / 先不打扰您了` | 文件存在，`test_plc_intake.py` 校验 6 个字段与 `always/interrupted/silent` |
| existing | `services/agent/consultation_voice.py` | 修改 | 本任务（R4, R7） | `llm_node_legacy` 与 `llm_node_unified` 同步接入 `TurnReadStreamFilter` 流式剥离 `<r>...</r>`、发射 `voice.turn_read` 事件、并对 `raw_text` 做 `strip_turn_read_tag` 兜底清洗，确保 TTS 与逐字稿 0 泄露 | 文件存在，两处 `llm_node_*` 均已定位（L628–L739、L949–L1060） |
| existing | `web/lib/inquiry-v2/types.ts` | 修改 | 本任务（S1） | `BuyerFactsView` 追加 5 个可选人设字段类型 | 文件存在（L132–L140） |
| existing | `web/lib/inquiry-v2/phone-presets.ts` | 修改 | 本任务（S1） | `BUYER_FACT_LABELS` 追加 5 个人设字段中文标签，驱动 `/consult-v2/phone` 买方事实卡自动展示与编辑 | 文件存在（L86–L95），`page.tsx` 动态消费 |
| new-by-this-task | `tests/inquiry/test_stream_filter.py` | 新增 | 本任务（R4, R7） | 覆盖 `<r>...</r>` 正常流式剥离、跨 chunk 切分、无标签 0ms 直通、超长未闭合熔断，以及 `贵司 / 对应款 / 不过先问一句 / 先不打扰您了 / 真人跟您沟通 / 用这个号加您` 跨 chunk 流式拦截 | 仅通过公开接口验证行为，零 `ast.parse`/`exec` |
| existing | `tests/inquiry/test_turn_mode.py` | 修改 | 本任务（R1–R6, S2） | 新增 `wechat_handoff`、身份盘问、`robot_identity_check`、`DialogueBudget` 预算与句首语气词去重、`BuyerFacts` 人设渲染及「显控张经理压力剧本」全指标行为断言 | 文件存在，纯行为测试 |
| existing | `tests/inquiry/l1_scenarios/turn_equivalence_golden.json` | 按需更新 | 本任务（Spec Flagged Concern） | 若 `DialogueBudget` / `wechat_handoff` 引起预期内黄金快照变化，核对 diff 后按 `TURN_EQUIV_RECORD=1` 同步更新并验证 `legacy == unified` 100% 一致 | 文件存在 |
| existing | `web/tests/phone-presets.test.mjs` | 修改 | 本任务（S1） | 补充人设字段标签与 PLC 模板展示测试 | 文件存在 |

---

## Order of work

1. **底层契约与无依赖纯函数（风险最低，先筑基）**：
   - 扩展 `services/task/schemas/buyer_facts.py`（5 个默认可选字段，零破坏）。
   - 新增 `services/conversation/stream_filter.py`（流式 `<r>...</r>` 解析器与 `strip_turn_read_tag`）。
   - 更新 `services/conversation/de_robotize.py`（修 `parents[2]` 路径 bug + 补齐口语替换/禁词规则 + 2–3 字短词边界 `holdback_length`）。
2. **对话路由、提及预算、提示词与场景档案（核心行为变更）**：
   - 更新 `services/conversation/turn_mode.py`（`wechat_handoff`、身份盘问、AI 质疑、`DialogueBudget`）。
   - 更新 `services/conversation/turn.py`（`prepare_brain_led_messages`、`postprocess_reply`、`finish_turn_streaming`）。
   - 更新 `services/conversation/prompt_builder.py` 与 `services/task/profiles/plc_replacement.json`（人设拼装、隐藏判读指令、合并精简至 8 条规则）。
3. **真机流式入口与 Web 控制台**：
   - 更新 `services/agent/consultation_voice.py`（`llm_node_legacy` 与 `llm_node_unified` 同步接入 `TurnReadStreamFilter` 与 `voice.turn_read` 事件）。
   - 更新 `web/lib/inquiry-v2/types.ts`、`web/lib/inquiry-v2/phone-presets.ts` 与 `web/tests/phone-presets.test.mjs`。
4. **测试补充与全量回归验证**：
   - 新增 `tests/inquiry/test_stream_filter.py`，扩展 `tests/inquiry/test_turn_mode.py`（含显控张经理压力剧本）。
   - 跑全量 Python 回归（`tests/inquiry`），按需核对并更新 `turn_equivalence_golden.json`。
   - 跑 `scripts/eval_hard_scenarios.py` 30 题难场景回归（若环境具备 API Key）。
   - 跑 Web 测试、Lint、Build 并同步 `.next/static` 到 `.next/standalone/.next/static`。

---

## Risks and mitigations

| 风险 | 影响 | 缓解 | 验证 |
|---|---|---|---|
| `holdback_length` 暂扣过短前缀（如 1 字）导致普通流式分片黏连或首字延迟 | 影响真机流式首包手感 | 仅对精确高频短词（`贵司 / 贵公司 / 对应款`）启用 1–2 字精确前缀暂扣；其余长词维持 ≥2/≥4 字阈值 | `test_stream_filter.py` 测普通文本 `holdback_length == 0` 且跨 chunk 禁词 100% 拦截 |
| 模型偶发输出未闭合 `<r>...` 导致流式卡死或标签泄露进 TTS | 客户听到 `<r>` 或全程无声 | `TurnReadStreamFilter` 设置 `MAX_TAG_CHARS = 60` 安全熔断 + 非 `<` 首字 0ms 直通 + `flush()` 与 `strip_turn_read_tag` 双重正则兜底 | `test_stream_filter.py` 测未闭合/残缺/无标签全分支 |
| `prompt_builder.py` 新增 `<r>` 说明导致 `workstation_rental_dual` 超 1200 字预算 | `test_dialogue_profile.py` 失败 | `<r>` 说明压缩至 ~35 字；人设字段仅非空时拼接（旧模板 0 膨胀） | 运行 `test_dialogue_profile.py` 与 `test_brain_led_dialogue.py` |
| `DialogueBudget` 提示行改变现有 `turn_equivalence_golden.json` 快照 | `test_turn_equivalence.py` 报错 | 无触发项时 `render_budget_hint()` 返回空串；若特定剧本触发预期内变化（如 `wechat_handoff`），人工核对 diff 后再同步更新 golden | 运行 `test_turn_equivalence.py` 确认 `legacy == unified == golden` |
| `web/` 改动忘记同步 standalone 静态资源 | 线上页面 404/样式丢失 | 构建后严格执行 `cp -r .next/static .next/standalone/.next/static` | `npm run build` + `cp -r` 命令退出码 0 |

---

## Proof

- 验收准备：`execution_ready`（基线 `main@07272b3`，所有单元测试与 Web 构建链路本机可执行；30 题难场景回归视本机 LLM API Key 可用性执行；真机白名单 `19221659824` 复演在代码回归全绿后按需由用户/运维触发或明确确认后拨打）。
- 验证命令清单：
  1. Python 回归：`.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
  2. 30 题难场景回归：`.venv-agent/bin/python scripts/eval_hard_scenarios.py`
  3. 网页测试：`node --test web/tests/*.test.mjs`
  4. Lint：`cd web && npm run lint`
  5. 构建与同步：`cd web && npm run build && cp -r .next/static .next/standalone/.next/static`

---

## Scenario and visual implementation map

| 场景／状态 ID | 实现工作 | 设计依据与确认范围 | 验证方式 |
|---|---|---|---|
| S1 · 警觉盘问身份 | `turn_mode.py`（身份盘问短答 + `DialogueBudget`）+ `plc_replacement.json` | Spec R1/R3；`1b2e9733` 复盘 | `test_turn_mode.py` 断言首句 ≤10 字直答指示与公司名预算禁令 |
| S2 · 要求转微信 | `turn_mode.py`（`wechat_handoff`）+ `buyer_facts.py` + `plc_replacement.json` | Spec R2/R5；主叫 SIM 不可登微信红线 | `test_turn_mode.py` 断言隐藏产品 Goal、注入同事工作微信+备注+时效 |
| S3 · 质疑是不是机器人 | `turn_mode.py`（`robot_identity_check`）+ `de_robotize.py` + `plc_replacement.json` | Spec R4/R6；诚实披露红线 | `test_turn_mode.py` + `test_stream_filter.py` 断言 0 次「真人跟您沟通」 |
| S4 · 流式去书面腔 | `de_robotize.py`（规则 + 短词 `holdback_length`）+ `consultation_voice.py` | Spec R4 | `test_stream_filter.py` 逐字/跨 chunk 断言 0 漏网 |
| S5 · 生成前隐藏判读 | `stream_filter.py` + `turn.py` + `consultation_voice.py` + `prompt_builder.py` | Spec R7；单轮 `<r>...</r>` 剥离 | `test_stream_filter.py` + `test_turn_mode.py` 断言 0 泄露且发射 `voice.turn_read` |
| S6 · 控制台人设编辑 | `web/lib/inquiry-v2/types.ts` + `phone-presets.ts` + `plc_replacement.json` | Spec S1；单一数据源 | `web/tests/phone-presets.test.mjs` + `npm run lint` + `npm run build` |

---

## Explicitly out of scope

- **400 按键菜单 DTMF 导航（问题 6）**：留待第二期独立 Intent/Spec。
- **独立前置 LLM 判读调用**：避免额外 +400ms 时延，本轮采用单次 LLM 调用内 `<r>...</r>` 隐藏段流式剥离。
- **数据库表结构迁移**：`voice.turn_read` 走现有事件管道，不新增表或字段。
- **未经明确确认向任何新外部陌生号码拨号**。

---

## Alternatives rejected

- **方案 A：独立前置 LLM 分类/判读调用** — 拒绝原因：每次用户发言增加 300–500ms 串行首包延迟，破坏电话实时感，违反 Intent `<150ms` 预算。
- **方案 B：在提示词中堆砌 1,500+ 字示例脚本约束去重和口语** — 拒绝原因：违反 `AGENTS.md` §4 红线（禁回退长稿）与 `test_dialogue_profile.py` 1,200 字硬预算，且实测长提示词在流式通话中仍会复读。改用代码级 0ms `DialogueBudget` + 动态 1 行禁令。
- **方案 C：在 `web/app/consult-v2/phone/page.tsx` 硬编码 5 个人设表单项** — 拒绝原因：破坏 `phone-presets.ts` 的单一数据源动态表单机制，容易导致工作站模板出现无关 PLC 字段。
