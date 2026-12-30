# 核心四步闭环补齐 · 目标范围与验收契约（Core 4-Loop Closure）

> 对应飞书排期与汇报文档：<https://zhihui-ai.feishu.cn/wiki/QMZewn4hQibIV4ktWLfcK9Q7npg>  
> 本文档只明确 **「要做什么、核心契约、预期改动文件树、TDD 测试边界」**，不含具体实施步骤计划。

---

## 1. 一句话目标与边界

在保留现有仓库核心优势（**两脑分离 + `GoalLedger` + 精简系统头 `<=1,200` 字 + 0ms 去机器腔 + 白盒回放 + `SkillEngine` 防呆**）的前提下，补齐从 **「需求解析 → 网页测试 → 真机外呼 → 通后留档」** 的 3 个断点，两周内（11 个工作日，仅周一至周五）打透以下 4 步极简核心闭环：

1. **需求解析 → 生成人设（含变量空值兜底 + 开场白一键 TTS 试听）**
2. **网页端实时测试（文本 `6×6` 对比 + 3 边界按钮 + LiveKit 麦克风实时语音测试 + 坏案例复跑）**
3. **真机流畅外呼（选人设直拨 + 实时监控/一键挂断 + 400/分机 IVR 穿透 + 声学防呆精调）**
4. **通后自动保存完整结果（5 样自动落库 `/consult-v2/calls` + 挂断原因标签/手动一键重拨 + 坏案例一键导出台词本 + CSV/MD 比价表导出）**

### 明确不做清单（本期范围红线）
- 不做 CRM 复杂公海流转与销售漏斗；
- 不做企业微信推送与挂机短信报备；
- 不做多租户权限、计费账单与拖拽式节点画布；
- 不做多路 SIP 高并发扩容（先用现有 Android SIM 网关单路跑通工作站首单质量）。

---

## 2. 已锁定的 4 项核心契约

| # | 契约维度 | 锁定方案 | 强约束与防呆边界 |
|---|---|---|---|
| **1** | **坏案例双模式存储、AI 分诊与自动回归（方案 B）** | **SQLite + Git JSON 双模式 + AI 单通分诊建议 + 人工一键采纳**：在现有 SQLite 中增量建 `eval_scripts` 表（支撑网页增删改查、从通话一键导出、AI 白盒分诊与回归复跑），同时支持下载标准 JSON 落入 `scripts/sim-scripts/` 入 Git | ① JSON 携带轻量 `expectations`（`must_not_hangup_before_turn`、`expected_grade`、`must_extract_fields`），复跑后自动输出 `PASS/FAIL` 与 diff，与 `scripts/sim_call.py --script-file` 100% 兼容；<br>② AI 诊断严格归入 **4 个归因桶**：桶 A（声学/热词/已有 `skill_overrides` 参数）、桶 B（人设 `guidelines` 增改 1 条）、桶 C（记账/理解代码 Bug）、桶 D（通用硬规则）；<br>③ **权限红线**：仅桶 A/B 支持人工点击「一键采纳并重跑回归」（强制过参数钳制、`<=1,200` 字、`_VERBATIM_LINE_RE` 禁死台词守卫，自动留人设版本，老案例退化可一键回滚）；桶 C/D 严禁自动改代码或突破 `len(RULES) <= 10`，只输出缺陷诊断单 |
| **2** | **网页麦克风实时语音测试** | **LiveKit WebRTC 直连真实 Agent Worker**：新增 `/api/inquiry-v2/voice/token` 签发临时房间 Token，网页抽屉直连线上同款 `persona-voice-agent` | 试麦房间前缀固定为 `web-test-*`（不走 SIP 外呼，严格走 `services/agent/room_kind.py` 统一判定，不绕开 `is_real_device_room`），1:1 复刻 2s 起手保护、≤2 字语气词不打断、回复垫词与实时打断；CI 用 mock token 测接口契约 |
| **3** | **真机挂断自动质检与 5 样落库** | **后台异步触发 + 降级保底**：`consultation_voice.py` 挂断收尾钩子异步调用 `evaluate_call_qa` + `score_call` 写入现有通话档案（录音、逐字稿、账本、A-F 质检、挂断原因） | 不阻塞挂断回收；质检模型超时或异常时保留基础档案并标记 `qa_status=pending_retry`，`/consult-v2/calls` 支持一键重试；单条事件 `>20KB` 自动落文件仅回传引用 |
| **4** | **规则三层治理（防架构膨胀）** | ① 硬物理/安全规则进 `services/conversation/rules.py`（`len(RULES) <= 10`，增 1 必删/并 1）<br>② 阈值/开关进 `services/conversation/skill_registry.py` + `profiles/*.json::skill_overrides`（范围钳制）<br>③ 软业务话术进 `profiles/*.json::guidelines` + `conversation_presets` | `_VERBATIM_LINE_RE` 拦截 `>=8` 字死台词；静态系统头严守 `<=1,200` 字；严禁开启 `BackgroundAudioPlayer` |

