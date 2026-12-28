# W1 Day 3 验收报告：网页端 LiveKit WebRTC 麦克风实时语音测试

> 分支 `feat/w1-day3-webrtc-voice-test`（base `d9d9214` = Stage 1 合并后的本地 main），worktree `../persona-voice-w1-day3` 隔离开发。
> 执行蓝图：`docs/superpowers/plans/2026-12-28-w1-day3-web-webrtc-voice-test.md`；总目标：`docs/intent/core-4loop-closure/intent.md`（四步闭环第 2 步 · 模块 2B）。

## 1. 交付概览（3 个实现任务 + 地图同步，6 个分支提交）

| 提交 | 内容 |
|---|---|
| `0666e95` | Task 1：`room_kind.py` 新增 `WEB_TEST_PREFIX`/`is_web_test_room`；`prefer_phone_for_room` 扩为「真机或试麦房间」→ 浏览器试麦复刻真机 phone-balanced VAD 手感；`is_real_device_room`/`channel_mode_for_room` 逐字未动（web-test-* 永非真机、渠道恒 `l2_web_voice`、永不触发 SIP）；FR-010 守卫测试只追加（12→20 条） |
| `028aa92` | Task 2：桥命令 `agent-compile-spec`（`{agent_id,supplier?,db_path?}` → `{ok,call_task,hotwords}`，热词暂取 `advanced_voice.hotwords` 显式键、注释标注 Stage 3 升级为 `extract_agent_hotwords`）；`POST /api/inquiry-v2/voice/token`（校验序 agent_id_required 400 → livekit_not_configured 503 → agent_not_found/opening_template_required 400 → spec_too_large 400 → 建房；成功 `{ok,room_name:"web-test-<uuid>",token,livekit_url,agent_id,acoustic_profile:"phone-balanced"}`；房间创建走 `roomCreationSeam` 可注入 seam，单测零触网；20KB 元数据双端钳制） |
| `c4e229f` | Task 2 扩门（控制器裁定）：`resolve_orchestrator_route` 加 keyword-only `is_web_test`（默认 False=既有行为逐字不变）；web-test 房间带 `call_task_spec` 且无 journal 也启动 `LiveKitGoalAdapter`（audit=None 安全、channel 自动 `l2_web_voice`）；boot 链纯函数测试钉死「元数据→配置→路由→启动」全链 |
| `86b65f8` | Task 3：`LiveVoiceTestDrawer`（`web/components/consult-v2/`）——「真机同款声学参数 (phone-balanced) · 不拨号不扣费」徽章、五态连接状态机、静音/挂断、首响延迟（TrackSubscribed 代理口径）、转录面板（只渲染已识别形状，无协议不编造）、AudioContext 电平表；**单一 `teardown()` 覆盖关闭/远端断开/卸载全部退出路径**（rAF/AudioContext/本地双轨/远端 detach/room.disconnect 全清理，epoch 守卫废掉所有在途异步续体）；`mapVoiceConnectError` 四类中文错误映射测试钉死；动态 `import("livekit-client")` 惰性 chunk；UI 明示「测试的是已保存的人设配置」 |
| `86b65f8` 内 | 必要拆分（控制器事后批准）：Task 2 的 route.ts 曾导出非路由符号导致 Next build 破坏（Task 2 gate 漏跑 build 是根因），`WEB_TEST_ROOM_PREFIX`/`roomCreationSeam`/`buildRoomMetadata` 逐字平移到新 `web/lib/inquiry-v2/voice-token-core.ts`，route.ts 只剩路由导出 |
| `197e2e1` | REPO_MAP 重生成（Stage 2 全部新文件与测试计数入图） |

## 2. 全量门禁（最后一次改动后新跑，全部绿灯）

| 命令 | 结果 |
|---|---|
| Python 全量树 `discover -s tests -q` | **Ran 1010 tests / OK (skipped=12)**（Stage 1 后 988 → +22：phase0 8 条 + boot 链/配置矩阵 7 条 + 路由桥 6 条 + 1） |
| Python 桥 `discover -s web/lib/inquiry-v2/python_bridge/tests -q` | **Ran 87 tests / OK**（81→87） |
| `node --test web/tests/*.test.mjs` | **# tests 128 / # pass 128 / # fail 0**（117→128） |
| `npm run lint` | **0 errors**（3 条既有 warning，不在改动文件） |
| `npm run build && cp -r .next/static .next/standalone/.next/static` | 构建成功 + 静态同步 OK（livekit-client 为惰性 chunk，编辑器首载 127 kB） |
| 三项卫生 `map --check` / `test-hygiene` / `check-doc-paths.py` | 全部 `[OK]` |
| `git status` | 干净 @ `197e2e1` |

