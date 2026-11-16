# Persona Voice

自建 LiveKit 中文语音 AI，支持浏览器语音和安卓 SIM 电话。当前服务器在腾讯云；运营商商业 SIP 线路尚未接入。

正式工作台：https://phone.hehaizhao.site/consult （独立管理员登录）。基础语音页：https://phone.hehaizhao.site/ （访问码）。

## 先看这几份文档

费用选型先看 [四家 Token 与每分钟费用总表](docs/TOKEN_COSTS.md)，包含模型、单价、套餐及采集方法。

|需要了解什么|唯一主入口|
|---|---|
|整条链路怎么搭起来、遇到什么问题、如何排查|[链路 Q&A](docs/QA.md)|
|保留哪些 TTS 和电话测试、怎么验证|[核心测试](docs/CORE_TESTS.md)|
|小米 MiMo 用量与预算|[MiMo Token](docs/Mimo_token.md)|
|百度 Lite/Pro 与独立 TTS 预算|[百度 Token](docs/baidu_token.md)|
|字节火山豆包用量与费用|[火山 Token](docs/volcengine_token.md)|
|千问用量、已有证据与缺测项|[千问 Token](docs/qwen_token.md)|

以上是日常保留的六个核心入口。四家文档的计费单位、模型和采集口径不同，不直接拿总 Token 或每分钟数字排序。

## 当前链路

```text
接听手机 ↔ 运营商 ↔ 安卓 SIM / Voice SIP Agent ↔ Asterisk ↔ LiveKit SIP
                                                               ↕
浏览器 ──────────────────────────────────────────────── LiveKit 房间
                                                               ↕
                                                         Python AI Agent
```

USB/ADB 用于配置与排障，不传通话音频。电话目前固定配置 SIM 2（逻辑槽位 1），受号码白名单、单通互斥与时长限制保护。实际主叫由实体 SIM 决定，不能靠 Caller ID 任意更换。

默认路线为千问 ASR → DeepSeek → 千问 TTS；另保留 MiMo 流水线、千问/豆包/百度原生实时路线。当前代码中的六条路线、凭据来源与使用边界见 [路线说明](docs/OPERATIONS.md)。MiMo Pro 费用预算不代表线上 LLM 已从 DeepSeek 切换。

## 操作与部署

- [运维手册](docs/OPERATIONS.md)：工作台、六条语音路线、手机网关、部署、备份和恢复。
- [测试结果索引](docs/performance/README.md)：TTS 两通测试、路线比较、合并历史和脱敏 JSON。

技术栈：Next.js 15、React、Python LiveKit Agents、自建 LiveKit Server、LiveKit SIP、Asterisk、Redis；正式工作台使用 PostgreSQL 保存配置、会话、转录与报告。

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

先填写服务端 `.env`。若与生产连接同一个 LiveKit，设置不同的 `LIVEKIT_AGENT_NAME`，避免开发进程接收生产任务。另开终端：

```bash
cd web
npm ci
node --env-file=../.env node_modules/next/dist/bin/next dev --turbopack
```

基础语音页使用 `.env` 的访问码和模型凭据；正式 `/consult` 还需要数据库及独立后台配置，见工作台手册。远程麦克风访问需要 HTTPS。

## 验证与发布

本地离线检查：

```bash
.venv-agent/bin/python -m unittest discover -s tests -v
cd web
npm run lint
npm run build
```

模型探针、房间联调和真实拨号按 [核心测试](docs/CORE_TESTS.md) 单独执行；不把健康接口成功当成音频通过。

`main` 推送会触发 GitHub Actions 检查、构建、同步并重启 Web/Agent。本地清理不会自动发布；发布应避开活动会话。普通部署不替代 Asterisk、SIP 桥或私有电话控制台的显式配置安装。数据库、`.env`、`data/` 和私有输出保留，备份时另存数据库及加密密钥。

`v1.0.0` 是 2026-11-03 已验证的历史基线；之后各模型的验证证据分别记录，不将该基线等同于当前全部路线已完成验收。长期待机、弱网、并发及各路线手机释放需独立核实。

## 目录与维护

- `services/agent/`：AI 与模型适配；`services/phone-console/`：私有电话控制。
- `web/`：基础语音页、正式工作台及 API。
- `scripts/`、`tests/`：运维、核心验证、费用复算与离线回归。
- `docs/`、`ops/`：核心说明和部署；历史实验集中在三个 `HISTORY_*.md`。
- `BigApple输出/`、`data/`：被 Git 忽略的私人证据和运行数据，不公开转录、Key 或密码。

新增排障结论更新 Q&A，费用更新对应供应商文档，核心验收更新测试索引。不要为同一次测试再创建多个互相矛盾的“当前状态”说明。
