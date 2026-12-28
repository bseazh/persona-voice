# W1 Day 4 验收报告：选人设直拨真机 + 热词透传 STT + 实时逐字稿监控与紧急挂断

> 分支 `feat/w1-day4-agent-direct-dial`（base `196749a` = Stage 2 合并后的本地 main；Task 2 经并行 worktree `feat/w1-day4-dial-route-agent` 开发后并入），worktree `../persona-voice-w1-day4` 隔离开发。
> 执行蓝图：`docs/superpowers/plans/2026-12-28-w1-day4-agent-direct-dial-and-monitor.md`；总目标：`docs/intent/core-4loop-closure/intent.md`（四步闭环第 3 步 · 模块 3）。

## 1. 交付概览（3 个实现任务 + 修复轮 ×2 + AGENTS.md 刷新，10 个分支提交）

| 提交 | 内容 |
|---|---|
| `5779edf` | Task 1：`extract_agent_hotwords`（subject 标签/参考型号 + 显式 `advanced_voice.hotwords`，casefold 去重 first-seen，cap 100）+ `extract_hotwords_from_call_task_spec` 纯助手（None/空/畸形零抛错）进 `services/agent/agent.py` STT 初始化；桥命令 `agent-compile-spec` 升级为完整提取（替换 Stage 2 最小版）；`qwen_streaming_stt.py` 增最小 `hotwords` 形参（`_normalize_hotwords(max_words=100)` 钳制，识别链路零改动） |
| `17ebb3b` | Task 1 修复 A（潜伏缺陷）：`compile_agent_record_to_call_spec` 空 task_spec 回退分支必崩（`TransactionType.OTHER` 不存在 + `FieldSpec` 旧形状）→ schema 合法最小回退（RENTAL + `FieldSpec(id/label/scope=OFFER)`），语义不变；RENTAL 不出编译路径零下游影响 |
| `abc9d69` | Task 1 修复 B：`CallTaskSpec` 增可选 `hotwords` 字段（`extra="forbid"` 容忍拨号路由嵌入键）；worker 助手先读嵌入键再回落 subjects；全链路钉子（路由嵌入词 == STT 收到词） |
| `4db68e1`+`20367a8` | Task 2（并行 worktree 开发后并入）：`/api/inquiry-v2/phone/dial` 直传 `agent_id`——白名单 403/consent 400 **先于**编译（行为级证明：不存在的 agent_id 在拒绝号上得 403 而非 agent_not_found）；`agent_not_found`/`opening_template_required` 精确映射 400；supplier 透传；hotwords 嵌入 `call_task.hotwords` 后单点 20KB 量测（超限 spec_too_large）；`templatePayload.agent_id` 留档；裸 `{number,consent,call_task}` 模式逐字节兼容（错误文案原样保留） |
| `cb5ecc0` | Task 3：`/consult-v2/phone` 页面——`?agent_id=` 预选 + 已存人设下拉（开场预览 + 热词徽标 cap12）；`buildDirectAgentDialPayload`/`classifyHangupReason`（五标签映射逐一溯源真实发射点：HangupReason 枚举 → turn.py disposition → consultation_voice 关房原因 → events 路由 `voice.` 前缀 → spill ref 跳过）/`buildRedialDraft`（结构上不可能携带旧 session/request id）；实时逐字稿监控卡（30 轮上限、2s 轮询、epoch 守卫）；红色「一键紧急挂断」；挂断原因徽标（tone 配色）+「一键手动重拨」（显式点击 + consent 复位）；REPO_MAP 重生成 |
| `becbd62` | Task 3 修复：agent 模式拨号按钮 UI 层补 consent 门（`!agentDialPayload \|\| !consent`）+ 注释纠正（服务端护栏本就成立，UI 门对齐模板路径） |
| `ad0d4fe` | AGENTS.md 第 3 节门禁计数刷新为实测基线（911 日常 / 1025 全量 / 88 桥 / 147 网页——原 668/727/37/49 已过期两周） |
| `85050b1` | 终审修复波：`handleEmergencyHangup` 失败路径（非 2xx + catch）复位 `emergencyStopping`——此前按钮永久锁死、唯 recovery 是刷新页面丢失 sessionId 绑定（发布重启窗口内可触发）；顺带同步 `driver-client.ts` 过期注释为已上线事实 |

## 2. 全量门禁（最后一次改动后新跑，全部绿灯）

