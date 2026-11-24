# Persona Voice

自建 LiveKit 中文语音 AI，支持浏览器语音和安卓 SIM 电话。当前服务器在腾讯云；运营商商业 SIP 线路尚未接入。

正式工作台：https://phone.hehaizhao.site/consult （独立管理员登录）；根路径自动跳转工作台（旧基础语音页已下线）。

## 2026-11-24 更新

- **询价工作台重构（本地完成，未部署）**：`/consult` 改为「任务池 → 拨打 → 回传记录」三页，线路/语音/模型设置收进右上角 ⚙。采购 v1 模板删除，改为数据化的通话模板（任务字段、品类卡、步骤、红线、回传列）；粘贴一段任务描述即可解析任务卡、生成问题清单。通话中的问题清单编排现在两条语音路线都生效，并在线路时长上限前 40 秒强制收尾。详见 [询价工作台](docs/询价工作台.md)。

## 2026-11-23 更新

- **⭐ 动态问题大纲 + ReAct 式通话进度编排（M2+M3）已上线**：拨号面板勾选「动态问题大纲」（默认开）→ 拨号前 qwen-flash 按今日通话要点生成个性化问题清单（失败静默回退固定六问）；通话中 Python 编排层每轮抽槽位（answered/partial/skipped+原话证据）、≥12s 节流把「通话进度」注回 qwen 会话，让 AI 优先问未完成的题、对方主动给的信息先接住再回主线。诊断时间线新增中文事件（大纲已生成/进度核对/进度已注入）。服务器实测：大纲生成 5 题 5.5s、透传链路 5/5 PASS。实现与验收口径见[调研规划](docs/动态问题大纲与ReAct对话接管-调研规划.md)，验收脚本 `scripts/verify-outline-{gen,open}.py`。
- **网关环境音专项说明**：[网关手机环境音专项说明](docs/网关手机环境音专项说明.md)——回答「拨出手机 13660199577 会不会把环境声打进通话」：网关全程数字桥接（下行 VOICE_DOWNLINK 提取 / 上行数字注入），麦克风路径在代码层不存在，环境音唯一入口是对端手机麦克风；附验证实验设计（并入两卡轮测），图文版已写入飞书 wiki。
- **动态问题大纲 + ReAct 式对话接管调研**：[动态问题大纲与ReAct对话接管-调研规划](docs/动态问题大纲与ReAct对话接管-调研规划.md)——按 Leader 会议方向（现阶段知识库暂不接入演示主线）：通话前 LLM 生成个性化问题大纲，通话中「模型管聊天、编排层管记账」，三方案对比（推荐半托管）、过渡衔接行为规则、M2/M3/M4 分阶段计划与双卡轮测安排。

## 2026-11-24 更新

- **询价工作台重构 + 真实模型自测**：/consult 重构为「任务池 / 拨打 / 回传记录」三页 + 顶栏状态胶囊 + ⚙ 设置抽屉；通话模板改为数据（templates.ts：人设/12 任务字段/11 品类卡/8 步/8 口径/红线/回传列/上限），两条语音路线（MiniMax 流式 moss 音色、Qwen 全双工）都挂问题清单编排。真实模型全链路自测 14 场景（11 品类全覆盖+脏任务+缺项+越界诱导）：9 项判定 126/131，未过 3 项为供应商人设耗尽轮次（收尾点名兜住）。自测中发现并修复：口语公司名解析、大纲防注入与 9+ 题裁剪降级、未登录 401 轮询。脚本 scripts/selftest-{tasks,calls,reports}；口径见 docs/询价工作台.md。

## 2026-11-20 更新

- **`pipeline-minimax` 路线合并**（Worktree_Minimax）：千问 ASR → qwen-flash 流式 → **MiniMax bidi 流式 TTS**——协议级真打断、首块 0.5–0.9s、单通上限放宽到 **10 分钟**（拨号计划 L(600000)）；RPM 限流治理四件套（1002 软退避/共享会话/2 事件轮/限速策略），31 轮通话自然收尾验收通过，详见 [路线文档](docs/minimax-pipeline-route.md) 与 [RPM 通俗解释](docs/performance/minimax-rpm-explained.md)。
- **口语化六问重写**：每题 2 种自然礼貌口语变体轮换（「能否给我推荐一下…」「方便说一下…」），移除教模型逐字强调的指令（曾致「比较主打的..滚筒筛」式句中怪停顿）；智能轮次阈值 0.35 → **0.30**（接话更快）。
- **全面架构梳理**：新增 [架构总览](docs/架构总览-2026-11-20.md) 单页快照（全景链路/七路线矩阵/音色状态/时延实测/日志链/知识库/限制）+ [文件树导览](docs/文件树导览.md)（核心文件逐个标注）+ [下一轮规划提案](docs/下一轮规划提案-2026-11-20.md)（P0–P5 优先级与依赖）。
- **工作台三处增强**：咨询记录列表加「语音路线」标识；报告页展示本次 LLM token 用量；诊断时间线补中文标签（供应商转写 / AI 说出口原文 / 检索全过程 / 逐轮时延）。
- **飞书汇报**：《AI 电话采购谈判系统 · 阶段汇报（Demo 定型）》已写入飞书 wiki（含架构/实测数据/边界/下一步），供 Leader 直接查阅。

## 2026-11-19 更新摘要（Worktree_Minimax）

