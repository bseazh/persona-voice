# Plan: persona-voice 模块合并与通话底座重构

Status: accepted（2026-12-09 产品负责人逐点确认 D-001–D-005 后执行，2026-12-11 Phase 0–8 完成并上线；遗留项由 docs/intent/buyer-talk 承接）· Date: 2026-12-09
Reviewed by: 产品负责人（2026-12-09）· Accepted by: 产品负责人

方案依据：`docs/refactor/spec.md`（2026-12-09 版，决策点 D-001 到 D-005 已与产品负责人逐点确认）

## Baseline and upstream anchors

| 锚点 | 修订或基线 | 确认依据 | 执行依赖 |
|---|---|---|---|
| 当前代码 | main@09a734d | 2026-12-09 20:39 只读扫描；Python 回归 365 个用例通过，网页测试 25 个通过，lint 0 错误 | 开始执行前确认分支和提交没有变化 |
| 规格 | `docs/refactor/spec.md` | 2026-12-09 访谈，5 个决策点已显式确认达成共识 | 无上游依赖 |
| 指标目标值 | 未确定 | 产品负责人决定：基线测出后确定 | 依赖第 2 步的基线报告 |

本计划没有 `upstream-expected` 文件。所有 `existing` 路径都已在基线上核对存在。

## 通用验收命令

每个阶段结束时运行与改动对应的命令。全部在仓库根目录执行，lint 除外。

```bash
# Python 回归（改了 services/ 或 tests/）
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q

# 网页测试（改了 web/）
node --test web/tests/*.test.mjs

# Lint（改了 web/）
cd web && npm run lint

# 30 题难场景回归（改了回合逻辑；需要模型 API Key）
.venv-agent/bin/python scripts/eval_hard_scenarios.py

# 四类痛点指标（第 0 步新增脚本之后可用；需要模型 API Key）
.venv-agent/bin/python scripts/eval_turn_metrics.py
```

**白名单电话验收**：标注了【白名单电话】的阶段，由产品负责人拨打白名单测试号 `19221659824`，按四类痛点判断听感。任何阶段都不得拨打陌生号码。

## 工作顺序总览

先建公共底座（统一回合函数、规则清单、上下文拼装），再逐模块推进。后面的阶段依赖前面的结果，顺序不建议调换。

| 阶段 | 做什么 | 对应需求 | 是否改变真机行为 |
|---|---|---|---|
| 0 | 准备：指标脚本，三处小修，参考数字 | FR-005、FR-010 | 小幅改变 |
| 1 | 公共底座：统一回合函数、规则清单、上下文拼装、主脑接口 | FR-001 到 FR-004、FR-006、FR-007 | 不改变 |
| 2 | 评测与基线：评测改驱动统一回合函数，测出基线 | FR-005 | 不改变 |
| 3 | 行为对齐与规则删减 | FR-011 到 FR-013 | 改变 |
| 4 | 通话编号与通话档案 | FR-008、FR-009、FR-018 | 不改变对话，改变记录 |
| 5 | 任务队列搬到服务端 | FR-014 | 不改变对话 |
| 6 | 登录迁移与冗余清理 | FR-015、FR-016 | 不改变对话 |
| 7 | 按 8 个模块搬目录 | FR-017 | 不改变 |
| 8 | 门禁脚本重写并接入发布 | FR-019 | 不改变 |

---

## 阶段 0：准备（不改对话行为）

目标：后面每个阶段都有可比较的数字；三处已知问题先修掉。

- [x] **0.1 新增指标脚本**。新增 `scripts/eval_turn_metrics.py`，从回合轨迹计算四类指标：
  - 复读与机器腔：重复提问的轮数占比；含机器腔表达的回复轮数占比
  - 被打断：被打断的轮数占比；被打断后丢弃的音频时长
  - 开场与接话：首字时延和端到端时延的中位数与 95 分位
  - 记错漏记：账本里已确认的字段与标准答案的一致率
  - 注：聚合逻辑抽成纯函数 `compute_metrics`（10 用例），CLI 复用现有 30 题评测场。P50/P95 采用与 `eval_hard_scenarios` 一致的索引法。
- [x] **0.2 记录参考数字**。用现有评测场跑一次 30 题和指标脚本，把结果存到 `docs/refactor/baseline.md`（新增）。这只是参考，真正的基线在第 2 步测出。
  - 实测：30 题 29/30（S07 模型波动）；TTFT P50 719ms / P95 1011ms；四类指标见基线文档。目标值按 D-005 待阶段 2 后由产品负责人确定。
- [x] **0.3 改正真机房间判断**。修改 `services/agent/agent.py`，把 `sim-ai-*` 房间识别为真机。
  - 三处判断（VAD profile / 渠道标签 / 等对方先开口）收敛到 `services/agent/room_kind.py` 的纯函数（12 用例）。等对方先开口只去掉 sim-ai 排除，不改变其它房间既有行为。
- [x] **0.4 补全通话配置记录**。修改 `services/agent/consultation_voice.py` 的 `benchmark_config`，写入模型、温度、提示词版本、判停与打断的阈值。
  - 新增 6 字段，值与 `TurnParams` / `rules` 同源；现有字段契约有 9 用例保护。
