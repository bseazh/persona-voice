# Agent 专属操作手册：如何自己跑通「接通打电话」全流程

> 本文档专门写给接手 `persona-voice` 的 AI Agent 阅读。按下面 **5 个步骤** 执行，即可完成从线路体检、放行校验、发起真实外呼到拉取录音复盘的完整闭环。

---

## 一、生产环境拓扑与关键凭据位置

- **代码仓库**：`/Users/Apple/Documents/Project/persona-voice`（主分支 `main`）
- **生产服务器**：`ubuntu@134.175.154.244`（SSH 密钥 `~/.ssh/persona_voice_tunnel`，服务器项目目录 `/home/ubuntu/Project/persona-voice`）
- **公网入口**：`https://phone.hehaizhao.site`（Caddy 反代 → `127.0.0.1:5050` Next.js Web；`/livekit/*` → `127.0.0.1:7880` LiveKit SFU）
- **Android SIM 网关手机**：本机 USB ADB 设备 `6324136e`（Asterisk PJSIP 账号 `k60-test`，端口 `5054/tcp`）
- **核心 systemd 服务（全部必须在服务器上为 `active`）**：
  - `persona-voice-agent`（LiveKit 语音 Worker，强制直连 `LIVEKIT_URL=ws://127.0.0.1:7880`）
  - `persona-voice-web`（Next.js `standalone` 服务，监听 `127.0.0.1:5050`）
  - `persona-phone-console`（拨号控制台）
  - `asterisk`（SIP / 蜂窝网关桥接与 `MixMonitor` 录音）

---

## 二、接通打电话标准 SOP（5 步闭环）

### 第 1 步：拨号前双端体检（必须先跑，不在线别强拨）

1. **检查本机网关手机（ADB）**：
   ```bash
   adb devices -l
   adb -s 6324136e shell am broadcast \
     -n io.github.sparkcyf.voicesipagent/io.github.sparkcyf.voicesipagent.app.AdbControlReceiver \
     --es op status
   ```
   - 必须看到：`ready=true`、`shizuku=CONNECTED`、`sip=ready`、`audioReady=true`、`calls=No cellular call`。
   - 若手机显示 `sip=down` 或服务器看到 `k60-test Unavailable`，先执行软重启 SIP 栈（不挂断系统）：
     ```bash
     adb -s 6324136e shell am broadcast \
       -n io.github.sparkcyf.voicesipagent/io.github.sparkcyf.voicesipagent.app.AdbControlReceiver \
       --es op sip-restart
     ```
     若仍离线，执行冷重启网关 App：
     ```bash
     adb -s 6324136e shell am force-stop io.github.sparkcyf.voicesipagent
     adb -s 6324136e shell am start -n io.github.sparkcyf.voicesipagent/.app.MainActivity
     ```

2. **检查服务器服务与 SIP 注册状态**：
   ```bash
   ssh -i ~/.ssh/persona_voice_tunnel ubuntu@134.175.154.244 '
     systemctl is-active persona-voice-agent persona-voice-web persona-phone-console asterisk
     sudo asterisk -rx "pjsip show contacts"
   '
   ```
   - 必须看到 `k60-test/... Avail`（有 RTT 毫秒值）。**绝对不要在 `Unavailable` 时调用拨号接口**。

---

### 第 2 步：确认「五层外呼放行」（缺一不可）

> ⚠️ **安全铁律**：禁止未经用户确认放行并拨打陌生外部号码！自测固定使用测试号 `19221659824`。

当用户明确要求拨打某个新号码时，以下 5 层必须全部放行：
1. **Web 白名单**：服务器 `.env` 中的 `INQUIRY_V2_PHONE_WHITELIST`（逗号分隔）
2. **Console 白名单**：`/etc/persona-phone-console.env` 中的 `PHONE_ALLOWED_NUMBERS`
3. **PG 拨号限流**：数据库 `consult_rate` 限制 `phone-dial` 为 `10 次/小时`
4. **Asterisk 拨号计划**：`/etc/asterisk/persona-livekit-extensions.conf`（`[console-outbound]` 与 `[sim-ai-outbound]`）由白名单生成，不要手写逐号码段落：
   ```bash
   PHONE_ALLOWED_NUMBERS=19221659824,13660199577 .venv-agent/bin/python scripts/render-asterisk-allowlist.py
   .venv-agent/bin/python scripts/render-asterisk-allowlist.py --check   # 确认已是最新
   ```
   生成结果里每个号码都挂 `MixMonitor(/var/spool/asterisk/monitor/${CALL_RECORD}.wav)`，录音名是 `<通话编号>.wav`（`CONSULTATION_ID` 为空时退回 `UNIQUEID-EXTEN`）。改完执行 `sudo asterisk -rx "dialplan reload"`
5. **网关手机 App 放行名单**：通过 ADB 广播下发 `allowed_prefixes`（或全放行配置）：
   ```bash
   adb -s 6324136e shell am broadcast \
     -n io.github.sparkcyf.voicesipagent/io.github.sparkcyf.voicesipagent.app.AdbControlReceiver \
     --es op provision --es prefixes "19221659824,<其他已授权号码>"
   ```

---

### 第 3 步：发起一通真实 V2 拨号

**方式 A（推荐 · 仅测白名单自测号 `19221659824`）**：
在服务器上直接运行现成的 V2 自测拨号脚本（走与网页按钮 100% 相同的登录、readiness、dial 链路）：
```bash
ssh -i ~/.ssh/persona_voice_tunnel ubuntu@134.175.154.244 '
  cd /home/ubuntu/Project/persona-voice
  .venv-agent/bin/python scripts/dial-v2-selftest.py --readiness-only
'
```
去掉 `--readiness-only` 即可真实呼出到 `19221659824`。

