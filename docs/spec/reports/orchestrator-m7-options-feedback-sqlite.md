# Orchestrator 域 · M7/T7.2 选项卡澄清 + 跨通话反馈顾问 + SQLite Checkpointer · 交付报告

> 任务卡：`docs/spec/tasks/orchestrator.md`（Milestone 7 · T7.2）  
> SPEC：`docs/spec/M7-universal-ux-feedback-and-checkpointing.md` 第 2.2 节  
> 日期：2026-12-01  

---

## 1. 改动文件清单

全部改动严格落在 `OWNERSHIP.json` 允许前缀内（`services/inquiry/main_agent/`、`services/inquiry/runtime/`、`tests/inquiry/` 仅新增、`docs/spec/reports/orchestrator-*`），未修改 `services/inquiry/schemas/`、未修改任何既有测试文件与 `scripts/ci-inquiry-v2.sh`，仓库内无任何 `data/*.db` 残留。

| 文件路径 | 类型 | 核心改动说明 |
|---|---|---|
| `services/inquiry/main_agent/intake.py` | 修改 | 1) `ClarificationQuestion` / `LLMClarification` 扩展 `selection_mode: "single"\|"multi"`、`options: list[str]`（统一归一化为 3~4 个精选选项）、`allow_custom: bool = True`；2) 内置 `workstation_rental` 与未知行业（保洁/CNC/团建/采购/租赁/服务及任意自由文本）均产出带选项的澄清卡；3) 新增 `apply_edited_fields()` 并在 `parse_requirement` / `parse_requirement_llm` / `parse_requirement_universal` / `apply_clarification_answers` 支持 `edited_fields` 增删改目标字段（兼容 dict patch / chip toggle list / 全量替换 list，自动保护根资格字段并修复悬空 `depends_on`）；4) 修复 `apply_clarification_answers` 对 `profile_id == "universal"` 的多轮追问支持 |
| `services/inquiry/main_agent/feedback_advisor.py` | 新建 | 实现 `FeedbackSuggestion(id, title, reason, action_type, payload)`、`analyze_call_feedback(inquiry_spec, completed_results, *, dynamic_goals=None)`（提炼计划外替代型号 `add_subject`、动态派生 `is_dynamic` 隐性费用/限制 `add_field`、普遍缺货或短租拒单 `relax_constraint`）、`apply_feedback_suggestions(inquiry_spec, accepted_ids, suggestions)`（返回 `task_revision + 1` 新版 `InquiryTaskSpec` 并内置 `compile_call_tasks` 编译校验）与 `recompile_remaining_call_tasks()` |
| `services/inquiry/main_agent/__init__.py` | 修改 | 导出 `apply_edited_fields`、`FeedbackSuggestion`、`analyze_call_feedback`、`apply_feedback_suggestions`、`recompile_remaining_call_tasks` |
| `services/inquiry/runtime/__init__.py` | 新建 | 导出 Checkpointer 公共接口与常量 |
| `services/inquiry/runtime/checkpointer.py` | 新建 | 零配置纯标准库 `sqlite3` 持久化引擎 `SQLiteCheckpointer`（默认路径 `data/inquiry-v2.db`，支持 `INQUIRY_DB_PATH` 环境变量与显式 `db_path` 覆写），建表 `inquiry_tasks` / `supplier_sessions` / `task_revisions`，暴露 `save_task` / `list_tasks` / `load_task` / `save_session` / `load_sessions` / `append_revision` / `load_revisions` / `restore_checkpoint` 及模块级封装函数 |
| `tests/inquiry/test_intake_options.py` | 新建 | 10 条 0-Token 单测：内置 Profile 与 6 类未知行业选项卡、多轮澄清、LLM 选项归一化、3 种 `edited_fields` 增删改与编译 |
| `tests/inquiry/test_feedback_advisor.py` | 新建 | 8 条 0-Token 单测：替代型号（RTX 5080）、`is_dynamic` 隐性费用（transcript / GoalInstance / unresolved_goals）、缺货与短租拒单、版本 +1、重编译隔离校验与 `term_months` 同步 |
| `tests/inquiry/test_checkpointer.py` | 新建 | 4 条 0-Token 单测：3 张表结构校验、`:memory:` 全 CRUD、跨实例重启断点恢复（含 rev1→rev2 升级与会话还原）、`INQUIRY_DB_PATH` 环境变量覆写（全用 `:memory:` / `tempfile`） |
| `docs/spec/reports/orchestrator-m7-options-feedback-sqlite.md` | 新建 | 本交付报告 |

---

## 2. 自动化测试通过日志（0-Token 实测）

