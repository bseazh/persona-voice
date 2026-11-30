# 仓库清理归档方案与代码边界（REPO_BOUNDARY）

> 更新：2026-11-28 ｜ 适用分支：`feat/inquiry-agent-v2`（基于 `feat/rental-inquiry-template` 切出）  
> 核心目的：**为多 AI / Claude Code 军团降噪隔离**——明确哪些是不能破坏的线上语音底座、哪些是已停用的历史实验代码（严禁参考）、哪些是 V2 新架构唯一开发目录。

---

## 1. 启动前基线锁定（2 条 Git 命令）

在开始 V2 编码前，先在本地终端执行以下两条命令，锁死当前已验证的 V1 基线并切出 V2 主干分支：

```bash
git tag -f baseline-v1-rental-template
git checkout -b feat/inquiry-agent-v2
```

---

## 2. 仓库三区边界（所有 AI 必须遵守）

### 🟢 区域 A：V2 主战场（可自由新建与修改）

| 目录 | 职责 | 写入权限 |
|---|---|---|
| `services/inquiry/` | **V2 纯 Python 通用询价大脑核**（M0 Schemas / M1 Goal Manager / M3 Agent B Core / M4 Agent A / M5 Discovery / M6 Verifier） | 按模块地图分域写入 |
| `tests/inquiry/` | V2 单元测试、L1 AI-vs-AI 自动化测试集、跨场景回归 | 对应模块域写入 |
| `docs/spec/` | 可执行 SPEC 套件、模块地图、测试规范 | **仅 Main 域可改** |
| `docs/spec/reports/` | 各 Worktree / Claude Code 每次提交的标准化交付报告 | 各执行域仅写自己的报告文件 |

### 🟡 区域 B：活跃基础设施底座（只读复用，改前需 Main 域审批）

这些文件支撑当前线上 `MiniMax moss 24k` 流式语音与真实电话链路，**默认只读**；仅在 Walking Skeleton 接入 L2（网页语音）时，对标记了 `⚡` 的 2 个接线点做最小增量适配：

| 文件/目录 | 作用 | V2 处理策略 |
|---|---|---|
| `services/agent/agent.py` ⚡ | LiveKit Worker 入口（`livekit-agents 1.8.10`） | 仅增加一个环境变量/配置开关（如 `INQUIRY_ENGINE=v2`），将 `ProcurementOrchestrator` 替换为 V2 `GoalManagerAdapter`，老路线保持 100% 兼容 |
| `services/agent/consultation_voice.py` ⚡ | `ConsultationAssistant`（`llm_node`、`VoiceJournal`、`finish_consultation`） | 复用 `llm_node` 进度注回与 `finish_consultation` 挂断机制，不破坏 1.2~1.5s 实时流式链路 |
| `services/agent/minimax_tts.py`、`qwen_streaming_stt.py`、`turn_profile.py`、`preflight.py`、`phone_transcript.py` | 语音流式管线与端点检测 | **严禁修改**（已实测压到 1.2~1.5s） |
| `services/phone-console/`、`ops/` | 私有拨号控制台、Asterisk 拨号计划、LiveKit SIP | **严禁修改**（L3 真机阶段再按需放行号码） |
| `web/lib/rental-compare.ts`、`web/lib/feishu-schema.ts`、`web/lib/templates.ts` | 现有租赁比价公式（60/40）、飞书列定义、话术模板 | 作为 M6 与 `profiles/workstation_rental.json` 的业务参考源；策略 B 阶段不动现有 6 步前端 UI |
| `.github/workflows/deploy.yml`、`scripts/deploy-server.sh`、`scripts/test-templates.cjs`、`scripts/test-workspace-tts.py` | CI 与运行时强依赖脚本 | **严禁移动或删除** |

### 🔴 区域 C：历史实验与归档区（严禁新建依赖，严禁 AI 参考）

> 原因：`services/agent/agent.py` 顶层仍有 `import`，且 `tests/` 中有回归用例，为防止破坏 CI 暂不物理删除，但所有 V2 代码**严禁 import 或模仿以下文件**：

| 分类 | 文件列表 | 状态说明 |
|---|---|---|
| 已下线语音路线 | `services/agent/baidu_realtime.py`、`doubao_realtime.py`、`mimo_stt.py`、`mimo_tts.py`、`qwen_stt.py`、`qwen_tts.py`、`minimax_realtime.py` | 线上工作台已移除，仅保留防旧单测报错 |
| 旧版一维大纲编排 | `services/agent/procurement_orchestrator.py` | 将由 `services/inquiry/goal_manager/` 替代；仅在接线兼容期保留 |
| 历史单次探针脚本 | `scripts/probe-qwen-*.py`、`scripts/measure-qwen-usage.py`、`scripts/check-tts.py`、`scripts/test-duplex-tts.py`、`scripts/validate-qwen-services.py`、`scripts/configure-openviking.py`、`scripts/sync-openviking-config.py` | 可择机整体移入 `scripts/archive/`（当前无 CI 引用） |
| 本地私有/多环境目录 | `.venv`、`.venv-docs`、`.venv-pdf`、`.venv-tccli`、`BigApple输出/`、`Assets_/`、`vendor/` | **唯一活跃 Python 环境为 `.venv-agent`**（Python 3.12 + `livekit-agents 1.8.10` + `pydantic 2.14.2`），其余 venv 忽略 |

---

## 3. 可选安全归档命令（零破坏整理 `scripts/`）

经排查，`.github/workflows/deploy.yml` 与 `web/` 仅引用 `deploy-server.sh`、`test-templates.cjs`、`test-workspace-tts.py` 和 `gateway-check.py`。如需进一步精简 `scripts/` 根目录视觉噪声，可在 `feat/inquiry-agent-v2` 分支执行：

```bash
git mv \
  scripts/probe-qwen-realtime.py \
  scripts/probe-qwen-room.py \
  scripts/probe-qwen-agent-session.py \
  scripts/probe-qwen-turn-mode.py \
  scripts/probe-qwen-openviking.py \
  scripts/measure-qwen-usage.py \
  scripts/check-tts.py \
  scripts/test-duplex-tts.py \
  scripts/validate-qwen-services.py \
  scripts/archive/
```

---

## 4. 环境真相（所有测试命令基准）

- **Python 解释器**：`.venv-agent/bin/python`（已验证含 `livekit-agents==1.8.10`、`pydantic==2.14.2`、`aiohttp`）
- **现有基线校验命令（改动后必须保持全绿）**：
  ```bash
  .venv-agent/bin/python -m compileall -q services/agent
  .venv-agent/bin/python -m unittest discover -s tests -p 'test_preflight.py' -v
  .venv-agent/bin/python -m unittest discover -s tests -p 'test_realtime_control.py' -v
  node scripts/test-templates.cjs
  ```
- **V2 新增校验命令（每个 Worktree 提交前必跑）**：
  ```bash
  .venv-agent/bin/python -m compileall -q services/inquiry
  .venv-agent/bin/python -m unittest discover -s tests/inquiry -v
  ```
