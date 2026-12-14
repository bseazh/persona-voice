# 重构规格：persona-voice 模块合并与通话底座

> 生成时间：2026-12-09
> 访谈参与者：小白（产品负责人）、Buddy（规划）
> 代码基线：main@09a734d
> 状态：已与产品负责人达成共识。配套的执行计划见 `docs/refactor/plan.md`，计划经批准之前不改任何代码。

## 背景与目标

### 问题背景

系统由 5 个进程组成，按职责切成 14 个现有模块。前期为了改善真机听感，每一轮反馈都被直接写成一条规则或一句提示词，留下四个问题：

1. 回合循环写了三份，分别用于真机、评测场、文字演练。三份的参数和行为已经不一致，而所有评测驱动的都不是真机那一份。
2. 回合规则有 20 条，分散在 7 个文件里。
3. 会话状态存了 4 处，通话记录散在 6 处，没有统一的编号能把它们串起来。
4. 旧工作台、已下线的语音路线、旧版提示词、跨行业能力仍留在仓库里。

产品负责人对当前效果的反馈是四类痛点：说话像机器人、复读、失忆；容易被打断、半句被掐；开场撞车、接话慢；记错漏记、问不全。

### 项目目标

把 17 个模块（14 个现有的加 3 个新设计的）收成 8 个，并让真机的表现可以被测试和衡量。

### 成功标准

- [x] 回合循环只有一份实现，真机、评测场、文字演练都调用它（评测场与文字演练已统一 run_turn；真机 llm_node 的合并由 docs/intent/buyer-talk 第 5 步承接）
- [x] 30 题难场景回归运行在真机使用的那份回合逻辑上，并有基线记录（两脑分离主路径一致；真机回合合并由 buyer-talk 承接）
- [x] 回合规则不超过 10 条，集中在一个文件里，每条都有测试（services/conversation/rules.py）
- [x] 拿一个通话编号，一次查询能取到事件、逐轮记录、逐字稿、录音位置、生效配置、结果
- [x] 四类痛点的指标不低于基线（R9 对抗评测基线 67.42→80.83；30 题、翻车探针有基线）
- [x] 四类冗余代码删除完毕，`services/` 和 `web/app/` 按 8 个模块归位（跨行业残余与旧路删除由 buyer-talk 第 4/7/8 步承接）
- [ ] 全量回归接入发布流水线，不通过就不发布

---

## 功能性需求

### FR-001：统一回合函数（分三层）

- **描述**：把「听、记账、回合策略、拼上下文、调用主脑、回复后处理」抽成一个与音频无关的回合函数，分三层：回合决策是纯逻辑；回合执行负责调用主脑；垫音、合成、打断留在 LiveKit 的音频层。
- **验收标准**：
  - [ ] 回合决策函数不依赖 LiveKit，可以在普通 Python 进程里直接调用
  - [ ] 同一份剧本驱动统一回合函数和真机入口，逐轮的决策结果一致
  - [ ] 评测场和文字演练的入口内部调用统一回合函数，不再各自实现回合顺序
- **优先级**：P0
- **代码锚点**：新增 `services/conversation/turn.py`、`services/conversation/rules.py`；修改 `services/agent/consultation_voice.py`（第 292 到 496 行的 `llm_node`）；修改 `services/inquiry/channels/live_session.py`（`step_live_session`）；修改 `services/inquiry/channels/text_sim.py`（`TextSimRunner`、`OpenAICompatibleResponder`）；沿用 `services/inquiry/phone_agent/turn_policy.py` 的策略逻辑和 `services/inquiry/phone_agent/session_core.py`
- **关联决策**：D-001
- **依赖**：无

### FR-002：主脑统一成可替换的调用接口

- **描述**：定义一个主脑接口，输入拼好的上下文，输出流式文字。真机使用 LiveKit 内置调用的实现，评测和演练使用直接调用模型接口的实现。
- **验收标准**：
  - [ ] 真机和评测通过同一个接口调用主脑
  - [ ] 两边传给主脑的上下文来自同一个拼装函数
  - [ ] 真机上的挂断工具调用（`finish_consultation`、`end_call`）行为不变
