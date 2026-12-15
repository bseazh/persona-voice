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

## 1. 手机侧：装两件套（Voice SIP Agent + Shizuku）

AI 的「耳朵和嘴」是一个安卓 App（Voice SIP Agent），它通过 [Shizuku](https://shizuku.rikka.app/zh-hans/)（免 root 的系统 API 授权工具）接管电话功能。

1. **装 Shizuku**：手机上从 [Shizuku 官网](https://shizuku.rikka.app/zh-hans/guide/setup/) 或应用商店安装。每次**手机重启后都要重新启动 Shizuku**（无线调试启动最方便）。
2. **装 Voice SIP Agent**：APK 从 [vendor/android-voice-sip-agent 的 Releases](../../../vendor/android-voice-sip-agent/) 构建/获取（arm64-v8a，minSdk 30），安装到手机。
3. **授权**：打开 App → **Health** → **Grant Shizuku**，允许弹窗。App 自动完成 setup。
4. **核对 Health 全绿**：`ready=true`、`shizuku=CONNECTED`、`sip=ready`、`audioReady=true`。

电脑连上手机验证（USB 或无线调试）：

```bash
adb devices                        # 手机必须出现在列表里且为 device
adb -s <序列号> shell am broadcast \
  -n io.github.sparkcyf.voicesipagent/io.github.sparkcyf.voicesipagent.app.AdbControlReceiver \
  --es op status
# 期望：ready=true、shizuku=CONNECTED、sip=ready、audioReady=true、calls=No cellular call
```

## 2. 白名单：拨出去的号 + 接进来的电话

白名单有 **两个方向**，别只配一半：

### 2.1 拨出方向（AI 打给谁）——三层，全部要配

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

### 2.3 接入方向（谁打来 AI 接听）——来电接管，按卡槽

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

## 4. 一键体检 + 第一通电话

```bash
# 一键体检（本机 ADB + 服务器服务 + readiness，不拨号）
bash scripts/quickstart-check.sh
# 全 [ok] 后，拨白名单自测电话（在服务器上）：
ssh -i ~/.ssh/persona_voice_tunnel ubuntu@134.175.154.244 \
  'cd /home/ubuntu/Project/persona-voice && .venv-agent/bin/python scripts/dial-v2-selftest.py --call-task <任务文件>'
```

也可以在工作台 `/consult-v2/phone` 页面拨（勾选确认 → 发起真机拨打）。**接听自测**：用你自己的手机拨网关号码即可。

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
- 网关 App 全部能力（provision 参数/回声测试/日志）：[vendor/android-voice-sip-agent/README.zh.md](../../vendor/android-voice-sip-agent/README.zh.md)
