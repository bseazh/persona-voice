# 电话测试的全流程：架构改造、踩坑排查与 P0+P1+P2 演进复盘

> 关联交付文档：给 Leader 的精简汇报在 [AI 外呼实战汇报 · PLC 国产替代](https://zhihui-ai.feishu.cn/wiki/StDwwbzrsiaplRkOE5Yc7b1qnee)  
> 本文定位：**研发复盘 + 全链路操作手册**，记录从「接通报错 / 开场卡顿 / 打断复读」到「P0+P1+P2 架构分离 + 3 通真实供应商接通加微信」的全过程、代码修改点与现网排查 Runbook。

---

## 一、五层全链路架构与本次改造热点（泳道图）

系统由 5 层组成：`Web 工作台 (Next.js 15 standalone)` → `拨号控制台 (phone-console)` → `Asterisk + Android SIM 网关 (6324136e)` → `LiveKit 实时语音 Agent` → `对话引擎 + GoalLedger 记账脑`。

*(下方插入图 1：五层全链路架构与本次改造热点泳道图)*

---

## 二、P0 + P1 + P2 核心演进：对话反应与目标推进分离

### 1. 为什么一定要做 P0 + P1 + P2？
在真实电话极端压测（连续喊「喂喂喂」、反问「你们什么公司 / 几多号 / 为什么用西门子」）时，旧架构暴露出根本缺陷：**只要主脑每一轮都能看到完整的 Goal 缺项清单，模型在回答完对方的插话/反问后，就会条件反射地把上一个未问完的业务问题粘在句尾，导致来来回回机械复读。**

### 2. 三步演进拆解

| 阶段 | 提交 | 解决的核心问题 | 关键改动文件与符号 |
|---|---|---|---|
| **P0（提示词与尾句收敛）** | `870bef6` | 打断后硬拽回旧问题；连续喊「喂」和收尾连说两句再见 | `plc_replacement.json`（`rev=5`，`resume_after_interrupt`、`one_short_question`）；`single_farewell_wechat`（`36f1000`） |
| **P1（尾句复读代码兜底）** | `870bef6` | 原 `detect_verbatim_repeat()` 只比对整句，漏掉了「前半句不同、后半句原样复读旧问题」 | `services/conversation/turn.py`：`detect_verbatim_repeat()` 增加尾句/问句（`≥8` 字）bigram Jaccard `> 0.68` 判定 |
| **P2（结构性分离反应与推进）** | `42be776` | 从输入上下文结构上彻底拿掉 Goal 清单，不靠提示词硬拦 | 新增 `services/conversation/turn_mode.py`；改造 `turn.py` 与 `consultation_voice.py` |
| **P2 压测微调** | `62c891f` | 对方说「我没听清你刚才说什么」时，AI 错误反问「您能再说一遍吗？」 | `services/conversation/turn_mode.py`：细分 `callee_did_not_hear`，明确指示简短重述我方上一句核心意思 |

### 3. P2 实现的关键细节（踩坑防复发）
1. **必须显式传入当轮 `user_text`**：初版 `prepare_brain_led_messages()` 从 `core.turns` 倒序读最后一条非 agent 话轮，结果因为 `core.turns` 在部分调用路径里还没写入本轮发言，导致整个通话每一轮都误读了首轮残留的「喂」而被判成 `respond_only`。修复后由 `turn.py`（`begin_turn`、`run_turn`）和 `consultation_voice.py`（`llm_node` 两处）显式传入 `user_text=latest_text`。
2. **前缀必须以 `【通话情况】\n` 开头**：`consultation_voice.py` 是按 `startswith('【通话情况】')` 在 `chat_ctx.items` 中**原位替换**旧系统消息的。如果 `respond_only_message()` 不带这个前缀，旧的 Goal 缺项清单会继续留在上下文里失效！
3. **保护看门狗与时限收尾**：当 `state in ("time_low", "silent", "thinking")` 时，强制跳过 `respond_only` 覆盖，确保静音唤醒和 40s 收尾准则永远不被吞掉。

*(下方插入图 2：P0 + P1 + P2 单轮对话决策与防复读泳道图)*

---

## 三、全链路踩坑与修复实录（按分层排查）

### A. Web 工作台与后台桥（`web/` + `services/task/`）
1. **无 Tailwind CSS 导致界面样式崩坏（`1155e2c`）**：仓库未装 Tailwind，误用 Tailwind 类名导致页面裸奔；改用 CSS Modules（`web/app/consult-v2/console.module.css`）重构 `/consult-v2/phone` 与 `/consult-v2/calls`，构建后必须执行 `cp -r .next/static .next/standalone/.next/static`。
2. **登录 503 与字段缺失**：`web/app/api/inquiry-v2/login/route.ts` 漏调 `await initDB()`，且线上 PG `consult_events` 缺 `turn_id` 列；补全迁移与 `initDB()`。
3. **前端解析 DeepSeek 话术失败（`2a07459`）**：接口返回包在 `data.result.spec` 而非 `data.spec`，修正解包并显式走 `mode: "live"`（`deepseek-v4.1-flash-1214`）。
4. **模板去硬编码与禁用长订货号（`c677812`、`6057d9a`）**：移除所有 `6ES7214-1AH50-0XB0` 订货号，新增 `identity_first` 与 `no_order_codes` 规则；补齐 `buyer_facts` 应对供应商反问（公司、场景、数量、专票、号码来源、不承诺下单）。

### B. 拨号控制台、Asterisk 与 Android 网关（五层白名单 + 线路）
1. **五层白名单必须全对齐（`97dc3ba`、`07272b3`）**：
   - `.env`（`INQUIRY_V2_PHONE_WHITELIST`）
   - `/etc/persona-phone-console.env`（`PHONE_ALLOWED_NUMBERS`）
   - `/opt/persona-phone-console/server.py` & `managed_calls.py`（systemd 实际跑的是 `/opt/` 副本，非仓库路径！并放宽正则支持 `400[0-9]{7}`）
   - `/etc/asterisk/persona-livekit-extensions.conf`（由 `scripts/render-asterisk-allowlist.py` 生成后 `dialplan reload`）
   - Android 网关手机 `6324136e`（`AdbControlReceiver --es op provision --es prefixes "..."`）
2. **拨号 0–1 秒报 `480 UNAVAILABLE`（`bf79290`）**：`X-VSA-SIMSLOT=1` 写错卡槽，中国移动 SIM 卡实际在卡槽 0（`default_sim=0`），改为 `X-VSA-SIMSLOT=0` 后立即接通。
3. **Shizuku 掉线恢复**：用 `pm path moe.shizuku.privileged.api` 找路径后通过 `libshizuku.so` 原生拉起，`shizuku=CONNECTED`。
4. **座机未接通导致 `Other call: connecting` 卡死自愈**：拨打亿维自动化（`075526504053`）呼叫转发超时挂断后，`VoiceSipAgent` 残留通话状态使 `k60-test Unavail`。通过 `adb shell dumpsys telecom` 确认蜂窝层无活动通话后，执行 `am force-stop io.github.sparkcyf.voicesipagent` + `am start` + 重新开启 `Take over calls`，SIP 立即恢复 `Avail 13.77ms`。

### C. LiveKit 语音层与真机实战规则（`services/agent/`）
1. **接通干等 1.2s 与杂音抢开场（`c8264aa`）**：服务器 `.env` 设 `HELLO_WINDOW_SECONDS=0`，`agent.py` 跳过创建 `HelloGate`，实现磁盘预缓存开场即播（`prepare_ms=0.4–3.0ms`，`playback_latency=0.08–0.12s`）。
2. **防杂音误打断调优（`8a64732`）**：线上 `.env` 调整为 `VOICE_INTERRUPTION_MIN_S=0.95`、`VOICE_INTERRUPTION_MIN_WORDS=4`、`VOICE_FALSE_INTERRUPTION_S=1.0`。
3. **真实供应商外呼暴露出的 2 个实战规则**：
   - `ivr_and_asr_name`：首次打合信技术时总机转接后 ASR 把「合信」听成「海信」，AI 误判打错；补规「遇近音公司名先再确认一次」后重拨成功穿过总机转到真实销售（`40c7e64d`，168.15s）。
   - `honest_ai_and_respect_wechat`：第 1 通显控张经理直接问「你这边是机器人吗？」时 AI 否认了；立即补规改为坦诚说明「我是深圳觅拓的智能语音助手，帮同事先电话初筛一下」，并在对方明确说先加微信时立刻礼貌收尾。

---

## 四、自测压测对照与真机验证证据

| 编号 / 阶段 | Call ID | 时长 / 轮数 | 核心表现与验证点 |
|---|---|---|---|
| **基准预演** | `9337a0a0` | `108.52s` / 7 轮 | 0 误打断；6/6 目标全采集（UH1200 1214C / 含税 880 / 现货次日发 / 13% 专票 / 微信） |
| **P2 前压测** | `ea5dc550` | `114.67s` | 连喊「喂喂喂」或反问后，句尾仍会粘回旧问题 |
| **P2 后压测** | `67dbf9b4` | `168.84s` / 18 轮 | 反问「什么公司/什么场景/租多少年？」→ 答完即停**零旧问题尾巴**；纠正型号后顺畅问报价 |
| **真实 #1** | `1b2e9733` | `72.42s` / 6 轮 | 显控科技张经理（`138****9061`）：先确认「是」再询价；**已主动搜手机号回加微信** |
| **真实 #2** | `40c7e64d` | `168.15s` / 19 轮 | 合信技术总机转销售（`0755-****6822`）：确认「只能功能替代，软件不兼容」；**销售主动回加微信** |
| **真实 #3** | `5437e17e` | `67.58s` / 5 轮 | 显控科技付经理（`159****6645`）：先确认身份，答完用途后对方约加微信转技术评估 |

> 注：未计入 3 通的记录——亿维自动化 `0755-****4053`（未接通）、雷赛智能 `0755-****3338`（纯 IVR，播报新热线 `400-****-6158` / `400-****-8078`）、英威腾 `400-****-9997`（DTMF 按键菜单，当前未接 DTMF）。

---

## 五、现网操作 Runbook 速查

### 1. 拨号前必查（全绿才拨）
```bash
# 手机网关状态（必须 ready=true, shizuku=CONNECTED, sip=ready, calls=No cellular call）
adb -s 6324136e shell am broadcast \
  -n io.github.sparkcyf.voicesipagent/io.github.sparkcyf.voicesipagent.app.AdbControlReceiver \
  --es op status

# 服务器服务与 Asterisk 注册（必须看到 k60-test ... Avail）
ssh -i ~/.ssh/persona_voice_tunnel ubuntu@134.175.154.244 \
  "systemctl is-active persona-voice-agent persona-phone-console persona-voice-web && sudo asterisk -rx 'pjsip show contacts'"
```

### 2. SIP 掉线 / 网关假死恢复
```bash
# 软重启 SIP
adb -s 6324136e shell am broadcast \
  -n io.github.sparkcyf.voicesipagent/io.github.sparkcyf.voicesipagent.app.AdbControlReceiver \
  --es op sip-restart

# 若提示 calls=Other call: connecting 但 dumpsys telecom 无通话：冷重启 App 后在界面点开 Take over calls
adb -s 6324136e shell am force-stop io.github.sparkcyf.voicesipagent
adb -s 6324136e shell am start -n io.github.sparkcyf.voicesipagent/.app.MainActivity
```

### 3. 本地回归门禁（每次改代码必跑）
```bash
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q   # Ran 641 tests / OK (skipped=5)
node --test web/tests/*.test.mjs
cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static
```

---

## 六、附：Mermaid 源码（方便二次编辑）

### 图 1 · 五层全链路架构源码
```mermaid
flowchart LR
  subgraph L1["泳道1 · 工作台与任务编排"]
    W["consult-v2/phone + calls (改/新)"] --> B["driver.py + compiler"]
    P["plc_replacement.json rev=5 (新)"] --> B
  end
  subgraph L2["泳道2 · 拨号与运营商线路"]
    PC["phone-console 400正则 (改)"] --> AST["Asterisk X-VSA-SIMSLOT=0 (改)"]
    AST --> GW["Android网关 6324136e · 自愈+8号prefixes (改)"]
  end
  subgraph L3["泳道3 · LiveKit 实时语音层"]
    AG["agent.py HELLO_WINDOW=0 + 抗噪 (改)"] --> CV["consultation_voice.py llm_node (改)"]
  end
  subgraph L4["泳道4 · 对话引擎 P0+P1+P2"]
    TM["turn_mode.py (新·P2)"] --> TN["turn.py prepare_brain_led + repeat_guard (改·P1+P2)"]
  end
  subgraph L5["泳道5 · 记账脑与留痕"]
    GL["GoalLedger 6字段提取"] --> PG["PG + Asterisk WAV 归档 (修)"]
  end
  B --> PC
  GW <--> AG
  CV <--> TM
  TN --> GL
```

### 图 2 · P0+P1+P2 单轮分流源码
```mermaid
flowchart TD
  U["ASR latest_text (抗噪 MIN_S=0.95/4字)"] --> TP["TurnPolicyEngine.plan_turn"]
  TP --> GS["active_guideline_state()"]
  GS --> CM["classify_turn_mode(user_text) [P2]"]
  CM -->|respond_only 且非 time_low/silent/thinking| RO["纯回应: 不注入 Goal 清单<br/>【通话情况】原位替换 + 没听清重述"]
  CM -->|advance_goal 或看门狗/收尾| AG["推进: render_situation_message + guideline"]
  RO --> LLM["DeepSeek-V4.1-Flash 生成"]
  AG --> LLM
  LLM --> RG["detect_verbatim_repeat 尾句查重 [P1]"]
  RG --> TTS["de_robotize + MiniMax TTS -> GoalLedger"]
```
