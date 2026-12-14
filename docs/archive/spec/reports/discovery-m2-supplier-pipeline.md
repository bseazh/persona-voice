# Discovery 域 · M2/T2.3 供应商自主发现流水线 · 交付报告

> 分支 `wt/discovery` · 基线 `origin/feat/inquiry-agent-v2` · 2026-11-30
> 任务卡：`docs/spec/tasks/discovery.md`（Milestone 2 · T2.3）

## 1. 改动文件清单

```
 services/inquiry/tools/__init__.py            |  40 +
 services/inquiry/tools/discovery.py           | 823 +
 tests/inquiry/test_discovery.py               | 544 +
 docs/spec/reports/discovery-m2-dry-run-sample.json | (B 级验收 dry-run 产物)
```

- 自检：`git diff --name-only origin/feat/inquiry-agent-v2...HEAD` 仅含
  `services/inquiry/tools/`、`tests/inquiry/test_discovery.py`、`docs/spec/reports/discovery-*`，
  全部落在 `OWNERSHIP.json` 的 `domains.discovery.allowed_prefixes` 内，0 越界；
  `services/inquiry/schemas/`、`phone_agent/`、`web/`、`ops/` 均未触碰。

### 实现要点（五步流水线）

| 步骤 | 实现 | 关键约束落实 |
|---|---|---|
| 1 Search | `derive_search_keywords(profile)`：城市(constraints) × 交易动词(transaction_type) × 标的词(subject label 分段) 派生关键词组；`constraints.discovery.extra_queries` 可由 profile 所有者补充场景词 | **引擎零场景词**：单测读取 `discovery.py` 源码断言不含「工作站/空压机/RTX/4070/4090/螺杆/37kW/DDR5/塔式」（00-MODULE-MAP §4 红线） |
| 2 Extract | `HttpFetcher`（限速+UA+重试上限）+ `extract_main_text`（标准库 `html.parser` 剪除 script/style/nav/footer/aside 等 12 类样板标签，零新增依赖） | fixture 测试不打真实搜索 |
| 3 Verify | `extract_phones`：400/座机（连续+分段两种写法）/手机三类可外呼号码，边界守卫防型号与价格误报；无号码候选丢弃（`dropped_no_phone`） | 仅保留格式合规项并标注来源页 |
| 4 Dedup | 号码归一（纯数字键）与公司名归一（删括号段/空白/法定后缀）双索引合并；`dedup` 表记录 `reason=same_phone/same_company` 与被并候选 ID | 三表留痕可回溯 |
| 5 Classify | 封闭 4 类 `实体租赁/纯代理/云算力/仅售机`；判定序：物理交付强信号（押金/送货上门/整机出租…）→ 云算力 → 仅售机 → 纯代理 → 泛租赁词兜底；无信号候选丢弃（`dropped_unclassified`） | 云算力 vs 实体租赁边界有专项用例（「算力租赁服务」子串不再误判实体） |

**三表留痕**：`DiscoveryLedger`（candidates 原始命中含 hit_queries/status/category、
sources 含 URL+抓取时间+号码出处+关联供应商、dedups 合并依据）+ `stats` 汇总，
`save()` 落盘结构化 JSON；每条 `SupplierRef.source_url` 均可回溯到 sources 表中
http_status=200 的来源页（单测强制断言）。

**SupplierRef 契约**：产出的 refs 直接喂 `compile_call_tasks(inquiry, suppliers)`
生成隔离 `CallTaskSpec`（单测验证 `max_suppliers` 截断与 internal_scoring/budget 物理剥离）。

**礼貌抓取遵守项**（`PolitenessPolicy`，均有单测）：
1. 同主机任意两请求间隔 ≥3s（`min_interval_seconds=3.0`，注入 clock 断言）；
2. 明确 UA `inquiry-agent-v2-discovery/0.1 (B2B inquiry research; polite crawler)`；
3. 瞬态失败重试上限 `max_retries=2`，指数退避 4s→8s，末次失败不再退避；
4. HTTP 429 按 M1 教训硬退避 ≥60s 再续；
5. fixture/本地 dry-run 路径零网络请求。

## 2. 自动化测试实证

