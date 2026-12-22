# Persona Voice

自建 LiveKit 中文语音 AI，能打真实电话做询价：贴一段任务描述，AI 解析成任务卡和问题清单，按清单给供应商打电话，挂断后整理成回传表。

正式工作台：<https://phone.hehaizhao.site/consult-v2>（独立管理员登录；根路径自动跳到这里）。

**🚀 第一次接手？先看 [Quick Start：从零跑通一通 AI 电话](docs/current/QUICK_START.md)**（手机两件套安装 + 白名单〔拨出/接入〕配置 + 一键体检 + 第一通电话）。

## ⚡ 一条命令跑通（复制粘贴即可）

**给 AI Agent 的**（Codex / Claude Code / 豆包 / OpenCode / ZCode 等通用——整段复制发给它）：

```text
请把 AI 电话系统跑通。手机已用 USB 连接电脑并允许了 USB 调试。按顺序执行 docs/ 仓库里的三步：
1) bash scripts/quickstart-setup.sh --gateway-number <网关手机号，不知道就先跳过接听验证>
   （中途唯一需要人的动作：拿起手机在 Voice SIP Agent 的 Health 页点 Grant Shizuku 允许弹窗，然后回车继续）
2) bash scripts/quickstart-check.sh —— 必须全部 [ok] 才继续；有 [!!] 就按提示修复后重跑
3) bash scripts/quickstart-dial.sh —— 拨打白名单自测号 19221659824，自动确认接通与录音后汇报录音路径
完成后逐条汇报三步的结果与失败原因。安全约束：只允许拨打白名单号码 19221659824，绝不拨打任何其他号码；不要修改服务器配置。
```

**给人的**（自己有终端时，一行串起来；中途手机点一次 Grant Shizuku 弹窗）：

```bash
bash scripts/quickstart-setup.sh && bash scripts/quickstart-check.sh && bash scripts/quickstart-dial.sh
```

两步出问题都有处置指引；细节与手动路径见 [docs/current/QUICK_START.md](docs/current/QUICK_START.md)。

## 当前栈（2026-12-16）

| 件 | 现状 |
|---|---|
| 主脑/记账 | `deepseek-v4.1-flash-1214`（12-16 从 qwen-plus 换入：30 题 30/30、模拟矩阵硬项 22/27 历史最高） |
| 语音路线 | 单线 `pipeline-minimax`：千问流式 ASR → 主脑 → MiniMax bidi 流式 TTS，可打断（qwen-realtime 等其余路线已随重构下线） |
| 回合架构 | 两脑分离 + `turn.py` 三段（hear/begin/finish）——真机/文字/模拟同一份；总开关 `VOICE_TURN_ENGINE`（默认 unified，可切 legacy 回退） |
| SIM 网关 | 安卓手机 + Voice SIP Agent + Shizuku（免 root 接管蜂窝来电/去电），Asterisk 桥接 |

## 它怎么跑

```text
接听手机 ↔ 运营商 ↔ 安卓 SIM 网关 ↔ Asterisk ↔ LiveKit SIP
浏览器（工作台）─────────────────────────────── LiveKit 房间
                                                      ↕
                                               Python AI Agent
```

- **电话**：安卓手机插实体 SIM 负责拨号与接听（App 来电接管按卡槽开启），经 Asterisk 接进 LiveKit。固定用 SIM 2（逻辑槽位 1）。只能拨白名单里的号码，同一时间只有一通，单通上限 10 分钟。USB/ADB 只用于配置和排障，不传通话音频。运营商商业 SIP 线路尚未接入。
- **通话话术**：全部在场景档案与话术配置台（`/consult-v2/phone`，可改开场句；19 条说话准则只读展示、预览与电话同一份代码渲染）。
- **工作台**（Next.js）：真机测试专页 + 询价任务队列 + 逐字稿与回传。PostgreSQL 保存配置、会话、转录和报告。

## Quick Start（从零跑通）

