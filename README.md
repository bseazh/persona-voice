# Persona Voice

自建 LiveKit 中文语音 AI，能打真实电话做询价：贴一段任务描述，AI 解析成任务卡和问题清单，按清单给供应商打电话，挂断后整理成回传表。

正式工作台：<https://phone.hehaizhao.site/consult>（独立管理员登录；根路径自动跳到这里）。

## 它怎么跑

```text
接听手机 ↔ 运营商 ↔ 安卓 SIM 网关 ↔ Asterisk ↔ LiveKit SIP
浏览器（工作台）─────────────────────────────── LiveKit 房间
                                                      ↕
                                               Python AI Agent
```

- **电话**：安卓手机插实体 SIM 负责拨号，经 Asterisk 接进 LiveKit。固定用 SIM 2（逻辑槽位 1），主叫号由实体卡决定。只能拨白名单里的号码，同一时间只有一通，单通上限 10 分钟。USB/ADB 只用于配置和排障，不传通话音频。运营商商业 SIP 线路尚未接入。
- **语音路线**（两条）：`pipeline-minimax`（默认）千问流式 ASR → qwen-flash → MiniMax 流式 TTS，可打断；`qwen-realtime` Qwen 全双工，克隆音色。
- **通话模板**：全部是数据（人设、任务字段、品类卡、步骤、口径、红线、回传列）。换业务 = 加一个模板对象，不改前端。见 [询价工作台（旧六步工作台，已随重构下线）](docs/archive/pre-refactor/询价工作台.md)。
- **工作台**（Next.js）：六步流程——填写任务 → 解析字段 → 问题清单 → 拨打电话 → 任务池 → 逐字稿与回传。PostgreSQL 保存配置、会话、转录和报告。
- **模型**：对话与报告用阿里云百炼 `qwen-flash`。

## 从哪开始

文档按用途分文件夹，入口只有一张表：[文档索引](docs/README.md)。

| 想做什么 | 看这里 |
|---|---|
| 了解整体架构 | [架构总览](docs/current/架构总览-2026-11-20.md) · [文件树导览](docs/current/文件树导览.md) |
| 改通话话术、加一种业务 | [场景档案](services/task/profiles/)（话术与偏好在档案里，见 AGENTS.md 第 6 节） |
| 部署、恢复网关、备份 | [运维手册](docs/current/OPERATIONS.md) |
| 排查故障 | [链路 Q&A](docs/current/QA.md) |
| 验证改动 | [核心测试](docs/current/CORE_TESTS.md) |
| 工作站租赁询价需求 | [docs/rental-inquiry/](docs/rental-inquiry/) |
| 最近改了什么 | [更新日志](docs/current/更新日志.md) |

## 本地启动

需要 Node.js 22.22+、Python 3.12+、FFmpeg、LiveKit 及模型权限。

```bash
cp .env.example .env
python3.12 -m venv .venv-agent
source .venv-agent/bin/activate
pip install -r services/agent/requirements.txt
python -m livekit.agents download-files
python services/agent/agent.py dev
```

先填写服务端 `.env`。若与生产连接同一个 LiveKit，设置不同的 `LIVEKIT_AGENT_NAME`，避免开发进程接收生产任务。

工作台另开终端。`/consult` 需要数据库和下面几个环境变量（值自己定，别提交）：

```bash
cd web
npm ci
export CONSULTATION_DATABASE_URL=postgresql:///persona_consult_local  # 本地 PostgreSQL 库
export CONSULTATION_ADMIN_PASSWORD='<至少 24 位>'
export CONSULTATION_ENCRYPTION_KEY='<64 位十六进制>'
export CONSULTATION_PUBLIC_ORIGIN=http://127.0.0.1:3000             # 必须与浏览器访问地址一致
export PERSONA_PROJECT_ROOT="$(cd .. && pwd)"
node --env-file=../.env node_modules/next/dist/bin/next dev --turbopack
```

模型凭据从 `.env` 读；`.env` 里的 Key 不可用时，用环境变量覆盖 `DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`LLM_MODEL`（变量名是历史命名，实际走百炼）。

## 验证与发布

本地离线检查（推送前全部要过）：

```bash
.venv-agent/bin/python -m compileall -q services/agent
.venv-agent/bin/python -m unittest discover -s tests
node scripts/test-templates.cjs
cd web && npm run lint && npm run build
```

界面走查需要本地 dev server 和模型凭据：`node scripts/selftest-ui-v2.cjs`（六步截图）、`node scripts/selftest-ui-flow.cjs`（真实模型文字演练，不拨电话）。模型探针和真实拨号按 [核心测试](docs/current/CORE_TESTS.md) 单独执行，不把健康接口成功当成音频通过。

推送到 `main` 会触发 GitHub Actions：跑测试、构建、把整个仓库同步到服务器并重启 Web 和 Agent。**重启会掐断正在进行的电话**，发布前确认没有通话。部署不替代 Asterisk、SIP 桥和电话控制台的手工配置；数据库、`.env`、`data/` 和私有输出不在部署范围内，备份时另存数据库及加密密钥。

## 目录

```text
persona-voice/
├── services/agent/          Python AI Agent（语音路线、通话编排、知识库检索）
├── services/phone-console/  私有拨号控制台
├── web/                     Next.js 工作台与 API
├── ops/                     systemd、Asterisk 拨号计划、SIP、Caddy 样例
├── scripts/                 部署、验收、自测脚本；archive/ 存已下线的
├── tests/                   Agent 离线回归
├── docs/                    文档，五类：current / rental-inquiry / report / reference / archive
├── knowledge/               知识库导入源资料
└── .github/workflows/       CI
```

不入库（`.gitignore`）：`.env`、`.env.local`、`.venv*/`、`data/`、`BigApple输出/`（私有证据与录音）、`vendor/`（安卓网关 App 源码参考）、`Assets_/`、`web/node_modules/`、`web/.next/`。

## 约定

- 排障结论写进 Q&A，费用更新到对应供应商文档，验收更新测试索引；不在 `docs/` 根目录新建文件。
- 测试阶段不拨打真实供应商号码；演练只打白名单内的接听号。
- 历史基线 `v1.0.0`（2026-11-03）不等同于当前路线已全部验收；长期待机、弱网、并发需独立核实。
