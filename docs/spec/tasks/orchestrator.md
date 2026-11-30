# 子域任务卡：Orchestrator & Report 域（Milestone 2 · T2.2）

- **所属分支**：`wt/orchestrator`
- **允许修改目录**：见 `docs/spec/OWNERSHIP.json` 中 `domains.orchestrator.allowed_prefixes`（**严禁修改 `services/inquiry/schemas/`、`goal_manager/`、`web/`**）
- **任务目标**：打通「通话结束 → 自动出表并写飞书多维表格」，字段对齐 `web/lib/feishu-schema.ts`（只读参照，**不得修改 web/**）。

## Main 域已备条件
- `lark-cli` 已安装（`~/.nvm/versions/node/v24.14.0/bin/lark-cli`）；
- **注意**：`.env` 当前**无** `LARK/FEISHU` 凭证——按下方分级验收执行，勿因凭证阻塞交付。

## 具体任务项
1. **飞书写入层**：在 `services/inquiry/compare/` 新增 `feishu_writer.py`：输入比价引擎产物（四格比价表 + `CallResult`），输出多维表格记录（字段名/类型对齐 `web/lib/feishu-schema.ts`，含原话溯源列与「待跟进清单」）；底层走 `lark-cli` 子进程或其 SDK，封装成可 mock 的 client 接口。
2. **自动出表链路**：`main_agent/` 任务循环在收到完整 `CallResult`（或 `followup_required` 判定）后自动调用写入层，一条命令即可「通话结束 → 飞书出表」。
3. **测试**：`tests/inquiry/test_verifier_compare.py` 增补 0-token 用例（字段映射、原话列透传、`followup_required=True` 进待跟进、CSV 与飞书记录一致性；client mock，不打真实 API）。

## 分级验收（按凭证实况择一）
- **A（lark-cli 已登录有效）**：真实写一张多维表格冒烟成功，报告贴真实 table URL 与记录截图/文本；
- **B（凭证缺失）**：mock 层全绿 + dry-run 输出模拟记录 JSON；报告单列「**需要用户提供的凭证清单与开通步骤**」（如：飞书开放平台 app_id/app_secret、多维表格 app_token、`lark-cli auth login` 操作），交 Main 域转用户，**不得因此卡住代码交付**。

## 验收与交付
1. `bash scripts/ci-inquiry-v2.sh --domain orchestrator` 全绿；
2. 报告写 `docs/spec/reports/orchestrator-m2-feishu-writer.md`，`git push origin wt/orchestrator`。

## 军团韧性（M1 教训）
- 遇 API 429 限流：等待 ≥60s 再续，勿连续重试烧配额；
- 不做真实外呼、不打真实电话号码；外部 API 全部可 mock、可 dry-run。