```
$ bash scripts/ci-inquiry-v2.sh --domain discovery
=== [1/4] Ownership Guard (domain=discovery) ===
[OK] Checked 3 changed file(s); 0 ownership violations.
=== [2/4] Compile & V2 Inquiry Test Suite ===
Ran 89 tests in 0.073s
OK (skipped=1)
=== [3/4] Baseline Zero-Regression Guard ===
Ran 9 tests in 0.842s
OK
Ran 8 tests in 0.001s
OK
=== [4/4] Offline E2E Walking Skeleton Smoke Check ===
[OK] All gates passed for domain=discovery.
```

专项输出（`python -m unittest tests.inquiry.test_discovery -v`）：
**Ran 35 tests in 0.006s — OK**（0-Token 确定性，全部 fixture 驱动，无网络 IO）。

覆盖矩阵：正文剪枝(2) / 号码提取与归一(6) / 分类边界(5) / 去重键(2) / 端到端流水线(6) /
SupplierRef→compile_call_tasks 契约(2) / 跨场景双 profile(1) / 场景词红线自检(2) /
礼貌抓取(5) / 凭证缺失降级(3) / CLI dry-run(1)。

**分级验收：B（搜索 API 凭证缺失）达成**——fixture 全流程全绿 + dry-run 样例
`docs/spec/reports/discovery-m2-dry-run-sample.json`（工作站租赁 profile：
4 关键词 → 7 候选 → 3 家核验供应商 = 实体租赁×1 + 云算力×1 + 仅售机×1，
含 same_phone 与 same_company 合并留痕各 1 条）。

### 需要用户提供的搜索 API 凭证与预算（升级验收 A）

| 项 | 说明 |
|---|---|
| 搜索 API | SerpApi 账号与 `SERPAPI_API_KEY`（已实现 `SerpApiSearchProvider`，配置 env 后 `derive_search_keywords` → 真实搜索零代码改动） |
| 预算估算 | 单次任务 4~6 条 query × 10 结果 ≈ 50 次搜索调用；SerpApi 约 $50/月含 5000 次，单任务成本 < $0.5 |
| 抓取预算 | 对目标站限速 3s/请求，50 个 URL ≈ 3~4 分钟；重试上限 2 次，429 退避 60s |
| 验收口径 | 配置凭证后跑「深圳 GPU 工作站租赁」真实搜索，出 ≥5 个核验通过 SupplierRef 即 A 级 |

## 3. M0 Schema 变更诉求

无。`SupplierRef` 现有 5 字段足够承载发现结果（分类/别名/备选号码编码于
`notes`，结构化信息留在三表 ledger，未改动 `services/inquiry/schemas/`）。

可选建议（不阻塞）：若后续希望工作台按分类筛选，Main 域可考虑给
`SupplierRef` 增加 `category: str | None`；当前以 notes 前缀 `[分类]` 约定替代。

## 4. 遗留风险与下一步建议

1. **真实搜索未验证（B 级边界）**：`SerpApiSearchProvider` 未经真实凭证回放
   测试（避免打真实 API）；字段解析基于 SerpApi `organic_results` 公开文档，
   首次真实运行可能需微调。凭证到位后建议先 `--max-suppliers` 小批量验证。
2. **公司名提取为启发式**：正文实体正则 + 引导词剥离 + title 兜底；低质量
   页面（公司名藏在图片/表格结构深处）可能漏提，此时候选按 `dropped_unclassified`
   丢弃并在 candidates.detail 留痕，不会产出脏 SupplierRef。
3. **分类信号词为通用商业词表**：跨品类误判（如「机房出租」判实体）靠
   `constraints.discovery.signals` 由 profile 所有者覆盖；建议 L1/L2 联调后
   按误判样本回填。
4. **robots.txt 未内建检查**：礼貌策略覆盖任务卡点名的限速/UA/重试三项；
   如后续目标站有明示爬虫条款，可在 `HttpFetcher` 前置 robots gate。
5. **下一步**：接入 M4 Agent A 的完整任务循环（发现 → 人工授权 → 呼叫名单），
   以及与 workbench 域工作台的三表可视化对接。
