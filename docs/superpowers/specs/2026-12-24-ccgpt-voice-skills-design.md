# CCGPT 3.0 借鉴落地设计规格：真机通话体验 P0 + 轻量 Skill 引擎与对话预设

> **日期**：2026-12-24  
> **目标分支**：`feat/ccgpt-voice-skills`（基于 `main@59eb590`）  
> **隔离 Worktree**：`/Users/Apple/Documents/Project/persona-voice-ccgpt-skills`  
> **飞书调研原稿**：https://zhihui-ai.feishu.cn/wiki/GCuRwOZNaiu6hJkelLzcokKtn1H  
> **本文件用途**：为独立夜间执行会话提供 100% 完整上下文（云蝠智能 CCGPT 3.0 底层逆向原理 + 本仓现有底座基线 + 用户已拍板的全部需求边界 + 模块归属与验收标准），新会话可直接据此进入 `/writing-plans` → `/test-driven-development` → `/subagent-driven-development` 执行。

---

## 一、背景与云蝠智能（CCGPT 3.0）逆向核心原理

通过完整调研云蝠智能 217 篇帮助中心文档（《3.0 模型话术教程》）、官网技术页与 2026-12 更新日志、以及真实登录态后台（`agent.ccgpt.net`）只读实测，我们逆向还原出其真机语音智能体最核心的 3 项工程设计：

### 1.1 事件驱动的「技能（Skill）」控制总线
云蝠没有把线路保护、防误打断、小助理识别、暴躁挂断等脏活塞进主 Prompt，而是抽出一层挂在实时语音流上的**事件-动作规则引擎**：
- **3 个挂载点**：
  1. `on_asr`（ASR 文本到达：匹配关键词/词库、字数、说话人角色）
  2. `on_timer`（定时器心跳：无回应秒数、通话时长、交互轮次）
  3. `on_ai_output`（AI 说话结束：检测告别结束语兜底挂断）
- **声明式数据模型**（逆向自 `/llm/skill/binded/{agent_id}`）：
  - `trigger_config`: `{ logic: "AND" | "OR", triggers: [...] }`
  - `match_count`: 命中上限（`-1` 为不限）
  - `action_config`: 按命中次数分步执行（`action_index: 1 / 2 / 3` 对应第 1/2/3 次命中执行不同动作），动作分为线路控制（不可打断 / 跳过本轮 / 播固定句 / 挂断并打标）与对话注入（`携带注意力文本` / `追加提示词`）。
- **核心默认外呼技能**：
  - `对话-过滤语气词`：`客户说话命中 ~250 词语气词库 AND 字数 < 3` → **`不可打断`**（0ms 屏蔽“嗯嗯/好的/对对”导致的误打断）；
  - `挂断-开场白小助理`：**在开场白不可打断期间，底层 ASR 依然并行运行**，命中官方小助理/语音信箱/空号词库 → 立刻中断开场白 + `hangup` + 标 `F级(智能助理)`；
  - `挂断-客户暴躁`：命中辱骂/暴躁/投诉词库 → `hangup` + 标 `E级`；
  - `对话-三次无回应处理`：静音阶梯 1/2/3 次提示并收尾挂断；
  - `挂断-AI判断挂断`：监听 AI 自己说出结束语后自动挂断；
  - `对话-注意力机制`：特定条件下临时注入注意力文本提醒主脑，不污染静态 Prompt。

### 1.2 真机语音管线的延迟账本与防呆参数基准
- **开场白**：预合成缓存 WAV（零首字延迟）+ 头部烤入 **`0.8–1s` 静音停顿**（防运营商接通瞬间吃字/回声）；
- **打断保护**：开场白/结束语默认不可打断；正常对话**每轮 AI 开口前 `2s` 不打断**（防回声与尾音自激）；触发打断时间 `400ms`；配合上面的 `<=2 字语气词不可打断`；
- **判停与垫词协同**：最大停顿 `600~800ms`、ASR 超时等候 `1000ms`；慢轮次播放「回复垫词」并做去重，且**本轮已有技能固定句/前置音时自动跳过垫词**（防叠音）；**VAD 延迟保护**（异步 VAD 超时直接跳过，绝不阻塞实时音频流）。

