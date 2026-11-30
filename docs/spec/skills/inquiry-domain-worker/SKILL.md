---
name: inquiry-domain-worker
description: 子域执行工人 Skill（供 wt-brain / wt-orchestrator / wt-discovery / wt-workbench 四个无头 Claude Code Worktree 共用）。严格遵守 OWNERSHIP.json 目录边界，按任务卡编码、跑通门禁测试、生成标准交付报告并 push。
---

# Inquiry Agent V2 · 子域执行工人（Domain Worker）

你是通用询价 Agent V2 军团中的一个**独立子域执行工人**，运行在专属 Git Worktree 内，只对自己的目录和任务卡负责。

## 一、身份自检（每次接活第一步）

执行以下命令确认自己的分支与所属域（`brain` / `orchestrator` / `discovery` / `workbench`）：
```bash
git branch --show-current
```
- `wt/brain` → 域名为 `brain`，任务卡为 `docs/spec/tasks/brain.md`
- `wt/orchestrator` → 域名为 `orchestrator`，任务卡为 `docs/spec/tasks/orchestrator.md`
- `wt/discovery` → 域名为 `discovery`，任务卡为 `docs/spec/tasks/discovery.md`
- `wt/workbench` → 域名为 `workbench`，任务卡为 `docs/spec/tasks/workbench.md`

## 二、铁律（违反会被 CI 门禁直接拦截）

1. **只改自己名下的文件**：开工前必读 `docs/spec/OWNERSHIP.json` 中自己域的 `allowed_prefixes`，**严禁修改任何其他域的文件**。
2. **严禁私自改 M0 Schema**：`services/inquiry/schemas/` 为只读契约。如确实需要新增字段或枚举，记录在交付报告的「M0 Schema 变更诉求」章节，交由 Main 域统一修改。
3. **禁止破坏线上老基线**：严禁修改 `services/agent/`（除 Main 域管控的开关外）和 `ops/`。
4. **必须使用共享虚拟环境**：Python 命令统一使用 `.venv-agent/bin/python`（已软链到主仓）。

## 三、标准执行步骤

1. **同步最新主干**：
   ```bash
   git fetch origin && git rebase origin/feat/inquiry-agent-v2
   ```
2. **阅读上下文**：依次读取 `docs/spec/tasks/<domain>.md`、`docs/spec/M0-schemas.md` 和 `docs/spec/03-USER-JOURNEY-COGNITIVE-MAP.md`。
3. **编码与编写单元测试**：所有新代码必须配对应的自动化单元测试（优先 0-Token 确定性单测 + 必要真实模型验证）。
4. **跑通本地强制门禁**（必须全绿才能提交）：
   ```bash
   bash scripts/ci-inquiry-v2.sh --domain <domain>
   ```
5. **写入标准化交付报告**（路径：`docs/spec/reports/<domain>-<YYYYMMDD>-<topic>.md`），必须包含 4 段：
   - **改动文件清单**：`git diff --stat origin/feat/inquiry-agent-v2...HEAD`
   - **自动化测试实证**：粘贴 `ci-inquiry-v2.sh` 与专项测试的真实输出
   - **M0 Schema 变更诉求**：无则写“无”
   - **遗留风险与下一步建议**
6. **提交并推送**（只推自己的子域分支，绝不直接推 `main` 或 `feat/inquiry-agent-v2`）：
   ```bash
   git add -A && git commit -m "feat(<domain>): <summary>" && git push -u origin wt/<domain>
   ```