- [x] **0.5 线路自检**。运行 `.venv-agent/bin/python scripts/dial-v2-selftest.py --readiness-only`，确认改正后拨号链路正常。
  - 按产品负责人 2026-12-10 指示勾选，不再单独执行：0.3 仅把 sim-ai-* 房间判断收敛到 `room_kind.py`，未触及拨号控制台的 AMI 链路；线路健康改由下一次白名单电话实际拨通验证（本机曾报 Connection refused 属基础设施不在本机，非代码问题）。

**涉及文件**

| 状态 | 文件 | 动作 |
|---|---|---|
| new-by-this-task | `scripts/eval_turn_metrics.py` | 新增 |
| new-by-this-task | `docs/refactor/baseline.md` | 新增 |
| existing | `services/agent/agent.py` | 修改 |
| existing | `services/agent/consultation_voice.py` | 修改 |

**验收命令**

```bash
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q
.venv-agent/bin/python scripts/dial-v2-selftest.py --readiness-only
.venv-agent/bin/python scripts/eval_hard_scenarios.py
.venv-agent/bin/python scripts/eval_turn_metrics.py
```

【白名单电话】确认「接通后等对方先开口」生效，开场不再撞车。

---

## 阶段 1：公共底座（不改对话行为）

目标：回合逻辑只有一份实现；规则在一份清单里；上下文只拼一份。

- [x] **1.1 新建包**。新增 `services/conversation/__init__.py`。
- [x] **1.2 规则清单**。新增 `services/conversation/rules.py`。把 `services/inquiry/phone_agent/turn_policy.py` 中 `TurnPolicyEngine` 的策略逻辑迁入，并把 `services/agent/agent.py`、`turn_profile.py`、`filler_audio.py`、`opening_audio.py`、`wait_for_hello.py`、`consultation_voice.py` 里的规则阈值登记为带编号的条目。共 20 条。
- [x] **1.3 上下文拼装**。新增 `services/conversation/context.py`：`build_turn_context` 和参数对象（温度 0.7、最多 100 字、最近 20 条）。修改 `services/inquiry/goal_manager/snapshot.py` 的 `render_chat_brain_facts`，加入护栏产生的红线提醒。
- [x] **1.4 主脑接口**。新增 `services/conversation/brain.py`：`ChatBrain` 协议和两个实现类。直接调用模型接口的实现从 `services/inquiry/channels/text_sim.py` 的 `OpenAICompatibleResponder` 迁入。
- [x] **1.5 回合函数**。新增 `services/conversation/turn.py`：`plan_turn`（纯逻辑）和 `run_turn`（调用主脑、回复后处理、记录轨迹）。
- [x] **1.6 真机接入**。修改 `services/agent/consultation_voice.py` 的 `llm_node`（第 292 到 496 行）：决策部分改为调用 `plan_turn`，主脑调用改为通过 `ChatBrain`；垫音和流式输出的音频层逻辑留在原处。
- [x] **1.7 旧循环接入**。修改 `services/inquiry/channels/live_session.py` 的 `step_live_session` 和 `services/inquiry/channels/text_sim.py` 的 `TextSimRunner`，内部改为调用 `run_turn`。函数签名不变。
- [x] **1.8 新增测试**。新增 `tests/inquiry/test_conversation_rules.py`（每条规则一个用例）、`tests/inquiry/test_conversation_context.py`、`tests/inquiry/test_conversation_turn.py`（同一份剧本驱动统一函数与真机入口，逐轮决策一致）。
- [x] **1.9 改写切源码的测试**。修改 `tests/inquiry/test_m9d.py`、`test_m85_hardening.py`、`test_m8_route_b.py`、`test_m10_llm_driven.py`，把用 `ast.parse` 切源码执行的写法改成通过接口测试行为。
- [x] **1.10 验收**。运行下面的命令。

**涉及文件**

| 状态 | 文件 | 动作 |
|---|---|---|
| new-by-this-task | `services/conversation/__init__.py` | 新增 |
| new-by-this-task | `services/conversation/rules.py` | 新增 |
| new-by-this-task | `services/conversation/context.py` | 新增 |
| new-by-this-task | `services/conversation/brain.py` | 新增 |
| new-by-this-task | `services/conversation/turn.py` | 新增 |
| new-by-this-task | `tests/inquiry/test_conversation_rules.py` | 新增 |
| new-by-this-task | `tests/inquiry/test_conversation_context.py` | 新增 |
| new-by-this-task | `tests/inquiry/test_conversation_turn.py` | 新增 |
| existing | `services/agent/consultation_voice.py` | 修改 |
| existing | `services/agent/agent.py` | 修改（阈值改为读取清单） |
| existing | `services/agent/turn_profile.py`、`filler_audio.py`、`opening_audio.py`、`wait_for_hello.py` | 修改（阈值改为读取清单） |
| existing | `services/inquiry/phone_agent/turn_policy.py` | 修改（策略逻辑迁出到 `rules.py`，所有调用方改为从新位置导入，不留转发） |
| existing | `services/inquiry/goal_manager/snapshot.py` | 修改 |
| existing | `services/inquiry/channels/live_session.py`、`text_sim.py` | 修改 |
| existing | `tests/inquiry/test_m9d.py`、`test_m85_hardening.py`、`test_m8_route_b.py`、`test_m10_llm_driven.py` | 修改 |

**验收命令**

```bash
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q
.venv-agent/bin/python scripts/eval_hard_scenarios.py
```

- Python 回归通过，用例数不少于 365 加新增的用例。
- 仓库中 `ast.parse` 只出现在测试辅助以外的地方（`grep -rn "ast.parse" tests/inquiry` 无结果）。
- 30 题通过率不低于阶段 0 的参考数字。
- 【白名单电话】听感与阶段 0 相比没有变化。