### 坏案例台词本标准格式约定（示例）
```json
{
  "script_id": "badcase-20261228-workstation-01",
  "source_session_id": "consult-20261228-xxxx",
  "title": "真机复盘：对方只做4090且中途插入嗯嗯",
  "agent_id": "workstation-rental",
  "turns": [
    { "role": "customer", "text": "喂你好哪位", "delay_ms": 400 },
    { "role": "customer", "text": "嗯嗯", "delay_ms": 200 },
    { "role": "customer", "text": "我们不做4070，只做4090，一台一个月两千八", "delay_ms": 600 }
  ],
  "expectations": {
    "must_not_hangup_before_turn": 3,
    "expected_grade": "A",
    "must_extract_fields": ["gpu_model", "monthly_price"]
  }
}
```

---

## 3. 预期改动范围（最小增量文件树：4 新增 + 7 修改）

> 遵循 `AGENTS.md` 防膨胀铁律：不新开独立数据库，不复制回合逻辑，增删文件后同步更新 `docs/ARCHITECTURE_INDEX.md` 并重新生成 `docs/current/REPO_MAP.md`。

### 新增文件（4 个）
| 文件路径 | 职责说明 |
|---|---|
| `web/app/api/inquiry-v2/voice/token/route.ts` | 签发 LiveKit `web-test-*` 临时房间 Token，并绑定所选 `agent_id` 配置供网页麦克风直连 Agent Worker |
| `web/app/api/inquiry-v2/eval-scripts/route.ts` | 坏案例 `eval_scripts` 的列表查询、保存、从通话一键导出、JSON 文件下载、单条/批量回归，以及方案 B 的 `diagnose`（AI 白盒分诊）与 `apply`（桶 A/B 人工采纳、版本留痕与回滚） |
| `web/components/consult-v2/LiveVoiceTestDrawer.tsx` | 网页麦克风 WebRTC 实时语音测试抽屉（麦克风状态/波形、实时双语逐字稿、首字延迟指标、一键挂断） |
| `services/conversation/eval_script_store.py` | 复用现有 SQLite 连接管理 `eval_scripts` 表 CRUD、台词本提取、`expectations` 自动判分器，以及方案 B 的 AI 白盒 4 桶分诊器、桶 A/B 守卫校验（参数钳制/`<=1,200` 字/禁死台词）、人设版本回滚与退化检测 |

### 修改文件（7 个）
| 文件路径 | 预期改造内容 |
|---|---|
| `services/task/runtime/checkpointer.py` | 在现有 SQLite schema 中增量新增 `eval_scripts` 表（不新开存储位置） |
| `services/agent/consultation_voice.py` | 挂断收尾异步触发 `evaluate_call_qa` + `score_call` 落库（含超时降级与 `>20KB` 落文件存引用）；透传 `agent_id` 热词至 STT；支持 `web-test-*` 试麦房间 |
| `web/app/api/inquiry-v2/phone/dial/route.ts` | 支持直接传 `agent_id`，经 `AgentStore.compile_agent_to_call_spec` 编译人设/开场白/热词/技能参数后发起真机外呼 |
| `web/lib/inquiry-v2/python_bridge/driver.py` | 新增 `eval_scripts` CRUD / 坏案例导出 / 回归 / `diagnose`（AI 分诊）/ `apply`（采纳与回滚）子命令，以及开场白 `tts_preview`（含空变量兜底）子命令 |
| `web/app/consult-v2/agents/[agentId]/page.tsx` | 接入「开场白一键试听」、右侧「麦克风实时语音测试」入口、以及坏案例一键导入复跑与「AI 诊断分诊卡 → 一键采纳/回滚」面板 |
| `web/app/consult-v2/phone/page.tsx` | 支持选人设直接拨号 + 通话中精简实时逐字稿监控 + 一键紧急挂断 + 挂断原因标签 + 一键手动重拨 |
| `web/app/consult-v2/calls/page.tsx` | 展示通后 5 样完整档案（录音/逐字稿/账本/质检 A-F/挂断原因）+ 质检失败「重新质检」按钮 +「一键转为坏案例台词本」按钮 + CSV/MD 比价导出 |

