# 子域任务卡：Discovery 域（Milestone 2 · T2.3 · 已激活）

- **所属分支**：`wt/discovery`
- **允许修改目录**：见 `docs/spec/OWNERSHIP.json` 中 `domains.discovery.allowed_prefixes`（**严禁修改 `services/inquiry/schemas/`、`phone_agent/`、`web/`**）
- **任务目标**：实现供应商自主发现流水线 **Search → 正文剪枝 Extract → 号码来源核验 Verify → 去重留痕 → 封闭分类标记**，产出标准 `list[SupplierRef]` 供 `compile_call_tasks()` 直接消费。

## 封闭分类（只允许这 4 类）
`实体租赁` / `纯代理` / `云算力` / `仅售机`

## 具体任务项
1. **流水线**：`services/inquiry/tools/discovery.py` 实现五步流水线；搜索关键词由品类 profile 派生（工作站租赁/空压机采购各一组），**禁止在引擎里写死"工作站"字样判断**（跨场景红线，见 00-MODULE-MAP §4）。
2. **三表留痕**：候选表（原始命中）/ 来源表（URL + 抓取时间 + 号码出处页）/ 去重表（合并依据，如同号码/同公司名归一）——落盘为结构化 JSON，每条 `SupplierRef` 可回溯到来源页 URL。
3. **号码核验**：仅保留座机/400/可外呼号码格式合规项，标注来源页；无号码来源的候选丢弃。
4. **礼貌抓取**：限速（如 ≥3s/请求）+ 明确 UA + 失败重试上限，报告里写明遵守项。
5. **测试**：`tests/inquiry/test_discovery.py` 用本地 fixture HTML（自建样例页，不打真实搜索）覆盖：正文剪枝、号码提取、去重合并、分类边界（云算力 vs 实体租赁）、`SupplierRef` 契约（能被 `compile_call_tasks` 消费）。

## 分级验收
- **A（外部搜索可用）**：跑一次真实「深圳 GPU 工作站租赁」搜索→出 ≥5 个核验通过的 `SupplierRef`；
- **B（搜索 API/凭证缺失）**：fixture 全流程全绿 + dry-run 输出样例 JSON；报告单列「需要用户提供的搜索 API 凭证与预算」，不得卡住代码交付。

## 验收与交付
1. `bash scripts/ci-inquiry-v2.sh --domain discovery` 全绿；
2. 报告写 `docs/spec/reports/discovery-m2-supplier-pipeline.md`，`git push origin wt/discovery`。

## 军团韧性（M1 教训）
- 遇 API 429 限流：等待 ≥60s 再续；抓取失败礼貌退避，勿对目标站高频重试。
