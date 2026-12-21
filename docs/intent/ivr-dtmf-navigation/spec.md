# Spec: 企业总机与 400 热线 DTMF 自动转分机（IVR 按键导航）

需求来源：`docs/intent/ivr-dtmf-navigation/intent.md`
Applied skills: `intent-capture`, `spec-from-intent` · Status: accepted · Date: 2026-12-21

## 先读这里：两分钟评审
- **目标**：让 AI 外呼能够静默识别企业总机 / 400 语音菜单，自动按正确的数字键（单级、多级、拨 `0` 转人工、直拨已知分机号），在真正接通人工后再开口询价；并建立**三级阶梯测试**（零话费本地模拟 IVR → 你的 `13660199577` 听音验证 → 可选 `10086` 运营商穿透）。
- **三个代表场景**：
  1. **400 单/多级菜单（I1）**：接通后听到「技术咨询请按 1，商务询价请按 2…」→ AI **不开口说话**，静默调用 `send_dtmf("2", reason="商务询价")`，进入二级菜单后按 `1`（华南销售），待真人说「喂你好」后再开口确认身份。
  2. **已知分机号直拨（I2）**：任务卡中 `supplier.extension = "8001#"`，听到「请拨分机号码」→ 规则优先直接发送 `8001#`，无需 LLM 猜测。
  3. **死循环与无人工保护（I3）**：连续 2 轮停留在同一菜单、或累计按键达 5 次、或 IVR 阶段超过 45 秒仍未进人工 → 自动挂断并标记 `ivr_no_human`，避免空耗话费。
- **关键技术验证点（已查代码库现状）**：
  - LiveKit Python SDK（`LocalParticipant.publish_dtmf`）与 Asterisk（`livekit-local` / `k60-test` 均已配 `dtmf_mode=rfc4733`）底层均已具备 RFC 4733 通道；
  - 唯独安卓网关 App（`VoiceSipAgent`）是否把 RFC 4733 透传到运营商蜂窝网需在 `13660199577` 实测确认，因此 Spec 预置了**双通道发键开关**（`VOICE_DTMF_MODE=rfc4733|inband`），确保无论网关是否透传 RFC 4733 都能 100% 发出运营商可识别的双音多频按键音。

---

## Problem restated
为解决 400 热线与企业总机按键菜单阻断外呼的问题，本 Spec 在现有两脑分离与统一回合架构上新增轻量 **IVR 静默态 + `send_dtmf` 工具 + 防死循环守卫 + 双通道发键器（RFC4733 / Inband）**，并配套三级验证体系（本地 Asterisk 模拟 IVR、用户手机 `13660199577`、可选 `10086`）。

---

## Requirements

### Must（本期必须满足）
- **R1 · IVR 静默检测与免开口机制**：
  - 识别典型 IVR 菜单语音特征（如 `请按[0-9#*] / 请拨[0-9#*] / 分机号 / 重听请按 / 语音导航 / 转人工请按`）；
  - 当检测到 IVR 菜单时，系统进入 `ivr_navigating` 状态：**禁止输出普通对话语音**（不向机器人喊「喂您好」），仅执行按键并静默等待下一段语音；
  - 一旦后续语音不再是 IVR 菜单（如真人说「喂你好」「请问找哪位」），自动退出 `ivr_navigating` 状态，恢复正常开场确认身份。
- **R2 · 4 类总机场景全覆盖**：
  1. **已知分机号直拨（规则优先）**：`SupplierRef` 新增可选字段 `extension: str | None = None`（仅允许 `[0-9*#]+`）；当配置了 `extension` 且听到「拨分机 / 分机号」时，直接发送该分机号（默认自动补 `#` 若未带且无冲突）；
  2. **单级菜单选键（LLM 工具）**：主脑在 IVR 态下暴露工具 `send_dtmf(digits: str, reason: str)`，按询价目标优先级（**商务/销售/询价/产品咨询 > 人工/总机/查号 `0` > 客服**）选择按键；
  3. **多级连续菜单**：支持最多 3 级连续选键（如按 `2` → 等待新菜单 → 按 `1`），每次按键后重置单轮等待并记录历史按键；
  4. **人工/查号兜底**：菜单中无销售/商务选项但出现「查号请拨 0 / 人工服务请按 0」时，选择 `0`。
- **R3 · 防死循环与挂断守卫（硬上限）**：
  - 合法字符白名单：仅允许 `0-9`、`*`、`#`，单次最多 8 位，超限或非法字符直接拒绝；
  - 单通最多发送 **5 次** DTMF；
  - **同键不连按**：若连续两次准备按完全相同的单键（且中间菜单文本 Jaccard 相似度 > 0.7），直接判定按键未生效/卡死，不再重复按；
  - **超时/死循环挂断**：连续 2 轮停留在同一菜单或处于 `ivr_navigating` 累计超过 **45 秒**未进人工，自动挂断并记录结束原因 `ivr_no_human` 及结构化事件 `voice.dtmf_sent` / `voice.ivr_abort`。
