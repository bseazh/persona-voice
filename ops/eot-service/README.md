# 语义判停远程推理服务（eot-service）

LiveKit turn-detector 的 multilingual 模型在本地加载峰值约 840MB（加英文版约 1GB）。
腾讯云服务器只有 3.7GB 内存且 swap 常年占满，本地加载会把整机拖进内存抖动
（2026-12-11 实测导致一次重启）。所以模型不放在服务器上，改走插件自带的远程模式。

## 链路

```
服务器 agent ──POST http://127.0.0.1:8797/eot/multi──► 反向 SSH 隧道 ──► Mac 上的 eot-service
   LIVEKIT_REMOTE_EOT_URL                            (launchd 常驻)        (加载 multilingual 模型)
```

| 部件 | 位置 | 作用 |
|---|---|---|
| `server.py` | Mac：`/Users/haizhao/project/phone/eot-service/` | HTTP 推理服务，用插件自己的 runner，结果与本地模式一致 |
| `com.persona-voice.eot-service.plist` | Mac：`~/Library/LaunchAgents/`（部署用户） | 让推理服务常驻 |
| `com.persona-voice.eot-tunnel.plist` | Mac：`~/Library/LaunchAgents/`（持有服务器密钥的用户） | 反向隧道 `服务器:8797 → 本机:8797` |
| `LIVEKIT_REMOTE_EOT_URL=http://127.0.0.1:8797` | 服务器 `.env` | 让 agent 走远程推理；同时发布脚本不再下载本地模型 |

实测延迟：Mac 到服务器往返约 13ms，单次推理约 40ms。

## 安装

推理服务（Mac，部署用户）：

```bash
mkdir -p /Users/haizhao/project/phone/eot-service/logs
cd /Users/haizhao/project/phone/eot-service
/opt/homebrew/bin/python3.13 -m venv .venv
.venv/bin/pip install "livekit-plugins-turn-detector==1.8.10" "livekit-agents==1.8.10"
# 模型放进本机 HF 缓存（与服务器相同的目录结构）：
#   ~/.cache/huggingface/hub/models--livekit--turn-detector/{refs/v0.4.1-intl, snapshots/87e35fcb…/}
cp server.py .                                   # 仓库 ops/eot-service/server.py
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.persona-voice.eot-service.plist
curl -s http://127.0.0.1:8797/health
```

反向隧道（Mac，持有 `persona_voice_tunnel` 密钥的用户）：

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.persona-voice.eot-tunnel.plist
```

服务器：

```bash
# /home/ubuntu/Project/persona-voice/.env 追加一行，然后重启 agent
LIVEKIT_REMOTE_EOT_URL=http://127.0.0.1:8797
sudo systemctl restart persona-voice-agent
# 从服务器侧验证整条链路
curl -s http://127.0.0.1:8797/health
curl -s -X POST http://127.0.0.1:8797/eot/multi -H 'Content-Type: application/json' \
  -d '{"items":[{"role":"assistant","content":"是优易电脑租赁这边吧？"},{"role":"user","content":"对，你说"}]}'
```

## 排障

- 服务器 `curl http://127.0.0.1:8797/health` 不通：先看 Mac 上两个 launchd 任务
  `launchctl print gui/$(id -u)/com.persona-voice.eot-tunnel`，再看服务器 `ss -ltn | grep 8797`。
- `health` 里 `loaded:false`：看 `logs/eot-service.err.log`，多半是模型缓存不完整。
- 服务不可用时 agent 自动退回 VAD 判停，通话不会断，只是判停变回固定静音时长。
- 不要在服务器上改回本地加载模式：`VOICE_SEMANTIC_EOU=1` 且没有 `LIVEKIT_REMOTE_EOT_URL` 时，
  agent 只会报 `no inference executor` 并退回 VAD（现状），不会加载模型；只有把插件 import
  提到 `agent.py` 顶层才会真的加载（归档分支 `archive/semantic-eou-local-import`），那台机器扛不住。
