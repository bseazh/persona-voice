# W1 Day 1 验收报告：需求解析 → 外呼人设 + 变量空值兜底 + 开场白一键试听 TTS

> 分支 `feat/w1-day1-intake-audition`（base `915bd20` = 本地 main），worktree 隔离开发。
> 执行蓝图：`docs/superpowers/plans/2026-12-28-w1-day1-intake-and-opening-audition.md`；总目标：`docs/intent/core-4loop-closure/intent.md`（四步闭环第 1 步）。
> 本报告所有数字均来自当次命令真实输出。**本轮零真实外呼（含白名单号）、未 push、未动两脑分离、未开 BackgroundAudioPlayer。**

## 1. 交付内容（12 个提交）

| 提交 | 内容 |
|---|---|
| `2fc264e` | Task 1：`render_opening_text(template, variables=None, *, fallback_objective="", fallback_identity="")` 智能开场白渲染器（`{var}`/`{{var}}` 归一、空变量中文从句平滑、未知占位符剥离、标点抛光、<4 字兜底问候）；`render_opening_template` 重构为委托（非空行为字节级不变） |
| `7822988` | Task 2：`AgentStore.create_from_request(..., mode="auto"|"live"|"offline", llm_complete=None)`——auto 优先环境解析的 OpenAI 兼容 callable（DEEPSEEK→OPENAI→DASHSCOPE，12s 超时，仅 os.environ），任何异常干净回退 offline；`_render_system_prompt_from_spec` 句界钳制 ≤1,200 字；driver `_cmd_agents_save` 透传 `mode` |
| `7ddc52b` + `25954d0` | Task 3：Python 桥 `opening-preview` 命令（委托 Task 1 渲染器，输出 `rendered_text`+`placeholder_leaks`）；`openingPreview` TS 封装；`resolvePythonBin` 导出并接入 voice-tts-worker（`INQUIRY_PYTHON`→`.venv-agent`→`python3`，消除硬编码）；`/api/inquiry-v2/voice/tts` 支持 `opening_template`+`variables`（服务端渲染、`preview_only` 零 TTS 确定路径、`rendered_text` 回传、text 优先） |
| `8cbd60b` | Task 4：编辑器「试听变量」（供应商简称/联系人姓氏）+ 服务端渲染预览框 +「一键试听」/「停止播放」（先停后取、防重入、卸载清理、延迟徽标、中文错误告警）+ `buildOpeningAuditionRequest`（结构上不可能带 `text` 字段）+ `serializeAgentSavePayload` 保存契约缝 |
| `e144df0` | 终审修复：裸 `我是{caller_surname}，` 空值从句干净剔除（原来渲染出 Review Focus 2 明文禁止的「我是，想咨询」）+ 残留花括号硬剥离（`{{{name}` 类畸形不再漏 `{`） |
| `78da6fd` | **实测发现的真缺陷修复**：`_adapt_llm_complete` 只统计无默认值的必需位置参数（原逻辑把 `_complete` 用默认参数绑定的 `_api_key/_base_url/_model` 误当位置参数，把环境 callable 包装成双参，中文需求文本被塞进 Authorization 头 → latin-1 UnicodeEncodeError 0.19s 秒退离线——auto 模式的环境 LLM 链路此前从未真正工作过） |
| 其余 4 个 chore | `docs/current/REPO_MAP.md` 再生成（新测试文件/用例数登记，均独立提交） |

测试全部 RED → GREEN（每次先看到因功能缺失而红的失败输出，见各提交说明与 `.superpowers/sdd/` 任务报告）。

## 2. 全量门禁（终树口径，合并前最后一次）

