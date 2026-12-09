# 运行与维护

2026-11-05 按现有代码、部署文件和历史验收整理。本次没有连接生产服务器核验实时状态。链路故障看 [Q&A](QA.md)，测试看 [核心测试](CORE_TESTS.md)。

## 工作台与日常拨号

正式入口 https://phone.hehaizhao.site/consult-v2，使用独立管理员密码（登录有效期 12 小时），不是基础语音页访问码。创建文字/网页语音会话或进入电话线路，选择路线、填写标题和白名单内接听号码。网页语音需要主动连接麦克风；电话须经过检查、授权确认后拨打。

会话创建后路线固定；一个请求 UUID 对应同一电话，超时先查原会话，不能换 ID 自动重拨。后台单通互斥与私有控制台拨号去重（PostgreSQL phone_console_calls 表，与工作台同一数据库）共同防止重复呼叫。会话 ID 经 SIP 头传入 Agent，不通过猜测最近一通来关联转录。

正常结束等待告别播放，再释放和归档；“立即挂断”只处理所属通道。关闭浏览器或 SSH 隧道不会自动挂断电话。网页语音最长约 15 分钟，SIM 电话单通上限 10 分钟（L(600000)，620s 兜底）；硬超时不保证告别播放完整。

转录、打断标记、诊断事件及报告分别保存；模型生成文本不等于手机已播放文字。归档后可下载报告和完整转录两个 Markdown；报告失败可重试，原始转录保留。会话时长不等于运营商计费时长。

## 路线与凭据

|路线 ID|普通问答路径|凭据来源|
|---|---|---|
|`pipeline`（默认）|千问 ASR → LLM（qwen-flash，经兼容端点）→ 千问 TTS|工作台千问加密配置 + 服务端 DeepSeek Key|
|`pipeline-mimo`|千问 ASR → LLM（qwen-flash）→ MiMo TTS|千问配置 + DeepSeek Key + `MIMO_API_KEY`|
|`pipeline-mimo-all`|MiMo ASR → LLM（qwen-flash）→ MiMo TTS|`MIMO_API_KEY` + DeepSeek Key|
|`pipeline-minimax`|千问 ASR → DeepSeek → MiniMax bidi 流式 TTS|千问配置 + DeepSeek Key + 服务端 `MINIMAX_API_KEY`|
|`qwen-realtime`|千问原生实时音频输入/输出|工作台千问配置|
|`doubao-realtime`|豆包 Seeduplex 实时音频输入/输出|工作台独立豆包加密配置|
|`baidu-realtime`|百度 Lite 实时音频输入/输出|服务器受保护的 `data/baidu.env`|
|`minimax-realtime`（实验）|MiniMax S2S 全双工（abab6.5s-chat）|服务端 `MINIMAX_API_KEY`|

MiMo 全语音路线的 LLM 走 qwen-flash（经兼容端点，2026-11-17 起），MiMo Pro 预算不表示已经换模型。原生实时普通回复不再拆成独立 ASR/LLM/TTS，归档报告另计。已有会话不热切换，供应商失败也不静默切换路线。`pipeline-minimax` 的设计对照、协议要点与红线执行见 [pipeline-minimax 路线说明](minimax-pipeline-route.md)；语速基线 1.0（`MINIMAX_TTS_SPEED`），不读取 S2S 路线的 `MINIMAX_SPEED`。

千问在“语音配置”保存 Key/业务空间，空空间使用官方默认入口；指定空间必须与 Key 匹配。配置保存后分别测试录音 ASR、TTS，再测试实时链路。工作台 Agent 使用后台保存配置，基础首页仍使用 `.env`。

豆包有独立 Key/音色配置及连接音频测试；使用 Seeduplex 服务的 Key，不能混用千问或普通云 AccessKey。MiMo 用服务端环境变量，百度用受保护文件，目前不提供对应网页改 Key 表单。配置只在服务器使用，不添加 `NEXT_PUBLIC_` 前缀、不写入 Git。

千问 TTS 默认双向文字流，`QWEN_TTS_MODE=sentence` 可回退；MiMo TTS 是整句提交、SSE 音频输出。实时模型各有协议适配，不能只换接口地址。

## 手机网关与私有控制台

Voice SIP Agent、Shizuku、有效 SIM 和手机网络均需就绪。SIM 2 对应逻辑槽位 1；实际号码从受保护配置与来电显示核对，不沿用历史文档中的旧号码。换号同步服务器路由/白名单、手机允许名单和工作台偏好。

以服务器 `pjsip show contacts` 的 `Avail` 为准；手机缓存显示 registered 不够。保持后台联网、自启动和合适省电设置；重启后的 Shizuku 可能需要人工启动。USB 仅用于配置，不承载通话音频。

macOS 可双击 `scripts/打开电话控制台.command`，或运行 `bash scripts/open-phone-console.sh`。SSH 隧道绑定本机 5055，账号 `operator`，密码由受保护配置提供。保持终端打开，不把私有控制台接到 Caddy 公网。

只读检查：`python3 scripts/gateway-check.py`。需要恢复时连接 USB、解锁手机，在无蜂窝通话且确认可恢复后运行：

```bash
python3 scripts/gateway-check.py --cold-restart --interactive-ssh
```