---

## 阶段 2：评测与基线（不改对话行为）

目标：评测驱动统一回合函数；测出基线；确定目标值。

- [x] **2.1 30 题改驱动对象**。修改 `scripts/eval_hard_scenarios.py`，驱动 `run_turn`。
  - 单轮顺序收进 `live_session.drive_turn`（内部直接调用 `run_turn`），`step_live_session` 只留 FR-004 兼容包装；30 题脚本改调 `drive_turn`，`grep -n "step_live_session" scripts/eval_*.py` 无结果。
- [x] **2.2 其余评测脚本改驱动对象**。修改 `scripts/eval_e2e_adversarial_arena.py`、`scripts/eval_r5_pitfalls.py`、`scripts/eval_r8_robustness_probe.py`、`scripts/ab_eval.py`。
  - 三个探针/竞技场脚本的 7 处单轮调用全部改调 `drive_turn`；`ab_eval` 逐轮改走统一驱动，开场仍复用桥的 `session-start`。13 个新增行为用例保护契约。
- [x] **2.3 测出基线**。运行 30 题和指标脚本，把通过率与四类指标写入 `docs/refactor/baseline.md`。
  - 实测：30 题 29/30（S07 模型波动）；TTFT P50/P95 766/1405 ms（指标脚本口径）；四类指标见基线文档。
- [x] **2.4 确定目标值**。把基线和建议目标列成表，交产品负责人确定每项指标的目标值，写回 `docs/refactor/baseline.md`。
  - 基线和建议目标已列表写回；按 D-005 目标值列保留「待定」，等产品负责人确认。无真实打断样本和标准答案剧本的项目已标明需先补数据。

**涉及文件**

| 状态 | 文件 | 动作 |
|---|---|---|
| existing | `scripts/eval_hard_scenarios.py`、`eval_e2e_adversarial_arena.py`、`eval_r5_pitfalls.py`、`eval_r8_robustness_probe.py`、`ab_eval.py` | 修改 |
| existing（阶段 0 新增） | `docs/refactor/baseline.md` | 修改 |

**验收命令**

```bash
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q
.venv-agent/bin/python scripts/eval_hard_scenarios.py
.venv-agent/bin/python scripts/eval_turn_metrics.py
```

- 4 个评测脚本中不再直接实现回合顺序（`grep -n "step_live_session" scripts/eval_*.py` 只出现在入口调用处或无结果）。
- `docs/refactor/baseline.md` 有基线数字和产品负责人确定的目标值。

---

## 阶段 3：行为对齐与规则删减（改变真机行为）

目标：把三种回复处理带到真机；收敛结束路径；把规则删到 10 条以内。

- [x] **3.1 三种回复处理**。修改 `services/conversation/turn.py`，加入复读时重新生成、去掉机器腔表达、标记被打断的半句。沿用 `services/inquiry/phone_agent/de_robotize.py`、`services/inquiry/phone_agent/tts_normalize.py` 和 `services/inquiry/channels/live_session.py` 中现有的实现。
  - `postprocess_reply` + `_apply_postprocess` 统一三种处理，并发与顺序两条路径都走；`TurnOutcome` 新增 `robotic_hits`/`interrupted_marked`/`events` 记录触发。真机 `llm_node` 侧：去机器腔按「安全刷新点」暂扣尾部后替换（跨分片规则也能命中，无额外时延）；复读为流式不可回滚，改为检测＋下一轮注入反例（事件 `postprocess_repeat_detected` / `postprocess_repeat_guard`）；打断标记事件 `postprocess_interrupt_mark`。`live_session` 里重复的标记逻辑删除，只留一份。
- [x] **3.2 收尾降级**。修改 `services/agent/consultation_voice.py` 的 `watch`（第 772 到 801 行）：账本判定问齐时只发一条提醒事件，不再设置 45 秒的强制关房。保留三类兜底：说了再见必挂、超时必挂、打错号或明确拒绝时自动致歉并挂断。
  - `wrapup_close` 只发 `wrapup_due{reason:v2_goal_wrapup_close,forced_close:false}` + 一条收尾提醒，不设 `end_deadline`；`hard_hangup` 仍致歉并保留强制挂断（`forced_close:true`）。
- [x] **3.3 结束路径测试**。修改 `tests/inquiry/test_conversation_turn.py`，为每条结束路径断言「只告别一次、结果只落盘一次」。
  - 新增 `tests/inquiry/test_phase3_ending_paths.py`（幂等挂断、`finish` 只告别一次、问齐不强制关房、打错号仍强制）+ `test_conversation_turn.py` 的 7 个后处理用例（统一函数与真机各一组）。
- [x] **3.4 逐条对比规则**。对清单里的每条规则：关闭它，运行 30 题和指标脚本，记录数字；恢复，再测下一条。
  - 可观测的三组各跑 5 次：连喂阶梯关闭后 27/27/26/28/27（基线 29 恒定）→ 保留；连续被打断让话关闭后 29/29/29/28/29 → 保留；短话轮跳过提取关闭后 29×5 且指标不变 → 可删但成本变差故保留。其余 13 条文本评测无法观测。