| 门禁 | 命令 | 结果 |
|---|---|---|
| Python 全量回归 | `.venv-agent/bin/python -m unittest discover -s tests -p "test_*.py" -q` | **`Ran 934 tests / OK (skipped=12)`** |
| Python 桥 | `... discover -s web/lib/inquiry-v2/python_bridge/tests ...` | **`Ran 60 tests / OK`** |
| 日常 inquiry（合并后 main 上复跑） | `... discover -s tests/inquiry ...` | `Ran 845 tests / OK (skipped=5)` |
| 网页测试 | `node --test web/tests/*.test.mjs` | **`# pass 101 / # fail 0`** |
| Lint | `cd web && npm run lint` | **0 errors**（3 条 warning 全部为 main 既有，不在本轮改动文件） |
| 构建+静态同步 | `npm run build && cp -r .next/static .next/standalone/.next/static` | `✓ Compiled successfully`，`STATIC_SYNC_OK` |
| 文件地图 | `scripts/check_repo.py map --check` | `[OK] docs/current/REPO_MAP.md 是最新的` |
| 测试卫生 | `scripts/check_repo.py test-hygiene` | `[OK] 测试里没有读源码做断言的写法（豁免 0 个旧文件）` |
| 文档路径 | `scripts/check-doc-paths.py` | `[OK] all documented paths exist`（542 paths / 13 docs） |

> 基线说明：AGENTS.md 第 3 节的历史计数（668/727/37/49）已过期——本分支起点实际为 inquiry 835 / 全量 929 / 网页 94 / 桥 57；本分支净增 12 个 Python 用例 + 7 个网页用例，无既有测试被削弱（两次 `mode="offline"` pin 均零断言改动、独立提交说明，属默认值规格变更下的确定性稳定化）。

## 3. 真实 5 组外呼需求实测（`mode="auto"`，环境真实 Key：DEEPSEEK / DASHSCOPE_TTS）

| # | 需求 | 命中档案 | system_prompt | 目标字段 | 空变量渲染泄露 | 实测耗时 |
|---|---|---|---|---|---|---|
| 1 | 深圳工作站租赁 RTX 4090 月租/半年租/13% 专票 | `workstation_rental`（0-token） | 657 字 ✅ | 8 ✅ | 0 ✅ | 0.00s |
| 2 | 服务器机柜托管 42U 月费/带宽 | live-LLM 尝试→离线兜底 | 362 字 ✅ | 6 ✅ | 0 ✅ | 12.18s |
| 3 | 工业视觉相机 500 万像素现货/交期 | live-LLM 尝试→离线兜底 | 361 字 ✅ | 6 ✅ | 0 ✅ | 12.16s |
| 4 | 注塑机配件（**缺联系人姓氏**）螺杆报价/质保 | live-LLM 尝试→离线兜底 | 390 字 ✅ | 6 ✅ | 0 ✅ | 12.18s |
| 5 | 冷链物流华东→华南每公斤报价/时效 | live-LLM 尝试→离线兜底 | 386 字 ✅ | 7 ✅ | 0 ✅ | 11.36s |

- **5/5 生成可用外呼人设**，全部 `system_prompt ≤ 1,200` 字、`opening_template` 非空、`target_fields` 非空、空变量（`supplier_short=""`、`contact_name=""`）渲染**零 `{`/`}` 泄露**。
- 保存→刷新往返：5/5 通过，8 项字段逐一相等（`opening_template`、`system_prompt`、`conversation_presets`、`skill_ids`、`kb_ids`、`qa_template_id`、`advanced_voice`（编辑键全部原样保留，store 按设计合并默认值）、`task_spec.objective`）。
- **含型号开场白一键 TTS 试听**（常驻 warm 守护进程，先预热再正式试听，试听文本含「RTX 4090」）：provider=`qwen_warm_24k`，预热 865.1ms，**正式试听 1445.6ms（目标 <2s 达标）**，产出 428,684 字节 WAV（24kHz）真实出声。日志存 `.superpowers/sdd/.../live_5demand_result.json`（gitignored，不进仓库）。

### 3.1 实测挖出并已修复的缺陷（RED→GREEN，`78da6fd`）

