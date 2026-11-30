# 子域任务卡：Workbench 域（Milestone 3 · T3.1 · 已激活）

- **所属分支**：`wt/workbench`
- **允许修改目录**：见 `docs/spec/OWNERSHIP.json` 中 `domains.workbench.allowed_prefixes`——`web/app/consult-v2/`、`web/app/api/inquiry-v2/`、`web/lib/inquiry-v2/`、`docs/spec/reports/workbench-*`
- **铁律**：**不背旧版 `/consult` UI 包袱**——新建 `consult-v2` 目录实现，严禁修改老 `/consult` 页面与其 API；严禁修改 `services/inquiry/`（含 `schemas/`，契约只读消费）；严禁任何真实外呼/白名单改动（T3.2 归用户人工授权，不在本卡）。

## 任务目标
按 `docs/spec/03-USER-JOURNEY-COGNITIVE-MAP.md` 六阶段，新建极简三栏 V2 任务工作台，浏览器端到端跑通「一句话需求 → 澄清 → 授权 → 执行询价（L1 文字演练）→ 动态 GoalState 进度 → 四格比价表 + 原话溯源」。

## 三栏布局（对应认知地图阶段）
1. **对话澄清**（阶段①②）：输入自然语言需求 → 调后端 intake（`parse_requirement_llm` 离线兜底）→ 展示 ≤3 个澄清问题 → 用户补答合并；
2. **授权执行**（阶段③④）：展示编译出的供应商名单与红线（禁下单/禁泄预算/单通上限）→ 用户点击「开始演练」→ 驱动 L1 文字演练通道（`channels/text_sim.py`）→ 实时显示每家通话轮次进度（GoalState / goal 完成度）；
3. **结果与比价**（阶段⑤⑥）：Grounded 核验后的四格比价表（`RankedQuoteRow`）+ 每格原话证据展开 + 待跟进清单 + CSV 下载。

## 可消费的后端入口（全部已合并主干，只读调用）
- `services/inquiry/main_agent/intake.py`：`parse_requirement` / `parse_requirement_llm` / `apply_clarification_answers`
- `services/inquiry/main_agent/compiler.py`：`compile_call_tasks(inquiry, suppliers)`
- `services/inquiry/channels/text_sim.py`：L1 文字演练（`INQUIRY_L1_LIVE` 可选；默认离线确定性）
- `services/inquiry/verifier/grounded_verifier.py` + `compare/rental_compare.py`：核验与 60/40 比价
- `services/inquiry/main_agent/auto_report.py`：`publish_call_result`（飞书 dry-run/真写由 env 决定）
- API 路由写在 `web/app/api/inquiry-v2/`（Next.js route → 子进程调 `.venv-agent/bin/python`），密钥一律走服务端 env，**严禁把 `.env` 值暴露给浏览器端**。

## 具体任务项
1. 三栏页面 + API 路由 + `web/lib/inquiry-v2/` 前端数据层；
2. 浏览器端到端自测钩子：一条脚本/一条 npm 命令跑通上述全流程（需求输入 → 比价表渲染），并**真实截图**三栏各阶段状态（启动 dev server 由你完成；截图落 `docs/spec/reports/` 并在报告中给绝对路径）；
3. `tests` 侧：后端 API route 的输入校验用例可放 `web` 自测脚本（不新增 python 域外文件）。

## 验收与交付
1. `cd web && npm run lint && npm run build` 全绿（依赖缺失先 `npm ci`）；
2. 浏览器端到端自测通过 + 三栏真实截图（before/after 不适用——全新页面，至少 after 三张：澄清页/执行中/比价结果页）；
3. 老页面回归：`/consult` 路由仍可访问、构建产物包含两套页面；
4. `bash scripts/ci-inquiry-v2.sh --domain workbench` 全绿（如 Ownership Guard 对 web 文件报错，如实贴输出并说明，勿绕过）；
5. 报告写 `docs/spec/reports/workbench-m3-consult-v2.md`，`git push origin wt/workbench`。

## 军团韧性
- 遇 API 429 等 ≥60s 再续；LLM 全部可离线兜底，浏览器自测优先用 `--mode offline` 确定性路径。
