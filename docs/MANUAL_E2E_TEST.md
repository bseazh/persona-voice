# 手动 E2E 测试手册：阿里云 SIP 拨打 + 本地双路检索

> 目标：在真实环境人工验证 feature 分支的两条新链路——
> ① `PHONE_DIAL_BACKEND=aliyun_sip`（aliyun CLI 配置 SIP 话机 + smart-call 外呼）
> ② `KB_BACKEND=auto/local_dual`（pgsql 关键词 + PGVector 向量双路召回 + 重排）。
> 自动化回归见 `tests/`（119 项）；本手册聚焦**人工可感知**的行为验证。

## 阶段 0：环境准备（约 10 分钟，零费用）

前置：macOS/Linux + Docker + Python 3.12 + `uv`（或 pip）。阿里云侧凭证**本阶段不需要**。

```bash
# 1) 依赖
uv venv --python 3.12 .venv
uv pip install -p .venv/bin/python -r services/agent/requirements.txt \
  -r services/agent/requirements-pg.txt aiohttp

# 2) 本地 Postgres + pgvector（端口 15432，避开本机 5432）
docker run -d --name persona-pg -p 15432:5432 \
  -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=persona_voice pgvector/pgvector:pg16

# 3) 环境变量（仓库已备好 .env 模板：KB 部分已填好，阿里云项阶段 C 再填）
set -a && source .env && set +a

# 4) 建表 + 语料入库（7 篇 → 27 分块）
.venv/bin/python scripts/ingest-procurement-pg.py --init --recreate

# 5) 一键自检（应 10/10 passed）
.venv/bin/python scripts/e2e-preflight.py
```

首次自检检索耗时 ~240ms 属正常（jieba 词典首次加载）；之后 <50ms。

## 阶段 A：离线验证（零费用、零凭证）

### A1 aliyun CLI dry-run（验证命令构造，不发起真实呼叫）

```bash
set -a && source .env && set +a
python scripts/setup-aliyun-sip.py --dry-run
```

| 观测点 | 期望 |
|---|---|
| 输出包含 `clink-create-exten` 与 `clink-list-extens` | 两段 DRY-RUN 请求详情，含 `--allow 5`、`--jitt-buffer 1` |
| 退出码 | 0 |
| 不产生任何真实 API 调用/费用 | 阿里云控制台无通话记录 |

### A2 本地检索探针（真实数据库）

```bash
python scripts/probe-local-knowledge.py "Phoenix 2100 的筛筒长度是多少"
```

| 观测点 | 期望 |
|---|---|
| status | `ok` |
| 双路 | `vector_hits≥1 且 keyword_hits≥1`（两路同时命中） |
| Top1 uri | `.../procurement-demo/phoenix-2100/c02`（规格段而非文档头） |
| content | 含 `筛筒长度 6.45 m，直径 1.94 m` |
| elapsed | 首次 <300ms，重复问句（120s 内）缓存命中 <50ms |

## 阶段 B：检索质量用例（真实 DB，零费用）

逐条运行 `python scripts/probe-local-knowledge.py "<query>"`：

