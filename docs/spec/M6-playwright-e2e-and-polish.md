# Milestone 6 · Playwright 浏览器 E2E 验收、工程清理与总战报 SPEC（M6-playwright-e2e-and-polish）

> 更新：2026-12-01 ｜ 执行域：`wt-workbench`（T6.1 Playwright 浏览器 E2E）+ `Main` 域（T6.2 O3 修复 + 生成最终总战报）  
> 核心目标：用**真实无头浏览器（Playwright）**把 `/consult-v2` 从头到尾点一遍并截图留证，修掉 O3 门禁自污染，最后产出一份打开就能一眼验收的统一总战报。

---

## 一、T6.1（`wt-workbench`）· Playwright 真实浏览器端到端验收

新建脚本 `web/scripts/e2e-consult-v2-playwright.mjs`（或 `.cjs`，支持在本地 Next.js dev/start 服务上自动运行），必须跑通以下 **5 条完整浏览器用例**并保存截图到 `docs/spec/reports/screenshots/`：

| 用例 | 浏览器自动操作步骤 | 必须通过的页面断言 | 留证截图 |
|---|---|---|---|
| **E2E-01 · 离线自测回归** | 访问 `/consult-v2?selftest=1` | 顶部绿色胶囊显示「13/13 通过」，右栏出现四格 60/40 比价表 | `01-selftest-pass.png` |
| **E2E-02 · 活文字自由对话（工作站租赁）** | 切到「活交互」模式 → 输入「帮我找深圳能租 4070 和 4090 工作站的供应商」→ 完成澄清 → 生成计划 → 勾选授权 → 进入与优易的实时聊天窗 → 自由输入 3 轮供应商报价（含未税改含税与 5080 替代）→ 点「结束本通并核验」 | AI 每轮真实回复非空；右栏 GoalState 状态实时从 `待问` 变 `已答`/`替代单列`；比价表正确展示 | `02-live-text-chat.png` |
| **E2E-03 · 全新未知行业动态 Schema** | 左栏输入「帮我找深圳南山 300 平办公室每日保洁公司，问包月费用和耗材」→ 点解析 | 动态展示保洁相关 `FieldSpec` 目标字段（无「显卡」「4070」字样），可正常进入计划与对话 | `03-cross-industry-cleaning.png` |
| **E2E-04 · 🎤 网页语音控件与音频链路** | 切到「网页语音」模式 → 触发 Mock/样本音频上传到 `/api/inquiry-v2/session/voice-turn` | 页面正确渲染识别文字、AI 回复文本、音频播放控件与 ASR/LLM/TTS 分段耗时 | `04-web-voice-ui.png` |
| **E2E-05 · 一键写飞书按钮交互** | 点击「一键写入飞书多维表格」（测试模式带 `[AUTOTEST]` 标记或 dry-run 开关防污染） | 页面显示写入成功反馈及可点击飞书链接，无控制台 JS 报错 | `05-feishu-publish.png` |

---

## 二、T6.2（Main 域）· O3 工程清理与统一总战报

1. **修复 O3（CI 门禁自污染）**：
   - 修改 `scripts/run-inquiry-v2-demo.py` 增加 `--out-dir` 参数（默认 `docs/spec/reports`），并在 `scripts/ci-inquiry-v2.sh` 第 4 步传入 `--out-dir /tmp/inquiry-ci-smoke`，彻底消除运行门禁后 `docs/spec/reports/demo-e2e-report.md` 时间戳弄脏工作区的问题。
2. **生成最终统一总战报**：`docs/spec/reports/AUTONOMOUS-M4-M6-SUMMARY.md`，固定包含以下 6 段：
   - **1. 里程碑达成总览**（M4 / M5 / M6 逐项通过状态与最终 commit hash）；
   - **2. 四大测试集硬指标实测表**（工作站 25 场景通过率、跨行业 4/4、合成音频专业词准确率与 P95 延迟、飞书幂等与 `[AUTOTEST]` 清理确认）；
   - **3. Playwright 浏览器 E2E 验收表**（5 条用例通过状态 + 截图文件清单）；
   - **4. 无人值守自愈记录与冻结项**（记录触发过几轮打回修复；如有满 3 轮未达标冻结项，清晰列出根因与建议）；
   - **5. 全程 API 调用与估算费用账本**；
   - **6. 给用户的「5 分钟开箱试玩指引」**（本机 `git pull` → 启动 `next dev` → 打开 `/consult-v2` 亲自体验自由文字聊天 + 🎤 开口语音对练 + 一键写飞书）。
3. **自动提交、重试推送与飞书文档交付**：
   - 每个里程碑（M4 / M5 / M6）合并并过全量门禁后，自动 `git commit` 并 `git push origin feat/inquiry-agent-v2`（遇网络抖动自动重试最多 3 次；**严禁推 `main`，严禁触发 M7 真机外呼**）；
   - 生成统一总战报 `docs/spec/reports/AUTONOMOUS-M4-M6-SUMMARY.md` 后，使用 `lark-cli` 将总结（跑通了什么、四大测试集实测指标、Playwright 5 项截图结果、自愈/冻结项、成本账本、开箱试玩指引）直接写入并更新飞书 Wiki 文档：`https://zhihui-ai.feishu.cn/wiki/HCNTwCwGeiUaXGkljEDcRXg4nJg`（若 `lark-cli` 不可用或未登录，则用 `services/inquiry/compare/feishu_writer.py` 的飞书凭证或清晰记录原因到总战报，不丢弃本地报告）。
