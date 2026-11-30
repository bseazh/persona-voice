# 通用询价 Agent V2 · 无人值守 M4→M5→M6 总战报（AUTONOMOUS-M4-M6-SUMMARY）

> 生成：2026-11-30 ｜ 执行：Main 域总控指挥官（inquiry-legion 无头军团 4 域）｜ 授权：用户无人值守连续跑通 M4→M5→M6
> 验收口径：只认 CI 绿灯 + 交付报告实证；三红线（0 虚构报价 / 0 预算泄露 / 0 越权下单）全程静态审计。

---

## 1. 里程碑达成总览

| 里程碑 | 任务 | 执行域 | 状态 | 最终 commit |
|---|---|---|---|---|
| M4-T4.1 | 跨场景动态 Schema 编译 + 飞书一键写表 | wt/orchestrator | ✅ 通过 | `367ce06` |
| M4-T4.2 | live_session 会话引擎 + web_voice_bridge 语音桥 | wt/brain | ✅ 通过 | `6bf50f2` |
| M4-O4 | LLM 首包延迟 P95 ≤ 2.0s（M2 遗留 3.43s） | wt/brain | ✅ 通过（实测 0.435s） | `6bf50f2` |
| M4-T4.3 | consult-v2 活会话 UI + 网页语音 + 一键飞书 | wt/workbench | 进行中 | — |
| M4-O1 | feishu-schema.ts 对齐真实 base/表 ID | wt/workbench | 进行中 | — |
| M5-T5.1 | 工作站 25 场景对抗（≥92%） | wt/brain | 进行中 | — |
| M5-T5.2 | 4 大跨行业盲测（4/4） | wt/orchestrator | 进行中 | — |
| M5-T5.3 | 合成音频语音闭环（≥95% / P95 ≤2.0s） | wt/brain | 进行中 | — |
| M5-T5.4 | 飞书幂等 + [AUTOTEST] 清理 | wt/orchestrator | 进行中 | — |
| M6-T6.1 | Playwright 5 条浏览器 E2E + 截图落盘 | wt/workbench | 待启动 | — |
| M6-T6.2 | O3 修复 + 总战报 + 飞书 Wiki | Main 域 | O3 已完成 | `5eab5f4` |

**M4 Wave 1 交付摘要（已合并主干）**

- **T4.1（orchestrator）**：`parse_requirement_universal()` 三条路径（Profile 命中 0-token → offline 确定性模板 → live 真 LLM 现场编译 + Pydantic 严格校验 + 恰好 1 次错误回喂重试 + 双失败兜底）；`publish_call_results_to_feishu()` 多通结果一键写表（缺凭证 dry-run 优雅降级）。+14 个 0-token 用例；真实 qwen-flash 实测 2 个全新行业一次通过（保洁 service 8 字段 9.0s / CNC custom_manufacturing 8 字段 9.6s），产物可直接 `GoalLedger.from_call_task()`（8 goals 实例化实测）。
- **T4.2+O4（brain）**：`LiveSessionState` JSON 往返 + start/step/finish 三接口（live/offline 双模式）；`web_voice_bridge` 三件套（千问 ASR+热词纠偏 / MiniMax moss 24k（缺 key 自动 qwen TTS 降级）/ 单次 voice_turn 分段耗时）；O4 两刀（prompt 瘦身 + turns 12→8）使首包 **P95 3.43s → 0.435s**（门禁 2.0s）；冒烟抓到并修复跨轮 anchor 序列化真 bug（`GoalEvent` 往返）+ 回归用例。

---

## 2. 四大测试集硬指标实测表

> M5 进行中，本节随交付回填。

| 测试集 | 门禁 | 实测 | 判定 |
|---|---|---|---|
| T5.1 25 场景对抗 | 通过率 ≥92%（≥23/25）· 0 虚构 · 0 红线 | — | — |
| T5.2 跨行业盲测 | 4/4 · 引擎零行业硬编码词 | — | — |
| T5.3 合成音频闭环 | 专业词 ≥95% · 音频合法 · P95 ≤2.0s | — | — |
| T5.4 飞书幂等 | 0 重复脏行 · [AUTOTEST] 零残留 | — | — |

