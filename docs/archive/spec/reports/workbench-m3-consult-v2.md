# Workbench 域交付报告 · M3 / T3.1 · consult-v2 三栏任务工作台

- **分支**：`wt/workbench`（基于 `origin/feat/inquiry-agent-v2` rebase）
- **日期**：2026-11-30
- **任务卡**：`docs/spec/tasks/workbench.md` · T3.1（Main 域已激活）

## 0. 交付概览

按 `docs/spec/03-USER-JOURNEY-COGNITIVE-MAP.md` 新建极简三栏 V2 工作台（零改动老 `/consult`、零改动 `services/inquiry/`、零真实外呼）：

- **左栏 对话澄清**：自然语言需求 → `parse_requirement` 离线解析 → 关键澄清问答（默认值一键确认、多轮 `apply_clarification_answers` 合并）→ 任务摘要（标的/档位/条件/目标字段/红线）。
- **中栏 授权执行**：`compile_call_tasks` 名单表 + `CallGuardrails` 红线面板 + 「确认授权范围」勾选 + 一键 L1 离线执行（逐家渐显进度、GoalState 进度条）。
- **右栏 GoalState 与比价**：每家供应商按档位分组的字段级 6 状态 GoalState 卡 + 60/40 比价表（档位×租期分组、得分、原话证据展开、替代型号单列）+ 待跟进清单 + Markdown 报告折叠视图。
- **内置浏览器端到端自测钩子**：`?selftest=1` 自动触发或按钮触发，13 条确定性断言（详见 §2.3）。
- **架构桥**：Next.js API 路由（nodejs runtime）→ spawn `.venv-agent/bin/python` → `web/lib/inquiry-v2/python_bridge/driver.py`（stdin/stdout JSON 协议）→ 只读调用 `services/inquiry/*` 的 intake / compiler / TextSimRunner / rental_compare。**0-Token 确定性**（`DeterministicDemoResponder` + `HeuristicRuleExtractor`），L2/L3 与 live 模式物理不在此桥内。

## 1. 改动文件清单

`git diff --stat origin/feat/inquiry-agent-v2...HEAD`（见 §1.1，共 10 个新文件，全部位于本域 `allowed_prefixes` 内；无修改、无删除，老 `/consult` 与 `services/inquiry/` 零改动）。

| 文件 | 职责 |
|---|---|
| `web/lib/inquiry-v2/python_bridge/driver.py` | Python 桥 CLI：`intake`/`clarify`/`plan`/`run` 四子命令，stdin/stdout JSON，顶层异常兜底为 `{"ok":false,"error":...}`；供应商脚本为 demo fixture 快照（注释声明来源），自治不 import `scripts/` |
| `web/lib/inquiry-v2/python_bridge/tests/test_driver.py` | 16 个 0-Token 单测（含 2 个真实 subprocess 协议测试） |
| `web/lib/inquiry-v2/types.ts` | 前端/桥共享 TS 视图类型（M0 契约只读镜像） |
| `web/lib/inquiry-v2/driver-client.ts` | server 端 spawn 封装：repo root 探测、120s 超时 SIGKILL、错误归一 `DriverError` |
| `web/app/api/inquiry-v2/intake/route.ts` | POST 需求解析（trim/长度 ≤2000 校验） |
| `web/app/api/inquiry-v2/clarify/route.ts` | POST 澄清答案合并 |
| `web/app/api/inquiry-v2/plan/route.ts` | POST 编译 CallTaskSpec（响应物理不含内部预算/权重） |
| `web/app/api/inquiry-v2/run/route.ts` | POST L1 离线执行 + GroundedVerifier + 60/40 比价 |
| `web/app/consult-v2/page.tsx` | 三栏工作台 client 页面 + 自包含 `cv2-` 样式 + 自测钩子 |
| `docs/spec/reports/workbench-m3-consult-v2.md` | 本报告 |

### 1.1 diff --stat 实录

```
 docs/spec/reports/workbench-m3-consult-v2.md       | 103 +++
 web/app/api/inquiry-v2/clarify/route.ts            |  40 +
 web/app/api/inquiry-v2/intake/route.ts             |  33 +
 web/app/api/inquiry-v2/plan/route.ts               |  30 +
 web/app/api/inquiry-v2/run/route.ts                |  32 +
 web/app/consult-v2/page.tsx                        | 816 +++++++++++++++++++++
 web/lib/inquiry-v2/driver-client.ts                | 101 +++
 web/lib/inquiry-v2/python_bridge/driver.py         | 244 ++++++
 web/lib/inquiry-v2/python_bridge/tests/__init__.py |   2 +
 .../inquiry-v2/python_bridge/tests/test_driver.py  | 190 +++++
 web/lib/inquiry-v2/types.ts                        | 200 +++++
 11 files changed, 1791 insertions(+)
```

## 2. 自动化测试实证