带真实 Key 时 auto 模式的环境 LLM 调用此前 0.19s 即崩（`UnicodeEncodeError: latin-1 ... position 7-23`）：`_adapt_llm_complete` 把 `_complete` 用**默认参数**绑定的 `_api_key/_base_url/_model` 误计为位置参数，误将环境 callable 包装成 `fn(prompt, request_text)`，中文需求文本进入 `Authorization: Bearer …` 头。修复=只统计无默认值的必需位置参数。RED：`test_callable_with_only_one_required_param_receives_prompt_only` 失败于 `'k != 联系冷链物流供应商…'`（request_text 污染默认槽）；GREEN：聚焦 3/3、inquiry 845 OK、桥 60 OK；真实 Key 探测证实 auto 现在正确鉴权发起 live 调用（12.19s 触及 12s 预算）后按设计回退。复审结论：ADDRESSED，无新破坏，新旧测试互补钉住双参/单参两侧契约。

### 3.2 裁定与建议（需要你知晓/拍板）

- **裁定：12s 超时维持计划值不改。** 实测生产 intake 模型 `deepseek-v4.1-flash-1017`（推理模型）编译整份结构化 JSON 需 >12s（小 prompt 探测 0.93s 正常、鉴权与链路可用），因此当前模型下 auto 实际表现为「真实尝试 → 干净回退离线模板」，人设可用（上表）。**建议（二选一，留给你拍板）**：intake 超时提到 ~30s，或给 intake 单独指一个更快的非推理模型。不改的代价：网页建人设最坏多等 12s 才回退；功能本身可用。
- 离线兜底人设会把需求原文片段嵌进 objective/开场白（如「想咨询一下外呼联系服务器机柜托管服务商，询价42U的报价」），可用但生硬——既有通用模板行为，非本轮引入；LLM live 编译成功后自然消失。

## 4. 审查过程

- 4 个任务各配独立实现子 Agent + 独立任务审查者（规格 + 质量双裁定）；Task 3 经 1 轮修复（REPO_MAP 过期、resolver 测试 cwd 依赖 CI 必红）后复审通过。
- 全分支终审（`git diff main...HEAD`，8→12 提交）：铁律扫描、5 项 Review Focus、跨任务单一渲染管线核查、测试诚实性、暂缓项分流（15 项 DEFER-OK / 1 项升级必修）。终审 Important 项（裸姓氏从句）+ 捆绑花括号硬剥离由原实现者 RED→GREEN 修复（`e144df0`）后 scoped 复审通过。
- 实测发现的适配器缺陷同样走 RED→GREEN + scoped 复审（`78da6fd`，ADDRESSED）。

## 5. 红线自查

- [x] 零真实外呼（连白名单号都没拨；TTS/LLM 为模型 API，不是电话）
- [x] 未 `git push`（origin/main 未动，停在本地 main 等你检查）
- [x] 两脑分离 `INQUIRY_DECOUPLED_CHAT=1` 未触碰；静态提示词 ≤1,200 字有测试钉住；`BackgroundAudioPlayer` 未开启
- [x] 未提交 `docs/archive/`、`docs/intent/`、`docs/reports/` 下任何无关未跟踪文档（全部按精确路径 `git add --`）
- [x] 无切源码式测试（test-hygiene [OK]，豁免 0 个文件）；无新存储位置；提示词仍只归属 3 处

## 6. 遗留（不阻塞合并，均有归属）

- 暂缓 Minor 清单（终审逐条裁定 DEFER-OK）：试听按钮缺函数内重入守卫（UI disabled 已覆盖）、`handlePublish` 未走新序列化缝（输出字节相同）、`{{{` 畸形花括号外的空格变体、`preview_only`+`text` 同发时 text 优先（UI 结构上不会发）、`ensureProc` 缺 `on("error")`（既有形状）、错误码未转中文文案、`speed:null` 钳到 0.5（超出契约）等——完整清单与裁定在 `.superpowers/sdd/2026-12-28-w1-day1-intake-and-opening-audition/progress.md`（随 worktree 清理删除，本报告为唯一持久摘要）。
- 建议下个模块顺手做：试听「供应商简称」输入映射到 `supplier_short`+`supplier_name` 双键、`used_llm` 可观测标志、电话页既有的前端占位符预览迁移到桥渲染器、AGENTS.md 历史计数刷新（668→实际）。