工具保留配置、不拨号、不重启手机；多设备加 `--serial`。正常通话不要求一直连 USB。长期待机、断网重连、拔线通话、整机重启恢复分别验收，不从短时在线推断无人值守。

## 服务与网络

|入口|范围 / 用途|
|---|---|
|TCP 443|公网 HTTPS/WSS，Caddy 代理 `/livekit` 到 7880|
|TCP 5052、UDP 5053|浏览器 LiveKit 媒体|
|TCP 5054、UDP 10000–10019|安卓 SIP 信令 / Asterisk 电话侧媒体|
|127.0.0.1:5060 / 5062|LiveKit SIP / Asterisk 本机传输|
|UDP 20000–20099|当前本机 SIP 桥 RTP；不需新增公网放行|
|127.0.0.1:5055 / 5038|私有电话控制台 / Asterisk AMI|
|7880、Redis、PostgreSQL|内部服务，不直接对公网开放|

当前未部署 TURN/TLS，严格限制媒体端口的网络仍可能失败。LiveKit 配置/凭据在 `/etc/persona-livekit`；SIP 只监听回环地址、目标 9000、来源 127.0.0.1/32，dispatch 为每通建立独立 `sim-ai-` 房间并启动 Agent。商业运营商线路尚未接入，不能把当前本机配置当公网接入点。

服务包括 `persona-livekit`、`persona-livekit-sip`、`persona-voice-agent`、`persona-voice-web`、`persona-phone-console`、`asterisk`、`redis-server`、`caddy` 及 PostgreSQL。

## 安装、发布与恢复

服务器项目目录 `/home/ubuntu/Project/persona-voice`。基础设施安装是显式操作，先确认无活动电话或网页房间；普通 `main` 推送只按 CI 构建、同步并重启 Web/Agent，不替代下面的首次安装。

1. 自建 LiveKit：安装经校验的官方二进制到 `/usr/local/bin/livekit-server` 后执行 `sudo python3 scripts/setup-selfhost.py`；`--activate` 更新服务器 LiveKit 环境配置，再按需重启 Web/Agent。历史安装版本 1.13.11，固定版本记录见历史档案和服务文件。
2. SIP 桥：`sudo python3 scripts/setup-sip-bridge.py`，再执行 `.venv-agent/bin/python scripts/configure-sip-route.py`。改服务 YAML 后显式安装并重启 SIP 服务；镜像固定 digest 见 systemd 文件。
3. 工作台：准备 PostgreSQL 后执行 `python3 scripts/setup-consultation.py`。脚本生成数据库角色、独立管理员密码、加密密钥和内部 Agent 凭据，保留已有配置。
4. 私有电话控制台：`sudo python3 scripts/setup-phone-console.py`。代码安装到 `/opt/persona-phone-console`，配置与代码分离；后续源码同步不自动更新这个目录，需要再次安装。

主要后台变量：`CONSULTATION_DATABASE_URL`、`CONSULTATION_ADMIN_PASSWORD`、`CONSULTATION_ENCRYPTION_KEY`、`CONSULTATION_AGENT_SECRET`、`CONSULTATION_PUBLIC_ORIGIN`、`PERSONA_PROJECT_ROOT`、`DEEPSEEK_API_KEY`；按需配置 `PHONE_CONSOLE_PASSWORD`。

LiveKit 服务端管理 API 默认走 `http://127.0.0.1:7880`，由 `LIVEKIT_API_URL` 覆盖；浏览器用 `LIVEKIT_URL`。不要把带 `/livekit` 路径的浏览器 WSS URL 当成 Node SDK 管理 API 地址。

部署完整构建产物，不能只手工覆盖部分 `.next` 文件。数据库、`.env`、`data/`、私有输出不随构建删除。回滚 Git 源码不等于恢复数据库和系统配置。

## 持久化与备份

PostgreSQL（统一业务库）保存会话、原文、报告、事件、加密配置、登录会话，以及电话控制台的拨号去重与待交付事件（phone_console_calls / phone_console_events 表）。不要为“解除忙线”清空这两张表。`data/voice-outbox/` 保存尚未确认交付的语音事件；恢复依赖后续 Agent 会话，不是独立常驻重放服务。

备份 PostgreSQL（含控制台表）、系统配置及 `.env` 中加密密钥，密钥与数据库分开保管。丢失密钥不能仅靠恢复数据库解密原配置。当前未配置自动异地备份和统一自动过期策略；删除工作台记录不删除已经下载的文件。

私有控制台临时转录位于 `/run/persona-phone-transcripts`，30 分钟无更新后不展示，文件另由系统清理或重启清除；不是精确 30 分钟物理删除。

## 按需故障处理

401 查对应登录凭据；403 查来源/权限；503 查 Web、数据库及服务配置。模型失败保留原消息，可重试报告；409 先等正在处理的请求或核对原拨号 ID，不以重建会话规避去重。千问 workspace 问题、RTP 无声、告别重复等统一看 Q&A。

独立内部 SIP 夹具需要 8kHz 单声道 WAV，放在服务器实际 Asterisk 声音目录 `/usr/share/asterisk/sounds/custom/`；`validate-phone-bridge.py` 是内部联调，不替代授权真实手机听音。所有实测入口和计量协议统一维护在核心测试文档。
