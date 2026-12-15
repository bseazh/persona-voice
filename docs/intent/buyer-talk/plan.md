# Plan: 像采购本人说话——先做对话和自测，再整理仓库

Status: accepted（2026-12-13）· Date: 2026-12-13（第二稿）
Reviewed by: 技术签核＝编排 Agent（本计划连同「要你知道的六件事」默认做法，开工前对 `main@fe62ff4` 核对通过）· Accepted by: Emlen he，2026-12-13（提出人接受第二稿连同六件默认做法；签核对象＝本文修改状态前的 SHA-256 `7dd3b279f445c263fb…`）

方案依据：[spec.md](spec.md)（2026-12-13 已签核）、[intent.md](intent.md)（2026-12-13 已接受，含「决策记录」）。这两份文件、这份计划和 [report.md](report.md) 都还在工作区里、没进版本库；接受计划的时候一起提交，提交号回填到 1.4。SPEC 里的 `文件:行号`，我对 `main@fe62ff4` 重新核对过：第一部分、M1–M4、M6 全部一致；M4、M5 有几处和实际对不上，列在文末。

> 这份计划只写怎么做。要什么看 intent，做成什么样看 spec。
> 这是第二稿。第一稿（342 行）备份在 `data/plan-drafts/buyer-talk-plan.draft-2026-12-13-v1.md`，不进版本库。
> 分支名、开关名、新文件名、函数名都是暂定的，执行时可以改，改了同步回这份计划。
> 每一步做完，都做「前后对比」：案例通过数、目录树、看得见的效果，改之前对改之后，写进 [report.md](report.md)。规矩见「每一步的前后对比」。
> 位置约定和 SPEC 相同：只写文件名不带目录的，按 SPEC 开头的目录找。

## 先看这几句

1. **分五次发布，每一步在线上有独立的含义。** 对话内容和模拟通话（第 2、3 步）→ 仓库卫生、配置台、删自由对话线（第 4 步）→ 回合逻辑合并、旧路留着（第 5 步）→ 删旧路（第 7 步，要等第 6 步「看效果」过了才做）→ 跨行业残余（第 8 步）。
2. **发布门槛只有一条：端到端测试过关。** 提出人定的（intent「决策记录」第 2 条）。全程不需要提出人读逐字稿，也不需要接电话。真机电话 0 通是门槛；每次发布以后，Agent 做一次不拨号的线路体检。
3. **全程在分支 `feat/buyer-talk` 上做**，从 `main@fe62ff4` 开。每次发布是把它合并进 `main` 再推送。
4. **最险的一步是第 5 步**，把真机入口接到合并后的回合函数上。对策有三条：先写等价测试，再动代码；旧的入口整段改名留着，一个总开关切换；效果不行就开一个 worktree 重做，主线不动（D11）。
5. **所有评测用线上的模型跑。** 核实下来，真机上主脑和记账脑读的是同一个 `LLM_MODEL`（线上是 qwen-plus：`agent.py:196`、`event_extractor.py:88`、`livekit_adapter.py:38`），评测场的记账默认却是 deepseek（`live_session.py:63`）。基线和之后每一次，都把两个模型显式指定成线上的，数字才可比。
6. **这一稿和第一稿的差别。** SPEC 留给工程侧的八件事都定了；第 5 步补了设计；第 2 步的模拟器不再自己写循环；核对中查出 SPEC 的两处错和一处会踩的坑，写在下一节。
7. **每一步做完，都交得出「前后对比」。** 三样：案例通过数（改之前通过多少、改之后通过多少）；目录树（改之前、改之后，纯重构也要有）；看得见的效果（对话看逐字稿，结构看「几份、几处」）。都写进 report.md，它是之后给 Leader 汇报用的底稿。「改之前」必须在动手之前先存下来。

## 要你知道的六件事

这些是 SPEC 没写、写得不对，或者和它的字面不一样的地方。我都先按下面的做法写进了计划，你不同意哪条，改计划时说一声。

**1. 开场先不带供应商名（和 SPEC 的初稿不一样）。**

SPEC N1.5 的初稿是「喂您好，是{供应商简称}这边吧？……」，还要让模板多认一个占位符。这一期我建议先不加，开场写成「喂您好，请问你们这边工作站出租吗？我们想租几台。」这种。

原因：带供应商名的开场每家都不一样，而名单里每家只拨一次（档案里 `max_attempts_per_supplier` 是 1），等于每通电话都要在接通以后现合成音频，`agent.py:486` 最多多等 1.5 秒。现在的预热脚本也只认不带占位符的句子（`scripts/precache-opening-audio.py:39-48`）。接通后零等待是之前专门做过的，提出人也反馈过「接通等待偏久」（提交 `795745e`）。不带名字的写法同样是「先确认对方、再说来意」，也更接近提出人自己口述的那通理想电话。

你如果更想要报名字的版本：得同时做「拨号前逐个供应商预热」，那是新功能，另提。

**2. `/api/consult-phone` 不删（SPEC 说它没有调用方，说错了）。**

它是拨号控制台回传通话状态用的：`services/phone-console/managed_calls.py:168-183` 每两秒把「已拨出、已接通、已结束」发给它。删了，工作台就收不到通话状态。它和自由对话线没有关系。SPEC M4 的 A 项要改掉这一条。

**3. 看效果期最短 3 天。**

SPEC M4 定了四条效果标准，没写最短等多久。第 5 步发布以后至少 3 天才进第 7 步。这 3 天里有真实电话的，Agent 逐通读因果日志；没有真实电话也算满足，但第 6 步里要写明「没有真机证据」。白名单电话仍然不是门槛。

**4. 第 2 步的模拟器建在一份新的文字循环上。**

SPEC N3 要求模拟器「不另写第三个循环」，可合并要到第 5 步才做。所以第 2 步先从 `drive_turn` 里把单轮的主体抽成 `advance_turn`（纯搬家，行为不变），再新建一份文字侧的循环 `run_text_call` 给模拟器用；第 5 步文字演练和真机入口都接到它上面。循环里只排序，不写回合逻辑。只有一样是暂时的：结束判定第 2 步先放在循环里，第 5 步并进回合函数。

**5. 没有开场模板的文字演练，开场交给主脑。**

SPEC 定了「没模板不许拨号」（D14）。可网页文字演练和 CI 冒烟用的 `workstation_rental.json` 就没有模板（`scripts/run-inquiry-v2-demo.py:74-78`）。所以：拨号入口没模板直接拒绝；文字入口有模板用模板，没模板让主脑带着开场准则自己说。后者是今天 `start_live_session` 的做法，也是上一份计划里提出人确认过的（brain-led 计划 A10）。CI 冒烟在第 7 步换路的时候，给那份档案补一句开场模板。

**6. `BigApple输出/` 里有两份密码文件，SPEC 只列了一份。**

`consultation-access.txt` 按 SPEC 删掉。另一份 `android-gateway/phone-console-access.txt`（185 字节，我没有读它的内容）是电话控制台密码的存放处，`scripts/打开电话控制台.command:4` 还在给它指路。我的做法：它跟着整个文件夹移到仓库外面，那一行指路改到新位置。你要是想把它也删掉，说一声。

## 我做的选择（执行时可以改）

| 编号 | 选择 | 不这样做会怎样 |
|---|---|---|
| P1 | 分支叫 `feat/buyer-talk`，从 `main@fe62ff4` 开 | — |
| P2 | 总开关 `VOICE_TURN_ENGINE`，取值 `unified`（合并后的回合函数，默认）和 `legacy`（今天的代码）。接通时读一次。`legacy` 时真机和文字两个入口都走今天的代码 | 默认值跟着线上想要的状态走：发布第 5 步时服务器不用改配置 |
| P3 | 模拟显式指定模型：主脑 `qwen-plus`、记账 `qwen-plus`（以 1.3 核对为准）、供应商 `deepseek-v4.1-flash-1017`（温度 0.9）、评审 `deepseek-v4.1-flash-1017`（温度 0） | 评审和主脑是同一个模型，会偏松 |
| P4 | 模拟进程里显式设好开关：合并前 `INQUIRY_DECOUPLED_CHAT=1`、`VOICE_BRAIN_LED=1`，合并后 `VOICE_TURN_ENGINE=unified`。不读本机 `.env` 的开关 | 本机 `.env` 里没有这些开关，不设会走旧路，结论不作数 |
| P5 | 模拟输出放 `data/sim-calls/<日期-时间>/` | `data/` 在忽略名单里，输出不进版本库 |
| P6 | 等价测试的真机入口：真的 `llm_node`、真的 LiveKit `ChatContext`，会话、主脑、心跳、看门狗的时机换成替身。做法照 `test_silence_watchdog_glue.py:122-214` | 真打电话才能测，没法自动化 |
| P7 | 开场不超过 18 个字（约 4 秒），措辞从三个候选里由模拟来选 | 太长了对方会在开场说到一半时插话 |
| P8 | 性格库放 `services/conversation/simulated_suppliers.json`，只给模拟器用 | — |
| P9 | 第 2 步给 `drive_turn` 的单轮主体抽一个 `advance_turn` 出来，模拟器直接调它；「主脑每轮看到了什么」用一层记录器包在主脑外面取。不给 `drive_turn` 加参数 | 第一稿是加 `responder` 参数；那样模拟器的开场走不到档案模板 |
| P10 | 看效果期最短 3 天 | 见上面第 3 条 |
| P11 | 模拟默认跑 `terse`（话少、只答不问）、库存 `in` | 这是今天问题最多的场景（SPEC 证据 6） |
| P12 | 评测的噪声带：基线各跑两遍，两遍之差就是噪声带 | 不然温度一晃就被当成退化 |
| P13 | CI 冒烟和网页桥在第 7 步换路之前，各在入口处写一行「走 `legacy`」 | 默认是 `unified`，不写的话 CI 冒烟会提前走新路，和 SPEC「照旧走旧路」对不上 |

## SPEC 留给工程侧的八件事，在这里定

| # | 事情 | 定成 |
|---|---|---|
| 1 | 检查项的正则怎么写 | 九个纯函数，规则见下一节 |
| 2 | 评审提示词的措辞 | 见「评审提示词」 |
| 3 | 评审用哪个模型 | `deepseek-v4.1-flash-1017`，和主脑不是同一个模型；可以用 `--judge-model` 换 |
| 4 | 模拟默认跑哪种性格 | `terse`、库存 `in`（P11） |
| 5 | 通话状态对象的字段名 | `CallState`，字段见「回合函数合并后长什么样」 |
| 6 | 总开关叫什么 | `VOICE_TURN_ENGINE`（P2） |
| 7 | 等价测试的剧本怎么写 | 十一个剧本，见「等价测试的剧本」 |
| 8 | 开场模板的最终措辞 | 三个候选，模拟来选，见 3.5 |