### 2.1 域门禁 `bash scripts/ci-inquiry-v2.sh --domain workbench`（全绿）

```
=== [1/4] Ownership Guard (domain=workbench) ===
[OK] Checked 10 changed file(s); 0 ownership violations.
=== [2/4] Compile & V2 Inquiry Test Suite ===
Ran 113 tests in 1.435s
OK (skipped=3)
=== [3/4] Baseline Zero-Regression Guard ===
Ran 9 tests in 0.871s
OK
Ran 8 tests in 0.001s
OK
17 passed
=== [4/4] Offline E2E Walking Skeleton Smoke Check ===
[OK] All gates passed for domain=workbench.
```

### 2.2 专项单测（driver 桥 · 0-Token）

```
$ .venv-agent/bin/python -m unittest discover web/lib/inquiry-v2/python_bridge/tests -v
...
Ran 16 tests in 0.281s
OK
```

覆盖：齐全条件 0 问澄清 / 缺城市 1~3 问 / 多轮答案合并清题 / plan 4 家隔离且 blob 无 `internal_scoring`·`internal_budget` / 信安云只卖不租 1 轮止损 / 易点云查库房 `followup_required` / GoalState 进度与 6 状态枚举 / 5080 替代行单列 / 每条报价必有原话证据 / run 响应无内部预算泄露 / 真实 subprocess stdin→stdout 协议 / 非法子命令 exit 2。

### 2.3 浏览器端到端自测（真实运行）

- 环境：`npm run build` + `next start`（生产模式，:3000），Playwright + chromium headless（视口 1600×1000 @2x）。
- **内置自测钩子 `?selftest=1`**：`自测 13/13 通过 · 430ms`（断言项见页面自测报告区：profile 匹配、深圳自动提取、齐全 0 问、4 家编译、内部字段物理隔离、红线默认关闭、4 家结果、1 轮止损、待跟进置位、替代单列、GoalState 非空、4070 档位行、响应无内部预算）。
- **手动完整旅程**：输入需求 → 解析 → 生成名单 → 勾选授权 → 启动 → 4 家执行行（优易 8 轮 16/16、联想 9 轮 16/16、易点云 7 轮 15/16、信安云 1 轮 1/1 不匹配）+ 5 组比价分组渲染。
- 截图（绝对路径，真实运行采集）：
  1. `/tmp/m3-shots/1-consult-v2-initial.png` — 初始三栏
  2. `/tmp/m3-shots/2-consult-v2-manual-run.png` — 手动旅程全景（名单/红线/执行进度/GoalState/比价表/待跟进）
  3. `/tmp/m3-shots/3-consult-v2-selftest.png` — 自测钩子 13/13 PASS + 三栏完整数据
  4. `/tmp/m3-shots/4-consult-regression.png` — 老 `/consult` 回归（登录墙渲染完好）

### 2.4 Web 构建

```
$ npm run lint    # 0 error 0 warning
$ npm run build   # ✓ Compiled successfully · /consult-v2 7.97kB · 4 个 /api/inquiry-v2/* 路由全部生成
```

### 2.5 老 `/consult` 回归

页面 200、登录墙正常渲染（截图 4）；无本次改动引入的 console error。注：trace 中 `/api/consult/me` 503 为老页面代理的 Python 服务未启动的基线行为（本次零改动该链路，改动文件清单可证）。

## 3. M0 Schema 变更诉求

无。

## 4. 遗留风险与下一步建议

1. **门禁自污染交互（非本域文件）**：门禁第 4 步 offline demo 会重写 tracked 文件 `docs/spec/reports/demo-e2e-report.md`（仅「运行时间」一行），导致**同一工作树第二次**跑 guard 报 ownership violation。建议 Main 域在 demo 落盘处去掉时间戳或改写到 `/tmp`（`scripts/` 为 Main 域所有）。本域每次跑门禁前后已用 `git checkout --` 恢复该文件。
2. **供应商脚本 fixture 双份**：`driver.py` 内置 `DEMO_SUPPLIER_SCRIPTS` 快照（与 `scripts/run-inquiry-v2-demo.py` 同源）。刻意复制以守住 ownership 边界（桥不 import `scripts/`）；若 Main 域更新首供剧本，请同步通知 workbench 域。
3. **会话状态在前端**：API 全部无状态（spec/intake JSON 由前端持有并回传，Python 端 `model_validate` 重校验），刷新页面即丢会话。M4 若做多会话/断点续跑，建议加服务端 session store。
4. **执行渐显为前端动画**：`run` 是一次性同步返回（offline 4 家 <5s），中栏逐家渐显是展示层动画。M4 接 L2/L3 真实通道时需改为 SSE/轮询的逐家流式。
5. **下一步建议**：T3.2 可把右栏比价表接 `compare/feishu_writer.py` 出飞书多维表格；自测钩子断言值建议在 Main 域冻结 fixture 后固化为黄金值（当前用结构断言，避免剧本微调导致脆断）。
