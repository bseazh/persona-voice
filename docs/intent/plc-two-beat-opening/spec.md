# Spec: PLC 外呼「两拍开场确认身份」与打断/冷场接回准则

需求来源：[intent.md](file:///Users/Apple/Documents/Project/persona-voice/docs/intent/plc-two-beat-opening/intent.md)
Applied skills: `grill-me`, `intent-capture`, `spec-from-intent` · Status: draft · Date: 2026-12-21

## 先读这里：两分钟评审
- **目标**：让 PLC 外呼接通后先确认对方身份再简短报自己，补齐 `VOICE_BRAIN_LED=1` 下的打断/冷场情境准则，并在步骤 ① 一眼看清「第 1 拍 → 第 2 拍 → 第 3 拍」。
- **代表场景**：
  - **S1（两拍开场）**：接通播放 `喂您好，请问是显控科技这边吗？` → 对方答「是的/您说」→ AI 第 2 句简短说「我深圳觅拓这边，想问下西门子 S7-1200 G2 的国产 PLC 替代。」
  - **S2（打断与看门狗恢复）**：对方插话打断后，AI 先简短接住对方的话，再用一句话补完没说完的半句，不从头复述；静音看门狗触发时轻声确认「不好意思刚信号有点断，您这边能听到吗？」并拉回当前缺项。
  - **S3（前端预览）**：`/consult-v2/phone` 步骤 ① 展示清爽的「预期对话 3 拍预览」卡片，把 `{supplier_short}` 实时替换为当前选中厂家短名，联动下方 Goal 字段表。

## Requirements
- **Must**
  - **R1**：`plc_replacement.json` 的 `prompt_config.opening_template` 改为 `"喂您好，请问是{supplier_short}这边吗？"`。
  - **R2**：`plc_replacement.json` 的 `prompt_config.guidelines` 新增：
    - `confirm_then_intro`（`on: "always"`）：确认对方身份后，先简短自报「我深圳觅拓这边，想问下西门子 S7-1200 G2 的国产 PLC 替代」，再按对方反应推进后续问题。
    - `resume_after_interrupt`（`on: "interrupted"`）：先简短接住对方的话，再用一句话补完刚才没说完的半句，不要从头复述。
    - `recover_after_silence`（`on: "silent"`）：轻声问一句「不好意思刚信号有点断，您这边能听到吗？」后自然拉回当前缺项。
  - **R3**：`/consult-v2/phone` 步骤 ① 新增「预期对话 3 拍预览」卡片（复用 `console.module.css` 浅色卡片风格），实时渲染第 1 拍（替换 `{supplier_short}`）、第 2 拍（自报家门与需求）、第 3 拍（当前勾选的 Goal 问题清单）。
- **Won't**
  - 不改 LiveKit 打断参数（`interruption_min=0.65s`、`min_words=2`、`false_interruption_timeout=1.2s`、`resume_false_interruption=True`）和看门狗阈值（`1.5s / 6s / 8s`）。

## Acceptance criteria
- `services/task/profiles/plc_replacement.json` 校验通过，`test_plc_intake.py` 覆盖 `opening_template` 含 `{supplier_short}` 及 3 条新增准则。
- 网页单测、`npm run lint`、`npm run build` 通过；部署后 `/consult-v2/phone` 步骤 ① 可见「预期对话 3 拍预览」。