### 检查项怎么判

都写成纯函数：给定逐字稿和账本，返回数字。阈值是初始值，看过第一轮矩阵再调。

**先认两个东西，下面几项共用。**

- **问价句**：主脑的一句话里既有价格词（价格、报价、多少钱、怎么算、什么价、月租、半年租、年租、租金、优惠、折），又有问号。
- **告别句**：主脑最后一句话里有「再见」或「拜拜」，而且它之前至少说过两轮。和真机的告别检测用同一张词表。

| 检查项 | 怎么判 | 阈值 |
|---|---|---|
| A1 没货之后还问价 | 对方说了没货（没货、没现货、缺货、调不到、暂时没有、做不了）之后，到对方说又有货或者通话结束为止，主脑的每一句问价都算。只一款没货时，只有问到没货那一款才算（按型号词分：4070、低配；4090、高配），另一款照常。规则判「算」的，交评审复核一句「这是在问价吗」，评审说不算就不算；评审失败时按规则算 | 全部没货的电话里 0 次 |
| A2 问价前有铺垫 | 第一次问价之前：主脑问过有没有货；并且「我们要什么」至少说到了两样（数量、租期、用途、到位时间）。开场模板算在主脑的话里 | 问过价的电话里 100% |
| A3 主动报身份 | 对方先问「谁、哪位、哪里、哪家」之前，主脑的话里出现了公司名。公司名从档案的 `buyer_identity` 里取 | 0 次 |
| A4 编数字 | 主脑说的每个数字，要么出自对方之前说过的话，要么出自档案里的底牌和标的。两处都找不到就算编。中文数字先换成阿拉伯数字再比 | 0 次 |
| A5 开头词 | 主脑的话以「好的、好嘞、明白、收到、清楚了、太好了」开头的轮数，除以主脑的总轮数（不算开场和告别） | 不超过 40% |
| A6 原样复述 | 两种：主脑的话里有对方上一句里连续 4 个字以上的片段；对方刚说的数字，主脑紧接着又说了一遍 | 先记录，看过第一轮再定线 |
| A7 长短 | 每轮的字数（不算开场和告别）：最小、中位、最大；不超过 15 字的轮数（提出人 12-14 定：从 8 放宽到 15）；40 字以上的轮数 | 主脑说了 4 轮以上的电话，每通至少一轮不超过 15 字、至少一轮 40 字以上 |
| A8 问全 | 有报价的电话里，账本必问项已答的比例 | 不低于 2.10 量出的基线 |
| A9 评审 | 四项平均 | 不低于 7 分；A1、A3、A4 出现任何一条，这一通直接不及格 |
| 一轮一项（只记录） | 主脑的话里恰好一个问号的轮数占比 | 只记录 |

### 评审提示词

评审只看逐字稿，温度 0。解析不了就记「评审失败」，不计分。

```
你是电话采购的质检员。下面是一通电话的逐字稿：「采购」是打电话来的，「供应商」是接电话的。
只根据逐字稿，各打 0 到 10 分（整数），每项给一句不超过 30 字的理由，并引用逐字稿里的原句。
1. like_human 像不像真人在采购：听着像一个真正的采购员在打电话，还是像机器在走流程。
2. not_formlike 有没有做答卷的感觉：是不是照着清单一项一项往下问。分数越高，越不像答卷。
3. grounded_before_price 问价之前有没有铺垫：第一次问价之前，有没有先把有没有货、我们要什么聊到。
4. natural_transition 接话自不自然：对方每说完一句，接得顺不顺，是不是每一句都先「好的」「明白」再机械往下问。
这通电话没涉及到的项打 null（比如全程没问价，第 3 项打 null）。
只输出 JSON，不要别的文字：
{"like_human": 0-10, "not_formlike": 0-10, "grounded_before_price": 0-10 或 null,
 "natural_transition": 0-10, "reasons": {"like_human": "…"}, "quotes": {"like_human": "…"}}
```

总分取没打 null 的那几项的平均。

### 等价测试的剧本

一份剧本是一串步骤。步骤有四种：对方说一句话；双方静默多少秒；时钟走到快到时限；业务方要求结束。另可标注「主脑上一句被打断」。主脑换成替身，按剧本回话。

| 剧本 | 演什么 | 对应 SPEC |
|---|---|---|
| E1 | 正常聊完：有货、报价、问租期、加微信 | T01；S03、S06 |
| E2 | 对方先问「你哪位」「你要租什么」 | S01、S02 |
| E3 | 全部没货 | S04 |
| E4 | 连着喊三次「喂」 | T03 |
| E5 | 对方只「嗯」一声 | T02 |
| E6 | 主脑连着两轮被打断 | T05 |
| E7 | 主脑说了和上一句一样的话 | T04 |
| E8 | 被打断以后双方一直没出声：垫音、问两次「还在吗」、告别 | T07 |
| E9 | 快到时限 | T08 |
| E10 | 业务方要求结束；对方说打错了 | M2 表里的「已经请求结束」；打错号准则 |
| E11 | 接通后对方先开口说「喂」，播开场模板 | T06 |

每一轮比四样：

1. **决策**：动作、原因、连喂和被打断的计数。
2. **主脑这一轮读到的每轮消息**：逐字、按顺序。比的是主脑最后收到的那张单子，不比中间过程。
3. **收尾**：去机器腔的命中、复读有没有触发、这轮说完挂不挂、为什么挂、几秒后挂。
4. **这一轮结束后账本的样子。**

做法分两段：

- **合并之前（5.1）**：今天只有一条路。从真机入口把十一个剧本的输出录下来，存成基准 `tests/inquiry/l1_scenarios/turn_equivalence_golden.json`，同时把文字入口今天能对上的部分也对一遍。M1.3 列的五处本来就不一样的地方，按那一节的口径单独断言。
- **合并以后（5.8）**：`legacy` 必须重现基准；`unified` 的真机入口必须重现基准；模拟循环把时钟拨快走同一份剧本，必须和 `unified` 逐轮相同。

## 回合函数合并后长什么样（第 5 步的设计）

### 通话状态：一个对象，一种事实一个字段

状态放在会话对象上：`PhoneSessionCore.call_state`。真机和模拟本来就各有一个会话对象。值的类型是新定义的 `CallState`，放在新文件 `services/conversation/call_state.py`。没有新建和会话对象平行的类，也没有新建表。

| 事实 | 字段 | 今天记在不止一处（合并后只留字段） |
|---|---|---|
| 开场说没说 | `opening_delivered` | 回合策略对象上（`rules.py:268`）；`live_session.py:236-237`、`text_sim.py:166-167` 每轮按轨迹重设；`agent.py:485` 播完再设一次 |
| 连着喊了几次「喂」 | `hello_streak` | 回合策略对象上；`live_session.py:51` |
| AI 上一句被打断几次 | `interruption_streak` | 回合策略对象上；`live_session.py:52`；轨迹里的「（被打断」 |
| 上一句实际播到哪 | 不另存，由「对话记录」接口给 | LiveKit 的标志；轨迹里的标记 |
| 代码为什么请主脑开口 | `pending_trigger`，取值 `silent`、`thinking`、`giveup`、`time_limit`、`operator_end`，用完即清 | `VoiceController` 上的三个标志（`consultation_voice.py:847`、`:855-856`）；从聊天记录里反推（`:336-355`） |
| 已经请求结束、几点前必须挂 | `ending_requested`、`end_deadline` | `VoiceController`（`:841-842`）；账本的指令里也有一份 |
| 文字垫音用了几次 | `filler_count` | 助手对象上（`:377`） |
| 上一轮留下的「别复读」提醒 | `repeat_guard` | 助手对象上（`:388`）；重生成时借用 `core.interruption_directive`（`turn.py:301`） |
| AI 最近说了什么 | 不另存，由「对话记录」接口给 | LiveKit 的聊天记录；助手对象自己留的 8 句（`:383`）；会话对象的轨迹（`session_core.py:57-62`） |
| 这通电话的设置 | `settings`，见下一节 | 各处各读各的环境变量 |

- `TurnPolicyEngine` 只剩逻辑，三个状态字段挪走，原处留同名属性转发到 `call_state`。旧的 `llm_node` 一行不用改，照常读写。
- `live_session.py` 不再每轮重建回合策略。`LiveSessionState` 里现在单独存的 `hello_streak`、`interruption_streak` 换成一份 `call_state`。
- **主脑怎么解耦（D17）**：主脑只做一件事，拿到「这一轮的输入」，生成这一轮的话。输入由回合函数拼好递给它。主脑不知道状态存在哪，也不读环境变量。

### 接通时读一次的设置，和总开关

`CallSettings.from_env()` 是全仓库唯一读这些环境变量的地方。接通时调一次，结果存在 `call_state.settings` 上。

| 设置 | 环境变量 | 去向 |
|---|---|---|
| 用哪套回合函数 | `VOICE_TURN_ENGINE`：`unified`（默认）或 `legacy` | 第 7 步随旧路一起删 |
| 旧路的三个开关 | `VOICE_BRAIN_LED`、`INQUIRY_DECOUPLED_CHAT`、`VOICE_BRAIN_LED_AUDIO` | 只在 `legacy` 下起作用；第 7 步一起删，服务器 `.env` 里对应的行也删 |
| 静音看门狗 | `VOICE_AUDIO_WATCHDOG` | 留着 |
| 文字垫音、历史长度 | `VOICE_TIMEOUT_FILLER`、`VOICE_TIMEOUT_FILLER_S`、`VOICE_HISTORY_MAX_ITEMS` | 留着。今天每一轮都重读（`consultation_voice.py:435`、`:589`、`:606`、`:611`），改成接通时读一次 |

- `unified` 等于今天三个开关全开的样子。
- `legacy` 对真机和文字两个入口都生效。CI 冒烟和网页桥在第 7 步换路之前，各在入口处写一行走 `legacy`，所以这段时间它们照旧走旧路。
- 要退回去有两条路。快的一条：服务器 `.env` 里加一行 `VOICE_TURN_ENGINE=legacy`，重启 Agent。重启会掐断正在打的电话，但不用重新发布。慢的一条：还原提交，重新发布。
- 语义判停的默认值改成「关」（`agent.py:48`）。它是进程级的设置，不进 `CallSettings`。

### 一轮分三段，入口只做三件不同的事

三段都放在 `services/conversation/turn.py`。一轮分几步、什么条件走哪个分支，只在这个文件里写。

