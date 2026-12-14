# Brain 域交付报告 · Milestone 7 · T7.1（通话内动态派生子目标 + 流畅语音室回归）

- **分支**：`feat/inquiry-agent-v2`（模式 B：本机同工作树蜂群并行，本 worker 只写 OWNERSHIP.json 授权前缀）
- **日期**：2026-12-01
- **执行者**：brain-worker 子 Agent（M7 · T7.1）
- **SPEC**：`docs/spec/M7-universal-ux-feedback-and-checkpointing.md` §2.2 T7.1、`docs/spec/tasks/brain.md`
- **前置确认**：Wave 0 契约已由 Main 域合入（`GoalEventType.SUB_GOAL_SPAWNED`、`GoalEvent.spawn_label/spawn_question_hint`、`GoalInstance.is_dynamic`），本任务只消费、未改 `schemas/`

## 1. 首行结论

**达标。** `GoalLedger.add_dynamic_goal`（每 offer 上限 3 条防发散）+ `StateReducer` 的 `SUB_GOAL_SPAWNED` 通道 + Tier 2 动态优先追问与核销 + `event_extractor` 规则/LLM 双通道隐性条款识别 + `web_voice_bridge` 的 `MINIMAX_VOICE` 别名与 `MINIMAX_TTS_SPEED` 兼容，全部落地；**新增 26 个 0-Token 单测全部通过，`tests.inquiry.test_goal_manager` 12/12 零回归**；真实 LLM（qwen-flash）文本冒烟 1 段成功发射 `SUB_GOAL_SPAWNED`，双通道同轮去重后仅派生 1 条动态目标且被 Tier 2/3 正常追问。全程无真实 SIM 外呼、无 LiveKit 拨号、未改号码白名单、未执行任何 git 写操作、未运行 `scripts/ci-inquiry-v2.sh`（共享树防干扰，按 orchestrator 指令跳过，见 §7）。

## 2. 改动文件清单

全部位于 OWNERSHIP.json 授权前缀内；未触碰 `schemas/`、`main_agent/`、`web/`、`ops/`、`scripts/` 及任何现有测试文件：

```
services/inquiry/goal_manager/ledger.py            | +MAX_DYNAMIC_GOALS_PER_OFFER=3、+add_dynamic_goal()、+dynamic_goals_for_offer()
services/inquiry/goal_manager/reducer.py           | +SUB_GOAL_SPAWNED 事件处理（spawn_label/hint/evidence 入链、active_offer 就近锚定、超限/重复静默拒绝）
services/inquiry/goal_manager/selector.py          | Tier 2 两个分支动态目标（is_dynamic）优先于静态目标（_dynamic_first）
services/inquiry/phone_agent/event_extractor.py    | +HIDDEN_CLAUSE_SPAWN_RULES（5 类隐性条款）、规则通道 #13 派生/#14 追答、LLM 提示词升级为 7 种事件 + 固定 field_id 映射 + 例5、merge 层 spawn 消毒（映射白名单/逐字证据/静态目标覆盖抑制）与双通道同轮去重
services/inquiry/channels/web_voice_bridge.py      | +resolve_minimax_voice_id()（MINIMAX_VOICE_ID 优先、MINIMAX_VOICE 别名）、+resolve_minimax_tts_speed()（float、缺省/非法保持 1.2、钳位 [0.5,2.0]）
tests/inquiry/test_dynamic_subgoal.py              | 新增 17 个 0-Token 单测（派生/上限/Tier2/提取器）
tests/inquiry/test_voice_bridge_env.py             | 新增 9 个 0-Token 单测（环境变量别名与速度解析）
docs/spec/reports/brain-m7-dynamic-subgoal.md      | 本报告
```

## 3. 实现要点

