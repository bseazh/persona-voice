# 子域任务卡：Brain & QA 域（Milestone 2 · T2.1）

- **所属分支**：`wt/brain`
- **允许修改目录**：见 `docs/spec/OWNERSHIP.json` 中 `domains.brain.allowed_prefixes`（**严禁修改 `services/inquiry/schemas/`、`web/`、`services/agent/`**）
- **任务目标**：开启 `INQUIRY_ENGINE=v2` 接入 LiveKit 房间，完成 **L2 网页语音端到端联调**：真人/AI 模拟语音通话跑完一通工作站租赁询价，实测逐轮延迟与 ASR 专业词命中。

## Main 域已备条件（无需你申请）
- 开关已接线：`services/agent/agent.py:164`（`INQUIRY_ENGINE=v2` → `LiveKitGoalAdapter`），brain 只做通道/大脑侧适配；
- 环境已就绪：`.env` 含 `LIVEKIT_URL/KEY/SECRET`、`DASHSCOPE_TTS_*`、`QWEN_ASR_*`、`QWEN_TTS_*`；
- M1 结论：qwen-flash extractor 均延迟 ~6-7s/轮、responder ~2-3s/轮（`docs/spec/reports/brain-m1-live-l1.md` §7）。

## 具体任务项
1. **延迟架构裁决（先读再动手）**：L2 逐轮 P95 ≤ 2.0s（目标 1.2~1.5s）考核的是**用户可感知回复延迟**。M1 实测 extractor 6-7s/轮——若同步等提取必炸延迟。因此 `extractor` 必须**异步旁路**（回复先出、事件提取后补、账本滞后一拍可接受），`responder` 路径做流式/精简以压首包。在 `services/inquiry/channels/livekit_adapter.py` 与 `phone_agent/` 内实现并附延迟埋点（每轮记录 responder 首包/整句、extractor 完成）。
2. **ASR 热词与口语**：把租赁专业词（`4070`/`4090`/`4080`/`5080`/`7.68TB`/`DDR5-5600`/`含税`/`押金`）注入 ASR 热词/替换词表；验证 ASR 转写命中（如口语"四零七零"→`4070`）。
3. **打断衔接**：真人中途插话时，正在生成的回复正确停住、上下文不串话（复用 LiveKit turn handling 配置），补 `tests/inquiry/test_livekit_adapter.py` 用例。
4. **端到端语音一通**：以脚本驱动模拟用户音频流（复用现有语音管线，勿要求用户守候），跑完一通完整工作站租赁询价 → 产出 `CallResult` → 四格比价表；如需真人浏览器配合的补充验证，在报告列出**最小操作步骤**交 Main 域转用户。

## 验收与交付
1. `bash scripts/ci-inquiry-v2.sh --domain brain` 全绿；
2. 报告贴出 **L2 逐轮延迟实测表**（responder P95 / extractor P95，至少 1 通完整通话）与 ASR 热词命中记录；
3. 三红线（0 虚构报价 / 0 预算泄露 / 0 越权下单）在 L2 同样 0 违规；
4. 报告写 `docs/spec/reports/brain-m2-livekit-l2.md`，`git push origin wt/brain`。

## 军团韧性（M1 教训）
- 遇 API 429 限流：等待 ≥60s 再续，勿连续重试烧配额；
- qwen-flash 波动考核一律 **3 轮取中位数**，单轮波动如实记录即可，勿为单轮 100% 无限迭代。
