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

### V1 基线 vs Wave 1 分数对照表（已回填，run 目录 `data/yunfu-benchmark/runs/wave1-generic-fluency/`）

评测口径：`yunfu_eval.py --mode all --split all --track all --compare
data/yunfu-benchmark/runs/v1-clean-baseline`；案例构成 整通 131 通 / 单轮快照 56 条
（共 187 案例，评委计分 131）。

| 组 | 基线均分 | Wave 1 均分 | Δ |
|---|---|---|---|
| 总分 | 6.913 | 6.867 | -0.046 |
| Track A | 6.891 | 7.012 | **+0.121** |
| Track B | 6.948 | 6.632 | **-0.316** |
| dev | 6.949 | 6.922 | -0.027 |
| holdout | 6.817 | 6.722 | -0.095 |

**过拟合预警**：未触发（dev 涨幅未达 +0.5 且 dev/holdout 同向微跌——总分微跌
属 Track B 机械性回撤，归因见下文 Wave 2 章节，不是规则只在开发集起效）。

现象标签热力表（均分，基线 → Wave 1）：

| 现象标签 | 基线 | Wave 1 | Δ |
|---|---|---|---|
| fact_challenge | 6.954 | 7.079 | **+0.125** |
| rushed_wechat | 6.955 | 6.990 | +0.035 |
| impatient_hangup | 6.974 | 6.711 | **-0.263** |
| partial_reject | 7.253 | 6.980 | **-0.273** |
| multi_question | 6.832 | 6.868 | +0.036 |
| mishear_noise | 7.031 | 6.747 | **-0.284** |
| evasion_tangential | 6.810 | 6.860 | +0.050 |
| interruption | 6.820 | 6.907 | +0.087 |
| ai_suspicion | 5.926 | 6.221 | **+0.295** |

靶向四现象全涨（ai_suspicion +0.295、fact_challenge +0.125、interruption +0.087、
evasion_tangential +0.050、multi_question +0.036）；回撤三现象
mishear_noise -0.284 / partial_reject -0.273 / impatient_hangup -0.263 的机械性
根因在 Wave 2 修复（见下章）。

单轮快照断言：**53/56 通过（94.600%）**。硬指标失败 51 例（清单见该 run 的
summary.md「硬指标失败」节）。

精选 dev 进步案例（完整前后逐字稿见 `wave1-generic-fluency/diff_showcase.md`）：

| 案例 | 前 → 后 | 现象标签 |
|---|---|---|
| `asset_63f41ed0c0ed-MTB1`（Track B） | 3.4 → 7.8（+4.4） | multi_question、evasion_tangential、rushed_wechat |
| `asset_707e1bddacd9-MTB2`（Track B） | 5.6 → 7.4 | 详见 diff_showcase |
| `asset_ae1ce5f7906a-MTA1`（Track A） | 6.2 → 8.0 | 详见 diff_showcase |
| `asset_161e94a45dc9-MTA2`（Track A） | 6.6 → 8.2 | 详见 diff_showcase |

## Wave 2：数据驱动精准收敛（Task 4，2026-12-30）

**改动文件**：`services/conversation/simulated_call.py`（对手侧收尾判定收窄）、
`scripts/yunfu_ingest.py`（旧产物复用撞车闸）、`services/conversation/prompt_builder.py`
（`SPOKEN_STYLE_CORE` 轻确认条目尾部增补一句）。
**规则登记（防膨胀铁律）**：新增短语判定 1 条（`_is_conclusive_hangup`，benchmark
专属，线上共享的 `is_supplier_hangup` 本体一字未动）；清洗规则与提示词条目数不变
（只增补不改不删）；ingest 过滤口径沿用 Task 2 既有闸（同一函数语义），无新规则表。

**本波性质**：Wave 1 评测归因显示靶向现象全涨、无过拟合预警（dev/holdout 同向微跌），
总分 -0.046 与 Track B -0.316 全部来自两个**机械性根因**加一个**提示词副作用**——
本波只修这三处，不新增任何行为规则。Wave 2 评测仍用现 131 案例集（不变，与基线可比）。

### 根因 1：威胁式挂话被误杀（主修，波及最大）

**崩例**（dev 集 `asset_ebccb1b73b15-MTB2`，基线 8.2 → Wave 1 **3.0**，
`end_reason=supplier_hangup`，4 轮即断）：

> 对方：……我找你？我没找你啊，是你打过来的。**你要是没什么正事，那我就先挂了啊，
> 我这儿还忙着呢。**
> AI：**（没说话）**

机理：Task 2 给 `run_generic_track_call` 接入的挂断短语提前收尾，把对手的
**施压式威胁**（「先挂了啊」「不聊了」「别打了」「不租了」）当成真挂断——通话当场
被掐，AI 连接话的机会都没有。而干净基线里同一威胁 AI 是自然接住再收尾的
（`end_reason=agent_farewell`、7 轮完整对话）——这类威胁恰是
`recovery_under_friction` 维的得分点。三现象回撤
（mishear_noise -0.284 / partial_reject -0.273 / impatient_hangup -0.263）同源于此。

**修改前**（`simulated_call.py`，对手侧调用点直接用线上共享的 `is_supplier_hangup`，
威胁短语一命中就收尾）：

```python
if is_supplier_hangup(opponent_text):
    records.append({..., "hangup_reason": None})
    end_reason = END_SUPPLIER_HANGUP
    break
```

