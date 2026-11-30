# 交付报告 · Orchestrator 域 M1-T1.4（intake LLM 澄清 + verifier 四字段核验）

- **分支**：`wt/orchestrator`（基于 `origin/feat/inquiry-agent-v2` rebase 后提交）
- **任务卡**：`docs/spec/tasks/orchestrator.md` · Milestone 1 · T1.4
- **日期**：2026-11-30
- **结论**：三项具体任务全部完成；`bash scripts/ci-inquiry-v2.sh --domain orchestrator` 四道门禁全绿；未越界修改 `services/inquiry/schemas/` 与 `goal_manager/`。

---

## 1. 改动文件清单

`git diff --stat origin/feat/inquiry-agent-v2 -- services tests`（新增测试为未跟踪文件，另列）：

```text
 services/inquiry/main_agent/__init__.py        |  25 +-
 services/inquiry/main_agent/intake.py          | 392 +++++++++++++++++++++----
 services/inquiry/verifier/grounded_verifier.py | 127 ++++++++
 3 files changed, 478 insertions(+), 66 deletions(-)
```

新增文件（未跟踪 → 本次提交）：

| 文件 | 说明 |
|---|---|
| `tests/inquiry/test_main_agent.py` | 19 个 0-Token 用例：离线解析回归、LLM 路径、多轮澄清 |
| `tests/inquiry/test_verifier_compare.py` | 10 个 0-Token 用例：四字段核验、反核验、60/40 比价、导出 |

### 行为变化明细

**`services/inquiry/main_agent/intake.py`（T1.4-1）**

- 新增 `parse_requirement_llm()`：可选 LLM 澄清解析器，接受任意自由文本；`llm_complete` 为「prompt → 原始输出」的可注入回调（0-Token 测试注入 fake 客户端）；客户端异常 / 非法 JSON / payload 校验失败时默认回退离线解析（`fallback_to_offline=False` 时抛 `LLMIntakeError`）。
- 新增 `build_intake_prompt()`：确定性中文 prompt 渲染（profile 契约 + 标的 + 需采集字段 + 默认约束 + 多轮历史 + JSON 输出契约，clarifications 上限 3）。
- 新增 `_extract_json_payload()`：容忍裸 JSON / ```json 围栏 / 混入说明文字三种 LLM 输出形态。
- 新增 `apply_clarification_answers()`：多轮澄清合并 —— 历史文本 + 本轮自由文本补充合并重解析，显式答案始终优先，已捕获约束保持粘性，`internal_budget` 跨轮保留且永不进入 constraints。
- 新增 `LLMClarification` / `LLMIntakeDraft` / `IntakeRound` 模型；`IntakeResult` 增加 `parser_source`（offline/llm）与 `rounds` 轮次历史。
- 离线 `parse_requirement()` 默认行为不变（工作站的交付城市 / 租期 / 现货三问逻辑原样保留）；跨场景通用 profile 的显式 / LLM 约束现在合并写入 `spec.constraints`。

**`services/inquiry/verifier/grounded_verifier.py`（T1.4-2）**

- 新增四个原话核验提取器：`_extract_invoice_type`（"开13个点专票" → `增值税专用发票(13%)`）、`_extract_payment_terms`（"支持月付" → `月付`、"押一付三" / "发货前付清" 原样）、`_extract_stock_quantity`（"2台整机现货" → 2、"现货有两台" → 2，支持中文数字）、`_extract_ship_date`（"明天就能发货" → `明天`、"3月5号发货" → `3月5号`，按句切分 + 触发词限定）。
- 新增 `_offer_evidence_corpus()`：仅聚合「evidence 在供应商 transcript 中逐字命中」的 goal 证据与值 —— 四字段提取全部建立在 grounded 证据上；证据未命中时字段为 `None`（原话核验门禁）。
- 两处 `OfferQuote` 构造（租赁 term 分支与采购单价格分支）填入 `invoice_type` / `payment_terms` / `stock_quantity` / `earliest_ship_date`；既有行生成与 grounded 逻辑未改动（零证据主档位占位行为保持兼容，channels 侧调用方不受影响）。

**`services/inquiry/main_agent/__init__.py`**：导出上述新增符号。

## 2. 自动化测试实证

专项测试（29 个新用例，0-Token 全确定性）：

```text
$ .venv-agent/bin/python -m unittest tests.inquiry.test_main_agent tests.inquiry.test_verifier_compare -v
...
Ran 29 tests in 0.005s

