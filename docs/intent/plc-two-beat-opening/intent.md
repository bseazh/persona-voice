# Intent: PLC 外呼「两拍开场确认身份」与打断/冷场接回准则

Author: 用户 · Status: accepted · Source: 对话 + 线上面试核查 · Date: 2026-12-21

## Problem
1. [plc_replacement.json](file:///Users/Apple/Documents/Project/persona-voice/services/task/profiles/plc_replacement.json) 当前开场白直接自报「深圳觅拓这边，想问下国产 PLC 替代方案」，**未先确认对方身份**，真实外呼容易被当成推销秒挂。
2. 线上已开启 `VOICE_BRAIN_LED=1`，底层虽已具备静音看门狗（`R-06`）、防误打断续播（`R-08`）和三级连喂保护（`R-02`），但 `plc_replacement.json` 尚未声明「确认身份后第二句自报家门」以及 `on="interrupted"` / `on="silent"` 情境准则。
3. `/consult-v2/phone` 步骤 ① 缺少把「第 1 拍确认身份 → 第 2 拍自报家门 → 第 3 拍核心 Goal 问题」串起来的可视化预览，操作员不易一眼看清 AI 接通后会怎么开口。

## Proposed outcome
- 接通后第 1 句只做简短身份确认（`喂您好，请问是{supplier_short}这边吗？`）。
- 对方确认后，第 2 句自然自报「我深圳觅拓这边，想问下西门子 S7-1200 G2 的国产 PLC 替代。」
- 补充 `on="interrupted"` 与 `on="silent"` 两条情境准则，让看门狗/打断后的恢复更像真人且不从头复述。
- `/consult-v2/phone` 步骤 ① 增加「预期对话 3 拍预览」卡片，动态把 `{supplier_short}` 替换成当前所选厂家短名。

## Constraints
- 沿用线上既有 `VOICE_BRAIN_LED=1`、`R-02`、`R-06`、`R-08`，不修改 LiveKit 底层状态机。
- 不新增存储、不改白名单。
- **Out of scope**：DTMF 自动按键转分机、修改其他非 PLC 模板。

## Success criteria
- `plc_replacement.json` 的 `opening_template` 包含 `{supplier_short}` 且仅确认对方身份；`guidelines` 含 `confirm_then_intro`、`on="interrupted"`、`on="silent"`。
- 单测验证 `build_chat_brain_prompt`（在 `VOICE_BRAIN_LED=1` 下）正确渲染自报家门准则。
- `/consult-v2/phone` 步骤 ① 展示「预期对话 3 拍预览」，切换号码时 `{supplier_short}` 实时替换为对应厂家短名。
