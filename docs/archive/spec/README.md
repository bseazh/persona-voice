# spec/ · 旧的分模块规格（2026-11，重构前）

询价 Agent 按模块拆的规格，描述的是 8 模块重构之前的结构，不再维护。新的规格写在 [../intent/](../intent/) 里对应改动的文件夹。

这个文件夹还在，是因为两处路径被代码写死：

| 位置 | 内容 | 谁在用 |
|---|---|---|
| `M0`–`M9`、`00-MODULE-MAP`、`OWNERSHIP.json`、`REPO_BOUNDARY.md`、`tasks/` | 分模块规格与任务拆分 | 没有代码引用，等下面两处挪走后一起归档 |
| `reports/` | 评测报告和结果文件 | `tests/inquiry/test_l1_e2e.py`、`tests/inquiry/run_m5_audio_regression.py`、`scripts/run-inquiry-v2-demo.py` 把结果写到这里 |
| `skills/` | 多 Agent 协作用的技能定义 | `scripts/legion-setup.sh` 从这里建软链 |