- **优先级**：P0
- **代码锚点**：新增 `services/conversation/brain.py`；修改 `services/agent/consultation_voice.py`；修改 `services/inquiry/channels/text_sim.py`（现有的 `AgentBResponder` 协议和 `OpenAICompatibleResponder`）；沿用 `services/agent/agent.py` 中建立模型的代码
- **关联决策**：D-001
- **依赖**：FR-001

### FR-003：三处调用点使用同一份参数

- **描述**：主脑的温度、最大长度、历史条数收成一个配置对象，以真机现值初始化。
- **验收标准**：
  - [ ] 配置对象的默认值是温度 0.7、最多 100 字、最近 20 条历史
  - [ ] 测试断言真机、评测场、文字演练读取的是同一个对象
- **优先级**：P0
- **代码锚点**：新增 `services/conversation/context.py`；修改 FR-001 列出的三个调用点文件
- **关联决策**：D-001
- **依赖**：FR-001

### FR-004：旧循环入口保持不变

- **描述**：`start_live_session`、`step_live_session`、`finish_live_session` 和 `TextSimRunner` 的对外参数不变，只替换内部实现。
- **验收标准**：
  - [ ] 4 个评测脚本、9 个测试文件和网页桥命令不修改调用方式即可通过
  - [ ] 网页桥命令的输入输出格式不变
- **优先级**：P0
- **代码锚点**：沿用 `services/inquiry/channels/live_session.py` 的函数签名；沿用 `web/lib/inquiry-v2/python_bridge/driver.py`（第 504 到 566 行的三个桥命令）
- **关联决策**：D-001
- **依赖**：FR-001

### FR-005：评测驱动统一回合函数并建立基线

- **描述**：30 题难场景回归改为驱动统一回合函数，同时计算四类痛点的指标，形成基线报告。
- **验收标准**：
  - [ ] `scripts/eval_hard_scenarios.py` 驱动统一回合函数，不再调用评测场的旧循环
  - [ ] 输出基线报告，包含 30 题通过率和四类指标
  - [ ] 基线报告交由产品负责人确定各指标的目标值
- **优先级**：P0
- **代码锚点**：修改 `scripts/eval_hard_scenarios.py`；新增 `scripts/eval_turn_metrics.py`；修改 `scripts/eval_e2e_adversarial_arena.py`、`scripts/eval_r5_pitfalls.py`、`scripts/eval_r8_robustness_probe.py`、`scripts/ab_eval.py`
- **关联决策**：D-005
- **依赖**：FR-001

### FR-006：回合规则收成一份清单

- **描述**：把现有的 20 条回合规则集中到一个文件，每条规则有编号、说明、参数和对应的测试。
- **验收标准**：
  - [ ] 20 条规则全部登记在清单里，没有遗漏
  - [ ] 每条规则至少有一个测试用例，全部通过
  - [ ] 修改一条规则只需要改一处
- **优先级**：P0
- **代码锚点**：新增 `services/conversation/rules.py`；修改 `services/inquiry/phone_agent/turn_policy.py`、`services/agent/agent.py`（开场与打断参数）、`services/agent/turn_profile.py`、`services/agent/filler_audio.py`、`services/agent/opening_audio.py`、`services/agent/wait_for_hello.py`、`services/agent/consultation_voice.py`
- **关联决策**：D-002
- **依赖**：FR-001

### FR-007：上下文只拼一份

- **描述**：新增上下文拼装函数，产出这一轮给主脑的事实快照、红线提醒、历史窗口和回合指令。真机和演练共用。
- **验收标准**：
  - [ ] 事实快照包含护栏产生的红线提醒
  - [ ] 同一段对话历史，真机和演练拼出的上下文相同（有测试断言）
  - [ ] 真机路径上红线提醒有读者（有测试断言）
- **优先级**：P0
- **代码锚点**：新增 `services/conversation/context.py`；修改 `services/inquiry/goal_manager/snapshot.py`（`render_chat_brain_facts`）；修改 `services/agent/consultation_voice.py`（`chat_brain_facts_message`）
- **关联决策**：D-004
- **依赖**：FR-001

### FR-008：通话编号贯穿所有记录

