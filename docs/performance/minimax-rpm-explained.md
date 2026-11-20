# MiniMax TTS 限流(1002)问题：排查、方案与节流/防抖核心实现

> 2026-11-20。对应代码：services/agent/minimax_tts.py；问题记录：GitHub Issue #16。

## 一、问题是什么

- MiniMax 对 TTS 接口有**每分钟约 5-6 次**的请求次数限制，超了返回错误码 **1002（触发限流）**。
- 一通电话每分钟要说 8-12 句，每句至少 1 次请求 → **需求天然超过配额**。
- 旧代码把 1002 当成「服务已死」：一次 1002 → 放弃整通电话。用户体感：AI 说到一半突然消失，然后被挂断。

## 二、日志是怎么排查出来的（5 步）

1. **挂断瞬间拉 Agent 日志**：发现 `APIConnectionError: minimax tts rate limited (1002)` —— 直接死因是 TTS 被限流。
2. **拉运营商通话记录（CDR）统计时长**：当天所有通话 39~149 秒，无一超过 2.5 分钟 → 不是运营商/时长上限问题，是系统性瓶颈。
3. **对照官方文档**：2205=软失败（会话保持打开，稍后重发即可）；1002=限流（文档未写死是否断连）。
4. **实验探针**：同一句文字触发 1002 后，等 30 秒重发 → 成功。证明「等待」有效；而「重连新会话」无效（新连接也占配额，还会再撞）。
5. **统计事件数**：按 LLM token 粒度发送时每轮发出几十条 task_continue —— 每分钟远超 5-6 次。→ 结论：**必须减少事件数 + 1002 改为等待重发**。

## 三、方案演进（4 层，层层设防）

| 层 | 做法 | 效果 |
|---|---|---|
| L1 共享会话 | 一通电话只开 1 条 WebSocket；轮与轮之间用 `task_flush` 衔接（不清线）；打断用 `task_cancel`；通话结束才 `task_finish` | 连接数：6-12/分钟 → **1/通** |
| L2 按句批量 | LLM 流式 token 攒成句再发（首句立即发，保证首块音频快） | 每轮事件数：几十 → **2-4** |
| L3 1002 软处理 | 收到限流 → 退避 2/4/6 秒 → **重发同一句**（会话不清、内容不丢） | 一通 22 轮对话扛住 **50 次**限流 |
| L4 断连自愈 | 1002 后服务端有时会正常关连接；flush 发现连接已关 → 自动重开 + **重发丢失的尾段** + 再 flush | 中途失败 → **0** |

**验收**：31 条消息完整采购面试；16 次 1002 全部自动化解；e2e 均值 1.55s（目标 ≤2s）；报告正常生成；AI 说完告别语自然收尾。

## 四、节流（throttle）和防抖（debounce）是什么

两者都是控制「请求发得多频繁」的标准手段，区别在触发时机：

| | 防抖 debounce | 节流 throttle |
|---|---|---|
| 类比 | **电梯关门**：只要还有人进来就再等一下，没人才关门 | **定时滴水**：不管攒了多少，每 2.5 秒最多滴一次 |
| 机制 | 文字停止新增 700ms 后，把攒的字一次性发出 | 每 2500ms 最多发一次攒下的字 |
| 事件数 | 2-6 次/轮（随句子长短自适应） | 通话时长 ÷ 2.5s（完全可预算） |
| 适用 | LLM 输出断断续续时，自动合批 | 多路并发时精确预算「每路用多少额度」 |

配置切换（无需改代码）：

```
服务器 .env 加一行：
MINIMAX_TTS_SEND_MODE=sentence | debounce | throttle
（另可调 MINIMAX_TTS_DEBOUNCE_MS=700 / MINIMAX_TTS_THROTTLE_MS=2500）
重启 AI 服务生效
```

## 五、核心伪代码

```
每通电话（只执行一次）:
    连接 MiniMax（Bidi WebSocket）
    发送 task_start（音色、语速 1.2、采样率 24k）
    等待 task_started

每一轮回答（AI 说一句执行一轮）:
    缓冲 = ""
    循环读取 LLM 流式输出的文字块:
        缓冲 += 文字块

        # 【防抖】缓冲停止增长超过 700ms → 攒的字一次性发
        # 【节流】距上次发送 ≥ 2500ms → 到点把攒的发一次
        # 【首句】第一句凑满（≥6 字且有标点）→ 立即发（保首块音频快）

        发送 task_continue(缓冲)     # 每次发送都计数（撞 1002 的来源）

    轮次结束（对方说完/静音判定）:
        发送 task_flush              # 把攒的字立刻说完，但【不断线】
        （下一轮回答继续复用同一条连接）

    收到 1002:
        等 2~6 秒 → 重发同一句       # 不重连、不清会话、不丢内容

    用户打断（barge-in）:
        发送 task_cancel             # 服务端停止合成，线路保持
        丢弃未播完的音频             # 电话里听感=AI 立刻闭嘴

通话结束:
    发送 task_finish → 服务端收线 → 关连接
```