| # | query | 期望 status | 期望 Top1 | 验证点 |
|---|---|---|---|---|
| B1 | `Phoenix 2100 的筛筒长度是多少` | ok | phoenix-2100/c02 | 参数事实 + 单位（6.45 m） |
| B2 | `TDS 825 轴长扭矩` | ok | tds-825/* | 跨设备族（双轴破碎机） |
| B3 | `phone next 1600 尺寸` | ok | phoenix-1600/* | ASR 别名扩展（retrieval_query） |
| B4 | `3300 呢` | ok | phoenix-3300/* | 型号单独提问 |
| B5 | `今天天气怎么样` | no_evidence | — | 库外问题不编造；`KB_BACKEND=auto` 时回落云端（未配 Key → unavailable） |
| B6 | B1 立即重复执行 | ok | 同 B1 | 缓存命中 <50ms（probe 输出 elapsed） |
| B7 | `Phoenix 2100 筛筒直径`（--raw） | ok | phoenix-2100/c02 | 工具边界 JSON 形状与云端一致（uri/content，无 fabrication） |

通过标准：B5 之外全部 `ok` 且 Top1 型号与问句一致（**问 2100 绝不返回 1600/3300 文档**）。

## 阶段 C：阿里云 SIP 真实外呼（产生通话费用；需真实凭证与可接听手机）

前置（阿里云控制台一次性）。**账号现状已用 CLI 实测（2026-11-12，主账号 1521244022606970）**：

| 检查项 | 现状 | 待办 |
|---|---|---|
| AK 凭证（aliyun configure） | ✅ 有效，cn-hangzhou | 无 |
| dyvmsapi API 权限 | ✅ 调用通过（Code OK） | 无 |
| 外呼显号（服务实例/号码） | ❌ list-service-instance-for-page 为空 | 控制台购买（需企业资质+付款） |
| 话术模板/放音文件（voice-code） | ❌ query-robotv2-all-list 为空 | 控制台创建并过审 |
| 呼叫中心实例（enterprise-id） | ❌ CCC ServiceUnavailable（产品未开通） | 开通智能联络中心/CCC 并建实例 |
| 智能外呼 ASR 服务 | ❓ 控制台开关，CLI 无对应 API | 概览页手动开通 |

待办四项都需要在阿里云控制台完成（资质审核 + 付费），CLI/API 无法代办。


填写 `.env`（去掉占位）：

```bash
PHONE_DIAL_BACKEND=aliyun_sip
PV_ALIYUN_DRY_RUN=0                # 真实外呼！
PV_ALIYUN_ENTERPRISE_ID=<企业ID>
PV_ALIYUN_EXTEN_NUMBER=8001
PV_ALIYUN_EXTEN_PASSWORD=<话机密码>
PV_ALIYUN_AREA_CODE=021
PV_ALIYUN_SHOW_NUMBER=<已购显号>
PV_ALIYUN_VOICE_CODE=<放音文件code>
PHONE_ALLOWED_NUMBERS=<你自己的手机号>   # 白名单
```

### C0 配置 SIP 话机（aliyun CLI 真实调用一次）

```bash
python scripts/setup-aliyun-sip.py     # 无 --dry-run
```

期望：输出话机创建结果与列表；控制台 Clink 页面可见分机 8001。
失败排查：`InvalidAccessKeyId` → `aliyun configure`；权限 → 需 dyvmsapi 全读写。

### C1 启动电话控制台（本地）

```bash
set -a && source .env && set +a
.venv/bin/python services/phone-console/server.py   # 前台运行，监听 127.0.0.1:5055
```

```bash
curl -u operator:"$PHONE_CONSOLE_PASSWORD" http://127.0.0.1:5055/api/status
```

| 观测点 | 期望 |
|---|---|
| `backend` | `aliyun_sip` |
| `gateway_online` | `true`（阿里云模式无手机网关概念） |
| `busy` | `false` |
| `caller` | 等于 `PV_ALIYUN_SHOW_NUMBER` |

### C2 真实拨打 → 接听 → 状态闭环（核心用例）

```bash
CALL_ID=$(python -c "import uuid;print(uuid.uuid4())")
curl -u operator:"$PHONE_CONSOLE_PASSWORD" -H 'Content-Type: application/json' \
  -H "Origin: http://127.0.0.1:5055" -H 'X-Phone-Console: 1' \
  -d "{\"number\":\"$PHONE_ALLOWED_NUMBERS\",\"request_id\":\"$CALL_ID\"}" \
  http://127.0.0.1:5055/api/dial
# 轮询状态（接听前后各查一次）
curl -u operator:"$PHONE_CONSOLE_PASSWORD" "http://127.0.0.1:5055/api/call?id=$CALL_ID"
```

| 观测点 | 期望 |
|---|---|
| dial 响应 | `202`，`state=dialing` |
| 手机 | 来电显示 = `PV_ALIYUN_SHOW_NUMBER` |
| 接听后轮询 | `state=connected`（monitor 5s 周期轮询） |
| 听筒 | 播放 voice-code 放音内容 |
| 挂断后轮询 | `state=ended` |
| 控制台 sqlite | `sqlite3 state/calls.sqlite3 'select id,state,reason from calls order by created desc limit 5'` 事件齐全 |

### C3 全双工打断（barge-in）

C2 接听后**立即开口说话并持续 ~1 秒**。

| 观测点 | 期望 |
|---|---|
| 放音 | 用户说话累计 ≥300ms 即被打断（`--action-code-break true --action-code-time-break 300`） |

### C4 不接听路径

用白名单内号码重复 C2 但不接听。

| 观测点 | 期望 |
|---|---|
| ~60s 后轮询 | `state=failed`（`reason=aliyun_stale` 或 provider 未接通状态），线路释放可再拨 |

### C5 控制台 UI 手动流程

浏览器打开 `http://127.0.0.1:5055`（账号 `operator`，密码 `PHONE_CONSOLE_PASSWORD`）：
状态页显示 backend=aliyun_sip → 点拨号 → 接听 → 点挂断 → 状态回到空闲。
（UI 无 request_id 的按钮路径在 aliyun 模式下自动生成 request_id，与 C2 同一状态机。）

### C6 重复拨打保护

C2 通话未结束时用同一 `CALL_ID` 重发 dial。

| 观测点 | 期望 |
|---|---|
| 响应 | `200` + 现有记录（**绝不二次外呼**）；不同号码同 request_id → `409` |

## 阶段 D（依赖项，暂缓）：全双工语音 Agent + 知识库联合

电话接通后的**对话式**验证需要把阿里云通话音频桥进 LiveKit 房间（当前 smart-call 仅单放音+打断，
ASR/TTS 对话流需接阿里云实时语音回调 → 转推 LiveKit）。前置清单：LiveKit 服务器、
DASHSCOPE/DEEPSEEK Key、回调地址公网可达。接入后验证：问「Phoenix 2100 筛筒多长」→
回答含 6.45 m 且审计出现 `knowledge.local.connected`、`elapsed_ms<300`。

## 回滚

| 开关 | 回滚动作 | 生效 |
|---|---|---|
| 拨打 | `PHONE_DIAL_BACKEND=asterisk` 重启控制台 | 回到安卓 SIM 网关路径，代码零改动 |
| 知识库 | `KB_BACKEND=openviking` | 回到纯云端检索 |

## 测试结果记录

| 用例 | 结果(PASS/FAIL) | 实测值 | 备注/截图 |
|---|---|---|---|
| A1 dry-run | | | |
| A2 探针 | | | |
| B1-B7 | | | |
| C0 话机配置 | | | |
| C1 status | | | |
| C2 拨打闭环 | | | |
| C3 打断 | | | |
| C4 不接听 | | | |
| C5 UI | | | |
| C6 重拨保护 | | | |

## 已知边界（如实声明）

- `query-call-detail-by-call-id` 的参数名以阿里云最新文档为准（dry-run 无法校验服务端 schema）；
  首次 C2 若状态停在 dialing，检查该 API 参数与权限。
- 智能外呼按量计费；C 阶段前确认账户余额与号码备案。
- 白名单外号码一律 400，不会外呼（防误拨）。
