# CCGPT 3.0 全四层对齐总路线图（Master Roadmap）

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to execute each linked sub-plan independently in its own branch/worktree.

**Goal:** 在保留 `persona-voice` 现有两脑分离、`GoalLedger`、精简系统头 `<= 1,200` 字与白盒回放优势的基础上，分 4 个独立可合并的子计划完整对齐云蝠智能（CCGPT 3.0）的全部四层能力——涵盖大脑与语音增强、可扩展 `22×34` Skill 市场与配置台、`6 模型 × 6 提示词` 对比测试台与防自嗨 A–F 质检雷达图，以及 CRM 公海 + 定时重呼 + 企微/短信触达。

**Baseline:** 本地 `main@a0d79a4`（已合并 `feat/ccgpt-voice-skills`：轻量 `SkillEngine`、Slot 4 单次注意力注入、`conversation_presets`、开场白 `0.8s` 静音前导 + 并行抓小助理、`2s` 起手保护 + `<=2` 字语气词防误打断、分级暴躁/错号熔断、垫词防叠音与异步 VAD 超时保护，839/839 Python 全量单测全绿、30 题难场景 29/30）。

**Reference Docs:**
- 飞书汇报版（总-分-总 + 6 图）：https://zhihui-ai.feishu.cn/wiki/GCuRwOZNaiu6hJkelLzcokKtn1H
- 已合并 Phase 0 设计规格：`docs/superpowers/specs/2026-12-24-ccgpt-voice-skills-design.md`
- 已合并 Phase 0 夜间报告：`docs/reports/2026-12-24-ccgpt-voice-skills-overnight.md`

---

## 四份独立子计划与依赖关系

```mermaid
flowchart LR
    Base["main@a0d79a4 (已合并)\nSkillEngine 骨架 + P0 真机防呆"]
    P1["子计划 1 · 大脑与语音增强\n画像旁路 / 热词 / 附和 / 8k ASR / 跨通记忆"]
    P2["子计划 2 · 22x34 Skill 市场 + 配置台\n动态热切 / 音频变体池 / MCP / 可视化编排"]
    P3["子计划 3 · 对比测试台 + A-F 质检\n6x6 对比 / 边界按钮 / 仅看客户判级 / 雷达图"]
    P4["子计划 4 · CRM 公海 + 触达闭环\n公海 / 定时重呼 / 企微·短信·人工队列"]

    Base --> P1
    Base --> P2
    P1 --> P3
    P2 --> P3
    P3 --> P4
```

| 子计划 | 文件 | 核心范围 | 建议分支 | 依赖 | 独立验收出口 |
|---|---|---|---|---|---|
| **P1 · 大脑与语音增强** | [2026-12-24-ccgpt-p1-brain-and-voice.md](./2026-12-24-ccgpt-p1-brain-and-voice.md) | 实时画像旁路 (`{{llm_gender}}`/称呼)、热词自动抽取与 ASR 注入、外部工具 `loading_voice`、跨通记忆、倾听附和 (Backchanneling)、8kHz ASR Adapter、气泡级 ASR 耗时与单通 TTS 成本 | `feat/ccgpt-p1-brain-voice` | `main@a0d79a4` | Python 全量 + 桥测试 + `sim_call` 全绿 |
| **P2 · 22×34 Skill 市场与配置台** | [2026-12-24-ccgpt-p2-skill-marketplace.md](./2026-12-24-ccgpt-p2-skill-marketplace.md) | 6 类 22 触发器 + 6 类 34 动作类型注册表、运行时热切 LLM/ASR/音色/语速/VAD、单技能 `pre_audio/post_audio` 多变体池、插件/MCP 注册表、Next.js 可视化配置台 (`/consult-v2/skills`) | `feat/ccgpt-p2-skill-market` | `main@a0d79a4` | Python 全量 + 网页单测 + lint + build |
| **P3 · 对比测试台 + A–F 质检与雷达图** | [2026-12-24-ccgpt-p3-eval-workbench-and-qa.md](./2026-12-24-ccgpt-p3-eval-workbench-and-qa.md) | 仅看 `<CUSTOMER>` 防自嗨 `A>B>C>D>E>F` 质检、≤3 短标签 + 原因总结 + 强制字段抽取、整通打分与雷达图、`/consult-v2/eval`（`6 提示词 × 6 模型` 对比 + 3 边界按钮 + 反向剧本）、`/consult-v2/calls` 气泡耗时/成本/跳句回放 | `feat/ccgpt-p3-eval-qa` | P1, P2 | Python 全量 + 桥 + 网页单测 + lint + build |
| **P4 · CRM 公海 + 定时重呼 + 企微/短信触达** | [2026-12-24-ccgpt-p4-crm-and-outreach.md](./2026-12-24-ccgpt-p4-crm-and-outreach.md) | Adapter + 本地 SQLite/PG + Mock 驱动：CRM 公海（筛选/去重/A–F 回写）、D 级定时重呼调度器、企微/短信/Webhook 通知与 4 策略转人工队列、知识库改进候选池、`/consult-v2/crm` 页面 | `feat/ccgpt-p4-crm-outreach` | P3 | Python 全量 + 桥 + 网页单测 + lint + build |

