# 交付报告 · Orchestrator 域 M4-T4.1（跨场景动态 Schema 编译 + 飞书一键写表）

- **分支**：`wt/orchestrator`（基于 `origin/feat/inquiry-agent-v2` rebase 后提交）
- **任务卡**：`docs/spec/tasks/orchestrator.md` · Milestone 4 · T4.1
- **日期**：2026-11-30
- **结论**：两项交付全部完成——`parse_requirement_universal` 动态编译（Profile 优先 + live LLM 现场编译 + 1 次错误回喂重试 + 确定性兜底）与 `publish_call_results_to_feishu` 一键写表（缺凭证优雅降级）；**验收第 2 条「真实 LLM 实测全新行业」已用 qwen-flash 实测 2 个全新行业一次通过**；CI 四道门禁全绿；未修改 `web/`、`schemas/`、`goal_manager/`。

---

## 1. 改动文件清单

`git diff --stat origin/feat/inquiry-agent-v2 -- services tests`：

```text
 services/inquiry/main_agent/__init__.py    |  21 +-
 services/inquiry/main_agent/auto_report.py | 122 +++++++-
 services/inquiry/main_agent/intake.py      | 447 +++++++++++++++++++++++++++++
 tests/inquiry/test_main_agent.py           | 258 ++++++++++++++-
 tests/inquiry/test_verifier_compare.py     |  92 ++++-
 5 files changed, 934 insertions(+), 6 deletions(-)
```

### 行为变化明细

**`services/inquiry/main_agent/intake.py`（T4.1-1 跨场景动态编译）**

- `parse_requirement_universal(user_text, *, mode="live"|"offline", user_overrides=None, llm_complete=None, fallback_to_template=True) -> IntakeResult` 三条路径：
  1. **Profile 命中**：`match_known_profile()` 关键词表（工作站/4070/4090/5080 → `workstation_rental`；空压机/螺杆机/压缩机 → `equipment_purchase`）命中即走 M1 确定性 intake，`matched_profile=<profile_id>`，0-token；
  2. **未命中 + `mode="offline"`**：确定性通用模板 `_compile_universal_template`（6 个固定字段：资格根字段→规格→含税价→供应量→交付→付款质保，`transaction_type` 按关键词粗判 rental/custom_manufacturing/service/purchase，城市正则入 constraints），`matched_profile=None`，0-token；
  3. **未命中 + `mode="live"`**：`llm_complete`（必填，测试注入 fake 保持 0-token；缺失抛 `ValueError` 明确提示）按 `build_dynamic_compile_prompt()` 输出完整编译 JSON → `UniversalCompileDraft` Pydantic 严格校验（snake_case id、scope/priority/value_type/transaction_type 枚举）→ `validate_dynamic_spec` 结构校验（字段 4~8、id 唯一、恰好 1 个 supplier scope 无依赖根字段、depends_on 引用合法）→ **失败时把错误前 600 字回喂重试恰好 1 次**；两次均失败时 `fallback_to_template=True` 降级通用模板（`parser_source="offline"`），`False` 抛 `LLMIntakeError`。
- `IntakeResult` 新增 `matched_profile: str | None`（默认 None，序列化向后兼容）。
- `internal_budget` 路由保持：动态编译产物中 budget 永远进 `spec.internal_budget`，不落 `constraints`/`captured_constraints`。
- 动态 spec 的 `task_id` 确定性生成：`universal_` + md5(需求原文) 前 8 位；`profile_id="universal"`；可直接 `CallTaskSpec.from_inquiry_task()` → `GoalLedger.from_call_task()`（goals 数 == 字段数，已实测）。
- 新增公开符号：`SpecValidationError`、`UniversalCompileDraft`、`build_dynamic_compile_prompt`、`match_known_profile`、`validate_dynamic_spec`（均已从 `main_agent/__init__.py` 导出）。

**`services/inquiry/main_agent/auto_report.py`（T4.1-2 飞书一键写表）**

- `publish_call_results_to_feishu(inquiry_spec, call_results, ranked_rows, *, client=None, env=None, category=None, call_time_ms=None, supplier_phones=None, workbench_url=None, run_compare=False) -> dict`：
  - 一次活对话的**多通** `CallResult` 逐通构建通话记录（共享同一份 `ranked_rows` 按 `(offer_id, term_months)` 配对）+ 每通一行任务表记录，复用 M2 `feishu_writer` 全部构建层，字段契约不变；
  - 返回 `{ok, tasks_written, calls_written, wiki_url, mode, message, followup_items, records}`；
  - `wiki_url` 按 `FEISHU_BASE_APP_TOKEN` + `LARK_CALLS_TABLE_ID` 拼多维表格直达链接（缺表 ID 时为 None）；
  - **优雅降级两态**：凭证缺失（`LARK_CALLS_TABLE_ID`/`LARK_TASKS_TABLE_ID`）→ dry-run 收集全量记录、`ok=False` + 中文 `message` 写明缺哪些键与如何配置；client 写入抛错（如 lark-cli 权限/限流）→ 捕获为 `ok=False` + `message`，**两种情况都不抛未捕获异常**；
  - 注入 `client`（测试/内嵌 dry-run）即视为可用，`ok=True`。
- 品类解析 `_category_from_spec`：`spec.constraints["category"]` 优先，否则默认「研发计算设备」。

## 2. 自动化测试实证

新增 **14 个 0-token 用例**（`test_main_agent.py` +10、`test_verifier_compare.py` +4），全部 mock/注入，不打任何真实 API：