## 3. 终审结论（全分支独立审查，最强模型）

**Ready to merge: Yes**（0 Critical / 0 Important）。5 项 Review Focus 逐条验证全过：
1. **SIP 隔离**：web-test-* 永不触 SIP/AMI/真机判定；TS 侧唯一前缀字面量带 room_kind 指针注释；`web-testing-1` 边界两侧测试钉死。
2. **503**：三个 env 任一缺失 → 干净 503 JSON（含部分缺失用例）。
3. **清理**：单一 teardown 五条退出路径全覆盖，mid-connect 竞态由 epoch + livekit-client SDK 兜底双保险，无泄漏路径。
4. **400 先于建房**：校验序含「输入错误优先于配置错误」（agent_id 400 优先于 503），seam 捕获断言建房只在成功路径发生。
5. **声学 parity**：`prefer_phone_for_room("web-test-…")=True` 被 worker 的 `turn_profile` 消费。

**最高风险改动核验**：agent.py boot 扩门对真机房间行为保持逐字等价（orch_ref 上提只改声明位置、audit 归约、elif 不可达），`test_m8_route_b` 纯追加。

## 4. 裁定清单（Rulings）

1. **跨阶段热词**：Stage 2 桥命令只做 `advanced_voice.hotwords` 显式键最小提取；Stage 3 Task 1 升级为 `extract_agent_hotwords`（subjects+显式键+去重+cap100）。
2. **agent.py 元数据消费必须在本阶段补**：真机房间 configuration 走 journal，web-test 房间 journal=None——只挂房间元数据而不读，直连真实 Agent Worker 的 spec 承诺就是死管线；随 Task 2 扩门一并落地。
3. **房间创建必须走 seam**：单测零触网（Review Focus + CI 确定性约束）。
4. **已接受限制（需真 worker 实测，用户回场验证）**：web-test 房间 route 留 `pipeline` → 开场白不自动播（agent.py:636 门在 pipeline-minimax）、KB 挂载同门（:592）；转录协议为占位形状（worker 侧尚无 producer，面板显示「等待语音…」属设计内）；首响延迟=TrackSubscribed 接收口径非可听播放。
5. 第 8 个文件 `voice-test-helpers.ts` 事后批准（node --test 无法解析 JSX，纯 helpers 必须独立模块）。

## 5. 遗留（OK-TO-DEFER，终审逐条三角分类，全部随分支 ledger 登记）

Stage 3 建议顺手项（终审 Recommendation 已记录）：route 房间创建/token 段 try/catch（消灭最后一个裸 500 形状）；`db_path` 请求体透传的加固（token + eval-scripts 两条 route，仓库级议题）；20KB 守卫单位注释（chars 非 bytes）；ARCHITECTURE_INDEX driver 行补 `agent-compile-spec`；`web-tester-` 身份改名；转录真实协议 + 自动滚动；AGENTS.md 测试计数刷新（已在 Stage 3 收尾任务清单）。

## 6. 红线自查

- [x] 全程零拨号、零 SIP/Asterisk 接触（token 路由与抽屉纯 WebRTC + 桥编译；单测 seam 零触网）
- [x] 未 push 任何远端（停在本地 main）
- [x] 房间分类只走 `services/agent/room_kind.py`（TS 侧单一常量 + 指针注释）
- [x] 零新 npm 依赖（livekit-server-sdk/livekit-client 均为既有）；零新存储位置（房间元数据=LiveKit 平台能力，非 DB）
- [x] 20KB 元数据上限双端钳制；未开启 BackgroundAudioPlayer；未动回合规则/RULES
- [x] 测试接口级验证，`test-hygiene` [OK]；既有测试零削弱（test_m8_route_b、phase0 纯追加）
- [x] `docs/ARCHITECTURE_INDEX.md` + `docs/current/REPO_MAP.md` 已同步