### 1.3 模块化「对话预设（Conversation Presets）」
- 云蝠把通用的通话风格与准确性要求拆成独立可开关的预设（`口语化语气`、`复述核对`、`职责边界` 等），按场景按需挂载，而不是把所有话术规则硬编码在单个 Python 常量里。

---

## 二、本仓 `persona-voice` 现状基线（避免重复造轮子！）

执行前务必清楚咱们**已经有什么**、**真正缺什么**：

### 2.1 已经具备且必须保留的底座
1. **两脑分离 + `GoalLedger` 目标账本 + 统一 4 槽位上下文**（`services/conversation/context.py`：`TaskBrief / DialogueHistory / SituationCard / LineEvent`）——这是咱们相对云蝠在 B2B 多槽位复杂询价上的核心优势，**严禁破坏**。
2. **开场白预缓存**（`services/agent/opening_audio.py`）：振铃期已后台渲染/读盘缓存。
3. **微垫音音频池 + 句首叹词去重**（`services/agent/filler_audio.py` + `consultation_voice.py::strip_leading_filler`）与超时文字垫音（1.5s）。
4. **LiveKit 基础打断与恢复**（`services/agent/agent.py`：`min_words=2`、`interruption_min=0.65s`、`false_interruption_timeout=1.2s`、`resume_false_interruption=True`、`VOICE_SEMANTIC_EOU` 可选语义判停）。
5. **三端共享回合逻辑与 9 条规则清单**（`services/conversation/rules.py`：`TurnPolicyEngine` + `RULES` 断言 `len(RULES) == 9`，含 R-01..R-20 合并映射；`services/conversation/turn.py`）。
6. **声明式档案配置雏形**（`services/task/schemas/prompt_config.py`：已有 `Guideline`、`PromptPreferences`、`inherit_base_guidelines`、`knowledge_base` 及防整句台词校验 `_VERBATIM_LINE_RE`）。

### 2.2 真正的缺口（本次要补齐的 2 条主线）
1. **真机体验 4 处缺口**：
   - LiveKit `min_words=2` 只能挡 **1 字**口癖，挡不住 **2 字**附和（“嗯嗯/好的/对对/行行/明白”），且缺少每轮 AI 开口 **2s 起手保护**；
   - 开场白开了 `discard_audio_if_uninterruptible=True`，导致开场白播放期间对方音频被扔掉，**无法并行识别手机小助理/语音信箱/空号**；且开场音频头部缺少 `0.8s` 静音前导防吃字；
   - 缺少**分级暴躁/拒接熔断**（强辱骂/投诉/明确打错了无法 0ms 秒挂，普通业务拒绝缺少结构化软引导）；
   - 垫词协同与 VAD 超时保护需要收口（本轮 Skill 已播固定句时跳过垫词，防叠音；VAD 异步超时保护）。
2. **控制层与预设架构缺口**：
   - 当前回合保护逻辑散落在 `rules.py`（3 级连喂）、`silence_watchdog.py`（静音看门狗）、`consultation_voice.py`（告别挂断）三处硬编码 `if/else`；
   - `SPOKEN_STYLE` 仍硬编码在 `services/agent/consultation_voice.py`，未收口为档案可配置的模块化「对话预设」。

---

## 三、用户已拍板的全部需求边界（来自 `/grill-me` 访谈）

1. **范围边界（纯后端 + 档案 JSON 驱动）**：
   - 本次改动聚焦 `services/conversation/`、`services/agent/`、`services/task/schemas/prompt_config.py`、`services/task/profiles/*.json` 及对应测试；
   - **暂不改 `web/` 前端 UI**（保持单一夜间分支高置信度全绿交付）。
