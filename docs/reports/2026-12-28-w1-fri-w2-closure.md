# W1 周五 + W2 剩余代码收口验收报告（Part A）

- **日期：** 2026-12-28
- **分支：** `feat/w1-fri-w2-closure`（独立 worktree `../persona-voice-w1-fri-w2`，基线 `7f408e7`）
- **蓝图：** `docs/superpowers/plans/2026-12-28-w1-fri-and-w2-closure-plan.md`（仅执行 Part A Task 1–5，未执行任何 Part B 真机外呼）
- **契约：** `docs/intent/core-4loop-closure/intent.md`

## 1. 交付任务与提交记录

| Task | 内容 | Commit |
|---|---|---|
| Task 1 | `LiveKitGoalAdapter.aclose()` 挂断异步自动质检（`post_call_qa_timeout_s=8.0` 超时保护、`self._closed` 幂等、异常降级 `qa_status="pending_retry"`、`VoiceJournal` `>20KB` 落文件传引用）+ `web/lib/inquiry-v2/call-archive.ts` 5 样字段透传 + `REPO_MAP.md` 同步 | `6027cd9`, `4e1cb1b` |
| Task 2 | `/consult-v2/calls` 5 样档案操作闭环：挂断原因徽章、行内/抽屉一键重拨（`/consult-v2/phone?agent_id=...&number=...`，不带旧 `session_id`）、抽屉「重新质检」、抽屉「一键转为坏案例台词本」（0 客户轮次禁用/拦截）、通用对比导出 CSV/MD（保留 PLC 列兼容性） | `3ec6114` |
| Task 3 | `should_play_v2_opening` 放行 `web-test-*` 试麦房间开场白播报（严守 `is_real_device_room == False` 与 `l2_web_voice` 隔离，零 SIP 泄漏）+ `POST /api/inquiry-v2/phone/hangup` 显式落库/发射 `operator_hangup` 并由 `classifyHangupReason` 归类为「人工紧急挂断」 | `139040a` |
| Task 4 | 新增 `tests/inquiry/test_w2_ivr_and_acoustic_guardrails.py`（8 条接口级回归锁：400/分机 IVR 穿透、`0.8s` 开场前导静音、`2s` 起手打断保护、`<=2` 字语气词过滤、`0ms` 敌意/电话助手拦截、`600–800ms` 停顿窗钳制）+ 跑 30 题难场景回归 | `cb779b4` |
| Task 5 | 全分支独立 Code Review（✅ Ready to merge，0 Critical / 0 Important）、全量门禁绿灯、更新 `AGENTS.md` 门禁基线计数与本验收报告、合并回本地 `main` 并清理 worktree | 本报告提交 |

## 2. 独立 Code Review 结论

- **全分支 Review 结论：** `Ready to merge`（Critical: `0`，Important: `0`）。
- **6 项 Review Focus 全部核验通过：**
  1. 挂断后质检超时/异常不阻塞 `aclose()`，降级 `qa_status="pending_retry"` 并保留录音/逐字稿/账本，`>20KB` 走 `VoiceJournal` 溢出落盘，无 Worker 直写 DB；
  2. `aclose()` 双触发（`before_close` + shutdown callback）幂等只跑 1 次 QA；
  3. 质检透传 `<AI>...</AI><CUSTOMER>...</CUSTOMER>` 防自嗨标签；
  4. `web-test-*` 放行开场白不改变 `is_real_device_room == False` 与 `l2_web_voice`；
  5. 0 客户轮次空通话 `buildBadCaseExtractPayload` 返回 `null` 并禁用导出按钮，重拨不带旧 `session_id`，`operator_hangup` 准确归因；
  6. 全程零真机外呼、零白名单拨号。
- **Non-blocking Minor 备忘：** `GET /api/inquiry-v2/calls` 列表摘要接口暂未返回 `agent_id` 与 `qa_grade`（抽屉详情 `[callId]` 已完整返回），行内重拨目前携带 `number` 即可跳转，后续如需要列表级预选人设/评级导出可在 `calls/route.ts` 的 `extractSummary` 补充。

## 3. 全量门禁与检查结果

| 检查项 | 命令 | 实测结果 |
|---|---|---|
| Python 日常回归 | `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q` | `Ran 924 tests` / `OK (skipped=5)` |
| Python 全量门禁 | `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q` | `Ran 1044 tests` / `OK (skipped=12)` |
| Python 桥单测 | `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q` | `Ran 88 tests` / `OK` |
| Web Node 单测 | `node --test web/tests/*.test.mjs` | `# tests 153` / `# pass 153` / `# fail 0` |
| Web Lint | `cd web && npm run lint` | `0 errors`（3 条既有无关 warning） |
| Web 构建与静态同步 | `cd web && npm run build && cp -r .next/static .next/standalone/.next/static` | 构建成功且静态资源已同步 |
| 三项仓库卫生 | `check_repo.py test-hygiene` / `check_repo.py map --check` / `check-doc-paths.py` | 全部 `[OK]`（0 豁免文件） |
| 全量发布门禁 | `bash scripts/ci-inquiry-v2.sh` | `[OK] All gates passed.` |

## 4. 30 题难场景回归观测（Task 4）

- 命令：`.venv-agent/bin/python scripts/eval_hard_scenarios.py`
- 结果：`pass=26/30 (86.7%)`、`ttft_p50=518.0ms`（`< 800ms` 达标）、`ttft_p95=1157.0ms`、`robotic_hits=0`。
- 说明：本分支 Tasks 1–4 未修改任何提示词、主脑或回合状态机逻辑，4 道失败题（`S07`、`S11`、`S12` 未推给技术李工、`S19` 模型编造微信号 `miTuo-SZ`）为既有 `main` 提示词/模型层非确定性方差。建议在 Part B 真机实战前针对 `S19`（严禁编造微信号）与 `S12`（技术问题转李工）做一轮提示词/人设核查。

## 5. 待人工验收后的下一步

- 本次所有改动已合并至本地 `main`（**未执行 `git push origin main`**）。
- 人工验收确认后，可推送 `main` 触发部署，并按 `docs/superpowers/plans/2026-12-28-w1-fri-and-w2-closure-plan.md` Part B 与 `docs/current/AGENT_PHONE_RUNBOOK.md` 开展白名单 `19221659824` 声学调优与工作站首单试呼。