## 六、关键真实代码（minimax_tts.py 摘录）

### 1. 共享会话：一通电话只连一次（L1）

```python
async def ensure(self) -> None:
    async with self._lock:
        if self.open:
            return                      # 已开 → 直接复用，不重连
        ...
        self._ws = await _connect(self._engine.ws_url, headers, ...)
        self._reader = asyncio.create_task(self._read_ws())
        await self._ws.send(json.dumps(self._engine._task_start_payload()))
        await asyncio.wait_for(self._started.wait(), timeout=self._engine.start_timeout)
```

### 2. 1002 软处理：退避后重发同一句（L3）

```python
async def continue_text(self, text: str) -> None:
    for attempt in range(_SEND_RETRY_MAX + 1):
        if self._dead is not None or self._ws is None:
            await self.ensure()                      # 会话真死了才重开
        if self._rate_limited:
            self._rate_limited = False
            await asyncio.sleep(_SEND_RETRY_BACKOFF_S * (attempt + 1))  # 2/4/6s
        try:
            await self._ws.send(json.dumps({"event": "task_continue", "text": text}))
        except asyncio.CancelledError:
            raise
        except Exception:
            ...
            continue
        await asyncio.sleep(0.25)   # 等 1002 回应落地
        if self._rate_limited:
            continue                # 仍被限流 → 再退避一轮，重发同一句
        return                      # 发送成功
```

### 3. flush 断连自愈（L4）

```python
async def flush(self, resend_text: str | None = None) -> None:
    # 1002 后服务端可能以 code 1000 正常关连接；在死连接上发送会报错，
    # 旧代码就是死在这 → 整通电话挂断。现在：重开 + 补发尾段 + 再 flush。
    if self._ws is None:
        if resend_text:
            await self.ensure()
            await self.continue_text(resend_text)
        return
    self._flushed = asyncio.Event()
    try:
        await self._ws.send(json.dumps({"event": "task_flush"}))
    except Exception:
        await self.ensure()                      # 自动重开连接
        if resend_text:
            await self.continue_text(resend_text)  # 补发丢失的尾段
        self._flushed = asyncio.Event()
        await self._ws.send(json.dumps({"event": "task_flush"}))
    with _SuppressTimeout():
        await asyncio.wait_for(self._flushed.wait(), timeout=3.0)
```

### 4. 发送策略（sentence / debounce / throttle）

```python
class _SendPolicy:
    """决定攒下的文字什么时候变成一次 task_continue 事件。"""

    def wait_seconds(self, pending: str) -> float | None:
        # 返回“多少秒后该发一次”；None=无限等下一个文字块
        if self.mode == "sentence" or not pending:
            return None                             # sentence 模式无定时器
        if self.mode == "debounce":
            return 0.01                             # 防抖：循环醒来即检查
        if self.mode == "throttle":
            return max(0.05, self._next_allowed_at - time.monotonic())

    def leading_sentence_ready(self, batch: str) -> bool:
        # 首句立即发：首块音频时延是 ≤2s 目标的关键
        return (not self.first_flush_done
                and len(batch) >= 6 and bool(_SENTENCE_SPLIT.search(batch)))
```

### 5. 主循环：策略驱动 + 尾块补发

```python
while not ended:
    item = 等待输入(超时=policy.wait_seconds(batch))   # 超时=None=策略到点
    if item is None:
        if ended: break
        if batch and (防抖 or 节流到点):
            await session.continue_text(batch); batch = ""
        continue
    if 是Flush边界:                                     # 轮次结束
        await session.continue_text(batch)
        await session.flush(resend_text=batch)          # 断连自愈+补发尾段
        break
    batch += 文字
    if 首句凑满: 立即发送
    elif 攒太多(≥400字): 立即发送（maxWait 兜底）
```

## 七、实测数据（修复前后）

| 指标 | 修复前 | 修复后 |
|---|---|---|
| 通话结局 | 2-3 分钟 voice_provider_error 猝死 | farewell_played 自然收尾 |
| 1002 事件 | 1 次即崩 | 50 次 / 16 次全部软化解 |
| 线路重连 | 25 次 | 0 次 |
| e2e 时延 | 1.3-2.7s | 平均 1.37-1.55s |
| 报告 | — | 自动生成 |

## 八、遗留与根治路径

- 退避等待期 AI 会沉默数秒（体感卡顿），e2e 偶发 2-4s 尖峰。
- **根治 = MiniMax 控制台提升该 Key 的限额/套餐**；工程侧已把损伤压到最低。
