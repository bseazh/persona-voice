# 语义判停远程推理服务（eot-service）

LiveKit turn-detector 的 multilingual 模型在本地加载峰值约 840MB（加英文版约 1GB）。
腾讯云服务器只有 3.7GB 内存且 swap 常年占满，本地加载会把整机拖进内存抖动
（2026-12-11 实测导致一次重启）。所以模型不放在服务器上，改走插件自带的远程模式：
服务器只发 HTTP 请求，推理在另一台内存充裕的 Mac 上做。

> **现状（2026-12-11）：线上已关闭语义判停，服务器 `.env` 为 `VOICE_SEMANTIC_EOU=0`，常驻链路已拆除。**
> 链路本身是通的，但首次真机验收明显差于固定静音判停（见文末「真机验收」）。
> 在真机上验证出明确收益之前不要打开；打开前先读文末的原因分析。重新启用按下面「安装」把两个转发和推理服务再起起来即可（文件和模型都保留着）。

## 链路

```
腾讯云 agent ─POST→ 服务器 127.0.0.1:8797 ─反向隧道→ 开发机 127.0.0.1:8797 ─本地转发→ 推理机 127.0.0.1:8797 ─→ eot-service
 LIVEKIT_REMOTE_EOT_URL                 eot-tunnel                        eot-uplink（经 frp）              multilingual 模型
```

涉及三台机器：

| 角色 | 说明 |
|---|---|
| 腾讯云服务器 | 跑 agent。`.env` 配 `LIVEKIT_REMOTE_EOT_URL`，本机不保留 multilingual 模型 |
| 开发机 | 跑 ZCode 的这台 Mac，持有服务器密钥 `persona_voice_tunnel`，ssh 别名 `haizhao` 免密可达推理机 |
| 推理机 | `ssh haizhao` 连到的另一台 Mac（经 frp 中转，**不是本机账号**），跑 `eot-service` |

两个转发任务都装在**开发机**的 launchd 里（同一个 GUI 会话），缺任何一个链路都不通。

| 文件 | 位置 | 作用 |
|---|---|---|
| `server.py` | 推理机：`/Users/haizhao/project/phone/eot-service/` | HTTP 推理服务，用插件自己的 runner，结果与本地模式一致 |
| `run.sh` | 同上 | 保活循环：进程退出 5 秒后拉起 |
| `com.persona-voice.eot-tunnel.plist` | 开发机：`~/Library/LaunchAgents/` | 反向隧道：服务器 `127.0.0.1:8797` → 开发机 `127.0.0.1:8797` |
| `com.persona-voice.eot-uplink.plist` | 同上 | 本地转发：开发机 `127.0.0.1:8797` → 推理机 `127.0.0.1:8797` |
| `LIVEKIT_REMOTE_EOT_URL=http://127.0.0.1:8797` | 服务器 `.env` | agent 走远程推理；发布脚本因此跳过本地模型下载 |

实测（2026-12-11）：服务器发出请求到拿到结果 95–125ms（偶发 0.4–0.7s），插件超时 2s。

## 安装

推理机（`ssh haizhao`）：

```bash
cd /Users/haizhao/project/phone
python3.13 -m venv eot-service/.venv
eot-service/.venv/bin/pip install "livekit-plugins-turn-detector==1.8.10" "livekit-agents==1.8.10"
# 模型放进推理机的 HF 缓存（v0.4.1-intl，9 个文件，onnx 约 396MB）：
#   ~/.cache/huggingface/hub/models--livekit--turn-detector/{refs/v0.4.1-intl, snapshots/87e35fcb…/}
# 拷入 server.py 和 run.sh，然后后台启动：
cd eot-service && mkdir -p logs && nohup bash run.sh >/dev/null 2>&1 &
curl -s http://127.0.0.1:8797/health     # 期望 "loaded": true
```

开发机（两个转发）：

```bash
cp ops/eot-service/com.persona-voice.eot-{tunnel,uplink}.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.persona-voice.eot-tunnel.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.persona-voice.eot-uplink.plist
```