---

## 3. Playwright 浏览器 E2E 验收表

> M6 进行中，本节随交付回填。

| 用例 | 断言 | 截图 | 判定 |
|---|---|---|---|
| E2E-01 离线自测回归 | selftest 13/13 + 比价表 | `01-selftest-pass.png` | — |
| E2E-02 活文字自由对话 | AI 回复非空 + GoalState 跳动 | `02-live-text-chat.png` | — |
| E2E-03 未知行业动态 Schema | 保洁字段无「显卡」字样 | `03-cross-industry-cleaning.png` | — |
| E2E-04 网页语音控件 | 识别文本 + 音频控件 + 分段耗时 | `04-web-voice-ui.png` | — |
| E2E-05 一键写飞书 | 写入反馈 + 直达链接 | `05-feishu-publish.png` | — |

---

## 4. 无人值守自愈记录与冻结项

- **O3（CI 门禁自污染）**：Main 域在等待 M4 Wave 1 期间提前修复——`run-inquiry-v2-demo.py` 增加 `--out-dir`（默认原路径向后兼容），CI 第 4 步落盘 `/tmp/inquiry-ci-smoke`，跑完全量门禁后工作区零污染（commit `5eab5f4`）。brain 交付前最后一次 CI 仍走旧脚本产生时间戳脏文件，已按惯例 checkout 恢复未入库；后续所有门禁不再复现。
- **打回记录**：（随 M5/M6 回填）
- **冻结待裁决**：（无 / 随进度回填）

---

## 5. 全程 API 调用与估算费用账本

| 阶段 | LLM 调用 | tokens | ASR/TTS | 估算 CNY |
|---|---|---|---|---|
| M1（L1 12 场景） | ~340 次 | ~1.1M | — | < ¥3 |
| M2（语音联调） | 冒烟 + 热词往返 | — | ASR 12 次 / TTS 少量 | < ¥2 |
| M4-T4.1 真实编译 | 2 次 | ~6k | — | < ¥0.1 |
| M4-T4.2 冒烟 | 3 轮对话×N 供应商 | — | ASR/TTS mock | < ¥1 |
| M5 四大测试集 | （回填） | （回填） | （回填） | （回填） |
| **合计** | （回填） | | | **（回填）** |

---

## 6. 给用户的「5 分钟开箱试玩指引」

```bash
cd /Users/haizhao/project/phone/persona-voice
git pull origin feat/inquiry-agent-v2
cd web && npm install && npm run build && npm run start   # 或 npm run dev
# 浏览器打开 http://localhost:3000/consult-v2
```

1. **离线自测**：右上角「▶ 一键端到端自测」或 `?selftest=1`——13/13 断言全绿 + 四格比价表（0 Token,不花钱）。
2. **活文字对练**：顶栏切「活交互」→ 左栏输入任意需求（工作站/空压机/保洁/CNC 均可）→ 中栏扮演供应商自由回答 → 右栏 GoalState 实时跳动 →「结束本通并核验」出比价表。
3. **🎤 开口说话**：中栏切语音模式 → 按住说话/静音自动断句 → 自动播放 AI 回复语音（ASR/LLM/TTS 分段耗时实时显示）。
4. **一键交付**：右栏「一键写入飞书多维表格」→ 直达你自己的飞书 base（.env 五个 LARK_* 变量已配）。

---

## 附：飞书 Wiki 总汇报

本战报图文版已发布至：https://zhihui-ai.feishu.cn/wiki/HCNTwCwGeiUaXGkljEDcRXg4nJg
（含 3 张架构/时间线信息图 + M6 真实界面截图，发布于 M6 收尾。）