执行命令：
```bash
/Users/Apple/Documents/Project/persona-voice/.venv-agent/bin/python -m unittest \
  tests.inquiry.test_intake_options \
  tests.inquiry.test_feedback_advisor \
  tests.inquiry.test_checkpointer \
  tests.inquiry.test_main_agent -v
```

真实运行输出（新增 22 条 + 既有回归 30 条 = 共 52 条全绿，耗时 0.026s）：
```text
test_apply_clarification_answers_with_edited_fields_and_compile (tests.inquiry.test_intake_options.EditedFieldsTests.test_apply_clarification_answers_with_edited_fields_and_compile) ... ok
test_chip_toggle_delta_list_via_parse_requirement_universal (tests.inquiry.test_intake_options.EditedFieldsTests.test_chip_toggle_delta_list_via_parse_requirement_universal) ... ok
test_dict_patch_add_remove_update_fields (tests.inquiry.test_intake_options.EditedFieldsTests.test_dict_patch_add_remove_update_fields) ... ok
test_field_spec_instance_accepted_in_edited_fields (tests.inquiry.test_intake_options.EditedFieldsTests.test_field_spec_instance_accepted_in_edited_fields) ... ok
test_full_list_replacement_preserves_root_and_rewires_dangling_deps (tests.inquiry.test_intake_options.EditedFieldsTests.test_full_list_replacement_preserves_root_and_rewires_dangling_deps) ... ok
test_llm_clarification_normalizes_sparse_options_and_preserves_multi_mode (tests.inquiry.test_intake_options.StructuredOptionCardTests.test_llm_clarification_normalizes_sparse_options_and_preserves_multi_mode) ... ok
test_universal_live_empty_clarifications_backfills_option_cards (tests.inquiry.test_intake_options.StructuredOptionCardTests.test_universal_live_empty_clarifications_backfills_option_cards) ... ok
test_unknown_industries_all_emit_option_cards (tests.inquiry.test_intake_options.StructuredOptionCardTests.test_unknown_industries_all_emit_option_cards) ... ok
test_unknown_industry_multi_round_clarification_narrows_cards (tests.inquiry.test_intake_options.StructuredOptionCardTests.test_unknown_industry_multi_round_clarification_narrows_cards) ... ok
test_workstation_rental_offline_cards_have_options_and_modes (tests.inquiry.test_intake_options.StructuredOptionCardTests.test_workstation_rental_offline_cards_have_options_and_modes) ... ok
test_detects_alternative_model_stockout_and_dynamic_hidden_fee (tests.inquiry.test_feedback_advisor.FeedbackAdvisorAnalyzeTests.test_detects_alternative_model_stockout_and_dynamic_hidden_fee) ... ok
test_detects_dynamic_goals_from_goal_instance_and_dict_payload (tests.inquiry.test_feedback_advisor.FeedbackAdvisorAnalyzeTests.test_detects_dynamic_goals_from_goal_instance_and_dict_payload) ... ok
test_detects_unknown_unresolved_goal_and_short_term_refusal (tests.inquiry.test_feedback_advisor.FeedbackAdvisorAnalyzeTests.test_detects_unknown_unresolved_goal_and_short_term_refusal) ... ok
test_no_suggestions_on_clean_completed_call (tests.inquiry.test_feedback_advisor.FeedbackAdvisorAnalyzeTests.test_no_suggestions_on_clean_completed_call) ... ok
test_apply_all_suggestions_bumps_revision_and_recompiles_remaining (tests.inquiry.test_feedback_advisor.FeedbackAdvisorApplyTests.test_apply_all_suggestions_bumps_revision_and_recompiles_remaining) ... ok
test_empty_accepted_ids_keeps_revision_unchanged (tests.inquiry.test_feedback_advisor.FeedbackAdvisorApplyTests.test_empty_accepted_ids_keeps_revision_unchanged) ... ok
test_partial_acceptance_only_applies_selected_suggestion (tests.inquiry.test_feedback_advisor.FeedbackAdvisorApplyTests.test_partial_acceptance_only_applies_selected_suggestion) ... ok
test_relax_rental_terms_syncs_offer_term_dimensions (tests.inquiry.test_feedback_advisor.FeedbackAdvisorApplyTests.test_relax_rental_terms_syncs_offer_term_dimensions) ... ok
test_checkpoint_recovery_across_reopen_with_feedback_upgrade (tests.inquiry.test_checkpointer.SQLiteCheckpointerTests.test_checkpoint_recovery_across_reopen_with_feedback_upgrade) ... ok
test_env_var_override_and_module_level_wrappers (tests.inquiry.test_checkpointer.SQLiteCheckpointerTests.test_env_var_override_and_module_level_wrappers) ... ok
test_full_crud_on_memory_db (tests.inquiry.test_checkpointer.SQLiteCheckpointerTests.test_full_crud_on_memory_db) ... ok
test_schema_creates_exact_three_tables_and_columns (tests.inquiry.test_checkpointer.SQLiteCheckpointerTests.test_schema_creates_exact_three_tables_and_columns) ... ok
test_build_intake_prompt_contains_profile_contract_and_history (tests.inquiry.test_main_agent.LLMIntakeTests.test_build_intake_prompt_contains_profile_contract_and_history) ... ok
test_llm_clarifications_capped_at_three (tests.inquiry.test_main_agent.LLMIntakeTests.test_llm_clarifications_capped_at_three) ... ok
test_llm_client_exception_wrapped_in_strict_mode (tests.inquiry.test_main_agent.LLMIntakeTests.test_llm_client_exception_wrapped_in_strict_mode) ... ok
test_llm_constraints_merge_with_offline_detection (tests.inquiry.test_main_agent.LLMIntakeTests.test_llm_constraints_merge_with_offline_detection) ... ok
test_llm_extracts_free_text_compressor_constraints (tests.inquiry.test_main_agent.LLMIntakeTests.test_llm_extracts_free_text_compressor_constraints) ... ok
test_llm_fenced_json_is_parsed (tests.inquiry.test_main_agent.LLMIntakeTests.test_llm_fenced_json_is_parsed) ... ok
test_llm_garbage_falls_back_to_offline (tests.inquiry.test_main_agent.LLMIntakeTests.test_llm_garbage_falls_back_to_offline) ... ok
test_llm_intake_spec_compiles_safe_call_tasks (tests.inquiry.test_main_agent.LLMIntakeTests.test_llm_intake_spec_compiles_safe_call_tasks) ... ok
test_llm_strict_mode_raises_llm_intake_error (tests.inquiry.test_main_agent.LLMIntakeTests.test_llm_strict_mode_raises_llm_intake_error) ... ok
test_answer_override_beats_default (tests.inquiry.test_main_agent.MultiRoundIntakeTests.test_answer_override_beats_default) ... ok
test_answers_narrow_remaining_questions (tests.inquiry.test_main_agent.MultiRoundIntakeTests.test_answers_narrow_remaining_questions) ... ok
test_follow_up_text_updates_stock_policy_and_budget_survives (tests.inquiry.test_main_agent.MultiRoundIntakeTests.test_follow_up_text_updates_stock_policy_and_budget_survives) ... ok
test_intake_result_serialization_roundtrip (tests.inquiry.test_main_agent.MultiRoundIntakeTests.test_intake_result_serialization_roundtrip) ... ok
test_purchase_profile_multi_round_passthrough (tests.inquiry.test_main_agent.MultiRoundIntakeTests.test_purchase_profile_multi_round_passthrough) ... ok
test_full_constraints_captured_without_questions (tests.inquiry.test_main_agent.OfflineIntakeTests.test_full_constraints_captured_without_questions) ... ok
test_internal_budget_stays_out_of_compiled_call_tasks (tests.inquiry.test_main_agent.OfflineIntakeTests.test_internal_budget_stays_out_of_compiled_call_tasks) ... ok
test_stock_policy_preferred_keyword (tests.inquiry.test_main_agent.OfflineIntakeTests.test_stock_policy_preferred_keyword) ... ok
test_unknown_profile_raises (tests.inquiry.test_main_agent.OfflineIntakeTests.test_unknown_profile_raises) ... ok
test_vague_rental_request_asks_three_clarifications (tests.inquiry.test_main_agent.OfflineIntakeTests.test_vague_rental_request_asks_three_clarifications) ... ok
test_internal_budget_routes_into_spec_not_constraints (tests.inquiry.test_main_agent.UniversalIntakeTests.test_internal_budget_routes_into_spec_not_constraints) ... ok
test_live_falls_back_to_template_after_two_failures (tests.inquiry.test_main_agent.UniversalIntakeTests.test_live_falls_back_to_template_after_two_failures) ... ok
test_live_feedback_prompt_contains_compile_contract (tests.inquiry.test_main_agent.UniversalIntakeTests.test_live_feedback_prompt_contains_compile_contract) ... ok
test_live_mock_llm_compiles_cleaning_service (tests.inquiry.test_main_agent.UniversalIntakeTests.test_live_mock_llm_compiles_cleaning_service) ... ok
test_live_mode_requires_llm_callback (tests.inquiry.test_main_agent.UniversalIntakeTests.test_live_mode_requires_llm_callback) ... ok
test_live_retry_once_after_invalid_payload (tests.inquiry.test_main_agent.UniversalIntakeTests.test_live_retry_once_after_invalid_payload) ... ok
test_match_known_profile_keyword_table (tests.inquiry.test_main_agent.UniversalIntakeTests.test_match_known_profile_keyword_table) ... ok
test_matched_equipment_profile (tests.inquiry.test_main_agent.UniversalIntakeTests.test_matched_equipment_profile) ... ok
test_matched_workstation_profile_stays_offline (tests.inquiry.test_main_agent.UniversalIntakeTests.test_matched_workstation_profile_stays_offline) ... ok
test_offline_unknown_industry_uses_generic_template (tests.inquiry.test_main_agent.UniversalIntakeTests.test_offline_unknown_industry_uses_generic_template) ... ok
test_validate_dynamic_spec_rejects_bad_contracts (tests.inquiry.test_main_agent.UniversalIntakeTests.test_validate_dynamic_spec_rejects_bad_contracts) ... ok

----------------------------------------------------------------------
Ran 52 tests in 0.026s

OK
```