1. **`GoalLedger.add_dynamic_goal(offer_id, field_id, label, question_hint, evidence, *, turn_id=0, dimension_key=None)`**
   - 创建 `is_dynamic=True`、`priority=REQUIRED`、`scope=OFFER`（不冒充 Tier 1 资质阻塞项）、`order=0` 的 `GoalInstance`；
   - 对方原话逐字证据作为首条 `EvidenceEntry` 进证据链；
   - **同一 offer_id 动态子目标上限 3 条**：第 4 条返回 `None`（拒绝/忽略，账本零改动）；重复 key（静态或动态已存在）同样拒绝，绝不覆盖；
   - 空白输入（field_id/label/evidence 为空）直接拒绝。
2. **`StateReducer` 的 `SUB_GOAL_SPAWNED`**：在字段级查找之前处理（目标尚不存在）；label 取 `spawn_label`（缺省回退 `alt_label`/`field_id`），question_hint 取 `spawn_question_hint`；`offer_id != "supplier"` 时同步 `active_offer_id`（就近追问，镜像 FIELD_OBSERVED 语义）；超限/重复时返回 False（设计内 no-op）。
3. **Tier 2 动态优先**（`selector.py`）：PARTIAL 与 PENDING/REQUIRED 两个分支均先按 `(not is_dynamic, order, key)` 重排，动态目标插队；答完后 `FIELD_OBSERVED` 正常核销（动态目标在账本 goals 列表内，提取器可对其输出 FIELD_OBSERVED），流程回落静态目标。
4. **`event_extractor` 双通道**：
   - 规则通道（0-Token）：`HIDDEN_CLAUSE_SPAWN_RULES` 覆盖 管理费→`hidden_management_fee`、装机费/安装费/上门费→`hidden_installation_fee`、押三付一/押金→`hidden_deposit_terms`、顺丰到付/物流到付等→`hidden_shipping_restriction`、最低两年/最低租期→`hidden_min_lease_term`；evidence 一律取供应商原话连续片段（`quote[:115]`）；派生后跨轮幂等（已存在即跳过），规则通道还能在对方补充细节时对已派生目标输出 FIELD_OBSERVED 追答；
   - **静态目标覆盖抑制（零回归关键）**：话题已被静态字段覆盖（如工作站租赁的 `extra_fees_and_deposit` 拥有押金话题）时不派生，M1-M5 行为完全不变；LLM 通道同样受此抑制，且 field_id 必须命中固定映射白名单、evidence 必须逐字出现在最新供应商发言（0 幻觉）；
   - LLM 提示词：事件类型 6 种 → 7 种，新增 `SUB_GOAL_SPAWNED` 契约与例5；`_build_user_payload` 的目标列表补充 `is_dynamic` 标记（动态目标可被 FIELD_OBSERVED 回填）；
   - merge 层双通道同轮去重：LLM 派生（证据已过消毒）优先，规则派生同 field_id 让位，同一条款绝不派生两条。
5. **`web_voice_bridge`**：`MINIMAX_VOICE_ID` 优先、`MINIMAX_VOICE` 等价别名；`MINIMAX_TTS_SPEED` float 解析，缺省/非法回退 1.2（现行为不变），越界钳位 MiniMax 合法区间 [0.5, 2.0]。本机 `.env` 确认无任何 `MINIMAX_*` 键，缺 key 时默认行为与改造前完全一致（单测覆盖）。
6. **范围说明**：`web/lib/inquiry-v2/python_bridge/tts_daemon.py` 同样读 MINIMAX 键，但不在本 worker 授权前缀内，未改动（见遗留风险 §7）。

## 4. 0-Token 单测（真实粘贴日志）

命令：`.venv-agent/bin/python -m unittest tests.inquiry.test_dynamic_subgoal tests.inquiry.test_voice_bridge_env -v`