**方式 B（在服务器上通过 Python 调用 V2 Dial API 拨打已授权号码）**：
注意 `/api/consult/login` 必须带 `Origin: https://phone.hehaizhao.site` 和 `X-Consultation: 1`，且本地 `http://127.0.0.1:5050` 请求需要手动提取 `Set-Cookie` 里的 `consultation_session=...`（因为 cookie 带 `Secure` 标志）。
```python
# 请求头示例：
headers = {
    "Content-Type": "application/json",
    "Origin": "https://phone.hehaizhao.site",
    "X-Consultation": "1",
}
# POST http://127.0.0.1:5050/api/consult/login  -> {"password": CONSULTATION_ADMIN_PASSWORD}
# POST http://127.0.0.1:5050/api/inquiry-v2/phone/dial -> {"number": "...", "consent": True, "call_task": ...}
```
> 提示：不要频繁调用 `/api/consult/login`，避免触发 `429` 登录限流。

---

### 第 4 步：通话结束后的必做验收（录音 + 日志）

1. **查看通话录音（`.wav`）**：
   ```bash
   ssh -i ~/.ssh/persona_voice_tunnel ubuntu@134.175.154.244 '
     ls -lht /var/spool/asterisk/monitor/*.wav | head -n 10
   '
   ```
   录音文件名是**通话编号**（`<consult_sessions.id>.wav`），可直接与该通电话的档案对上；`CONSULTATION_ID` 为空（手工拨测）时才退回 `<UNIQUEID>-<EXTEN>.wav`。
   确认文件体积不是 `44` 字节空头（正常 30s 通话约 400–600KB），可 `scp` 回本地用 Whisper/Qwen ASR 或人工复听。
   按通话编号取全量档案：`GET /api/inquiry-v2/calls/<通话编号>`（需登录 cookie），一次返回头信息、配置快照、逐轮记录、逐字稿、录音位置、结果。

2. **检查 Agent 运行日志与指标**：
   ```bash
   ssh -i ~/.ssh/persona_voice_tunnel ubuntu@134.175.154.244 '
     sudo journalctl -u persona-voice-agent -n 80 --no-pager | grep -E "hello_gate|turn_latency|v2_call_result|ERROR|Traceback"
   '
   ```
   - `hello_gate`：`callee_first=True/False`（Wait-for-Hello 2.0s 窗口是否命中）
   - `turn_latency`：单轮 `e2e_latency` / `llm_node_ttft` / `tts_node_ttfb`

---

### 第 5 步：改代码后的部署与门禁

1. **本地单测**：
   ```bash
   .venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q
   ```
2. **线上 30 题难场景回归**（检验时延、字数、复读、机器人腔 0 命中）：
   ```bash
   ssh -i ~/.ssh/persona_voice_tunnel ubuntu@134.175.154.244 '
     cd /home/ubuntu/Project/persona-voice && .venv-agent/bin/python scripts/eval_hard_scenarios.py
   '
   ```
3. **重启规则**：
   - 只改 Python（`services/agent/`、`services/conversation/`、`services/ledger/` 等）：`scp` 上去后 `sudo systemctl restart persona-voice-agent persona-voice-web`。
   - 改了 `web/` 前端或 Next.js 路由：
     ```bash
     cd /home/ubuntu/Project/persona-voice/web
     npm run build
     cp -r .next/static .next/standalone/.next/static
     sudo systemctl restart persona-voice-web
     ```
     ⚠️ **漏拷贝 `.next/static` 会导致前端 JS 全部 404、页面按钮点不动！**

---

## 三、当前线上对话架构与参数基线

- **对话架构（两脑分离 + 代码回合状态机）**：
  - `INQUIRY_DECOUPLED_CHAT=1`、`VOICE_BRAIN_LED=1`（两脑分离 + 主脑主导）；`VOICE_SEMANTIC_EOU=0`（语义判停关）、`VOICE_AUDIO_WATCHDOG=1`（静音看门狗开）
  - **聊天主脑**：`services/conversation/prompt_builder.py`（`build_chat_brain_prompt`）+ `services/ledger/goal_manager/snapshot.py`（`render_call_situation` 通话情况）
  - **代码回合控制**：`services/conversation/rules.py`（`TurnPolicyEngine` 三级连喂阶梯 + 打断 1 补 2 让 + 截断处显式标注 `（被打断，后半句对方没听到）`）
  - **0ms 去机器人腔**：`services/conversation/de_robotize.py` + `data/phrase-freq.json` 跨通统计
  - **超 500ms 垫音 + Wait-for-Hello**：`services/agent/consultation_voice.py`（整通最多 2 次短垫音）+ `services/agent/wait_for_hello.py`（接通等 0.6s）
- **线上 `.env` 关键值**（2026-12-16 换模后）：
  - `LLM_MODEL=deepseek-v4.1-flash-1214`（真机主脑与记账同读这个；12-16 从 qwen-plus 换入，30 题 30/30、矩阵硬项 22/27、对抗 81.44/veto0）
  - `MINIMAX_VOICE="Chinese (Mandarin)_Southern_Young_Man"`（南方小哥，Bidi 长连接 + `continuous_sound=True`）
  - `MINIMAX_TTS_SPEED=1.1`、`MINIMAX_TTS_VOL=1.35`
  - `VOICE_PREFLIGHT=1`、`VOICE_TURN_PROFILE=phone-balanced-v1`（`vad_silence=0.52s`）
