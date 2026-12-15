# Quick Start：从零跑通一通 AI 电话

> 目标读者：第一次接手这套系统的人（人或 Agent）。按顺序做完，就能拨出/接听第一通白名单电话。
> 全程约 30 分钟。外呼只允许白名单号码——默认只有测试号 `19221659824`，陌生号码一律不放行。
> 深入排障看 [AGENT_PHONE_RUNBOOK.md](AGENT_PHONE_RUNBOOK.md)；本文只管「跑起来」。

## 0. 需要准备什么

| 项 | 要求 |
|---|---|
| 安卓手机 | Android 11+，一张有效 SIM 卡（本系统用 SIM 2 / 逻辑槽位 1），能联网 |
| 电脑 | macOS/Linux，有 USB 口或与手机同一 Wi-Fi（无线调试），装 `adb` |
| 服务器 | 已部署 persona-voice（rsync 部署见手册第 5 步），`.env` 已配置 |
| 测试号码 | `19221659824`（外呼自测）；你自己的手机号（接听自测） |

## 1. 手机侧：装两件套（脚本自动；人只点一次授权弹窗）

前提：手机插 USB 连上电脑（或同 Wi-Fi 无线调试），允许 USB 调试，`adb devices` 能看到设备。

AI 的「耳朵和嘴」是安卓 App（Voice SIP Agent），经 [Shizuku](https://shizuku.rikka.app/zh-hans/)（免 root 系统授权）接管电话。**一条命令全自动**：下载/构建两个 APK → adb 安装 → adb 直启 Shizuku → 从服务器读取 SIP 凭据自动 provision → 下发白名单（拨出 `prefixes`）→ 开启来电接管（接入方向）→ 检测服务器 API-key（已配则跳过，缺则打印可粘贴的写入命令）。

```bash
bash scripts/quickstart-setup.sh --serial <序列号> --gateway-number <网关手机号>
```

**唯一需要人动手的**：脚本暂停时，拿起手机在 Voice SIP Agent 的 Health 页点 **Grant Shizuku** 允许弹窗（安全设计无法绕过），然后回车继续。

手动路径（不用脚本时）：装 [Shizuku](https://shizuku.rikka.app/zh-hans/) 与 Agent APK → 手机上 Grant Shizuku → ADB `--es op status` 核对 `ready=true / shizuku=CONNECTED / sip=ready / audioReady=true`；provision 与白名单见下方第 2 节。

## 2. 白名单：拨出去的号 + 接进来的电话

白名单有 **两个方向**，别只配一半：

### 2.1 拨出方向（AI 打给谁）——三层，全部要配

> 用脚本时本节自动完成（provision + prefixes + 服务器侧已配则跳过）。手动配置时按下表逐层核对。

| 层 | 在哪 | 配什么 |
|---|---|---|
| Web 工作台 | 服务器 `.env` 的 `INQUIRY_V2_PHONE_WHITELIST` | 逗号分隔的允许号码（默认 `19221659824`） |
| 拨号控制台 | `/etc/persona-phone-console.env` 的 `PHONE_ALLOWED_NUMBERS` | 同上一份号码 |
| Asterisk 拨号计划 | 由白名单生成，**不要手写**：`PHONE_ALLOWED_NUMBERS=<号码> .venv-agent/bin/python scripts/render-asterisk-allowlist.py` 然后验证 `--check` | 每个号码自动挂录音（MixMonitor） |

### 2.2 网关手机侧（SIM 卡允许拨给谁）

```bash
adb -s <序列号> shell am broadcast \
  -n io.github.sparkcyf.voicesipagent/io.github.sparkcyf.voicesipagent.app.AdbControlReceiver \
  --es op provision --es prefixes "19221659824,<其他已授权号码>"
```

### 2.3 接入方向（谁打来 AI 接听）——来电接管，按卡槽（setup 脚本已自动开启）

App 的机制是「来电接管」：开启后，**打到这张 SIM 卡的所有来电**都会转给 AI 接听（蜂窝来电 → PBX → LiveKit → AI）。它按**卡槽**控制，不支持按来电号码过滤（已知限制：号码级接听过滤当前没有，需要就另提）。

- App 内开启：**接管总开关** + SIM 2 卡槽的「来电接管」。
- ADB 方式：

```bash
adb -s <序列号> shell am broadcast \
  -n io.github.sparkcyf.voicesipagent/io.github.sparkcyf.voicesipagent.app.AdbControlReceiver \
  --es op takeover --ez on true
```

- 想让某张卡的来电**留给手机人工接**（AI 不抢）：

```bash
adb -s <序列号> shell am broadcast \
  -n io.github.sparkcyf.voicesipagent/io.github.sparkcyf.voicesipagent.app.AdbControlReceiver \
  --es op sim-inbound --ei slot 0 --ez on false   # 卡 0 来电不接管
```

- **接听自测**：用你自己的手机拨打网关手机（SIM 2）的号码 → AI 应答 → 双向对话 → 挂断后录音落盘（同外呼）。

## 3. 服务器服务（四件必须 active）

```bash
ssh -i ~/.ssh/persona_voice_tunnel ubuntu@134.175.154.244 \
  'systemctl is-active persona-voice-agent persona-voice-web persona-phone-console asterisk'
# 期望四个 active；手机 SIP 注册以 sudo asterisk -rx "pjsip show contacts" 里 k60-test Avail 为准
```

## 4. 体检、拨打验证、接听验证

```bash
bash scripts/quickstart-check.sh     # 体检（ADB + 服务器 + readiness，不拨号）
bash scripts/quickstart-dial.sh      # 拨自测号 19221659824：自动轮询通话与录音，打印「接通 ✓」+ 录音路径
bash scripts/quickstart-dial.sh --listen-incoming <网关手机号>
                                     # 接听验证：按提示用你自己的手机拨网关号，
                                     # 脚本检测到入呼通话后报 ✓（人只需拨一下）
```

也可以在工作台 `/consult-v2/phone` 页面拨（勾选确认 → 发起真机拨打）。

## 5. 常见故障速查

| 症状 | 处置 |
|---|---|
| `sip=down` / `k60-test Unavailable` | 手册第 1 步的软重启 SIP 栈；仍不行冷重启网关 App；手机网络/Shizuku 逐项核对 |
| readiness 显示「手机 SIP 线路未就绪」 | 多为手机离线/未注册——手机联网、后台自启、省电设置核对 |
| Shizuku 重启后失效 | 正常——每次手机重启后手动重开 Shizuku |
| 401/403 拨号被拒 | 白名单没配到对应层（2.1 的三层逐一核对）；或没勾「我确认经 SIM 2 真机拨打」 |
| 没有开场模板被拒 | 档案/话术的 `opening_template` 为空时不允许拨号——先在配置台填一句开场 |

## 6. 文档地图

- 深入排障/录音复盘/部署门禁：[AGENT_PHONE_RUNBOOK.md](AGENT_PHONE_RUNBOOK.md)
- 运维（路由/SIM/换号）：[OPERATIONS.md](OPERATIONS.md)
- 网关 App 全部能力（provision 参数/回声测试/日志）：`vendor/android-voice-sip-agent/README.zh.md`（仓库外本机目录）