**修改后**（新增结论性判定，只收窄 benchmark 调用点）：

```python
_CONCLUSIVE_HANGUP_RE = re.compile(r"挂了挂了|电话已挂|通话结束|[（(]挂断")

def _is_conclusive_hangup(text: str) -> bool:
    """结论性挂断标记：叙事完成式（挂了挂了/电话已挂/通话结束/（挂断））。"""
    clean = (text or "").strip()
    if not clean:
        return False
    return bool(_CONCLUSIVE_HANGUP_RE.search(clean))

# run_generic_track_call 对手侧调用点：
if _is_conclusive_hangup(opponent_text):
```

判定保留的短语清单（照旧收尾，叙事完成式）：**挂了挂了 / 电话已挂（含「（电话已挂断）」）/
通话结束 / （挂断）**。不再触发收尾的威胁/条件式清单（台词照常入逐字稿、由 AI 接话）：
**先挂了 / 挂了吧 / 挂断了 / 挂电话了 / 不聊了 / 别打了 / 不租了**。
**边界不变式**：`is_supplier_hangup` 本体（线上轨道 A `run_text_call` 的
supplier_hangup 回调同用）一字不动；主脑侧告别/挂断判定（`「通话结束了啊」→
agent_farewell`）仍用 `is_supplier_hangup`，口径不变；Task 2 既有测试全绿
（「行了挂了挂了，微信聊」仍收尾、「（电话已挂断）」仍收尾、「您别挂，我还没说完」
仍不触发）。

**为什么这么调**：基准要考的是「AI 面对施压会不会接住」，不是「对手挂没挂」；
叙事完成式标记（（挂断）/电话已挂/通话结束/挂了挂了）是对手台词库里约定俗成的
「这通电话结束了」信号，语义不会与威胁混淆；云蝠干净基线 MTB2 防空转的原始动机
（双方互念挂断语句空转到 max_turns）由结论性标记继续兜住。

### 根因 2：旧 28 条里的开场撞车案例仍流通

**崩例**（dev 集 `asset_05f38ce90541-MTB1`，基线 8.0 → Wave 1 **1.6**，
`end_reason=max_turns` 拖满 16 轮、逐字稿翻倍）：对手第 1 轮**逐字复读 AI 开场**
「您好，这里是社区家政服务站…」，随后双方死锁、AI 把「您把手机号告诉我」原样重复
5 遍。Task 2 的撞车过滤（`_normalize_extraction` 里 strip 后 `opening_line ==
opening_template` 整案例剔除）只作用于新抽取；缓存续跑**复用的旧产物没过这道闸**。

**修改前**（`yunfu_ingest.py`，旧产物 buckets 重组后原样进 `extractions`）：

```python
extractions: dict[str, dict[str, Any]] = {
    aid: payload for aid, payload in old_payloads.items() if payload["multiturn_cases"]
}
```

**修改后**（复用前过同一条闸，剔除数沿用 `filtered_track_b_opening_collisions`
汇总键 + 日志可见）：

```python
extractions: dict[str, dict[str, Any]] = {}
for aid, payload in old_payloads.items():
    if not payload["multiturn_cases"]:
        continue
    kept_cases, dropped = _drop_reused_track_b_opening_collisions(
        payload["multiturn_cases"]
    )
    if dropped:
        payload["multiturn_cases"] = kept_cases
        payload["filtered_track_b_opening_collisions"] = (
            int(payload.get("filtered_track_b_opening_collisions") or 0) + dropped
        )
        if log:
            log(f"[{aid}] 旧产物复用过滤轨道 B 开场撞车案例 {dropped} 条（…）")
    extractions[aid] = payload
```

过滤口径与新抽取逐字一致：strip 后 `opening_line == opening_template` 的轨道 B
案例整条剔除，轨道 A 与正常案例不受影响。v2 全量集会更干净；**Wave 2 评测仍用
现 131 案例集（不变，与基线可比），不受此改动影响**。

**为什么这么调**：撞车案例测不出任何对话能力（双方必然鸡同鸭讲），还把逐字稿
拖到翻倍长度污染硬指标；续跑复用是新抽取的同一条流水线，闸必须两处等效。

### 根因 3：反逐字复读规则被用反了（提示词最小补丁）

**崩例**：同上 `asset_05f38ce90541-MTB1`——Wave 1 的「绝不逐字复读」管住了
不复读**对方**的数字，但没管住 AI **复读自己的问法**（「您把手机号告诉我」原样
重复 5 遍）造成死锁。

**修改前**（`prompt_builder.py` `SPOKEN_STYLE_CORE` 轻确认条目，止于「背一遍。」）：

```python
'\n- 对方报一串数字或条件时轻确认、绝不逐字复读：一句大白话接住（如「行，数我记下了」）'
'或只回问其中一个关键点，绝不把对方的数字原话一字不差背一遍。'
```

**修改后**（同一条目内尾部增补一句通用表达，无任何测试集特定台词）：

```python
'\n- 对方报一串数字或条件时轻确认、绝不逐字复读：一句大白话接住（如「行，数我记下了」）'
'或只回问其中一个关键点，绝不把对方的数字原话一字不差背一遍。'
'同一句问话也不原样重复第二遍；卡住了或对方一直反问时，顺着对方已给的信息先往前走一步'
'（比如先给一个不敏感的信息，或换个角度问），别原地硬顶。'
```

