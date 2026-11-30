# 任务驱动总控 TodoList 与 PRD→SPEC 开发全流程（04-MASTER-TODOLIST-AND-WORKFLOW）

> 更新：2026-11-30 ｜ 军团主控机：`ssh haizhao`（`/Users/haizhao/project/phone`，CLI：`cc-d`）  
> 核心回答：**“我们现在走到哪了？下一步具体做什么？每个域按什么流程开发和验收？”**

---

## 一、标准开发闭环流程（PRD → SPEC → 编码 → 门禁 → 合并）

所有需求必须严格走以下 6 步，**禁止跳过 SPEC 直接让无头 AI 盲写代码**：

```text
1. 用户向 Main 域提需求
        ↓
2. Main 域对照《用户端认知地图》定位阶段，必要时更新 M0 Schema（仅 Main 域可改）
        ↓
3. Main 域拆出子域任务卡写入 docs/spec/tasks/<domain>.md，并推送 feat/inquiry-agent-v2
        ↓
4. Main 域通过 `scripts/legion-tmux.sh dispatch <domain> "..."` 唤醒对应 Worktree 的 cc-d
        ↓
5. 子域 cc-d 编码 → 强制跑 `bash scripts/ci-inquiry-v2.sh --domain <domain>` → 写交付报告到 docs/spec/reports/ → push 分支
        ↓
6. Main 域审报告 → 跑全量回归与 L1 Demo → `git merge --no-ff wt/<domain>` → 更新本 TodoList 并向你汇报
```

---

## 二、全局任务驱动 TodoList（实时状态）

### ✅ Milestone 0 · V2 骨架与规格冻结（已完成）
- [x] **T0.1** 仓库边界隔离与历史实验降噪（[REPO_BOUNDARY.md](REPO_BOUNDARY.md)）
- [x] **T0.2** 总控模块地图与多 Worktree 分域规范（[00-MODULE-MAP.md](00-MODULE-MAP.md)）
- [x] **T0.3** M0 通用业务协议 + 工作站租赁/空压机双 Profile（[M0-schemas.md](M0-schemas.md)）
- [x] **T0.4** M1 精简确定性 Goal Manager（6 状态 + 多 Offer 隔离 + Tier 0–4 无权重选择器）
- [x] **T0.5** M2/M3/M4(最小版)/M6 代码落地 + L1 12 场景全绿（20/20）+ 离线端到端 Demo 跑通

### 🔥 Milestone 1 · 无头军团落户 `haizhao` & L1 真实大模型端到端跑通（**现阶段立即执行**）
- [ ] **T1.1（本次自动完成）** 落盘认知地图、总 TodoList、`OWNERSHIP.json`、Main/Worker Skill、Tmux 与门禁脚本
- [ ] **T1.2（本次自动完成）** 将 `feat/inquiry-agent-v2` 推送至 GitHub，并通过 `ssh haizhao` 初始化 `/Users/haizhao/project/phone`、4 个 Worktree、共享 `.venv-agent` 与 `.env`
- [ ] **T1.3（你上线后第一件事 · `wt-brain`）** 跑通 **L1 真实大模型压测**（`run-inquiry-v2-demo.py --mode live` + 真实 LLM 供应商模拟器跑 12 场景），导出真实准确率、重复提问率与原话溯源报告
- [ ] **T1.4（并行 · `wt-orchestrator`）** 升级 Agent A `intake.py` 为真实 LLM 需求理解与多轮澄清（兼容工作站租赁 + 空压机 + 任意新需求），补齐 `OfferQuote` 押金/税票/售后结构化解析

### ⏭️ Milestone 2 · L2 网页 LiveKit 语音联调与交付补齐（M1 全绿后启动）
- [ ] **T2.1（`wt-brain` + Main 域）** 开启 `INQUIRY_ENGINE=v2` 接入 LiveKit 房间跑真人模拟通话，实测 P95 延迟（守住 1.2~1.5s）与租赁专业词 ASR 热词（`4070`/`4090`/`7.68TB`/`DDR5-5600`）
- [ ] **T2.2（`wt-orchestrator`）** 补齐飞书多维表格写入（基于 `lark-cli` + `web/lib/feishu-schema.ts`），实现“通话结束 → 自动出表并写飞书”
- [ ] **T2.3（`wt-discovery`）** 接入自主供应商发现工具（搜索 → 正文剪枝 → 号码来源核验 → 去重留痕 → 封闭分类标记）

### ⏭️ Milestone 3 · 新版极简工作台 UI & L3 真实 SIM 首单交付（M2 全绿后启动）
- [ ] **T3.1（`wt-workbench`）** 丢弃旧版丑 UI 包袱，按《用户端认知地图》新建极简三栏任务工作台（对话澄清 / 授权执行 / 动态 GoalState 与比价表），支持浏览器端到端自测
- [ ] **T3.2（Main 域 + 人工授权）** 服务器四层号码放行（座机/400）→ 白名单真机测试 → 首轮 4 家真实外呼交付比价表

---

## 三、现阶段你具体要做什么？（3 步极简动作）

环境初始化完成后，你只需要在 `haizhao` 上做 3 件事：
1. **拉起军团 Tmux**：`ssh haizhao` 后执行 `bash /Users/haizhao/project/phone/persona-voice/scripts/legion-tmux.sh start`
2. **只和 `main` 窗口对话**：进入 Window 0 (`main`)，对 `cc-d` 说：
   > “请按 `.claude/skills/inquiry-main-commander/SKILL.md` 启动 Milestone 1，先派发 `docs/spec/tasks/brain.md` 和 `docs/spec/tasks/orchestrator.md` 给对应子域跑起来。”
3. **只看结果与验收报告**：等子域 Push 并生成 `docs/spec/reports/*.md` 后，由 Main 域自动跑 `ci-inquiry-v2.sh` 审核合并并向你汇报最终 L1 真实模型比价效果。
