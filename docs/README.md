# 文档索引

更新：2026-11-27。`docs/` 按用途分五类，每份文档只属于一类；找东西先看这张表。

| 想知道什么 | 去哪找 |
|---|---|
| 系统现在长什么样、跑在哪条路线上 | [架构总览](current/架构总览-2026-11-20.md) || 哪个文件干什么 | [文件树导览](current/文件树导览.md) |
| 工作台怎么用、模板怎么改 | [询价工作台](current/询价工作台.md) |
| 怎么部署、怎么恢复、怎么备份 | [运维手册](current/OPERATIONS.md) |
| 出问题了怎么查 | [链路 Q&A](current/QA.md) |
| 怎么验证改动没有弄坏东西 | [核心测试](current/CORE_TESTS.md) |
| 最近改了什么 | [更新日志](current/更新日志.md) |
| 工作站租赁询价这个需求 | [rental-inquiry/](rental-inquiry/)（需求原件、解读、调研） |

## current/ · 在用说明（跟着代码走，改代码要同步改这里）

| 文档 | 内容 |
|---|---|
| [架构总览-2026-11-20](current/架构总览-2026-11-20.md) | 全景链路、路线矩阵、音色、时延、日志链、限制的单页快照 |
| [文件树导览](current/文件树导览.md) | 核心文件逐个标注职责，哪些不能随便动 |
| [询价工作台](current/询价工作台.md) | `/consult` 的任务解析、问题清单、拨打、回传；数据化通话模板的改法 |
| [OPERATIONS](current/OPERATIONS.md) | 工作台、手机网关、SIP、部署、备份与恢复 |
| [QA](current/QA.md) | 链路搭建与故障排查问答 |
| [CORE_TESTS](current/CORE_TESTS.md) | 保留哪些测试入口、各自能证明什么、不能证明什么 |
| [minimax-pipeline-route](current/minimax-pipeline-route.md) | 默认语音路线：协议要点、限流治理、验收数据 |
| [动态问题大纲与ReAct对话接管-调研规划](current/动态问题大纲与ReAct对话接管-调研规划.md) | 通话前生成问题大纲、通话中编排进度的方案对比与行为规则 |
| [实时语音自然度调优记录](current/实时语音自然度调优记录.md) | 克隆音色、语速、口语化指令的调优过程与参数边界 |
| [网关手机环境音专项说明](current/网关手机环境音专项说明.md) | 拨出手机会不会把环境声打进通话：音频链路与验证设计 |
| [更新日志](current/更新日志.md) | 按日期的变更记录 |

## rental-inquiry/ · 本次需求（工作站租赁询价）

| 文档 | 内容 |
|---|---|
| [MVP拆解-需求到组件](rental-inquiry/MVP拆解-需求到组件.md) | **交接给其他 Agent 的任务书**：按绝对路径的阅读路线、之前做过的三类测试（链路 / 音色 moss / 说人话）、MVP 的 6 个待分析问题、问题库、要交的分析格式；另含给 Leader 的讲法 |
| [方案与进展](rental-inquiry/方案与进展.md) | 核心目标、链条现状、租赁模板、怎么跑演练、怎么出比价表、还差什么 |
| [供应商名单](rental-inquiry/供应商名单.md) | 14 家（客户给定 4 家 + 补充 10 家）：电话、来源网址、标签、首通顺序 |
| [需求/工作站租赁询价Agent需求与首轮名单.docx](rental-inquiry/需求/工作站租赁询价Agent需求与首轮名单.docx) | 客户需求原件（2026-11-25）：交付目标、两档配置、话术、回填字段、首轮 4 家名单、推荐值公式 |
| [需求/需求解读](rental-inquiry/需求/需求解读.md) | 客户口述需求的提取要点 |
| [调研/租赁询价Agent-GitHub最新方案调研](rental-inquiry/调研/租赁询价Agent-GitHub最新方案调研.md) | 12 组关键词搜索 + 8 个仓库源码深挖；五个环节逐个对照「GitHub 有没有现成的」 |
| [调研/租赁询价Agent-11仓库源码走读](rental-inquiry/调研/租赁询价Agent-11仓库源码走读.md) | 11 个核心仓库逐个读代码：处理什么问题、怎么处理、我们抄什么（带文件:行号） |
| [调研/租赁询价Agent-GitHub方案调研-图文版](rental-inquiry/调研/租赁询价Agent-GitHub方案调研-图文版.md) | 上面两份的图文版正文（飞书 wiki 源稿） |
| [调研/仓库核查报告](rental-inquiry/调研/仓库核查报告.md) | 六个 GitHub 方案逐个读源码核对文档描述是否属实 |
| [调研/开放式采购对话Agent技术调研](rental-inquiry/调研/开放式采购对话Agent技术调研.md) | 开放式采购对话 Agent 的技术调研与方案设计（Leader 评审稿） |