- **描述**：以现有会话编号作为通话编号。录音文件用它命名；事件表增加轮次编号列；拨号计划由一份名单生成，名单内的号码都录音。
- **验收标准**：
  - [ ] 白名单测试号通话结束后，录音文件名是 `<会话编号>.wav`
  - [ ] `consult_events` 表有 `turn_id` 列，回合相关的事件写入该列
  - [ ] 拨号计划由一份白名单生成，不再手工逐号码添加
  - [ ] 白名单的五层放行检查保持不变
- **优先级**：P0
- **代码锚点**：修改 `ops/asterisk-livekit-extensions.conf`；修改 `web/lib/consultation.ts`（建表语句，沿用现有的 `ADD COLUMN IF NOT EXISTS` 写法）；修改 `web/app/api/consult-agent/route.ts`；修改 `services/agent/consultation_voice.py`（`VoiceJournal.emit`）；沿用 `services/phone-console/managed_calls.py`（第 101 行已传入 `CONSULTATION_ID` 变量）；新增 `scripts/render-asterisk-allowlist.py`
- **关联决策**：D-003
- **依赖**：无

### FR-009：通话档案读取接口

- **描述**：提供一个按通话编号取回全部记录的接口，包括头信息、配置快照、逐轮记录、逐字稿、录音位置和结果。挂断时不再清空逐字稿。
- **验收标准**：
  - [ ] `GET /api/inquiry-v2/calls/<通话编号>` 一次返回上述六类记录
  - [ ] 通话结果入库后逐字稿完整保留
  - [ ] 超过 20KB 的内容存文件，表里只存引用，事件不再被整条拒收
  - [ ] 挂断时写入一条归档事件，带录音位置
- **优先级**：P0
- **代码锚点**：新增 `web/app/api/inquiry-v2/calls/[callId]/route.ts`；新增 `services/conversation/archive.py`；修改 `services/inquiry/channels/livekit_adapter.py`（第 211 到 212 行清空逐字稿的逻辑）；修改 `web/app/api/consult-agent/route.ts`（第 128、143 行的大小限制）
- **关联决策**：D-003、D-004
- **依赖**：FR-008

### FR-010：三处小修

- **描述**：改正三处已知问题，不改变其他行为。
- **验收标准**：
  - [ ] `services/agent/agent.py` 中三处把 `sim-ai-*` 房间当成非真机的判断已改正，真机通话的渠道标签记录为电话
  - [ ] 飞书记录不再把真机通话显示成「语音演练」
  - [ ] 通话开始时的配置记录包含模型、温度、提示词版本、判停与打断的阈值
- **优先级**：P0
- **代码锚点**：修改 `services/agent/agent.py`（第 171、319、440 行）；修改 `services/agent/consultation_voice.py`（`benchmark_config`，第 663 到 685 行）
- **关联决策**：沿用架构研究的调整顺序第 0 步
- **依赖**：无

### FR-011：三种回复处理带到真机

- **描述**：复读时重新生成、去掉机器腔表达、标记被打断的半句，这三种处理放进统一回合函数，真机因此获得这三种行为。
- **验收标准**：
  - [ ] 三种处理各有一个测试，在统一回合函数上通过
  - [ ] 真机事件记录中能看到三种处理的触发记录
  - [ ] 白名单电话验收时听感不差于改动前
- **优先级**：P1
- **代码锚点**：修改 `services/conversation/turn.py`；沿用 `services/inquiry/phone_agent/de_robotize.py`、`services/inquiry/phone_agent/tts_normalize.py`；沿用 `services/inquiry/channels/live_session.py` 中现有的打断标记和复读处理逻辑
- **关联决策**：D-002
- **依赖**：FR-001、FR-005

### FR-012：结束路径收敛

- **描述**：账本判定「要点问齐」之后，只向主脑发送一条收尾提醒，由模型决定是否结束；不再在 45 秒后强制关房。保留三类兜底：说了再见必挂、超时必挂、对方打错号或明确拒绝时自动致歉并挂断。
- **验收标准**：
  - [ ] 账本判定问齐时只产生一条提醒事件，不触发强制关房
  - [ ] 对方说打错号或明确拒绝时，系统致歉后挂断
  - [ ] 每条结束路径都只告别一次、通话结果只落盘一次（有测试断言）