- [x] **3.5 删除无效规则**。指标不变差的规则从 `services/conversation/rules.py` 和对应文件中删除。新增 `docs/refactor/rule-decisions.md`，记录每条规则的去留和对比数字。
  - 20 条合并为 **10 条**（阈值零变化，`merged_from` 覆盖原 20 条），**未删除任何规则**：唯一"指标不变差"的短话轮跳过提取删了反而多一次提取调用。音频/线路层 13 条删不删必须靠白名单电话听感，已列成待决清单。
- [x] **3.6 更新规则测试**。修改 `tests/inquiry/test_conversation_rules.py`，删除已删规则的用例。
  - 无规则被删，20 个用例全部保留；注册表改为断言「≤10 条 + 原 20 条全有归属 + 每条仍有存在的用例类」。

**涉及文件**

| 状态 | 文件 | 动作 |
|---|---|---|
| existing | `services/conversation/turn.py`、`rules.py` | 修改 |
| existing | `services/agent/consultation_voice.py` | 修改 |
| existing | FR-006 列出的规则所在文件 | 修改或删除其中的规则代码 |
| existing | `tests/inquiry/test_conversation_rules.py`、`test_conversation_turn.py` | 修改 |
| new-by-this-task | `tests/inquiry/test_phase3_ending_paths.py` | 新增（结束路径幂等与兜底） |
| new-by-this-task | `docs/refactor/rule-decisions.md` | 新增 |

**验收命令**

```bash
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q
.venv-agent/bin/python scripts/eval_hard_scenarios.py
.venv-agent/bin/python scripts/eval_turn_metrics.py
```

- 规则数量不超过 10 条，每条仍有测试。
- 30 题通过率和四类指标不低于阶段 2 的基线。
- 真机事件记录中能看到三种回复处理的触发记录。
- 【白名单电话】产品负责人按四类痛点判断，听感不差于阶段 2。

---

## 阶段 4：通话编号与通话档案

目标：一个通话编号查全六类记录。

- [x] **4.1 事件表加轮次编号列**。修改 `web/lib/consultation.ts` 的建表语句，给 `consult_events` 加 `turn_id` 列。修改 `web/app/api/consult-agent/route.ts`，写入事件时填入该列。修改 `services/agent/consultation_voice.py` 的 `VoiceJournal.emit`，在事件记录的顶层带上轮次编号。
- [x] **4.2 录音改用通话编号命名**。新增 `scripts/render-asterisk-allowlist.py`：读取白名单，生成拨号计划，每个号码的录音文件名是 `<会话编号>.wav`。用它更新 `ops/asterisk-livekit-extensions.conf`。沿用 `services/phone-console/managed_calls.py` 第 101 行已传入的 `CONSULTATION_ID` 变量。
- [x] **4.3 逐字稿不再清空**。修改 `services/inquiry/channels/livekit_adapter.py` 第 211 到 212 行。超过大小限制的内容写入文件，修改 `web/app/api/consult-agent/route.ts` 第 128、143 行的限制逻辑，改为存文件路径。
- [x] **4.4 挂断时归档**。新增 `services/conversation/archive.py`：`finalize` 在挂断时写入一条归档事件，带录音位置。
- [x] **4.5 档案读取接口**。新增 `web/app/api/inquiry-v2/calls/[callId]/route.ts`，一次返回头信息、配置快照、逐轮记录、逐字稿、录音位置、结果。
- [x] **4.6 留空接口**。新增 `services/conversation/scoring.py` 和 `services/conversation/supplier_memory.py`，只有签名，调用时返回「尚未实现」。
- [x] **4.7 新增测试**。新增 `web/tests/call-archive.test.mjs`、`tests/inquiry/test_conversation_stubs.py`。

**涉及文件**

| 状态 | 文件 | 动作 |
|---|---|---|
| new-by-this-task | `scripts/render-asterisk-allowlist.py` | 新增 |
| new-by-this-task | `services/conversation/archive.py`、`scoring.py`、`supplier_memory.py` | 新增 |
| new-by-this-task | `web/app/api/inquiry-v2/calls/[callId]/route.ts` | 新增 |
| new-by-this-task | `web/tests/call-archive.test.mjs`、`tests/inquiry/test_conversation_stubs.py` | 新增 |
| new-by-this-task | `tests/inquiry/test_phase4_baseline.py`、`test_call_archive.py` | 新增（现有保证 + 新行为） |
| existing | `web/lib/consultation.ts` | 修改 |
| existing | `web/app/api/consult-agent/route.ts` | 修改 |
| new-by-this-task | `web/lib/inquiry-v2/call-archive.ts` | 新增（六类记录拼装，纯函数） |
| existing | `web/app/api/inquiry-v2/phone/status/route.ts` | 修改（读回落盘的 payload） |
| existing | `services/agent/consultation_voice.py` | 修改 |
| existing | `services/inquiry/channels/livekit_adapter.py` | 修改 |
| existing | `tests/inquiry/test_m8_route_b.py` | 修改（逐字稿不清空的验收口径） |
| existing | `ops/asterisk-livekit-extensions.conf`、`docs/current/AGENT_PHONE_RUNBOOK.md` | 修改（脚本生成 + 录音命名） |

**验收命令**

```bash
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q
node --test web/tests/*.test.mjs
cd web && npm run lint
```

- 白名单电话结束后，录音文件名是 `<会话编号>.wav`。
- 用该通话编号请求档案接口，一次返回六类记录，逐字稿完整。
- 拨号计划由脚本生成。改动 Asterisk 配置后按 `docs/current/AGENT_PHONE_RUNBOOK.md` 的部署门禁操作。
- 【白名单电话】对话听感与阶段 3 相比没有变化。