- Profile 命中：工作站/空压机关键词 → `matched_profile` 正确且行为与 M1 intake 一致；
- **验收第 1 条主用例**：`test_live_mock_llm_compiles_cleaning_service`——「深圳办公室每日保洁月度报价」Mock LLM 返回 5 字段编译 JSON → Pydantic + `validate_dynamic_spec` 通过 → `CallTaskSpec.from_inquiry_task` → `GoalLedger.from_call_task()` 实例化 5 goals；order/depends_on 逐项断言；
- 错误回喂：第一次坏输出 → 第 2 次 prompt 含「上一次编译失败原因」→ 编译成功，LLM 恰好调用 2 次；
- 双失败兜底：两次坏输出 → 通用模板接管（`parser_source="offline"`）；`fallback_to_template=False` → `LLMIntakeError`；
- `validate_dynamic_spec` 四类坏契约（字段 <4 / depends_on 幽灵引用 / 双根字段 / id 重复）逐一拒绝；
- offline 通用模板（保洁 → service、城市捕获、task_id 确定性）、`match_known_profile` 词表、live 缺 llm_complete 报错、internal_budget 不落 constraints；
- 一键写表：注入 client 两通电话 → 2 任务行 + N 通话行、共享比价配对、电话透传；无凭证 → `ok=False` + 明确 message + dry-run 记录可预览；client 抛错 → 捕获进 message 不上抛；wiki_url 拼接与品类透传。

```text
$ bash scripts/ci-inquiry-v2.sh --domain orchestrator
=== [1/4] Ownership Guard (domain=orchestrator) ===
[OK] Checked 5 changed file(s); 0 ownership violations.
=== [2/4] Compile & V2 Inquiry Test Suite ===
Ran 128 tests in 1.434s
OK (skipped=3)
=== [3/4] Baseline Zero-Regression Guard ===
Ran 9 tests in 0.849s   OK   (test_preflight)
Ran 8 tests in 0.001s   OK   (test_realtime_control)
17 passed                    (node scripts/test-templates.cjs)
=== [4/4] Offline E2E Walking Skeleton Smoke Check ===
[OK] All gates passed for domain=orchestrator.
```

### 真实 LLM 实测（验收第 2 条，qwen-flash 一次通过）

`.env` 既有凭证（`DASHSCOPE_API_KEY`，dashscope compatible-mode），DeepSeek 通道返回 402 Payment Required（余额不足）后切换 qwen-flash。实测脚本 `/tmp/m4_live_compile_smoke.py`，`parse_requirement_universal(mode="live", llm_complete=真实 HTTP 调用)`，两次编译均**未触发重试**、`GoalLedger.from_call_task()` 全部实例化成功：

| 全新行业 | 耗时 | transaction_type | 字段 | 澄清 | 摘要 |
|---|---|---|---|---|---|
| 深圳办公室每日保洁月度报价（约300平米） | 9.0s | service | 8 个（supplier 资质根字段 → 频次→人数→时长→月报价→合同期→附加服务→付款） | 3 个（频次/人数/额外服务） | constraints 空；8 goals |
| 东莞 CNC 定制加工 50 件铝合金零件（急单） | 9.6s | custom_manufacturing | 8 个（产能根字段→最快交付→单价→总价→牌号→表面处理→交货方式） | 3 个（交期/牌号/氧化） | constraints 提取 `urgent_delivery=True`；8 goals |

节选（保洁场景字段链）：

```text
-  10 supplier_qualification  supplier required  dep=[]                       是否具备本地服务资质
-  50 price_per_month         offer    required  dep=['service_hours_per_day', 'staff_count_per_shift']  月度报价
-  80 payment_terms           offer    preferred dep=['contract_term']        付款方式
GoalLedger.from_call_task() OK: 8 goals instantiated
```

## 3. M0 Schema 变更诉求

无。动态编译严格复用 M0 既有 `InquiryTaskSpec`/`SubjectSpec`/`FieldSpec` 契约与枚举；`IntakeResult.matched_profile` 是 orchestrator 域自有模型（`main_agent/intake.py`）的字段新增，不影响 `schemas/`。

## 4. 遗留风险与下一步建议

1. **LLM 编译质量依赖 prompt 约束**：`constraints` 提取不稳定（保洁场景漏掉 `delivery_city`，城市只留在 objective 里）。建议 T4.2/T4.3 接入后若发现澄清轮次偏多，在 `build_dynamic_compile_prompt` 增补「城市/数量类约束必须落入 constraints」的 few-shot 示例。
2. **编译耗时 ~9s（qwen-flash 无 thinking）**：可接受于 intake 阶段（一次性），但不要放进逐轮路径；workbench T4.3 的 intake API 建议对 live 模式加 loading 态。
3. **DeepSeek 通道 402 Payment Required**：`.env` 的 `LLM_PROVIDER=deepseek` 余额不足，dashscope qwen-flash 可用；接入 live 链路前需充值或把 `LLM_MODEL` 切 `qwen-flash`。
4. **真实写入飞书仍未验证**：与 M2 相同，`LARK_*` 表 ID 凭证未配置；一键写表已在 mock/dry-run/异常捕获三态覆盖，凭证就绪后跑一次 `publish_call_results_to_feishu` 真写冒烟即可升级 A 级。
5. **动态 spec 无 `internal_scoring` 权重定制**：沿用默认 60/40；服务类场景若要按「报价+响应速度」打分，需要后续在编译 payload 中开放权重字段（涉及 M0 语义，暂不动）。
6. **多通电话共享 ranked_rows 的前提**：`offer_id` 全局唯一；workbench T4.3 若按「每供应商独立 call_task」组织，offer_id 冲突时需要先加前缀（建议在 T4.3 合并阶段处理）。