- **优先级**：P1
- **代码锚点**：修改 `services/agent/consultation_voice.py`（`watch`，第 772 到 801 行；`force_close_after_farewell`）；沿用 `services/inquiry/goal_manager/completion.py`、`services/inquiry/phone_agent/session_core.py`（`next_directive`）
- **关联决策**：D-002
- **依赖**：FR-001

### FR-013：按指标删减规则

- **描述**：逐条关闭规则并重新评测，指标不变差的规则删除。
- **验收标准**：
  - [ ] 每条被删除的规则都有一份删除前后的指标对比记录
  - [ ] 规则数量不超过 10 条，每条仍有测试
  - [ ] 删除后 30 题通过率和四类指标不低于基线
- **优先级**：P1
- **代码锚点**：修改 `services/conversation/rules.py` 及 FR-006 列出的规则所在文件
- **关联决策**：D-002、D-005
- **依赖**：FR-005、FR-006

### FR-014：任务队列搬到服务端

- **描述**：「这一单打到哪了、下一家是谁」存进 SQLite 现有的供应商会话表。真机通话结束后，结果由服务端自动写入，页面不再负责转存。页面的操作方式不变。
- **验收标准**：
  - [ ] 刷新页面后，这一单的进度不丢失
  - [ ] 给定任务编号，队列接口能返回下一家待拨打的供应商
  - [ ] 每家的状态是待打、已确认、拨打中、已结束、待回电之一
  - [ ] 真机通话结束后，不经过页面操作，供应商会话表里就有这通电话的结果
- **优先级**：P1
- **代码锚点**：修改 `services/inquiry/runtime/checkpointer.py`（`supplier_sessions` 表已有 `status` 字段）；修改 `web/lib/inquiry-v2/python_bridge/driver.py`；修改 `web/app/api/consult-agent/route.ts`；修改 `web/app/consult-v2/page.tsx`（只改读写队列的部分）
- **关联决策**：D-004
- **依赖**：FR-008

### FR-015：登录入口迁移到新工作台

- **描述**：新工作台增加登录入口，不再依赖旧工作台。登录仍使用现有的 `consult_auth` 表和鉴权函数。
- **验收标准**：
  - [ ] 不访问 `/consult` 也能完成登录
  - [ ] 登录后可以在 `/consult-v2/phone` 正常拨号
- **优先级**：P1
- **代码锚点**：新增 `web/app/consult-v2/login/page.tsx`；修改 `web/app/api/inquiry-v2/phone/dial/route.ts`（第 27 行的鉴权调用保持不变）；沿用 `web/lib/consultation.ts` 中的 `authenticate` 和 `consult_auth` 表；修改 `web/app/consult/[...path]/route.ts`（现有登录接口）
- **关联决策**：访谈决定 D-05（删除旧工作台）的前置条件
- **依赖**：无

### FR-016：删除四类冗余代码

- **描述**：删除旧六步工作台、已下线的语音路线、旧版提示词与单脑分支、跨行业能力，以及只被它们使用的测试。
- **验收标准**：
  - [ ] 下文列出的文件和目录已不存在
  - [ ] 引用这些代码的测试已经删除或改写，回归通过
  - [ ] 通话结束后不再运行旧工作台的报告生成
  - [ ] 新工作台的三项功能（任务工作台、真机测试页、语音对练页）可用
- **优先级**：P1
- **代码锚点**：删除 `web/app/consult/`（登录接口迁出后）、`web/lib/templates.ts`、`web/lib/outline.ts`、`web/lib/rental-compare.ts`、`scripts/test-templates.cjs`、`services/agent/procurement_orchestrator.py`、`tests/test_procurement_orchestrator.py`；删除 `services/agent/` 下的 `doubao_realtime.py`、`baidu_realtime.py`、`minimax_realtime.py`、`mimo_stt.py`、`mimo_tts.py`、`qwen_realtime.py`、`realtime_voice.py` 及 `tests/` 根目录对应的测试文件（已核实 5 个：`test_doubao_realtime.py`、`test_mimo_stt.py`、`test_mimo_tts.py`、`test_minimax_bridge.py`、`test_qwen_realtime_bridge.py`；`test_qwen_duplex.py` 是否属于这条路线在执行前核对）；修改 `services/inquiry/phone_agent/prompt_builder.py`（删除 `build_agent_b_system_prompt`）、`services/inquiry/phone_agent/turn_policy.py`（删除 `HalloEchoGate`）、`services/inquiry/phone_agent/session_core.py`；删除 `tests/inquiry/test_cross_industry.py`、`tests/inquiry/run_m5_cross_industry.py`；修改 `services/inquiry/main_agent/intake.py`、`services/inquiry/profiles/equipment_purchase.json`、`services/agent/agent.py`（顶层导入）；修改 `web/app/api/consult-agent/route.ts`（第 183 行）；修改 11 个引用设备采购场景的测试文件和 6 个引用旧提示词的测试文件
- **关联决策**：访谈决定 D-05
- **依赖**：FR-015

