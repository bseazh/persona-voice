# persona-voice 项目长期备忘

## 重构方向（2026-12-09 用户确定）

- 目标结构：17 个模块收成 8 个。通话循环（原 M3+M4+M6）、记账脑（M2）、语音与线路（M5+M11）、询价任务（M1+M7+M8+M9）、核验与交付（M10）、工作台（M12）、通话档案与记忆（M15+M16）、评测与发布（M13+M14+M17）。
- 节奏：分三步上线，每步可单独回滚。① 真机循环可测并收规则清单；② 统一状态和日志、打通通话编号；③ 搬目录并删除冗余。
- 重构期间暂停新功能。名单导入、录音进工作台、自动打分、供应商记忆等都排在三步之后。
- 记忆、日志、自评三个系统只留接口，先打通通话编号贯穿和上下文统一拼装。
- 回合规则先收清单再删，目标 10 条以内。
- 允许删除的代码：旧六步工作台、已下线语音路线（含 qwen-realtime）、旧版提示词与单脑分支、跨行业能力。

## 架构与接口契约（2026-12-09 访谈确认）

- 详细内容在 `docs/refactor-spec.md`（决策点 D-001 到 D-005）和 `docs/refactor-plan.md`。
- 回合函数分三层：回合决策、回合执行、音频层。代码放在 `services/conversation/`（`turn.py`、`rules.py`、`context.py`、`brain.py`、`archive.py`）。
- 主脑参数以真机为准：温度 0.7、最多 100 字、最近 20 条历史。
- 通话编号沿用 `consult_sessions.id`；录音文件名约定为 `<通话编号>.wav`；拨号控制台已经通过变量 `CONSULTATION_ID` 把它传给 Asterisk。
- PostgreSQL 管每一通电话，SQLite 管一单询价任务。
- 只留接口不实现：`score_call`、`supplier_memory.get`。

## 既有约定

- 架构文档在 `docs/architecture/`，基线 main@09a734d；带文件行号的事实以它为准。
- 访谈产物在 `.codebase-interview/output/`，已被 `.gitignore` 忽略。
- AGENTS.md 规定的回归命令只覆盖 `tests/inquiry`，`tests/` 根目录的测试不在其中。
- 发布流水线不调用 `scripts/ci-inquiry-v2.sh`。

## 待用户决定

- 通话档案的检索、保留期限、脱敏。
- 供应商记忆、暂停、注入提示、人工代答、续聊。
- Agent 自动迭代能改到哪一层。
- 是否增加 SIM 卡或网关手机。
