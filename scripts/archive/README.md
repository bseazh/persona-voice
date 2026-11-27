# scripts/archive

已下线或已被取代的脚本，只作留存。2026-11-27 从 `scripts/` 根目录移入。

| 脚本 | 原用途 | 为什么归档 |
|---|---|---|
| `probe-baidu-realtime.py`、`report-baidu-call.py`、`report-baidu-tts-budget.mjs` | 百度 Lite 实时路线探针与用量报告 | 百度路线已从工作台下线 |
| `test-doubao-realtime.py` | 豆包实时路线音频探针 | 豆包路线已从工作台下线，服务端不再调用 |
| `probe-mimo-tts.py`、`report-mimo-call.py` | MiMo TTS 探针与用量报告 | MiMo 流水线已从工作台下线 |
| `probe-minimax-realtime.py` | MiniMax S2S 实验路线探针 | 实验路线，未进工作台 |
| `benchmark-phone.cjs` | 真实电话逐轮时延基准 | 路线与模板白名单还是旧的六路线 + 采购 v1 模板，现有路线跑不了 |
| `validate-procurement.cjs`、`export-procurement-validation.cjs`、`probe-procurement-evidence.py`、`validate-procurement-corpus.py`、`render-procurement-knowledge.py`、`analyze-procurement-audio.py` | 采购 v1 模板（滚筒筛、谐波减速器演示）的验收、证据回放、知识资料渲染 | `web/lib/procurement.ts` 与采购 v1 模板已在模板重构中删除 |
| `verify-outline-deploy.py` | 大纲功能的部署验收 | 读的是已删除的 `web/lib/procurement.ts` |
| `selftest-pages.cjs`、`selftest-parse.cjs`、`validate-consultation-ui.cjs` | 旧版工作台界面走查 | 界面已重构，走查由 `scripts/selftest-ui-v2.cjs`、`selftest-ui-flow.cjs` 接替 |

注意：这些脚本里的根目录是按原来 `scripts/` 的位置写的（`parents[1]`、`__dirname/..`）。要重新运行，先把根目录上移一层（改成 `parents[2]`、`__dirname/../..`），再核对它们依赖的路线、模板是否还存在。