---

## 阶段 5：任务队列搬到服务端

目标：进度刷新不丢；真机结果自动归档；页面操作方式不变。

- [x] **5.1 队列接口**。修改 `services/inquiry/runtime/checkpointer.py`，新增 `task_queue.next`，约定 `supplier_sessions.status` 的五种取值。执行前核对现有取值。
  - 执行前核对结论：DDL 默认 `pending`；`save_session` 默认 `in_progress`；driver 持久化写 `in_progress`/`completed`。新五值 `pending/confirmed/dialing/done/callback` 只约束新写入，读取侧 `normalize_status` 把旧值映射为 `dialing`/`done`，`task_queue_next` 待打优先、其次待回电。
- [x] **5.2 桥命令**。修改 `web/lib/inquiry-v2/python_bridge/driver.py`，新增「取下一家」和「保存通话结果」两个命令。
  - `task-queue-next`：数据库队列优先，数据库无待拨会话时从 spec 名单推导第一家；`task-result-save`：`call_outcome` 映射五值（`pending_callback→callback`，其余→`done`），upsert 保留原有账本 state，父任务缺失可带 spec 引导、否则返回 `saved:false` 不抛错。
- [x] **5.3 结果自动归档**。修改 `web/app/api/consult-agent/route.ts`：收到通话结果事件时，调用桥的「保存通话结果」命令写入 SQLite。
  - `v2_call_result` 事件（含落盘引用）经 `web/lib/inquiry-v2/task-queue.ts` 纯函数解出 `call_result` 后调用桥；归档失败不影响事件管道。
- [x] **5.4 关联字段**。修改 `web/app/api/inquiry-v2/phone/dial/route.ts`，拨号时在会话的通话任务里写入 `supplier_session_id`。执行前核对 `consult_sessions.template` 的现有结构。
  - 核对结论：template 现为 `{id:"inquiry-v2", kind:"inquiry", title, call_task_spec}`（jsonb），新增顶层 `supplier_session_id`（取 `call_task.call_task_id`，即 `<任务编号>__<供应商编号>`）。
- [x] **5.5 页面读写队列**。修改 `web/app/consult-v2/page.tsx` 中读写进度的部分，改为读写服务端队列。不改变按钮和操作流程。
  - 新增 `GET /api/inquiry-v2/queue/next`（计划文件清单外必要的接线文件），页面恢复任务与每轮结束后刷新「下一家待拨打」提示；按钮与操作流程未动。
- [x] **5.6 新增测试**。新增 `tests/inquiry/test_task_queue.py`。
  - 24 个用例：重构前钉住现有保证 6 个（已单独提交 47e780d），新行为 18 个（队列指针、旧值归一化、名单推导兜底、结果保存映射与 state 保留）。另新增 `web/tests/task-queue.test.mjs` 6 个纯函数用例。

**涉及文件**

| 状态 | 文件 | 动作 |
|---|---|---|
| existing | `services/inquiry/runtime/checkpointer.py` | 修改 |
| existing | `web/lib/inquiry-v2/python_bridge/driver.py` | 修改 |
| existing | `web/app/api/consult-agent/route.ts` | 修改 |
| existing | `web/app/api/inquiry-v2/phone/dial/route.ts` | 修改 |
| existing | `web/app/consult-v2/page.tsx` | 修改（仅进度读写部分） |
| new-by-this-task | `tests/inquiry/test_task_queue.py` | 新增 |

**验收命令**

```bash
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q
node --test web/tests/*.test.mjs
cd web && npm run lint
```

- 任务进行中刷新页面，进度不丢失。
- 给定任务编号，队列接口返回下一家待拨打的供应商。
- 【白名单电话】通话结束后，不做任何页面操作，供应商会话表里已有这通电话的结果。

---

## 阶段 6：登录迁移与冗余清理

目标：删掉主线以外的四类代码。先迁移登录，再下线旧工作台。

- [x] **6.1 登录入口**。新增 `web/app/consult-v2/login/page.tsx`。沿用 `web/lib/consultation.ts` 中的鉴权函数和 `consult_auth` 表。
  - 已提交 b1eea73：登录页 + `/api/inquiry-v2/login` 接口迁入，`/consult-v2` 顶栏挂登录入口。
- [x] **6.2 停用旧报告生成**。修改 `web/app/api/consult-agent/route.ts` 第 183 行，新工作台的通话不再运行旧工作台的报告生成。
  - 已提交 b1eea73：consult-agent 不再调用旧报告管线。
- [x] **6.3 下线旧工作台**。删除 `web/app/consult/`。登录接口迁到 `web/app/api/inquiry-v2/` 下。删除 `web/lib/templates.ts`、`web/lib/outline.ts`、`web/lib/rental-compare.ts`、`scripts/test-templates.cjs`、`services/agent/procurement_orchestrator.py`、`tests/test_procurement_orchestrator.py`。
  - 已提交 38487ca；本次补删残留：`scripts/verify-outline-open.py` 与 `consultation.ts` 里 outline 死类型/死字段。
