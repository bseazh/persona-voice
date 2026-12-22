# 文档索引

更新：2026-12-22。`docs/` 按用途分文件夹，每个文件夹只放一类东西，名字说明它放什么。找东西先看这张表。

## 想知道什么，去哪找

| 想知道什么 | 去哪找 |
|---|---|
| 现在能不能打电话、怎么打、打不通怎么查 | [AGENT_PHONE_RUNBOOK](current/AGENT_PHONE_RUNBOOK.md) |
| 系统分几块、每块管什么 | [AGENTS.md](../AGENTS.md) 第 6 节（以此为准）；研究过程见 [architecture/](architecture/) |
| 某个文件在哪、干什么、被哪些测试引用 | [仓库文件地图](current/REPO_MAP.md)；哪个测试入口能证明什么见 [核心测试](current/CORE_TESTS.md) |
| 怎么部署、恢复、备份 | [运维手册](current/OPERATIONS.md) |
| 出问题了怎么查 | [链路 Q&A](current/QA.md) |
| 怎么验证改动没有弄坏东西 | [核心测试](current/CORE_TESTS.md)；必跑命令见 AGENTS.md 第 3 节 |
| 最近改了什么 | [更新日志](current/更新日志.md) |
| 这次要改什么、改成什么样 | [intent/](intent/) |
| 上次重构（2026-12）怎么定的 | [refactor/](refactor/) |
| 工作站租赁询价（首单）的需求与调研 | [rental-inquiry/](rental-inquiry/) |
| 给 Leader、客户看的材料 | [report/](report/) |
| API 文档、价格、性能证据 | [reference/](reference/) |
| 以前是怎么做的 | [archive/](archive/) |

## intent/ · 一次改动一个文件夹

一次改动建一个文件夹：`intent.md` 写要什么、为什么；`spec.md` 写做成什么样，和 `intent.md` 放在一起。文件夹的名字写「改什么」，不写日期。

| 文件夹 | 改什么 | 状态 |
|---|---|---|
| [brain-led-dialogue](intent/brain-led-dialogue/) | 主脑按上下文自己决定怎么问，不再照清单问；打断、空白、开场怎么处理；偏好和内容放进档案 | intent 已接受（2026-12-12）；plan 已接受并在执行——第 0、1 步已上线，第 2 步做了一部分 |
| [buyer-talk](intent/buyer-talk/) | 像采购本人说话：先铺垫再问价，不照答卷念；文字版模拟通话自测；仓库整理：回合逻辑一份、通话状态一处、开关一次定好，删旧路、清仓库、配置台对齐。这是提出人昨晚提出的全部问题，合成一份需求 | intent 已接受（2026-12-13）；[spec.md](intent/buyer-talk/spec.md) 已签核（2026-12-13，提出人答完十二个问题，按回答修订）；[plan.md](intent/buyer-talk/plan.md) 草稿，待提出人接受；语音长短音定为这一期不做；发布只看端到端测试，直接进主线 |

brain-led-dialogue 的执行计划在 [plan.md](intent/brain-led-dialogue/plan.md)；它的 `spec.md` 是签核前写的草稿，留作依据。

## current/ · 在用说明（跟着代码走）

只放两类：现在怎么用、怎么查的说明；脚本自动写入的报告。文件夹名字没改，因为 AGENTS.md、根 README 和几个脚本都指向这里。

| 文档 | 内容 |
|---|---|
| [AGENT_PHONE_RUNBOOK](current/AGENT_PHONE_RUNBOOK.md) | 打电话的必读手册：五层放行检查、ADB/Asterisk 体检、拨号脚本、拉录音、故障速查 |
| [OPERATIONS](current/OPERATIONS.md) | 工作台、手机网关、SIP、部署、备份与恢复 |
| [QA](current/QA.md) | 链路搭建与故障排查问答 |
| [CORE_TESTS](current/CORE_TESTS.md) | 保留哪些测试入口、各自能证明什么、不能证明什么；测试放在哪里 |
| [REPO_MAP](current/REPO_MAP.md) | 仓库文件地图（脚本生成，不要手改）：每个源码文件一句话说明、被哪些测试引用、哪些源码没有任何测试引用 |
| [minimax-pipeline-route](current/minimax-pipeline-route.md) | 默认语音路线：协议要点、限流治理、验收数据 |
| [更新日志](current/更新日志.md) | 按日期的变更记录 |
| [架构总览-2026-11-20](current/架构总览-2026-11-20.md) · [文件树导览](current/文件树导览.md) | 重构前的全景快照和文件职责说明。写于 8 模块重构之前，里面的目录和路线以 AGENTS.md 第 6 节为准 |
| [难场景30题回归报告](current/难场景30题回归报告.md) | `scripts/eval_hard_scenarios.py` 每次运行自动写入 |
| [AB评测结果](current/AB评测结果.md) | `scripts/ab_eval.py` 的默认输出 |
| [charts/](current/charts/) | `scripts/r9_make_charts.py` 生成的图 |

## refactor/ · 2026-12 的那次重构（已完成）

| 文档 | 内容 |
|---|---|
| [spec.md](refactor/spec.md) | 重构规格：需求、与产品负责人逐点确认的决策点 |
| [plan.md](refactor/plan.md) | 执行计划，阶段 0–8 全部打钩 |
| [baseline.md](refactor/baseline.md) | 重构前的参考数字 |
| [rule-decisions.md](refactor/rule-decisions.md) | 20 条回合规则合并成 10 条时，每条的去留 |

AGENTS.md 第 5 节的约定出自这里，留作依据。

## architecture/ · 架构研究（2026-12-09）

