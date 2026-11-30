# 子域任务卡：Discovery 域（Milestone 2 · T2.3 · 待 Main 域激活）

- **所属分支**：`wt/discovery`
- **当前状态**：`STANDBY`（等待 Milestone 1 完成后由 Main 域下发启动指令）
- **允许修改目录**：`services/inquiry/tools/`、`tests/inquiry/test_discovery.py`、`docs/spec/reports/discovery-*`

## 预备目标
实现供应商自主发现流水线（Search → Extract → Verify → Dedupe → 封闭分类标记：实体租赁 / 纯代理 / 云算力 / 仅售机），产出标准 `list[SupplierRef]` 供 `compile_call_tasks()` 直接消费。