---

## 3. 博查真实寻源 A 级冒烟实证（仅搜索 API，零外呼）

复用现有 `services/inquiry/tools/discovery.py` 的 `BochaSearchProvider` + `HttpFetcher` + `DiscoveryPipeline`，从仓库根 `.env` 读取 `BOCHA_API_KEY` 完成 1 次真实寻源冒烟（全程仅调用博查 Web Search API 与目标网页礼貌抓取，未触发任何电话外呼）。

- **查询词（4 组）**：
  1. `深圳 GPU工作站 租赁`
  2. `深圳 GPU工作站 出租`
  3. `广州 工作站 租赁 电话`
  4. `深圳 电脑工作站 租赁 400 联系电话`
- **管道统计**：
  - 去重 URL：`26`
  - 抓取成功且核验通过可拨号码与分类的供应商：**`8` 家**（`实体租赁: 3`、`纯代理: 4`、`云算力: 1`、`仅售机: 0`）
  - 丢弃：`dropped_no_phone=7`、`dropped_unclassified=4`、`dropped_fetch_failed=7`
- **验收评级**：**A 级达成**（口径：真实博查搜索凭证运行 + 核验通过 `SupplierRef` ≥ 5，实得 **8** ≥ 5）
- **核验通过供应商样例（节选）**：
  1. `欢迎光临深圳市优易租赁有限公司` · `0755-25518069` · `[实体租赁]` · `http://www.syooee.com/`
  2. `电脑租赁-` · `0755-83765121` · `[实体租赁]` · `http://www.oa-center.com/list/?46_1.html`
  3. `欢迎进入广东中交建工程设备租赁有限公司` · `13922107155` · `[实体租赁]` · `http://www.lqsbzl.com/contact-24-1.html`
  4. `深圳市互联时空科技有限公司` · `0755-88848825` · `[纯代理]` · `https://www.comsz.com.cn/fuwuqizuyong.html`
  5. `组网互联专线-物理机服务器租用「域浪科技」` · `0755-82267768` · `[云算力]` · `https://www.elang.cn/`
  （其余 3 家为 `sup_fba2e13d79` / `sup_56ab59171e` / `sup_b18a016c3e`，合计 8 家均附带可拨号码与 `source_url`）

