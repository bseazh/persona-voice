# 交付报告 · Orchestrator 域 M2-T2.2（通话结束 → 飞书多维表格自动出表）

- **分支**：`wt/orchestrator`（基于 `origin/feat/inquiry-agent-v2` rebase 后提交）
- **任务卡**：`docs/spec/tasks/orchestrator.md` · Milestone 2 · T2.2
- **日期**：2026-11-30
- **结论**：三项具体任务全部完成；`bash scripts/ci-inquiry-v2.sh --domain orchestrator` 四道门禁全绿；按**分级验收 B** 执行（真实探测确认凭证缺失，未因此阻塞交付）；未修改 `web/`、`schemas/`、`goal_manager/`。

---

## 1. 改动文件清单

`git diff --stat origin/feat/inquiry-agent-v2 -- services tests`（新增文件另列）：

```text
 services/inquiry/compare/__init__.py    |  44 +++-
 services/inquiry/main_agent/__init__.py |   5 +-
 tests/inquiry/test_verifier_compare.py  | 348 +++++++++++++++++++++++++++++++-
 3 files changed, 392 insertions(+), 5 deletions(-)
```

新增文件：

| 文件 | 说明 |
|---|---|
| `services/inquiry/compare/feishu_writer.py` | 飞书多维表格写入层（字段契约 + 记录构建 + 可 mock client） |
| `services/inquiry/main_agent/auto_report.py` | 自动出表链路（`publish_call_result` + CLI 一条命令） |

### 行为变化明细

**`services/inquiry/compare/feishu_writer.py`（T2.2-1 飞书写入层）**

- 字段契约镜像 `web/lib/feishu-schema.ts`（只读参照）：`FEISHU_CALL_FIELD_NAMES`（通话记录表 51 列）、`FEISHU_TASK_FIELD_NAMES`（询价任务表 37 列）、`CALL_RESULT_OPTIONS` / `INTENT_OPTIONS` / `QUOTE_STAGE_OPTIONS` / `CALL_CHANNEL_OPTIONS` 单选枚举；`FEISHU_BASE_APP_TOKEN` 取自 ts `FEISHU_BASE_URL`。
- 记录构建：
  - `build_call_records()`：一通电话每个报价型号一行（无型号兜底一行骨架，对齐 ts「没聊到型号也是一行」）；`RankedQuoteRow` 按 `(offer_id, term_months)` 精确配对，保证 6m/12m 行「合计」各归各位；零证据占位行不入表（带待跟进事项的占位档除外，保留回访线索）；原话溯源列「口头答复或书面资料」逐字透传 `evidence_quotes`；T1.4 四字段映射 → 「税率」/「运费及其他费用」（付款方式+发货）/「现货或定制」（库存台数）/「样机到货周期」。
  - `build_task_update()`：任务表进展节汇总（通话结果/意向/报价阶段/通话摘要/上次记录）。
  - `build_followup_items()`：`followup_required` 判定的未解决目标逐项展开 → 任务表「下一步动作」待跟进清单 + 记录行「供应商待答」。
  - 单选值全部收敛到 schema 枚举（hangup_reason→「结果」、business_match/followup→「意向」、channel→「通话方式」、报价有无→「报价阶段」），datetime 列只在有值时输出，避免真实写入因非法枚举/空时间戳失败。
- 可 mock client 接口 `FeishuWriteClient`：
  - `LarkCliFeishuClient`：`lark-cli api POST /open-apis/bitable/v1/apps/{app}/tables/{tid}/records/batch_create` 子进程封装；表 ID/app_token 来自 `LARK_TASKS_TABLE_ID` / `LARK_CALLS_TABLE_ID` / `LARK_APP_TOKEN` 环境变量，缺失即构造期报错；**429 限流退避 ≥60s 且仅重试一次**（军团韧性）。
  - `DryRunFeishuClient`：只收集 payload 不打 API，`to_json()` 输出模拟记录。
  - `make_default_client()`：凭证实况自动选择——有表 ID → 真写，缺失 → dry-run（不因凭证阻塞交付）。