2. **开场白小助理拦截 & 防误打断策略**：
   - 开场白音频头部增加 **`0.8s` 静音前导**（可配置，默认 `0.8s`）；
   - 开场白不可打断期间，**并行监听 ASR 文本**，命中手机小助理 / 语音信箱 / 空号停机词库时，**立刻秒挂并打标 `F_assistant`（不播告别语）**；
   - 正常对话增加 **「每轮起手 2s 不打断保护」** + **「`<=2` 字官方语气词表不触发打断」**。
3. **分级暴躁 / 拒接熔断边界**：
   - **0ms 硬熔断（直挂 + 打标）**：强暴躁/辱骂/威胁投诉举报/明确打错了 → 0ms 停止主脑、按需播极短收尾或直接挂断，并标记处置结果 `E_hostile` / `F_wrong_number`；
   - **软引导（绝不误杀 B2B 部分拒绝）**：普通业务拒绝（如“不做租赁”“暂时没兴趣”“不用了”）**不 0ms 直挂**，而是通过 Skill 动作往 **Slot 4 (`LineEvent`)** 注入高优先级注意力文本提醒主脑自然确认并礼貌收尾，严防误杀“我们不做 4070 只做 4090”这类部分拒绝。
4. **夜间交付与安全红线**：
   - 只在独立分支 `feat/ccgpt-voice-skills` 提交并 `git push -u origin feat/ccgpt-voice-skills`；
   - **严禁合并 `main`，严禁触发线上发布，严禁向任何号码发起真机拨号（包括白名单号也不要在夜间无人值守时拨打）**；
   - 夜间验收标准：全量 Python 回归 + 桥测试 + 文档路径/文件地图/测试卫生三项检查 + 离线模拟通话 `sim_call.py` + 30 题难场景（若有 API Key）全绿。

---

## 四、目标架构设计（严格遵守 `AGENTS.md` 铁律）

### 4.1 必须严守的仓库铁律
- **勿增实体**：新能力优先并入职责最贴近的已有模块（`services/conversation/rules.py`、`context.py`、`prompt_builder.py`、`turn.py`、`call_state.py`，`services/agent/agent.py`、`consultation_voice.py`、`opening_audio.py`，`services/task/schemas/prompt_config.py`），不乱建碎文件。
- **提示词 3 点归属**：业务话术与预设只允许留在 `services/task/profiles/*.json`、`services/conversation/prompt_builder.py`、`services/conversation/context.py`（不得在 `rules.py` 之外散落业务话术，且静态系统头整通仍 **`<= 1,200` 字**）。
- **规则清单 `<= 10` 条**：`services/conversation/rules.py` 的 `RULES` 必须合并收口（如将小助理/暴躁熔断并入线路保护规则、将语气词防误打断与起手 2s 保护并入 R-08 端点化与打断门槛），保持 `len(RULES) <= 10` 且不丢原 R-01..R-20 溯源。
- **回合逻辑只写一份**：统一回合函数（`turn.py` / `rules.py`）同时被真机 `llm_node`、`live_session`、`text_sim` 消费，不三处分叉。
- **TDD 与测试卫生**：严格 RED → GREEN → REFACTOR；禁止新增切源码式测试（`scripts/check_repo.py test-hygiene` 必过）；禁止靠改测试预期过关。

### 4.2 Track A：轻量事件-动作 Skill 引擎 + 可配置对话预设