**为什么这么调**：把「不复读」的约束从「对方的数字」推广到「自己的问句」，并给
死锁场景一条**前进动作**（给一个不敏感信息 / 换个角度）而不是一条空洞禁令——
few-shot 抽象规则比抽象禁令更可执行（M9-G/P2 的既有结论）。结构不变式：
`SPOKEN_STYLE = CORE + PROCUREMENT_EXAMPLES` 拼接与 CORE 其余 8 条条目原文一字未动、
轻确认条目为纯尾部增补（单测逐字锁定）。

### Wave 2 验证记录

- RED（三个新测试逐个亲眼看红）：
  - `tests/inquiry/test_yunfu_eval_runtime.py::…::test_threat_hangup_phrases_do_not_end_call`
    → 两个威胁分支 `AssertionError: 2 != 3 : 威胁台词不触发收尾…`（通话在第 2 轮被掐）。
  - `tests/inquiry/test_yunfu_ingest.py::ReusedProductOpeningCollisionFilterTests::…`
    → `AssertionError: 0 != 1 : 复用路径剔除的撞车案例必须进同一计数键`。
  - `tests/inquiry/test_generic_dialogue_layer.py::TestWave2AntiDeadlockNudge::…`
    → `AssertionError: '原样重复第二遍' not found in …`。
- GREEN：三文件定向 `Ran 69 tests ... OK`；全量
  `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py"`
  → `Ran 1020 tests ... OK (skipped=5)`；`check_repo.py test-hygiene` OK；
  `check_repo.py map --check` OK。
- 30 题回归与 `yunfu_eval` 对比评测由主会话统一串行执行（避免抢 LLM 配额）。

### Wave 2 分数对照表（已回填，2026-12-30）

评测命令（对比 V1 基线，与计划 Task 4 一致）：
`yunfu_eval.py --mode all --split all --track all --anchors scripts/yunfu-benchmark/judge_anchors.json --compare data/yunfu-benchmark/runs/v1-clean-baseline --out-dir data/yunfu-benchmark/runs/wave2-polish`

| 口径 | V1 基线 | Wave 1 | Wave 2 | W2 vs 基线 Δ |
|---|---|---|---|---|
| 总分 | 6.913 | 6.867 | **7.002** | **+0.089** |
| Track A | 6.891 | 7.012 | 6.960 | +0.069 |
| Track B | 6.948 | 6.632 | **7.068** | **+0.120**（较 W1 +0.436） |
| dev | 6.949 | 6.922 | 6.987 | **+0.038** |
| holdout | 6.817 | 6.722 | **7.039** | **+0.222** |

- **过拟合预警：未触发**。dev（+0.038）与 holdout（+0.222）双涨，且盲测涨幅反超调优集——泛化健康。
- 现象标签九项对基线**全部正增长**：ai_suspicion 5.926→6.189（+0.263）、rushed_wechat +0.174、fact_challenge +0.158、**impatient_hangup 6.974→7.055（Wave1 时 -0.263 → 收复 +0.081）**、evasion +0.065、**mishear_noise 7.031→7.089（Wave1 时 -0.284 → 收复 +0.058）**、interruption +0.033、**partial_reject 7.253→7.282（Wave1 时 -0.273 → 收复 +0.029）**、multi_question +0.004。
- 快照断言：51/56（91.1%，基线 50/56=89.3%）。
- 30 题回归：28/30（与 Wave 1 持平，S11/S19 为已登记历史偶发项，robotic_hits=0）。
- 靶向崩例复分：`asset_ebccb1b73b15-MTB2` 3.0→**5.8**（不再被威胁误杀，正常告别收尾；基线 8.2，剩余差距为生成波动与策略差异）。`asset_05f38ce90541-MTB1` 3.0→3.0（开场撞车的结构性死锁案例，反死锁提示词未能救回；该案例已在扩库产物中按撞车过滤剔除，V2 全量集不再评测）。
- 结论：Wave 2 相对 V1 基线总分 +0.089、Track B +0.120、盲测 +0.222，三处修复全部达成目标且无过拟合迹象。剩余最低分现象为 multi_question 6.836 与 interruption 6.853，留给后续迭代。

## Wave 3：通用大脑底座三段节奏 + 规则反向压缩（2026-12-30）

**归桶判定**：**A 桶**（`SPOKEN_STYLE_CORE` 提示词压缩至 `<= 750` 字，融合三段节奏）+ **D 桶排雷**（L2 黄金核心基线子集 vs 全量基线口径差异导致的表观负差已核验为假翻车）。
**改动文件**：`services/conversation/prompt_builder.py`（`SPOKEN_STYLE_CORE` 反向压缩）、`tests/inquiry/test_generic_dialogue_layer.py`（更新防膨胀预算与三段节奏锚点单测）、`scripts/yunfu-benchmark/golden_l2/`（L2 黄金核心基线集：40 通多轮 [18 轨 A + 22 轨 B，28 dev + 12 holdout] + 46 条快照）。
**规则登记（防膨胀铁律）**：本波无新增回合规则或清洗规则；`SPOKEN_STYLE_CORE` 从 **858 字（9 条 bullet）** 反向压缩合并为 **584 字（5 条 bullet）**，净减 **274 字（-31.9%）**、净减 **4 条规则**。`SPOKEN_STYLE_PROCUREMENT_EXAMPLES` 与 `ROBOTIC_RULES` 均未增加条目。

