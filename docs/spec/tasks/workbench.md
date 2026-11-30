# 子域任务卡：Workbench 域（Milestone 6 · T6.1）

- **所属分支**：`wt/workbench`
- **必读 SPEC**：`docs/spec/M6-playwright-e2e-and-polish.md` 第一节、`docs/spec/OWNERSHIP.json`
- **允许修改目录**：`web/`（E2E 脚本与必要的页面可测性修正）、`docs/spec/reports/workbench-*`、`docs/spec/reports/screenshots/`（**严禁修改 `schemas/`、`services/inquiry/schemas/`、`scripts/`**）
- **前置**：M4 已全量合并（活会话/网页语音/一键飞书 API 齐备）；M4 合并后 O3 已修复（CI 不再污染工作区）

## 任务目标
新建 `web/scripts/e2e-consult-v2-playwright.mjs`（Node，Playwright chromium headless，视口 1600×1000 @2x），对本地真实 Next.js 服务跑通 **5 条完整浏览器用例**，高清截图落盘 `docs/spec/reports/screenshots/`：

| 用例 | 操作 | 断言 | 截图（纯 ASCII 文件名） |
|---|---|---|---|
| E2E-01 离线自测回归 | 访问 `/consult-v2?selftest=1` | 自测胶囊 19/19 通过 + 四格比价表出现 | `01-selftest-pass.png` |
| E2E-02 活文字自由对话 | 离线模式或活交互模式下与优易完成 ≥3 轮问答（快捷胶囊可用）→「结束本通并核验」 | AI 回复非空 + 右栏 GoalState 从待问变已答/替代单列 + 比价表展示 | `02-live-text-chat.png` |
| E2E-03 未知行业动态 Schema | 左栏输入「深圳南山 300 平办公室每日保洁，问包月费用和耗材」→ 解析 | 展示保洁相关动态字段（无「显卡/4070」字样）可进入计划 | `03-cross-industry-cleaning.png` |
| E2E-04 网页语音控件 | 语音模式上传样本音频（或 Mock）到 `session/voice-turn` | 识别文字 + AI 回复 + 音频播放控件 + ASR/LLM/TTS 分段耗时渲染 | `04-web-voice-ui.png` |
| E2E-05 一键写飞书交互 | 点「一键写入飞书」（dry-run/防污染模式） | 写入反馈 + 直达链接 + 0 控制台 JS 报错 | `05-feishu-publish.png` |

## 验收与交付
1. `cd web && npm run lint && npm run build` 0 error；E2E 脚本 5/5 全绿；
2. 跑通 `bash scripts/ci-inquiry-v2.sh --domain workbench`；
3. 写标准交付报告 `docs/spec/reports/workbench-m6-playwright-e2e.md`（含 5 截图清单与逐用例断言证据）并 `git push origin wt/workbench`。
4. **防污染铁律**：E2E-05 严禁写真实飞书表（dry-run 或测试模式）；截图目录只放本轮 PNG。
