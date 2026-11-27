# 链路搭建 Q&A 与故障排查

整理：2026-11-05。根据项目代码及既有测试记录汇总；本次没有重新拨号或验收线上服务。原始证据、修复版本和失败历史见 [历史档案](../reference/performance/HISTORY_PIPELINE.md)。

## Q1：这条链路怎么连接？USB 是否传声音？

```text
接听手机 ↔ 运营商 ↔ 安卓 SIM 网关 ↔ Asterisk ↔ LiveKit SIP
                                                    ↕
浏览器 ──────────────────────────────────────── LiveKit 房间 ↔ AI Agent
```

USB/ADB 只用于配置与排障；音频经网络传输。商业运营商 SIP 线路尚未接入。AI 有流水线和原生实时两类路线，见 [路线说明](OPERATIONS.md)。

## Q2：按什么顺序排查，避免整套重来？

|现象|先检查|成功证据|
|页面打不开 / API 401|Web、反向代理、对应入口的登录凭据|正确登录并取得受限令牌|
|房间进不去|LiveKit 地址、Agent 名称、令牌、Room 生命周期|房间及双方音轨实际建立|
|一直聆听|人声录音、轨道、Agent、所选 ASR|真实话语被正确识别|
|有回复文字但无声|独立 TTS → 输出轨道 → 播放端|接听人实际听到对应语音|
|电话拨不出|SIM、网关注册、两侧号码白名单|蜂窝电话响铃并接听|
|电话接通无声|手机↔Asterisk 回声，再查 SIP↔Agent|双向 RTP、非静音音频和人工听感|
|回答过时或答错|LLM、上下文、是否有检索|内容准确性独立验证，不靠更换 ASR|

## Q3：服务 active、SIP registered 就代表成功吗？

不代表。进程运行、注册成功、电话接通、收到音频、正确问答、手机释放是不同层级。曾出现手机显示 registered，但服务器联系人已过期；也出现手机发送约 1,797 包、服务器收包为零。先看服务器与手机两端证据。

服务器只读检查（在部署服务器执行）：

```bash
sudo systemctl is-active persona-voice-web persona-voice-agent persona-livekit persona-livekit-sip asterisk redis-server caddy
sudo asterisk -rx 'pjsip show contacts'
sudo asterisk -rx 'core show channels concise'
sudo asterisk -rx 'pjsip show channelstats'
curl --fail https://phone.hehaizhao.site/api/token
```

`GET /api/token` 只是健康检查；不能证明模型、麦克风或电话音频可用。进一步查对应服务近期日志，不输出完整环境变量或凭据。端口和部署以 [自建部署](OPERATIONS.md)、[SIM 桥接](OPERATIONS.md) 为准。

## Q4：电话接通但无声，之前怎么解决的？

已确认的一次故障是 RTP 网络未放行。Asterisk 电话侧使用 UDP 10000–10019，不能用 SIP TCP 5054 或浏览器媒体 UDP 5053 代替。修复后回声双向有包，用户确认能听到提示和回声。

通话中分别观察 `k60-test`、`livekit-local` 的收发计数。回声正常而 AI 无声，再查本机 SIP 桥、dispatch、Agent 和模型；两侧有包也可能是静音。不要全开放 UDP 来试错。

## Q5：换卡、换接听号码后为什么仍拨不通？

四处要一致：服务器号码路由/白名单、安卓网关允许名单、SIM 逻辑槽位、工作台保存的目标。SIM 2 对应逻辑槽位 1；主叫由实体卡决定。

2026-11-05 一次失败是只更新服务器，漏改手机允许名单，网关返回 403，没有发起蜂窝拨号。这种失败没有 AI 时延样本。实际号码以受保护配置和接听端来电显示核对，不沿用历史文档中的旧号码。

## Q6：识别没有文字，或者千问报 400/401，该怎么区分？

- 先试听录音：有波形可能只是噪声。录音接口会转为 16kHz 单声道；录音识别成功不等于实时 ASR 成功。
- 400 要看供应商具体错误。已确认过 Key 与 workspace 不配套；更换 Key 时应一起核对空间、地域和权限。
- 401/403 核对凭据与权限；429 核对限流和额度。不要仅凭“没有文字”认定 Key 无效。
- 首页用服务器 `.env`，正式工作台的千问配置来自后台加密存储，两个入口不能混淆。参见 [工作台](OPERATIONS.md)。

## Q7：TTS 单测怎么保留？双向流式和全双工是一回事吗？

保留 `check-tts.py`、`test-duplex-tts.py` 和相应离线回归，命令与适用范围见 [核心测试](CORE_TESTS.md)。`probe-mimo-tts.py` 属于已下线的 MiMo 路线，2026-11-27 移入 `scripts/archive/`。

千问双向流式 TTS 指文字持续输入、音频持续输出；原生实时语音则是音频输入直接生成音频。两者不是同一路线。已有千问独立测试首音频 0.597 秒，仅是供应商测试，不能当电话响应时间。

## Q8：说了“再见”，为什么没挂断或者播了两次？

有两种已定位的问题：

1. 原流水线的普通回复与结束工具分别播了一次告别。修复增加结束入口幂等、当前轮已播结束语复用；不复用被打断的回复。
2. 千问实时电话的口语“拜”未命中完整结束规则。模型说“再见”不代表控制器执行了释放。修复规则及两次控制器回放通过，但不能替代真实手机释放验收。

核对 `farewell_played`、电话释放、房间释放、归档和手机实际挂断；`participant_disconnected` 或服务端 `channel_closed` 单独不能证明 AI 主动挂断。对应历史见 [流水线档案](../reference/performance/HISTORY_PIPELINE.md#farewell-duplication)、[千问档案](../reference/performance/HISTORY_QWEN.md#qwen-duplex-goodbye-fix)。

## Q9：为什么有的报告 0.9 秒，有的 3 秒？

测量起点不同。流水线 SDK e2e、供应商停说事件到输出、TTS 首音频、手机听筒响应不能混比。提前生成与 ASR 收尾会重叠，不能把所有分段相加凑成 100%。失败拨号、开场、被打断回复、缺测分别列出。见 [计时协议](CORE_TESTS.md#latency-protocol) 与 [路线比较](../reference/performance/PIPELINE_VS_QWEN_REALTIME.md)。

## Q10：哪些“测试脚本”实际上是运行依赖？

`test-workspace-tts.py` 被正式工作台服务端调用（「合成测试语音」），不是可随意删除的历史脚本。`probe-qwen-realtime.py` 还被房间/控制器探针复用。电话采集与四家用量证据依赖正式 `/consult` 和私有电话控制台，因此保留这些链路。豆包路线已从工作台下线，原先服务端调用的 `test-doubao-realtime.py` 于 2026-11-27 移入 `scripts/archive/`。

## Q11：已有验证到什么程度？

2026-11-03 基线确认浏览器往返、SIM 回声、内部 SIP 夹具和真实电话两轮问答。随后各路线分别做过协议、供应商、房间或电话测试；证据层级不同，不能相互代替。长期待机、重启恢复、弱网、并发和各路线完整手机释放仍按各档案记录核实，不一概写“通过”。

日常手机恢复看 [网关运维](OPERATIONS.md)。新增故障记录统一写：日期、运行版本、路线、症状、证据、已确认原因、修复、复测层级、未验证项；有独立证据后再更新本 Q&A。