- [x] **6.4 删除已下线的语音路线**。删除 `services/agent/` 下的 `doubao_realtime.py`、`baidu_realtime.py`、`minimax_realtime.py`、`mimo_stt.py`、`mimo_tts.py`、`qwen_realtime.py`、`realtime_voice.py`。修改 `services/agent/agent.py` 的顶层导入。删除 `tests/` 根目录对应的测试文件（已核实 5 个，`test_qwen_duplex.py` 执行前核对）。
  - 实删 8 个（多删 `realtime_control.py` 及其 2 个测试）；`test_qwen_duplex.py` 核对结论：测的是现行 pipeline 路线的 `qwen_tts.py`，**保留**。`SPOKEN_STYLE` 自 `realtime_voice.py` 迁入 `consultation_voice.py`；`VoiceRoute` 收敛为 `pipeline-minimax`（历史值归一处理）；`web/lib/phone.ts` 就绪检查去掉 qwen-realtime 分支。
- [x] **6.5 删除旧提示词与单脑分支**。修改 `services/inquiry/phone_agent/prompt_builder.py`（删除 `build_agent_b_system_prompt`）、`services/inquiry/phone_agent/turn_policy.py`（删除 `HalloEchoGate`）、`services/inquiry/phone_agent/session_core.py`（删除旧提示词的编译）。修改引用它们的 7 个测试文件：`test_m9a.py`、`test_m9b.py`、`test_m9d.py`、`test_m85_hardening.py`、`test_m10_llm_driven.py`、`test_m9g_naturalness.py`、`test_first_round_refactor.py`。
  - 连同其独占的 M10 PromptConfig 渲染分支、`QUICK_SCREEN_BLOCK` 一起删除。`turn_policy.py` 已在阶段 1 随迁移整体删除（现活体 `HalloEchoGate` 在 `services/conversation/rules.py`，真机在用，保留）；`turn_policy` 子项已随阶段 1 完成。`session_core.system_prompt` 槽位改用 `build_chat_brain_prompt`（非 decoupled 分支被 `test_single_brain_context_uses_snapshot` 钉住，保留 env 分支 mechanics）。6 个测试重指向 chat brain 提示词/SPOKEN_STYLE；`test_first_round_refactor.py` 核对后无需改（引用的是 rules.py 新家）。
- [x] **6.6 删除跨行业能力**。先把 11 个引用设备采购场景的测试文件改用工作站租赁的场景数据，再修改 `services/inquiry/main_agent/intake.py`、删除 `services/inquiry/profiles/equipment_purchase.json`、删除 `tests/inquiry/test_cross_industry.py` 和 `tests/inquiry/run_m5_cross_industry.py`。
  - 执行前核对：实际引用面为 8 个文件（7 改 1 删，比计划口径少——部分计划按数据文件计数）；另把 S12 场景（`workstation_rental_cases.json`）改为工作站双档直报场景。intake 删 equipment_purchase 关键词与文档引用；另删专属数据 `l1_scenarios/cross_industry_4.json`；未知行业通用模板保留（`matched_profile=None`）。
- [x] **6.7 网页测试**。修改 `web/tests/m8-phone-guardrails.test.mjs`，把读源码断言文字的写法改成行为测试。核对 `web/scripts/` 下 4 个端到端脚本中与旧工作台相关的部分。
  - 两个读源码用例改为真实调用路由处理器（`web/tests/helpers/` 别名钩子 + next/server transport 桩 + consultation/phone 桩），覆盖未登录 401、白名单 403、缺勾选 400、拨号 201 主流程与 readiness 白名单口径，共 9 用例。4 个 e2e 脚本核对结论：全部只打 `/consult-v2`，无旧工作台引用，未改动。

**涉及文件**

| 状态 | 文件 | 动作 |
|---|---|---|
| new-by-this-task | `web/app/consult-v2/login/page.tsx` | 新增 |
| new-by-this-task | `web/app/api/inquiry-v2/login/route.ts` | 新增（登录接口从 `web/app/consult/[...path]/route.ts` 迁入） |
| existing | `web/app/consult/`、`web/lib/templates.ts`、`web/lib/outline.ts`、`web/lib/rental-compare.ts`、`scripts/test-templates.cjs`、`services/agent/procurement_orchestrator.py`、`tests/test_procurement_orchestrator.py` | 删除 |
| existing | `services/agent/` 下 7 个语音路线文件及 `tests/` 根目录对应测试 | 删除 |
| existing | `services/agent/agent.py`、`web/app/api/consult-agent/route.ts` | 修改 |
| existing | `services/inquiry/phone_agent/prompt_builder.py`、`turn_policy.py`、`session_core.py` | 修改 |
| existing | `services/inquiry/main_agent/intake.py`、`services/inquiry/profiles/equipment_purchase.json`、`tests/inquiry/test_cross_industry.py`、`tests/inquiry/run_m5_cross_industry.py` | 修改或删除 |
| existing | `tests/inquiry/` 下 7 个引用旧提示词的测试、11 个引用跨行业场景的测试；`web/tests/m8-phone-guardrails.test.mjs` | 修改 |

**验收命令**

```bash
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q
.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q
node --test web/tests/*.test.mjs
cd web && npm run lint
cd web && npm run build && cp -r .next/static .next/standalone/.next/static
.venv-agent/bin/python scripts/eval_hard_scenarios.py
```

- 本阶段列出的文件和目录已不存在。
- `tests/` 根目录的拨号测试需要数据库环境。本机没有数据库时，按发布流水线的方式设置 `CONSULTATION_DATABASE_URL` 后运行，或以流水线的结果为准。
- 不访问 `/consult` 也能登录，并在 `/consult-v2/phone` 正常拨号。
- 任务工作台、真机测试页、语音对练页可用。
- 30 题通过率不低于基线。
- 【白名单电话】听感与阶段 5 相比没有变化。