- **R4 · 双通道发键实现（RFC4733 + Inband 兜底）**：
  - 通过环境变量 `VOICE_DTMF_MODE` 控制发键方式（默认 `rfc4733`，可选 `inband` 或 `both`）：
    - `rfc4733`：调用 LiveKit `room.local_participant.publish_dtmf(code=..., digit=...)` 逐位发送，位间间隔 `250ms`；
    - `inband`：按 ITU-T Q.23 标准频率矩阵（16kHz PCM，单键持续 `160ms` + 静音间隔 `120ms`）合成纯正双音多频音频帧，直接通过语音音轨播放给对端（穿透明音频链路，完全不依赖安卓网关是否支持 RFC 4733 SIP 信令转发）。
- **R5 · 三级阶梯测试落地**：
  - **Tier 1（Asterisk 本地模拟 IVR）**：在 Asterisk 增加仅限本地触发的测试分机（如 `9901`），播放模拟中文语音提示（「技术咨询请按 1，商务询价请按 2，查号请拨 0」），按 `2` 后播报「喂您好，这里是模拟销售部，请问找哪位？」验证全自动端到端闭环；
  - **Tier 2（用户手机 `13660199577` 听音实测）**：将 `13660199577` 纳入测试白名单（用户已明确提出用本人手机号测试），由用户接通后口播「技术按 1，商务询价请按 2」，确认听筒清晰听到按键「嘟」声且后续转入人工正常对话；
  - **Tier 3（可选 · `10086` 运营商实测）**：仅在 Tier 2 通过且用户再次明确确认加白 `10086` 后执行，验证真实运营商 IVR 穿透。

### Should（建议同步完成）
- **S1**：在通话时间线事件（`consult_events`）与 `/consult-v2/calls` 逐字稿视图中渲染 `voice.dtmf_sent`（如 `[按键] 2（商务询价）`），便于复盘。
- **S2**：`ops/asterisk-livekit-extensions.conf` 的模拟 IVR 分机独立隔离，不影响任何生产外呼路由。

### Won't（本期明确不做）
- **W1**：不做运营商语音识别菜单的自定义音频训练（沿用现有千问 ASR）。
- **W2**：不做无人值守的批量 400 自动扫号（仍严守 5 层白名单与单次授权拨号）。

---

## Current baseline and delta

| 模块 / 能力 | 现状基线（代码实查证据） | 目标行为（Delta） | 变更类型 |
|---|---|---|---|
| **LiveKit SIP / Asterisk DTMF** | `livekit.rtc.LocalParticipant.publish_dtmf` 存在；`ops/asterisk-livekit-pjsip.conf` 与 `k60-test` 均已配 `dtmf_mode=rfc4733` | 封装统一发键器 `services/agent/dtmf.py`，支持 `rfc4733` 与 `inband`（ITU-T Q.23 音频合成）双模式 | 新增 |
| **回合分流 (`turn_mode.py`)** | 仅有 `respond_only` / `advance_goal`，无 IVR 态 | 扩展识别 IVR 菜单语音（`ivr_menu`），触发静默按键不开口说话，人工接听自动退出 | 调整 |
| **主脑工具 (`consultation_voice.py`)** | 当前仅注册挂断类工具，无 `send_dtmf` | 注册 `send_dtmf(digits, reason)` 工具并受 `IvrNavigator` 守卫（≤5 次、不连按、45s 熔断） | 新增 |
| **供应商契约 (`SupplierRef`)** | 仅有 `supplier_id / name / phone / source_url / notes` | 追加可选 `extension: str | None = None`（向后兼容） | 调整 |
| **测试基础设施** | 无本地模拟 IVR，仅能拨真机 | 新增 Asterisk 本地模拟 IVR 测试分机 + 单元测试 + `13660199577` 真机听音验证 | 新增 |

---

## Design

### 1. IVR 状态机与守卫（`services/conversation/ivr.py`，0ms 纯 Python，真机与单测共用）
- `IvrNavigator` 维护每个通话的 IVR 状态：
  - `active: bool`（是否正处于 IVR 菜单阶段）
  - `started_at: float | None`
  - `press_count: int`（上限 `MAX_PRESSES = 5`）
  - `last_digits: str | None`、`last_menu_text: str`、`stuck_rounds: int`（上限 `MAX_STUCK_ROUNDS = 2`）
  - `known_extension: str | None`（来自 `call_task.supplier.extension`）
- 核心方法：
  - `is_ivr_prompt(text: str) -> bool`：匹配「请按/请拨 + 数字/井号/星号」「分机号」「重听请按」「语音导航」等模式；
  - `rule_digits(text: str) -> tuple[str, str] | None`：若配置了 `known_extension` 且对方提示拨分机号，直接返回 `(known_extension, "known_extension")`；
  - `validate_and_record(digits: str, menu_text: str, now: float) -> tuple[bool, str]`：校验白名单字符 `[0-9*#]{1,8}`、总次数 ≤5、非同键同菜单死循环、未超 45s；不通过返回 `(False, abort_reason)` 触发 `ivr_no_human` 挂断；
  - `on_human_detected()`：当非 IVR 人工短句到达且未触发新菜单时，退出 IVR 态并重置 `opening_delivered` 以便正常开口确认身份。

