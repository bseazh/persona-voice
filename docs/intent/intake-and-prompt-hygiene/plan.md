# Plan: AI 解析口语化升级、核心 Goal 减法与提示词/架构索引收口

Status: accepted · Date: 2026-12-21
Reviewed by: 产品/业务负责人 · Accepted by: 用户在 `/grill-me` 第 4 题明确授权直接执行

方案依据：`docs/intent/intake-and-prompt-hygiene/spec.md`

---

## Baseline and upstream anchors

| 锚点 | 修订/基线 | 确认依据 | 执行依赖或集成条件 |
|---|---|---|---|
| 当前代码 | `main@07272b3` + `human-like-dialogue` 已验收工作区 | 2026-12-21 只读扫描 | — |
| Spec | `docs/intent/intake-and-prompt-hygiene/spec.md` | `Status: accepted` | — |

---

## Files that change

| 状态 | 文件/预计落地区域 | 动作 | 所有者/来源 | 为什么 | 执行前核对 |
|---|---|---|---|---|---|
| existing | `services/conversation/de_robotize.py` | 修改 | 本任务（R3） | 合并 `TurnReadStreamFilter` 与 `strip_turn_read_tag`，统一作为「输出流清洗」单文件 | 文件存在 |
| existing | `services/conversation/stream_filter.py` | 删除 | 本任务（R3） | 已并入 `de_robotize.py`，践行「如无必要、勿增实体」 | 确认全仓引用已迁移 |
| existing | `services/conversation/turn.py` | 修改 | 本任务（R3） | 将 `stream_filter` 导入改为 `de_robotize` | 文件存在 |
| existing | `services/conversation/turn_mode.py` | 修改 | 本任务（R3） | 将 `stream_filter` 导入改为 `de_robotize`；修复 `buyer_short` 结尾「的的」边界 | 文件存在 |
| existing | `services/agent/consultation_voice.py` | 修改 | 本任务（R3） | 将 `stream_filter` 导入改为 `de_robotize` | 文件存在 |
| existing | `services/conversation/rules.py` | 修改 | 本任务（R3） | `HELLO_STEP3_WECHAT_HANGUP` 改为同事微信联系口径，清除「用这个号加您」 | 文件存在 |
| existing | `services/conversation/text_sim.py` / `live_session.py` / `call_loop.py` | 修改 | 本任务（R3） | 清除文字侧兜底开场白中的「贵司」 | 文件存在 |
| existing | `services/task/main_agent/intake.py` | 修改 | 本任务（R1） | DeepSeek 编译/澄清提示词加 human-zh 口语规则；清掉兜底「贵司」；增加人设姓氏提取覆盖 `buyer_facts` | 文件存在 |
| existing | `services/task/profiles/plc_replacement.json` | 修改 | 本任务（R2） | `invoice_support` 精简为「能否开专票 / 对了，你们能开专票吗？」 | 文件存在 |
| new-by-this-task | `docs/ARCHITECTURE_INDEX.md` | 新增 | 本任务（R4） | 文件级职责索引 + 提示词 3 点归属表 + 防膨胀检查单 | `docs/` 目录存在 |
| existing | `AGENTS.md` / `README.md` | 修改 | 本任务（R4） | 加入「如无必要、勿增实体」规范与 `docs/ARCHITECTURE_INDEX.md` 入口链接 | 文件存在 |
| existing | `tests/inquiry/test_stream_filter.py` / `test_plc_intake.py` / `turn_equivalence_golden.json` | 修改 | 本任务 | 更新导入路径、新增 `intake` 口语化与姓氏提取测试、按需同步 golden | 文件存在 |

---

## Order of work

1. 合并 `stream_filter.py` 进 `de_robotize.py` 并删除旧文件，更新全部导入点。
2. 清理 `rules.py`、`turn_mode.py`、`text_sim.py`、`live_session.py`、`call_loop.py` 中的残余硬编码。
3. 升级 `services/task/main_agent/intake.py` 与 `services/task/profiles/plc_replacement.json`（口语化约束 + 核心 Goal 减法 + 人设姓氏抽取）。
4. 新增 `docs/ARCHITECTURE_INDEX.md`，更新 `AGENTS.md` 与 `README.md`。
5. 补齐行为测试并跑通全量 Python 回归、30 题难场景回归与 Web 测试。

---

## Proof
- `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
- `.venv-agent/bin/python scripts/eval_hard_scenarios.py`
- `node --test web/tests/*.test.mjs`