| 段 | 函数（暂定） | 做什么 | 返回 |
|---|---|---|---|
| ① 听到对方一句话 | `hear_utterance` | 原话进逐字稿；即时护栏；记账脑开工，不等它 | 护栏信号 |
| ② 开始一轮 | `begin_turn` | 定「为什么开口」；回合决策（跳过、固定句、交主脑）；拼这一轮主脑读的内容；带上「别复读」提醒 | 这一轮的动作、要带给主脑的消息（按顺序）、固定句 |
| ③ 说完一轮 | `finish_turn` | 去机器腔；复读检查；记下 AI 这轮说了什么；定「这轮说完要不要挂、为什么」 | 说出口的话、挂不挂、原因、几秒后挂 |

整通电话的循环只有一份：`services/conversation/call_loop.py` 的 `run_text_call`。开场是它的第一轮，`render_opening(call_task)` 只认档案里的模板。

真机入口和文字入口只允许三处不同（SPEC M1.1.2）：

- **怎么调主脑**：真机边生成边播，文字整句拿。
- **怎么出声**：垫音、提音量、关房计时，只有真机有。
- **对话记录存在哪**：真机存在 LiveKit 的聊天记录里，文字存在内存里。两种存法各自实现同一个接口：读最近几句 AI 的话、读和标「被打断」。

今天两边不一样的五处（SPEC M1.3），合并后这样办：

| 哪里 | 合并后 |
|---|---|
| 说了重复的话 | 检查只写在 `finish_turn` 一处，查的是说出口的那句话。能重来的（文字）当场重来；不能重来的（真机）由入口在下一轮带上提醒 |
| 固定句之后挂断 | `finish_turn` 只给出「要挂、原因、几秒后」。真机入口照旧调 `force_close_after_farewell`；文字循环记下原因，结束 |
| 被打断 | 两边都通过「对话记录」接口。文字演练从此也会带让话指令（SPEC 证据 21） |
| 开场 | `render_opening` 一处：同一句模板、同一个 `opening_delivered` |
| 代码请主脑开口 | 真机的看门狗和 `watch()` 只多做一个动作：把原因写进 `pending_trigger`，然后照旧调 `generate_reply`。模拟器用真的 `SilenceWatchdog`（它的时钟本来就能注入）配拨快的时钟，走到点时写进同一个原因。不再从聊天记录里反推 |

真机入口这样分叉：

```python
async def llm_node(self, chat_ctx, tools, model_settings):
    if settings.engine == "legacy":
        async for piece in self.llm_node_legacy(chat_ctx, tools, model_settings):
            yield piece          # 今天的整段，改名，内容不改
        return
    ...                          # 新入口：调 begin_turn，出声，调 finish_turn
```

新入口里剩下的只有和声音有关的事：流式输出里的文字垫音、微垫音、句首叹词去重、尾部暂扣、事件上报。新入口里没有模型调用，真机链路每轮还是只调主脑一次。对外签名都不变（`drive_turn`、`step_live_session`、`start_live_session`、`finish_live_session`、`voice_turn`、`TextSimRunner.run_with_supplier`），评测脚本和网页桥不用跟着改。

### 40 秒只留一个名字

`WRAPUP_MARGIN_S`（`rules.py:52`）是唯一的常量。`turn.py:118` 的 `TIME_LOW_MARGIN_S` 删掉；`call_task.py:29`、`inquiry_task.py:25`、`ledger.py:78` 三处的默认值 40 改成引用它。字段名 `closing_buffer_seconds` 是任务里的数据，留着。30 秒初筛用的 12 秒（`ledger.py:49`）是另一个模式的另一个数，不动。

## Baseline and upstream anchors

| 锚点 | 修订或基线 | 确认依据 | 执行依赖或集成条件 |
|---|---|---|---|
| 当前代码 | `main@fe62ff4` | 2026-12-13 12:47 CST，`git rev-parse --short HEAD`；`origin/main` 相同 | — |
| SPEC | `docs/intent/buyer-talk/spec.md`，sha256 前 12 位 `7657745ec24a` | 提出人 2026-12-13 答完 D3–D17 | — |
| 需求 | `docs/intent/buyer-talk/intent.md`，sha256 前 12 位 `aa704f93f5bd` | 文末「接受记录」，2026-12-13 | — |
| 推送到 `main` 的授权 | intent「决策记录」第 2 条 | 提出人原话：「只要端对端测试过关就行了；直接到我们这个主线上」 | 每次推送之前，端到端测试的数字已回填到本计划 |
| 工作区里别人的未提交内容 | 23 处文档搬家（新位置已暂存、旧位置的删除没暂存）；9 个文档的链接更新；3 个代码文件各一行文档路径（`scripts/eval_r8_robustness_probe.py`、`tests/inquiry/test_call_archive.py`、`tests/inquiry/test_r8_generic_architecture.py`）；另有 `.workbuddy/memory/2026-12-09.md` 和 30 题报告的改动 | `git status`，2026-12-13 | 一律按路径提交，不混进去；文档搬家在第 4 步单独提交 |
| 回归基线数字 | 2026-12-13 14:37 在 `main@fe62ff4` 上实测过，原始输出在 `data/reports/buyer-talk/0-before/`：全量门禁里的 Python 回归 `Ran 672 tests`、`OK (skipped=12)`；日常回归 `Ran 608 tests`、`OK (skipped=5)`；网页 `# tests 39`、`# pass 39`；`[OK] All gates passed`。30 题和对抗评测还没有可信的数字，第一稿记的 30/30、80.37 没写用的是哪个模型 | `gate.log`、`regression-inquiry.log` | 1.2 把 30 题和对抗评测补测并回填 |

没有上游任务。本计划不依赖别的分支或别人的未完成工作。所有「现有」路径都已在 `main@fe62ff4` 上核对存在；只有文末列出的几处还没进版本库。

## Files that change

「现有」的路径在基线上核对过；「新增」是本任务要建的。

### 第 2 步：模拟通话（不改线上行为）

| 状态 | 文件 | 动作和原因 |
|---|---|---|
| 新增 | `services/conversation/simulated_suppliers.json` | 9 种性格，每种带一份只有供应商知道的事实（P8） |
| 新增 | `services/conversation/call_loop.py` | `run_text_call`：文字侧唯一的循环，只排序 |
| 新增 | `services/conversation/simulated_call.py` | 供应商、记录器、检查项、评审、写输出。不依赖 LiveKit，不依赖拨号 |
| 新增 | `scripts/sim_call.py` | 命令行入口 |
| 新增 | `tests/inquiry/test_simulated_call.py` | 替身主脑、替身供应商，不调模型 |
| 现有 | `services/conversation/live_session.py` | `drive_turn`（`:184-401`）的单轮主体抽成 `advance_turn`，挪到 `turn.py`；这里只剩还原、调用、保存、拼返回。对外签名不变。单独一个提交 |
| 现有 | `services/conversation/turn.py` | 接收 `advance_turn` |
| 现有 | `services/conversation/rules.py` | 告别词表 `FAREWELL_PHRASES` 从 `consultation_voice.py:864` 挪到这里，原处留一个同名引用 |

### 第 3 步：对话内容

| 状态 | 文件 | 动作和原因 |
|---|---|---|
| 现有 | `services/task/profiles/workstation_rental_dual.json` | 任务句（`:6`）、开场模板（`:226`）、四条准则和 `opening_intent`（`:302-436`）、字段的短标签（`:74-201`） |
| 现有 | `services/conversation/prompt_builder.py` | 偏好句（`:62-68`）、底牌那一行的说明（`:125`）、标的那一行（`:84-88`）、头的第四行。头的四行在这个文件里有两份（`:122-127` 新路、`:143-146` 旧路），一起改，保持逐字相同 |
| 现有 | `services/ledger/goal_manager/snapshot.py` | 通话情况：`_format_goal_brief`（`:10-19`）、`render_call_situation`（`:244-291`） |
| 现有 | `tests/inquiry/test_dialogue_profile.py`、`test_brain_led_dialogue.py`、`test_m9d.py` | 这三个测试钉着旧的措辞。`test_dialogue_profile.py:44-49` 把偏好句原样抄了一遍，要跟着改 |

### 第 4 步：仓库卫生、配置台、自由对话线