### 2. 双通道发键器（`services/agent/dtmf.py`）
- `send_dtmf_digits(room, session, digits: str, *, mode: str = "rfc4733")`:
  - `rfc4733`：调用 `await room.local_participant.publish_dtmf(code=_DTMF_CODE[ch], digit=ch)`，每位间隔 `250ms`；
  - `inband`：按标准双音多频表生成 16kHz 16-bit mono PCM（每键 `160ms` 正弦叠加 + `120ms` 静音，幅值 `0.35` 防削波），通过 LiveKit audio source 推流播报；
  - `both`：先发 RFC 4733 再补极短保护间隔，或按环境变量单独切 `inband`（避免双重收键！**默认严禁 `both` 同时触发导致运营商收到 `22`**，仅二选一：`rfc4733` 或 `inband`）。
- 每次发键落盘 `voice.dtmf_sent` 事件（含 `digits`、`reason`、`mode`、`press_count`）。

### 3. 接通开场协调（解决「一接通就对着 IVR 喊喂」）
- 当拨打 400 号码或已知总机（`phone.startswith("400")` 或 `phone.startswith("0")` 或配置了 `extension`）时：
  - 可在任务/环境变量开启 `IVR_LISTEN_WINDOW_S=1.5`（仅对 400/座机生效，**直拨手机保持 `0` 毫秒接通即说**）：接通后先静听 1.5s，若首段语音命中 `is_ivr_prompt` 则静默等待完整菜单播完再按键，彻底避免对着 IVR 欢迎词抢话！

### 4. 三级阶梯验证设计
- **Tier 1（Asterisk 本地模拟 IVR）**：`extensions.conf` 增加 `[persona-mock-ivr]`，通过 `Background()` + `WaitExten(10)` 监听按键 `1/2/0/8001`，命中 `2` 后播放「喂您好，这里是模拟销售部，请问找哪位？」并桥接验证。
- **Tier 2（`13660199577` 真机听音）**：
  - 用户确认后将 `13660199577` 加入 5 层白名单（注意 `.env` 里原本就有 `ALLOWED_DESTINATION_NUMBERS=+8613660199577`）；
  - 第 1 次用 `VOICE_DTMF_MODE=rfc4733` 拨打 `13660199577`，用户口播「技术咨询请按 1，商务询价请按 2」，确认听筒是否听到按键音；
  - 若听筒无声，切 `VOICE_DTMF_MODE=inband` 重测，确认听筒清晰响起标准双音多频「嘟」声并锁定为线上默认值。
- **Tier 3（可选 · `10086`）**：在 Tier 2 锁定有效发键模式并获用户再次确认后，临时加白 `10086` 做一次真实运营商 IVR 菜单穿透测试，测完立即从白名单移除 `10086`。

---

## Policy application

| 政策 / 约定来源 | 结论 | 依据 / 说明 |
|---|---|---|
| `AGENTS.md` §4（白名单与回归红线） | 满足 | Tier 1 零外呼；Tier 2 为用户本人 `13660199577`；Tier 3 `10086` 需二次确认且测完即撤 |
| `AGENTS.md` §5（回合逻辑一份、无切源码测试） | 满足 | `IvrNavigator` 为独立纯 Python 行为模块，无 `ast.parse`/`exec` 测试；不破坏现有 641 条回归 |
| 防止双发键（`2` 变 `22`） | 满足 | 强制 `rfc4733` 与 `inband` 二选一，绝不同时双发 |

## Flagged concerns
- **[硬件链路待实测]** 安卓网关 App（`VoiceSipAgent`）是否把 SIP RFC 4733 转为运营商蜂窝网按键音无法静态确定，必须在 Tier 2（`13660199577`）实测后决定默认采用 `rfc4733` 还是 `inband`。
- **[400/座机首句等待]** 对 `400`/`0xxx` 启用 `1.5s` 静听窗口以防抢话 IVR，但对 `1xx` 手机直拨保持 `0s` 接通即说，两类号码互不影响。

---

## Acceptance criteria
1. **单元测试**：新增 `tests/inquiry/test_ivr_dtmf.py`，覆盖菜单检测、单级/多级选键、已知分机号直拨、非法字符拒绝、5 次上限、同键同菜单死循环熔断、45s 超时 `ivr_no_human`、人工接听退出 IVR 态、以及 ITU-T Q.23 inband 波形生成；全量 `tests/inquiry` 通过。
2. **Tier 1 验收**：Asterisk 本地模拟 IVR 自动按 `2` 穿透并在模拟销售开口后进入正常身份确认。
3. **Tier 2 验收（`13660199577`）**：用户接听后口播「技术按 1，商务询价请按 2」，听筒清晰听到对应按键音，AI 不对着菜单抢话，用户切换扮演销售后 AI 正常确认身份并询价。
4. **Tier 3 验收（可选 `10086`）**：真实穿透至少 1 级中国移动 IVR 菜单，记录 `voice.dtmf_sent` 与录音，测完清理临时白名单。

## Open questions
- 无阻塞性未决问题（`10086` 是否纳入 Tier 3 可在 Tier 2 通过后再拍板）。