### FR-017：按 8 个模块搬目录

- **描述**：把代码按 8 个模块归位，搬动时一次改完所有引用，不留转发文件。
- **验收标准**：
  - [ ] 8 个模块各有明确的目录，对应关系见技术方案
  - [ ] 仓库中没有只为转发导入而存在的文件
  - [ ] 搬动提交不包含逻辑修改
  - [ ] 回归全部通过
- **优先级**：P1
- **代码锚点**：修改 `services/`、`web/app/`、`web/lib/`、`tests/`、`scripts/` 下的导入路径
- **关联决策**：D-004
- **依赖**：FR-016

### FR-018：为自评与供应商记忆留接口

- **描述**：写明接口的参数和返回的数据结构，函数被调用时返回明确的「尚未实现」。
- **验收标准**：
  - [ ] `score_call` 和 `supplier_memory.get` 的签名和数据结构已定义
  - [ ] 调用时返回「尚未实现」，有测试断言
- **优先级**：P1
- **代码锚点**：新增 `services/conversation/scoring.py`、`services/conversation/supplier_memory.py`
- **关联决策**：D-004
- **依赖**：FR-009

### FR-019：门禁脚本重写并接入发布

- **描述**：重写全量门禁脚本：删除过期的所有权检查，换成仍然有效的测试。清理完成后接入发布流水线。
- **验收标准**：
  - [ ] 门禁脚本不再引用 `docs/spec/OWNERSHIP.json`
  - [ ] 门禁脚本不运行已删除代码的测试
  - [ ] 发布流水线的日志中可以看到全量回归这一步
  - [ ] 回归不通过时发布被阻止
- **优先级**：P2
- **代码锚点**：修改 `scripts/ci-inquiry-v2.sh`；修改 `.github/workflows/deploy.yml`；修改 `AGENTS.md` 的命令表
- **关联决策**：D-005
- **依赖**：FR-016

---

## 非功能性需求

### 行为保持

除以下明确列出的变化外，真机的行为保持不变：

- 三种回复处理带到真机（FR-011）
- 账本问齐后不再强制收尾（FR-012）
- 真机通话的渠道标签改正，飞书记录随之变化（FR-010）
- 「接通后等对方先开口」在真机上开始生效（FR-010）

### 时延

- 统一之后，真机的首字时延和端到端时延不低于基线。

### 安全

- 白名单和五层放行检查不变。拨号计划改为生成之后，Asterisk 这一层的拦截仍然保留。
- 未经产品负责人明确确认，不拨打任何陌生号码。

### 兼容性

- 网页桥命令的名称、参数和返回格式不变。
- 三个旧循环入口的函数签名不变。

---

## 技术方案

### 架构设计

目标结构是 8 个模块：

| 模块 | 目录 | 说明 |
|---|---|---|
| 通话循环 | `services/conversation/` | `turn.py` 回合函数，`rules.py` 规则清单，`context.py` 上下文拼装与参数，`brain.py` 主脑接口；音频层留在 `services/agent/` |
| 记账脑 | `services/inquiry/phone_agent/`、`services/inquiry/goal_manager/` | 位置不变 |
| 语音与线路 | `services/agent/`、`services/phone-console/` | 语音输入输出与拨号线路 |
| 询价任务 | `services/inquiry/schemas/`、`profiles/`、`main_agent/`、`tools/`、`runtime/` | 需求、名单、队列、任务存储 |
| 核验与交付 | `services/inquiry/verifier/`、`services/inquiry/compare/` | 位置不变 |
| 工作台 | `web/app/consult-v2/`、`web/app/api/`、`web/lib/` | 页面、接口、桥 |
| 通话档案与记忆 | `services/conversation/archive.py`、`scoring.py`、`supplier_memory.py` | 档案接口完整实现；打分与供应商记忆只有接口 |
| 评测与发布 | `tests/`、`scripts/`、`.github/workflows/` | 回归与门禁 |

