# Workbench 域交付报告 · M6-T6.1 Playwright 浏览器 E2E 验收

- 分支：`wt/workbench`（rebase on `origin/feat/inquiry-agent-v2` @ `1acb9d7`，含 M4 全量合并 + M5 T5.2/T5.4）
- 任务卡：`docs/spec/tasks/workbench.md`（M6 · T6.1）
- SPEC：`docs/spec/M6-playwright-e2e-and-polish.md` 第一节
- 日期：2026-11-30

## 结论

`web/scripts/e2e-consult-v2-playwright.mjs` 交付：Playwright chromium headless（1600×1000 @2x）对本地生产 Next.js 服务（`npm run build && npx next start`）跑通 **5 条完整浏览器用例，19 项断言全绿**，高清截图落盘 `docs/spec/reports/screenshots/`（01–05 共 5 张，3200px 宽）。E2E-05 全程 dry-run 防污染（运行时监听 publish 响应断言 `mode=dry-run`，0 行真实写表）且 0 控制台 JS 报错。lint/build 0 error，域门禁 4/4 全绿。全程无真实外呼、无真实飞书写入。

## 改动文件清单

```
$ git diff --stat origin/feat/inquiry-agent-v2   # 提交内容（另有新增未跟踪文件见下）
 web/app/consult-v2/page.tsx | 13 ++++++++++---
 1 file changed, 10 insertions(+), 3 deletions(-)

新增：
 web/scripts/e2e-consult-v2-playwright.mjs            # 5 条 E2E 用例（本任务主体）
 docs/spec/reports/screenshots/01..05-*.png           # 5 张高清截图
 docs/spec/reports/workbench-m6-playwright-e2e.md     # 本报告
```

| 文件 | 变化 |
|---|---|
| `web/scripts/e2e-consult-v2-playwright.mjs`（新） | 5 用例 E2E：01 离线自测回归、02 活文字自由对话、03 跨行业动态 Schema、04 网页语音控件、05 一键写飞书；playwright-core 双路径加载（项目依赖或 npx 缓存），`E2E_BASE_URL`/`SHOT_DIR`/`PLAYWRIGHT_CHROMIUM` 可覆盖 |
| `web/app/consult-v2/page.tsx:1455` | 可测性修正：需求摘要「目标字段」由仅计数升级为逐字段 chips 渲染（label + 必填 \* + 计数），支撑 E2E-03 动态字段断言；页面交互逻辑零改动 |
| `docs/spec/reports/screenshots/` | 新增本轮 5 张 PNG（已有 info-\*.png 历史文件不动） |

## 五条用例与截图清单

