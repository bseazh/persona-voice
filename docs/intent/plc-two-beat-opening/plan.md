# Plan: PLC 外呼「两拍开场确认身份」与打断/冷场接回准则

Status: draft（待用户确认后实施） · Date: 2026-12-21
方案依据：[spec.md](file:///Users/Apple/Documents/Project/persona-voice/docs/intent/plc-two-beat-opening/spec.md)

## Baseline
- `main@dd9137e`（2026-12-21）

## Files that change

| 状态 | 文件 | 动作 | 为什么 |
|---|---|---|---|
| existing | `services/task/profiles/plc_replacement.json` | 修改 | `opening_template` 改为两拍第 1 句（含 `{supplier_short}`）；新增 `confirm_then_intro`、`on="interrupted"`、`on="silent"` 三条准则 |
| existing | `web/app/consult-v2/phone/page.tsx` | 修改 | 步骤 ① 新增「预期对话 3 拍预览」卡片，动态替换 `{supplier_short}` 并联动已勾选 Goal 字段 |
| existing | `tests/inquiry/test_plc_intake.py` | 修改 | 校验 `opening_template` 含 `{supplier_short}` 与 `interrupted`/`silent` 情境准则 |

## Order of work
1. 更新 `services/task/profiles/plc_replacement.json` 的 `opening_template` 和 `guidelines`。
2. 在 `web/app/consult-v2/phone/page.tsx` 步骤 ① 添加「预期对话 3 拍预览」卡片（沿用 `console.module.css`）。
3. 补强 `tests/inquiry/test_plc_intake.py` 断言，跑通 Python 与 Web 测试、ESLint、构建。
4. 推送 `origin/main` 并同步 `plc_replacement.json` 到服务器（让 GitHub Actions 部署前端）。

## Proof
- `.venv-agent/bin/python -m unittest tests/inquiry/test_plc_intake.py -v`
- `node --test web/tests/*.test.mjs && cd web && npm run lint`
- `cd web && npm run build`

## Explicitly out of scope
- 修改 `services/agent/agent.py` 或 `services/agent/silence_watchdog.py` 底层逻辑。
- 修改非 PLC 模板。