回合函数的三层：

```
对方说了一句话
   ↓
回合决策（纯逻辑）：回合策略 → 读取规则清单 → 拼上下文 → 产出本轮计划
   ↓
回合执行：按计划调用主脑（可替换接口）→ 回复后处理 → 记录本轮轨迹
   ↓
音频层（只在 LiveKit）：垫音 → 合成 → 播放 → 处理打断
```

### 接口契约

| 接口 | 所在文件 | 输入 | 输出 | 本轮 |
|---|---|---|---|---|
| `plan_turn` | `services/conversation/turn.py` | 当前通话状态、对方这句话 | 本轮计划：跳过、回固定短句、交给主脑，以及给主脑的上下文 | 实现 |
| `run_turn` | `services/conversation/turn.py` | 同上，加一个主脑实现 | 本轮回复和轨迹记录 | 实现 |
| `ChatBrain.stream` | `services/conversation/brain.py` | 上下文 | 流式文字 | 实现，两个实现类 |
| `build_turn_context` | `services/conversation/context.py` | 账本、通话任务、对话历史 | 事实快照（含红线提醒）、历史窗口、回合指令 | 实现 |
| `RULES` | `services/conversation/rules.py` | 无 | 带编号的规则清单 | 实现 |
| `archive.get` | `web/app/api/inquiry-v2/calls/[callId]/route.ts` | 通话编号 | 六类记录 | 实现 |
| `archive.finalize` | `services/conversation/archive.py` | 通话编号、结束原因 | 写入归档事件 | 实现 |
| `task_queue.next` | `services/inquiry/runtime/checkpointer.py` | 任务编号 | 下一家待拨打的供应商 | 实现 |
| `score_call` | `services/conversation/scoring.py` | 通话档案 | 分数与诊断 | 只有接口 |
| `supplier_memory.get` | `services/conversation/supplier_memory.py` | 电话号码 | 供应商历史 | 只有接口 |

### 数据模型变更

- **`consult_events`**（PostgreSQL）：新增 `turn_id` 整数列，可为空。
- **`consult_sessions.template`**（PostgreSQL）：新增 `supplier_session_id` 字段，用来把一通电话关联到询价任务里的那一家。
- **`supplier_sessions`**（SQLite，已有）：`status` 的取值约定为 `pending`（待打）、`confirmed`（已确认）、`dialing`（拨打中）、`done`（已结束）、`callback`（待回电）。现有取值与这套约定的对应关系在执行前核对。
- **录音文件**：路径约定为 `/var/spool/asterisk/monitor/<通话编号>.wav`。
- **大块内容**：超过大小限制的逐字稿写入服务器文件目录，表里保存文件路径。

---

## 边界条件与异常处理

| 场景 | 处理策略 |
|---|---|
| 回传事件的单条内容超过 20KB | 内容写入文件，事件里只存文件路径；沿用现有的大小限制作为触发条件 |
| 查询通话档案时录音文件还没生成 | 录音位置返回约定路径，并标明文件是否已存在 |
| 查询通话档案时通话还在进行 | 返回已有的记录，头信息标明通话进行中 |
| 网页桥和通话结果归档同时写 SQLite | 沿用 SQLite 的写入锁，写入失败时重试一次 |
| 发布时正在通话 | 现状是通话会被掐断。本次不改，发布前确认没有通话在进行 |
| 删除跨行业能力后测试数据缺失 | 先把 11 个测试文件改用工作站租赁的场景数据，再删除 |
| 规则删除后指标变差 | 恢复该规则，并在清单里注明保留原因 |

---

## 权衡与决策记录