---

## 4. 遗留风险与后续对接说明（Wave 2 / Workbench）

1. **Wave 2 前端 API 接入**：`web/app/api/inquiry-v2/tasks` 与 `feedback/analyze|apply` 在 T7.3 接入时，可直接调用 `SQLiteCheckpointer` 与 `analyze_call_feedback` / `apply_feedback_suggestions`；若后端 Python 侧传入 `CallLedger` 完整状态，建议将 `ledger.goals` 一并作为 `dynamic_goals`（或随 dict result 传入）传给 `analyze_call_feedback`，可实现 `is_dynamic=True` 目标的 100% 精确透传。
2. **博查实体名清洗与工位歧义**：本次实测发现部分通用词“工作站租赁”会命中“工位出租/工程设备租赁”或企业名带“欢迎光临/欢迎进入”前缀（属于 `tools/discovery.py` 现有启发式范围，本任务按铁律只读未改 `tools/`），后续在 Discovery 域可进一步收紧实体名引导词过滤与行业负向词。
3. **SQLite 并发写入**：`SQLiteCheckpointer` 已在文件库启用 `WAL` 模式与 `busy_timeout=5000`，满足单机多进程 Next.js API + Python Worker 并发读写；若未来迁移多节点部署需替换为共享关系型数据库。
