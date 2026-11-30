# 子域任务卡：Brain & QA 域（Milestone 1 · T1.3）

- **所属分支**：`wt/brain`
- **允许修改目录**：见 `docs/spec/OWNERSHIP.json` 中 `domains.brain.allowed_prefixes`（**严禁修改 `services/inquiry/schemas/` 或 `web/`**）
- **任务目标**：跑通 **L1 真实大模型 AI-vs-AI 端到端压测闭环**，验证 `OpenAICompatibleExtractor` + `OpenAICompatibleResponder` 在 12 个场景中的真实提取准确率、防幻觉与红线表现。

## 具体任务项
1. 在 `tests/inquiry/` 补充一个 `test_l1_live_eval.py`（或命令行评测脚本），支持调用 `.env` 中的 `qwen-flash` 跑完 `tests/inquiry/l1_scenarios/workstation_rental_cases.json` 全部 12 场景；
2. 针对真实大模型运行中暴露出的 `GoalEvent` 提取漏报/误报，优化 `services/inquiry/phone_agent/event_extractor.py` 的提示词与 JSON 容错重试逻辑；
3. 确保离线模式（`--mode offline`）与真实模型模式（`--mode live`）均能产出 0 虚构报价、0 预算泄露、0 越权下单的 `CallResult`。

## 验收与交付
1. 执行 `bash scripts/ci-inquiry-v2.sh --domain brain` 必须全绿；
2. 执行 `.venv-agent/bin/python scripts/run-inquiry-v2-demo.py --mode live` 并记录真实对比表与延迟/准确率统计；
3. 输出交付报告到 `docs/spec/reports/brain-m1-live-l1.md` 并 `git push origin wt/brain`。
