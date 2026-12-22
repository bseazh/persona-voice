# AGENTS.md — Persona Voice 项目 Agent 接手指南

> 本文件是给所有接入本仓库的 AI Agent 使用的统一入口，也是仓库里唯一的约定来源。只写第一天必须知道的内容。

## 1. 项目一句话定位

自建 **LiveKit + Asterisk + Android SIM 网关** 的中文企业级 AI 外呼询价系统。核心链路：`网页/API → phone-console → Asterisk SIP → Android 网关手机 → 运营商电话网`，音频实时进出 `persona-voice-agent`。当前目标：先交付工作站租赁首单。

## 2. 想跑通「接通打电话」

必读 [`docs/current/AGENT_PHONE_RUNBOOK.md`](docs/current/AGENT_PHONE_RUNBOOK.md)（五层放行检查、ADB/Asterisk 体检、V2 拨号脚本、拉取录音、故障速查）。

## 3. Commands

在仓库根目录执行。

| 用途 | 命令 | 通过时的输出 |
|---|---|---|
| Python 回归（改 `services/` 后必跑） | `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q` | `Ran 643 tests` / `OK (skipped=5)` |
| 网页测试（改 `web/` 后必跑） | `node --test web/tests/*.test.mjs` | `# tests 49` / `# pass 49` / `# fail 0` |
| Lint | `cd web && npm run lint` | 0 errors（现存 3 条 warning，均不在本轮改动文件） |
| 构建 | `cd web && npm run build && cp -r .next/static .next/standalone/.next/static` | 构建成功且静态资源已同步 |
| 白盒回放（复盘一通电话每一轮为什么这么说） | `.venv-agent/bin/python scripts/inspect_call_trace.py <session_id>`（`--events-file` 离线、`--static-head` 看静态头） | 一轮一卡：注入的 system 全文 → 主脑原话 → 送 TTS → 实际播出 → 账本滞后 |
| 30 题难场景回归（改回合逻辑后必跑，需要模型 API Key） | `.venv-agent/bin/python scripts/eval_hard_scenarios.py` | 脚本正常输出通过率 |
| 模拟通话（自测尺子，AI 演供应商） | `.venv-agent/bin/python scripts/sim_call.py`（`--matrix` 27 通全跑；`--script-file scripts/sim-scripts/<台词本>.json` 让对方照真机原话念） | 逐字稿、白盒 trace（`inspect_call_trace.py --events-file <trace>`）与汇总写入 `data/sim-calls/`，硬检查项不过退出码 1 |
| 全量门禁 | `bash scripts/ci-inquiry-v2.sh` | 末行 `[OK] All gates passed` |
| 本地开发 | `cd web && npm run dev` | 开发服务器启动 |

## 4. 铁律与绝对红线

1. **未经用户明确确认，严禁向任何新的外部陌生号码拨打电话。** 自测只用白名单测试号 `19221659824` 或 `--readiness-only`。
2. **不要把提示词改回 1,200 字以上的问卷长稿。** 线上运行的是两脑分离（`INQUIRY_DECOUPLED_CHAT=1`）加代码级回合状态机（`TurnPolicyEngine`）。
3. **不要开启 `BackgroundAudioPlayer`（办公室底噪、键盘声）。**
4. **改了 `web/` 必须同步 standalone 静态资源。** 线上 `persona-voice-web` 运行 `.next/standalone/server.js`，构建后必须执行上面表格里的 `cp -r` 再重启。
5. **每次改动必须跑回归。** Python 改动跑 Python 回归，网页改动跑网页测试和 lint，回合逻辑改动加跑 30 题。
6. **发布会重启 Web 和 Agent，重启会掐断正在进行的通话。**

## 5. 重构约定（2026-12-09 确定，违反会返工）

重构的规格和计划在 `docs/refactor/spec.md` 与 `docs/refactor/plan.md`。

- **如无必要、勿增实体（防膨胀铁律）**：新增能力优先并入职责最贴近的已有模块，不轻易新建碎文件；所有提示词与业务话术只允许归属 3 处（`services/task/profiles/*.json`、`services/conversation/prompt_builder.py`、`services/conversation/turn_mode.py`），输出流清洗统一放 `services/conversation/de_robotize.py`。增删核心文件须同步更新 [`docs/ARCHITECTURE_INDEX.md`](docs/ARCHITECTURE_INDEX.md)。
- **回合逻辑只写一份。** 新的回合逻辑写进统一的回合函数，不要在 `llm_node`、`step_live_session`、`TextSimRunner` 里各加一份。统一回合函数落地之前，改动回合行为必须三处同步，并在提交说明里写明。
- **新增一条回合规则，必须合并或删除一条旧规则**，并登记到规则清单。目标是把规则降到 10 条以内。
- **不新增切源码式的测试。** 不用 `ast.parse` 加 `exec` 执行方法源码，不读源码后断言某行文字存在。测试一律通过接口验证行为。
- **不新开存储位置。** 通话相关的记录要带通话编号；新增字段加在现有的表里。大块内容存文件，数据库只存引用。
- **重构期间不加新功能**，只修影响真机通话的问题。名单导入、录音进工作台、自动打分等排在重构之后（模拟通话里的 AI 评审只是离线尺子、不进线上，不在此列）。
- **搬目录的提交不混入逻辑修改。** 移动文件和改行为分开提交。
- **以下代码已确定删除，不要在其上继续开发**：旧六步工作台（`web/app/consult/`）、已下线的语音路线（含 `qwen-realtime`）、旧版提示词 `build_agent_b_system_prompt` 与单脑分支、跨行业能力。
- **记忆、日志、自评三个系统只留接口。** 本轮只打通通话编号贯穿和上下文统一拼装。