```
test_cap_is_per_offer_other_offer_still_accepts_and_reducer_enforces_cap (tests.inquiry.test_dynamic_subgoal.DynamicGoalCapTests...) ... ok
test_fourth_dynamic_goal_under_same_offer_is_rejected (tests.inquiry.test_dynamic_subgoal.DynamicGoalCapTests...) ... ok
test_add_dynamic_goal_creates_required_dynamic_goal_with_evidence (tests.inquiry.test_dynamic_subgoal.DynamicGoalCreationTests...) ... ok
test_add_dynamic_goal_rejects_blank_inputs_and_duplicate_keys (tests.inquiry.test_dynamic_subgoal.DynamicGoalCreationTests...) ... ok
test_supplier_scoped_dynamic_goal_lands_on_supplier_offer (tests.inquiry.test_dynamic_subgoal.DynamicGoalCreationTests...) ... ok
test_deposit_san_yi_spawns_dynamic_goal_when_no_static_goal (tests.inquiry.test_dynamic_subgoal.HiddenClauseExtractorTests...) ... ok
test_installation_fee_spawns_dynamic_goal (tests.inquiry.test_dynamic_subgoal.HiddenClauseExtractorTests...) ... ok
test_koufu_false_positive_is_not_matched (tests.inquiry.test_dynamic_subgoal.HiddenClauseExtractorTests...)
「收到付款」 must never read as a 到付 shipping restriction (S07 regression). ... ok
test_management_fee_spawns_dynamic_goal (tests.inquiry.test_dynamic_subgoal.HiddenClauseExtractorTests...) ... ok
test_minimum_lease_term_spawns_dynamic_goal (tests.inquiry.test_dynamic_subgoal.HiddenClauseExtractorTests...) ... ok
test_sf_collect_only_spawns_dynamic_goal (tests.inquiry.test_dynamic_subgoal.HiddenClauseExtractorTests...) ... ok
test_spawn_is_idempotent_across_turns_and_rule_channel_can_settle (tests.inquiry.test_dynamic_subgoal.HiddenClauseExtractorTests...) ... ok
test_static_goal_covering_topic_suppresses_spawn_zero_regression (tests.inquiry.test_dynamic_subgoal.HiddenClauseExtractorTests...)
Workstation-rental planned scenarios own 押金 via extra_fees_and_deposit; ... ok
test_two_clauses_in_one_utterance_spawn_two_goals (tests.inquiry.test_dynamic_subgoal.HiddenClauseExtractorTests...) ... ok
test_dynamic_pending_goal_blocks_premature_normal_completion_and_wrapup_lists_it (tests.inquiry.test_dynamic_subgoal.Tier2DynamicPriorityTests...) ... ok
test_spawned_goal_is_asked_first_in_tier2_then_settled (tests.inquiry.test_dynamic_subgoal.Tier2DynamicPriorityTests...) ... ok
test_supplier_scoped_spawn_does_not_steal_active_offer (tests.inquiry.test_dynamic_subgoal.Tier2DynamicPriorityTests...) ... ok
test_missing_minimax_key_does_not_change_defaults (tests.inquiry.test_voice_bridge_env.MinimaxKeyAbsentBehaviourTests...)
本机 .env 无 MINIMAX 键：resolver must stay on the built-in moss/1.2 defaults. ... ok
test_speed_env_parsed_as_float (tests.inquiry.test_voice_bridge_env.MinimaxTtsSpeedTests...) ... ok
test_speed_integer_string_parsed (tests.inquiry.test_voice_bridge_env.MinimaxTtsSpeedTests...) ... ok
test_speed_invalid_value_keeps_default_behaviour (tests.inquiry.test_voice_bridge_env.MinimaxTtsSpeedTests...) ... ok
test_speed_out_of_range_clamped_to_minimax_bounds (tests.inquiry.test_voice_bridge_env.MinimaxTtsSpeedTests...) ... ok
test_blank_values_fall_back_to_default (tests.inquiry.test_voice_bridge_env.MinimaxVoiceAliasTests...) ... ok
test_defaults_when_no_env_keys (tests.inquiry.test_voice_bridge_env.MinimaxVoiceAliasTests...) ... ok
test_minimax_voice_alias_is_read (tests.inquiry.test_voice_bridge_env.MinimaxVoiceAliasTests...) ... ok
test_minimax_voice_id_keeps_priority_over_alias (tests.inquiry.test_voice_bridge_env.MinimaxVoiceAliasTests...) ... ok

----------------------------------------------------------------------
Ran 26 tests in 0.008s

OK
```