| 用例 | 操作 | 断言证据（全部 PASS） | 截图 |
|---|---|---|---|
| **E2E-01 离线自测回归** | 访问 `/consult-v2?selftest=1` | 胶囊「自测 19/19 通过 · 1395ms」；60/40 比价表 groups=5 rows=13；报告 PASS×19 无 FAIL | `01-selftest-pass.png` |
| **E2E-02 活文字自由对话** | 离线模式 → 种子名单 → 优易 🎯 活会话 → 快捷胶囊 3 轮（标准报价/未税800/4090无货推5080）→ ■ 结束本通并核验 | 3 轮 AI 回复非空；右栏账本「已答」×5（待问→已答，含税月租 2100/1850/1100/950 CNY/月 带原话）；替代方案字段按 offer 单列；比价表 rows=5 首行「优易 ¥1500 ¥18000」；「已完成通话（1 通 · 渠道 l2_web_voice）」 | `02-live-text-chat.png` |
| **E2E-03 未知行业动态 Schema** | 左栏输入「深圳南山 300 平办公室每日保洁，问包月费用和耗材」→ 解析 → 生成名单 | 摘要标的含「保洁」；目标字段 chips 为通用话术（能否提供或承接该产品\服务/具体规格\型号\服务内容/含税单价或总报价/可供应数量\服务容量/交付周期/付款方式与质保售后，共 6 个必填 5）；全页 0 处「显卡/4070/4090」；种子名单 4 家生成（可进入计划） | `03-cross-industry-cleaning.png` |
| **E2E-04 网页语音控件** | headless 无麦克风，按任务卡许可走 Mock：initScript 伪装 getUserMedia/MediaRecorder（2KB 样本），voice-turn 路由注入识别文字+回复+分段耗时+TTS 音频；按住说话 1.1s → 松开 | 「🎤 语音识别」气泡渲染识别文字；AI 回复气泡（TTS 933.7ms meta）；耗时行「ASR 812.3ms · LLM 654.1ms · TTS 933.7ms」；`Audio.play` 被真实调用（播放 ×1，audio/wav data URI）；账本 1/16 业务匹配 matched | `04-web-voice-ui.png` |
| **E2E-05 一键写飞书** | 优易 ▶ AI 扮供应商 8 轮跑完 → 自动核验比价 → ⬆ 一键写入飞书 | 黄框「dry-run（未配置飞书凭证，未写表）：已组装 任务 1 行 · 通话 4 行」；运行时监听 publish 响应 `mode=dry-run`（DryRunFeishuClient，**0 行真实写表**）；直达链接 href 含真实表 ID（通话 `tblrHHOr4kI7ISqh` / 任务 `tblgJXe661oktyPF`）；**全程 0 控制台 JS 报错** | `05-feishu-publish.png` |

## 自动化测试实证

```
$ cd web && npm run lint && npm run build
# 0 error 0 warning；✓ Compiled successfully；/consult-v2 16.5 kB

$ node web/scripts/e2e-consult-v2-playwright.mjs
E2E-01: 3/3 ✅   E2E-02: 5/5 ✅   E2E-03: 4/4 ✅   E2E-04: 4/4 ✅   E2E-05: 3/3 ✅
ALL 5 CASES GREEN; screenshots in docs/spec/reports/screenshots

$ bash scripts/ci-inquiry-v2.sh --domain workbench
[1/4] Ownership Guard … [2/4] Compile & V2 Tests（35 driver + 17 链路单测全过）
[3/4] Baseline … [4/4] Offline E2E Smoke
[OK] All gates passed for domain=workbench.   # 门禁后 git status 干净（O3 已修，无自污染）
```

## M0 Schema 变更诉求

无。

## 遗留风险与下一步建议

1. **E2E-04 的真实音频链路**：headless 无麦克风 + 本机无 `DASHSCOPE_API_KEY`/`MINIMAX_API_KEY`，ASR/TTS 用 Mock（任务卡明示许可）；真实 qwen ASR → MiniMax moss TTS 实机联调属 brain 域 T4.2 验收范围，工作台 UI 链路（录音→上传→渲染→自动播放）已由本用例全覆盖。
2. **E2E-02 三轮追问文案相同**：离线确定性 responder 固定追问当前 focus 字段（联系人/承接能力），故三轮回复文本一致；状态推进由「已答×5 + 替代单列」证明。live 模式下为真 LLM 回复，文案会随轮次变化。
3. **E2E 复现依赖**：playwright-core 走 npx 缓存路径 fallback（本机无 chromedriver 安装权限）；他人复现建议 `cd web && npm i -D playwright-core` 并设 `PLAYWRIGHT_CHROMIUM`。chromium headless shell 1208 需 `npx playwright install chromium` 预先装好。
4. **种子名单跨行业复用**：E2E-03 保洁需求进入计划仍用首轮种子 4 家（工作站供应商）；真跨行业名单依赖 M5 寻源（`SERPAPI_API_KEY`），属 T5.2 已验收范围。
5. **建议 T6.2（Main 域）** 直接引用本报告 5 张截图与断言证据填总战报第 3 段「Playwright 浏览器 E2E 验收表」。