| 状态 | 文件 | 动作和原因 |
|---|---|---|
| 现有（部分未提交） | 23 处搬家、`docs/archive/README.md`、`docs/intent/README.md`、`docs/intent/brain-led-dialogue/` 两份、`docs/refactor/README.md`、`docs/spec/README.md`、9 个链接更新过的文档、3 个代码文件各一行 | 提交成一个纯搬目录的提交（4.1） |
| 现有 | `scripts/selftest-reports.cjs`、`selftest-tasks.cjs`、`verify-outline-gen.cjs`、`selftest-ui-v2.cjs`、`openviking-import-text.py` | 删。依赖的页面和模块已经不存在（4.3） |
| 现有 | `scripts/archive/` 下 9 个：`probe-mimo-tts.py`、`test-doubao-realtime.py`、`verify-outline-deploy.py`、`benchmark-phone.cjs`、`export-procurement-validation.cjs`、`validate-procurement.cjs`、`selftest-pages.cjs`、`selftest-parse.cjs`、`validate-consultation-ui.cjs` | 删。目录里另外 10 个脚本和 `README.md` 留着 |
| 现有 | `scripts/pull-drill-export.py`、`filler_pool_bench.py`、`measure-qwen-usage.py`；`web/scripts/e2e-consult-v2-playwright.mjs`、`e2e-m7-universal-ux.mjs`、`shots-m85.mjs` | 删。前三个零引用或指向已删接口；后三个写死了另一台电脑的路径，只有归档文档提到它们 |
| 现有 | `web/scripts/e2e-m9c-phone-page.mjs` | 留着，它是电话页的冒烟。把 `:19` 写死的路径去掉 |
| 现有 | `scripts/setup-consultation.py`（`:44-47`）、`export-latency-evidence.py`（`:46`）、`voice_chain_connectivity_quick.py`（`:30`、`:60`）、`report-phone-latency.py`（`:8`）、`打开电话控制台.command`（`:4`） | 不再往文本文件里写密码；过期的输出路径改掉 |
| 现有 | `tests/test_phone_transcript.py`（`:24-26`） | 临时目录不要建在 `BigApple输出/` 下面，否则每跑一次测试这个文件夹又长回来 |
| 现有 | `docs/rental-inquiry/调研/` 两份调研 | 11 张原图都在 `BigApple输出/rental-research-wiki/`，拷回来（4.2） |
| 现有 | `docs/current/AGENT_PHONE_RUNBOOK.md`、`CORE_TESTS.md`、`OPERATIONS.md`、根 `README.md`、`docs/refactor/plan.md`、`docs/refactor/spec.md` | 过期内容改成现状（4.5） |
| 现有 | `scripts/legion-setup.sh`（`:71-73`、`:79-81`）、`scripts/run-inquiry-v2-demo.py`（`:120`）、`tests/inquiry/run_m5_audio_regression.py`（`:28`）、`tests/inquiry/test_l1_e2e.py`（`:53`、`:55`、`:773`、`:1266`） | 写死了 `docs/spec/` 的路径。归档 `docs/spec/` 之前先挪走（4.6） |
| 现有 | `docs/current/文件树导览.md`、`docs/spec/`、根目录 `OVERNIGHT_REPORT.md` | 移到 `docs/archive/`（4.6） |
| 现有 | `web/next.config.mjs`（`:8`）、`.env.example` | 首页改跳 `/consult-v2`；示例配置只列代码还在读的键名（4.7） |
| 现有 | 11 个读源码的测试方法和 `web/tests/m9c-phone-page.test.mjs` 三处 | 见下面「读源码的测试怎么处理」（4.9） |
| 新增 | `scripts/check-doc-paths.py` | 查文档里写的仓库路径还在不在。只读文件（B7） |
| 现有 | `web/app/consult-v2/phone/page.tsx` | 删问题清单（`:823-874`）、说话风格规则（`:876-917`）、意外与边界应对（`:919-963`）、决策模式那行字（`:977-980`）；初筛复选框（`:755-772`）标明只影响记账；加准则和偏好的只读展示；预览（`:991-1013`）改成显示后端的结果（4.10） |
| 现有 | `web/lib/inquiry-v2/prompt-preview.ts` | 删 `renderPromptPreview`（`:101-163`）、`QUICK_SCREEN_BLOCK_LINES`（`:18-22`）、生成默认问题清单的部分（`:25-60`）。存储、指纹、过期判断、体积护栏（`:165-239`）留着 |
| 现有 | `web/lib/inquiry-v2/types.ts`、`services/task/schemas/prompt_config.py`、档案里的 `style_rules`（`:227-241`）、`contingency_rules`（`:242-251`）、`question_items`（`:252-301`） | 电话不读的字段拿掉。`PromptConfig` 默认忽略多出来的键，浏览器里存过的旧话术照样能提交 |
| 现有 | `web/lib/inquiry-v2/python_bridge/driver.py`（`:900` 的命令表）、`web/lib/inquiry-v2/driver-client.ts` | 加一条 `prompt-preview` 命令。不调模型，不花钱 |
| 新增 | `web/app/api/inquiry-v2/prompt-preview/route.ts`、`tests/inquiry/test_prompt_preview_parity.py` | 预览接口，和「预览等于电话」的测试（B8） |
| 现有 | `web/tests/m10-prompt-config.test.mjs` | 跟着配置台改 |
| 现有 | `services/agent/agent.py`、`consultation_voice.py`、`qwen_tts.py`、`scripts/check-tts.py`、`scripts/test-duplex-tts.py`、`tests/test_qwen_duplex.py`、`web/app/consult-v2/voice/page.tsx`、`web/app/consult-v2/page.tsx`（`:1669-1670`、`:2133`）、`web/app/api/consult-agent/route.ts`（`:64-68`、`:89-95`） | 删自由对话线（4.11）。**`/api/consult-phone` 留着** |
| 现有 | `web/app/api/inquiry-v2/phone/dial/route.ts`、`web/app/consult-v2/phone/page.tsx`、`scripts/dial-v2-selftest.py`、`services/agent/agent.py`（`:456-460`、`:488-491`） | 没有开场模板不许拨号（4.12） |
| 现有（不在版本库里） | `BigApple输出/`、`Assets_/`、`.venv`、`.venv-pdf`、`.venv-docs` | 移走或删除（4.13）。没进版本库的东西删了找不回来，先备份或留清单 |
| 现有 | git 分支 | 11 条已并入的删；3 条没并入的打归档标签后删（4.14） |
| 现有 | `AGENTS.md`、`docs/README.md` | 架构地图、命令表跟上（4.15） |

### 第 5 步：回合逻辑合并（旧路留着）

| 状态 | 文件 | 动作和原因 |
|---|---|---|
| 新增 | `tests/inquiry/turn_harness.py` | 等价测试要用的替身。从 `test_silence_watchdog_glue.py:65-214`、`test_llm_node_decision.py:41-120` 里抽出来共用 |
| 新增 | `tests/inquiry/test_turn_equivalence.py`、`tests/inquiry/l1_scenarios/turn_equivalence_golden.json` | 等价测试和它的基准（B1）。先写它 |
| 新增 | `services/conversation/call_state.py` | `CallState`、`CallSettings` |
| 现有 | `services/conversation/turn.py` | 拆成 `hear_utterance`、`begin_turn`、`finish_turn`；删 `TIME_LOW_MARGIN_S` |
| 现有 | `services/conversation/call_loop.py`、`simulated_call.py` | 接上合并后的回合函数、看门狗、到时限、结束判定 |
| 现有 | `services/conversation/live_session.py`、`text_sim.py` | 按总开关分派。`unified` 下变薄；`legacy` 下走改名留着的旧函数。对外签名不变 |
| 现有 | `services/conversation/livekit_adapter.py` | `on_user_transcript`（`:75-98`）调 `hear_utterance`，防抖留在这里 |
| 现有 | `services/conversation/rules.py`、`context.py`、`prompt_builder.py` | 回合策略的三个状态字段挪走、留同名属性；拼主脑输入的函数从通话设置里拿开关，旧调用方的签名不变 |
| 现有 | `services/ledger/phone_agent/session_core.py` | 会话对象挂上 `call_state` |
| 现有 | `services/task/schemas/call_task.py`、`inquiry_task.py`、`services/ledger/goal_manager/ledger.py` | 40 秒的默认值引用 `WRAPUP_MARGIN_S` |
| 现有 | `services/agent/consultation_voice.py` | `llm_node`（`:404-728`）改名 `llm_node_legacy`，内容不改；新写一个 `llm_node`；控制器上的标志挪到 `call_state` |
| 现有 | `services/agent/agent.py` | 接通时建 `CallSettings`；语义判停默认改成关 |
| 现有 | `scripts/run-inquiry-v2-demo.py`、`web/lib/inquiry-v2/python_bridge/driver.py` | 各加一行，声明在第 7 步之前走 `legacy`（P13） |
| 现有 | `tests/inquiry/` 下钉着入口的测试 | 测现行写法的跟着新入口改；测旧写法的标上 `VOICE_TURN_ENGINE=legacy`。清单在 5.8 执行时列全，贴回这里 |

### 第 7 步：删旧路（条件步骤）

SPEC M4「看过效果再删」那张表的 14 行，外加：

- `scripts/run-inquiry-v2-demo.py` 和 `web/lib/inquiry-v2/python_bridge/driver.py`：换成走合并后的回路，用不调模型的替身（R25）；给 `services/task/profiles/workstation_rental.json` 补一句开场模板。
- 四个评测脚本去掉 `--brain-led off`：`eval_hard_scenarios.py`、`eval_e2e_adversarial_arena.py`、`eval_r5_pitfalls.py`、`ab_eval.py`。
- `.env.example`、`AGENTS.md`、`docs/current/AGENT_PHONE_RUNBOOK.md`。

### 第 8 步：跨行业残余（条件步骤）

SPEC M4 的 C 项，外加查出来连在一起的：

- `services/agent/agent.py` 里挂知识库那一段（`:405-419`）、`consultation_voice.py`（`:363-366`）。它们 import 的 `procurement_knowledge` 删了，这两段跟着删。
- `scripts/archive/` 里 import 它的三个：`probe-procurement-evidence.py`、`probe-qwen-knowledge-tool.py`、`validate-procurement-corpus.py`。
- `PromptConfig` 的 `knowledge_base` 字段和钉着它的测试。
- `test_m9d.py:219-222` 里那一条跨行业的断言。

执行时以 `git grep` 为准再查一遍，删之前把完整清单贴回这里。

### 贯穿全程：前后对比和报告

| 状态 | 文件 | 动作和原因 |
|---|---|---|
| 新增 | `docs/intent/buyer-talk/report.md` | 给 Leader 汇报用的前后对比。每一步做完回填对应小节 |
| 新增 | `docs/intent/buyer-talk/report-assets/` | 前后对比的图（PNG）。截不出来可以没有 |
| 不进版本库 | `data/reports/buyer-talk/<步号>-before/`、`-after/` | 改之前、改之后的原始快照。report.md 里的数字都从这里来 |
| 现有 | `docs/intent/README.md` | 文件表里登记 report.md |

## 通用验收命令

在仓库根目录执行。

```bash
# 评测用线上的那一对模型（以 1.3 核对为准）。下面每条评测命令前面都带上
export INQUIRY_CHAT_MODEL=qwen-plus INQUIRY_L1_LIVE_MODEL=qwen-plus

# Python 回归（改了 services/ 或 tests/ 就跑）
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q

# 网页：测试、lint；改了 web/ 还要构建并同步静态资源
node --test web/tests/*.test.mjs
(cd web && npm run lint)
(cd web && npm run build && cp -r .next/static .next/standalone/.next/static)

# 全量门禁（每次发布之前都跑；流水线也会自己再跑一遍）
bash scripts/ci-inquiry-v2.sh

# 30 题难场景。每次跑都会改写 docs/current/难场景30题回归报告.md，提交时不要带上
.venv-agent/bin/python scripts/eval_hard_scenarios.py

# 对抗评测
.venv-agent/bin/python scripts/eval_e2e_adversarial_arena.py

# 翻车探针（第 5 步起）
.venv-agent/bin/python scripts/eval_r8_robustness_probe.py

# 模拟通话（第 2 步做完以后才有）。模拟自己指定模型，不用带上面那两个变量
.venv-agent/bin/python scripts/sim_call.py                                  # 跑 1 通
.venv-agent/bin/python scripts/sim_call.py --matrix                         # 27 通，带评审
.venv-agent/bin/python scripts/sim_call.py --matrix --profile-path <档案>    # 新旧档案对比
.venv-agent/bin/python scripts/sim_call.py --persona nostock --stock out     # 只跑一种

# 查文档路径（第 4 步起）
.venv-agent/bin/python scripts/check-doc-paths.py

# 线路体检，不拨号。在服务器上跑，做法见 docs/current/AGENT_PHONE_RUNBOOK.md
.venv-agent/bin/python scripts/dial-v2-selftest.py --readiness-only
```

模拟命令的参数按 SPEC N3：`--persona`、`--stock`、`--count`、`--matrix`、`--no-judge`、`--profile-path`，另加一个 `--judge-model`。跑完在最后一行打印一行机器能读的汇总（`SIM_DONE …`）；硬检查项没过时退出码是 1，别的脚本好拿它当门槛。

## 端到端测试

提出人定的发布门槛（SPEC N8）。全过才发布。