服务器：

```bash
# /home/ubuntu/Project/persona-voice/.env
LIVEKIT_REMOTE_EOT_URL=http://127.0.0.1:8797   # 配了它，发布脚本就不再下载本地模型
# VOICE_SEMANTIC_EOU=1 才会启用语义判停（默认 0 = 固定静音判停）。改完都要重启 agent：
sudo systemctl restart persona-voice-agent      # 会掐断正在进行的通话，先确认线路空闲
```

## 验证

```bash
# 服务器上：整条链路
curl -s http://127.0.0.1:8797/health
curl -s -X POST http://127.0.0.1:8797/eot/multi -H 'Content-Type: application/json' \
  -d '{"items":[{"role":"assistant","content":"是优易电脑租赁这边吧？"},{"role":"user","content":"对，你说"}]}'
# 推理机上：每次推理记一行（只记概率和耗时，不记对话原文）
tail -f /Users/haizhao/project/phone/eot-service/logs/eot-service.log
```

## 排障

- 服务器 `curl http://127.0.0.1:8797/health` 不通：在开发机看两个转发任务
  `launchctl print gui/$(id -u)/com.persona-voice.eot-{tunnel,uplink}`，再看服务器 `ss -ltn | grep 8797`。
- `health` 里 `loaded:false`：看推理机的 `logs/eot-service.log`。
- 服务不可用时 agent 自动降级：拿不到预测就按固定静音时长判停，通话不会断。
- 插件的 runner 只能在**主线程** import 和构造（它在 import 时注册 runner）。`server.py` 因此先在主线程
  `prepare()` 再起后台线程加载，不要改回在后台线程里 import。

## 已知限制

- 推理机只能 ssh 进去，没有 GUI 会话也没有 sudo，`launchctl bootstrap` 进不了它的 launchd 域
  （`gui/` 报 125、`user/` 报 5），所以用 `run.sh` 保活。**推理机重启后要重新执行一次启动命令。**
- 开发机重启后要登录（两个转发是登录会话里的 LaunchAgent）才恢复链路。
- 推理机是笔记本，合盖休眠或 frp 断开期间链路不通，agent 按上面的方式降级。
- 服务器上已删除 multilingual 模型，不要改回本地加载：那台机器扛不住（见开头）。

## 判停效果

**真机验收（2026-12-11 16:36，51 秒 / 10 轮，对方先挂）：不通过，已关闭。**
对照同一通白名单号码上固定静音判停的通话（3 分 17 秒 / 16 轮 / 0 次打断）：

| | 固定静音判停 | multilingual 语义判停 |
|---|---|---|
| 模型判断 | 不用模型 | 17 次里 **9 次**判「没说完」（概率 < 0.0066） |
| 对方停止说话到 agent 接话 | 每轮 0.62–0.98 秒 | 判「没说完」时保持不接话，实测有一段对方说完后沉默约 7 秒 |
| agent 发言被打断 | 0 次 | 5 次，其中 1 次被打断后又续播 |

关闭后同一号码再打一通确认（16:46）：2 分 56 秒 / 22 轮，agent 发言被打断 1 次，正常告别收尾——恢复到原有水平。

原因有两层。一是这个模型对对方的短句、迟疑句（“喂，喂”“哦，係啊，我”）反复判成没说完，
agent 就一直不接话，对方以为断线就不停“喂”。二是它和 LiveKit 的「误打断恢复」叠加：
对方开口时 agent 的发言只是暂停，2 秒内没有新回复接上就把旧话续播；语义判停把接话时间拖长后，
旧话被续播、又再被打断，听感就是各说各的。接通后 51 秒对方挂断。

此前用 468 条历史发言回放得到的是 8.5%（1–2 字短确认 27%），明显低估：
历史发言是固定静音判停已经“挑干净”的完整句，真实通话里的迟疑、停顿不会出现在里面。
