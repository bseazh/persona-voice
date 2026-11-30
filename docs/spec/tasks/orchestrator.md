# 子域任务卡：Orchestrator & Report 域（Milestone 1 · T1.4）

- **所属分支**：`wt/orchestrator`
- **允许修改目录**：见 `docs/spec/OWNERSHIP.json` 中 `domains.orchestrator.allowed_prefixes`（**严禁修改 `services/inquiry/schemas/` 或 `goal_manager/`**）
- **任务目标**：升级 Agent A `intake.py` 支持真实 LLM 需求理解与自然澄清，并完善 `grounded_verifier.py` 对发票类型、押金、付款方式与售后条款的结构化提取。

## 具体任务项
1. 在 `services/inquiry/main_agent/intake.py` 增加可选的 LLM 澄清解析器（默认保留确定性离线解析供 0-Token 单测使用），支持任意自由文本需求提取关键约束与最多 3 个澄清问题；
2. 在 `services/inquiry/verifier/grounded_verifier.py` 补全 `invoice_type`、`payment_terms`、`stock_quantity`、`earliest_ship_date` 的原话核验提取；
3. 编写 `tests/inquiry/test_main_agent.py` 和 `tests/inquiry/test_verifier_compare.py` 覆盖工作站租赁 + 空压机采购跨场景。

## 验收与交付
1. 执行 `bash scripts/ci-inquiry-v2.sh --domain orchestrator` 必须全绿；
2. 输出交付报告到 `docs/spec/reports/orchestrator-m1-intake-verifier.md` 并 `git push origin wt/orchestrator`。