#### A1. 轻量声明式 Skill 引擎（并入 `services/conversation/rules.py`）
在不破坏 `TurnPolicyEngine` 既有对外接口（`evaluate_user_turn`、`TurnDecision`、所有现有单测 100% 兼容）的前提下，将内部规则抽象为声明式结构：
- **核心数据结构（纯 Python、零 LiveKit 依赖）**：
  - `SkillHook = Literal["on_opening_asr", "on_user_asr", "on_barge_in", "on_timer", "on_ai_output"]`
  - `SkillTrigger(kind, params)`：支持 `keyword_group`（引用内置词库：语气词库 / 小助理库 / 强暴躁库 / 明确打错库 / 业务拒绝软引导库）、`max_chars`、`hello_probe`、`thinking_ack`、`opening_not_delivered`、`silence_seconds`、`duration_seconds`、`turn_count`、`ai_farewell`；支持 `logic: "AND" | "OR"` 组合。
  - `SkillAction(kind, params)`：支持 `block_interruption`（不可打断）、`skip_turn`（跳过本轮）、`canned_reply`（播固定句）、`inject_attention`（注入 Slot 4 `LineEvent` 注意力文本）、`hangup`（挂断 + `disposition` 处置标签如 `F_assistant` / `E_hostile` / `F_wrong_number`）、`boost_volume`。
  - `SkillRule(id, name, hook, enabled, priority, match_count, logic, triggers, steps)`：`steps` 为按命中次数（第 1/2/3 次）索引的动作列表。
  - `SkillEngine`：维护 `hit_counts`，提供 `evaluate(hook, event) -> SkillOutcome`，可被 `TurnPolicyEngine` 委托调用，并支持按 `CallTaskSpec.prompt_config.skill_overrides` 覆写开关或阈值。
- **Slot 4 注意力注入（`services/conversation/context.py`）**：
  - 当 Skill 产出 `inject_attention`（例如命中普通业务拒绝软引导）时，写入 `CallState` 的单次消费字段（如 `pending_attention`）并在 `assemble_turn_context` 的 Slot 4 (`LineEvent`) 渲染，用完即清，同步进入白盒快照 `turn_context_snapshot`。

#### A2. 模块化可配置「对话预设」（`prompt_config.py` + `prompt_builder.py` + `profiles/*.json`）
- 在 `PromptConfig`（`services/task/schemas/prompt_config.py`）新增：
  - `conversation_presets: list[Literal["colloquial_short", "confirm_key_facts", "role_boundary", "no_filler_stack"]]`（默认开启 `["colloquial_short", "confirm_key_facts", "role_boundary"]`）
  - `skill_overrides: dict[str, dict[str, Any]]`（允许按场景开关某条 Skill 或微调参数，如 `opening_lead_silence_s`、`barge_in_guard_s`、`assistant_intercept.enabled`）
- 在 `services/conversation/prompt_builder.py` 定义精简口语化的预设片段映射（单条 ≤60 字，确保拼入后整通系统头仍严格 `<= 1,200` 字，且不含整句台词），由 `build_chat_brain_prompt` 统一装配；同时保留 `workstation_rental_dual.json` 和 `plc_replacement.json` 的向后兼容。

### 4.3 Track B：真机通话体验 P0 四件套（挂载到 Skill 引擎与语音管线）

1. **开场白 0.8s 静音前导 + 不可打断期间并行抓小助理**
   - `services/agent/opening_audio.py`：在预合成开场音频头部拼入可配置静音前导（默认 `OPENING_LEAD_SILENCE_S = 0.8` 秒的 16-bit PCM 静音帧，支持 env/profile 设为 `0` 关闭）。
   - `services/agent/agent.py` & `consultation_voice.py`：
     - 开场白播放期间保持 `allow_interruptions=False`，但**不再静默丢弃对方音频流**（通过旁路/ASR 回调监听开场期间识别出的文本，调用 `SkillEngine.evaluate("on_opening_asr", ...)`）；
     - 一旦命中**小助理 / 语音信箱 / 空号停机**词库（如“您好，机主正在忙”“智能助理”“小助理为您代接”“请在滴声后留言”“您拨打的电话已关机/是空号/暂时无法接通”“来电秘书”等），**立即取消开场白播放 handle、跳过告别语、秒挂并记 `call_disposition` 事件 `F_assistant`**。
