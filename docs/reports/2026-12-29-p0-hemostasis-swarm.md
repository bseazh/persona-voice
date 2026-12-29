# P0 止血双冲刺包 Swarm 交付验收报告

- **日期：** 2026-12-29
- **蓝图：** `docs/superpowers/plans/2026-12-29-p0-hemostasis-two-sprint-packs.md`
- **基线：** `267268b`（本地 `main`，全程零真机外呼、未执行 `git push origin main`）

## 1. Swarm 并行交付与提交记录

| 冲刺包 / 角色 | 独占边界 | 核心交付内容 | Commit |
|---|---|---|---|
| **Sprint Pack 1** (`voice-brain-author`) | `services/**`, `tests/**` | **P1-1**：跨轮分段报手机号 11 位硬校验（`incomplete_phone` + 禁提前收尾）+ `dictation_hold`（14s 防抢话）+ 统一 `VOICE_AUDIO_WATCHDOG` 默认值 + 去硬编码「还在吗」；<br>**P1-2**：开场后小助理拦截并入 R-02（`len(RULES) == 9 <= 10`）+ 删除 `prompt_builder.py` 冲突示例 + `de_robotize.py` 输出层防编造微信号/11 位假号拦截；<br>**P1-3**：`qwen_streaming_stt.py` 真正把 `self.hotwords` 传给 DashScope ASR + 放开 `web-test-*` 的 `note_interrupted()` 与知识库挂载（严格保持 `is_real_device_room == False`）+ `agent_store.py` 编译保留手改 `agent.system_prompt`（`<= 1,200` 字）；<br>**P1-4**：`livekit_adapter.py` 接通环境驱动轻量非推理真 LLM 质检（无 Key 自动回退，守 8s `pending_retry`）+ 盘活 `infer_caller_profile()` 与 `supplier_memory.get()/record()`。 | `b50bb01` |
| **Sprint Pack 2** (`workbench-author`) | `web/**` | **P2-1**：修复 `driver.py` `eval-compare` 真草稿复跑（保留离线确定性模式）+ 统一 `expected_grade`（A–F / PASS–FAIL）并补 UI 预期编辑 + 采纳/回滚方案 B 后立即 `setAgent(data.agent)` 防试麦自动保存覆盖 + 删除 `LiveVoiceTestDrawer` 重复按钮并显示实际 `tts_voice`；<br>**P2-2**：`phone/page.tsx` 带 `?agent_id=` / `?number=` 直达步骤 2 并同步人设快照卡 + 清理 `phone/page.tsx` 与 `calls/page.tsx` 残留旧 6 入口导航；<br>**P2-3**：`/consult-v2/calls` 展示并筛选 `agent_id` & `qa_grade`（含 D 级待重呼）+ `eval-helpers.ts` 录音跳句按 `phone.state=connected` 校准 + `call-archive.ts` / `calls-export.ts` 补齐工作站比价列 + `driver.py` `/api/inquiry-v2/qa` 接通真 LLM 质检（顶层 `enable_thinking: False`）。 | `14d98de`, `9361f18` |
| **审查与集成收口** (`sprint-verifier` + Coordinator) | 全仓核验 + `REPO_MAP.md` / `AGENTS.md` | `sprint-verifier` 交叉审查拦截并闭环修复了 DashScope 原始 HTTP 请求 `extra_body` 嵌套问题（改为顶层 `enable_thinking: False`，补单测）；集成后修复 `test_p0_stt_hotwords_and_qa.py` 顶层导入 `agent.py` 触发 `load_dotenv` 污染 `os.environ` 的问题；统一重生成 `REPO_MAP.md` 并跑通全量门禁，清理所有 `share` 工作区。 | 本报告提交 |

## 2. 本地 `main` 全量门禁实测结果

| 检查项 | 命令 | 实测结果 |
|---|---|---|
| Python 日常回归 | `.venv-agent/bin/python -m unittest discover -s tests/inquiry -p "test_*.py" -q` | `Ran 945 tests` / `OK (skipped=5)` |
| Python 全量回归 | `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q` | `Ran 1073 tests` / `OK (skipped=12)` |
| Python 桥单测 | `.venv-agent/bin/python -m unittest discover -s web/lib/inquiry-v2/python_bridge/tests -p "test_*.py" -q` | `Ran 95 tests` / `OK` |
| Web Node 单测 | `node --test web/tests/*.test.mjs` | `# tests 183` / `# pass 183` / `# fail 0` |
| Web Lint | `cd web && npm run lint` | `0 errors`（3 条既有无关 warning） |
| Web 构建与静态同步 | `cd web && npm run build && cp -r .next/static .next/standalone/.next/static` | `Generating static pages (28/28)`，静态资源已同步 |
| 三项仓库卫生 | `check_repo.py map --check` / `check_repo.py test-hygiene` / `check-doc-paths.py` | 全部 `[OK]`（0 豁免文件） |
| 全量发布门禁 | `bash scripts/ci-inquiry-v2.sh` | `[OK] All gates passed.` |

## 3. 铁律与红线核验

- `INQUIRY_DECOUPLED_CHAT=1`、静态头 `<= 1,200` 字、`len(RULES) == 9 <= 10`、`BackgroundAudioPlayer` 禁用；
- `is_real_device_room("web-test-*") == False`（零 SIP 泄漏）；
- 全程零真机外呼、零白名单外呼、零切源码测试；
- 已清理 `voice-brain-author` / `workbench-author` / `sprint-verifier` 工作区；**未执行 `git push origin main`**，停在本地 `main` 等人工验收。
