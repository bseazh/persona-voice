# 云蝠基准规则调优台账

> 本文件登记云蝠双轨基准（`scripts/yunfu_eval.py`）每一轮提示词/清洗规则的调优：
> 口径说明 + 每波目标坏案例 + 每条规则的**修改前原文 vs 修改后原文**（摘自 git diff）
> + 调整理由 + 分数对照。防盲测泄漏铁律：台账只引用 dev 逐字稿与聚合分数，
> 严禁摘录任何 holdout 台词。

## 打分规则与硬指标口径

### 5 维流畅自然度（每维 0–10 分，综合分 = 5 维均值）

维度名以 `services/conversation/simulated_call.py` 的 `FLUENCY_JUDGE_DIMENSIONS` 为准：

| 维度 | 含义 |
|---|---|
| `like_human` | 像真人：语气与措辞贴近真人对接，没有客服腔、翻译腔与背稿感 |
| `natural_transition` | 过渡自然：顺着对方上一轮的话头推进，不硬转话题、不无视对方发言 |
| `not_formlike` | 不像表单：不逐项念清单式内容，没有书面公文腔与括号舞台说明 |
| `recovery_under_friction` | 受挫恢复：被质疑、打断或推脱（如催加微信）时不硬顶复读，能自然缓冲接住 |
| `spoken_rhythm` | 口语节奏：短句为主、长短有变化、断句自然，不连珠炮也不机械停顿 |

### 坏案例阈值

- 综合分 **< 5.0** 判坏案例；或有任一硬指标 / 单轮快照断言失败同样进坏案例候选。

### 硬指标口径（整通 AI 侧，确定性可复现，`compute_hard_metrics`）

| 指标 | 阈值 | 判失败条件 |
|---|---|---|
| 超长轮 | 单轮 AI 发言 > 80 字记超长轮 | 超长轮占比 > 0.3 |
| 相邻轮重复度 | 相邻 AI 轮字级 bigram jaccard | 峰值 ≥ 0.8（自我复读） |
| 机器人腔 | `detect_robotic_hits` 命中 | 全通 ≥ 5 处 |

### 过拟合预警规则

- dev 均分较基线涨幅 **≥ +0.5** 且 holdout 均分 Δ **≤ -0.3** 时，`summary.md` 顶部
  标红「疑似过拟合预警」——改动疑似只在开发集起效，先别上线；此时收敛规则重跑。

### 评委校准锚点机制

- 评委打分前用真实云蝠好/坏片段人工冻结为校准锚点（`scripts/yunfu-benchmark/judge_anchors.json`，
  当前 10 条），`--anchors` 注入评委 system prompt 统一 0–10 打分口径；
  锚点文件缺失时退化为无锚点校准，并在 summary 里如实注明。

## Wave 1：通用层规则调优（Task 3，2026-12-30）

**改动文件**：`services/conversation/de_robotize.py`（generic 专属清洗规则 ×2）、
`services/conversation/prompt_builder.py`（`SPOKEN_STYLE_CORE` 增补 4 条）。
**规则登记（防膨胀铁律）**：本波是输出流清洗规则而非回合规则，新增 generic 专属
清洗规则 2 条（`舞台说明括号`、`换行规整`）；`ROBOTIC_RULES` 18 条（14 generic +
4 procurement）一字未动，无旧规则删除，规则总数 18 + 2。

### 目标坏案例（全部来自 v1-clean-baseline dev 集）

| 案例 | 基线分 | 现象 | 目标规则 |
|---|---|---|---|
| `asset_05f38ce90541-MTA1`（Track A） | 5.4 | 「（停顿）」舞台说明 + 一句连抛 5 问（「直接报月租/半年租/年租价，有无现货、多久能送到深圳南山？」） | 规则 1 + 规则 3①② |
| `asset_161e94a45dc9-MTA3`（Track A） | 4.2 | 逐字复读对方报的 6 个价格数字，被吐槽「一字不差，你复读得比我还准」 | 规则 3③ |
| `asset_f629db9f8c31-MTA1`（Track A） | 3.4 | 被质疑机器人时干巴巴背模板、无口语缓冲；`ai_suspicion` 全集最低 5.926 | 规则 3④ |
| Track B 多条回复（如 `asset_a63a13d5aaf6-MTB2` 尾部） | 4.8 | `\n` 换行 + `（电话挂断）`/`（通话结束）` 等非口语文本混进逐字稿 | 规则 1 + 规则 2 |

现象热力表最低项（v1-clean-baseline，均分越低越要看）：`ai_suspicion` 5.926、
`evasion_tangential` 6.810、`interruption` 6.820、`multi_question` 6.832。

### 规则 1：舞台说明括号剥离（de_robotize.py，generic 专属）