回归（任务书允许项）：

```
$ .venv-agent/bin/python -m unittest tests.inquiry.test_goal_manager -v
test_gm01_qualify_supplier_first_tier1 ... ok
test_gm02_not_matched_cascades_not_applicable_and_closes_tier0 ... ok
test_gm03_out_of_order_multi_field_answer_resolves_all_in_one_turn ... ok
test_gm04_partial_in_active_offer_triggers_tier2_followup ... ok
test_gm05_field_correction_preserves_both_verbatim_evidences ... ok
test_gm06_alternative_offer_isolated_from_primary_subject ... ok
test_gm07_deferred_goal_skipped_and_recorded_for_followup ... ok
test_gm08_partial_auto_degrades_to_deferred_after_max_asks ... ok
test_gm09_hard_interrupt_on_time_buffer_or_rejection ... ok
test_gm10_all_required_resolved_transitions_confirm_then_close ... ok
test_gm11_wrong_number_verdict_not_downgraded_by_generic_rejection ... ok
test_snapshot_stays_compact_and_cross_scenario_works ... ok
----------------------------------------------------------------------
Ran 12 tests in 0.002s

OK
```

（三套合并跑 `tests.inquiry.test_dynamic_subgoal tests.inquiry.test_voice_bridge_env tests.inquiry.test_goal_manager` → `Ran 38 tests ... OK`。）

其余共享测试文件（`test_l1_e2e.py`、`test_schemas.py` 等）按共享树铁律未运行；已静态核查零冲突：L1 全部场景文本中「押金」出现处账本均有 `extra_fees_and_deposit` 静态目标（派生被抑制），「管理费/装机费/顺丰到付/最低租期」零出现，场景中唯一的「到付」子串来自「收到付款」（S07），新规则关键词（顺丰到付/运费到付/德邦到付/物流到付/只能到付）不会误命中，并已用专门单测锁定。

## 5. 真实 LLM 冒烟（仅文本，1 次，无任何外呼）

- **配置**：qwen-flash @ dashscope compatible-mode（`DASHSCOPE_API_KEY`，显式传 `model="qwen-flash"`；`.env` 的 `LLM_PROVIDER/LLM_MODEL` 实际为 deepseek，为满足任务书 qwen 要求与 L1 live 评测口径一致而显式指定）。成本合计 **CNY 0.0027**（两次运行各 3974 prompt + 262 completion tokens，约 ¥0.00135/次），远低于 ¥0.5 预算。
- **输入**（turn 1 资质确认为离线事件；turn 2 为真实 LLM 提取对象）：
  - agent：「您好，想了解下低配4070的租赁价格和付款方式。」
  - supplier：「低配4070有2台整机现货，一年租每个月950含税，不过除了租金每个月还要另收200元管理费，押金是押三付一。」
- **输出摘要**（首次运行，验证派生与 label/question_hint 合理性）：
  - LLM 发射 `SUB_GOAL_SPAWNED offer_id="supplier" field_id="hidden_management_fee" spawn_label="管理费" spawn_question_hint="每月管理费200元是否含在租金内、能否减免" evidence="除了租金每个月还要另收200元管理费"`（逐字证据 ✓）；
  - 押金部分正确路由到既有静态目标 `extra_fees_and_deposit`（`evidence="押金是押三付一"`），未重复派生 —— 覆盖抑制生效 ✓；
  - reduce 后生成动态目标 `supplier:hidden_management_fee`（status=pending，证据链 1 条）。