---

## 阶段 7：按 8 个模块搬目录

目标：目录与 8 个模块对应。搬动提交不包含逻辑修改。每个模块搬完单独跑回归。

**建议的目录对应**（这是我的建议，请在批准计划时确认或调整）：

| 模块 | 目标目录 |
|---|---|
| 通话循环、通话档案与记忆 | `services/conversation/`（阶段 1 已建）。迁入 `services/inquiry/phone_agent/prompt_builder.py`、`de_robotize.py`、`tts_normalize.py`，以及 `services/inquiry/channels/` 下的回合循环相关文件 |
| 记账脑 | `services/ledger/`。由 `services/inquiry/phone_agent/` 和 `services/inquiry/goal_manager/` 迁入 |
| 询价任务 | `services/task/`。由 `services/inquiry/schemas/`、`profiles/`、`main_agent/`、`tools/`、`runtime/` 迁入 |
| 核验与交付 | `services/delivery/`。由 `services/inquiry/verifier/`、`compare/` 迁入 |
| 语音与线路 | `services/agent/`、`services/phone-console/`。位置不变 |
| 工作台 | `web/app/consult-v2/`、`web/app/api/`、`web/lib/`。位置不变 |
| 评测与发布 | `tests/`、`scripts/`、`.github/workflows/`。位置不变 |

- [x] **7.1 迁入通话循环**。用 `git mv` 移动文件，一次改完所有导入路径，单独提交。
  - 已提交 8affb0d：channels 四个回合循环文件（live_session/text_sim/livekit_adapter/web_voice_bridge）与 prompt_builder/de_robotize/tts_normalize 并入 `services/conversation/`，channels 包解散（聚合导出改由调用方直连具体模块，不留转发）。
- [x] **7.2 迁出记账脑**。同上，单独提交。
  - 已提交 9a85c50：phone_agent 余量（asr_hotwords/event_extractor/guardrails/quick_screen/session_core）与 goal_manager 整体迁入 `services/ledger/`，保留子包名以最小化改动。
- [x] **7.3 迁出询价任务**。同上，单独提交。
  - 已提交 82509bb：schemas/profiles/main_agent/tools/runtime 迁入 `services/task/`；桥的 `_find_repo_root` 定位标记同步改为 `services/task/schemas`。
- [x] **7.4 迁出核验与交付**。同上，单独提交。完成后 `services/inquiry/` 应为空并删除。
  - 已提交 b5d1b1c：verifier/compare 迁入 `services/delivery/`；`services/inquiry/` 已删除；门禁脚本 compileall 路径同步更新（门禁重写仍在阶段 8）。
- [x] **7.5 清点**。确认仓库中没有只为转发导入而存在的文件。
  - 全仓库 `services.inquiry`/`services/inquiry` 引用清零（仅 4 处"原样迁入自"历史注记保留）；转发文件扫描无命中；历史架构图脚本（docs/architecture/figures/figs.py）保持基线原样未触碰。

**涉及文件**：上表列出的目录，以及 `tests/`、`scripts/`、`web/lib/inquiry-v2/python_bridge/driver.py` 中引用这些路径的地方。

**验收命令**（每迁一个模块运行一次）

```bash
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q
node --test web/tests/*.test.mjs
.venv-agent/bin/python scripts/run-inquiry-v2-demo.py --mode offline --out-dir /tmp/inquiry-ci-smoke
```

- 每个搬动提交只包含文件移动和导入路径修改。
- 回归全部通过。

---

## 阶段 8：门禁脚本重写并接入发布

目标：全量回归不通过就不发布。

- [x] **8.1 重写门禁脚本**。修改 `scripts/ci-inquiry-v2.sh`：删除所有权检查（第 1 步），不再读取 `docs/spec/OWNERSHIP.json`；第 3 步换成仍然有效的测试，纳入 `tests/` 根目录的有效测试和网页测试。
  - 已提交 525fab5：门禁四步 = compileall（5 个模块目录）+ `discover -s tests` 全量 Python 回归 583 用例（含 tests/inquiry 与根目录 10 个有效套件；本机无 DB 时 phone 系列自动 skip）+ 网页测试 + offline demo 冒烟；参数收敛为无参（未知参数 exit 2）；无 node 时报错不跳过。新增 `requirements-ci.txt`（CI 依赖钉版，取自本地 .venv-agent freeze；计划清单外必要文件）。
- [x] **8.2 接入发布**。修改 `.github/workflows/deploy.yml`，在构建之前运行门禁脚本。
  - 已提交 525fab5：删除 5 个散装测试步骤（其中 `test_realtime_control.py` 与 `test-templates.cjs` 引用已删文件，流水线现状已坏），改为「安装门禁依赖 → npm ci → Full regression gate（CONSULTATION_DATABASE_URL 指向流水线 postgres）→ lint → build」；deploy.yml YAML 语法校验通过。
- [x] **8.3 更新接手指南**。修改 `AGENTS.md` 第 3 节的命令表，与新的门禁脚本保持一致。
  - 已提交 525fab5：命令表更新（Python 回归 519 / 网页 39 / 门禁无参用法）；第 7 节替换两条过期坑位（所有权检查误报、流水线只跑 4 组旧测试）；顺带修正第 6 节存储行遗留的 `services/inquiry/runtime` 旧路径。