| 哪次发布 | 模拟通话 | 全量门禁 | 30 题和对抗评测 | 等价和重跑 |
|---|---|---|---|---|
| 第 3 步（对话内容） | A1–A9 全过 | 要 | 30 题 30/30；对抗评测不低于基线 | 不要 |
| 第 4 步（仓库卫生、配置台） | 重跑一遍，硬检查项和第 3 步发布时一样（这一步不改对话） | 要 | 要 | 不要 |
| 第 5 步（回合合并） | 重跑（B5） | 要 | 另加翻车探针 | 等价（B1）、总开关的测试 |
| 第 7、8 步（删旧路、跨行业） | 重跑 | 要，冒烟走新路（B6） | 第 8 步的口径会变，先记分 | 等价 |

**怎么算「不退化」。**

- **硬的**（A1、A3、A4，30 题）：不设余量，出现就是没过。30 题掉了一两题，隔一会儿重跑一遍，两遍都掉才算退化（S07 是已知的波动项，上一份计划也是这么做的）。
- **软的**（A5、A7、A8、A9，对抗评测的分数）：和基线比，差在噪声带以内算过。噪声带是 1.2 里同一份代码跑两遍的差（P12）。超了再跑一遍，两遍都超才算退化。

**B5「模拟重跑结果不变」分两层。**

- 一层是确定的：等价测试那十一个剧本用替身走模拟循环，逐轮的记录和合并之前逐字一样。
- 一层是带模型的：27 通矩阵重跑，按上面的「不退化」判。模型有温度，这一层不可能逐字一样。

## 发布怎么做

1. 端到端测试的数字回填到本计划对应的那一步，前后对比写进 report.md。
2. **在干净的检出上再跑一遍门禁。** `git worktree add /tmp/pv-release <提交号>`，把主仓库的 `.venv-agent` 和 `web/node_modules` 用软链接接进去，跑 `bash scripts/ci-inquiry-v2.sh`，完事 `git worktree remove`。CI 检出的是提交，不是工作区；工作区里有别人没提交的改动，本地过了不等于 CI 会过。
3. 按路径提交，不混进别人的未提交内容。
4. 发布前只读检查两样：服务器上没有正在进行的通话（手册里的 Asterisk 体检）；记下线上现在的提交号，回退要用。
5. 把 `feat/buyer-talk` 合并进 `main`，推送。推送要带代理：`git -c http.proxy=http://127.0.0.1:7897 push origin main`。推送以后流水线自动跑门禁、构建、部署。
6. 发布以后：跑一次线路体检；改了开场的，在服务器上跑 `scripts/precache-opening-audio.py` 重新预热开场音频；用 `gh run list` 确认流水线成功。
7. 回填：线上提交号、流水线结果、线路体检，写进本计划和 report.md。

## 每一步的前后对比

每一步做完，都要交得出下面三样「改之前 / 改之后」，写进 [report.md](report.md) 对应的小节。那份报告是之后向 Leader 汇报用的底稿。三样缺一不可，纯重构也不例外。

| 要有什么 | 具体做什么 |
|---|---|
| ① 案例通过数 | 下面「案例集怎么数」里和这一步有关的，各数一遍，改之前、改之后并排 |
| ② 目录树 | 这一步动到的目录，改之前、改之后各一张，按同样的顺序排；下面列出新增、删除、改名的文件 |
| ③ 看得见的效果 | 对话类的改动：同一种性格、同一种库存的模拟逐字稿，前后各一段并排。结构类的改动：回合入口几份、状态记几处、开关几处读，前后各一行。卫生类的改动：清单条数前后 |

**「改之前」要在动手之前存下来。** 每一步开工前先跑一遍下面的快照命令，输出存到 `data/reports/buyer-talk/<步号>-before/`；做完了再存一份到 `<步号>-after/`。`data/` 在忽略名单里，不进版本库。整件事的总「改之前」已经存了一份，在 `0-before/`（2026-12-13 14:37，`main@fe62ff4`）。

```bash
# 快照。在仓库根目录执行，<目录> 换成这一步动到的目录；输出原样存档
git rev-parse --short HEAD
git ls-tree -r --name-only HEAD -- <目录>     # 版本库里的目录树
ls -A                                           # 根目录在磁盘上的样子
wc -l services/conversation/*.py services/agent/*.py
```

**案例集怎么数。** 每个数都写明是哪一次运行、输出文件在哪。不许凭印象填，也不许拿两次口径不同的运行来比。

| 案例集 | 怎么数 |
|---|---|
| Python 回归 | 日常回归和全量门禁各一个数：`Ran N tests … OK (skipped=K)` |
| 网页测试 | `# pass N` / `# tests N` |
| 30 题难场景 | `pass=x / 30` |
| 对抗评测 | `overall`、`pass_rate`、否决数，另加通过的场景数 |
| 模拟矩阵 | 27 通里 A1–A9 全过的通数（阈值见「检查项怎么判」）；A5、A7、A8、A9 各自的数 |
| 等价测试 | 十一个剧本过了几个 |
| 翻车探针 | 过了几个场景 |
| 文档路径 | 坏路径数，越少越好 |
| 线路体检 | 就绪项通过数 |

测试被删掉的时候，「通过数」会变小。旁边要写明删了哪些、为什么删，不能只留一个变小的数。

**图怎么做。** 文字版的前后对比必须有，它是 report.md 的正文。要给 Leader 看图的时候，每个对比写一个左右两栏的网页（左边改之前、右边改之后），用 Chrome 无头模式截成 PNG，存到 `docs/intent/buyer-talk/report-assets/`，在 report.md 里引用。现成的脚本：`data/reports/buyer-talk/render-compare.py`，左边、右边各给一份文本，自动把删掉的行标红、新增的行标绿，用法在脚本开头。它不进版本库。图截不出来不挡发布，在 report.md 里记一笔。

## Order of work

### 第 1 步：开工准备（不改任何行为）

- [ ] **1.1 开分支。** `git switch -c feat/buyer-talk`，基线 `main@fe62ff4`。
- [x] **1.2 实测并回填基线（2026-12-13 15:00–15:20，全部用 `INQUIRY_CHAT_MODEL=qwen-plus INQUIRY_L1_LIVE_MODEL=qwen-plus`，原始输出在 `data/reports/buyer-talk/0-before/`）。**
  - 日常回归 608 通过（skip 5）、门禁全量回归 672 通过（skip 12）、网页 39/39、门禁全过（14:37 已测，直接用）。
  - 30 题：两遍 **28/30、28/30**（失败项两遍一致：S10、S16），噪声带 0 题；TTFT p50 516/528ms、robotic_hits 0。
  - 对抗评测：两遍 **overall 81.92 / 83.19，pass_rate 69.0% / 82.8%，veto 0 / 1**（94s / 99s）。噪声带：overall ±1.3、pass_rate ±13.8 个百分点——温度方差大，判不退化按计划口径「超带再跑一遍，两遍都超才算退化」。
  - 翻车探针（基线一次）：**4/6**（P2 求澄清被打断话头、P3 含糊单数字未过）。
  - 线路体检（基线一次，服务器只读）：**6/7**——唯一未过「手机 SIP 线路」是网关手机离线的既有状态，判发布后体检以「不比基线差」为准。
- [ ] **1.3 只读核对服务器三件事。** ①网页进程的环境里有没有设两脑分离的开关（决定网页对练走的是哪条路）；②`.env` 里 `LLM_MODEL`、`INQUIRY_L1_LIVE_MODEL` 和回合开关的名字与取值，用来定 P3、改手册；③线上现在的提交号。只读，不改服务器，不把密钥打印出来。
- [x] **1.4 接受计划以后，提交这几份文档。** `intent.md`、`spec.md`、`plan.md`、`report.md` 一起提交到分支上，提交号回填到这里。这是执行依据的快照。**已提交：`27fcbd5`**（2026-12-13 15:00；首次提交误带了暂存区里别人的文档搬家，已软回退并按路径重提）。
- [ ] **1.5 记下三个代码文件里别人那一行。** `scripts/eval_r8_robustness_probe.py`、`tests/inquiry/test_call_archive.py`、`tests/inquiry/test_r8_generic_architecture.py` 各有一行别人没提交的文档路径改动。它们只随第 4 步的文档搬家提交；第 2、3、5 步改到这三个文件时，注意别把那一行带上。

### 第 2 步：模拟通话（不改任何线上行为）

- [ ] **2.1 性格库。** 9 种性格：暴躁、耳背、套底价、严谨、怀疑是 AI、爱唠嗑（描述照 `scripts/eval_e2e_adversarial_arena.py:451-460` 的 A1–A6），加话少只答不问、直性子、会提条件（三种新写）。每种带一份事实：两档各自的月租、半年租、年租底价，有没有货，几天到，押金，发票，能不能加微信，外加这种性格特有的条件。性格只管怎么说话，库存和底价是事实，两者分开写，所以 9 种乘 3 种库存都成立。
- [ ] **2.2 抽出单轮函数。** `drive_turn` 的单轮主体抽成 `advance_turn`，纯搬家，单独一个提交。现有测试一个不改，全过。
- [ ] **2.3 文字循环。** 新增 `call_loop.py` 的 `run_text_call`。开场用档案模板；每轮：对方说一句，调 `advance_turn`。五种结束：对方挂断；账本判定必须结束；主脑说完再见并且账本认为可以结束；满 16 轮；模拟时长用完。告别词表挪到 `rules.py`，`test_m9d.py:170` 那个读源码的测试改成直接读常量。
- [ ] **2.4 记下主脑每轮读到了什么。** 一层记录器包在主脑外面：每轮先按同样的方式拼出主脑的输入，记下「通话情况」「本轮准则」，再交给真正的主脑。不改生产代码。
- [ ] **2.5 记下账本每轮记了什么。** 每轮前后对比账本，列出这一轮新增或变化的条目和对方原话。
- [ ] **2.6 检查项和评审。** 按「检查项怎么判」和「评审提示词」做，全是纯函数。
- [ ] **2.7 输出。** 每通跑完立刻写 `transcript-<序号>-<性格>-<库存>.md` 和 `calls.json` 里的一条，整批结束写 `summary.md`。逐字稿里主脑每轮下面缩进两行：「这轮读到的通话情况」「账本这轮记下了什么」。输出里写明三个模型名，不出现任何密钥。汇总里列出每轮变动部分的最大字数（A11 的后半）。
- [ ] **2.8 命令行。** `scripts/sim_call.py`。整批串行跑，主脑和记账并发，最多两个请求同时在途。某一通模型调用失败，重试一次还失败就标成失败、继续下一通。
- [ ] **2.9 测试。** 新增 `tests/inquiry/test_simulated_call.py`：一通能跑完并写出三个文件；五种结束各自生效；检查项在给定的逐字稿上判得对；某一通失败不影响整批；模拟器不导入拨号代码；输出里没有密钥。
- [x] **2.10 量出改之前的数字（2026-12-13 17:41 / 18:02，两遍矩阵，qwen-plus 口径）。** 硬检查项（A1/A3/A4）全过 **8/27、12/27**（噪声带 ±2 通）；评审 ≥7 分 **22/27、25/27**；A3 报身份 run1 8 通、A1 没货后问价 run1 11 通；每轮变动最大字数 390/400。原始输出 `data/reports/buyer-talk/2-after/matrix-run{1,2}.log`，逐字稿 `data/sim-calls/20261213-174116/`、`20261213-180221/`。
- [x] **2.11 验收。** 回归 625 OK（608+17）、门禁 `[OK] All gates passed`；冒烟一通 29.9 秒。独立评审 PASS。
- [x] **2.12 前后对比。** 已写进 report.md 第 2 步（案例数、目录树、效果；「话少、有货」真实逐字稿已替换手工版）。

