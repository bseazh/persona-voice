# Intent: 模板驱动的拨号控制台与 Goal 字段解析对齐

Author: 用户 · Status: accepted · Source: 对话 + `/consult-v2/phone` 截图 · Date: 2026-12-21

## Problem
当前 `/consult-v2/phone` 界面与后端模板/拨号链路完全脱节：
1. 页面默认写死「工作站租赁（4070/4090）」预设，买方底牌卡写死「租期计划/到位时间」，中间答词卡写死「月租半年租/押金 500」，[prompt-preview.ts](file:///Users/Apple/Documents/Project/persona-voice/web/lib/inquiry-v2/prompt-preview.ts#L12-L13) 默认开场白写死「喂你好，请问你们这边工作站出租吗？」。
2. 后端新增了 [plc_replacement.json](file:///Users/Apple/Documents/Project/persona-voice/services/task/profiles/plc_replacement.json)，但未注册到 [intake.py](file:///Users/Apple/Documents/Project/persona-voice/services/task/main_agent/intake.py#L102-L103) 的 `PROFILE_KEYWORDS`，前端也无法预览本次 PLC 替代询价究竟会问什么、由哪些 `goal_manager` 字段驱动。
3. 页面深色三栏信息密度过高，所有内容堆叠在一屏，难以快速核对「开场白 / 目标字段 / 拨号控制 / 逐字稿 / 录音汇总」。

## Proposed outcome
建立**全链路单数据源（模板驱动）**的拨号与复盘工作流：
- 粘贴一段需求话术或选择模板（默认置顶「PLC 国产替代询价」，工作站租赁退为平级可选模板）→ 后端解析产出统一 `CallTaskSpec`（开场白 + `target_fields` + 买方事实 + 预计 Goal 清单 + 动态演练参考）。
- `/consult-v2/phone` 改版为与 `/consult-v2/calls` 一致的清爽浅色风格，采用清晰的**三步视图（① 模板与字段解析预览 → ② 拨号与实时通话 → ③ 录音、逐字稿与汇总）**，告别深色三栏堆叠。
- 拨号前必须看到并确认 `goal_manager` 管理的字段表（字段名、必问/选问、AI 大概怎么问、完成判定标准）与实际发给 AI 的完整指令；支持勾选/微调必问项后解锁拨号。
- 前端显示的每一个字段、开场白、底牌、目标进度，与实际拨出给 `goal_manager` 和聊天主脑的数据 **100% 为同一份**。

## Affected users and systems
- **用户**：操作人员（外呼前审模板与字段、确认拨号、复盘录音与比价表）。
- **后端**：`services/task/main_agent/intake.py`、`services/task/profiles/`、`services/ledger/goal_manager/`、`web/lib/inquiry-v2/python_bridge/driver.py`。
- **前端**：`web/app/consult-v2/phone/page.tsx`、`web/app/consult-v2/calls/page.tsx`、`web/lib/inquiry-v2/prompt-preview.ts`、`web/lib/inquiry-v2/rehearsal.ts`、`web/lib/inquiry-v2/scenarios.ts`。
- **数据/存储**：现有 PG（`consult_sessions` / `consult_messages` / `consult_events`）与本地 Asterisk 录音目录；不新增存储位置。

## Constraints
- 遵守 [AGENTS.md](file:///Users/Apple/Documents/Project/persona-voice/AGENTS.md) 铁律：未经确认不拨打外部陌生号码；不改回 1,200 字以上长稿；不开启背景音。
- 白名单维持已下发的 6 个号码（亿维、合信、显控深圳、雷赛、英威腾 + 自测号 `19221659824`）。
- 录音存储先走服务器本地 `/var/spool/asterisk/monitor/<callId>.wav` 鉴权读取接口，保留腾讯云 COS 归档替换点。
- **Out of scope**：自动按键转分机（DTMF）、飞书多维表格自动同步、无人值守批量连拨、多 SIM 网关扩容。

## Success criteria
- 打开 `/consult-v2/phone` 默认呈现清爽浅色三步视图，**零硬编码工作站文案**出现在非工作站模板下。
- 粘贴「西门子 S7-1200 G2 / 6ES7214-1AH50-0XB0 / 国产 PLC 替代」话术能稳定命中 `plc_replacement` 模板并展开 6 个 `goal_manager` 目标字段。
- 拨号前勾选/取消某选问项后，实际发起拨号的 `call_task.target_fields` 与页面预览完全一致。
- `/consult-v2/calls` 与步骤 ③ 能查看每通电话的录音播放/下载、逐字稿及「价格 / 现货 / 专票」汇总表并导出 CSV / Markdown。
- `tests/inquiry` 全量、`web/tests/*.test.mjs`、`npm run lint`、`npm run build` 全部通过。

## Open questions
- 无阻断性开放问题；已通过 `/grill-me` 四轮问答确认全部范围决策（单数据源模板驱动、清爽浅色三步视图、拨号前确认 Goal 字段表解锁拨号、工作站退为平级可选模板）。