OK
```

覆盖要点（工作站租赁 + 空压机采购跨场景）：

- 离线解析：模糊请求三问、全信息零问、"最好有现货"→preferred、internal_budget 不流入 `CallTaskSpec.model_dump()`；
- LLM 路径：空压机自由文本提取 quantity/城市/压力约束 + 预算 + 澄清问题、```json 围栏容错、clarifications 截断到 3、垃圾输出回退离线、strict 模式抛 `LLMIntakeError`、客户端异常包装、LLM 约束与离线检测合并、prompt 契约渲染、LLM spec 编译后 CallTaskSpec 无内部字段；
- 多轮澄清：回答收窄问题清单、follow_up_text 更新现货策略且预算跨轮保留、override 覆盖默认、采购 profile 多轮透传、`IntakeResult` JSON 序列化往返；
- verifier：T1.4 四字段逐项断言（含 `增值税专用发票(13%)`、`月付`、库存 2 台、`明天` / `3月5号`）、证据不在 transcript 时字段级丢弃、空 transcript 全字段 None、DEFERRED 转跟进、替代档位 5080 隔离、空压机采购全字段提取；
- compare：60/40 精确分数（快达 97.0 vs 实惠 80.0、12 个月组 96.6/80.0）、单家"唯一可用报价"不打分、替代单列不参与排名、UTF-8-BOM CSV 与 Markdown 渲染、not_matched 结果被忽略。

强制门禁：

```text
$ bash scripts/ci-inquiry-v2.sh --domain orchestrator
=== [1/4] Ownership Guard (domain=orchestrator) ===
[OK] Checked 6 changed file(s); 0 ownership violations.
=== [2/4] Compile & V2 Inquiry Test Suite ===
Ran 49 tests in 0.066s
OK
=== [3/4] Baseline Zero-Regression Guard ===
Ran 9 tests in 0.850s   OK      (test_preflight)
Ran 8 tests in 0.001s   OK      (test_realtime_control)
17 passed                        (node scripts/test-templates.cjs)
=== [4/4] Offline E2E Walking Skeleton Smoke Check ===
[OK] All gates passed for domain=orchestrator.
```

既有失败：无。首次运行第 3/4 步 node 模板检查因本 worktree 缺 `web/node_modules`（typescript）失败，已在本 worktree 执行 `npm install`（node_modules 不入库、不涉 ownership）后复跑通过；主仓 `persona-voice/web/node_modules` 亦缺失，建议 Main 域关注该前置。

注：CI 第 4 步 offline demo 每次运行会重写 `docs/spec/reports/demo-e2e-report.md` 的时间戳（main 域文件），本次已在提交前恢复，不纳入本域提交。

## 3. M0 Schema 变更诉求

无。`invoice_type` / `payment_terms` / `stock_quantity` / `earliest_ship_date` 均为 `OfferQuote`（M0 `call_result.py`）既有字段，本次仅补全其提取与填充；未新增或修改任何 Schema、枚举与 Profile。

## 4. 遗留风险与下一步建议

1. **LLM 输出契约靠 prompt 约束**：`LLMIntakeDraft` 只校验结构，不校验 `constraints` 键是否属于 profile 字段语义；接真实模型后建议在 prompt 或下游加键白名单（可在 Main 域 profile 中声明可写约束键）。
2. **多轮澄清的 LLM 路径**：`apply_clarification_answers` 当前复用离线重解析；若首轮走 LLM，下一轮建议直接 `parse_requirement_llm(history=...)` 以获得更自然的多轮理解（两者已可通过 `rounds` 历史衔接，未强绑）。
3. **verifier 提取覆盖面**：`payment_terms` / `ship_date` 模式按常见中文口语枚举，未覆盖的表述（如 "全款到了 3 天内发"）会留 `None` 并由 `unresolved_goals` 兜底；建议 M2 后用真实通话转录回放扩充模式。
4. **空 transcript 占位行**：verifier 对零 grounded 证据的主档位仍输出占位 `OfferQuote`（保持既有行为以兼容 channels 侧）；如下游工作台不想展示，可在渲染层过滤 `evidence_quotes` 为空的行，无需改 verifier。
5. **CI 前置**：`scripts/test-templates.cjs` 依赖 `web/node_modules/typescript`，新 worktree 需先 `npm install`；建议 Main 域在 worktree 派生脚本中自动安装或在 CI 前置检查中提示。