- **首次运行发现并修复的问题**：规则通道（`_detect_offer_id`→low_4070）与 LLM 通道（offer_id=supplier）同轮各派生一条管理费目标 → merge 层新增双通道同轮去重（LLM 优先）。修复后第二次运行**仅派生 1 条**动态目标（`supplier:hidden_management_fee`，label=管理费，question_hint/逐字 evidence 齐备），`dropped=0`。
- **追问闭环**：`select_next` 在动态目标挂于当前活动 offer（规则通道派生或本地 offer 场景）时给出 `tier=2 reason=stay_on_active_offer_required focus=…:hidden_management_fee is_dynamic=True`（首次运行实际输出）；supplier 作用域派生则在活动 offer 静态 REQUIRED 目标补齐后由 Tier 3 接管追问（`d4.focus_goal.field_id == "hidden_shipping_restriction"`，单测锁定）。

## 6. 验收对照（SPEC §2.2 T7.1）

| 验收项 | 状态 |
| --- | --- |
| `GoalLedger.add_dynamic_goal(...)` + 上限 3 条防发散 | ✅ §3.1，单测 ② |
| `StateReducer` 处理 `SUB_GOAL_SPAWNED`、优先级 REQUIRED、Tier 2 自动优先追问 | ✅ §3.2-3.3，单测 ③ |
| 动态目标答完正常核销 | ✅ FIELD_OBSERVED → ANSWERED，证据链保留派生原话+答复（单测断言 evidence_history 长度 2） |
| `event_extractor` 识别计划外隐性条款并发射 `SUB_GOAL_SPAWNED`（规则+LLM 双通道，evidence 逐字） | ✅ 5 类规则 + LLM 7 种事件契约，单测 ④ + 真实冒烟 |
| `web_voice_bridge` 兼容 `MINIMAX_VOICE` 与 `MINIMAX_TTS_SPEED`，缺 key 不改默认行为 | ✅ 单测 9 项 |
| 0-Token 单测覆盖派生/上限/Tier2 追问核销/4 类话术/环境变量 | ✅ 26 项全过 |
| 真实 LLM 冒烟 1 次（<¥0.5，无外呼） | ✅ §5，¥0.0027 |

## 7. 遗留风险与说明

1. **`ci-inquiry-v2.sh --domain brain` 未执行**：`docs/spec/tasks/brain.md` 要求跑通该脚本，但 orchestrator 明确禁止运行共享 CI 脚本（另一 worker 正并行编辑同工作树，会产生越界/假阳性干扰）。已用等价的直接 unittest 命令覆盖 brain 域测试（新增 26 + 回归 12 全绿），请 Main 域在合流后统一跑 CI 终验。
2. **`tts_daemon.py` 未同步别名**：`web/lib/inquiry-v2/python_bridge/tts_daemon.py` 也读 `MINIMAX_VOICE_ID`，不在 brain 域授权前缀内，本任务未改；若用户只配 `MINIMAX_VOICE`，语音室 TTS 守护进程仍读旧变量（web_voice_bridge 路径已兼容）。建议 orchestrator 域顺手同步一行。
3. **supplier 作用域派生的追问时序**：LLM 将泛指隐性费用挂在 `offer_id="supplier"` 时，动态目标不改变 `active_offer_id`，会在当前 offer 的静态 REQUIRED 目标之后由 Tier 3 追问（Tier 1-4 层级纪律不被打破）。规则通道与提示词均引导挂到具体 offer（就近追问），属可接受时序而非丢失；如需「跨级插队」需 Main 域裁决。
4. **动态目标计入 progress_counts 分母**：`is_dynamic` 目标非 `is_alternative`，会进入 `progress_counts`/wrapup 统计（UI 进度分母略增）。语义上正确（确需追问），前端展示「⚡新派生追问」时按 `is_dynamic` 过滤即可（T7.3 前端任务范围）。
5. **未运行/未修改其他共享测试**：`tests/inquiry/` 仅新增两个文件；`test_schemas.py`（Wave 0 契约）所测字段未被触碰，理论零影响。
