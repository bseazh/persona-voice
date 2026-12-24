# CCGPT S3：知识库 / 组件库（5 Tab）/ 意向标签库 + 线路与网关体检 TDD 计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task after S2 is merged into `main`.

**Goal:** 1:1 复刻 CCGPT「智能体 → 大模型 3.0」下剩余 3 大核心资产页与底部「线路」运维页：
1. **知识库（`/consult-v2/agents/knowledge`）**：分组树 + QA 问答 / 长文档按段落句界自动切片 + 承接 P4 审核通过的 `kb_candidates`。
2. **组件库 5 Tab（`/consult-v2/agents/tools`）**：在 P2 `/skills` 基础上 1:1 补全 5 Tab（`技能`、`插件`、`提示词模板`、`音色 (MiniMax/千问/自研试听)`、`数据调用 HTTP Function`）。
3. **意向标签库（`/consult-v2/agents/intentions`）**：个人/公共标签组（A–F 颜色、触发词与兜底等级配置）。
4. **线路与网关体检（`/consult-v2/lines`）**：融合现有 `/phone` 白名单拨号 + Asterisk/Android SIM 网关五层放行体检、并发与默认线路表。

**Architecture:** 复用 SQLite `checkpointer.py` 新增 `knowledge_bases`、`kb_items`、`intention_groups`、`prompt_templates` 四张表；新建 `services/task/knowledge_store.py` 实现段落句界切片与离线检索；线路页直接消费既有 `/api/inquiry-v2/phone/readiness`、`dial`、`status`、`hangup` 零破坏。

**Tech Stack:** Python 3.11+、Pydantic v2、SQLite、Next.js 15、TypeScript、CSS Modules、Node test runner。

**Spec:** `docs/superpowers/plans/2026-12-24-ccgpt-fullstack-v3-roadmap.md`

## Global Constraints

1. 长文档自动切片必须优先按段落与中文句界（`。\n！？`）切分，单块不超过 `500` 字，保留相邻重叠 `50` 字，绝不截断半句话。
2. 音色试听支持离线 Mock 音频回退，无 MiniMax Key 时仍不报错。
3. 线路页发起真实拨号继续严格受白名单与 `consent === true` 硬校验保护。

## Review Focus

1. 空文档/纯空白上传切片必须返回 `0` 块并报错 `empty_document`，不得写入空 chunk。
2. 意向标签库删除默认兜底标签组时必须拒绝并返回 `cannot_delete_default_group`。
3. HTTP 数据调用在线测试默认禁止向内网元信息 IP（如 `169.254.169.254`）发请求，且离线单测强制走 Mock。

---

## Tasks（RED → GREEN → Commit）

### Task 1: SQLite 4 张表 + `services/task/knowledge_store.py`（分组/QA/句界切片/意向标签组/提示词模板）
- **Tests:** `tests/inquiry/test_ccgpt_s3_kb_and_intentions.py`
- **TDD Contract:**
  - `test_chunk_document_prefers_sentence_boundaries_and_caps_500_chars`
  - `test_kb_search_matches_approved_candidates_and_manual_qa`
  - `test_intention_group_protects_default_group_from_deletion`
  - `test_prompt_template_crud_roundtrip`

### Task 2: Python Bridge + REST API（`/api/inquiry-v2/knowledge` & `/api/inquiry-v2/intentions`）
- **Tests:** `web/lib/inquiry-v2/python_bridge/tests/test_driver_s3.py`

### Task 3: 前端 `/consult-v2/agents/knowledge`、`/agents/tools`（5 Tab 升级）、`/agents/intentions`
- **Tests:** `web/tests/ccgpt-s3-ui.test.mjs`（切片预览、5 Tab 计数与筛选、A–F 颜色配置器）。

### Task 4: 前端 `/consult-v2/lines`（线路列表 + 并发/网关五层体检 + 融合白名单真机拨号面板）
- 跑完全量 Python + 桥 + Node + lint + build + standalone 同步 + 三项卫生检查，输出 `docs/reports/2026-12-24-ccgpt-s3-delivery.md`。
