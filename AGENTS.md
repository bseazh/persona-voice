# AGENTS.md — Persona Voice 项目 Agent 接手指南

> 本文件是给所有接入本仓库的 AI Agent（Claude Code / Zcode / Codex / Cursor / Antigravity）使用的统一入口。

## 1. 项目一句话定位
自建 **LiveKit + Asterisk + Android SIM 网关** 的中文企业级 AI 外呼询价系统（面向供应商真人通话，核心链路：`网页/API → phone-console → Asterisk SIP → Android 网关手机 → 运营商电话网`，音频实时进出 `persona-voice-agent`）。

## 2. 想跑通「接通打电话」？先读这一份专属手册
👉 **必读**：[`docs/current/AGENT_PHONE_RUNBOOK.md`](docs/current/AGENT_PHONE_RUNBOOK.md)  
（内含：五层放行检查、ADB/Asterisk 体检命令、V2 拨号脚本、拉取 `.wav` 录音、常见故障速查与部署门禁）

## 3. 核心目录速览（只看这 5 处，不要在 `archive/` 迷路）

| 目录 | 职责 | 关键入口文件 |
|---|---|---|
| `services/agent/` | LiveKit 实时语音 Agent（VAD、打断、TTS、两脑连接） | `agent.py`, `consultation_voice.py`, `minimax_tts.py`, `turn_profile.py`, `wait_for_hello.py` |
| `services/inquiry/` | **方案 3 两脑分离核心**（小陈聊天主脑 + 静默记账脑 + 回合状态机） | `phone_agent/turn_policy.py`, `phone_agent/de_robotize.py`, `phone_agent/prompt_builder.py`, `goal_manager/snapshot.py`, `channels/live_session.py` |
| `services/phone-console/` | 拨号控制台服务（Asterisk AMI / 网关调度） | `server.py`, `managed_calls.py` |
| `web/` | Next.js 15（`standalone` 模式）工作台与 API | `app/api/inquiry-v2/phone/dial/route.ts`, `app/consult-v2/voice/page.tsx`, `lib/inquiry-v2/python_bridge/tts_daemon.py` |
| `scripts/` | 运维体检、自测拨号与 30 题难场景回归评测 | `gateway-check.py`, `dial-v2-selftest.py`, `eval_hard_scenarios.py`（`archive/` 为历史脚本，忽略） |

## 4. 铁律与绝对红线（所有 Agent 必须遵守）
1. **未经用户明确确认，严禁向任何新的外部陌生号码拨打电话**；自测统一使用白名单测试号 `19221659824` 或 `--readiness-only`。
2. **不要把提示词改回 1,200+ 字问卷长稿**：当前线上运行「两脑分离（`INQUIRY_DECOUPLED_CHAT=1`）+ 代码级回合状态机（`TurnPolicyEngine`）」。
3. **不要开启 `BackgroundAudioPlayer`（办公室底噪/键盘声）**：用户已明确否定。
4. **改了 `web/` 必须同步 `standalone` 静态资源**：线上 `persona-voice-web` 跑 `.next/standalone/server.js`，`npm run build` 后必须执行 `cp -r .next/static .next/standalone/.next/static` 再重启。
5. **每次改动必须跑过回归测试**：
   - `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q`
   - `.venv-agent/bin/python scripts/eval_hard_scenarios.py`（在服务器或有 API Key 环境跑 30 题回归）