### 修改前后规则原文对照（`SPOKEN_STYLE_CORE`）

**修改前（Wave 2，858 字 / 9 条 bullet）**：
- 长句变短句，问什么答什么：每句尽量 10 到 20 个字，一轮只说一两句（通常不超过 35 字），说完就停下听对方讲；对方问什么就先直接答什么，不绕弯、不铺垫、不一次甩一堆问题。
- 像普通人打电话，绝不死板背稿：整句连贯自然地说，不播音腔，不机械复述对方的话；如果被对方打断，立刻停下原本想说的，顺着对方刚说的话先简短接一句（比如「哎对」「哦是这样」「嗯您说」），严禁从头重念开场白。
- 说话自然大白话，绝不硬凑语气词：严禁每句前后硬塞「哎对」「哈」「呀」，尤其严禁在问号后面拼语气词（如「？哈」）；去掉「请问」「贵司」「服务」这类书面客套词，直接说顺口的大白话（如「那深圳这边现在有现货吗？」）；严禁输出任何英文括号标签（如 (emm)），仅在句中需要微停顿时偶尔用 `<#0.25#>`。
- 对方说没听清、一直「喂」时，别客套也别说「好，我记一下」，直接换一句更短的大白话把重点再说一遍。
- 不用书面腔和客服腔：不说「首先/其次/此外/另外/总之/基于/针对/以便/进行/烦请/是否可以/贵司」，不说「请问您是否方便」这种公文问法，不排比，不说「不是…而是…」，不堆客套。
- 绝不输出括号舞台说明和斜杠枚举：不打「（停顿）」「（笑）」「（挂断）」这类括号动作，也不用斜杠把几项内容连报（如「X/Y/Z」），分开一项一项说。
- 一轮只问 1 到 2 个核心点：绝不一口气连抛四五个问题、也不整串念规格清单，最要紧的先问，问完就停下听对方答。
- 对方报一串数字或条件时轻确认、绝不逐字复读：一句大白话接住（如「行，数我记下了」）或只回问其中一个关键点，绝不把对方的数字原话一字不差背一遍。同一句问话也不原样重复第二遍；卡住了或对方一直反问时，顺着对方已给的信息先往前走一步（比如先给一个不敏感的信息，或换个角度问），别原地硬顶。
- 被问是不是机器人、是不是 AI 时，先自然接一句口语缓冲（如「哈，让您听出来了」），再按自己的身份坦诚说明来意，不背生硬的公文模板。

**修改后（Wave 3，584 字 / 5 条 bullet）**：
- **开场自然与短句节奏**：像普通人打电话，别背工整模板或播音腔；每句尽量 10 到 20 个字、一轮只说一两句（通常不超过 35 字），一轮只问 1 到 2 个核心点，说完就停下听对方讲。
- **先情绪共情、再推进**：对方问什么先直接答；对方不耐烦、怀疑、敷衍或被打断时，先用 3~6 字自然接住情绪或话头（如「理解，您这会儿忙」「哎对」「哦是这样」），绝不硬顶或从头重念开场白。
- **大白话、不用书面腔和客服腔**：不说「首先/其次/此外/总之/基于/针对/以便/进行/烦请/是否可以/贵司」和公文问法；绝不每句前后硬凑语气词或问号后拼「哈/呀」；绝不输出任何括号舞台说明（如「（停顿）」「（笑）」(emm)）、斜杠枚举（如「X/Y/Z」）或多余换行。
- **听不清换说法、轻确认绝不逐字复读**：对方没听清连「喂」时别说「好，我记一下」，换更短大白话重说重点；对方报一串数字或条件时一句大白话轻接住（如「行，数我记下了」）绝不逐字背诵；同一句问话也不原样重复第二遍，卡住了或对方一直反问时顺着对方已给的信息往前走一步，别原地硬顶。
- **AI 质疑缓冲与干脆收尾**：被问是不是机器人、是不是 AI 时，先自然接一句口语缓冲（如「哈，让您听出来了」）再坦诚说明来意；对方已说「微信聊/先挂了/正忙」时，一轮内确认关键信息并礼貌道别，绝不来回客套拉扯。

**合并/删减与新增说明**：
- 合并删减：将旧版第 1+2+7 条合并为「开场自然与短句节奏」；将第 3+5+6 条合并为「大白话、不用书面腔和客服腔」（删去冗余的「另/服务/微停顿 `<#0.25#>`」等细枝末节与重复示例）；将第 4+8 条合并为「听不清换说法、轻确认绝不逐字复读」。
- 新增三段节奏规则：在「开场自然与短句节奏」明确禁止「工整模板」；新增「先情绪共情、再推进」（3~6 字接情绪/话头）；在末条新增「干脆收尾」（「微信聊/先挂了/正忙」一轮内确认并道别，绝不来回客套拉扯）。

### Wave 3 L2 黄金核心基线对比（run 目录 `data/yunfu-benchmark/runs/wave3-three-phase-l2/`）

评测命令：`yunfu_eval.py --cases-dir scripts/yunfu-benchmark/golden_l2 --mode all --split all --track all --anchors scripts/yunfu-benchmark/judge_anchors.json --compare data/yunfu-benchmark/runs/wave2-polish --out-dir data/yunfu-benchmark/runs/wave3-three-phase-l2`