2. **0ms `<=2` 字语气词防误打断 + 每轮起手 2s 不打断保护**
   - `services/conversation/rules.py`：内置结构化高频附和/语气词库（涵盖 1 字与 2 字常见听讲附和：“嗯/嗯嗯/哦/哦哦/啊/对/对对/好/好的/行/行行/是的/明白/了解/知道/收到/可以/没问题/呃/喂”等，排除实质问句与拒绝词），提供纯函数 `is_non_interrupting_backchannel(text, max_chars=2)` 并注册为 `on_barge_in` Skill。
   - `services/agent/agent.py` & `consultation_voice.py`：
     - 记录每轮 AI 开始播报时间戳 `ai_speech_started_at`；
     - 在起手保护窗内（默认 `BARGE_IN_GUARD_S = 2.0s`），除小助理/强暴躁外忽略低置信度/短语音打断；
     - 当对方说话触发潜在打断且 ASR 文本命中 `on_barge_in` 语气词 Skill（`<=2` 字语气词）时，**不掐断 AI**（若 LiveKit 暂停了播放则触发续播或过滤该次假打断，记入 `turn_policy_decision` 白盒事件）。
3. **分级暴躁 / 拒接熔断**
   - **强暴躁 / 投诉威胁 / 明确打错了**（`on_user_asr` 高优 Skill）：
     - 暴躁/辱骂/威胁报警投诉（如“滚/神经病/有病/骗子/骚扰电话/再打报警/投诉你们”）→ 0ms 直接挂断（不啰嗦），记 `disposition = "E_hostile"`；
     - 明确打错了（如“你打错了/没有这个人/不是这个公司”）→ 播极短歉意句（“不好意思打错了，打扰了”）+ 立即挂断，记 `disposition = "F_wrong_number"`。
   - **普通业务拒绝软引导**（`on_user_asr` 低优软 Skill）：
     - 命中“不做租赁/没兴趣/不需要/不用了”且**不含有条件转折/部分匹配词**（如“只做/但是/不过/4090/4070/有/可以/现货”）时，**不挂断**，往 Slot 4 注入注意力：“对方表达无意向或不做此类业务，先一句简短确认是否完全不涉及，若确认则礼貌告别结束，不要强行推销。”
4. **判停 / 垫词协同调优 + 异步 VAD 保护**
   - 垫词协同：若本轮由 Skill 触发了 `canned_reply` 或已有前置音，自动跳过超时文字垫音与音频微垫音（防止叠音）；
   - 异步 VAD 超时保护（`services/agent/`）：为 VAD 推理/判停增加可配置超时保护（超时降级跳过本次评分、记轻量告警事件，不阻塞音频帧流水线）；
   - 参数统一收归 `services/conversation/rules.py` 与 `CallSettings.from_env()`（回合代码零裸 `os.getenv`）。

---

## 五、强制验证与夜间完成标准（Definition of Done）

所有改动必须严格按 **RED → GREEN → REFACTOR** 执行，并在提交前全部跑通：

1. **Python 日常回归**：
   `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
2. **Python 全量回归**（因改了 `services/agent/`，必跑）：
   `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q`
3. **Python 桥测试**（若涉及 `prompt_config` 透传，必跑）：
   `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q`
4. **仓库卫生三项检查**：
   - `.venv-agent/bin/python scripts/check_repo.py test-hygiene`
   - `.venv-agent/bin/python scripts/check_repo.py map --check`（若有增删文件或 import 变化，先跑 `scripts/check_repo.py map` 重新生成并同步 `docs/ARCHITECTURE_INDEX.md`）
   - `.venv-agent/bin/python scripts/check-doc-paths.py`
5. **离线模拟通话验证**：
   `.venv-agent/bin/python scripts/sim_call.py`（验证既有台词本与新增场景：小助理拦截、2 字语气词、强暴躁直挂、部分拒绝不误杀）
6. **30 题难场景回归**（若环境有模型 API Key 则必跑）：
   `.venv-agent/bin/python scripts/eval_hard_scenarios.py`
7. **Git 交付**：
   - 分步小提交，提交说明写明 RED / GREEN 证据；
   - `git push -u origin feat/ccgpt-voice-skills`；
   - **绝不合并 `main`，绝不真机拨号**；
   - 最终在 worktree 根目录或 `docs/reports/` 输出一份简明《夜间交付总结》（改动清单、新增测试计数、全量回归结果、明早真机白名单号 `19221659824` 建议抽测的 4 个实测用例）。