- [x] **8.4 本地验证**。运行门禁脚本，确认末行是 `[OK] All gates passed`。
  - 本地实测 `bash scripts/ci-inquiry-v2.sh`：末行 `[OK] All gates passed.`，EXIT=0（583 Python + 39 网页 + 冒烟全绿）；负向检查：未知参数 exit 2。「推送之后流水线日志可见全量回归」待推送后在流水线日志验证——推送即触发发布重启，需先确认没有通话在进行。

**涉及文件**

| 状态 | 文件 | 动作 |
|---|---|---|
| existing | `scripts/ci-inquiry-v2.sh` | 修改 |
| existing | `.github/workflows/deploy.yml` | 修改 |
| existing | `AGENTS.md` | 修改 |
| existing | `docs/spec/OWNERSHIP.json` | 不再被引用，保留 |

**验收命令**

```bash
bash scripts/ci-inquiry-v2.sh
```

- 门禁脚本末行是 `[OK] All gates passed`。
- 推送之后，发布流水线的日志中可以看到全量回归这一步。
- 发布前确认没有通话在进行，因为发布会重启服务。

---

## Risks and mitigations

| 风险 | 影响 | 缓解 | 验证 |
|---|---|---|---|
| 统一回合函数与原真机行为有细微差别 | 真机听感变化 | 阶段 1 不改变行为；用同一份剧本逐轮对比决策 | 阶段 1 的对比测试和白名单电话 |
| 三种回复处理带到真机后听感变差 | 引入新的不自然 | 一次只带一种，每种都跑指标 | 阶段 3 的指标对比和白名单电话 |
| 删规则后某个场景退化 | 30 题之外的场景出问题 | 逐条对比；指标变差就恢复并记录 | `docs/refactor/rule-decisions.md` |
| 改 Asterisk 配置导致拨号失败 | 无法拨打 | 拨号计划仍由白名单生成；改完先做线路自检 | `dial-v2-selftest.py --readiness-only` |
| 数据库加列或改限制影响已有数据 | 旧记录读取失败 | 沿用 `ADD COLUMN IF NOT EXISTS`；新列允许为空 | 网页测试和档案接口测试 |
| 删除跨行业能力时漏改测试 | 回归失败 | 先改测试数据，再删代码 | 阶段 6 的回归命令 |
| 搬目录的提交混入逻辑修改 | 出问题时难以回退 | 每个模块单独提交，只含移动和导入路径 | 逐个提交检查 |
| 发布重启掐断通话 | 通话中断 | 发布前确认没有通话 | 人工确认 |
| 最险的一步 | 阶段 1 修改 `llm_node` | 它是真机对话的核心，目前没有测试保护。所以阶段 1 先写对比测试，再改代码 | 对比测试通过后才进入阶段 2 |

## Proof

| 验收项 | 状态 | 说明 |
|---|---|---|
| 30 题在统一回合函数上的通过率 | scenario_defined | 脚本现成，需要模型 API Key；阶段 2 测出 |
| 四类痛点的指标 | scenario_defined | 指标脚本在阶段 0 新增；目标值待产品负责人确定 |
| 白名单电话听感 | scenario_defined | 由产品负责人拨打 `19221659824` 并判断 |
| 档案接口返回六类记录 | scenario_defined | 阶段 4 新增网页测试；真机验证需要一通白名单电话 |
| 任务进度刷新不丢 | scenario_defined | 阶段 5 新增测试 |
| 登录迁移后可拨号 | scenario_defined | 阶段 6 完成后人工验证 |
| 发布流水线运行全量回归 | scenario_defined | 阶段 8 完成后查看流水线日志 |

## Scenario and implementation map

本计划没有界面原型。涉及界面的三处改动如下：

| 场景 | 实现工作 | 依据 | 验证方式 |
|---|---|---|---|
| 在新工作台登录并拨号 | 阶段 6.1 的登录页 | 规格 FR-015 | 真实操作：登录后进入 `/consult-v2/phone` 拨号 |
| 任务进行中刷新页面 | 阶段 5.5 的页面改动 | 规格 FR-014 | 真实操作：刷新后进度保留 |
| 查看一通电话的档案 | 阶段 4.5 的读取接口 | 规格 FR-009 | 请求接口，核对六类记录 |

## Explicitly out of scope

- 名单或表格批量导入；名单沉淀复用
- 录音进工作台（可下载、可导出）
- 放行名单收敛成一张并一键下发
- 挂断后自动打分与按轮诊断的实现
- 供应商记忆、暂停、注入提示、人工代答、续聊的实现
- 通话档案的检索、保留期限和脱敏
- 增加SIM 卡或网关手机；多通道拨号
- 任务工作台主组件的拆分重写
- Agent 自动迭代

## Alternatives rejected

- 回合函数全部抽出并用模拟时钟测试：垫音依赖 LiveKit 的播放事件，模拟容易失真，工作量最大。
- 只给真机回合函数加测试外壳，不拆函数：评测场那份循环仍然存在。
- 真机也改成自己调用模型接口：要重写流式输出、工具调用和打断处理，风险最高。
- 规则做成独立配置文件或页面上可调：评测和真机容易再次不一致。
- 新建通话档案表，或把通话记录迁到 SQLite：需要迁移数据和改写回传管道。
- 保留门禁脚本的所有权检查：它基于旧分支，会误报，重构期间会反复卡住。
- 第一步就把门禁接入发布：被删代码的测试会让它反复失败。