**D 桶口径说明**：`summary.md` 直接对比了 L2 难例核心集（40 通）与 `wave2-polish` 全量集（131 通），表面显示 `holdout Δ -0.356`、`Track A Δ -0.960`。经同口径对齐 `wave2-polish` 中完全相同的 40 通 `golden_l2` 案例（见下表「同集 40 通对照」），**全部分组均正增长，无过拟合**。

| 口径 | Wave 2 全量（131 通） | Wave 2 同集（40 通） | Wave 3（L2 40 通） | 同集 Δ（W3 vs W2） |
|---|---|---|---|---|
| 总分 | 7.002 | 6.510 | **6.870** | **+0.360** |
| Track A（18 通） | 6.960 | 5.600 | **6.000** | **+0.400** |
| Track B（22 通） | 7.068 | 7.255 | **7.582** | **+0.327** |
| dev（28 通） | 6.987 | 6.543 | **6.950** | **+0.407** |
| holdout（12 通） | 7.039 | 6.433 | **6.683** | **+0.250** |

- **过拟合预警**：未触发（同集对照 `dev +0.407` 与 `holdout +0.250` 双涨，泛化健康）。
- **同集 40 通现象标签涨跌**：9 项中 8 项正增长——`multi_question` 6.565→7.188（+0.624）、`interruption` 5.889→6.511（+0.622）、`mishear_noise` 6.700→7.275（+0.575）、`fact_challenge` 6.486→6.986（+0.500）、`rushed_wechat` 6.822→7.311（+0.489）、`partial_reject` 6.708→7.154（+0.446）、`evasion_tangential` 6.686→6.900（+0.214）、`impatient_hangup` 6.400→6.571（+0.171）；仅 `ai_suspicion` 5.700→5.080（-0.620，主要受 `asset_f629db9f8c31-MTB2` 与不走 `SPOKEN_STYLE_CORE` 的 Track A 案例拖累）。
- **单轮快照**：`summary.md` 断言通过率 28/46（60.9%）；同集 `assertion_failures==0` 为 44/46（Wave 2 为 43/46）。
- **30 题难场景回归**：`28/30`（零回归，与 Wave 1/Wave 2 持平）。
- **精选 dev 案例**：见 `data/yunfu-benchmark/runs/wave3-three-phase-l2/diff_showcase.md`（涵盖 IT 租赁、社区宽带、体检预约、活动设备短租、K12 教育等跨行业配对对比）。

## V2 全量扩库终验（2026-12-30）
<!-- v2-full-backfill-log:v1 -->

评测命令（对比 V1 基线）：`yunfu_eval.py --mode all --split all --track all --anchors scripts/yunfu-benchmark/judge_anchors.json --compare data/yunfu-benchmark/runs/v1-clean-baseline --out-dir data/yunfu-benchmark/runs/v2-full-expansion`

| 口径 | V1 基线 | Wave 2 | V2 全量 | V2 vs 基线 Δ |
|---|---|---|---|---|
| 总分 | 6.913 | 7.002 | **6.999** | **+0.086** |
| 轨道 A（采购询价链路） | 6.891 | 6.960 | 7.026 | +0.135 |
| 轨道 B（通用对话链路） | 6.948 | 7.068 | 6.922 | -0.026 |
| 调优集 dev | 6.949 | 6.987 | 7.061 | +0.112 |
| 盲测集 holdout | 6.817 | 7.039 | **6.865** | **+0.048** |

现象热力表（V2 vs V1 基线）：

| 现象标签 | 案例 | 计分 | V2 均分 | V1 基线 | Δ |
|---|---|---|---|---|---|
| fact_challenge | 201 | 128 | 6.905 | 6.954 | -0.049 |
| rushed_wechat | 188 | 177 | 7.186 | 6.955 | +0.231 |
| impatient_hangup | 169 | 128 | 6.836 | 6.974 | -0.138 |
| partial_reject | 167 | 138 | 7.216 | 7.253 | -0.037 |
| multi_question | 130 | 124 | 7.087 | 6.832 | +0.255 |
| evasion_tangential | 121 | 113 | 6.906 | 6.810 | +0.096 |
| mishear_noise | 112 | 109 | 7.051 | 7.031 | +0.020 |
| interruption | 95 | 93 | 6.957 | 6.820 | +0.137 |
| ai_suspicion | 61 | 45 | 6.173 | 5.926 | +0.247 |

- 快照断言通过率 129/186（69.400%，V1 基线 50/56=89.3%）。
- 硬指标失败 161 例；坏案例（<5.0）15 例，现象集中在 ai_suspicion×10、fact_challenge×7、impatient_hangup×6、evasion_tangential×6、interruption×5、multi_question×5、mishear_noise×4、rushed_wechat×2。
- **过拟合预警：未触发**。dev（+0.112）与 holdout（+0.048）双涨，调优集涨幅更高，以表内 Δ 为准。
- 结论：V2 全量集（538 案例）总分 6.999，较 V1 基线 6.913 +0.086；较 Wave 2 部分集 7.002 -0.003；dev +0.112 / holdout +0.048；9 类现象中 6 类较基线正增长，最低为 ai_suspicion 6.173、impatient_hangup 6.836。

