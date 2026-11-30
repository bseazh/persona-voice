# 子域任务卡：Workbench 域（Milestone 4 · T4.3 + O1 · 待 T4.1 & T4.2 合并后启动）

- **所属分支**：`wt/workbench`
- **必读 SPEC**：`docs/spec/M4-live-agent-and-web-voice.md` 第 2.3 节、`docs/spec/OWNERSHIP.json`
- **允许修改目录**：`web/app/consult-v2/`、`web/app/api/inquiry-v2/`、`web/lib/inquiry-v2/`、`web/lib/feishu-schema.ts`、`docs/spec/reports/workbench-*`

## 任务目标
1. **新增活会话与网页语音 API 路由**（`web/app/api/inquiry-v2/`）：
   - `intake` 支持 `mode="live"|"offline"` 走 `parse_requirement_universal`；
   - 新增 `discover`、`session/start`、`session/turn`、`session/voice-turn`、`session/finish`、`publish-feishu` 路由桥接 Python `live_session.py`、`web_voice_bridge.py`、`discovery.py` 与 `auto_report.py`。
2. **升级 `/consult-v2` 为真活 Agent 双视角自由对练工作台**：
   - 顶栏支持切换「活交互（真大模型）」与「离线自测（0-Token）」，保持 `?selftest=1` 13/13 断言全绿；
   - 左栏支持任意自由需求输入 + 展示动态生成的目标字段；
   - 中栏支持名单三源（种子 / M5 自主寻源 / 手动添加测试供应商），支持**自由文字多轮聊天** + **🎤 网页语音对练（按住说话/点击静音断句 → 自动播放 MiniMax moss 回复语音）** + 快捷测试句胶囊 + 切换 AI 自动对打；
   - 右栏每轮实时跳动 GoalState 6 状态账本，结束通话后生成四格 60/40 比价表并提供 **「一键写入飞书多维表格」** 按钮与直达链接。
3. **收掉 O1**：对齐 `web/lib/feishu-schema.ts` 的 `FEISHU_BASE_URL`（wiki base `XBONb47rFaqrYosUpmRc6GoSnsg`）、真实表 ID（`tblgJXe661oktyPF` / `tblrHHOr4kI7ISqh`）与文本列注释。

## 验收与交付
1. 跑通 `cd web && npm run lint && npm run build` 和 `bash scripts/ci-inquiry-v2.sh --domain workbench`；
2. 写标准交付报告 `docs/spec/reports/workbench-m4-live-voice-ui.md` 并 `git push origin wt/workbench`。