- **新路线 `pipeline-minimax`**：千问流式 ASR → LLM（qwen-flash）→ **MiniMax bidi 流式 TTS**（`wss://api.minimax.cn/ws/v1/t2a_v2_bidi`，speech-2.8-hd，16k mono PCM）。与 11-18 的 S2S 实验路线不同：TTS 只管合成、LLM 独立（模板遵循与主路线同级）、打断走 SDK barge-in 真取消（cancel + 清队列 + 清缓冲，协议 `task_cancel` 亦可用）。设计对照与红线执行见 [pipeline-minimax 路线说明](docs/minimax-pipeline-route.md)。
- **免浏览器验收**：`scripts/voice_chain_connectivity_quick.py` 三件套——文字链路时延分布（LLM 首块/TTS 首块/可播放首块，20 次）、打断停播延迟（10 次，目标 ≤500ms）、VAD 三档（1200/1600/2000ms）抢话率与接话延迟曲线。实测数据见 [性能文档索引](docs/performance/)。

## 2026-11-18 更新摘要

- **LLM 切换**：DeepSeek 官方（欠费）→ 阿里云百炼 `qwen-flash`（OpenAI 兼容端点），文字咨询与电话报告均生效；工作台 LLM 端点支持 `DEEPSEEK_BASE_URL` 环境变量。
- **克隆音色上线**：用户本人声音经声音复刻 API 克隆（plus/flash 双绑定），Qwen 全双工默认使用克隆音色；语速 `QWEN_SPEECH_RATE`（默认 1.1，实测 1.2 偏快）；情绪增强/中文锁定/采购领域热词已接入会话配置。调优全过程见 [实时语音自然度调优记录](docs/实时语音自然度调优记录.md)。
- **口语化与日志**：三处提示词加入真人电话人设与语气词/停顿规则（修正此前"逐字强调"反效果）；新增审计事件 `qwen_user_transcript` / `qwen_spoken_text` / `qwen_spoken_response`（记录用户转写、AI 说出口的原文与逐轮 token 用量）。
- **知识库重建**：OpenViking 迁至新账号企业版库，7 份厂商资料重导入；采购模板支持**任意型号自动查库核对 + 工况匹配评估 + 供应商反问固定口径 8 问**；检索实测 0.25–0.42s。
- **MiniMax 端到端实验路线**：新增 `minimax-realtime`（OpenAI Realtime 风格协议，自定义传输修补 item.status/事件改名/客户端静音提交与丢帧式打断）。平台限制：无 response.cancel、模型固定 abab6.5s-chat，保留为实验备选，详见 [MiniMax API 文档存档](docs/minimax-api/)。
- **文档与清理**：新增 [采购通话问题卡](docs/采购通话问题卡.md)、[Token 费用报价单](docs/Token费用报价单.md)、[Qwen API 文档库](docs/qwen-api/)（16 页）、调优记录；删除旧基础语音页与 7 个一次性脚本，根路径 308 跳转工作台。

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
|Qwen 语音对话/克隆 API 文档（本地存档）|[Qwen API 文档库](docs/qwen-api/)|
|当前生产链路单页快照（路线/音色/时延/日志/限制）|[架构总览](docs/架构总览-2026-11-20.md)|

以上是日常保留的八个核心入口（另有费用总表与架构总览两个常备入口）。四家文档的计费单位、模型和采集口径不同，不直接拿总 Token 或每分钟数字排序。

## 当前链路

```text
接听手机 ↔ 运营商 ↔ 安卓 SIM / Voice SIP Agent ↔ Asterisk ↔ LiveKit SIP
                                                               ↕
浏览器 ──────────────────────────────────────────────── LiveKit 房间
                                                               ↕
                                                         Python AI Agent
```

USB/ADB 用于配置与排障，不传通话音频。电话目前固定配置 SIM 2（逻辑槽位 1），受号码白名单、单通互斥与时长限制保护。实际主叫由实体 SIM 决定，不能靠 Caller ID 任意更换。

默认路线为千问 ASR → LLM（现经百炼 qwen-flash）→ 千问 TTS；另保留 MiMo 流水线、千问/豆包/百度原生实时路线、2026-11-18 的 **MiniMax 端到端实验路线（`minimax-realtime`，试用）**，以及 2026-11-19 的 **`pipeline-minimax`（千问 ASR + LLM + MiniMax bidi 流式 TTS）**。当前代码中的语音路线（8 个路线 ID，含 pipeline-mimo-all 变体）凭据来源与使用边界见 [路线说明](docs/OPERATIONS.md)。电话报告与文字咨询由 qwen-flash 生成。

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

正式 `/consult` 需要数据库及独立管理员配置，见工作台手册；远程麦克风访问需要 HTTPS。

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
- `web/`：正式工作台及 API。
- `scripts/`、`tests/`：运维、核心验证、费用复算与离线回归。
- `docs/`、`ops/`：核心说明和部署；历史实验集中在三个 `HISTORY_*.md`。
- `BigApple输出/`、`data/`：被 Git 忽略的私人证据和运行数据，不公开转录、Key 或密码。
- `docs/qwen-api/`、`docs/minimax-api/`：供应商语音 API 文档本地存档；`docs/采购通话问题卡.md` 为接听演示时的对照卡；`docs/Token费用报价单.md`、`docs/实时语音自然度调优记录.md` 为成本与调优记录；`scripts/archive/` 存放已归档的历史脚本。

新增排障结论更新 Q&A，费用更新对应供应商文档，核心验收更新测试索引。不要为同一次测试再创建多个互相矛盾的“当前状态”说明。
