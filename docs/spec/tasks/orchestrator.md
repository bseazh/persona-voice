# 子域任务卡：Orchestrator & Report 域（Milestone 4 · T4.1）

- **所属分支**：`wt/orchestrator`
- **必读 SPEC**：`docs/spec/M4-live-agent-and-web-voice.md` 第 2.1 节、`docs/spec/OWNERSHIP.json`
- **允许修改目录**：`services/inquiry/main_agent/`、`services/inquiry/verifier/`、`services/inquiry/compare/`、`tests/inquiry/test_main_agent.py`、`tests/inquiry/test_verifier_compare.py`、`docs/spec/reports/orchestrator-*`（**严禁修改 `schemas/` 或 `web/`**）

## 任务目标
1. **跨场景动态 Schema 编译（`services/inquiry/main_agent/intake.py`）**：
   - 新增 `parse_requirement_universal(user_text, *, mode="live"|"offline", user_overrides=None) -> IntakeResult`；
   - 优先匹配已有精调 Profile（`workstation_rental` / `equipment_purchase`）；
   - 未命中时，在 `mode="live"` 下调用真 LLM 现场动态编译合法的 `InquiryTaskSpec` + `FieldSpec`（含 `depends_on`/`order`/`scope`），经过 Pydantic 校验与 1 次错误回喂重试，保证可直接交给 `GoalLedger.from_call_task()` 运行。
2. **飞书一键写入接口（`services/inquiry/main_agent/auto_report.py`）**：
   - 新增 `publish_call_results_to_feishu(inquiry_spec, call_results, ranked_rows) -> dict`，复用 `compare/feishu_writer.py`，返回 `{ok, tasks_written, calls_written, wiki_url}`，缺凭证时优雅降级。

## 验收与交付
1. 补充 0-Token 单测验证全新行业（如「深圳办公室保洁月度报价」）动态编译并通过 `GoalLedger` 实例化；
2. 跑通 `bash scripts/ci-inquiry-v2.sh --domain orchestrator`；
3. 写标准交付报告 `docs/spec/reports/orchestrator-m4-dynamic-schema-feishu.md` 并 `git push origin wt/orchestrator`。