---

## 全局约束（所有子计划共同遵守）

1. **核心优势不可退化**：保留两脑分离、`GoalLedger`、统一 4 槽位上下文、`de_robotize.py` 流式去机器腔、白盒逐轮账单、防幻觉终检；**严禁**把静态系统头改回 5,200 字长稿（继续严格 `<= 1,200` 字）。
2. **外部通道一律走 Adapter + Mock 驱动**：企微、短信、8k 电话 ASR、MCP 等第三方依赖必须先落本地 SQLite/PG 闭环与 Mock 实现，无第三方 Key 也能 100% 跑通所有测试与网页演示，填环境变量即可切换真通道。
3. **测试与交付纪律**：
   - 每个任务严格按 **RED → GREEN → REFACTOR** 执行，提交说明写明 RED/GREEN 证据。
   - 禁止新增切源码式测试（`scripts/check_repo.py test-hygiene` 必过）。
   - 改 `web/` 必须同步 standalone 静态资源（`cd web && npm run build && cp -r .next/static .next/standalone/.next/static`）。
   - 增删核心文件或改变 import 后必须重跑 `.venv-agent/bin/python scripts/check_repo.py map` 并更新 `docs/ARCHITECTURE_INDEX.md`。
   - **安全红线**：未经用户明确确认，严禁向任何陌生号码拨号，严禁无人值守时 `git push origin main`（推 `main` 会触发线上发布并中断正在进行的通话）。
4. **关于 `AGENTS.md` 约束调整的显式登记**：
   - `AGENTS.md` §5 约定「核心回合规则清单 `RULES <= 10` 条」仍严格适用于 `services/conversation/rules.py` 的内置基础安全规则；P2 新增的 **可扩展 `22×34` Skill 市场** 作为用户可配置插件注册表（`SKILL_TRIGGER_REGISTRY` / `SKILL_ACTION_REGISTRY`）存在，不膨胀核心安全规则计数。
   - `AGENTS.md` §5 原先约定「重构期间不新开存储位置」，P2/P3/P4 如需持久化用户配置、CRM 线索、重呼队列与质检结果，统一优先复用现有 SQLite `services/task/runtime/checkpointer.py` 与 PostgreSQL `web/lib/consultation.ts` 加表/加列，不另起第三套数据库。

---

## 推荐执行顺序

1. **先做真机白名单号抽测（可选并行）**：用 `19221659824` 验证刚刚合并进本地 `main` 的 Phase 0 四项 P0 体验。
2. **并行启动 P1 + P2**（二者改动模块基本正交：P1 聚焦 `services/agent/` 与 `services/conversation/` 语音增强；P2 聚焦 Skill 注册表/动态动作与 `/consult-v2/skills`）。
3. **合并 P1 + P2 后推进 P3**（对比工作台与防自嗨质检消费 P1 的延迟/成本遥测与 P2 的 Skill/Preset 结构）。
4. **最后推进 P4**（CRM 公海、定时重呼、企微/短信触达与 KB 候选池直接消费 P3 的 A–F 质检结果）。