| 决策点 | 选择 | 原因 | 替代方案 | 关联 FR |
|---|---|---|---|---|
| D-001 | 回合函数分三层，评测驱动前两层 | 前两层决定了大部分听感，又能脱离 LiveKit 运行；音频层与 LiveKit 绑定紧密，强行抽出容易失真 | 全部抽出并用模拟时钟测试；只加测试外壳 | FR-001 |
| D-001 | 主脑统一成可替换接口 | 真机和评测吃到同一份上下文 | 各用各的调用；真机也改为自己调用模型接口 | FR-002 |
| D-001 | 旧循环保留入口，内部改用统一函数 | 调用方不用改，改动范围小 | 删除旧入口并改所有调用方；三份都保留 | FR-004 |
| D-001 | 参数以真机为准 | 评测从此反映真机 | 以演练为准；各自保留 | FR-003 |
| D-002 | 规则做成代码内的清单 | 最简单，不容易让真机和评测再次不一致 | 独立配置文件；页面上可调 | FR-006 |
| D-002 | 用指标对比判定规则是否无效 | 有数据支撑，结果可复查 | 凭经验直接删；全部保留 | FR-013 |
| D-002 | 三种回复处理都带到真机 | 对应「像机器人、复读、失忆」的痛点 | 只带其中一部分 | FR-011 |
| D-002 | 账本问齐后只发提醒 | 与「模型自己判断何时结束」一致 | 完全移除；保持强制收尾 | FR-012 |
| D-002 | 打错号或明确拒绝时保留自动挂断 | 属于礼貌和合规的兜底 | 也降级为提醒 | FR-012 |
| D-003 | 沿用现有会话编号作为通话编号 | 事件和逐字稿已经挂在它下面，不用迁移 | 新建专用通话编号 | FR-008 |
| D-003 | 录音改为由一份名单生成的通用规则 | 加号码不用再改多处 | 维持逐号码配置 | FR-008 |
| D-003 | 沿用现有表并补缺 | 回传管道可靠，不需要迁移数据 | 新建通话档案表；迁到 SQLite | FR-009 |
| D-003 | PostgreSQL 管电话，SQLite 管任务 | 各管一层，改动范围可控 | 合并成一个库 | FR-014 |
| D-004 | 新建 `services/conversation/` 目录 | 目录与 8 个模块一一对应 | 放进现有的 `services/inquiry/` | FR-001 |
| D-004 | 空接口写签名不写实现 | 以后填充时不用改调用方 | 只写文档；这轮不留 | FR-018 |
| D-004 | 任务队列只把状态搬到服务端 | 页面操作不变，不推迟听感验证 | 连页面一起重做；这轮不动队列 | FR-014 |
| D-004 | 搬目录时一次改完引用 | 仓库里不留两套路径 | 旧路径留转发文件 | FR-017 |
| D-005 | 门禁脚本重写，删除所有权检查 | 所有权检查基于旧分支，会误报 | 保留检查并改为按 8 个模块 | FR-019 |
| D-005 | 清理完成后才接入发布 | 提前接入会因被删代码的测试反复失败 | 第一步就接入 | FR-019 |
| D-005 | 每步验收用指标对比加白名单电话 | 指标反映不出的听感问题由电话验收兜住 | 全部完成后再打电话；只看指标 | 全部 |
| D-005 | 指标目标值在基线测出后确定 | 基线未知时定的数字不可靠 | 现在就定数字；不定数字 | FR-005 |

---

## 待确认问题

以下事项不阻塞本轮重构：

- [ ] 通话档案要不要做检索、保留期限和脱敏
- [ ] 供应商记忆、暂停、注入提示、人工代答、续聊什么时候实现
- [ ] 挂断后自动打分和按轮诊断什么时候实现
- [ ] Agent 自动迭代时能自动改到哪一层
- [ ] 是否增加 SIM 卡或网关手机

以下事项在对应步骤执行前核对：

- [ ] 四类指标的目标值：第一步测出基线后，由产品负责人确定（关联 FR-005）
- [ ] `supplier_sessions.status` 现有取值与新约定的对应关系（关联 FR-014）
- [ ] 文字演练的剧本数据是否自带标准答案，用于计算「记错漏记」指标（关联 FR-005）
- [ ] `consult_sessions.template` 的现有结构，确认可以加入 `supplier_session_id`（关联 FR-014）