**修改前**（`GENERIC_ROBOTIC_RULES` 只是 `ROBOTIC_RULES` 的通用子序列，无任何舞台说明处理）：

```python
GENERIC_ROBOTIC_RULES: tuple[tuple[re.Pattern[str], str, str], ...] = tuple(
    rule for rule in ROBOTIC_RULES if rule[2] not in PROCUREMENT_RULE_TAGS
)
```

**修改后**（追加 generic 专属规则，`ROBOTIC_RULES` 本体与 procurement 路径一个字不动）：

```python
_STAGE_DIRECTION_RE = re.compile(
    r"[（(]\s*(?:"
    r"停顿(?:片刻|一下|几秒|两秒|三秒)?|顿了顿|停一下"
    r"|沉默(?:片刻|一下|几秒|两秒|三秒)?|沉思|思考(?:片刻|一下|中)?|想了想|想一想|思索"
    r"|轻笑|微笑|苦笑|笑了笑|叹气|叹了口气|笑"
    r"|电话挂断|电话已挂断|电话已挂|通话已结束|通话结束|挂断电话|挂了电话|挂电话|挂断|电话挂了"
    r"|pauses?|pausing|laughs?|laughing|chuckles?|smiles?|sighs?|thinks?|thinking"
    r"|silence|clears? throat"
    r")\s*[）)]",
    re.IGNORECASE,
)
WAVE1_GENERIC_ONLY_RULES: tuple[tuple[re.Pattern[str], Any, str], ...] = (
    (_STAGE_DIRECTION_RE, "", "舞台说明括号"),
    (_NEWLINE_RE, _normalize_newline, "换行规整"),   # 见规则 2
)
GENERIC_ROBOTIC_RULES: tuple[tuple[re.Pattern[str], Any, str], ...] = tuple(
    rule for rule in ROBOTIC_RULES if rule[2] not in PROCUREMENT_RULE_TAGS
) + WAVE1_GENERIC_ONLY_RULES
```

**为什么这么调**：`not_formlike` 维明说「没有括号舞台说明」；主脑偶尔仍会吐
`（停顿）`/`（电话挂断）` 这类剧本标签。提示词禁令（规则 3①）只降概率不保证为 0，
剥离是 0ms 确定性兜底。防误伤设计：**整个括号内容全匹配**舞台词表才剥，
`（含税）`/`（深圳）`/`(4070)` 等业务括号不受影响（单测锁定）。

**与 Task 2 挂断收尾检测的顺序结论**（本波未改 `simulated_call.py`）：

- 对手侧：`is_supplier_hangup(opponent_text)` 在 `run_generic_track_call` 里
  按**对手原文**判定，发生在主脑回复清洗之前（对手文本从不走 de_robotize）——
  Task 2 的轨道 B 挂断收尾完全不受本规则影响，原测试全绿。
- 主脑侧：`is_supplier_hangup(record["agent_reply"])` 判定的是**清洗后**文本。
  `（挂断）` 类纯括号标记被剥掉后，若主脑整轮**只**输出该标记，则不再按挂断收尾——
  这是如实登记的残留缺口：这类标记本就是不该念出口的非口语文本（提示词已禁止），
  主脑真实挂断意图的裸短语（先挂了/挂了挂了/通话结束了/电话已挂）不进括号、
  不受剥离影响，Task 2 测试里的主脑侧「通话结束了啊」分支仍收尾。
  若后续评测暴露该缺口，需在 Task 4+ 里把挂断检测挪到清洗之前（动 `simulated_call.py`）。

### 规则 2：换行规整（de_robotize.py，generic 专属）

**修改前**：无处理，`\r?\n` 原样进逐字稿与 TTS（机械断句/吞字风险）。

**修改后**：

```python
_NEWLINE_RE = re.compile(r"[ \t]*\r?\n+[ \t]*")
_SENTENCE_END_CHARS = "。！？；!?;."

def _normalize_newline(match: re.Match[str]) -> str:
    prev = match.string[match.start() - 1] if match.start() > 0 else ""
    return " " if prev in _SENTENCE_END_CHARS else "，"
```

**为什么这么调**：Track B 回复常带 `\n` 分行；句末标点后的换行并入为空格、
句中换行规整为自然逗号，TTS 拿到的是一行连贯口语。

### 规则 3：`SPOKEN_STYLE_CORE` 增补 4 条（prompt_builder.py）

**修改前**（CORE 共 5 条 bullet，止于「不用书面腔和客服腔」条）：

> `'\n- 不用书面腔和客服腔：不说「首先/其次/此外/另外/总之/基于/针对/以便/进行/烦请/是否可以/贵司」，不说「请问您是否方便」这种公文问法，不排比，不说「不是…而是…」，不堆客套。'`

