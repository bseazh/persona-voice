# Workbench 域交付报告 · M4-T4.3+O1 活会话 + 网页语音 + 名单三源 + 一键写飞书

- 分支：`wt/workbench`（rebase on `origin/feat/inquiry-agent-v2`，含 T4.1/T4.2）
- 任务卡：`docs/spec/tasks/workbench.md`（M4 · T4.3 + O1）
- SPEC：`docs/spec/M4-live-agent-and-web-voice.md` §2.3
- 日期：2026-11-30

## 结论

T4.3 + O1 全部交付：`/consult-v2` 升级为真活 Agent 双视角自由对练工作台（顶栏活交互/离线切换、名单三源、自由聊天 + 快捷胶囊 + 🎤 网页语音 + AI 自动对打、每轮实时六状态账本、结束核验 + 60/40 比价 + 一键写飞书），新增 8 个 `/api/inquiry-v2/*` 路由桥接 `live_session.py`/`web_voice_bridge.py`/`discovery.py`/`auto_report.py`，O1 `feishu-schema.ts` 对齐真实 wiki base 与表 ID。`?selftest=1` 断言从 13 条扩到 **19 条全绿（1483ms，0-token）**，Python 桥单测从 16 个扩到 **35 个全绿**，lint/build/域门禁 4/4 全绿，老 `/consult` 零改动回归。全程无真实外呼。

## 改动

| 文件 | 变化 |
|---|---|
| `web/lib/inquiry-v2/python_bridge/driver.py:1` | 4 子命令 → 12 子命令：`intake` 支持 `mode="live"\|"offline"`（live 凭证缺失降级 offline 并带 `degraded_reason`）；新增 `discover`（SERPAPI key 在→真寻源，缺→首轮种子回退）、`supplier-script`（剧本 + 未知供应商通用兜底）、`session-start`（支持 `task` 或 `spec+supplier` 现场编译自定义名单）、`session-turn`、`session-voice-turn`（base64 音频）、`session-finish`、`compare`（60/40）、`publish-feishu`（`RankedQuoteRow` dataclass 重建后交 `auto_report`，凭证缺失 dry-run 降级） |
| `web/lib/inquiry-v2/python_bridge/tests/test_driver.py:1` | 16 → 35 个 0-token 单测：intake mode 三分支、discover 种子回退、supplier-script 命中/兜底、活会话 offline 全流程（start 开场白 → turn 六状态账本推进 → finish `l2_web_voice` 结果）、自定义供应商按需编译、compare 权重、publish dry-run（含 ranked_rows 往返）、discover 真实 subprocess 协议 |
| `web/lib/inquiry-v2/types.ts:200` | 新增 `DiscoverOut`/`SupplierScriptOut`/`SessionStartOut`/`SessionTurnOut`/`SessionVoiceTurnOut`/`SessionFinishOut`/`CompareOut`/`PublishFeishuOut`/`LedgerGoalView` 等；`IntakeOut` 增加 `mode_requested`/`mode_effective`/`matched_profile`/`degraded_reason` |
| `web/lib/inquiry-v2/driver-client.ts:15` | `DriverCommand` 4 → 12，typed wrappers 齐备；`session-voice-turn` 独立 180s 超时 |
| `web/app/api/inquiry-v2/intake/route.ts:10` | 支持 `mode`（默认 **live**），校验取值；`?selftest=1` 前端显式传 `offline` 保持 0-token 回归 |
| `web/app/api/inquiry-v2/discover/route.ts`（新） | 名单三源之 M5 寻源入口 |
| `web/app/api/inquiry-v2/supplier-script/route.ts`（新） | AI 扮供应商剧本入口 |
| `web/app/api/inquiry-v2/session/start/route.ts`（新） | `task` 或 `spec+supplier`，mode 默认 live |
| `web/app/api/inquiry-v2/session/turn/route.ts`（新） | 无状态回合桥（state 回传） |
| `web/app/api/inquiry-v2/session/voice-turn/route.ts`（新） | base64 音频 ≤12MB，ASR→turn→TTS |
| `web/app/api/inquiry-v2/session/finish/route.ts`（新） | 核验并产出 CallResult |
| `web/app/api/inquiry-v2/compare/route.ts`（新） | 累积 CallResult 的 60/40 比价 |
| `web/app/api/inquiry-v2/publish-feishu/route.ts`（新） | 一键写表；无凭证 dry-run |
| `web/app/consult-v2/page.tsx:1` | 三栏大升级（详见下） |
| `web/lib/feishu-schema.ts:6`（O1） | `FEISHU_BASE_URL` → `https://zhihui-ai.feishu.cn/wiki/XBONb47rFaqrYosUpmRc6GoSnsg`；`tasks.id=tblgJXe661oktyPF`、`calls.id=tblrHHOr4kI7ISqh`；补文本列写表约定注释（text 列一律字符串、datetime 列毫秒时间戳） |