**`services/inquiry/main_agent/auto_report.py`（T2.2-2 自动出表链路）**

- `publish_call_result(result, *, client=None, ...)`：完整 `CallResult`（含 `followup_required` 判定）→ 60/40 比价 → 记录构建 → 写通话记录表 + 任务表，返回 `PublishOutcome`（写入计数 + 待跟进清单 + client payload）。
- 一条命令：
  ```bash
  .venv-agent/bin/python -m services.inquiry.main_agent.auto_report --input call_result.json   # 真实产物
  .venv-agent/bin/python -m services.inquiry.main_agent.auto_report --demo --dry-run --pretty  # 内置样例冒烟
  ```
- 内置 `_demo_call_result()`：确定性样例通话（workstation 场景 + deferred 跟进），供无凭证环境全链路演示。

**导出**：`compare/__init__.py`、`main_agent/__init__.py` 增补新符号导出。

## 2. 自动化测试实证

`tests/inquiry/test_verifier_compare.py` 增补 **17 个 0-token 用例**（`FeishuWriterTests` 9 + `FeishuClientTests` 5 + `AutoReportPipelineTests` 3），client 全部 mock，**不打真实 API**：

- 字段映射：记录/任务键 ⊆ schema 字段名全集；单选值 ∈ options 枚举；
- T1.4 四字段→飞书列映射（税率 13%、月付、现货 2 台、明天发货）；
- 原话列透传：「口头答复或书面资料」逐字含 supplier 原话；
- `followup_required=True` → `build_followup_items` 非空、记录「供应商待答」、任务「意向=待跟进」+「下一步动作」；
- 租期行合计回归（6m=4800 元、12m=8400 元，防错位）；
- 空报价骨架行、未匹配电话单行（结果=明确拒绝/意向=无意向）；
- 空压机采购跨场景记录（数量 2 台、发货前付清、3月5号）；
- CSV 与飞书记录一致性（同源 `RankedQuoteRow`，月租/合计/天数逐项对应）；
- client：dry-run 收集与序列化、lark-cli batch_create 命令构造、表 ID 缺失报错、429 退避 ≥60s 单次重试、`make_default_client` 按环境选择；
- 链路：`publish_call_result` mock 端到端（calls ≥2 行 + tasks 1 行 + 电话号码透传）、`--demo --dry-run` CLI 退出码 0 且 JSON 可解析。

```text
$ bash scripts/ci-inquiry-v2.sh --domain orchestrator
=== [1/4] Ownership Guard (domain=orchestrator) ===
[OK] Checked 5 changed file(s); 0 ownership violations.
=== [2/4] Compile & V2 Inquiry Test Suite ===
Ran 72 tests in 0.076s
OK
=== [3/4] Baseline Zero-Regression Guard ===
Ran 9 tests in 0.842s   OK      (test_preflight)
Ran 8 tests in 0.001s   OK      (test_realtime_control)
17 passed                        (node scripts/test-templates.cjs)
=== [4/4] Offline E2E Walking Skeleton Smoke Check ===
[OK] All gates passed for domain=orchestrator.
```

dry-run 冒烟输出（真实命令采集，节选；全文 `/tmp/feishu-dry-run-demo.json`）：

```json
{ "mode": "dry-run", "calls_written": 4, "tasks_written": 1, "followup_items": [
  { "offer_id": "high_4090", "field_id": "delivery_time", "status": "deferred", "reason": "需查库房，下午两点回复" } ],
  "records": { "tables": { "calls": [ { "公司": "优易电脑租赁（深圳）有限公司", "任务编号": "workstation_rental_sz_001",
    "品类": "研发计算设备", "通话方式": "文字演练", "结果": "约回电", "意向": "待跟进", "报价阶段": "初步单价范围",
    "初步单价范围（币种、是否含税）": "800 元/月 × 6 个月含税", "税率": "13%（专用发票）",
    "运费及其他费用": "月付；最早 明天 发货；3 天到现场", "合计": "4800 元（押金 2000 元可退）", "现货或定制": "现货 2 台",
    "口头答复或书面资料": "4070半年租800一个月含税，开13个点专票，支持月付 / …", "供应商待答": "delivery_time：需查库房，下午两点回复" } ] } } }
```

