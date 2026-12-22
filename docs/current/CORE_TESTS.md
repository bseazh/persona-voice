# 核心测试说明

> 现行测试入口（2026-12-22 核对）。全部在仓库根目录执行。条数来自当天的命令输出。

## 日常回归（改代码必跑）

```bash
.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q   # 日常 Python 回归：668 条，跳过 5
.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q           # Python 全量：727 条，跳过 12
.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q   # Python 桥：37 条
node --test web/tests/*.test.mjs                                                # 网页测试：49 条
(cd web && npm run lint && npm run build)                                       # 网页 lint 与构建；构建后同步 standalone 静态资源
bash scripts/ci-inquiry-v2.sh                                                   # 全量门禁（编译 + tests/ 全量 + 网页 + 离线冒烟）
```

## 每个入口能证明什么、不能证明什么

| 入口 | 条数 | 覆盖到的 | 覆盖不到的 |
|---|---|---|---|
| `tests/inquiry/` | 668（跳过 5） | `services/` 里 conversation、ledger、task、delivery 的逻辑，`services/agent/` 里不碰音频设备的部分（回合函数、看门狗、规则），以及 `scripts/` 的评测脚本；用替身和临时目录，零模型调用 | `services/agent/` 里依赖音频与 LiveKit 的部分、`services/phone-console/`（都在根目录那 59 条里）；真机听感；5 个真模型评测类（见下） |
| `tests/` 根目录 9 个文件 | 59（跳过 7） | TTS 流式协议、开场音频缓存、拨号前预检、采购知识库、语音会话结束路径，以及拨号控制台 | 7 条拨号控制台用例要 PostgreSQL，本机没有数据库时跳过，只在 CI 里真正执行 |
| Python 桥 | 37 | Next.js ↔ Python 的 JSON 协议（含真实子进程往返）、intake / 活会话 / 比价 / 发布的离线流程 | 网页路由本身 |
| `web/tests/` | 49 | `web/lib/` 的导出、档案拼装、任务队列、话术配置；34 个接口路由里的 4 个拨号路由 | 其余 30 个接口路由没有任何自动化测试；`web/lib/` 里 8 个文件也没有（名单见 [REPO_MAP](REPO_MAP.md) 第 3 节） |
| `tests/inquiry/test_l1_e2e.py` 里的真模型评测 | 5 个类、7 条 | 真实模型的端到端效果 | 默认跳过（要 `INQUIRY_L1_LIVE=1` 加模型 Key），会花钱，不进 CI；同文件另外 14 条离线用例照常跑 |

「引用」是静态分析 import 得出的，不等于执行覆盖；逐个文件被哪些测试引用见 [REPO_MAP](REPO_MAP.md)。

## 测试放在哪里

跟着被测模块现有的测试放。没有先例时：

| 被测的东西 | 放哪 |
|---|---|
| `services/agent/`、`services/phone-console/` | `tests/` 根目录（它们按 `sys.path` 平铺导入） |
| 其余 `services/`、`scripts/` | `tests/inquiry/` |
| 网页逻辑与路由 | `web/tests/*.test.mjs`（经 `web/tests/helpers/alias-loader.mjs` 调真实的路由处理器） |
| Python 桥 | `web/lib/inquiry-v2/python_bridge/tests/` |

新功能和修 Bug 先写失败的测试再写实现，见 AGENTS.md 第 4 节第 7–10 条。

## 仓库卫生（不是测试，CI 会跑）

| 命令 | 拦什么 |
|---|---|
| `python scripts/check-doc-paths.py` | AGENTS.md、README、`docs/current/` 里写的路径已经不存在 |
| `python scripts/check_repo.py map --check` | 增删文件、改了模块说明或测试的 import 之后没重新生成 [REPO_MAP](REPO_MAP.md) |
| `python scripts/check_repo.py test-hygiene` | 新测试读源码文本做断言（`inspect.getsource`、`ast.parse`、`exec`、读 `.py` / `.tsx` 源码） |

这三个检查和 Python 桥测试只在 `.github/workflows/ci.yml` 里跑，不挡发布；跑绿之后经提出人同意再并入 `scripts/ci-inquiry-v2.sh`。

已知债：6 个旧测试读源码文本做断言，清单在 `scripts/check_repo.py` 的 `SNIFF_ALLOWLIST`。不删不改，也不再往清单里加。

## 评测与自测

| 入口 | 验证范围 | 外部影响 |
|---|---|---|
| `.venv-agent/bin/python scripts/sim_call.py --matrix` | 模拟通话 27 通（9 性格 × 3 库存），检查项 + AI 评审 | 调模型，不拨号 |
| `.venv-agent/bin/python scripts/eval_hard_scenarios.py` | 30 题难场景回归 | 调模型，不拨号 |
| `.venv-agent/bin/python scripts/eval_e2e_adversarial_arena.py` | 对抗评测 50 场景 | 调模型，不拨号 |
| `.venv-agent/bin/python scripts/eval_r8_robustness_probe.py` | 翻车探针 6 场景 | 调模型，不拨号 |
| `scripts/dial-v2-selftest.py --readiness-only` | 线路体检（服务器上跑） | 只读，不拨号 |
| `scripts/dial-v2-selftest.py --call-task <文件>` | 白名单自测拨号（19221659824） | 拨真实电话，仅白名单 |

## 关键单测

- `tests/inquiry/test_simulated_call.py`：模拟通话工具（替身主脑/供应商，零模型调用）
- `tests/inquiry/test_dialogue_profile.py`：档案与提示词预算（19 条准则、六处硬要求、1200 字上限）
- `tests/inquiry/test_brain_led_dialogue.py`：主脑主导回合行为
- `tests/inquiry/test_conversation_rules.py`：9 条回合规则逐条验证
- `tests/inquiry/test_silence_watchdog_glue.py`：静音看门狗接线（真实 LiveKit ChatContext）
- `tests/test_phone_transcript.py`、`tests/test_phone_console.py`、`tests/test_phone_managed.py`：拨号控制台与会话
- `tests/test_opening_audio.py`：开场音频缓存
- `tests/test_minimax_tts.py`：MiniMax bidi 流式 TTS

全部 75 个测试文件各自引用了哪些源码，见 [REPO_MAP](REPO_MAP.md) 第 4 节。