### `/consult-v2` UI 升级明细

- **顶栏**：「活交互（真大模型）/ 离线自测（0-Token）」切换；intake/session 全链路跟随模式；live 凭证缺失时黄色降级提示。
- **左栏**：任意自由需求输入 + 动态目标字段摘要（档位/条件/字段数/红线/解析来源）；名单三源卡片（① 首轮种子 4 家 ② M5 自主寻源（展示 `derive_search_keywords` 关键词与候选勾选，无 `SERPAPI_API_KEY` 回退种子）③ 手动添加测试供应商），`plan` 按所选名单编译。
- **中栏**：名单表每行「🎯 活会话」入口；活会话卡片含多轮聊天窗（agent/supplier 气泡 + 耗时 meta）、5 个快捷测试句胶囊（标准报价 / 未税800 / 4090无货推5080 / 反套预算 / 催付定金）、自由文字输入（Enter 发送）、🎤 按住说话（MediaRecorder → base64 → voice-turn → 自动播放 moss 回复音频 + ASR/LLM/TTS 分段耗时）、「▶ AI 扮供应商（本家）」与「⚡ AI 自动跑完全部」（逐家 start→剧本对打→finish→自动 compare）、「■ 结束本通并核验」。
- **右栏**：字段级六状态账本每轮实时跳动（从 `state.ledger.goals` 重建，状态变化行闪烁高亮；业务匹配 / 下一步 directive / focus goal 芯片）；结束后「已完成通话」清单 → 自动 60/40 比价表 → 「⬆ 一键写入飞书」（dry-run 明示未写表 + followup items）+ 通话记录表/询价任务表直达链接（O1 wiki base）。

## 验证

```
$ cd web && npm run lint          # 0 error 0 warning
$ npm run build                   # ✓ /consult-v2 16.4 kB；12 个 /api/inquiry-v2/* 路由
$ .venv-agent/bin/python -m unittest discover web/lib/inquiry-v2/python_bridge/tests
Ran 35 tests in 0.495s — OK
$ bash scripts/ci-inquiry-v2.sh --domain workbench
[1/4] Ownership Guard … [4/4] Offline E2E Smoke: [OK] All gates passed for domain=workbench.
```

- **浏览器端到端（Playwright + chromium headless 1208，1600×1000@2x，真实运行）**：
  - `?selftest=1`：**自测 19/19 通过 · 1483ms**（原 13 断言保持 + 活会话桥/compare/publish dry-run/discover 回退 6 条新断言）；
  - 手动旅程：切「离线自测」→ 解析（离线模板）→ 种子名单 → 🎯 活会话（优易）→ 快捷胶囊「标准报价」→ AI 追问 → 右栏六状态账本 5/16 实时更新；
  - 「⚡ AI 自动跑完全部」：4 通活会话（优易 8 轮 4 报价 / 联想 9 轮 4 报价 / 易点云 7 轮 5 报价 / 信安云 1 轮止损）→ 6 组 60/40 比价（最高分 优易 low_4070×12月 94.3）；
  - 「⬆ 一键写入飞书」：无凭证 dry-run（已组装任务 4 行 · 通话 14 行，未写表）+ 直达链接；
  - 老 `/consult`：200，登录墙渲染完好；本次 diff 中 consult 相关老文件改动数 = 0。
- 截图与凭据：`/tmp/diff-summary-m4live/`（6 张 + capture.json，sha256 已记录），HTML 前后对照报告见 `~/reports/2026-11-30-consult-v2-m4/`。

## 边界

1. **live 真大模型路径**：本机无 `DASHSCOPE_API_KEY`/`MINIMAX_API_KEY`，live 模式按设计降级（intake 降级提示、voice-turn 报凭证错误）。真 LLM 回合、qwen ASR、MiniMax moss TTS 的实机联调属 brain 域 T4.2 验收范围，工作台链路已在代码层打通（单测 + 离线路径覆盖）。非 WAV 音频依赖宿主机 ffmpeg。
2. **🎤 语音**：headless 截图环境无麦克风，语音回合未在浏览器截图序列中实跑；MediaRecorder/播放逻辑按标准 API 实现，需真实浏览器验证。
3. **飞书真实写表**：dry-run 降级为引擎设计行为（凭证缺失不阻塞交付）；配凭证后同一按钮即真实写入，表 ID 已按 O1 对齐。
4. `SERPAPI_API_KEY` 缺失时寻源回退种子名单（UI 明示回退原因）；真 SerpApi 路径代码就绪未实测。
5. 门禁第 2 步套件中 3 个 skip 与 baseline 行为同 M3，非本次引入。