## 6. 架构地图

**5 个进程**：浏览器页面、Web 服务（Next.js 15 standalone）、按请求拉起的 Python 桥、LiveKit Agent（每个房间一个）、拨号控制台。LiveKit、SIP、Asterisk 和安卓网关手机是服务器上的基础设施，配置在 `ops/`，程序不在仓库里。

**现在的目录**（文件级职责与提示词 3 点归属见 [`docs/ARCHITECTURE_INDEX.md`](docs/ARCHITECTURE_INDEX.md)）：

| 目录 | 职责 |
|---|---|
| `services/conversation/` | 通话循环与通话档案：统一回合函数（`turn`/`rules`/`context`/`brain`）、提示词与回复处理（`prompt_builder`/`de_robotize`/`tts_normalize`）、回合循环入口（`live_session`/`text_sim`/`livekit_adapter`/`web_voice_bridge`）、文字侧整通循环与模拟通话（`call_loop`/`simulated_call`，命令 `scripts/sim_call.py`）、档案（`archive`）、打分与供应商记忆只留接口（`scoring`/`supplier_memory`） |
| `services/ledger/` | 记账脑：`phone_agent/`（听与提取、护栏、session_core、quick_screen），`goal_manager/`（目标账本） |
| `services/task/` | 询价任务：`schemas/` 契约、`profiles/` 场景档案、`main_agent/` 需求接入与名单编译、`tools/` 检索、`runtime/` SQLite 队列 |
| `services/delivery/` | 核验与交付：`verifier/` 防幻觉终检，`compare/` 比价 |
| `services/agent/` | LiveKit 实时语音 Agent：语音识别、判停、打断、合成，以及真机回合函数 `llm_node`（在 `consultation_voice.py`） |
| `services/phone-console/` | 拨号控制台（Asterisk 管理接口、网关调度） |
| `web/` | 工作台页面、接口路由、TS 与 Python 之间的桥（`lib/inquiry-v2/python_bridge/driver.py`） |
| `scripts/` | 体检、自测拨号、评测脚本 |
| `tests/`、`web/tests/` | 测试 |

**重构后的目标**是 8 个模块：通话循环、记账脑、语音与线路、询价任务、核验与交付、工作台、通话档案与记忆、评测与发布。

**存储**：PostgreSQL 存电话会话、事件和逐字稿（`web/lib/consultation.ts` 建表）；SQLite 存询价任务和演练会话（`services/task/runtime/checkpointer.py` 建表）；录音在服务器的 Asterisk 录音目录。

## 7. Agents 容易踩的坑

- **评测分数不代表真机表现。** `scripts/eval_*.py` 驱动的是评测场的 `step_live_session`；真机用的是 `llm_node`。两边参数和行为不一致，改真机逻辑不能只看评测分数。
- **真机房间的名字以 `sim-ai-` 开头。** `services/agent/agent.py` 里有三处把它当成非真机，改动那里时不要沿用这个判断。
- **单条事件超过 20KB 会被整条拒收，单条逐字稿超过 8,000 字也会被拒**（`web/app/api/consult-agent/route.ts`）。大内容先拆分或存文件。
- **`tts_node` 收到的 `text` 是异步生成器**，对它做 `.strip()` 之类的字符串操作会让合成任务崩溃、AI 全程无声。
- **`tests/` 根目录的测试不在日常 Python 回归命令里。** 门禁脚本用 `discover -s tests` 一次跑全量（含 `tests/inquiry`）；本机没有数据库时 phone 系列测试自动 skip，CI 里由 `CONSULTATION_DATABASE_URL` 指向流水线的 postgres 服务跑全。
- **发布流水线在构建之前运行全量门禁。** `.github/workflows/deploy.yml` 构建前执行 `bash scripts/ci-inquiry-v2.sh`（编译 + 全量 Python 回归 + 网页测试 + offline demo 冒烟），回归不通过就不发布。门禁脚本在本机没有 `.venv-agent` 时回落 `python3`（CI 同款），依赖钉版在 `requirements-ci.txt`。
- **事件先写本地待发件目录再回传**（`data/voice-outbox/`）。不要绕过这条管道直接写数据库。

## 8. 交付前自查

- [ ] 跑了第 3 节里与改动对应的命令，并且通过
- [ ] 改了回合逻辑的话，跑过 30 题回归
- [ ] 改了 `web/` 的话，已同步 standalone 静态资源
- [ ] 没有新增切源码式的测试
- [ ] 没有向陌生号码拨号，没有开启背景音
- [ ] 新增的回合规则已登记，并合并或删除了一条旧规则
