# Milestone 8 · 路线 B：V2 大脑真机白名单试拨（`19221659824`）可执行 SPEC

> 更新：2026-12-01 ｜ 来源：`/grill-me` 98% 对齐确认  
> 策略：**灰度双轨共存**——保留老 `/consult`（路线 A）作为兜底，在 `/consult-v2` 接入基于现有 LiveKit + Asterisk + SIM 网关的 **V2 真机试拨闭环（首轮服务端硬锁仅允许 `19221659824`）**。

---

## 1. 全链路数据流（零破坏复用现有电话基建）

```text
/consult-v2「发起 V2 真机试拨」
   │  (校验老 /consult 管理员 Cookie + 服务端硬锁白名单 19221659824)
   ▼
POST /api/inquiry-v2/phone/dial
   │  写入 consult_sessions（template.call_task_spec = V2 CallTaskSpec, voice_route = pipeline-minimax）
   │  调 phoneRequest("dial", { number: "19221659824", request_id: sessionId })
   ▼
services/phone-console → Asterisk → 安卓 SIM 网关 (13660199577) → 运营商 → 19221659824
   │                                                                        ↕
   └───────────────────────── LiveKit SIP (sim-ai-*) ←──────────────────────┘
                                       ↕
                            services/agent/agent.py
   │  POST /api/consult-agent { action: "open", room, consultation_id }
   │  返回 configuration.call_task_spec → 自动装配 LiveKitGoalAdapter(l3_sip_phone)
   │  通话中每轮异步提取 GoalEvent → journal.emit("goal_manager_updated", { goals, done, total })
   │  挂断时 aclose() → journal.emit("v2_call_result", { call_result })
   ▼
GET /api/inquiry-v2/phone/status?session_id=<uuid>（前端每 2 秒轮询）
   │  展示实时通话状态 / 逐字稿 / GoalState 6 状态 + 「立即挂断」按钮
   │  挂断后自动将 CallResult 合并入比价表，并按勾选触发一键写飞书
```

---

## 2. 安全硬护栏（4 重防护）

1. **管理员 Cookie 鉴权**：`/api/inquiry-v2/phone/{readiness,dial,status,hangup}` 全部复用 `web/lib/consultation.ts` 的 `authenticate(req)`；公网未登录直接返回 `401`。
2. **服务端硬锁白名单**：环境变量 `INQUIRY_V2_PHONE_WHITELIST` 默认值为 `"19221659824"`；任何不在白名单内的号码一律返回 `403`。
3. **单通互斥 + UUID 幂等**：复用 `consult_sessions` 与 `services/phone-console/managed_calls.py` 的单通互斥和 `request_id` 去重。
4. **10 分钟硬上限 + 40 秒收尾缓冲**：沿用 Asterisk `L(600000)` 与 `LiveKitGoalAdapter` 40 秒 Tier 0 强制收尾。

---

## 3. 上线前硬件与部署核验清单（人工确认后执行）

1. **手机网关拉回服务器 `Avail`**：解锁连接 USB 的网关手机（`6324136e` / `13660199577`），执行 `python3 scripts/gateway-check.py --cold-restart --interactive-ssh`，确认 `134.175.154.244` 执行 `sudo asterisk -rx 'pjsip show contacts'` 出现手机 Contact 且状态为 **`Avail`**；
2. **确认无活动通话**后，将 `feat/inquiry-agent-v2` 灰度同步并重启 `persona-voice-web` 与 `persona-voice-agent`；
3. 打开 `https://phone.hehaizhao.site/consult` 登录管理员，再切到 `https://phone.hehaizhao.site/consult-v2`，点击 **「📞 发起 V2 真机试拨（19221659824）」** 接听完整演练，验收 `MiniMax moss 24k` 音色、实时 GoalState、挂断自动核验与飞书写入！