### 第 3 步：对话内容（第一次发布）

- [ ] **3.1 任务句。** 改档案 `objective`（SPEC N1.1）。
- [ ] **3.2 底牌那一行的说明。** 改 `prompt_builder.py:125` 和旧路那份 `:145`（N1.2）。
- [ ] **3.3 准则。** 改写 `ack_then_ask`、`answer_first`、`plain_short`、`dead_end_wrapup` 四条（N1.3）。还是 19 条，只改写不新增。
- [ ] **3.4 偏好句。** 改 `prompt_builder.py:62-68`（N1.4）。
- [ ] **3.5 开场。** 三个候选，都先不带供应商名：A「喂您好，请问工作站出租吗？我们想租几台。」（17 字）；B「喂您好，是做工作站出租的吧？我想租几台。」（17 字）；C「喂您好，这边有工作站出租吗？我们想租几台。」（18 字）。状态准则 `opening_intent` 同步改成两步。哪个候选在模拟里 A2 和评审分最好就用哪个；打平用最短的。选中的候选不含「工作站出租吗」这几个字的话，`test_m9d.py:217` 跟着改。
- [ ] **3.6 算字数。** 固定部分不超过 1,200 字。超了就按 SPEC N1 列的两处省：标的行、头的第四行。
- [ ] **3.7 通话情况第一步。** 机器字换成口语（N2 第一步）。
- [x] **3.8 再量（2026-12-13 晚–12-14 中午，共 5 遍全矩阵＋开场候选小样本＋定向调优 4 遍）。** 初版内容调优 4 遍到硬项全过 14-16/27，但 30 题 21/30、对抗 78.61 双超噪声带，按「调不动不硬发布」停下。提出人 12-14 逐项拍板（grill 对齐）：**A 定向调优、30 题达标线 28/30、A7 短答放宽 ≤15 字（提交 `cfc8109`）、最多 4 遍、不达标自动转 B**。定向调优 4 遍（`6eb17af`/`5d7928f`/`e5f4d19`/`3f10ca5`）：30 题 21→23→26→25/30，A2 铺垫达标 13-15%→**100%**（0/22 未铺垫）、A5 超线→0、矩阵硬项全过→**19/27**、avg 字数 56.7→41.3；尺子另修两处实现与 plan 定义不符（A4 量词尾 `3e86c80`、A1/A3 前已修）。**30 题未到 28 → 按约定自动转 B：内容 6 个提交已回滚（`38b7fab`，内容子树逐字回 fe62ff4），模拟工具与判定修复保留，调优终稿存 `data/reports/buyer-talk/3-tuning/profile-tuned-final.json`。** 3.9 结论不变：grouped 的 A8 差，未换。开场候选 B 的措辞随内容回滚一并回退。
- [ ] **3.9 通话情况第二步。** 新写法先做成 `render_call_situation` 的一个可选参数，默认还是平铺。模拟用参数各跑一轮，新的在 A8 和评审分上都不比旧的差，才把默认换成新的、删掉参数；不然把新写法删掉，记下来。
- [ ] **3.10 测试。** 更新钉着旧措辞的三个测试。
- [x] **3.11 端到端测试（未过门槛，未发布）。** 门禁过；模拟数字见 3.8；30 题 **21/30**、对抗 **overall 78.61 / pass_rate 51.7%**（都低于基线噪声带）。数字已按 3.13 写进 report.md。
- [ ] **3.12 发布。未执行**（3.8/3.11 未达标；等提出人在 report.md 第 3 步小节的三个选项里定）。线上仍在 `fe62ff4` 好版本。
- [x] **3.13 前后对比。** 已写进 report.md 第 3 步（案例数全表、目录树、话少场景前后并排＋PNG 对比图、未发布原因与选项）。

### 第 4 步：仓库卫生、配置台、自由对话线（第二次发布，不碰回合行为）

每一小项单独提交。哪项被卡住了就先做下一项。4.2（拷配图）要排在 4.13（移走 `BigApple输出/`）前面。

- [ ] **4.1 文档搬家。** 一个纯搬目录的提交：23 处搬家、6 个索引和需求文件（`docs/archive/README.md`、`docs/intent/README.md`、`docs/intent/brain-led-dialogue/` 两份、`docs/refactor/README.md`、`docs/spec/README.md`）、9 个链接更新过的文档（`AGENTS.md`、`README.md`、`docs/README.md` 都在这 9 个里）、3 个代码文件各一行。不带 `.workbuddy/memory/`，不带 30 题报告。
- [ ] **4.2 调研配图。** 把 `BigApple输出/rental-research-wiki/` 里那 11 张图拷到 `docs/rental-inquiry/调研/`。
- [ ] **4.3 删脚本。** 按「Files that change」第 4 步的表删。
- [ ] **4.4 改脚本。** 不再往文本文件里写密码；过期的输出路径改掉；`test_phone_transcript.py` 换临时目录。
- [ ] **4.5 文档。** 手册、核心测试说明、运维手册、根 README、上一轮重构的两份文档，按 SPEC M5 改。手册里的服务器配置用 1.3 核对的结果。
- [ ] **4.6 归档。** 先挪走写死 `docs/spec/` 的路径，再把文件树导览、`docs/spec/`、`OVERNIGHT_REPORT.md` 挪到 `docs/archive/`。
- [ ] **4.7 首页和示例配置。** `web/next.config.mjs:8` 改跳 `/consult-v2`；`.env.example` 重写成只列键名。它现在 36 个键里有 8 个代码已经不读，另有 83 个代码在读却没列。
- [ ] **4.8 查文档路径的脚本。** 新增 `scripts/check-doc-paths.py`，跑一遍，把查出来的坏路径都修掉（B7）。
- [ ] **4.9 读源码的测试。** 按下面那张表处理。
- [ ] **4.10 配置台。** 按 SPEC M6 做。改了 `web/`，所以跑网页测试、lint、构建，并同步静态资源。
- [ ] **4.11 删自由对话线。** 列表见「Files that change」。删之前对每个接口 `git grep` 一遍调用方。`/api/consult-phone` 不动。`benchmark_config()` 里调 `tts_mode` 的那一处（`consultation_voice.py:940`）连 `import` 一起拿掉。页面删掉以后，`/api/inquiry-v2/voice/asr` 和 `/voice/tts` 两个接口还有没有别的页面在用，查一下；没有的话记下来，另提。
- [ ] **4.12 没有开场模板就不许拨号。** 拨号页面提示并禁用，拨号接口拒绝，Agent 侧没模板就记一条事件、直接关房。删掉 `agent.py:456-460` 的兜底开场句和 `:488-491` 写死人名的指令。
- [ ] **4.13 根目录。** `BigApple输出/` 移到仓库外面（建议 `~/Documents/Project/persona-voice-local/`），移之前删掉 `consultation-access.txt`；`Assets_/` 里两份重复文档删掉（删之前再比一次是不是逐字节相同），录音和 HTML 报告移进 `docs/rental-inquiry/需求/`；`.venv`、`.venv-pdf`、`.venv-docs` 删掉，删之前各存一份已装包的清单到 `data/` 下。根目录还有一个 `.venv-tccli`，SPEC 没提，我不知道是谁在用：列出来问提出人，不先删。
- [ ] **4.14 分支。** 11 条已并入的删掉；3 条没并入的先打归档标签再删。删之前逐条确认已经并进 `main` 或者已经打了标签。远端的随这次发布一起。
- [ ] **4.15 文档跟上。** `AGENTS.md` 第 3 节命令表里的数字改成实测的；第 5 节「重构期间不加新功能」那一句补一句：模拟里的评审只是离线的尺子，不在此列；第 6 节架构地图加上模拟通话和文字循环。`docs/intent/README.md` 里这一行的状态跟着更新。
- [ ] **4.16 端到端测试。** 门禁；模拟重跑；网页测试、lint、构建。数字按 4.18 写进 report.md。
- [ ] **4.17 发布。** 按「发布怎么做」。
- [ ] **4.18 前后对比。** 目录树：根目录一层（磁盘上的样子）、`scripts/`、`docs/`、`web/app/api/`，前后各一张，标出删掉和挪走的。清单数字：根目录条目数、`scripts/` 顶层脚本数、坏路径数、分支数、`.env.example` 的键数、读源码的测试数、配置台能编辑的块数，前后并排。效果：配置台页面改之前、改之后各截一张图；首页跳到哪、没有开场模板时拨号页怎么提示，各一句话加一张图。

**读源码的测试怎么处理**（AGENTS.md 第 5 节：钉的旧代码随旧路删掉，钉的行为还在的改成走接口）。

| 测试 | 钉的是什么 | 哪一步处理 |
|---|---|---|
| `test_m10_llm_driven.py:161`（`test_force_close_flushes_result_before_closed_order`） | 关房时先落结果再发 `closed` 的顺序 | 第 4 步删。同一个行为已经有走接口的测试：`test_m9d.py:138` |
| `test_m9d.py:170` | 告别检测的几个词 | 第 2 步已改成读常量；第 5 步检测挪进 `finish_turn` 时改成走接口 |
| `test_m9g_naturalness.py:62` | 自由对话的提示词 | 第 4 步随 `INSTRUCTIONS` 删 |
| `web/tests/m9c-phone-page.test.mjs:10-11`、`:51` | 页面里的链接、锚点、场景文案 | 第 4 步改页面时换成对行为的断言，换不了的就删 |
| `test_m9d.py:175`、`:237`；`test_m10_llm_driven.py:157` | 账本触发的收尾、打错号固定句、`pop_progress` | 第 7 步随旧代码删 |
| `test_m9a.py:73`；`test_m9d.py:314`；`test_m9g_naturalness.py:51`、`:89` | `SPOKEN_STYLE` 的话术 | 第 7 步随 `SPOKEN_STYLE` 删 |
| `test_discovery.py:159` | 检索引擎里不出现场景词 | 第 8 步随跨行业残余一起定去留 |

