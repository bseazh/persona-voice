# 阿里云 SIP 电话方案（aliyun CLI）

## 定位

替换/并列现有 Asterisk + 安卓 SIM 网关出口：README 架构图中"商业 SIP 中继"的落地实现。
控制台 (`services/phone-console`) 通过 `PHONE_DIAL_BACKEND=asterisk|aliyun_sip` 选择后端，
两个后端共享同一通话状态机（queued/dialing/connected/uncertain/ended/failed，同一 sqlite
与事件投递），UI 与 `/api/call` 轮询不变。

## 配置 SIP 话机（aliyun CLI，Clink）

```bash
# 前置：aliyun configure 已配 AK/SK
DRY_RUN=1 python scripts/setup-aliyun-sip.py          # 仅构造命令，不实际调用
python scripts/setup-aliyun-sip.py                    # 创建话机并验证列表
```

等价 CLI（脚本内部即执行以下命令）：

```bash
aliyun dyvmsapi clink-create-exten \
  --enterprise-id 1100000123 --exten-number 8001 --password '***' \
  --area-code 021 --type 1 --allow 5 --is-direct 1 --jitt-buffer 1
aliyun dyvmsapi clink-list-extens --enterprise-id 1100000123 --limit 50
```

`--allow 5` = alaw,ulaw（G.711，与引擎 PCM16 互转开销最小）；`--jitt-buffer 1` 抗 RTP 抖动。

## 拨打电话（smart-call 智能外呼）

`aliyun_calls.dial()` 经 CLI 发起：

```bash
aliyun dyvmsapi smart-call \
  --called-number 13800000000 --called-show-number 50000000000 \
  --voice-code <放音文件> \
  --action-code-break true --action-code-time-break 300 \
  --early-media-asr true --dynamic-id <call_id>
```

全双工/低延迟关键参数：放音可被打断（barge-in 前提）、用户累计说话 300ms 即打断
（`PV_ALIYUN_BARGE_IN_MS`）、早媒体阶段即开 ASR、`--dynamic-id` 回传关联本地 call_id。

## 状态与安全

- 状态轮询 `query-call-detail-by-call-id`，provider 不可达时 fail closed（不会误判已结束）。
- 同一 request_id 重试永不二次外呼；CLI 失败记 uncertain（与 Asterisk 后端语义一致）。
- 状态轮询 `query-call-detail-by-call-id`（含 connected），未知 provider 状态记 failed、60s 未确认记 failed（aliyun_stale），provider 不可达 fail closed。
- 挂断：smart-call 无直接挂断 API，`hang_up` 即时结束本地生命周期并释放线路（60s 兜底保证不卡死）。
- `PV_ALIYUN_DRY_RUN=1` 时全链路只构造命令（E2E 可测，不产生真实呼叫与费用）。

## 媒体面接入

通话建立后音频回流两种方式：
1. **回调接入**：阿里云实时语音回调（配置回调地址）→ 转 PCM16/16k → 推入 LiveKit 房间，
   复用现有 agent 会话（与 SIM 网关路径等价）。
2. **独立应答**：smart-call 自带 ASR/TTS 交互（voice-code 放音 + 打断），适合通知类外呼。
