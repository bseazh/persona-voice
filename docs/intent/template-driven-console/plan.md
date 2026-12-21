# Plan: 模板驱动的拨号控制台与 Goal 字段解析对齐

Status: accepted · Date: 2026-12-21
Reviewed by: 用户（会话确认） · Accepted by: 用户

方案依据：[spec.md](file:///Users/Apple/Documents/Project/persona-voice/docs/intent/template-driven-console/spec.md)

## Baseline and upstream anchors

| 锚点 | 修订/基线 | 确认依据 | 执行依赖或集成条件 |
|---|---|---|---|
| 当前代码 | `main@97dc3ba` | 2026-12-21 只读检查 | — |
| 已有能力 | `plc_replacement.json`、6 号白名单、`/api/inquiry-v2/calls`、`/api/inquiry-v2/calls/[callId]/recording`、`/consult-v2/calls` | 已在 `97dc3ba` 合入并验证 | 直接复用 |

## Files that change

| 状态 | 文件 | 动作 | 所有者/来源 | 为什么 |
|---|---|---|---|---|
| existing | `services/task/main_agent/intake.py` | 修改 | 本任务 | 在 `KNOWN_PROFILE_KEYWORDS` 注册 `plc_replacement` 关键词，并新增 `list_profiles()` 读取 `services/task/profiles/*.json` |
| existing | `web/lib/inquiry-v2/python_bridge/driver.py` | 修改 | 本任务 | 新增 `profiles` 命令返回全部模板元数据与 `InquiryTaskSpec`（`plc_replacement` 优先）；`prompt-preview` 返回 `target_fields` 摘要 |
| new-by-this-task | `web/app/api/inquiry-v2/profiles/route.ts` | 新增 | 本任务 | 暴露 `GET /api/inquiry-v2/profiles` 给前端加载模板列表，避免 TS 侧再写死场景 JSON |
| new-by-this-task | `web/lib/inquiry-v2/phone-presets.ts` | 新增 | 本任务 | 集中维护已放行 6 个号码的友好标签（厂家名 / 联系人 / 手机直拨·总机·400）及默认 `buyer_facts` 动态键值提取 |
| existing | `web/lib/inquiry-v2/prompt-preview.ts` | 修改 | 本任务 | 移除工作站开场白硬编码兜底，改由当前模板 `prompt_config.opening_template` 驱动 |
| existing | `web/lib/inquiry-v2/rehearsal.ts` | 修改 | 本任务 | 保持现有导出兼容，新增 `buildDynamicRehearsalRows(targetFields)` 按任意模板字段动态生成问法与要点 |
| existing | `web/app/consult-v2/phone/page.tsx` | 重构 | 本任务 | 从深色三栏堆叠改为与 `/consult-v2/calls` 风格统一的清爽浅色三步视图（① 模板与字段解析 → ② 拨号与实时通话 → ③ 录音与汇总交付），零硬编码工作站文案，确认字段后解锁拨号 |
| existing | `web/tests/m9c-phone-page.test.mjs` | 更新 | 本任务 | 对齐新三步清爽视图的行为与入口 |
| new-by-this-task | `tests/inquiry/test_plc_intake.py` | 新增 | 本任务 | 通过接口验证 `plc_replacement` 关键词命中与 6 个 `GoalLedger` 目标展开 |
| new-by-this-task | `web/tests/phone-presets.test.mjs` | 新增 | 本任务 | 纯函数验证动态字段与演练参考生成、6 号白名单标签映射 |

## Order of work

1. **后端模板注册与 `profiles` 命令**：改 `intake.py`（注册 `plc_replacement` + `list_profiles()`）、`driver.py`（注册 `profiles` 命令）、新增 `web/app/api/inquiry-v2/profiles/route.ts`。
2. **前端纯逻辑解耦**：新增 `phone-presets.ts`；在 `prompt-preview.ts` 移除工作站硬编码默认值；在 `rehearsal.ts` 新增 `buildDynamicRehearsalRows`。
3. **重构 `/consult-v2/phone` 页面**：统一浅色 `bg-slate-50` + `bg-white` 卡片风格，实现三步 Tab（① 模板与字段解析表 + 勾选确认 → ② 拨号控制 + 实时气泡逐字稿 + Goal 账本实时进度 → ③ 录音播放/下载 + 逐字稿 + 跳转 `/consult-v2/calls` 汇总导出）。
4. **测试与构建验证**：跑通 `tests/inquiry`、`web/tests/*.test.mjs`、`npm run lint`、`npm run build && cp -r .next/static .next/standalone/.next/static`。
5. **推送与部署**：提交推送到 `main`，同步文件到服务器并重新构建重启 `persona-voice-web`（以及校验 `persona-voice-agent`）。

## Risks and mitigations

| 风险 | 影响 | 缓解 | 验证 |
|---|---|---|---|
| `driver.py profiles` 冷启动慢或失败 | 步骤 ① 打开卡顿 | 页面先显示加载态，并在失败时给出清晰重试提示 | `curl /api/inquiry-v2/profiles` 实测 |
| 拨号前取消勾选选问项后，后端 `GoalLedger` 未同步 | 实际问的内容与页面不一致 | 拨号请求直接携带过滤后的 `call_task.target_fields`，不做二次合并 | 确认提交 payload 与 Goal 面板条数一致 |
| 切换模板后浏览器 `localStorage` 旧开场白覆盖新模板 | 新模板仍显示旧开场白 | `loadStoredPromptConfig` 已有指纹校验，切换模板时重置确认态并重新读取 `task.prompt_config` | `m10-prompt-config.test.mjs` 覆盖 |

## Proof
- 验收准备：`execution_ready`（基线 `main@97dc3ba`）。
- Python：`tests/inquiry/test_plc_intake.py` + 全量 `discover -s tests/inquiry`。
- Web：`node --test web/tests/*.test.mjs`、`cd web && npm run lint`、`cd web && npm run build && cp -r .next/static .next/standalone/.next/static`。
- 线上冒烟：验证 `GET /consult-v2/phone` 返回 `200`，登录后验证 `GET /api/inquiry-v2/profiles` 首位为 `plc_replacement`。

## Explicitly out of scope
- DTMF 自动按键转分机。
- 腾讯云 COS 自动上传。
- 飞书多维表格自动同步。
- 删除旧 `workstation_rental*.json` profile。

## Alternatives rejected
- **仅在下拉框里加第二份硬编码 TS 预设** — 会延续「后端改了模板、前端还是旧文案」的脱节问题。
- **保留深色三栏只改文案** — 信息密度过高、体验杂乱，用户已明确要求统一为 `/consult-v2/calls` 的清爽浅色三步视图。
