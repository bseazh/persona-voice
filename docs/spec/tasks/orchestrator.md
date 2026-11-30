# 子域任务卡：Orchestrator & Report 域（Milestone 5 · T5.2 + T5.4）

- **所属分支**：`wt/orchestrator`
- **必读 SPEC**：`docs/spec/M5-adversarial-eval-and-audio-regression.md` 测试集 2/4、`docs/spec/OWNERSHIP.json`
- **允许修改目录**：`services/inquiry/main_agent/`、`services/inquiry/compare/`、`tests/inquiry/`（含 `l1_scenarios/cross_industry_4.json`、`test_feishu_idempotency.py`）、`docs/spec/reports/orchestrator-*`（**严禁修改 `schemas/`、`web/`、`scripts/`**）
- **前置**：M4 已合并（`parse_requirement_universal` / `publish_call_results_to_feishu` 已在主干）

## 任务目标
1. **T5.2 · 4 大全新跨行业盲测**（`tests/inquiry/l1_scenarios/cross_industry_4.json`）：
   - `C01` 办公室保洁 / `C02` CNC 铝合金定制加工 / `C03` 工业空压机（内置 Profile）/ `C04` 企业团建策划；
   - 每场景：动态编译合法 `InquiryTaskSpec` → `GoalLedger.from_call_task()` → 真实 qwen-flash 对话 3~6 轮 → 关键字段提取断言；
   - **硬门禁：4/4 全部通过；`services/inquiry/goal_manager/` 与 `services/inquiry/phone_agent/` 源码零新行业硬编码词（附 grep 自检输出）**；
   - 串行限速跑，含成本账本。
2. **T5.4 · 飞书写入幂等防重回归**（`tests/inquiry/test_feishu_idempotency.py`）：
   - Mock 幂等单测（0-Token）：同一 `call_task_id` 重复写 2 次不产生重复脏行、缺字段优雅填「待确认」、缺凭证优雅降级；
   - **真实飞书单条 `[AUTOTEST]` 读写删闭环**：写 1 条 `[AUTOTEST]` 前缀记录 → 飞书读接口核验字段落盘 → **测试结束前删除该记录并读回验证零残留**；
   - 每步操作（写入/读取/删除）前后各贴 1 条真实 API 响应 JSON 进报告。

## 验收与交付
1. 先 0-Token 后真 API；
2. 跑通 `bash scripts/ci-inquiry-v2.sh --domain orchestrator`；
3. 写标准交付报告 `docs/spec/reports/orchestrator-m5-cross-industry-feishu.md`（含 4 行业逐场景表、幂等证据、成本账本）并 `git push origin wt/orchestrator`。
