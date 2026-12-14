# 核心测试说明

> 现行测试入口（2026-12-14 核对）。全部在仓库根目录执行。

## 日常回归（改代码必跑）

```bash
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q   # 日常 Python 回归
bash scripts/ci-inquiry-v2.sh                                                   # 全量门禁（编译+全量回归+网页+离线冒烟）
node --test web/tests/*.test.mjs                                                # 网页测试
(cd web && npm run lint && npm run build)                                       # 网页 lint 与构建；构建后同步 standalone 静态资源
```

## 评测与自测

| 入口 | 验证范围 | 外部影响 |
|---|---|---|
| `.venv-agent/bin/python scripts/sim_call.py --matrix` | 模拟通话 27 通（9 性格 × 3 库存），检查项 + AI 评审 | 调模型（qwen-plus），不拨号 |
| `.venv-agent/bin/python scripts/eval_hard_scenarios.py` | 30 题难场景回归 | 调模型，不拨号 |
| `.venv-agent/bin/python scripts/eval_e2e_adversarial_arena.py` | 对抗评测 50 场景 | 调模型，不拨号 |
| `.venv-agent/bin/python scripts/eval_r8_robustness_probe.py` | 翻车探针 6 场景 | 调模型，不拨号 |
| `scripts/dial-v2-selftest.py --readiness-only` | 线路体检（服务器上跑） | 只读，不拨号 |
| `scripts/dial-v2-selftest.py --call-task <文件>` | 白名单自测拨号（19221659824） | 拨真实电话，仅白名单 |

## 关键单测

- `tests/inquiry/test_simulated_call.py`：模拟通话工具（替身主脑/供应商，零模型调用）
- `tests/inquiry/test_dialogue_profile.py`：档案与提示词预算（19 条准则、六处硬要求、1200 字上限）
- `tests/inquiry/test_brain_led_dialogue.py`：主脑主导回合行为
- `tests/inquiry/test_silence_watchdog_glue.py`：静音看门狗接线（真实 LiveKit ChatContext）
- `tests/test_phone_transcript.py`、`tests/test_phone_console.py`、`tests/test_phone_managed.py`：拨号控制台与会话
- `tests/test_opening_audio.py`：开场音频缓存
- `tests/test_minimax_tts.py`：MiniMax bidi 流式 TTS