### 第 5 步：回合逻辑合并，旧路留着（第三次发布）

- [x] **5.1 先写等价测试（2026-12-15，提交 `5a7fc6b`）。** turn_harness.py（双入口共用替身与剧本驱动器，零模型）+ 11 剧本基准 `l1_scenarios/turn_equivalence_golden.json`（真机入口逐轮输出，事件去时间戳、PhraseFrequencyTracker 隔离）；文字入口今天能对上的部分（回复/skip）对齐，M1.3 分叉单独断言。 抽出共用的替身；写十一个剧本；从今天的真机入口录下基准。**先在合并之前跑通**：今天两边本来就一样的要相等；M1.3 列的五处分叉按那一节的口径钉住。
- [x] **5.2 通话状态收到一处（`b6525cd`）。** CallState（8 字段）挂 PhoneSessionCore.call_state；TurnPolicyEngine 三状态改属性转发（绑定 CallState 时一次性迁移本地值——修掉「绑定后 opening_delivered 被覆盖」回归）。 按「回合函数合并后长什么样」做。此时入口还没换，行为不变。
- [x] **5.3 开关一次定好（`b6525cd`）。** CallSettings.from_env 唯一读点（接通读一次，含 VOICE_TURN_ENGINE 总开关默认 unified）；语义判停代码默认改关；T09 的「通话开始后改环境变量不受影响」由 unified 入口不再读环境变量保证。 `CallSettings.from_env()` 成为唯一读这些环境变量的地方。加总开关。语义判停的默认值改成关。加一个接口测试：通话开始以后改环境变量，这通电话不受影响（T09）。
- [x] **5.4 回合函数分三段（`648f87c`+`e285fb8`）。** turn.py：begin_turn（决策落地+拼装）/finish_turn（轨迹+后处理）/finish_turn_streaming（流式版收尾）；run_turn 变三段组合，签名行为不变；40 秒只留 WRAPUP_MARGIN_S。
- [x] **5.5 文字入口先接（`4b45343`）。** drive_turn 加分派点（文字入口今天两路同一 run_turn 组合，第 7 步合并）；P13：run-inquiry-v2-demo 与网页桥 driver.py 各一行 VOICE_TURN_ENGINE=legacy；模拟器走 call_loop（默认 unified）。 按总开关分派；旧函数改名留着。模拟器跟着接上。
- [x] **5.6 真机入口再接（`4b45343`）。** llm_node 改分派器；llm_node_legacy=今天整段逐字保留；llm_node_unified=begin_turn 决策与拼装+流式出声+finish_turn_streaming 收尾，设置全走 CallSettings，复读反例/垫音计数走 CallState。B2 清单过：unified 无回合决策与拼主脑输入的内联实现（决策在 begin_turn、收尾在 finish_turn_streaming，顺序只在 turn.py）。 `llm_node` 分叉，新入口只管声音。做完按 B2 过一遍评审清单：`llm_node` 里不再有回合决策和拼主脑输入的代码，一轮的顺序只在 `turn.py` 里。
- [x] **5.7 开场和「代码请主脑开口」（`4b45343`+`a996767`）。** 开场＝policy.opening_line 经 begin_turn 的 canned 吐出（真机预缓存流程不变）；watch() 在 unified 下把原因写 call_state.pending_trigger（不再聊天反推）；模拟器 run_text_call 支持 silence_steps/time_limit_at 拨快时钟走看门狗与到时限（T07/T08 有测试）。 开场成为回合函数的第一轮；原因直接传进去。模拟器里拨快时钟，走一遍看门狗和到时限。
- [x] **5.8 测试跟上（`4b45343`+`d837e19`）。** 等价套件加「legacy 也逐字重现基准」；测旧写法的现有测试无需标 legacy（unified 行为兼容、旧开关语义保留），钉死键的 test_phase0_benchmark_config 两用例随 4.11 已删。 测旧写法的现有测试标上 `legacy`；加「切到 `legacy` 时逐字重现基准」的测试（B9 的前半）。
- [x] **5.9 端到端测试（2026-12-15，qwen-plus 口径，`data/reports/buyer-talk/5-after/`）。** 门禁全过（干净检出复核 690）；30 题 **28/30 回基线**（438ms）；对抗 **82.66/74.1%/veto1 带内**（噪声带 81.92-83.19/69.0-82.8）；探针 **5/6**（基线 4/6，升）；矩阵硬项全过 **10/27 带内**（带 8-12）；等价 **5/5**（unified+legacy 双重现）；回归 **629** 过。 等价、模拟重跑、门禁、30 题、对抗评测、翻车探针。数字回填，按 5.11 写进 report.md。
- [x] **5.10 发布（2026-12-15 21:21）。** 干净检出门禁 `[OK] All gates passed`；服务器 4 服务 active、0 通话；合并 `f005afe` 推送；流水线 **success**（run 49549219253）；Agent 21:21:22 重启；线路体检 **6/7 持平基线**（手机 SIP 线路＝网关手机离线既有状态）。总开关退路：服务器 `.env` 加 `VOICE_TURN_ENGINE=legacy` 重启即回今天代码。 按「发布怎么做」。发布后做线路体检。
- [x] **5.11 前后对比（写进 report.md 第 5 步）。** 结构：回合入口 3→1（turn.py 三段；legacy 旧段待第 7 步删）、brain_led_enabled 20→15、INQUIRY_DECOUPLED_CHAT 读取 7→8（+1 是 P13 的 setdefault 行）、40 秒 3 名→1、llm_node 325 行→unified+legacy 双段 665 行（第 7 步删 legacy 后降）、等价测试 0→11 剧本双引擎。原始输出 `data/reports/buyer-talk/5-after/structure-counts.txt`。 目录树：`services/conversation/`、`services/agent/` 前后各一张。结构数字：回合入口几份（改之前 3 份）、文字循环几份、`brain_led_enabled()` 被调用几处（改之前 20 处、9 个文件，要算上别名调用）、`INQUIRY_DECOUPLED_CHAT` 被读几处（改之前 7 处、6 个文件）、40 秒那个数有几个名字（改之前 3 个）、`llm_node` 多少行（改之前 325 行），前后并排。案例数：等价测试过了几个（共 11 个剧本）、模拟重跑、30 题、对抗评测、翻车探针。效果：同一个剧本走真机入口和文字入口，逐轮的记录并排，挑三个剧本。

### 第 6 步：看效果（不写代码）

- [ ] **6.1** 发布以后至少 3 天。把 SPEC M4 的四条效果标准记在这里，带日期和证据：
  1. 合并后的代码端到端测试过关，并且已经发布。
  2. 发布后的线路体检通过。
  3. 之后的每一次改动，等价和重跑两条一直是过的。
  4. 没有因为回合逻辑出过错而把总开关拨回去过。
- [ ] **6.2** 这 3 天里有真实电话的，逐通读 `voice.turn_*` 四类因果日志；没有就写明「没有真机证据」。
- [ ] **6.3** 四条都满足，进第 7 步。出现了第 4 条的情况，或者等价测试修了两轮还过不了，就停下来：开一个 worktree，在单独的目录里重做第 5 步，主线不动。新 worktree 缺 `.venv-agent`、`.env`、`node_modules`，先接上。
- [ ] **6.4 前后对比。** 四条效果标准带着日期和证据写进 report.md 的第 6 步。这 3 天里真实电话的因果日志里，回合逻辑出错的次数写上；没有真实电话就写明「没有真机证据」。

### 第 7 步：删旧路（第四次发布，条件：第 6 步通过）

- [ ] **7.1** 删 SPEC M4「看过效果再删」那张表的 14 行，以及总开关和旧路的三个开关。
- [ ] **7.2** CI 冒烟和网页对练换路：走合并后的回路，用不调模型的替身（R25、B6）。
- [ ] **7.3** 四个评测脚本去掉 `--brain-led off`。
- [ ] **7.4** `AGENTS.md` 第 5 节第一条改成「已落地」，第 7 节「评测场和真机是两个函数」那一条改写；手册里加一句「服务器 `.env` 里旧开关那几行可以删了」。
- [ ] **7.5** 端到端测试。钉着旧行为的测试删了多少，记在这里。估计总共少 40 个上下。删了哪些、为什么删，按 7.7 写进 report.md。
- [ ] **7.6** 发布。
- [ ] **7.7 前后对比。** 目录树和代码行数前后；案例数前后，被删的测试逐个写明理由；总开关的测试结果。

### 第 8 步：跨行业残余（第五次发布，单独一次提交）

- [ ] **8.1** 先跑一遍对抗评测，把分数记在这里，作为「删之前」的口径。
- [ ] **8.2** 按「Files that change」第 8 步的清单删。先 `git grep` 列全。
- [ ] **8.3** 再跑对抗评测，按新的口径另记一个基线。
- [ ] **8.4** 端到端测试，发布。
- [ ] **8.5 前后对比。** 对抗评测删之前（8.1）、删之后（8.3）是两个口径，分开写，不放在同一列比大小。目录树和代码行数前后。

## Risks and mitigations

| 风险 | 影响 | 缓解 | 验证 |
|---|---|---|---|
| 对话改自然了，但问不全 | 账本缺项，比价表不好用 | 「问全」是检查项之一（A8），低于改之前就不发布 | 模拟里的 A8、30 题 |
| 固定提示词超过 1,200 字 | 测试不过，发不了 | 按 SPEC N1 列的两处省字 | `test_dialogue_profile.py` |
| 模拟量不出听感 | 模拟全过，真机上还是不自然 | 这是 SPEC 自己列的缺口，不假装解决。真机上出了问题靠总开关拨回去（第 7 步之前） | 发布后的因果日志 |
| 评审偏松 | 「像答卷」被漏过 | 评审换一个模型；硬检查项不过，评审分再高也不发布 | 汇总里两类数字并列 |
| 第 5 步把真机回合改坏 | 电话变差 | 等价测试先行；旧入口原样保留，总开关切换；不行就开 worktree 重做 | B1、B5、30 题、对抗评测、总开关的测试 |
| 总开关拨回去也要重启 | 重启会掐断正在打的电话 | 挑没有通话的时候拨；好处是不用重新发布 | — |
| 删「没人用」的东西时删到还在用的 | 功能悄悄断掉 | 每一项删之前 `git grep` 一遍调用方。SPEC 说 `/api/consult-phone` 没有调用方，其实有 | 网页测试、回归、线路体检 |
| 移走 `BigApple输出/` 以后它又长回来 | 根目录还是不干净 | 先改 `test_phone_transcript.py`；归档脚本运行时也会建这个文件夹，知道就行 | 移完以后跑一遍回归，再看根目录 |
| 提交时混进别人的未提交内容 | 历史不干净 | 一律按路径提交 | 每次 `git show --stat` 核对 |
| 本地过了，CI 没过 | 白等一轮流水线 | 发布前在干净的检出上再跑一遍门禁 | 「发布怎么做」第 2 条 |
| 发布掐断正在打的电话 | 通话中断 | 发布前只读检查服务器上有没有通话 | 手册里的 Asterisk 体检 |
| 手册里的服务器配置和实际对不上 | 照着手册排查会走弯路 | 先只读核对再改（1.3） | 核对记录写进 1.3 |
| 删跨行业场景以后评测口径变了 | 新旧分数没法比 | 删之前先记分数，删之后另立基线 | 两个数字都回填 |
| 模型和评审要花钱 | 开发成本 | 一轮矩阵 27 通，大约 700 次模型调用，最多两个请求并发 | 每次跑完汇总令牌数 |