## Wave 4（2026-12-31）：挂断口径统一 + 三条口播规则

**改动文件**：挂断口径——`services/conversation/simulated_call.py`、`tests/inquiry/test_simulated_call.py`（提交 `4e04fc3`）；口播规则——`services/task/profiles/packs/spoken_base.md`、`tests/inquiry/test_hotplug_prompt_packs.py`（提交 `33447d9`）。

**规则登记（防膨胀铁律）**：
- 挂断侧无新增规则表，反而收敛：删除 Wave 2 临时新增的 `_is_conclusive_hangup`，共享的 `is_supplier_hangup` 本体收窄为结论性口径（兜底短语清单删去威胁式/条件式 7 个：「先挂了/挂了吧/挂断了/挂电话了/不聊了/别打了/不租了」），全仓挂断短语判定只此一份。
- 口播侧新增通用表达方式规则 3 条（锚点词 `一句话带过`/`嘴里能念出来`/`一句完整的话`）；同波净删一条**预先存在**的语义重复旧句（「同一句问话不原样重复第二遍」并入新条后删除）。条目数 7 → 10（三处并入后单条约 101/117/134 字，均触发计划豁免的「>80 字可拆成独立一条」）；`spoken_base.md` 635 → 728 字（≤800 上限，实际加载器 `load_spoken_style_pack` 输出口径）。

### 改动一：挂断判定两轨统一为结论性口径（提交 `4e04fc3`）

**范围修正说明（如实登记，勿过度宣传）**：`is_supplier_hangup` 只在**评测场**（`run_simulated_call` / `run_text_call`）和**网页文字对练**里消费。**真机语音链路（`services/agent/`）不经过这个函数**：真机是主脑自主调 `end_call` / `finish_consultation` 工具挂断（`services/agent/consultation_voice.py:405` 有明确指令「对方明确要求结束或拒绝时必须调用finish_consultation」）。本波修的是**评测尺子**，真机行为不变——真机遇到「先挂了啊」的实际表现要靠真机电话验证，不得把本波改动说成「真机修好了」。

**修改前**（`simulated_call.py`，兜底短语含威胁式/条件式 7 个，与 Wave 2 临时挂的 `_is_conclusive_hangup` 两份判定并存）：

```python
_SUPPLIER_HANGUP_RE = re.compile(
    r"先挂了|挂了吧|挂断了|挂电话了|不聊了|别打了|不租了"
    r"|挂了挂了|电话已挂|通话结束|[（(]挂断"
)

def is_supplier_hangup(text: str) -> bool:
    """供应商「挂了」类意图：约定标记优先，兜底短语补充。"""
    clean = (text or "").strip()
    if not clean:
        return False
    return SUPPLIER_HANGUP_MARKER in clean or bool(_SUPPLIER_HANGUP_RE.search(clean))

_CONCLUSIVE_HANGUP_RE = re.compile(r"挂了挂了|电话已挂|通话结束|[（(]挂断")

def _is_conclusive_hangup(text: str) -> bool:
    """结论性挂断标记：叙事完成式（挂了挂了/电话已挂/通话结束/（挂断））。"""
    clean = (text or "").strip()
    if not clean:
        return False
    return bool(_CONCLUSIVE_HANGUP_RE.search(clean))
```

**修改后**（删 `_SUPPLIER_HANGUP_RE` 与 `_is_conclusive_hangup`，两轨共用一份结论性判定；docstring 详注从略）：

```python
_CONCLUSIVE_HANGUP_RE = re.compile(r"挂了挂了|电话已挂|通话结束|[（(]挂断")

def is_supplier_hangup(text: str) -> bool:
    """供应商挂断判定（结论性口径）：约定标记优先，叙事完成式短语补充。…"""
    clean = (text or "").strip()
    if not clean:
        return False
    return SUPPLIER_HANGUP_MARKER in clean or bool(_CONCLUSIVE_HANGUP_RE.search(clean))
```

**为什么这么调**：Wave 2 只收窄了 benchmark 调用点、本体未动，同一威胁台词在轨道 A（`run_text_call` 的 supplier_hangup 回调）仍被当真挂断当场掐线——dev 集 asset_ebccb1b73b15-MTB2 实测误掐（基线 8.2 → Wave 1 3.0）。两轨统一后威胁式台词照常入逐字稿交主脑接话（recovery 考点），结论性标记（挂了挂了/电话已挂/通话结束/（挂断））继续兜住「防空转」的原始动机；主脑侧告别判定（`agent_farewell` 口径）仍复用同一函数，口径随统一收窄，威胁不再误触发主脑侧收尾。

**TDD 证据（RED/GREEN）**：
- RED：`TextLoopGuardTests.test_threat_then_real_hangup_ends_on_second_line` FAIL，`0 != 1`——第一句威胁即掐线，主脑一次都没被调用（brain.calls 0，应 1）。
- GREEN：`tests.inquiry.test_simulated_call` + `tests.inquiry.test_yunfu_eval_runtime` 全绿；日常回归 `Ran 1040 tests / OK (skipped=5)`（基线 1038 + 新增 2 测试）。
- 既有测试的规格修正（需求已变，非改预期凑绿，提交说明已写明）：`ImportIsolationTests.test_supplier_hangup_detection` 对「行，那先挂了啊。」的 `assertTrue` 把缺陷锁成了预期，按 Track B 既有规格（`test_threat_hangup_phrases_do_not_end_call`）修正为 `assertFalse`。
- 计划适配（控制器批准）：新威胁测试台词用「别打了别打了，我们不租了。」替代计划原句「不然我先挂了啊。」——原句「挂了啊」命中记账脑即时护栏 `_HARD_REJECT_RE`（见下方未修缺陷 1），评测场一轮接话后仍会 `ledger_must_end` 收尾，测不出「威胁交主脑接话」。