| 命令 | 结果 |
|---|---|
| Python 全量树 `discover -s tests -q` | **Ran 1025 tests / OK (skipped=12)**（Stage 2 后 1010 → +15：热词/回退/嵌入键 15 条） |
| Python 桥 | **Ran 88 tests / OK** |
| `node --test web/tests/*.test.mjs` | **# tests 147 / # pass 147 / # fail 0**（128→147） |
| Python 日常回归 | **Ran 911 tests / OK (skipped=5)** |
| `npm run lint` | **0 errors**（3 条既有 warning） |
| `npm run build && cp -r .next/static .next/standalone/.next/static` | 构建成功 + 静态同步 OK |
| 三项卫生 `map --check` / `test-hygiene` / `check-doc-paths.py` | 全部 `[OK]` |
| `git status` | 干净 @ `85050b1` |

## 3. 审查与质量过程

- T1 基础审查 Approved（4 Minor）→ 修复轮（2 commit）scoped re-review 全 ADDRESSED；**修复过程发现并修复了 main 上两个潜伏缺陷**（空 task_spec 编译崩溃、CallTaskSpec 嵌键被拒）
- T2 独立 worktree 并行开发，审查 Approved（0 Critical/Important；守卫序以行为级证明钉死），并入 stage 分支后集成核验 137/137 绿
- T3 审查 Approved with 1 Important（consent UI 门）→ 修复 re-review 全过；终审再提 1 Important（紧急挂断锁死）→ 终审修复波 re-review 全过
- 全分支终审（最强模型）：**With fixes**（仅上述 1 条阻塞项）→ 修复 → **Ready to merge**；5 项 Review Focus 全过；跨任务热词链端到端核验（extraction → 桥 → 路由嵌入 → schema → worker helper → STT，room-kind 无关，无 spec 会话零变化）；并行合并逐字节比对无重复无冲突

## 4. 裁定清单（Rulings）

1. T1 同时升级桥命令热词（否则 T2 拿到的仍是最小提取）
2. Task 2 并行 worktree 开发（用户要求加速），文件与 T1 不相交，T2 分支并入 stage 分支
3. T1 修复轮吸收两个 main 潜伏缺陷（回退崩溃 + 嵌键被拒）
4. 紧急挂断锁死修复的测试豁免：UI 接线免单测为本仓库约定，不在提交里发明接缝（YAGNI），豁免理由写入提交说明
5. **合并后立即跟进**：`eval_script_store.py:715-734` `_render_static_head` 空 task_spec 回退与 17ebb3b 同型（现不可达：唯一调用方有 `bucket_b_requires_task_spec` 前置拒绝）→ 真修（镜像 RENTAL 回退 + 测试 + 911 日常回归），任何 W2 工作加第二调用方/放宽守卫前必须先修

## 5. 遗留（终审逐条三角分类，全部 OK-TO-DEFER）

errDetail 双 route 重复（第三个用例出现时收敛）；空 `hotwords:[]` 恒嵌入（worker 回落等价）；幂等早退不回显 agent_id；urlAgentMissing 横幅不清除；拨号 POST 前旧 sessionId 轮询窗口（自愈）；401 不停轮询；`classifyHangupReason` 单行回落（测试便利面，保留）；`handleHangup` 未查 `res.ok`（无粘滞标志，无害）；db_path 透传注释加固；STT `**speech` 与显式 `hotwords` 的潜在 kwarg 碰撞（一行防护建议）；双层热词清洗语义靠约定对齐（cross-ref 注释已在）。

**已接受限制（需真机验证，用户回场）**：操作员紧急挂断在事件流中与 participant_disconnected 同形 → 归「正常结束」（区分需改路由）；web-test 房间开场白不自动播/KB 挂载同门（Stage 2 遗留）。

## 6. 红线自查

- [x] 全程零真机拨号（dial 路由测试经模块级 stub phone 系统零拨号；`assertNoSideEffects` 证明拒绝路径零网关呼叫零插库）
- [x] 白名单/consent/开场白非空/20KB 四道护栏全部先于编译与拨号，未新增任何绕过路径
- [x] 未 push 任何远端（停在本地 main）
- [x] 零新建核心文件（防膨胀：仅 2 个新测试文件，落位符合 AGENTS.md §4.10）；回合规则/RULES 零改动；room_kind 单一判源未绕开；话术未新增归属点
- [x] 测试接口级验证，`test-hygiene` [OK]；Task 2 测试只追加；规格修正断言均有裁定+提交说明
- [x] `docs/ARCHITECTURE_INDEX.md` + `docs/current/REPO_MAP.md` + AGENTS.md 计数已同步