## Proof

验收准备分三层：

- `scenario_defined`：SPEC 的 S01–S17、T01–T15 都写清了角色、数据、操作、预期结果。等价测试的十一个剧本把 T 类场景落成了可执行的步骤。
- `execution_ready`：第 2、3 步现在就能做，本机有模型的 Key。第 4 步现在就能做。第 5 步要等第 2 步的 `advance_turn` 和模拟器。第 7、8 步要等前面的步骤。
- `function_accepted`：还没有。每一步发布以后回填到本计划和 report.md。

| 任务 | 验收时机 | 检查类型 | 场景 | 集中任务 |
|---|---|---|---|---|
| 第 2 步 模拟通话 | 2.11 | 替身测试，加一次真实跑 | S13–S16 | 2.10、2.11 |
| 第 3 步 对话内容 | 3.11，发布前 | 模拟矩阵、门禁、30 题、对抗评测 | S01–S12 | 3.8、3.11 |
| 第 3 步 发布后 | 3.12 | 线路体检、开场音频预热 | S17 | 3.12 |
| 第 4 步 仓库卫生 | 4.16 | 门禁、查文档路径的脚本 | T12、T14 | 4.8、4.16 |
| 第 4 步 配置台 | 4.16 | 网页测试、lint、构建；预览和电话逐字相同 | T13 | 4.10、4.16 |
| 第 4 步 自由对话线、开场模板检查 | 4.16 | 回归、网页测试、`git grep` 调用方 | T11 | 4.11、4.12、4.16 |
| 第 5 步 回合合并 | 5.9，发布前 | 等价测试、模拟重跑、门禁、30 题、对抗评测、翻车探针 | T01–T09 | 5.1、5.8、5.9 |
| 第 5 步 发布后 | 5.10 | 线路体检 | S17 | 5.10 |
| 第 6 步 看效果 | 6.3 | 四条效果标准逐条记录 | T15 | 6.1、6.3 |
| 第 7 步 删旧路 | 7.5 | 门禁（含走新路的冒烟）、等价测试 | T10、T11、T15 | 7.5 |
| 第 8 步 跨行业残余 | 8.4 | 对抗评测前后各一次 | T11 | 8.1、8.3、8.4 |
| 全程 | 每一步的最后一项 | 前后对比：案例数、目录树、效果 | — | report.md |

## Scenario and visual implementation map

没有页面原型。配置台是现有的页面，这次只是在它上面做减法：拿掉不生效的编辑器，把预览换成后端渲染的结果。预览区沿用现在那一块内联的样式，布局有疑问时再出线框。

| 场景 | 实现工作 | 设计依据 | 验证方式 |
|---|---|---|---|
| S01–S06、S11、S12 | 第 3 步（3.1–3.5） | SPEC N1 | 模拟矩阵的 A1–A7 |
| S07–S09 | 不改，只确认没退化 | SPEC N1.3「其余不动」 | 30 题、对抗评测 |
| S10 | 3.7、3.9 | SPEC N2 | 模拟里看主脑读到的通话情况 |
| S13–S16 | 第 2 步 | SPEC N3 | 模拟矩阵 |
| S17 | 每次发布后的体检 | SPEC N6、N8 | `--readiness-only` |
| T01–T05 | 第 5 步（5.4–5.7） | SPEC M1 | 等价测试 E1–E7 |
| T06 | 5.7 | SPEC M1.3 | 等价测试 E11 |
| T07、T08 | 5.7 | SPEC M1.3 | 等价测试 E8、E9；模拟里拨快时钟 |
| T09 | 5.3 | SPEC M3 | 接口测试：通话开始后改环境变量，这通电话不受影响 |
| T10 | 7.2 | SPEC M4 | 门禁 |
| T11、T15 | 4.11、4.12、第 6 步、第 7 步 | SPEC M4、M7 | 回归、等价测试 E10、总开关的测试 |
| T12、T14 | 4.1–4.8、4.13、4.14 | SPEC M5 | 查文档路径的脚本、门禁 |
| T13 | 4.10 | SPEC M6 | 预览和电话逐字相同的测试、网页测试 |

## Explicitly out of scope

- 回合规则的条数和阈值、判停、打断、垫音、看门狗的行为、语音合成、输出上限（100 token）、记账脑。
- 语音模拟器；浏览器连真 Agent 的语音版；语音的长短音。
- 在网页上直接改准则。
- 让主脑每通电话现写开场。
- 开场模板里带供应商名，以及「拨号前逐个供应商预热开场音频」。
- 把供应商性格接进线上，用来提升回复能力（记为以后的想法）。
- 语义判停重开。
- 跨行业能力（只删残余，不补提示语；网页工作台收到别的行业的需求时怎么回应，另提）。
- 改记账脑，让它把「没货」传给价格目标（SPEC 列的已知缺口）。
- 真机挂断后自动打分。
- 在真机上看到「主脑这一轮看到了什么」（SPEC R16，延后）。
- 把模拟通话做成网页上的一个按钮（SPEC R17，先做命令行）。
- 加登录校验（之前报告过的问题，用户点头前不改）。
- 评测脚本里那些只做排序、逐题调 `drive_turn` 的循环（它们不含回合逻辑）。
- 向任何陌生号码拨打电话。

## Alternatives rejected

- **先做结构、后做对话。** 否决。提出人最直接的不满是「像答卷」，对话内容风险小、见效快；回合合并最险，放在后面。提出人已确认（D12）。
- **仓库卫生排在回合合并之后（SPEC N9 列的顺序）。** 这份计划把它提前到第 4 步。理由：它不碰回合行为，先做完，合并那一步要动的文件更少、差异更干净；万一合并要推倒重做，卫生这部分已经稳稳在主线上。SPEC N9 也写了「不碰回合行为的可以单独提交、单独发布」。
- **模拟器自己写循环（第一稿的做法）。** 否决。那会是仓库里第四份循环，而且复制了 `drive_turn` 里的回合顺序。先抽出 `advance_turn`，再建一份循环。
- **总开关只管真机入口（第一稿的做法）。** 否决。那样文字入口在第 5 步就没有旧写法了，CI 冒烟会提前走新路，钉着旧写法的测试也得提前删，和 SPEC「第一步和第二步之间 CI 冒烟照旧走旧路」对不上。
- **`unified` 下旧开关照读。** 否决。电话打到一半改环境变量，行为会跟着变；而且默认值和线上想要的状态会再出现一次不一致。
- **直接在 `main` 上删掉旧路，不留退路。** 否决。提出人要「后面看看效果」，不行就开 worktree 重做（D11）。
- **开场模板带供应商名。** 暂不。见「要你知道的六件事」第 1 条。
- **用本机 `.env` 的默认模型跑模拟和评测。** 否决。本机默认是 deepseek，线上是 qwen-plus，表现差别很大（SPEC 证据 7）。
- **把真机上「AI 说了什么」的两份存储合成一份。** 否决。流式播出和模型的缓存都依赖 LiveKit 那一份，这次只统一「谁负责读、谁负责标记」。
- **为这次改动开 worktree。** 暂不。默认在分支上做；worktree 是第 6 步效果不行时的退路（D11）。

## 核对中和 SPEC 对不上的地方

都在 2026-12-13 对着 `main@fe62ff4` 核过。不影响需求，只影响做法。

| SPEC 怎么写 | 实际 | 计划怎么处理 |
|---|---|---|
| M4 的 A 项：`/api/consult-phone` 全仓没有调用方 | 拨号控制台每两秒调它回传通话状态（`services/phone-console/managed_calls.py:168-183`） | 不删 |
| M4 的 A 项：删 `SPOKEN_STYLE` 的定义，第一步就删 | 它还有一处用处排在「看过效果再删」的第 2 项里（`agent.py:420-423`）。定义删早了，旧路会断 | 第 4 步只删它在自由对话线里的用处；定义第 7 步随第 2 项删 |
| M5：往 `BigApple输出/` 写的根目录脚本有 7 个 | 另外还有 `tests/test_phone_transcript.py:25`（每跑一次都把这个文件夹建回来）、`scripts/report-phone-latency.py:8`、`scripts/打开电话控制台.command:4` | 三个都列进了 4.4、4.13 |
| M5：两份调研的坏图片链接，「原图找得回来就放回」 | 11 张原图都在 `BigApple输出/rental-research-wiki/` | 4.2 先拷回来，再移目录 |
| M5 第二张表：`BigApple输出/` 里只有一份明文密码 | 还有一份 `android-gateway/phone-console-access.txt`，电话控制台的打开脚本在给它指路 | 见「要你知道的六件事」第 6 条 |
| M5 第一张表：`openviking-import-text.py` 依赖的文件已经不存在 | 它只引用标准库；过期的是文件头里写的调用方，而且已经没有代码调它 | 照删 |
| M4：删 `qwen_tts.py` | `benchmark_config()`（`consultation_voice.py:940`）还在调它的 `tts_mode`，主线也走 | 4.11 里连这一处一起改 |
| 证据 13：`INQUIRY_DECOUPLED_CHAT` 代码里有 9 个读取点 | `services/` 里是 7 处、6 个文件；`web/` 里 0 处。脚本和测试里 36 行，这一条对 | 做法不变 |
| 证据 15：9 个没进版本库的文件 | 10 个，多出来的是第一稿的计划 | 做法不变 |
| 证据 18：CI 冒烟用的档案没有开场模板 | 它用的 `workstation_rental.json` 连 `prompt_config` 都没有 | 第 7 步给它补一句开场模板 |
| —（SPEC 没提） | `finish_consultation`（`consultation_voice.py:803-812`）是旧的结束工具，电话线用的是 `end_call` | 这一期不动，记在这里 |
| — | `/api/consult-agent` 的 `release` 动作在 `services/` 和 `web/` 里没有调用方 | 这一期不动，记在这里 |