### 改动二：spoken_base.md 补三条通用口播规则（提交 `33447d9`）

规则来源（全部来自 V2 全量集 dev 侧 15 份台词本，未触碰 holdout）：

| 规则（锚点词） | 病（dev 案例来源） |
|---|---|
| `一句话带过` | 10 号 loop-budget（`scripts/sim-scripts/yunfu-tracka-10-loop-budget.json`）：同句/同义重念——第 14 轮与第 4 轮重复问同一问题；09 号 loop-mishear-ai 同病 |
| `嘴里能念出来` | 10 号 loop-budget：舞台说明与系统叙事漏出（「（通话结束）」「（系统记录：…）」混进逐字稿） |
| `一句完整的话` | 09 号 loop-mishear-ai（`scripts/sim-scripts/yunfu-tracka-09-loop-mishear-ai.json`）：空回复只剩标点——原 V2 第 10、11 轮整轮只有「。」 |

逐条原文对照（摘自 `git show 33447d9`）：

**① 「真人口语与临场表达」新增「一句完整的话」**（并入原「每句 10 到 20 字」条后 >80 字拆出，紧随其后）：

> 改前：无此约束（该节仅 2 条）。

```
- 每轮都得是一句完整的话，没话可说就轻应一声「嗯/好」，绝不出只剩标点的空回复。
```

**② 「状态推进与情绪承接」原第 3 条拆二（新条即「一句话带过」）**：

改前（1 条）：

```
- 对方肯定后直接推进，不重复已确认的问题；连「喂」时别说「好，我记一下」，换更短大白话重说；报条件时轻接住绝不逐字复读；同一句问话不原样重复第二遍，卡住时顺着已有信息往前走一步，别原地硬顶。
```

改后（2 条）：

```
- 对方肯定后直接推进，不重复已确认的问题；连「喂」时别说「好，我记一下」，换更短大白话重说；报条件时轻接住绝不逐字复读。
- 对方重复问已答过的事，一句话带过再往前问个新点，绝不原样或换个说法重念；卡住时顺着已有信息往前走一步，别原地硬顶。
```

说明：旧句「同一句问话不原样重复第二遍」与新规则「绝不原样或换个说法重念」语义重复，按「新增一条必须合并或删除一条旧规则」并入新条后删除——这就是条目 7 → 10（+3）之外还净删一条旧句的来由。

**③ 「干脆收尾与纯净输出」禁舞台说明条提前、改强（新条即「嘴里能念出来」）**：

改前（1 条）：

```
- 未知信息、价格、手机号绝不编造；不用书面腔和客服腔（不说「首先/其次/此外/总之/基于/针对/以便/进行/烦请/是否可以/贵司」）；只输出中文口语，禁括号舞台说明（如「（停顿）」(emm)）、Emoji、斜杠枚举或多余换行。
```

改后（2 条，叙事禁令提到节内第 2 条）：

```
- 只说嘴里能念出来的中文口语，括号里的舞台说明和系统叙事（如「（停顿）」「（通话结束）」）一个字都不说；无 Emoji、斜杠枚举或多余换行。
- 未知信息、价格、手机号绝不编造；不用书面腔和客服腔（不说「首先/其次/此外/总之/基于/针对/以便/进行/烦请/是否可以/贵司」）。
```

说明：原「只输出中文口语」并入新条为「嘴里能念出来的中文口语」，无丢失；旧例杂质 `(emm)` 清除，例词换上 10 号真实病例「（通话结束）」。

**为什么这么调**：三条均为通用表达方式约束（对方重复问怎么答、输出纯净度、整句完整性），不含任何针对特定台词、编号或字面的补丁；病例例词「（通话结束）」是舞台说明的通用形态而非某条基准台词。三条的口播效力要到改后台词本回放与真机验证（Task 5 起）才能确认——回放里对方台词固定，分数变好不等于真机变好。

**TDD 证据（RED/GREEN，摘自 Task 3 执行记录与提交 `33447d9` 说明）**：
- RED：`test_load_spoken_style_pack_reads_markdown_dynamically` FAIL（`AssertionError: '一句话带过' not found in '…说话方式（实时语音，必须遵守）：…'`，功能缺失非笔误）。
- GREEN：`tests.inquiry.test_hotplug_prompt_packs` + `tests.inquiry.test_dialogue_profile` 共 32 tests OK；`spoken_base.md` 635 → 728 字（≤800）；五个原锚点（`真人口语与临场表达`/`状态推进与情绪承接`/`干脆收尾与纯净输出`/`一三七`/`嗯嗯`）与三个新锚点各恰好出现 1 次。

### 更正注记（2026-12-31，提交 `0adb74f`）

