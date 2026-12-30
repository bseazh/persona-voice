# 归档：旧版 18 条口癖硬替换正则（`ROBOTIC_RULES`）

> 归档日期：2026-12-30 ｜ 替代方案：热插拔 Markdown 通用口语底座 [`services/task/profiles/packs/spoken_base.md`](../../services/task/profiles/packs/spoken_base.md)

## 为什么归档停用

1. **语境生硬**：正则不懂上下文，会把模型原本顺口的话硬切替换（例如把「用这个号加您」强改成「让我同事用工作微信加您」、把「对应款」强改成「替换型号」），真机试听机械感明显。
2. **实测已被热插拔 Markdown 替代**：在独立 worktree 的 8 通多行业同口径对比中，纯 Markdown 底座（`spoken_base.md`）关闭全部口癖正则后均分 **`7.625`**（与带 16 条正则版完全持平，盲测 `holdout` 反而更高 `+0.300`），30 题线上难场景 `28/30` 持平。

## 当前默认行为（`DEFAULT_CLEAN_MODE = "minimal"`）

- **默认不再执行任何字词/口癖硬替换**，完整保留主脑按 Markdown 人设生成的自然口语；
- **默认仅保留两项无语义风险的纯格式/安全兜底**：
  1. 剥离括号舞台说明（如 `（停顿）`/`（笑）`/`（挂断）`）与多余换行符（`WAVE1_GENERIC_ONLY_RULES`）；
  2. 0ms 防编造联系方式安全锁（`guard_fabricated_contact`：未配置我方微信号时拦截编造的 11 位手机号/微信号）。
- 如需完全零清洗，设环境变量 `VOICE_CLEAN_MODE=none`；原 18 条词表仅保留为 `detect_robotic_hits` 的只读评测检测词表（不改写线上回复）。