| 文档 | 内容 |
|---|---|
| [01-架构现状研究-14个逻辑模块](architecture/01-架构现状研究-14个逻辑模块.md) | 当时的结构问题，以及按职责切成 14 个逻辑模块的结论 |
| [02-图文架构-框架图与模块卡](architecture/02-图文架构-框架图与模块卡.md) | 框架图与模块卡，配图在 `figures/` |

## rental-inquiry/ · 首单需求（工作站租赁询价）

| 文档 | 内容 |
|---|---|
| [方案与进展](rental-inquiry/方案与进展.md) | 核心目标、链条现状、怎么跑演练、怎么出比价表 |
| [供应商名单](rental-inquiry/供应商名单.md) | 14 家：电话、来源网址、标签、首通顺序 |
| [需求/需求解读](rental-inquiry/需求/需求解读.md) | 客户口述需求的提取要点；同目录有需求原件 |
| [调研/](rental-inquiry/调研/) | GitHub 方案调研、11 个仓库源码走读、仓库核查报告 |
| [MVP拆解-需求到组件](rental-inquiry/MVP拆解-需求到组件.md) | 11-27 交接给其他 Agent 的任务书（阅读路线，按绝对路径） |

## report/ · 汇报材料

[Leader-架构泳道图](report/Leader-架构泳道图.html)、[下一轮规划提案-2026-11-20](report/下一轮规划提案-2026-11-20.md)、[Token费用报价单](report/Token费用报价单.md)；`diagrams/`、`figures/` 是配图的源文件和图片。

## reference/ · 查资料（用到再查）

| 目录 / 文档 | 内容 |
|---|---|
| [qwen-api/](reference/qwen-api/) · [minimax-api/](reference/minimax-api/) | 两家语音 API 文档的本地存档。minimax 页面里的站内链接是原站路径，本地打不开 |
| [TOKEN_COSTS](reference/TOKEN_COSTS.md) 及各家 `*_token.md` | 用量、单价与证据 |
| [performance/](reference/performance/) | 历次实测证据：时延、限流、采购各轮 |
| [网关手机环境音专项说明](reference/网关手机环境音专项说明.md) | 拨出手机会不会把环境声打进通话 |

## archive/spec/ · 旧的分模块规格（2026-11，重构前）

询价 Agent 按模块拆的规格（M0–M9）、任务拆分和评测报告，描述的是重构前的结构，不再维护。原先在 `docs/spec/`（已删除，整目录搬走），现在是 [archive/spec/](archive/spec/)。

这个文件夹还整个留着，是因为还有代码指向它：

- `scripts/legion-setup.sh` 从 `archive/spec/skills/` 建软链。
- `web/scripts/e2e-m9c-phone-page.mjs` 里还写着一个旧路径 `docs/spec/reports/screenshots/`（已删除的目录），截图会写不出去。

把这两处挪走之后，整个文件夹可以删除。新的规格写在 `intent/<改动>/spec.md`。

## archive/ · 不再维护，按主题分

| 文件夹 / 文档 | 内容 |
|---|---|
| [procurement-v1/](archive/procurement-v1/) | 最早的演示场景（滚筒筛、谐波减速器）：语料、工作台、知识库说明，以及三张通话卡 |
| [pre-refactor/](archive/pre-refactor/) | 8 模块重构（2026-12-09）之前的过程文档，见下 |
| [pre-refactor/dialogue-rounds/](archive/pre-refactor/dialogue-rounds/) | R6–R9 四轮通话自然度改造的规范与验收报告。其中 R8 规范就是 `brain-led-dialogue` 之前的回合逻辑 |
| [pre-refactor/two-brains/](archive/pre-refactor/two-brains/) | 两脑分离的代码地图和核心文件包 |
| [pre-refactor/询价工作台.md](archive/pre-refactor/询价工作台.md) | 旧六步工作台 `/consult` 的说明，界面已随重构删除 |
| [pre-refactor/动态问题大纲与ReAct对话接管-调研规划.md](archive/pre-refactor/动态问题大纲与ReAct对话接管-调研规划.md) | 11-20 的调研规划：「模型管聊天、编排层管记账」的方案对比 |
| [pre-refactor/实时语音自然度调优记录.md](archive/pre-refactor/实时语音自然度调优记录.md) | 克隆音色、语速、口语化指令的调优过程（Qwen 实时路线，已下线） |
| [pre-refactor/真机外呼测试记录-2026-12-04.md](archive/pre-refactor/真机外呼测试记录-2026-12-04.md) | 首次真机外呼的测试记录 |
| [spec/](archive/spec/) | 旧的分模块规格（2026-11，重构前），见下面单独一节 |

## 维护规则

- 新文档先归到上面某个文件夹，再在本页加一行；`docs/` 根目录只留本页。
- 一次改动在 `intent/` 新建文件夹，名字写改什么；先写 `intent.md`，被接受后在同一文件夹写 `spec.md`。
- 改了代码里的行为，同步改 `current/` 里对应的那一份；不为同一次测试写多份互相矛盾的「当前状态」。
- 文档里的路径写仓库相对路径；移动文件后检查一遍链接，并搜索有没有代码注释引用了旧路径。
- 改了本页、`AGENTS.md`、根 `README.md` 或 `current/` 里的路径后，跑 `python scripts/check-doc-paths.py`；失效的路径 CI 会拦。
- `current/REPO_MAP.md` 由 `python scripts/check_repo.py map` 生成，不要手改；增删文件或改了模块说明后重新生成，过期 CI 会拦。
- 评测输出、自动生成的报告不该长期放在 `docs/` 里；新增脚本时把输出放到别处。