---

## 4. TDD 测试边界清单（按 `AGENTS.md` 目录落位）

> 严格执行 RED → GREEN → REFACTOR，所有测试一律通过接口验证行为，禁止切源码式断言（`scripts/check_repo.py test-hygiene` 必须通过）。

| 测试文件与目录 | 必须锁定的验收边界 |
|---|---|
| `tests/inquiry/test_eval_script_store.py` | ① `eval_scripts` 建表与增删改查；<br>② 从真实/模拟通话记录一键生成含 `expectations` 的台词本；<br>③ 自动判分器校验：提前挂断、评级不符、漏采关键字段均准确判 `FAIL` 并返回 diff，全满足判 `PASS`；<br>④ 导出的 JSON 结构与 `scripts/sim_call.py --script-file` 100% 兼容；<br>⑤ **方案 B 守卫校验**：桶 A/B 建议采纳前必过参数钳制、`<=1,200` 字与 `_VERBATIM_LINE_RE` 禁死台词检查，违规建议硬拒绝；<br>⑥ **方案 B 权限隔离**：桶 C（代码 Bug）/ 桶 D（通用硬规则）调用 `apply` 时必须硬拒绝，仅允许输出缺陷诊断单；<br>⑦ **方案 B 退化回滚**：采纳后自动重跑坏案例库，若历史案例从 `PASS → FAIL` 退化，准确标红检出并支持按版本号一键回滚 |
| `tests/test_voice_post_call_qa.py` | ① `consultation_voice.py` 挂断后异步触发 `evaluate_call_qa` + `score_call` 并写入现有事件流；<br>② 质检超时或模型抛错时不阻塞挂断回收，降级保留基础档案并标记 `qa_status=pending_retry`；<br>③ 单条事件超 20KB 自动落文件仅传引用；<br>④ `agent_id` 热词透传生效，且 `web-test-*` 试麦房间不触发 SIP 外呼 |
| `web/lib/inquiry-v2/python_bridge/tests/test_eval_and_preview_bridge.py` | ① `driver.py` 坏案例 CRUD / 导出 / 复跑 / `diagnose` / `apply` / `rollback` 子命令的入参与 JSON 返回契约；<br>② 开场白 `tts_preview` 遇到空变量（如 `{{company}}`、`{{contact_name}}` 为空）自动平滑兜底，绝不把 `{{...}}` 占位符送入 TTS |
| `web/tests/voice-token-and-eval-routes.test.mjs` | ① `/api/inquiry-v2/voice/token` 参数校验与 `web-test-*` 房间 Token 签发契约（CI 用 mock LiveKit 签名）；<br>② `/api/inquiry-v2/eval-scripts` GET/POST/导出/JSON 下载以及 `diagnose` / `apply`（含拒绝桶 C/D 返回 400）状态码与字段校验；<br>③ `/api/inquiry-v2/phone/dial` 传 `agent_id` 编排参数校验（单测层严禁触发真实拨号） |

---

## 5. 全量验收门禁（合并与发布前必过）

- Python 全量回归：`.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`
- Python 桥测试：`.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q`
- 网页接口与单测：`node --test web/tests/*.test.mjs`
- 网页 Lint & 构建同步：`cd web && npm run lint && npm run build && cp -r .next/static .next/standalone/.next/static`
- 仓库三项卫生：`check_repo.py test-hygiene`、`check_repo.py map --check`、`check-doc-paths.py`
- 真机自测红线：仅使用白名单测试号 `19221659824` 或经审批的试呼名单；未确认前绝不拨打陌生外部号码。