1. 手机装两件套：[Shizuku](https://shizuku.rikka.app/zh-hans/) + Voice SIP Agent（APK 见 `vendor/android-voice-sip-agent/`），App 里 Grant Shizuku。
2. 白名单两方向都配：**拨出**（工作台/控制台/Asterisk 三层 + 网关 `prefixes`）与**接入**（App 来电接管按卡槽开启）——详见 [Quick Start 第 2 节](docs/current/QUICK_START.md)。
3. 一键体检：

```bash
bash scripts/quickstart-check.sh    # 本机 ADB + 服务器服务 + readiness，不拨号
```

4. 全 `[ok]` 后拨白名单自测号 `19221659824`（工作台页面或 `scripts/dial-v2-selftest.py`）；接听自测 = 用你自己的手机拨网关号码，AI 应答。

## 常用命令

```bash
# 本地开发
cd web && npm run dev

# 测试（改代码后必跑）
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q   # Python 回归
node --test web/tests/*.test.mjs                                                  # 网页测试
bash scripts/ci-inquiry-v2.sh                                                     # 全量门禁（发布前必过）

# 评测（自动验收，模型口径显式指定）
INQUIRY_CHAT_MODEL=deepseek-v4.1-flash-1214 INQUIRY_L1_LIVE_MODEL=deepseek-v4.1-flash-1214 \
  .venv-agent/bin/python scripts/eval_hard_scenarios.py                            # 30 题难场景
.venv-agent/bin/python scripts/sim_call.py --matrix                               # 模拟通话 27 通

# 线路体检（服务器上，不拨号）
.venv-agent/bin/python scripts/dial-v2-selftest.py --readiness-only
```

## 部署与纪律

- **推送到 `main` = 发布**：流水线跑门禁 → 构建 → rsync 到服务器 → 重启 Web 和 Agent。**重启会掐断正在进行的电话**，发布前确认没有通话。
- 铁律：外呼只打白名单号（默认仅 `19221659824`）；不开启背景音；提示词预算 ≤1200 字；改了 `web/` 必须同步 standalone 静态资源。
- 不入库：`.env`、`data/`、`BigApple输出/`、`vendor/`、`Assets_/`、`web/node_modules/`、`web/.next/`。数据库另存备份。

## 目录

> 文件级职责索引、提示词 3 点归属与「如无必要、勿增实体」防膨胀规范见 [docs/ARCHITECTURE_INDEX.md](docs/ARCHITECTURE_INDEX.md)。

```text
persona-voice/
├── services/agent/          Python AI Agent（语音路线、回合入口分派、静音看门狗）
├── services/conversation/   统一回合函数（turn.py 三段）、模拟通话（simulated_call/call_loop）
├── services/ledger/         记账脑：听与提取、目标账本、护栏
├── services/task/           询价任务：契约、场景档案、编译、SQLite 队列
├── services/delivery/       防幻觉终检与比价
├── services/phone-console/  私有拨号控制台
├── web/                     Next.js 工作台与 API（/consult-v2/phone 真机专页 + 话术配置台）
├── ops/                     systemd、Asterisk 拨号计划、SIP、Caddy 样例
├── scripts/                 部署、体检（quickstart-check）、评测、自测脚本；archive/ 存已下线的
├── tests/、web/tests/       离线回归（回合入口等价测试、模拟通话替身测试都在这）
├── vendor/android-voice-sip-agent/  安卓网关 App（源码与安装文档，不入库）
└── docs/current/            QUICK_START / AGENT_PHONE_RUNBOOK / OPERATIONS / CORE_TESTS
```

## 文档地图

| 想做什么 | 看哪份 |
|---|---|
| 从零跑通一通电话（含手机两件套、白名单拨出/接入） | [docs/current/QUICK_START.md](docs/current/QUICK_START.md) |
| 排障、录音复盘、部署与门禁 | [docs/current/AGENT_PHONE_RUNBOOK.md](docs/current/AGENT_PHONE_RUNBOOK.md) |
| 换号/SIM/路由运维 | [docs/current/OPERATIONS.md](docs/current/OPERATIONS.md) |
| 测试入口与口径 | [docs/current/CORE_TESTS.md](docs/current/CORE_TESTS.md) |
| 当前需求与执行记录（含每一步前后对比） | [docs/intent/buyer-talk/](docs/intent/buyer-talk/)（intent → spec → plan → report） |
| 给 Agent 的接手须知（铁律、踩坑） | [AGENTS.md](AGENTS.md) |
