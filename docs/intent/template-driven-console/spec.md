# Spec: 模板驱动的拨号控制台与 Goal 字段解析对齐

需求来源：[intent.md](file:///Users/Apple/Documents/Project/persona-voice/docs/intent/template-driven-console/intent.md)
Applied skills: `intent-capture`, `spec-from-intent`, `grill-me` · Status: draft（待确认后进入实现） · Date: 2026-12-21

## 先读这里：两分钟评审

- **目标**：彻底解决 `/consult-v2/phone` 界面乱、硬编码工作站文案、前后端模板脱节的问题，把页面改成「**模板驱动 · 浅色清爽三步视图**」，让拨号前看到的字段与 `goal_manager` 实际执行的任务 100% 是同一份数据。
- **三个代表场景**：
  1. **S1 · 选/贴模板与字段解析**：默认加载「PLC 国产替代询价（`plc_replacement`）」，也可粘贴一段新需求话术自动解析，或切换「工作站租赁」模板；页面动态展示开场白、买方事实卡、`goal_manager` 字段表（名称、必问/选问、AI 大概怎么问、完成标准）与完整 Prompt 只读预览。
  2. **S2 · 拨号前确认与实时通话**：拨号前勾选/微调必问项并点「确认字段并锁定本次任务」后解锁拨号按钮；拨通后界面自动切到「实时通话」视图，展示在线状态、气泡逐字稿与 **Goal 账本实时进度**（从 `0/6` 动态推进）。
  3. **S3 · 挂断复盘与汇总交付**：挂断后一键进入「录音、逐字稿与汇总」（联动已上线的 `/consult-v2/calls`），在线播放/下载 `.wav` 录音、查看完整逐字稿，并生成「厂家 / 推荐型号 / 价格 / 现货与交期 / 专票」汇总表（导出 CSV / Markdown）。
- **本轮变化**：
  - **后端新增**：`plc_replacement` 注册进 `PROFILE_KEYWORDS`；新增模板列表/字段解析读取接口，统一返回 `profile + target_fields + buyer_facts + opening_template + 动态演练参考`。
  - **前端重构**：`/consult-v2/phone` 从深色三栏堆叠重构为浅色清爽三步视图；移除所有工作站硬编码默认值。
  - **继承不变**：已上线的 `plc_replacement.json`、6 号白名单与 `400` 号码支持、`/api/inquiry-v2/calls`、`/api/inquiry-v2/calls/[callId]/recording`、`/consult-v2/calls` 页面均直接复用。

---

## Problem restated
当前 `/consult-v2/phone` 是基于旧「工作站租赁」场景硬编码的深色三栏页，后端新增的 `plc_replacement` 模板并未接入页面展示、需求解析或演练参考，导致操作员看到的与实际拨出的完全不是同一套内容。本方案以 `CallTaskSpec` / `profile` 作为唯一数据源，打通「需求解析 → Goal 字段表预览与确认 → 拨号执行 → 实时账本进度 → 录音/逐字稿/汇总表」全链路。

## Requirements

### Must
- **M1（模板注册与解析）**：在 [intake.py](file:///Users/Apple/Documents/Project/persona-voice/services/task/main_agent/intake.py) 注册 `plc_replacement` 关键词（`PLC`、`S7-1200`、`6ES7214`、`西门子`、`国产替代`、`分选设备`），并支持从 `services/task/profiles/*.json` 列出可用模板（默认返回 `plc_replacement` 为首选）。
- **M2（单一数据源，零硬编码工作站文案）**：
  - 移除 [prompt-preview.ts](file:///Users/Apple/Documents/Project/persona-voice/web/lib/inquiry-v2/prompt-preview.ts) 中写死的工作站开场白默认值，改用当前模板的 `prompt_config.opening_template`。
  - 移除 `phone/page.tsx` 与 `real-phone-panel.tsx` 中写死的 `DEFAULT_BUYER_FACTS`（租期计划/到位时间/配置下限），改为根据当前模板 `buyer_facts` 键值动态渲染。
  - 移除 `rehearsal.ts` 中写死的 4070/4090 答词卡，改为基于当前模板 `target_fields` 动态生成简洁演练参考（每个字段对应「AI 大概会怎么问」与「回答要点提示」）。
- **M3（三步清爽浅色 UI）**：重构 `/consult-v2/phone`，与 `/consult-v2/calls` 保持同一套视觉语言（`bg-slate-50`、`bg-white` 卡片、`border-slate-200`、充足留白、顶部步骤导航 Tab）：
  - **步骤 ① 模板与字段解析**：模板选择器 + 粘贴需求一键解析、可编辑开场白、动态买方事实卡、**Goal 字段解析表**（字段名 / 必问选问开关 / AI 参考问法 / 完成判定标准）、折叠只读「完整 AI 指令预览」、按钮「确认字段，进入拨号」。
  - **步骤 ② 拨号与实时通话**：顶部线路就绪灯（`k60-test` / 私有控制台）、白名单号码下拉（带厂家名与类型标记：手机直拨 / 总机 / 400）、同意勾选、拨号/挂断按钮；下方双栏仅放「实时气泡逐字稿」与「`goal_manager` 实时进度（动态勾选/提取值）」。
  - **步骤 ③ 录音与汇总交付**：展示本通录音播放/下载与完整逐字稿，并直达或内嵌 `/consult-v2/calls` 汇总表与 CSV / Markdown 导出。
- **M4（拨号一致性校验）**：拨号请求发送的 `call_task.target_fields`、`call_task.buyer_facts`、`call_task.prompt_config.opening_template` 必须直接取自步骤 ① 用户确认后的状态；若未确认或 `target_fields` 为空，禁用拨号按钮。
- **M5（Goal 面板真实联动）**：右侧/步骤 ② 的 Goal 面板在拨号前显示即将展开的 `target_fields`（不再显示 `0/0 已完成`），拨号后按 `goal_manager_updated` 事件实时更新每个目标状态与提取值。

### Should
- **S1**：白名单下拉选项直接显示本次 6 个已放行号码的友好标签（如「显控科技（深圳）· 张经理 · 手机直拨」「英威腾 · 400 热线」「预演测试 · 本机 19221659824」），并提示总机/400 可能遇到语音导航。
- **S2**：`driver.py` 的 `prompt-preview` 输出同时带回当前 `target_fields` 展开的 Goal 摘要，确保预览与真机 `GoalLedger.from_call_task` 口径一致。

### Won't（本轮明确不做）
- 不做自动按键转分机（DTMF）。
- 不做腾讯云 COS 自动上传（等待用户提供资源包/凭据后在既有录音接口接缝处接入）。
- 不做飞书多维表格自动同步。
- 不删除 `workstation_rental.json` / `workstation_rental_dual.json`，保留为普通可选模板。

## Current baseline and delta

| 场景 ID | 现状（事实与位置） | 目标行为 | 变更类型 |
|---|---|---|---|
| **S1-intake** | `intake.py:102-103` 只识别工作站；`plc_replacement` 未注册 | 注册 `plc_replacement` 关键词 + 模板列表命令 `profiles` | 调整 |
| **S1-prompt** | `prompt-preview.ts:12-13` 默认工作站开场白 | 仅从当前模板 `prompt_config.opening_template` 读取 | 调整 |
| **S1-facts** | `phone/page.tsx:48-66` 写死租期计划/到位时间等 6 行 | 按当前模板 `buyer_facts` 动态生成表单行 | 调整 |
| **S1-rehearsal** | `rehearsal.ts` 写死 4070/4090/押金 500 答词卡 | 按当前模板 `target_fields` 动态生成简洁问法与要点 | 调整 |
| **S2-layout** | `/consult-v2/phone` 深色三栏堆叠，信息过密 | 清爽浅色三步视图（对齐 `/consult-v2/calls`） | 重构 |
| **S2-goal** | Goal 面板拨号前显示 `0/0 已完成` | 拨号前展示已确认目标清单，拨号后实时更新状态与提取值 | 调整 |
| **S3-calls** | `/consult-v2/calls` 与录音接口已上线（`97dc3ba`） | 直接复用，步骤 ③ 衔接跳转/展示 | 沿用 |

## Design

### 数据流（单数据源）
```text
services/task/profiles/<profile_id>.json
   │   （或 用户粘贴需求 → intake.py 解析）
   ▼
统一 CallTaskSpec（opening_template + buyer_facts + target_fields + supplier）
   │
   ├──► 步骤 ① UI：开场白编辑 · 买方事实卡 · Goal 字段表勾选 · 完整指令预览
   │        │ （用户点「确认字段，进入拨号」）
   │        ▼
   ├──► 步骤 ② POST /api/inquiry-v2/phone/dial（透传同一份 call_task）
   │        │
   │        ├──► 真机 Agent：GoalLedger.from_call_task(target_fields) + 聊天主脑
   │        └──► 步骤 ② UI：实时逐字稿 + Goal 进度同步
   │
   └──► 步骤 ③ /consult-v2/calls：录音播放/下载 + 逐字稿 + 价格/现货/专票汇总表
```

### 接口草案
1. **复用** `GET /api/inquiry-v2/calls`、`GET /api/inquiry-v2/calls/[callId]`、`GET /api/inquiry-v2/calls/[callId]/recording`。
2. **复用** `POST /api/inquiry-v2/intake` 与 `POST /api/inquiry-v2/prompt-preview`。
3. **新增** `GET /api/inquiry-v2/profiles`（透传 `driver.py profiles`）：返回 `services/task/profiles/*.json` 的精简元数据与完整 `InquiryTaskSpec`（按 `plc_replacement` 优先排序），供步骤 ① 模板选择器直接使用，**不再在 TS 里维护第二份写死场景 JSON**。

### 边界与错误处理
- 未登录（`401`）：与 `/consult-v2/calls` 一致，浅色卡片引导跳转 `/consult-v2/login?next=/consult-v2/phone`。
- `call_task` 超过 20KB：在步骤 ① 底部提前提示体积超限，禁用确认/拨号按钮。
- 线路离线（`gateway_online=False`）：步骤 ② 醒目提示「手机 SIP 线路离线」，禁用拨号按钮，不阻断用户在步骤 ① 审模板与配置字段。
- 用户切换模板或重新解析需求：自动重置「已确认」状态，必须重新核对字段表后才能解锁拨号。

## Policy application

| 政策 / 规则 | 结论 | 依据 |
|---|---|---|
| 白名单五层放行 | 满足 | 复用已下发的 6 号白名单，不新增绕过路径 |
| 不写回 1,200 字以上长稿 | 满足 | `plc_replacement` 保持极简两脑提示词 |
| 不新增存储位置 | 满足 | 沿用现有 PG 与本地录音目录 |
| 改动 `web/` 同步 standalone 静态资源 | 满足 | 纳入验收步骤 |
| 不新增切源码式测试 | 满足 | 行为测试通过接口验证 |

## Flagged concerns
- **[缺口 · 无阻断]** `services/task/profiles/plc_replacement.json` 中的 `target_fields` 在真机通话中由 `GoalLedger` 展开，但 `event_extractor.py` 中仍有少量工作站相关正则兜底规则（不影响 LLM 主提取）；后续如发现 PLC 型号/专票提取准确率不足，再单独补强规则兜底。

## Acceptance criteria
- **S1-intake**：运行单测验证 `parse_requirement_universal("...西门子 S7-1200 G2...6ES7214-1AH50-0XB0...国产 PLC...")` 命中 `plc_replacement` 且返回 6 个目标字段。
- **S1-ui**：打开 `/consult-v2/phone`，默认选中 `PLC 国产替代询价`，页面上**不出现**「工作站 / 4070 / 4090 / 租期计划 / 优易 / 押金 500」字样。
- **S1-confirm**：在步骤 ① 取消勾选 `written_quote_contact`（选问），点「确认字段，进入拨号」，抓包/单测确认提交给 `/api/inquiry-v2/phone/dial` 的 `call_task.target_fields` 仅含剩余 5 个字段，且 `opening_template` 与步骤 ① 文本框一致。
- **S2-goal**：步骤 ② 拨号前 Goal 面板显示 `0/5` 或 `0/6`（而非 `0/0`）；接通后能实时显示逐字稿与状态。
- **S3-visual**：`/consult-v2/phone` 与 `/consult-v2/calls` 风格统一（浅色 `bg-slate-50` + `bg-white` 卡片），无深色三栏拥挤感。
- **质量门禁**：`tests/inquiry` 全量、`node --test web/tests/*.test.mjs`、`cd web && npm run lint`、`cd web && npm run build && cp -r .next/static .next/standalone/.next/static` 全部通过。

## Open questions
- 无（全部产品决策已在 `/grill-me` 中确认）。