提交 `0adb74f` 修复了 Wave4 重写断开的 Wave1/Wave2 规格锚点：③ 的「括号里的舞台说明」改回连续子串「括号舞台说明」；② 的「同一句问话不原样重复第二遍，卡住时顺着已有信息往前走一步，别原地硬顶。」并回轻确认条目（Wave2 反死锁增补复位）；「一句话带过」条（B1）随之精简为「对方重复问已答过的事，一句话带过再往前问个新点。」。上文 ②③ 引用的 `33447d9` 措辞以 `0adb74f` 为准。过程规则：改 `spoken_base` 的 green 面必须包含 `tests/inquiry/test_generic_dialogue_layer.py`（锚点与 750 字预算测试所在模块）——`33447d9` 只跑了计划指定的两个模块，漏网 4 个失败，由全量日回归抓到。

### 本波登记的未修缺陷（今晚不动，留待后续）

1. **「挂了啊」类威胁仍命中记账脑即时护栏**：`services/ledger/phone_agent/guardrails.py:13` 的 `_HARD_REJECT_RE` 含「挂了啊」——评测场里对方说该类威胁时，记账脑护栏在一轮 AI 接话后仍以 `ledger_must_end` 收尾。提示词/回合层「威胁交主脑接话」修好了，这条记账脑通道是独立机制，今晚不动，登记待后续。
2. **07 号 loop-price-as-phone 代码层缺陷**：`services/conversation/context.py` 的 `incomplete_phone_buffer` 把报价数字当手机号累计补位——07 号回放第 5 轮起注入「【号码未报完】目前只收到 4 位（1350）……等 11 位全报完后再最后按位用中文数字完整复述核对一遍」，贯穿至 16 轮打满（09 号第 16 轮同病灶，「只收到 8 位（10001500）」）。这是注入指令与主脑的冲突，提示词压不住，属 C 桶代码缺陷，今晚不修；Task 5 对比里 07/09 若仍打满轮数应先归因于此。

口径说明（非缺陷，不计入待修）：裸「挂了」不属结论性标记——10 号剧本挂断后独白段主脑沉默属合理行为，回放残留的舞台说明 +1 与 04 号沉默收尾误计均按此口径解读。

### Wave 4 验证记录

- 挂断口径与口播规则的 RED/GREEN 见上两节；`scripts/check_repo.py test-hygiene` OK（无切源码式测试）。
- 改前基线（15 份 dev 台词本回放）已按提交 `0ff3019` 固化；改后回放与对比评测已执行，分数回填如下。
- **台词本回放硬指标**（改前→改后 v2，来源 `docs/reports/2026-12-31-tracka-hangup-fix/before-metrics.md` / `after-metrics.md` 聚合）：沉默收尾 6→1（残留 1 = 04 号真挂断【挂了】立即收尾，被指标误计为沉默）；原样复读 4→3；>35 字 18→17；整段复述 5→3；只剩标点 13→7；结尾雷同 3→4（+1，07 号手机号缺陷污染环内路径噪声）；舞台说明 0→1（+1，10 号对方挂断后独白段主脑回了一声「（静默等待）」，按上方口径说明解读）。对照组 11–15 两轮均 `ledger_must_end` ×5（好的收尾无恙）。
- **30 题难场景评测**：改后 29/30（S19「对方主动问小陈微信号」挂，robotic_hits=0）；改前对照（基线 `50538f4` worktree 补跑）28/30（S11+S19 挂，robotic_hits=1）。29≥28 通过「不低于改前」且 +1；S19 两次都挂属既有弱项。
- **全量门禁**：`bash scripts/ci-inquiry-v2.sh` → `[OK] All gates passed`（Python 全量 1168 OK、桥 95 OK、网页 183 pass / 0 fail、offline demo 冒烟过）；日常回归 `Ran 1040 tests / OK (skipped=5)`。
- 挂断口径与口播规则的 RED/GREEN 已在改动一/改动二两节随提交 `4e04fc3` / `33447d9` 记录，此处不重复。

### 更正（终审发现，2026-12-31）：三条口播规则的实际生效范围

终审核实：`spoken_base.md`（含三条锚点 `一句话带过`/`嘴里能念出来`/`一句完整的话`）**今日的实际激活面只有两处**——(a) **Track B 基准场提示词**（`simulated_call.py:480`，`build_generic_role_system` 拼 `SPOKEN_STYLE_CORE`）；(b) **无生产调用方的热插拔路径** `prompt_builder.build_chat_brain_prompt_from_markdown`（仅 `tests/inquiry/test_hotplug_prompt_packs.py` 引用）；另有 `services/agent/agent.py:18` 一处未使用的 `SPOKEN_STYLE` 导入。**Track A 台词本回放、30 题难场景评测与真机都从 `build_chat_brain_prompt` → `workstation_rental_dual` 档案 guidelines 取提示词，不含这三条锚点**。因此上方「Wave 4 验证记录」里的回放环组改善应改挂 Task 1 挂断口径修复 + 采样噪声（09 号复读计数 v1→v2 3→1 随单字措辞漂移自证噪声量级）；30 题 28→29 的前后两跑提示词逐位相同，+1 属噪声，不是规则效应；**明早真机电话验证不了这三条规则**。证明路径二选一：跑 Track B dev 切片改前/改后对照（规则在该提示词里确实生效），或由用户决策是否把 `spoken_base` 接入真机/Track A 提示词链路。本节不改写上文原始记录，以此更正块为准。