**修改后**（原 5 条逐字保留，追加以下 4 条；`SPOKEN_STYLE = CORE + PROCUREMENT_EXAMPLES`
拼接结构不变）：

```python
'\n- 绝不输出括号舞台说明和斜杠枚举：不打「（停顿）」「（笑）」「（挂断）」这类括号动作，'
'也不用斜杠把几项内容连报（如「X/Y/Z」），分开一项一项说。'
'\n- 一轮只问 1 到 2 个核心点：绝不一口气连抛四五个问题、也不整串念规格清单，'
'最要紧的先问，问完就停下听对方答。'
'\n- 对方报一串数字或条件时轻确认、绝不逐字复读：一句大白话接住（如「行，数我记下了」）'
'或只回问其中一个关键点，绝不把对方的数字原话一字不差背一遍。'
'\n- 被问是不是机器人、是不是 AI 时，先自然接一句口语缓冲（如「哈，让您听出来了」），'
'再按自己的身份坦诚说明来意，不背生硬的公文模板。'
```

**为什么这么调**：
- ① 资产 05f38ce9…MTA1 的「月租/半年租/年租」斜杠连报 + `（停顿）`——从源头禁两类格式；
  示例用抽象 `X/Y/Z`，**不写死任何基准台词**；
- ② `multi_question` 全集 6.832、一句连抛 5 问的坏案例——钉死一轮 1~2 问；
- ③ 资产 161e94a45…MTA3 被评「复读得比我还准」——轻确认替换逐字复读
  （示例「行，数我记下了」来自计划规格，非测试集台词）；
- ④ `ai_suspicion` 全集最低 5.926、坏案例 3.4 分的干巴模板回复——先缓冲再坦诚。

**覆盖范围说明（如实登记）**：`SPOKEN_STYLE_CORE` 只拼进 Track B 系统 prompt
（`build_generic_role_system`）与真机语音路线（`SPOKEN_STYLE` → `agent.py`）；
轨道 A 基准静态头 `build_chat_brain_prompt` 用自己的内嵌 `spoken_style`，本波不动——
轨道 A 剩余坏案例留给 Wave 2 按数据收敛。

### 修改的既有测试（规格变化，非改预期凑绿）

| 测试 | 原断言 | 新断言 | 为什么改 |
|---|---|---|---|
| `test_robotic_rules_split_preserves_full_set_and_relative_order` | `Counter(norm(ROBOTIC_RULES)) == Counter(norm(GENERIC) + norm(PROCUREMENT))`（GENERIC+PROCUREMENT 恰等于全集） | 采购侧仍逐条等于 ROBOTIC_RULES 采购子序列；GENERIC = 原通用子序列（保序）+ 尾部恰 2 条 wave1 规则（`舞台说明括号`/`换行规整`）；两个新标签不在 ROBOTIC_RULES 中 | Task 3 计划授权「新增规则只进 GENERIC_ROBOTIC_RULES」，GENERIC 不再与全集构成等量拆分，原等式按规格失效 |

其余 1001 条测试（含 `test_turn_policy_and_derobotize` 的 procurement 清洗锁定）零改动全绿。

### Wave 1 验证记录

- RED：`tests/inquiry/test_generic_dialogue_layer.py` 新增 7 测试，`Ran 16 tests, FAILED (failures=18)`
  （全部为舞台说明未剥离 / `\n` 未规整 / CORE 缺新条目的功能缺失，见提交说明）。
- GREEN：本文件 `Ran 16 tests ... OK`；全量 `.venv-agent/bin/python -m unittest discover
  -s tests/inquiry -p "test_*.py" -q` → `Ran 1002 tests ... OK (skipped=5)`；
  `check_repo.py test-hygiene` OK；python 桥 95 tests OK。
- 30 题难场景回归（`scripts/eval_hard_scenarios.py`）：`EVAL_DONE pass=28/30
  ttft_p50=446.0ms ttft_p95=722.0ms avg_chars=22.9 avg_jaccard=0.032 robotic_hits=0`。
  与历史运行持平（`data/reports/buyer-talk/` 记录的历史模式即 28/30，最好 30/30）；
  失败的 S11/S19 走 `build_chat_brain_prompt` + procurement 默认清洗——本波改动在该
  路径零影响，属模型波动（S19 为 docs/intent 已登记的历史偶发项），非回归。
- 云蝠基准对比评测：由主会话执行（避免与后台扩库抢配额），结果回填下表。

### V1 基线 vs Wave 1 分数对照表

> **TODO（占位）**：主会话跑完 `yunfu_eval.py --mode all --split all --track all
> --compare data/yunfu-benchmark/runs/v1-clean-baseline` 后回填：
> 总分 / Track A / Track B / dev / holdout / 现象标签热力表涨跌 / 过拟合预警结论
> / 精选前后逐字稿对比（diff_showcase.md 路径）。