说明：两份「图文版」「源码走读」里的配图写的是飞书内联语法，图在飞书 wiki 子节点《github仓库调研》和本地 `BigApple输出/rental-research-wiki/`（不入库）。

## report/ · 汇报材料（给 Leader、客户看的）

| 文档 | 内容 |
|---|---|
| [Leader-架构泳道图](report/Leader-架构泳道图.html) | 自包含 HTML 架构泳道图 |
| [下一轮规划提案-2026-11-20](report/下一轮规划提案-2026-11-20.md) | P0–P5 优先级与依赖 |
| [Token费用报价单](report/Token费用报价单.md) | 单通电话 AI 成本量级（按上限估） |
| [diagrams/](report/diagrams/) | 询价工作台汇报配图 5 张（整体流程、系统组成、通话时间线、边界示例、自测结果），html 源 + png |
| [figures/](report/figures/) | Leader 架构图、询价四格图、存储快照、网关环境音图的 html 源与 png |

另有两份写在 `reference/performance/` 里但常用于汇报：[限流挂断问题讲解稿](reference/performance/限流挂断问题讲解稿.md)（纯白话）、[minimax-rpm-explained](reference/performance/minimax-rpm-explained.md)、[minimax-rpm-mitigation](reference/performance/minimax-rpm-mitigation.md)。

## reference/ · 查资料（不用从头读，用到再查）

| 目录 / 文档 | 内容 |
|---|---|
| [qwen-api/](reference/qwen-api/) | 千问语音 API 文档本地存档（16 页，含音色全表） |
| [minimax-api/](reference/minimax-api/) | MiniMax API 文档本地存档（5 页）。站内链接是原站路径，本地点不开 |
| [TOKEN_COSTS](reference/TOKEN_COSTS.md) | 四家语音模型 Token 与每分钟费用总表 |
| [qwen_token](reference/qwen_token.md) · [baidu_token](reference/baidu_token.md) · [volcengine_token](reference/volcengine_token.md) · [Mimo_token](reference/Mimo_token.md) | 各家用量、单价与证据 |
| [performance/](reference/performance/) | 历次实测证据：时延、限流、采购各轮；`HISTORY_*.md` 三卷是早期流水线/各家/千问的完整记录，里面的「当前」「待测」只指当时 |

## archive/ · 不再维护（只作留存）

旧场景（滚筒筛、谐波减速器演示）的文档：`PROCUREMENT_CORPUS`、`PROCUREMENT_WORKSPACE`、`OPENVIKING_PROCUREMENT`，以及三张通话卡（采购通话问题卡、通话脚本卡-完整版、通话测试应答卡-极简）。它们对应的采购 v1 模板已从代码里删除；现在的通话问题清单由工作台「问题清单」一步按模板生成。

## 维护规则

- 新文档先归到上面某一类，再在本页加一行；不要在 `docs/` 根目录新建文件。
- 改了代码里的行为，同步改 `current/` 里对应的那一份；不为同一次测试写多份互相矛盾的「当前状态」。
- 文档里的路径写仓库相对路径（如 `docs/current/QA.md`），移动文件后跑一遍链接检查。