## 3. 分级验收：B（凭证缺失）已执行 + 凭证探测实证

真实探测（只读，未写）：

```text
$ lark-cli auth status
  appId: cli_aa769cb551f85c09   identities: {bot: ready, user: missing}
$ lark-cli api GET /open-apis/bitable/v1/apps/RyDcb6yP6amvKEs4T7qcoq1enbh/tables
  code 99991672  app_scope_not_applied
  missing_scopes: ["bitable:app:readonly", "bitable:app", "base:table:read"]
```

结论：bot 身份就绪但应用未申请多维表格权限，`.env` 亦无表 ID——A 级真实写入暂不可行，按任务卡走 B 级（mock 全绿 + dry-run JSON 已产出），未卡住交付。

### 需要用户提供的凭证清单与开通步骤（转 Main 域 → 用户）

1. **开通应用权限**（管理员/开发者在开放平台操作）：
   - 打开 `https://open.feishu.cn/app/cli_aa769cb551f85c09/auth`，申请并开通 scopes：`bitable:app`（读写）、`bitable:app:readonly`、`base:table:read`（探测返回的 missing_scopes 全集）；
   - 发布应用版本使权限生效。
2. **授权应用访问目标 base**：在飞书里打开多维表格「询价任务管理」（`https://zhihui-ai.feishu.cn/base/RyDcb6yP6amvKEs4T7qcoq1enbh`）→ 右上角「…」→「更多」→「添加文档应用」，把应用 `cli_aa769cb551f85c09` 加为可编辑协作者。
3. **提供两张表的 table_id**：浏览器打开「询价任务」「通话记录」两个数据表，URL 中 `?table=tblxxxx&view=vewyyyy` 的 `tblxxxx` 即 table_id；写入 `.env`：
   ```bash
   LARK_APP_TOKEN=RyDcb6yP6amvKEs4T7qcoq1enbh   # 可省略（代码已内置默认）
   LARK_TASKS_TABLE_ID=tblxxxx
   LARK_CALLS_TABLE_ID=tblyyyy
   ```
4. **（可选，走用户身份而非 bot）**：`lark-cli auth login`（Device Flow 扫码），当前 `user: missing`；bot 身份足够写表时可跳过。
5. 凭证就绪后验证命令：`.venv-agent/bin/python -m services.inquiry.main_agent.auto_report --demo`（不带 `--dry-run`，真实写入一通样例记录），即可升级 A 级验收。

## 4. M0 Schema 变更诉求

无。写入层仅消费既有 `CallResult` / `OfferQuote` / `RankedQuoteRow`，字段契约镜像自 `web/lib/feishu-schema.ts`。

## 5. 遗留风险与下一步建议

1. **字段映射语义有取舍**：`payment_terms` 落「运费及其他费用」、库存台数落「现货或定制」，schema 无精确对应列；如后续新建 T1.4 专用列（如「付款方式」「现货台数」），只需改 `feishu_writer.py` 的映射与字段常量，Main 域同步 ts 即可。
2. **demo JSON 的「合计」含押金备注**：`total_cost + refundable_deposit` 拼进文本列，人工复核时注意口径（CSV 列仍是纯数字）。
3. **真实写入未验证**：`batch_create` 的 429/权限错误分支由 fake runner 覆盖，真实 lark-cli 行为在凭证就绪后需一次冒烟（报告第 3 节命令）。
4. **429 退避为同步 sleep**：60s 阻塞调用线程；接入 L2/L3 实时链路时建议改为后台任务队列。
5. **逐字稿列截断 40 轮**：超长通话尾部丢弃，如需完整留档建议后续接飞书云文档附件（schema「逐字稿」为 attachment 类型，当前写的是 text 预览）。
